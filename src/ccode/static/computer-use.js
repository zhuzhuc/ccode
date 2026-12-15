/* v0.1.3 Computer Use Panel, Inline Approval Cards, C17 Global Emergency Stop & C20 Timeline */
(function () {
  const STATE_META = {
    idle: { zh: '空闲', en: 'Idle', cls: '' },
    running: { zh: '执行中', en: 'Running', cls: 'is-running' },
    paused: { zh: '已暂停', en: 'Paused', cls: 'is-warn' },
    paused_identity_change: { zh: '窗口身份变化 · 已暂停', en: 'Window Changed · Paused', cls: 'is-warn' },
    paused_focus_lost: { zh: '窗口失焦 · 已暂停', en: 'Focus Lost · Paused', cls: 'is-warn' },
    paused_window_closed: { zh: '窗口已关闭 · 已暂停', en: 'Window Closed · Paused', cls: 'is-err' },
    paused_user_takeover: { zh: '用户已接管 · 自动输入暂停', en: 'User Takeover · Paused', cls: 'is-warn' },
    awaiting_user_auth: { zh: '需用户完成身份验证', en: 'User Auth Required', cls: 'is-warn' },
    emergency_stopped: { zh: '全局紧急停止', en: 'Emergency Stopped', cls: 'is-err' },
  };

  function isZh() {
    return typeof lang === 'undefined' || lang === 'zh';
  }
  function activeCid() {
    return (typeof conversationId === 'string' && conversationId) ? conversationId : 'default';
  }
  function escapeHtml(s) {
    if (typeof esc === 'function') return esc(s);
    return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function renderComputerPanel(status, windowsList) {
    const stateBadge = document.getElementById('cuStateBadge');
    const appLabel = document.getElementById('cuCurrentApp');
    const previewWrap = document.getElementById('cuPreviewWrap');
    const permLine = document.getElementById('cuPermLine');
    const approvalBox = document.getElementById('cuApprovalList');
    const timelineBox = document.getElementById('cuTimeline');
    const pauseBtn = document.getElementById('cuPauseBtn');
    const emergBtn = document.getElementById('cuEmergencyBtn');
    const picker = document.getElementById('cuWindowPicker');
    const tabBadge = document.getElementById('rbTabComputerCount');
    if (!stateBadge) return;

    const zh = isZh();
    const sess = status?.session || {};
    const stKey = status?.emergency_stopped ? 'emergency_stopped' : (sess.state || 'idle');
    const meta = STATE_META[stKey] || STATE_META.idle;
    stateBadge.className = 'cu-state-badge' + (meta.cls ? ' ' + meta.cls : '');
    stateBadge.textContent = zh ? meta.zh : meta.en;

    if (appLabel) {
      appLabel.textContent = sess.authorized_app
        ? `${sess.authorized_app}${sess.authorized_title ? ' · ' + sess.authorized_title : ''}`
        : (zh ? '未授权窗口' : 'No authorized window');
    }

    if (tabBadge) {
      const pendingCount = (status?.pending_approvals || []).length;
      tabBadge.textContent = pendingCount ? String(pendingCount) : String((status?.timeline || []).length);
    }

    if (pauseBtn) {
      const isPaused = stKey.startsWith('paused') || stKey === 'awaiting_user_auth';
      pauseBtn.textContent = isPaused ? (zh ? '恢复' : 'Resume') : (zh ? '暂停' : 'Pause');
      pauseBtn.dataset.action = isPaused ? 'resume' : 'pause';
    }
    if (emergBtn) {
      emergBtn.textContent = status?.emergency_stopped
        ? (zh ? '解除急停' : 'Reset Stop')
        : (zh ? '紧急停止' : 'E-Stop');
      emergBtn.dataset.stopped = String(!!status?.emergency_stopped);
    }

    // Preview image (C03 + C19 privacy-redacted)
    if (previewWrap) {
      const prev = status?.latest_preview;
      if (prev && prev.url) {
        const maskNote = prev.redacted_regions > 0
          ? (zh ? `已遮挡 ${prev.redacted_regions} 处隐私区` : `${prev.redacted_regions} privacy masks`)
          : (zh ? '隐私校验通过' : 'Privacy checked');
        previewWrap.innerHTML =
          `<img class="cu-preview-img" src="${escapeHtml(prev.url)}?t=${Math.floor(prev.created_at || Date.now())}" alt="授权窗口预览">` +
          `<div class="cu-preview-meta"><span>${escapeHtml(prev.app || '')} · ${prev.width}×${prev.height}</span><span>${escapeHtml(maskNote)}</span></div>`;
      } else {
        previewWrap.innerHTML = `<div class="cu-preview-empty">${escapeHtml(zh ? '授权指定窗口后，此处显示隐私脱敏预览' : 'Authorize a window to inspect a privacy-redacted preview')}</div>`;
      }
    }

    // System OS permission summary (macOS TCC items/flags + Windows UAC/UIPI)
    if (permLine) {
      const perms = status?.system_permissions || {};
      const items = Array.isArray(perms.items) ? perms.items : [];
      const itemGranted = (id) => {
        const hit = items.find(it => it && it.id === id);
        return hit ? !!hit.granted : false;
      };
      if (perms.platform === 'windows') {
        const elevated = !!perms.elevated;
        permLine.textContent = zh
          ? (elevated
            ? '系统权限（Windows）：管理员模式 · 支持桌面与提权窗口控制（高风险仍需审批）'
            : '系统权限（Windows）：桌面控制已就绪 · 受 UAC/UIPI 保护（普通权限不触达管理员窗口）')
          : (elevated
            ? 'OS Permissions (Windows): Elevated · Desktop & admin window control ready'
            : 'OS Permissions (Windows): Ready · Protected by UAC/UIPI boundary');
      } else {
        const axOk = (typeof perms.accessibility === 'boolean') ? perms.accessibility : itemGranted('accessibility');
        const scOk = (typeof perms.screen_recording === 'boolean') ? perms.screen_recording : itemGranted('screen_recording');
        permLine.textContent = zh
          ? `系统权限（OS 确认）：辅助功能 ${axOk ? '已允许' : '未授权'} · 屏幕录制 ${scOk ? '已允许' : '未授权'}`
          : `OS Permissions: Accessibility ${axOk ? 'OK' : 'Off'} · Screen ${scOk ? 'OK' : 'Off'}`;
      }
    }

    // Window picker options (C02)
    if (picker && Array.isArray(windowsList)) {
      const curVal = picker.value || String(sess.authorized_hwnd || '');
      picker.innerHTML = `<option value="">${escapeHtml(zh ? '选择要授权的窗口…' : 'Select window to authorize…')}</option>` +
        windowsList.slice(0, 40).map(w => {
          const label = `${w.app || 'App'}${w.title ? ' — ' + w.title.slice(0, 36) : ''}`;
          return `<option value="${w.hwnd}" data-app="${escapeHtml(w.app || '')}">${escapeHtml(label)}</option>`;
        }).join('');
      if (curVal) picker.value = curVal;
    }

    // Pending Approval Cards (action, scope, purpose, data_destination + deny/allow_once/allow_session)
    if (approvalBox) {
      const cards = status?.pending_approvals || [];
      if (!cards.length) {
        approvalBox.hidden = true;
        approvalBox.innerHTML = '';
      } else {
        approvalBox.hidden = false;
        approvalBox.innerHTML = cards.map(c => {
          const extraCheck = c.requires_extra_confirm
            ? `<label class="cu-ap-extra"><input type="checkbox" class="cu-extra-cb" data-token="${escapeHtml(c.token)}"><span>${escapeHtml(zh ? '我已核对高风险影响并二次确认' : 'I confirm this high-risk action')}</span></label>`
            : '';
          const sessionBtn = c.allow_session_scope
            ? `<button type="button" class="cu-btn" data-cu-decision="allow_session" data-token="${escapeHtml(c.token)}">${zh ? '本次会话允许' : 'Allow Session'}</button>`
            : '';
          return `<div class="cu-ap-card${c.requires_extra_confirm ? ' is-high' : ''}" data-token="${escapeHtml(c.token)}">` +
            `<div class="cu-ap-row"><span>${zh ? '操作' : 'Action'}</span><strong>${escapeHtml(c.action)}</strong></div>` +
            `<div class="cu-ap-row"><span>${zh ? '范围' : 'Scope'}</span><strong>${escapeHtml(c.scope)}</strong></div>` +
            `<div class="cu-ap-row"><span>${zh ? '用途' : 'Purpose'}</span><strong>${escapeHtml(c.purpose)}</strong></div>` +
            `<div class="cu-ap-row"><span>${zh ? '数据去向' : 'Data'}</span><strong>${escapeHtml(c.data_destination)}</strong></div>` +
            extraCheck +
            `<div class="cu-ap-actions">` +
            `<button type="button" class="cu-btn is-danger" data-cu-decision="deny" data-token="${escapeHtml(c.token)}">${zh ? '拒绝' : 'Deny'}</button>` +
            `<button type="button" class="cu-btn is-primary" data-cu-decision="allow_once" data-token="${escapeHtml(c.token)}">${zh ? '允许一次' : 'Allow Once'}</button>` +
            sessionBtn +
            `</div></div>`;
        }).join('');
        approvalBox.querySelectorAll('[data-cu-decision]').forEach(btn => {
          btn.addEventListener('click', async () => {
            const token = btn.dataset.token;
            const decision = btn.dataset.cuDecision;
            const cb = approvalBox.querySelector(`.cu-extra-cb[data-token="${token}"]`);
            const extraConfirmed = cb ? !!cb.checked : false;
            try {
              const r = await fetch('/api/computer/approval', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ token, decision, extra_confirmed: extraConfirmed }),
              });
              const d = await r.json().catch(() => ({}));
              if (!r.ok) throw new Error(d.detail || '审批提交失败');
              window.ccodeRefreshComputerPanel?.();
            } catch (e) {
              if (typeof toast === 'function') toast(e.message, 'err');
            }
          });
        });
      }
    }

    // C20 Timeline (action, target, duration_ms, verification & failure_reason)
    if (timelineBox) {
      const items = (status?.timeline || []).slice().reverse();
      if (!items.length) {
        timelineBox.innerHTML = `<div class="cu-tl-empty">${escapeHtml(zh ? '暂无 Computer Use 操作记录' : 'No Computer Use actions yet')}</div>`;
      } else {
        timelineBox.innerHTML = items.slice(0, 20).map(item => {
          const okCls = item.status === 'ok' ? 'is-ok' : (item.status === 'paused' || item.status === 'awaiting_approval' ? 'is-warn' : 'is-err');
          const detail = item.failure_reason || item.verification_detail || '';
          return `<div class="cu-tl-row ${okCls}">` +
            `<div class="cu-tl-top"><strong>${escapeHtml(item.action)}</strong><span>${item.duration_ms} ms</span></div>` +
            `<div class="cu-tl-target">${escapeHtml(item.target || item.app || '')}</div>` +
            (detail ? `<div class="cu-tl-detail">${escapeHtml(detail)}</div>` : '') +
            `</div>`;
        }).join('');
      }
    }
  }

  async function refreshComputerPanel(loadWindows = false) {
    const cid = activeCid();
    try {
      const reqs = [fetch('/api/computer/status?conversation_id=' + encodeURIComponent(cid)).then(r => r.ok ? r.json() : null)];
      if (loadWindows) {
        reqs.push(fetch('/api/computer/windows').then(r => r.ok ? r.json() : { windows: [] }));
      }
      const [st, winData] = await Promise.all(reqs);
      if (st) renderComputerPanel(st, winData?.windows);
      return st;
    } catch {
      return null;
    }
  }

  async function triggerEmergencyStop(reason) {
    try {
      const r = await fetch('/api/computer/emergency-stop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ conversation_id: activeCid(), reason: reason || '全局紧急停止快捷键触发' }),
      });
      const d = await r.json().catch(() => ({}));
      if (typeof toast === 'function') {
        toast(isZh() ? '已触发全局紧急停止：所有桌面操作已中止并清理临时截图' : 'Global emergency stop triggered', 'err');
      }
      await refreshComputerPanel(false);
      return d;
    } catch {
      return null;
    }
  }

  // C17 Global Emergency Stop Hotkey: Cmd+Shift+Escape (macOS) / Ctrl+Shift+Escape (Windows/Linux)
  function isEmergencyStopKey(ev) {
    if (!ev || ev.key !== 'Escape' || !ev.shiftKey) return false;
    return !!(ev.metaKey || ev.ctrlKey);
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('keydown', (ev) => {
      if (isEmergencyStopKey(ev)) {
        ev.preventDefault();
        ev.stopPropagation();
        void triggerEmergencyStop('全局快捷键 (Cmd/Ctrl+Shift+Esc) 紧急停止');
      }
    }, true);

    document.addEventListener('DOMContentLoaded', () => {
      document.getElementById('cuRefreshWinsBtn')?.addEventListener('click', () => void refreshComputerPanel(true));
      document.getElementById('cuAuthorizeBtn')?.addEventListener('click', async () => {
        const picker = document.getElementById('cuWindowPicker');
        const hwnd = Number(picker?.value || 0);
        if (!hwnd) {
          if (typeof toast === 'function') toast(isZh() ? '请先在列表中选择一个窗口' : 'Select a window first', 'inf');
          return;
        }
        try {
          const r = await fetch('/api/computer/authorize', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ conversation_id: activeCid(), hwnd, purpose: '右侧 Computer 面板授权窗口' }),
          });
          const d = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(d.detail || '授权失败');
          await refreshComputerPanel(false);
        } catch (e) {
          if (typeof toast === 'function') toast(e.message, 'err');
        }
      });
      document.getElementById('cuPreviewBtn')?.addEventListener('click', async () => {
        try {
          const r = await fetch('/api/computer/preview', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ conversation_id: activeCid() }),
          });
          const d = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(d.detail || '截图失败');
          await refreshComputerPanel(false);
        } catch (e) {
          if (typeof toast === 'function') toast(e.message, 'err');
        }
      });
      document.getElementById('cuPauseBtn')?.addEventListener('click', async (ev) => {
        const act = ev.currentTarget.dataset.action === 'resume' ? 'resume' : 'pause';
        try {
          const r = await fetch('/api/computer/' + act, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ conversation_id: activeCid() }),
          });
          const d = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(d.detail || '操作失败');
          await refreshComputerPanel(false);
        } catch (e) {
          if (typeof toast === 'function') toast(e.message, 'err');
        }
      });
      document.getElementById('cuTakeoverBtn')?.addEventListener('click', async () => {
        await fetch('/api/computer/takeover', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ conversation_id: activeCid() }),
        }).catch(() => {});
        await refreshComputerPanel(false);
      });
      document.getElementById('cuStopBtn')?.addEventListener('click', async () => {
        await fetch('/api/computer/stop', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ conversation_id: activeCid() }),
        }).catch(() => {});
        await refreshComputerPanel(false);
      });
      document.getElementById('cuEmergencyBtn')?.addEventListener('click', async (ev) => {
        if (ev.currentTarget.dataset.stopped === 'true') {
          await fetch('/api/computer/emergency-stop/reset', { method: 'POST' }).catch(() => {});
          await refreshComputerPanel(false);
        } else {
          await triggerEmergencyStop('点击右侧 Computer 面板紧急停止按钮');
        }
      });
    });
  }

  globalThis.ccodeRenderComputerPanel = renderComputerPanel;
  globalThis.ccodeRefreshComputerPanel = refreshComputerPanel;
  globalThis.ccodeComputerEmergencyStop = triggerEmergencyStop;
  globalThis.ccodeIsEmergencyStopKey = isEmergencyStopKey;
})();
