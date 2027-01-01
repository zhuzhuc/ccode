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
    click_point: { zh: '点击', en: 'Click' },
    visual_click: { zh: '点击', en: 'Click' },
    type_text: { zh: '输入', en: 'Type' },
    type_point: { zh: '输入', en: 'Type' },
    scroll: { zh: '滚动', en: 'Scroll' },
    hotkey: { zh: '快捷键', en: 'Hotkey' },
    drag_drop: { zh: '拖放', en: 'Drag' },
    preview: { zh: '观察', en: 'Inspect' },
    move: { zh: '移动', en: 'Move' },
  };

  const ERROR_CATEGORY_LABELS = {
    permission_missing: { zh: '权限缺失', en: 'Permission Missing' },
    target_closed: { zh: '目标已关闭', en: 'Target Closed' },
    model_offline: { zh: '模型不可用', en: 'Model Offline' },
    quota_limit: { zh: '额度受限', en: 'Quota Limit' },
    action_unconfirmed: { zh: '结果待确认', en: 'Action Unconfirmed' },
  };

  const STAGE_TIMING_LABELS = [
    ['queue_ms', '队列', 'Queue'],
    ['window_ms', '窗口', 'Win'],
    ['controls_ms', '控件', 'Ctrl'],
    ['capture_ms', '截图', 'Cap'],
    ['first_frame_ms', '首帧', '1stFrame'],
    ['plan_ms', '规划', 'Plan'],
    ['model_ms', '模型', 'Model'],
    ['exec_ms', '执行', 'Exec'],
    ['verification_ms', '校验', 'Verify'],
  ];

  const IMAGE_PROVIDERS = new Set(['ollama', 'custom', 'openai', 'codex', 'gemini', 'claude']);

  const hudState = {
    visible: false,
    dismissed: false,
    manualOpen: false,
    controlsVisible: false,
    hovered: false,
    focused: false,
    active: false,
    state: 'idle',
    lastOutcome: '',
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

  const submittingApprovals = new Set();
  const trackedCuApprovalTokens = new Set();
  function syncCuApprovalTracking(cards, cid) {
    const active = new Set(
      (Array.isArray(cards) ? cards : [])
        .filter(c => c && c.status === 'pending' && c.token && (!c.conversation_id || c.conversation_id === cid))
        .map(c => String(c.token))
    );
    for (const tok of [...trackedCuApprovalTokens]) {
      if (!active.has(tok)) {
        trackedCuApprovalTokens.delete(tok);
        globalThis.ccodeTrackApprovalWait?.end?.('cu:' + tok, 'computer');
      }
    }
    for (const tok of active) {
      if (!trackedCuApprovalTokens.has(tok)) {
        trackedCuApprovalTokens.add(tok);
        globalThis.ccodeTrackApprovalWait?.begin?.('computer', 'cu:' + tok);
      }
    }
  }
  async function submitComputerApproval(token, decision, extraConfirmed = false) {
    if (!token || submittingApprovals.has(token)) return false;
    submittingApprovals.add(token);
    if (trackedCuApprovalTokens.delete(String(token))) {
      globalThis.ccodeTrackApprovalWait?.end?.('cu:' + String(token), 'computer');
    }
    const epoch = conversationEpoch;
    const cid = activeCid();
    try {
      const r = await fetch('/api/computer/approval', {
        method: 'POST', signal: requestSignal(),
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token, decision, extra_confirmed: !!extraConfirmed }),
      });
      const d = await r.json().catch(() => null);
      if (!r.ok || d?.ok !== true) throw new Error(d?.detail || (isZh() ? '审批未确认，请核对状态' : 'Approval not confirmed. Check status.'));
      return true;
    } catch (e) {
      if (epoch === conversationEpoch && cid === activeCid() && typeof toast === 'function') toast(e.message, 'err');
      return false;
    } finally {
      if (epoch === conversationEpoch && cid === activeCid()) await refreshComputerPanel(false);
      submittingApprovals.delete(token);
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

  function syncShareImageAvailability() {
    if (typeof document === 'undefined') return;
    const share = document.getElementById('cuShareImage');
    const wrap = document.getElementById('cuShareImageWrap') || share?.closest?.('label');
    const textEl = document.getElementById('cuShareImageText');
    if (!share) return;
    const prov = String(typeof selectedProvider === 'string' ? selectedProvider : (document.getElementById('providerSelect')?.value || '')).trim().toLowerCase();
    const supported = !prov || IMAGE_PROVIDERS.has(prov);
    const zh = isZh();
    share.disabled = !supported;
    if (!supported) share.checked = false;
    wrap?.classList?.toggle?.('is-disabled', !supported);
    if (textEl) {
      textEl.textContent = supported
        ? (zh ? '下次桌面任务允许发送目标窗口脱敏截图给模型' : 'Allow sharing redacted target-window screenshots on next desktop task')
        : (zh ? '当前模型通道不支持图片输入（仅本机预览）' : 'Current model channel does not accept images (local preview only)');
    }
  }

  function displayCursor() {
    const marker = hudState.pendingApprovals?.find(card => card.visual_target)?.visual_target;
    if (marker && hudState.previewUrl?.endsWith('/' + marker.shot_id)) {
      return {rel_x: marker.x / 1000, rel_y: marker.y / 1000, action: 'planned'};
    }
    return hudState.cursor;
  }

  function positionCursor(img, cursor, cur, iw = hudState.previewW, ih = hudState.previewH) {
    // Match object-fit: contain, including horizontal and vertical letterboxing.
    const w = img?.clientWidth, h = img?.clientHeight;
    iw ||= img?.naturalWidth;
    ih ||= img?.naturalHeight;
    const scale = w && h && iw && ih ? Math.min(w / iw, h / ih) : 0;
    const percent = (x, fraction) => (50 + (Math.max(0, Math.min(1, x)) - 0.5) * fraction * 100).toFixed(1) + '%';
    cursor.style.left = percent(cur.rel_x, scale ? iw * scale / w : 1);
    cursor.style.top = percent(cur.rel_y, scale ? ih * scale / h : 1);
  }

  function syncNativeHud() {
    if (typeof window === 'undefined' || typeof window.ccodeNative?.updateComputerHud !== 'function') return;
    const stKey = hudState.emergencyStopped ? 'emergency_stopped' : (hudState.state || 'idle');
    const stMeta = STATE_META[stKey] || STATE_META.idle;
    try {
      window.ccodeNative.updateComputerHud({
        visible: !!hudState.visible,
        active: !!hudState.active,
        minimal: true,
        state: stKey,
        stateLabel: isZh() ? stMeta.zh : stMeta.en,
        app: hudState.app || 'Computer Use',
        windowTitle: hudState.windowTitle || '',
        step: hudState.step || '',
        previewUrl: hudState.previewUrl || '',
        previewTs: hudState.previewTs || 0,
        previewWidth: hudState.previewW || 0,
        previewHeight: hudState.previewH || 0,
        cursor: displayCursor(),
        conversationId: activeCid(),
        emergencyStopped: !!hudState.emergencyStopped,
      });
    } catch {}
  }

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

  function syncHudControlsVisibility() {
    if (typeof document === 'undefined') return;
    const hud = document.getElementById('cuFloatingHud');
    const controls = document.getElementById('cuHudControls');
    const show = Boolean(hudState.visible && (hudState.hovered || hudState.focused));
    hudState.controlsVisible = show;
    if (hud) {
      if (hud.dataset) hud.dataset.controls = show ? 'visible' : 'hidden';
      hud.classList?.toggle?.('is-controls-visible', show);
    }
    if (controls) controls.hidden = !show;
  }

  // Windows uses screen coordinates, independently of the scaled preview.
  let desktopKey = '';
  let clickTimer;
  function syncDesktopCursor() {
    const send = typeof window !== 'undefined' && window.ccodeNative?.updateComputerCursor;
    if (typeof send !== 'function') return;
    const cur = hudState.cursor;
    const show = hudState.visible && hudState.active && !hudState.emergencyStopped
      && hudState.state === 'running' && Number.isFinite(cur?.x) && Number.isFinite(cur?.y);
    const key = show ? [activeCid(), generation, cur.seq, cur.x, cur.y].join('/') : '';
    if (desktopKey === key) return;
    desktopKey = key;
    if (clickTimer) clearTimeout(clickTimer);
    if (!show) return send(null);
    const animate = cur.action !== 'preview' && !window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    const pointer = {animate, workerId:'chat', label:'Ccode', color:'#3454DB', x:cur.x, y:cur.y, action:'move'};
    if (['click', 'visual_click', 'click_point'].includes(cur.action)) {
      send({...pointer, action:'click', label:'Click'});
      clickTimer = setTimeout(() => {
        if (desktopKey === key) send(pointer);
      }, 520);
    } else send(pointer);
  }

  function renderFloatingHud() {
    syncDesktopCursor();
    syncNativeHud();
    if (typeof document === 'undefined') return;
    const hud = document.getElementById('cuFloatingHud');
    if (!hud) return;
    const delegatedToNative = typeof window !== 'undefined' && !!window.ccodeNative?.hasNativeComputerHud;
    hud.hidden = delegatedToNative || !hudState.visible;
    if (delegatedToNative || !hudState.visible) {
      hudState.hovered = false;
      hudState.focused = false;
      hudState.controlsVisible = false;
      syncHudControlsVisibility();
      return;
    }
    window.requestAnimationFrame?.(() => clampHud(hud));

    const zh = isZh();
    const stKey = hudState.emergencyStopped ? 'emergency_stopped' : (hudState.state || 'idle');
    const imgEl = document.getElementById('cuHudImg');
    const emptyEl = document.getElementById('cuHudEmpty');
    const cursorEl = document.getElementById('cuHudCursor');
    const rippleEl = document.getElementById('cuHudRipple');
    const pauseBtn = document.getElementById('cuHudPauseBtn');
    const takeoverBtn = document.getElementById('cuHudTakeoverBtn');
    const stopBtn = document.getElementById('cuHudEmergencyBtn');

    hud.setAttribute?.('aria-label', hudState.app
      ? (zh ? `${hudState.app} 窗口预览` : `${hudState.app} window preview`)
      : (zh ? 'Computer Use 窗口预览' : 'Computer Use window preview'));

    if (imgEl && emptyEl) {
      emptyEl.classList?.toggle?.('has-position', !!hudState.cursor);
      if (emptyEl.dataset) emptyEl.dataset.caption = zh ? '操作位置示意 · 未显示截图' : 'Pointer only · No screenshot';
      if (hudState.previewUrl) {
        const nextSrc = hudState.previewUrl.startsWith('data:')
          ? hudState.previewUrl
          : `${hudState.previewUrl}?t=${Math.floor(hudState.previewTs || Date.now())}`;
        if (nextSrc !== lastHudImgSrc) {
          imgEl.onload = () => {
            const cur = displayCursor();
            if (cur && cursorEl && !imgEl.hidden) positionCursor(imgEl, cursorEl, cur);
          };
          imgEl.onerror = () => {
            if (cursorEl) cursorEl.hidden = true;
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
      }
    }
    if (cursorEl) {
      const cur = displayCursor();
      const planned = cur?.action === 'planned';
      cursorEl.classList?.toggle?.('is-planned', planned);
      cursorEl.title = planned ? (zh ? '计划落点，尚未点击' : 'Planned target') : (zh ? '当前操作位置' : 'Current position');
      if (cur && !imgEl?.hidden && Number.isFinite(cur.rel_x) && Number.isFinite(cur.rel_y)) {
        cursorEl.hidden = false;
        positionCursor(imgEl, cursorEl, cur);
        const seq = Number(cur.seq || 0);
        if (rippleEl && seq > 0 && seq !== hudState.lastRippleSeq) {
          hudState.lastRippleSeq = seq;
          rippleEl.classList?.remove?.('is-pop');
          if (['click', 'visual_click', 'click_point', 'double_click', 'right_click'].includes(cur.action)) {
            void rippleEl.offsetWidth;
            rippleEl.classList?.add?.('is-pop');
          }
        }
      } else {
        cursorEl.hidden = true;
      }
    }
    if (pauseBtn) {
      const isPaused = stKey.startsWith('paused') || stKey === 'awaiting_user_auth';
      pauseBtn.textContent = isPaused ? (zh ? '恢复' : 'Resume') : (zh ? '暂停' : 'Pause');
      pauseBtn.dataset.action = isPaused ? 'resume' : 'pause';
    }
    if (takeoverBtn) {
      takeoverBtn.textContent = zh ? '接管' : 'Take over';
    }
    if (stopBtn) {
      stopBtn.textContent = hudState.emergencyStopped ? (zh ? '解除' : 'Reset') : (zh ? '停止' : 'Stop');
      stopBtn.dataset.stopped = String(!!hudState.emergencyStopped);
    }
    syncHudControlsVisibility();
  }

  function isPageHidden() {
    if (typeof document !== 'undefined' && document.hidden) return true;
    return Boolean(globalThis.CCodeIdleManager?.isHidden?.());
  }

  function startHudPolling() {
    if (hudPollTimer || typeof setInterval !== 'function') return;
    if (isPageHidden()) return;
    hudPollTimer = setInterval(() => {
      if (!hudState.active || isPageHidden()) {
        stopHudPolling();
        return;
      }
      if (typeof document !== 'undefined' && document.hidden) return;
      if (!pendingStatus) void refreshComputerPanel(false);
    }, 900);
  }

  function stopHudPolling() {
    if (hudPollTimer && typeof clearInterval === 'function') {
      clearInterval(hudPollTimer);
    }
    hudPollTimer = null;
  }

  function handleHudVisibilityChange() {
    if (isPageHidden()) {
      stopHudPolling();
    } else if (hudState.active && !hudState.dismissed) {
      startHudPolling();
      if (!pendingStatus) void refreshComputerPanel(false);
    }
  }

  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    document.addEventListener('visibilitychange', handleHudVisibilityChange);
  }

  function showFloatingHud(force = false, { manual = false } = {}) {
    if (force) hudState.dismissed = false;
    if (manual) hudState.manualOpen = true;
    if (hudState.dismissed && !force) return;
    hudState.visible = true;
    renderFloatingHud();
  }

  function hideFloatingHud(userDismissed = true) {
    hudState.visible = false;
    hudState.manualOpen = false;
    hudState.hovered = false;
    hudState.focused = false;
    hudState.controlsVisible = false;
    if (userDismissed) hudState.dismissed = true;
    renderFloatingHud();
  }

  function bindHudInteractions() {
    if (typeof document === 'undefined' || typeof window === 'undefined') return;
    const hud = document.getElementById('cuFloatingHud');
    const handle = document.getElementById('cuHudStage') || hud;
    if (!hud || !handle) return;
    window.addEventListener?.('resize', () => clampHud(hud));
    const image = document.getElementById('cuHudImg');
    if (image && typeof ResizeObserver !== 'undefined') {
      new ResizeObserver(() => {
        const cur = displayCursor(), cursor = document.getElementById('cuHudCursor');
        if (cur && cursor && !image.hidden) positionCursor(image, cursor, cur);
      }).observe(image);
    }
    if (window.ResizeObserver) {
      const observer = new window.ResizeObserver(() => clampHud(hud));
      const sidebar = document.getElementById('sidebar');
      if (sidebar) observer.observe(sidebar);
      observer.observe(hud);
    }
    hud.addEventListener('mouseenter', () => {
      hudState.hovered = true;
      syncHudControlsVisibility();
    });
    hud.addEventListener('mouseleave', () => {
      hudState.hovered = false;
      syncHudControlsVisibility();
    });
    hud.addEventListener('focusin', () => {
      hudState.focused = true;
      syncHudControlsVisibility();
    });
    hud.addEventListener('focusout', (ev) => {
      const next = ev?.relatedTarget;
      if (!next || !hud.contains?.(next)) {
        hudState.focused = false;
        syncHudControlsVisibility();
      }
    });
    hud.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && !ev.shiftKey && !ev.metaKey && !ev.ctrlKey) {
        hudState.hovered = false;
        hudState.focused = false;
        syncHudControlsVisibility();
        hud.blur?.();
      }
    });
    handle.addEventListener('dblclick', ev => {
      if (pinned || ev.target?.closest?.('button')) return;
      for (const prop of ['left','top','right','bottom']) hud.style[prop] = '';
      clampHud(hud);
    });
    let dragging = false;
    let startX = 0, startY = 0, origLeft = 0, origTop = 0;
    handle.addEventListener('pointerdown', (ev) => {
      if (pinned || ev.button !== 0 || ev.target?.closest?.('button')) return;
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
      const w = hud.offsetWidth || 312;
      const h = hud.offsetHeight || 195;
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

  let generation = -1;
  let checkpoint = null;
  let pinned = false;
  let lastDock = '';
  let diagnostic = {};

  function acceptWindow(next) {
    if (typeof next !== 'number') return true;
    if (next < generation) return false;
    if (next !== generation) {
      generation = next;
      lastHudImgSrc = '';
      Object.assign(hudState, {previewUrl: '', previewTs: 0, previewW: 0, previewH: 0,
        cursor: null, pendingApprovals: [], app: '', windowTitle: ''});
      const image = document.getElementById('cuHudImg');
      image?.removeAttribute?.('src');
      if (image) image.hidden = true;
      document.getElementById('cuPreviewWrap')?.replaceChildren?.();
    }
    return true;
  }

  function recoverTask(cp) {
    const input = document.getElementById('userInput');
    if ((typeof chatMode !== 'undefined' && chatMode !== 'agent')
        || (typeof selectedFileId !== 'undefined' && selectedFileId)
        || (typeof getSandboxMode === 'function' && getSandboxMode() !== 'computer_use')
        || globalThis.ccodeGetComposerMediaItems?.()?.length) {
      if (typeof toast === 'function') toast('请在原 Computer Use 会话中移除附件后继续。');
      return;
    }
    if (!input || input.value.trim() || typeof sendMessage !== 'function') {
      if (typeof toast === 'function') toast('请先处理输入框中的草稿。');
      return;
    }
    input.value = '@computer ' + (cp.recheck ? '重新查看结果 ' : '继续任务 ') + cp.id;
    void sendMessage();
  }

  function renderDock(cards, cp, active) {
    checkpoint = cp || null;
    const cid = activeCid();
    syncCuApprovalTracking(cards, cid);
    const dock = document.getElementById('cuConversationControls');
    if (!dock) return;
    const card = cards?.find(c => c.automatic && c.status === 'pending' && c.conversation_id === cid);
    const sig = JSON.stringify([cid, card?.token, cp, active, generation]);
    if (lastDock === sig) return;
    lastDock = sig;
    dock.replaceChildren();
    dock.hidden = !(card || cp || active);
    if (dock.hidden) return;
    const label = document.createElement('span');
    dock.append(label);
    function button(text, fn) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'cu-hud-act';
      b.textContent = text;
      b.onclick = async () => {
        if (cid !== activeCid() || sig !== lastDock) return;
        b.disabled = true;
        try { await fn(); } finally { b.disabled = false; }
      };
      dock.append(b);
    }
    const control = action => sendControl(action, cid);
    if (card) {
      const expiry = new Date(card.expires_at * 1000).toLocaleTimeString();
      label.textContent = [card.scope, card.window_title, card.purpose, card.data_destination, expiry + ' 前确认'].filter(Boolean).join(' · ');
      button('拒绝', () => submitComputerApproval(card.token, 'deny'));
      if (card.requires_extra_confirm || card.visual_target) {
        button('查看并确认', () => globalThis.ccodeShowComputer?.());
      } else {
        button('允许一次', () => submitComputerApproval(card.token, 'allow_once'));
        if (card.allow_task_scope) button('本任务允许同类操作', () => submitComputerApproval(card.token, 'allow_task'));
      }
    } else if (cp) {
      label.textContent = '已核对 ' + cp.verified + ' 步' + (cp.pending ? ' · 上一步结果待确认' : ' · 将重新观察窗口');
      if (!cp.pending || cp.recheck) button(cp.recheck ? '重新查看结果' : '继续任务', () => recoverTask(cp));
    } else {
      label.textContent = hudState.app || 'Computer Use';
      button('暂停', () => control('pause'));
    }
    button('我来处理', () => control('takeover'));
    button('停止', () => control('stop'));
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
    const tabBadge = document.getElementById('rbTabComputerCount');
    syncShareImageAvailability();
    if (!stateBadge) return;

    const zh = isZh();
    const sess = status?.session || {};
    if (sess.conversation_id && sess.conversation_id !== activeCid()) return;
    if (!acceptWindow(sess.generation)) return;
    if (status?.latest_preview?.created_at && status.latest_preview.created_at < hudState.previewTs) return;
    lastAuthorizedWindow = sess.authorized_hwnd || 0;
    const windowPicker = document.getElementById('cuWindowPicker');
    if (windowPicker && !windowPicker.value && lastAuthorizedWindow) {
      windowPicker.value = String(lastAuthorizedWindow);
    }
    diagnostic = status?.diagnostic || {};
    renderDock(status?.pending_approvals, sess.checkpoint, sess.task_active);
    renderRecoveryBar(status?.error || null);
    renderStageTimings(diagnostic?.duration_ms || null);
    const stKey = status?.emergency_stopped ? 'emergency_stopped' : (sess.state || 'idle');
    const meta = STATE_META[stKey] || STATE_META.idle;
    stateBadge.className = 'cu-state-badge' + (meta.cls ? ' ' + meta.cls : '');
    stateBadge.textContent = zh ? meta.zh : meta.en;
    if (stKey === 'running' && sess.task_active === false) {
      if (hudState.lastOutcome === 'failed') {
        stateBadge.className = 'cu-state-badge is-err';
        stateBadge.textContent = zh ? '任务未完成' : 'Incomplete';
      } else if (hudState.lastOutcome === 'cancelled') {
        stateBadge.className = 'cu-state-badge is-warn';
        stateBadge.textContent = zh ? '已停止' : 'Stopped';
      } else {
        stateBadge.textContent = zh ? '已授权 · 待命' : 'Authorized · Ready';
      }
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

    // Preview image (C03 + C19 + CU-07 privacy-redacted & share-scope badge) + live AI cursor overlay
    const cur = status?.cursor || sess.cursor || null;
    if (previewWrap) {
      const prev = status?.latest_preview;
      if (prev && prev.url) {
        const redactedCount = Number(prev.redacted_regions || 0);
        const maskNote = redactedCount > 0
          ? (zh ? `已遮挡 ${redactedCount} 处隐私区` : `${redactedCount} privacy masks`)
          : (zh ? '未检测到遮挡区域，请核对预览' : 'No masks applied. Check the preview.');
        const sharedBadge = prev.shared_with_model
          ? `<span class="cu-preview-badge is-shared">${escapeHtml(zh ? `已脱敏共享给模型（遮挡 ${redactedCount} 处）` : `Shared with Model (Redacted ${redactedCount})`)}</span>`
          : `<span class="cu-preview-badge is-local">${escapeHtml(zh ? '仅本地预览' : 'Local Preview Only')}</span>`;
        const ocrWarnHtml = prev.ocr_redaction_warning
          ? `<div class="cu-preview-warn">${escapeHtml(zh ? 'OCR 脱敏不可用，当前仅按控件遮挡，请核对画面' : 'OCR redaction unavailable (controls-only masking). Check preview.')}</div>`
          : '';
        const pointer = document.getElementById('cuHudCursor')?.querySelector?.('svg');
        const curHtml = pointer && Number.isFinite(cur?.rel_x) && Number.isFinite(cur?.rel_y)
          ? '<div class="cu-hud-cursor" hidden aria-hidden="true">' + pointer.outerHTML + '</div>' : '';
        previewWrap.innerHTML =
          `<div class="cu-preview-stage">` +
          `<img class="cu-preview-img" src="${escapeHtml(prev.url)}?t=${Math.floor(prev.created_at || Date.now())}" alt="授权窗口预览">` +
          curHtml +
          `</div>` +
          `<div class="cu-preview-badge-row">${sharedBadge}</div>` +
          ocrWarnHtml +
          `<div class="cu-preview-meta"><span>${escapeHtml(prev.app || '')} · ${prev.width}×${prev.height}</span><span>${escapeHtml(maskNote)}</span></div>`;
        const image = previewWrap.querySelector?.('.cu-preview-img');
        const cursor = previewWrap.querySelector?.('.cu-hud-cursor');
        if (image && cursor) {
          const place = () => {
            positionCursor(image, cursor, cur, prev.width, prev.height);
            cursor.hidden = false;
          };
          image.onload = place;
          if (image.complete && image.naturalWidth) place();
        }
      } else {
        previewWrap.innerHTML = `<div class="cu-preview-empty">${escapeHtml(zh ? '授权指定窗口后，此处显示隐私脱敏预览' : 'Authorize a window to inspect a privacy-redacted preview')}</div>`;
      }
    }

    // Sync Floating Live Mini-Window HUD + Native macOS PiP HUD
    const effectiveActive = !status?.emergency_stopped && (sess.task_active ?? hudState.active);
    hudState.state = (stKey === 'idle' && effectiveActive) ? 'running' : stKey;
    hudState.emergencyStopped = !!status?.emergency_stopped;
    hudState.active = effectiveActive;
    if (hudState.emergencyStopped) hudState.manualOpen = false;
    if (sess.authorized_app) hudState.app = sess.authorized_app;
    else if (stKey === 'idle' && !hudState.active) hudState.app = '';
    if (typeof sess.authorized_title === 'string' && (sess.authorized_title || !hudState.active)) {
      hudState.windowTitle = sess.authorized_title;
    }
    const prev = status?.latest_preview;
    if (prev && prev.url) {
      hudState.previewUrl = prev.url;
      hudState.previewTs = prev.created_at || 0;
      hudState.previewW = prev.width || 0;
      hudState.previewH = prev.height || 0;
    } else {
      hudState.previewTs = 0;
      hudState.previewUrl = '';
      hudState.previewW = 0;
      hudState.previewH = 0;
    }
    if (cur) hudState.cursor = cur;
    else hudState.cursor = null;
    if (Array.isArray(status?.pending_approvals)) {
      hudState.pendingApprovals = status.pending_approvals;
    }
    if (hudState.active && !hudState.dismissed) {
      hudState.visible = true;
      startHudPolling();
    } else if (!hudState.active) {
      stopHudPolling();
      if (!hudState.manualOpen) hudState.visible = false;
    }
    renderFloatingHud();

    // System OS permission summary (macOS TCC items/flags + Windows UAC/UIPI)
    if (permLine) {
      const perms = status?.system_permissions || {};
      const items = Array.isArray(perms.items) ? perms.items : [];
      const settings = document.getElementById('cuScreenSettings');
      if (settings) settings.hidden = true;
      const permission = id => {
        if (perms.error || perms.probe_errors?.includes(id)) return 'error';
        return perms[id] ?? items.find(it => it?.id === id)?.granted;
      };
      const label = value => {
        if (value === 'error') return zh ? '检测失败' : 'Check failed';
        if (typeof value !== 'boolean') return zh ? '待检测' : 'Not checked';
        return value ? (zh ? '已允许' : 'OK') : (zh ? '未授权' : 'Off');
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
        const ax = label(permission('accessibility'));
        const screen = permission('screen_recording');
        permLine.textContent = zh
          ? `系统权限（OS 确认）：辅助功能 ${ax} · 屏幕录制 ${label(screen)}`
          : `OS Permissions: Accessibility ${ax} · Screen ${label(screen)}`;
        if (perms.platform === 'macos' && screen === false) {
          if (perms.signing?.adhoc) permLine.textContent += zh
            ? ' · 临时签名，更新后可能需重新授权' : ' · Ad-hoc build: updates may require new consent';
          if (settings) {
            settings.textContent = zh ? '打开屏幕录制设置' : 'Open Screen Recording settings';
            settings.hidden = false;
          }
        }
      }
    }

    if (Array.isArray(windowsList)) renderWindows(windowsList, sess.authorized_hwnd);
    // Pending Approval Cards (action, scope, purpose, data_destination + deny/allow_once/allow_session)
    if (approvalBox) {
      const cards = status?.pending_approvals || [];
      if (!cards.length) {
        approvalBox.hidden = true;
        approvalBox.innerHTML = '';
        approvalBox._cuMarkup = '';
      } else {
        approvalBox.hidden = false;
        const markup = cards.map(c => {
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
        // Do not reset a checked confirmation or reload the image on each HUD tick.
        if (approvalBox._cuMarkup !== markup) {
          approvalBox._cuMarkup = markup;
          approvalBox.innerHTML = markup;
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
              await submitComputerApproval(token, decision, extraConfirmed);
            });
          });
        }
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

  function renderRecoveryBar(errorInfo) {
    if (typeof document === 'undefined') return;
    const bar = document.getElementById('cuRecoveryBar');
    if (!bar) return;
    const catEl = document.getElementById('cuRecoveryCategory');
    const msgEl = document.getElementById('cuRecoveryMessage');
    const btnEl = document.getElementById('cuRecoveryActionBtn');
    const next = errorInfo && typeof errorInfo === 'object' ? errorInfo.next_step : null;
    if (!errorInfo || !errorInfo.category || !next || !next.action) {
      bar.hidden = true;
      if (bar.dataset) bar.dataset.category = '';
      if (btnEl && btnEl.dataset) btnEl.dataset.action = '';
      return;
    }
    const zh = isZh();
    const catMeta = ERROR_CATEGORY_LABELS[errorInfo.category] || { zh: errorInfo.category, en: errorInfo.category };
    bar.hidden = false;
    if (bar.dataset) bar.dataset.category = String(errorInfo.category);
    if (catEl) catEl.textContent = zh ? catMeta.zh : catMeta.en;
    if (msgEl) msgEl.textContent = String(errorInfo.message || next.detail || '');
    if (btnEl) {
      btnEl.textContent = String(next.label || (zh ? '检查状态' : 'Recheck'));
      btnEl.title = String(next.detail || '');
      if (btnEl.dataset) btnEl.dataset.action = String(next.action);
    }
  }

  function renderStageTimings(durationMs) {
    if (typeof document === 'undefined') return;
    const el = document.getElementById('cuStageTimings');
    if (!el) return;
    if (!durationMs || typeof durationMs !== 'object') {
      el.hidden = true;
      el.textContent = '';
      return;
    }
    const zh = isZh();
    const parts = [];
    for (const [key, zhLabel, enLabel] of STAGE_TIMING_LABELS) {
      if (typeof durationMs[key] === 'number' && Number.isFinite(durationMs[key])) {
        parts.push(`${zh ? zhLabel : enLabel} ${Math.round(durationMs[key])}ms`);
      }
    }
    if (!parts.length) {
      el.hidden = true;
      el.textContent = '';
      return;
    }
    el.hidden = false;
    el.textContent = (zh ? '阶段耗时：' : 'Stages: ') + parts.join(' · ');
  }

  async function executeRecoveryAction(action) {
    if (!action) return;
    if (action === 'open_permissions') {
      const settingsBtn = document.getElementById('cuScreenSettings');
      if (settingsBtn && !settingsBtn.hidden) {
        settingsBtn.click();
        return;
      }
      try {
        await fetch('/api/windows/open-privacy', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ pane: 'screen_recording' }),
        });
      } catch {}
      await recheckComputerState();
      return;
    }
    if (action === 'reselect_window') {
      await refreshComputerPanel(true);
      document.getElementById('cuWindowPicker')?.focus?.();
      return;
    }
    if (action === 'switch_model') {
      document.getElementById('composerModel')?.click?.();
      return;
    }
    if (action === 'switch_account') {
      if (typeof window !== 'undefined' && typeof window.CCodeWorkspace?.show === 'function') {
        window.CCodeWorkspace.show('accounts');
      } else {
        document.getElementById('composerModel')?.click?.();
      }
      return;
    }
    if (action === 'recheck_state') {
      await recheckComputerState();
    }
  }

  function renderWindows(windowsList, authorizedHwnd) {
    const picker = document.getElementById('cuWindowPicker');
    const zh = isZh();
    hudState.windows = windowsList;
    if (picker) {
      const curVal = picker.value || String(authorizedHwnd || '');
      picker.innerHTML = `<option value="">${escapeHtml(zh ? '选择要授权的窗口…' : 'Select window to authorize…')}</option>` +
        windowsList.slice(0, 40).map(w => {
          const label = `${w.app || 'App'}${w.title ? ' — ' + w.title.slice(0, 36) : ''}`;
          return `<option value="${w.hwnd}" data-app="${escapeHtml(w.app || '')}">${escapeHtml(label)}</option>`;
        }).join('');
      if (curVal) picker.value = curVal;
    }
  }

  let refreshSeq = 0;
  let windowSeq = 0;
  let pendingStatus = null;
  let conversationEpoch = 0;
  const requestSignal = () => globalThis.AbortSignal?.timeout?.(8000);
  async function refreshWindows(cid) {
    const seq = ++windowSeq;
    try {
      const r = await fetch('/api/computer/windows', {signal: requestSignal()});
      if (!r.ok) throw new Error();
      const data = await r.json();
      if (seq === windowSeq && cid === activeCid() && Array.isArray(data.windows)) {
        renderWindows(data.windows, lastAuthorizedWindow);
      }
    } catch {
      if (seq === windowSeq && cid === activeCid()) {
        renderWindows([], 0);
        if (typeof toast === 'function') toast(isZh() ? '无法获取窗口列表，请刷新' : 'Could not load windows. Refresh to retry.', 'err');
      }
    }
  }

  let lastAuthorizedWindow = 0;
  let wasDisconnected = false;

  async function recheckComputerState() {
    const seq = ++refreshSeq;
    const cid = activeCid();
    pendingStatus = seq;
    try {
      const r = await fetch('/api/computer/status?conversation_id=' + encodeURIComponent(cid) + '&recheck=1', { signal: requestSignal() });
      const st = r.ok ? await r.json() : null;
      wasDisconnected = false;
      if (st?.session && seq === refreshSeq && cid === activeCid()) renderComputerPanel(st);
      return st;
    } catch {
      wasDisconnected = true;
      return null;
    } finally {
      if (pendingStatus === seq) pendingStatus = null;
    }
  }

  async function refreshComputerPanel(loadWindows = false) {
    const seq = ++refreshSeq;
    const cid = activeCid();
    pendingStatus = seq;
    // Enumeration is independent: a slow window list must never delay a stop/approval.
    if (loadWindows) void refreshWindows(cid);
    try {
      const query = wasDisconnected ? '&recheck=1' : '';
      const r = await fetch('/api/computer/status?conversation_id=' + encodeURIComponent(cid) + query, {signal: requestSignal()});
      const st = r.ok ? await r.json() : null;
      if (r.ok) wasDisconnected = false;
      if (st?.session && seq === refreshSeq && cid === activeCid()) renderComputerPanel(st);
      return st;
    } catch {
      wasDisconnected = true;
      return null;
    } finally {
      if (pendingStatus === seq) pendingStatus = null;
    }
  }

  async function sendControl(action, cid = activeCid(), reason) {
    const epoch = conversationEpoch;
    const globalStop = action === 'emergency-stop';
    const reset = action === 'emergency-stop/reset';
    const current = () => cid === activeCid() && epoch === conversationEpoch;
    let data;
    try {
      const r = await fetch('/api/computer/' + action, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ conversation_id: cid, reason }), signal: requestSignal(),
      });
      data = await r.json().catch(() => null);
      if (!r.ok || data?.ok !== true || ((globalStop || reset) && data.emergency_stopped !== globalStop)) {
        throw new Error(typeof data?.detail === 'string' ? data.detail : (!r.ok ? 'HTTP ' + r.status : ''));
      }
    } catch (e) {
      if (current() || globalStop || reset) {
        const warning = isZh() ? '操作未确认，桌面可能仍在运行，请检查状态' :
          'Action not confirmed. Desktop automation may still be running. Check status';
        if (typeof toast === 'function') toast(warning + (e.message ? ': ' + e.message : ''), 'err');
        void refreshComputerPanel(false);
      }
      return null;
    }
    if (!current() && !globalStop && !reset) return null;
    if (reset) hudState.emergencyStopped = false;
    if (action === 'stop' || globalStop) {
      if (data.session && !acceptWindow(data.session.generation)) return data;
      stopHudPolling();
      Object.assign(hudState, {active:false, manualOpen:false, lastOutcome:'cancelled'});
      renderComputerPanel({session: data.session || {state:'emergency_stopped', task_active:false},
        emergency_stopped: globalStop || data.session?.state === 'emergency_stopped', pending_approvals: []});
      hideFloatingHud(false);
    }
    if (typeof toast === 'function') {
      if (globalStop) toast(isZh() ? '已确认全局紧急停止' : 'Global emergency stop confirmed', 'err');
      if (action === 'takeover') toast(isZh() ? '已切换为手动接管，自动桌面操作已暂停' : 'Manual takeover active; desktop automation paused', 'inf');
    }
    await refreshComputerPanel(false);
    return data;
  }

  function triggerEmergencyStop(reason) {
    return sendControl('emergency-stop', activeCid(), reason || '全局紧急停止快捷键触发');
  }

  // C17 Global Emergency Stop Hotkey: Cmd+Shift+Escape (macOS) / Ctrl+Shift+Escape (Windows/Linux)
  function isEmergencyStopKey(ev) {
    if (!ev || ev.key !== 'Escape' || !ev.shiftKey) return false;
    return !!(ev.metaKey || ev.ctrlKey);
  }

  const triggerTakeover = () => sendControl('takeover');
  const stopComputerSession = () => sendControl('stop');

  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && hudState.active && !pendingStatus) {
        void refreshComputerPanel(false);
      }
    });

    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('offline', () => {
        wasDisconnected = true;
      });
      window.addEventListener('online', () => {
        // CU-16: Read-only reconnect state recheck (permissions + target window), never replays actions.
        void recheckComputerState();
      });
    }

    document.addEventListener('keydown', (ev) => {
      if (isEmergencyStopKey(ev)) {
        ev.preventDefault();
        ev.stopPropagation();
        void triggerEmergencyStop('全局快捷键 (Cmd/Ctrl+Shift+Esc) 紧急停止');
      }
    }, true);

    document.addEventListener('DOMContentLoaded', () => {
      bindHudInteractions();
      syncShareImageAvailability();
      const recheckPermissions = () => void refreshComputerPanel(false);
      document.getElementById('cuScreenSettings')?.addEventListener('click', async event => {
        const button = event.currentTarget;
        if (button.hidden || button.disabled) return;
        button.disabled = true;
        try {
          const response = await fetch('/api/windows/open-privacy', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ pane: 'screen_recording' }),
          });
          if (!response.ok) throw new Error();
          window.addEventListener('focus', recheckPermissions, { once: true });
        } catch {
          if (typeof toast === 'function') toast(isZh() ? '请从系统设置 → 隐私与安全性打开屏幕录制' :
            'Open Screen Recording under System Settings → Privacy & Security', 'err');
        } finally {
          button.disabled = false;
        }
      });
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
        if (act === 'resume' && checkpoint) return recoverTask(checkpoint);
        return sendControl(act);
      };
      const handleEmergencyClick = async (btnEl, srcLabel) => {
        if (btnEl?.dataset?.stopped === 'true') {
          await sendControl('emergency-stop/reset');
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
          hudState.lastOutcome = '';
          await refreshComputerPanel(false);
        } catch (e) {
          if (typeof toast === 'function') toast(e.message, 'err');
        }
      });
      document.getElementById('cuPreviewBtn')?.addEventListener('click', () => void requestPreview());
      document.getElementById('cuHudToggleBtn')?.addEventListener('click', () => {
        if (hudState.visible) hideFloatingHud(true);
        else {
          showFloatingHud(true, { manual: true });
          void refreshComputerPanel(false);
        }
      });
      document.getElementById('cuPauseBtn')?.addEventListener('click', (ev) => void togglePause(ev.currentTarget));
      document.getElementById('cuTakeoverBtn')?.addEventListener('click', () => void triggerTakeover());
      document.getElementById('cuStopBtn')?.addEventListener('click', () => void stopComputerSession());
      document.getElementById('cuEmergencyBtn')?.addEventListener('click', (ev) => void handleEmergencyClick(ev.currentTarget, '点击右侧 Computer 面板紧急停止按钮'));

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
      // Floating HUD hover/focus minimal controls (Pause / Takeover / Stop)
      document.getElementById('cuHudPin')?.addEventListener('click', ev => {
        pinned = !pinned;
        ev.currentTarget.setAttribute('aria-pressed', String(pinned));
      });
      document.getElementById('cuHudChat')?.addEventListener('click', () => {
        hideFloatingHud(true);
        document.getElementById('userInput')?.focus();
      });
      document.getElementById('cuRecoveryActionBtn')?.addEventListener('click', (ev) => {
        const act = ev.currentTarget?.dataset?.action || '';
        void executeRecoveryAction(act);
      });
      document.getElementById('cuCopyReport')?.addEventListener('click', async () => {
        const cid = activeCid();
        let report = diagnostic;
        try {
          const r = await fetch('/api/computer/diagnostic?conversation_id=' + encodeURIComponent(cid), { signal: requestSignal() });
          if (r.ok) {
            const fresh = await r.json().catch(() => null);
            if (fresh && typeof fresh === 'object') report = fresh;
          }
        } catch {}
        if (cid !== activeCid()) return;
        try {
          await navigator.clipboard.writeText(JSON.stringify(report, null, 2));
          if (typeof toast === 'function') toast(isZh() ? '已复制脱敏诊断' : 'Sanitized diagnostic copied');
        } catch { if (typeof toast === 'function') toast(isZh() ? '剪贴板不可用' : 'Clipboard unavailable', 'err'); }
      });
      document.getElementById('cuHudPauseBtn')?.addEventListener('click', (ev) => void togglePause(ev.currentTarget));
      document.getElementById('cuHudTakeoverBtn')?.addEventListener('click', () => void triggerTakeover());
      document.getElementById('cuHudEmergencyBtn')?.addEventListener('click', async (ev) => {
        if (ev.currentTarget?.dataset?.stopped === 'true') {
          await sendControl('emergency-stop/reset');
        } else {
          await stopComputerSession();
        }
      });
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
    generation = -1;
    ++conversationEpoch;
    ++windowSeq;
    pendingStatus = null;
    diagnostic = {};
    renderDock([], null, false);
    document.getElementById('cuHudImg')?.removeAttribute?.('src');
    ++refreshSeq;
    stopHudPolling();
    hudState.active = false;
    hudState.visible = false;
    hudState.manualOpen = false;
    hudState.dismissed = false;
    hudState.hovered = false;
    hudState.focused = false;
    hudState.controlsVisible = false;
    hudState.lastOutcome = '';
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
    if (hudState.emergencyStopped || event.state === 'emergency_stopped') {
      hudState.emergencyStopped = true;
      syncDesktopCursor();
      if (!pendingStatus) void refreshComputerPanel(false);
      return;
    }
    if (!acceptWindow(event.generation)) return;
    if (event.preview_ts && event.preview_ts < hudState.previewTs && event.phase !== 'end') return;
    ++refreshSeq;
    renderDock(event.pending_approvals, event.checkpoint, event.phase !== 'end');
    const label = document.getElementById('cuTaskStatus');
    const share = document.getElementById('cuShareImage');
    if (label && event.summary) label.textContent = event.summary;
    if (share) share.checked = false;

    const phase = String(event.phase || '');
    if (['auto_mode', 'launch', 'authorize', 'observe'].includes(phase)) {
      hudState.dismissed = false;
      hudState.lastOutcome = '';
    }
    hudState.step = event.summary || hudState.step;
    if (event.app) hudState.app = event.app;
    if (typeof event.window_title === 'string') hudState.windowTitle = event.window_title;
    if (event.state) hudState.state = event.state;
    if (event.preview_url && (!event.preview_ts || event.preview_ts >= hudState.previewTs)) {
      hudState.previewUrl = event.preview_url;
      hudState.previewTs = event.preview_ts || 0;
      if (event.preview_width) hudState.previewW = event.preview_width;
      if (event.preview_height) hudState.previewH = event.preview_height;
    }
    if ('cursor' in event) hudState.cursor = event.cursor || null;
    if (phase === 'launch' || phase === 'auto_mode') hudState.cursor = null;
    if (Array.isArray(event.pending_approvals)) {
      hudState.pendingApprovals = event.pending_approvals;
    }

    if (phase === 'end') {
      hudState.active = false;
      hudState.manualOpen = false;
      hudState.visible = false;
      hudState.hovered = false;
      hudState.focused = false;
      hudState.controlsVisible = false;
      hudState.pendingApprovals = [];
      const failedOrCancelled = event.ok === false || event.status === 'failed' || event.status === 'cancelled'
        || event.outcome === 'failed' || event.outcome === 'cancelled';
      hudState.lastOutcome = failedOrCancelled ? (event.status === 'cancelled' || event.outcome === 'cancelled' ? 'cancelled' : 'failed') : 'completed';
      stopHudPolling();
      renderFloatingHud();
      void refreshComputerPanel(false);
    } else {
      hudState.active = true;
      if (!document.getElementById('cuConversationControls') && (phase === 'approval' || (Array.isArray(event.pending_approvals) && event.pending_approvals.length))) {
        globalThis.ccodeShowComputer?.();
      }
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
  globalThis.ccodeComputerHudShow = () => showFloatingHud(true, { manual: true });
  globalThis.ccodeComputerHudHide = () => hideFloatingHud(true);
  globalThis.ccodeComputerHudState = () => ({ ...hudState, cursor: hudState.cursor ? { ...hudState.cursor } : null });
  globalThis.ccodeRenderComputerPanel = renderComputerPanel;
  globalThis.ccodeRefreshComputerPanel = refreshComputerPanel;
  globalThis.ccodeComputerTakeover = triggerTakeover;
  globalThis.ccodeComputerSyncShareCapability = syncShareImageAvailability;
  globalThis.ccodeComputerEmergencyStop = triggerEmergencyStop;
  globalThis.ccodeComputerResetStop = () => sendControl('emergency-stop/reset');
  globalThis.ccodeComputerRecheckState = recheckComputerState;
  globalThis.ccodeIsEmergencyStopKey = isEmergencyStopKey;
})();
