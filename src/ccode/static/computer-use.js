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

  const CURSOR_ACTION_LABELS = {
    click: { zh: '点击', en: 'Click' },
    visual_click: { zh: '点击', en: 'Click' },
    type_text: { zh: '输入', en: 'Type' },
    scroll: { zh: '滚动', en: 'Scroll' },
    drag_drop: { zh: '拖放', en: 'Drag' },
    preview: { zh: '观察', en: 'Inspect' },
    move: { zh: '移动', en: 'Move' },
  };

  const hudState = {
    visible: false,
    dismissed: false,
    collapsed: false,
    active: false,
    state: 'idle',
    app: '',
    windowTitle: '',
    step: '',
    previewUrl: '',
    previewTs: 0,
    previewW: 0,
    previewH: 0,
    cursor: null,
    lastRippleSeq: 0,
    emergencyStopped: false,
    pendingApprovals: [],
    windows: [],
  };
  let hudPollTimer = null;
  let lastHudImgSrc = '';
  let lastHudApprovalSig = '';

  async function submitComputerApproval(token, decision, extraConfirmed = false) {
    try {
      const r = await fetch('/api/computer/approval', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token, decision, extra_confirmed: !!extraConfirmed }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || '审批提交失败');
      await refreshComputerPanel(false);
      return true;
    } catch (e) {
      if (typeof toast === 'function') toast(e.message, 'err');
      return false;
    }
  }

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

  function formatCursorTag(cursor) {
    if (!cursor || typeof cursor !== 'object') return '';
    const zh = isZh();
    const actMeta = CURSOR_ACTION_LABELS[cursor.action] || CURSOR_ACTION_LABELS.move;
    const actText = zh ? actMeta.zh : actMeta.en;
    const lbl = String(cursor.label || '').trim();
    return lbl && lbl !== actText ? `${actText} · ${lbl.slice(0, 18)}` : actText;
  }

  function syncNativeHud() {
    if (typeof window === 'undefined' || typeof window.ccodeNative?.updateComputerHud !== 'function') return;
    const zh = isZh();
    const stKey = hudState.emergencyStopped ? 'emergency_stopped' : (hudState.state || 'idle');
    const meta = STATE_META[stKey] || STATE_META.idle;
    let stateLabel = zh ? meta.zh : meta.en;
    if (stKey === 'running' && !hudState.active) {
      stateLabel = zh ? '已就绪' : 'Ready';
    }
    try {
      const topAp = Array.isArray(hudState.pendingApprovals) && hudState.pendingApprovals.length
        ? hudState.pendingApprovals[0]
        : null;
      window.ccodeNative.updateComputerHud({
        visible: !!hudState.visible,
        active: !!hudState.active,
        collapsed: !!hudState.collapsed,
        state: stKey,
        stateLabel: topAp ? (zh ? '待审批' : 'Approval') : stateLabel,
        app: hudState.app || 'Computer Use',
        windowTitle: hudState.windowTitle || '',
        step: hudState.step || '',
        previewUrl: hudState.previewUrl || '',
        previewTs: hudState.previewTs || 0,
        previewWidth: hudState.previewW || 0,
        previewHeight: hudState.previewH || 0,
        cursor: hudState.cursor ? { ...hudState.cursor } : null,
        pendingApproval: topAp ? {
          token: String(topAp.token || ''),
          action: String(topAp.action || ''),
          scope: String(topAp.scope || ''),
          purpose: String(topAp.purpose || ''),
          requiresExtraConfirm: !!topAp.requires_extra_confirm,
          allowSessionScope: !!topAp.allow_session_scope,
        } : null,
        conversationId: activeCid(),
        emergencyStopped: !!hudState.emergencyStopped,
      });
    } catch {}
  }

  let wasBusy = false, collapseTimer = null;
  function clampHud(hud) {
    if (!hud || hud.hidden || !hud.getBoundingClientRect) return;
    const sidebar = document.getElementById('sidebar')?.getBoundingClientRect?.();
    const left = Math.max(8, (sidebar?.right || 0) + 8);
    const available = window.innerWidth - left - 12;
    hud.style.maxWidth = Math.max(0, available) + 'px';
    const box = hud.getBoundingClientRect();
    if (hud.style.left || box.left < left || box.top < 8) {
      hud.style.right = hud.style.bottom = 'auto';
      hud.style.left = Math.max(left, Math.min(box.left, window.innerWidth - box.width - 8)) + 'px';
      hud.style.top = Math.max(8, Math.min(box.top, window.innerHeight - box.height - 8)) + 'px';
    }
  }

  function renderFloatingHud() {
    const busy = Boolean(hudState.active || hudState.pendingApprovals?.length);
    if (busy && !wasBusy) hudState.collapsed = false;
    if (busy || !hudState.visible) globalThis.clearTimeout?.(collapseTimer);
    else if (wasBusy) {
      collapseTimer = globalThis.setTimeout?.(() => {
        if (!hudState.active && !hudState.pendingApprovals?.length && hudState.visible) {
          hudState.collapsed = true;
          renderFloatingHud();
        }
      }, 5000);
    }
    wasBusy = busy;
    syncNativeHud();
    if (typeof document === 'undefined') return;
    const hud = document.getElementById('cuFloatingHud');
    if (!hud) return;
    const delegatedToNative = typeof window !== 'undefined' && !!window.ccodeNative?.hasNativeComputerHud;
    hud.hidden = delegatedToNative || !hudState.visible;
    hud.classList?.toggle?.('is-collapsed', !!hudState.collapsed);
    if (delegatedToNative || !hudState.visible) return;
    window.requestAnimationFrame?.(() => clampHud(hud));

    const zh = isZh();
    const stKey = hudState.emergencyStopped ? 'emergency_stopped' : (hudState.state || 'idle');
    const meta = STATE_META[stKey] || STATE_META.idle;
    const dot = document.getElementById('cuHudDot');
    const appEl = document.getElementById('cuHudApp');
    const stateEl = document.getElementById('cuHudState');
    const imgEl = document.getElementById('cuHudImg');
    const emptyEl = document.getElementById('cuHudEmpty');
    const emptyText = document.getElementById('cuHudEmptyText');
    const resEl = document.getElementById('cuHudRes');
    const coordEl = document.getElementById('cuHudCoord');
    const pickerWrap = document.getElementById('cuHudPickerWrap');
    const hudPicker = document.getElementById('cuHudWindowPicker');
    const hudApproval = document.getElementById('cuHudApproval');
    const stepEl = document.getElementById('cuHudStep');
    const cursorEl = document.getElementById('cuHudCursor');
    const rippleEl = document.getElementById('cuHudRipple');
    const cursorTag = document.getElementById('cuHudCursorTag');
    const pauseBtn = document.getElementById('cuHudPauseBtn');
    const emergBtn = document.getElementById('cuHudEmergencyBtn');

    if (dot) dot.className = 'cu-hud-dot' + (meta.cls ? ' ' + meta.cls : (hudState.active ? ' is-running' : ''));
    if (stateEl) {
      stateEl.className = 'cu-hud-state' + (meta.cls ? ' ' + meta.cls : (hudState.active ? ' is-running' : ''));
      stateEl.textContent = (stKey === 'running' && !hudState.active)
        ? (zh ? '已就绪' : 'Ready')
        : (zh ? meta.zh : meta.en);
    }
    if (appEl) {
      appEl.textContent = hudState.app
        ? (hudState.windowTitle ? `${hudState.app} · ${hudState.windowTitle}` : hudState.app)
        : 'Computer Use';
      appEl.title = appEl.textContent;
    }
    if (stepEl) {
      const stepMsg = hudState.step || (hudState.active
        ? (zh ? '正在操控桌面…' : 'Operating desktop…')
        : (zh ? '已连接到桌面画面' : 'Connected to desktop view'));
      stepEl.textContent = stepMsg;
      stepEl.title = stepMsg;
    }
    if (imgEl && emptyEl) {
      if (hudState.previewUrl) {
        const nextSrc = hudState.previewUrl.startsWith('data:')
          ? hudState.previewUrl
          : `${hudState.previewUrl}?t=${Math.floor(hudState.previewTs || Date.now())}`;
        if (nextSrc !== lastHudImgSrc) {
          imgEl.onerror = () => {
            imgEl.hidden = true;
            emptyEl.hidden = false;
          };
          imgEl.src = nextSrc;
          lastHudImgSrc = nextSrc;
        }
        imgEl.hidden = false;
        emptyEl.hidden = true;
      } else {
        imgEl.hidden = true;
        emptyEl.hidden = false;
        if (emptyText) {
          emptyText.textContent = hudState.step || (zh ? '正在定位并获取窗口画面…' : 'Locating window preview…');
        }
      }
    }
    if (resEl) {
      if (hudState.previewW > 0 && hudState.previewH > 0) {
        resEl.hidden = false;
        resEl.textContent = `${hudState.previewW}×${hudState.previewH}${hudState.active ? ' · LIVE' : ''}`;
      } else {
        resEl.hidden = true;
      }
    }
    if (cursorEl) {
      const cur = hudState.cursor;
      if (cur && typeof cur.rel_x === 'number' && typeof cur.rel_y === 'number') {
        const leftPct = Math.max(2, Math.min(98, cur.rel_x * 100));
        const topPct = Math.max(2, Math.min(98, cur.rel_y * 100));
        cursorEl.hidden = false;
        if (cursorEl.style) {
          cursorEl.style.left = `${leftPct.toFixed(1)}%`;
          cursorEl.style.top = `${topPct.toFixed(1)}%`;
        }
        if (cursorTag) {
          const tag = formatCursorTag(cur);
          cursorTag.textContent = tag;
          cursorTag.hidden = !tag;
        }
        if (coordEl) {
          if (typeof cur.x === 'number' && typeof cur.y === 'number') {
            coordEl.hidden = false;
            coordEl.textContent = `${Math.round(cur.x)}, ${Math.round(cur.y)}`;
          } else {
            coordEl.hidden = true;
          }
        }
        const seq = Number(cur.seq || 0);
        if (rippleEl && seq > 0 && seq !== hudState.lastRippleSeq) {
          hudState.lastRippleSeq = seq;
          if (cur.action !== 'preview') {
            rippleEl.classList?.remove?.('is-pop');
            void rippleEl.offsetWidth;
            rippleEl.classList?.add?.('is-pop');
          }
        }
      } else {
        cursorEl.hidden = true;
        if (coordEl) coordEl.hidden = true;
      }
    }
    const pendingList = Array.isArray(hudState.pendingApprovals) ? hudState.pendingApprovals : [];
    if (dot && pendingList.length && !hudState.emergencyStopped) {
      dot.className = 'cu-hud-dot is-warn';
    }
    if (stateEl && pendingList.length && !hudState.emergencyStopped) {
      stateEl.className = 'cu-hud-state is-warn';
      stateEl.textContent = zh ? '待审批' : 'Approval';
    }
    if (hudApproval) {
      if (!pendingList.length) {
        hudApproval.hidden = true;
        if (lastHudApprovalSig) {
          hudApproval.innerHTML = '';
          lastHudApprovalSig = '';
        }
      } else {
        const card = pendingList[0];
        const sig = `${card.token || ''}:${card.action || ''}:${card.purpose || ''}`;
        hudApproval.hidden = false;
        if (sig !== lastHudApprovalSig) {
          lastHudApprovalSig = sig;
          const pt = card.visual_target;
          const isVisual = card.action === 'visual_click';
          const markerHtml = isVisual && /^[a-f0-9]{14}$/.test(pt?.shot_id) &&
            [pt.x, pt.y].every(n => Number.isInteger(n) && n > 0 && n < 1000)
            ? `<div class="cu-visual-target"><img alt="${zh ? '待确认点击位置' : 'Proposed click'}" src="/api/computer/screenshots/${pt.shot_id}">` +
              `<i style="left:${pt.x / 10}%;top:${pt.y / 10}%" aria-hidden="true"></i></div>`
            : '';
          const extraHtml = card.requires_extra_confirm
            ? `<label class="cu-ap-extra"><input type="checkbox" class="cu-hud-extra-cb" data-token="${escapeHtml(card.token)}"><span>${escapeHtml(zh ? '确认高风险操作' : 'Confirm high-risk action')}</span></label>`
            : '';
          const sessBtn = card.allow_session_scope
            ? `<button type="button" class="cu-hud-act" data-hud-decision="allow_session" data-token="${escapeHtml(card.token)}">${zh ? '本次会话' : 'Session'}</button>`
            : '';
          hudApproval.innerHTML =
            `<div class="cu-hud-ap-hdr"><strong>${escapeHtml(card.action)}</strong><span>${escapeHtml(card.scope || '')}</span></div>` +
            `<div class="cu-hud-ap-purpose">${escapeHtml(card.purpose || '')}</div>` +
            markerHtml +
            extraHtml +
            `<div class="cu-hud-ap-btns">` +
            `<button type="button" class="cu-hud-act is-danger" data-hud-decision="deny" data-token="${escapeHtml(card.token)}">${zh ? '拒绝' : 'Deny'}</button>` +
            `<button type="button" class="cu-hud-act is-primary" data-hud-decision="allow_once" data-token="${escapeHtml(card.token)}"${isVisual ? ' disabled' : ''}>${zh ? '允许一次' : 'Allow'}</button>` +
            sessBtn +
            `</div>`;
          hudApproval.querySelectorAll('.cu-visual-target img').forEach(img => {
            const enable = () => {
              const btn = hudApproval.querySelector('[data-hud-decision="allow_once"]');
              if (btn && img.naturalWidth > 0) btn.disabled = false;
            };
            if (img.complete) enable();
            else img.addEventListener('load', enable, { once: true });
          });
          hudApproval.querySelectorAll('[data-hud-decision]').forEach(btn => {
            btn.addEventListener('click', () => {
              const tok = btn.dataset.token;
              const dec = btn.dataset.hudDecision;
              const cb = hudApproval.querySelector(`.cu-hud-extra-cb[data-token="${tok}"]`);
              void submitComputerApproval(tok, dec, cb ? !!cb.checked : false);
            });
          });
        }
      }
    }
    if (pickerWrap && hudPicker) {
      const showQuickPicker = !hudState.app && !pendingList.length && Array.isArray(hudState.windows) && hudState.windows.length > 0;
      pickerWrap.hidden = !showQuickPicker;
      if (showQuickPicker) {
        const curVal = hudPicker.value || '';
        hudPicker.innerHTML = `<option value="">${escapeHtml(zh ? '选择要操控的窗口…' : 'Select window…')}</option>` +
          hudState.windows.slice(0, 30).map(w => {
            const lbl = `${w.app || 'App'}${w.title ? ' — ' + w.title.slice(0, 28) : ''}`;
            return `<option value="${w.hwnd}">${escapeHtml(lbl)}</option>`;
          }).join('');
        if (curVal) hudPicker.value = curVal;
      }
    }
    if (pauseBtn) {
      const isPaused = stKey.startsWith('paused') || stKey === 'awaiting_user_auth';
      pauseBtn.textContent = isPaused ? (zh ? '恢复' : 'Resume') : (zh ? '暂停' : 'Pause');
      pauseBtn.dataset.action = isPaused ? 'resume' : 'pause';
    }
    if (emergBtn) {
      emergBtn.textContent = hudState.emergencyStopped ? (zh ? '解除' : 'Reset') : (zh ? '急停' : 'Stop');
      emergBtn.dataset.stopped = String(!!hudState.emergencyStopped);
    }
  }

  function startHudPolling() {
    if (hudPollTimer || typeof setInterval !== 'function') return;
    hudPollTimer = setInterval(() => {
      if (!hudState.active && !hudState.visible) {
        stopHudPolling();
        return;
      }
      void refreshComputerPanel(false);
    }, 900);
  }

  function stopHudPolling() {
    if (hudPollTimer && typeof clearInterval === 'function') {
      clearInterval(hudPollTimer);
    }
    hudPollTimer = null;
  }

  function showFloatingHud(force = false) {
    if (force) hudState.dismissed = false;
    if (hudState.dismissed && !force) return;
    hudState.visible = true;
    renderFloatingHud();
  }

  function hideFloatingHud(userDismissed = true) {
    hudState.visible = false;
    if (userDismissed) hudState.dismissed = true;
    renderFloatingHud();
  }

  function bindHudDrag() {
    if (typeof document === 'undefined' || typeof window === 'undefined') return;
    const hud = document.getElementById('cuFloatingHud');
    const handle = document.getElementById('cuHudDragHandle');
    if (!hud || !handle) return;
    window.addEventListener?.('resize', () => clampHud(hud));
    if (window.ResizeObserver) {
      const observer = new window.ResizeObserver(() => clampHud(hud));
      const sidebar = document.getElementById('sidebar');
      if (sidebar) observer.observe(sidebar);
      observer.observe(hud);
    }
    handle.addEventListener('dblclick', ev => {
      if (ev.target?.closest?.('button')) return;
      for (const prop of ['left','top','right','bottom']) hud.style[prop] = '';
      clampHud(hud);
    });
    let dragging = false;
    let startX = 0, startY = 0, origLeft = 0, origTop = 0;
    handle.addEventListener('pointerdown', (ev) => {
      if (ev.button !== 0 || ev.target?.closest?.('button')) return;
      const rect = hud.getBoundingClientRect();
      dragging = true;
      startX = ev.clientX;
      startY = ev.clientY;
      origLeft = rect.left;
      origTop = rect.top;
      hud.style.right = 'auto';
      hud.style.bottom = 'auto';
      hud.style.left = `${origLeft}px`;
      hud.style.top = `${origTop}px`;
      hud.classList?.add?.('is-dragging');
      handle.setPointerCapture?.(ev.pointerId);
    });
    handle.addEventListener('pointermove', (ev) => {
      if (!dragging) return;
      const w = hud.offsetWidth || 320;
      const h = hud.offsetHeight || 220;
      const maxX = Math.max(8, (window.innerWidth || 1280) - w - 8);
      const maxY = Math.max(8, (window.innerHeight || 800) - h - 8);
      const nextX = Math.max(8, Math.min(maxX, origLeft + (ev.clientX - startX)));
      const nextY = Math.max(8, Math.min(maxY, origTop + (ev.clientY - startY)));
      hud.style.left = `${nextX}px`;
      hud.style.top = `${nextY}px`;
      clampHud(hud);
    });
    const endDrag = () => {
      if (!dragging) return;
      dragging = false;
      hud.classList?.remove?.('is-dragging');
    };
    handle.addEventListener('pointerup', endDrag);
    handle.addEventListener('pointercancel', endDrag);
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
    if (stKey === 'running' && sess.task_active === false) {
      stateBadge.textContent = zh ? '已授权 · 待命' : 'Authorized · Ready';
    }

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

    // Preview image (C03 + C19 privacy-redacted) + live AI cursor overlay
    const cur = status?.cursor || sess.cursor || null;
    if (previewWrap) {
      const prev = status?.latest_preview;
      if (prev && prev.url) {
        const maskNote = prev.redacted_regions > 0
          ? (zh ? `已遮挡 ${prev.redacted_regions} 处隐私区` : `${prev.redacted_regions} privacy masks`)
          : (zh ? '未检测到遮挡区域，请核对预览' : 'No masks applied. Check the preview.');
        let curHtml = '';
        if (cur && typeof cur.rel_x === 'number' && typeof cur.rel_y === 'number') {
          const lx = Math.max(2, Math.min(98, cur.rel_x * 100)).toFixed(1);
          const ty = Math.max(2, Math.min(98, cur.rel_y * 100)).toFixed(1);
          curHtml = `<div class="cu-hud-cursor" style="left:${lx}%;top:${ty}%" aria-hidden="true">` +
            `<svg class="cu-hud-cursor-svg" width="16" height="20" viewBox="0 0 18 22" fill="none">` +
            `<path d="M2 1.8L15.6 11.4L9.7 12.6L12.5 19.2L9.7 20.4L6.9 13.7L2.6 17.5V1.8Z" fill="#2563EB" stroke="#FFFFFF" stroke-width="1.6" stroke-linejoin="round"/></svg></div>`;
        }
        previewWrap.innerHTML =
          `<div class="cu-preview-stage">` +
          `<img class="cu-preview-img" src="${escapeHtml(prev.url)}?t=${Math.floor(prev.created_at || Date.now())}" alt="授权窗口预览">` +
          curHtml +
          `</div>` +
          `<div class="cu-preview-meta"><span>${escapeHtml(prev.app || '')} · ${prev.width}×${prev.height}</span><span>${escapeHtml(maskNote)}</span></div>`;
      } else {
        previewWrap.innerHTML = `<div class="cu-preview-empty">${escapeHtml(zh ? '授权指定窗口后，此处显示隐私脱敏预览' : 'Authorize a window to inspect a privacy-redacted preview')}</div>`;
      }
    }

    // Sync Floating Live Mini-Window HUD + Native macOS PiP HUD
    const serverActive = sess.task_active === true;
    const effectiveActive = serverActive || (hudState.active && stKey !== 'emergency_stopped');
    hudState.state = (stKey === 'idle' && effectiveActive) ? 'running' : stKey;
    hudState.emergencyStopped = !!status?.emergency_stopped;
    if (typeof sess.task_active === 'boolean') {
      if (sess.task_active || stKey !== 'idle') hudState.active = sess.task_active;
    }
    if (sess.authorized_app) hudState.app = sess.authorized_app;
    else if (stKey === 'idle' && !hudState.active) hudState.app = '';
    if (typeof sess.authorized_title === 'string' && (sess.authorized_title || !hudState.active)) {
      hudState.windowTitle = sess.authorized_title;
    }
    const prev = status?.latest_preview;
    if (prev && prev.url) {
      hudState.previewUrl = prev.url;
      hudState.previewTs = prev.created_at || Date.now();
      hudState.previewW = prev.width || 0;
      hudState.previewH = prev.height || 0;
    } else if (stKey === 'idle' && !hudState.active) {
      hudState.previewUrl = '';
      hudState.previewW = 0;
      hudState.previewH = 0;
    }
    if (cur) hudState.cursor = cur;
    else if (stKey === 'idle' && !hudState.active) hudState.cursor = null;
    if (Array.isArray(status?.pending_approvals)) {
      hudState.pendingApprovals = status.pending_approvals;
      if (hudState.pendingApprovals.length) {
        hudState.collapsed = false;
        hudState.dismissed = false;
        hudState.visible = true;
      }
    }
    if (Array.isArray(windowsList)) {
      hudState.windows = windowsList;
    }
    if (hudState.active && !hudState.dismissed) {
      hudState.visible = true;
      startHudPolling();
    } else if (!hudState.active) {
      stopHudPolling();
    }
    renderFloatingHud();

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
          const point = c.visual_target;
          const visual = c.action === 'visual_click';
          const marker = visual && /^[a-f0-9]{14}$/.test(point?.shot_id) &&
            [point.x, point.y].every(n => Number.isInteger(n) && n > 0 && n < 1000)
            ? `<div class="cu-visual-target"><img alt="${zh ? '待确认的点击位置' : 'Proposed click'}" src="/api/computer/screenshots/${point.shot_id}">` +
              `<i style="left:${point.x / 10}%;top:${point.y / 10}%" aria-hidden="true"></i></div>`
            : '';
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
            marker +
            extraCheck +
            `<div class="cu-ap-actions">` +
            `<button type="button" class="cu-btn is-danger" data-cu-decision="deny" data-token="${escapeHtml(c.token)}">${zh ? '拒绝' : 'Deny'}</button>` +
            `<button type="button" class="cu-btn is-primary" data-cu-decision="allow_once" data-token="${escapeHtml(c.token)}" ${visual ? 'disabled' : ''}>${zh ? '允许一次' : 'Allow Once'}</button>` +
            sessionBtn +
            `</div></div>`;
        }).join('');
        approvalBox.querySelectorAll('.cu-visual-target img').forEach(img => {
          const enable = () => {
            const button = img.closest('.cu-ap-card')?.querySelector('[data-cu-decision="allow_once"]');
            if (button && img.naturalWidth > 0) button.disabled = false;
          };
          if (img.complete) enable();
          else img.addEventListener('load', enable, {once:true});
        });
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

  let refreshSeq = 0;
  async function refreshComputerPanel(loadWindows = false) {
    const seq = ++refreshSeq;
    const cid = activeCid();
    try {
      const reqs = [fetch('/api/computer/status?conversation_id=' + encodeURIComponent(cid)).then(r => r.ok ? r.json() : null)];
      if (loadWindows) {
        reqs.push(fetch('/api/computer/windows').then(r => r.ok ? r.json() : { windows: [] }));
      }
      const [st, winData] = await Promise.all(reqs);
      if (st && seq === refreshSeq && cid === activeCid()) renderComputerPanel(st, winData?.windows);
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
      bindHudDrag();
      const requestPreview = async () => {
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
      };
      const togglePause = async (btnEl) => {
        const act = btnEl?.dataset?.action === 'resume' ? 'resume' : 'pause';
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
      };
      const triggerTakeover = async () => {
        await fetch('/api/computer/takeover', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ conversation_id: activeCid() }),
        }).catch(() => {});
        await refreshComputerPanel(false);
      };
      const handleEmergencyClick = async (btnEl, srcLabel) => {
        if (btnEl?.dataset?.stopped === 'true') {
          await fetch('/api/computer/emergency-stop/reset', { method: 'POST' }).catch(() => {});
          await refreshComputerPanel(false);
        } else {
          await triggerEmergencyStop(srcLabel);
        }
      };

      document.getElementById('cuRefreshWinsBtn')?.addEventListener('click', () => void refreshComputerPanel(true));
      document.getElementById('cuAuthorizeBtn')?.addEventListener('click', async () => {
        const picker = document.getElementById('cuWindowPicker');
        const hwnd = Number(picker?.value || 0);
        if (!hwnd) {
          if (typeof toast === 'function') toast(isZh() ? '请先在列表中选择一个窗口' : 'Select a window first', 'inf');
          return;
        }
        if (typeof ensureConversationId === 'function') ensureConversationId();
        try {
          const r = await fetch('/api/computer/authorize', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ conversation_id: activeCid(), hwnd, purpose: '右侧 Computer 面板授权窗口' }),
          });
          const d = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(d.detail || '授权失败');
          showFloatingHud(true);
          await refreshComputerPanel(false);
        } catch (e) {
          if (typeof toast === 'function') toast(e.message, 'err');
        }
      });
      document.getElementById('cuPreviewBtn')?.addEventListener('click', () => void requestPreview());
      document.getElementById('cuHudToggleBtn')?.addEventListener('click', () => {
        if (hudState.visible) hideFloatingHud(true);
        else {
          showFloatingHud(true);
          void refreshComputerPanel(false);
        }
      });
      document.getElementById('cuPauseBtn')?.addEventListener('click', (ev) => void togglePause(ev.currentTarget));
      document.getElementById('cuTakeoverBtn')?.addEventListener('click', () => void triggerTakeover());
      document.getElementById('cuStopBtn')?.addEventListener('click', async () => {
        stopHudPolling();
        hudState.active = false;
        await fetch('/api/computer/stop', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ conversation_id: activeCid() }),
        }).catch(() => {});
        hideFloatingHud(false);
        await refreshComputerPanel(false);
      });
      document.getElementById('cuEmergencyBtn')?.addEventListener('click', (ev) => void handleEmergencyClick(ev.currentTarget, '点击右侧 Computer 面板紧急停止按钮'));

      // Floating Mini-Window HUD controls
      document.getElementById('cuHudAuthorizeBtn')?.addEventListener('click', async () => {
        const picker = document.getElementById('cuHudWindowPicker');
        const hwnd = Number(picker?.value || 0);
        if (!hwnd) {
          if (typeof toast === 'function') toast(isZh() ? '请先在下拉框中选择一个窗口' : 'Select a window first', 'inf');
          return;
        }
        if (typeof ensureConversationId === 'function') ensureConversationId();
        try {
          const r = await fetch('/api/computer/authorize', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ conversation_id: activeCid(), hwnd, purpose: '悬浮小窗快捷授权窗口' }),
          });
          const d = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(d.detail || '授权失败');
          await refreshComputerPanel(false);
        } catch (e) {
          if (typeof toast === 'function') toast(e.message, 'err');
        }
      });
      document.getElementById('cuQuickPrompts')?.addEventListener('click', (ev) => {
        const chip = ev.target.closest?.('[data-cu-prompt]');
        if (!chip) return;
        const prompt = chip.dataset.cuPrompt || '';
        const input = document.getElementById('userInput');
        if (!prompt || !input) return;
        input.value = prompt;
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.focus();
        document.getElementById('sendBtn')?.click();
      });
      document.getElementById('cuHudCollapseBtn')?.addEventListener('click', () => {
        globalThis.clearTimeout?.(collapseTimer);
        hudState.collapsed = !hudState.collapsed;
        renderFloatingHud();
      });
      document.getElementById('cuHudPanelBtn')?.addEventListener('click', () => {
        globalThis.ccodeShowComputer?.();
        void refreshComputerPanel(false);
      });
      document.getElementById('cuHudCloseBtn')?.addEventListener('click', () => hideFloatingHud(true));
      document.getElementById('cuHudRefreshBtn')?.addEventListener('click', () => void requestPreview());
      document.getElementById('cuHudPauseBtn')?.addEventListener('click', (ev) => void togglePause(ev.currentTarget));
      document.getElementById('cuHudTakeoverBtn')?.addEventListener('click', () => void triggerTakeover());
      document.getElementById('cuHudEmergencyBtn')?.addEventListener('click', (ev) => void handleEmergencyClick(ev.currentTarget, '点击悬浮小窗紧急停止按钮'));
    });
  }

  globalThis.ccodeShowComputer = () => {
    const panel = document.getElementById('rightbar');
    if (!panel) return;
    if (!panel.classList.contains('open')) {
      panel.dataset.activeTab = 'computer';
      openRightbar();
    } else activateRightbarTab('computer');
  };
  globalThis.ccodeResetComputerPanel = () => {
    ++refreshSeq;
    stopHudPolling();
    hudState.active = false;
    hudState.visible = false;
    hudState.dismissed = false;
    hudState.app = '';
    hudState.windowTitle = '';
    hudState.step = '';
    hudState.previewUrl = '';
    hudState.previewTs = 0;
    hudState.previewW = 0;
    hudState.previewH = 0;
    hudState.cursor = null;
    hudState.pendingApprovals = [];
    lastHudImgSrc = '';
    lastHudApprovalSig = '';
    const share = document.getElementById('cuShareImage');
    const label = document.getElementById('cuTaskStatus');
    const picker = document.getElementById('cuWindowPicker');
    if (share) share.checked = false;
    if (picker) picker.value = '';
    if (label) label.textContent = isZh() ? '选择窗口并授权后，在对话中描述要完成的操作。' :
      'Authorize a window and describe your task in chat.';
    renderComputerPanel({}, []);
    const bar = document.getElementById('rightbar');
    if (bar?.classList.contains('open') && bar.dataset.activeTab === 'computer') void refreshComputerPanel(true);
  };
  globalThis.ccodeComputerProgress = (event, cid) => {
    if (activeCid() !== cid) return;
    const label = document.getElementById('cuTaskStatus');
    const share = document.getElementById('cuShareImage');
    if (label) label.textContent = event.summary;
    if (share) share.checked = false;

    const phase = String(event.phase || '');
    if (['auto_mode', 'launch', 'authorize', 'observe'].includes(phase)) {
      hudState.dismissed = false;
    }
    hudState.step = event.summary || hudState.step;
    if (event.app) hudState.app = event.app;
    if (typeof event.window_title === 'string') hudState.windowTitle = event.window_title;
    if (event.state) hudState.state = event.state;
    if (event.preview_url) {
      hudState.previewUrl = event.preview_url;
      hudState.previewTs = event.preview_ts || Date.now();
      if (event.preview_width) hudState.previewW = event.preview_width;
      if (event.preview_height) hudState.previewH = event.preview_height;
    }
    if (event.cursor) hudState.cursor = event.cursor;
    if (Array.isArray(event.pending_approvals)) {
      hudState.pendingApprovals = event.pending_approvals;
      if (hudState.pendingApprovals.length) {
        hudState.collapsed = false;
        hudState.dismissed = false;
      }
    }

    if (phase === 'end') {
      hudState.active = false;
      hudState.pendingApprovals = [];
      stopHudPolling();
      if (!hudState.dismissed && (hudState.previewUrl || hudState.app)) hudState.visible = true;
      renderFloatingHud();
      void refreshComputerPanel(false);
    } else {
      hudState.active = true;
      if (!hudState.dismissed) {
        hudState.visible = true;
        startHudPolling();
      }
      renderFloatingHud();
      if (phase === 'authorize' && !event.app) {
        void refreshComputerPanel(true);
      } else if (['authorize', 'approval', 'preview', 'verified', 'planning', 'execute', 'switch'].includes(phase)) {
        void refreshComputerPanel(false);
      }
    }
  };
  globalThis.ccodeComputerHudShow = () => showFloatingHud(true);
  globalThis.ccodeComputerHudHide = () => hideFloatingHud(true);
  globalThis.ccodeComputerHudState = () => ({ ...hudState, cursor: hudState.cursor ? { ...hudState.cursor } : null });
  globalThis.ccodeRenderComputerPanel = renderComputerPanel;
  globalThis.ccodeRefreshComputerPanel = refreshComputerPanel;
  globalThis.ccodeComputerEmergencyStop = triggerEmergencyStop;
  globalThis.ccodeIsEmergencyStopKey = isEmergencyStopKey;
})();
