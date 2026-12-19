/* Built-in Interactive Browser Split-Pane (Antigravity-style persistent Chromium + CDP live view) */
(function () {
  const QUICK_SITES = [
    { name: 'GitHub', url: 'https://github.com', sub: '代码仓库与 PR' },
    { name: 'Localhost 3000', url: 'http://localhost:3000', sub: '本地前端调试' },
    { name: 'Google', url: 'https://www.google.com', sub: '全网检索' },
    { name: 'Bilibili', url: 'https://www.bilibili.com', sub: '视频与社区' },
    { name: '知乎', url: 'https://www.zhihu.com', sub: '问答与文章' },
    { name: 'Notion', url: 'https://www.notion.so', sub: '文档与工作台' },
  ];

  const state = {
    open: false,
    running: false,
    available: true,
    mode: 'embedded',
    url: 'about:blank',
    title: '内建浏览器',
    loading: false,
    tabs: [],
    activeTargetId: '',
    loggedInHosts: [],
    aiActive: false,
    aiPaused: false,
    aiStatus: 'idle',
    aiMessage: '',
    pendingApproval: null,
    viewportW: 1280,
    viewportH: 820,
    hasFrame: false,
    lastCursorSeq: 0,
  };

  let ws = null;
  let wsReconnectTimer = null;
  let resizeTimer = null;
  let lastMoveSent = 0;
  let isComposing = false;
  let dragActive = false;
  let decoding = false;
  let nextFrame = null;
  let frameGeneration = 0;

  const $id = (id) => (typeof document !== 'undefined' ? document.getElementById(id) : null);
  const escHtml = (s) => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function isZh() {
    return typeof lang === 'undefined' || lang === 'zh';
  }

  function notify(msg, kind = 'inf') {
    if (typeof toast === 'function') toast(msg, kind);
  }

  function wsOriginUrl() {
    if (typeof location === 'undefined') return '';
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    return `${proto}//${location.host}/ws/browser`;
  }

  function sendWs(obj) {
    if (ws && ws.readyState === 1) {
      try {
        ws.send(JSON.stringify(obj));
      } catch {}
    }
  }

  function syncViewportToServer() {
    const stage = $id('bpStage');
    const canvas = $id('bpCanvas');
    if (!stage || !canvas || !state.open) return;
    const rect = stage.getBoundingClientRect();
    const w = Math.max(360, Math.round(rect.width));
    const h = Math.max(260, Math.round(rect.height));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (w !== state.viewportW || h !== state.viewportH) {
      state.viewportW = w;
      state.viewportH = h;
    }
    // Assigning either dimension clears a canvas, even when the size is unchanged.
    if (canvas.width !== Math.round(w * dpr)) canvas.width = Math.round(w * dpr);
    if (canvas.height !== Math.round(h * dpr)) canvas.height = Math.round(h * dpr);
    sendWs({ type: 'resize', width: w, height: h, dpr });
  }

  function resetFrames() {
    frameGeneration++;
    nextFrame = null;
    state.hasFrame = false;
    updateStageOverlays();
  }

  function drawFrameBase64(b64) {
    const canvas = $id('bpCanvas');
    if (!canvas || !b64) return;
    if (decoding) {
      nextFrame = b64;
      return;
    }
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    decoding = true;
    const generation = frameGeneration;
    const img = new Image();
    const finish = () => {
      decoding = false;
      const pending = nextFrame;
      nextFrame = null;
      if (pending) drawFrameBase64(pending);
    };
    img.onerror = finish;
    img.onload = () => {
      if (generation !== frameGeneration) return finish();
      if (canvas.width === 0 || canvas.height === 0) {
        canvas.width = img.naturalWidth || 1280;
        canvas.height = img.naturalHeight || 820;
      }
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      state.hasFrame = true;
      updateStageOverlays();
      finish();
    };
    img.src = 'data:image/jpeg;base64,' + b64;
  }

  function renderCursor(cur) {
    const el = $id('bpAiCursor');
    const rip = $id('bpAiRipple');
    const tag = $id('bpAiTag');
    if (!el) return;
    if (!cur || !state.aiActive || typeof cur.rel_x !== 'number' || typeof cur.rel_y !== 'number') {
      el.hidden = true;
      return;
    }
    const leftPct = Math.max(1.5, Math.min(98.5, cur.rel_x * 100));
    const topPct = Math.max(1.5, Math.min(98.5, cur.rel_y * 100));
    el.hidden = false;
    el.style.left = `${leftPct.toFixed(1)}%`;
    el.style.top = `${topPct.toFixed(1)}%`;
    if (tag) {
      const actMap = { click: '点击', type_text: '输入', scroll: '滚动' };
      const prefix = actMap[cur.action] || '操作';
      tag.textContent = cur.label ? `${prefix} · ${cur.label.slice(0, 18)}` : prefix;
      tag.hidden = false;
    }
    const seq = Number(cur.seq || 0);
    if (rip && seq > 0 && seq !== state.lastCursorSeq) {
      state.lastCursorSeq = seq;
      rip.classList.remove('is-pop');
      void rip.offsetWidth;
      rip.classList.add('is-pop');
    }
  }

  function updateStageOverlays() {
    const startScreen = $id('bpStartScreen');
    const windowNotice = $id('bpWindowNotice');
    const canvas = $id('bpCanvas');
    const isBlank = !state.running || !state.url || state.url === 'about:blank';
    if (windowNotice) windowNotice.hidden = !(state.running && state.mode === 'window');
    if (startScreen) startScreen.hidden = !(state.mode !== 'window' && (isBlank || !state.hasFrame));
    if (canvas) canvas.hidden = state.mode === 'window' || isBlank || !state.hasFrame;
  }

  function updateTopbarIndicators() {
    const tbBtn = $id('tbBrowser');
    const irBtn = $id('irBrowser');
    const dot = $id('tbBrowserDot');
    if (tbBtn) {
      tbBtn.classList.toggle('is-open', state.open);
      tbBtn.setAttribute('aria-pressed', String(state.open));
    }
    if (irBtn) {
      irBtn.classList.toggle('on', state.open);
      irBtn.setAttribute('aria-pressed', String(state.open));
    }
    if (dot) {
      dot.hidden = !state.running && !state.aiActive;
      dot.className = 'bp-status-dot' + (
        state.aiStatus === 'awaiting_login' || state.aiStatus === 'awaiting_approval' ? ' is-warn'
          : state.aiActive ? ' is-ai'
          : state.running ? ' is-live' : ''
      );
    }
  }

  function applyState(data) {
    if (!data || typeof data !== 'object') return;
    if (typeof data.available === 'boolean') state.available = data.available;
    if (typeof data.running === 'boolean') state.running = data.running;
    if (typeof data.mode === 'string') state.mode = data.mode;
    if (typeof data.url === 'string') state.url = data.url;
    if (typeof data.title === 'string') state.title = data.title;
    if (typeof data.loading === 'boolean') state.loading = data.loading;
    if (Array.isArray(data.tabs)) state.tabs = data.tabs;
    if (typeof data.active_target_id === 'string' && data.active_target_id !== state.activeTargetId) {
      state.activeTargetId = data.active_target_id;
      resetFrames();
    }
    if (Array.isArray(data.logged_in_hosts)) state.loggedInHosts = data.logged_in_hosts;
    if (typeof data.ai_active === 'boolean') state.aiActive = data.ai_active;
    if (typeof data.ai_paused === 'boolean') state.aiPaused = data.ai_paused;
    if (typeof data.ai_status === 'string') state.aiStatus = data.ai_status;
    if (typeof data.ai_message === 'string') state.aiMessage = data.ai_message;
    if ('pending_approval' in data) state.pendingApproval = data.pending_approval;
    if (data.viewport && typeof data.viewport.width === 'number' && typeof data.viewport.height === 'number') {
      state.viewportW = data.viewport.width;
      state.viewportH = data.viewport.height;
    }
    renderChrome();
    renderCursor(data.cursor || null);
  }

  function renderChrome() {
    updateTopbarIndicators();
    updateStageOverlays();
    const zh = isZh();

    const urlInput = $id('bpUrlInput');
    if (urlInput && document.activeElement !== urlInput) {
      urlInput.value = state.url === 'about:blank' ? '' : state.url;
    }

    const reloadBtn = $id('bpReloadBtn');
    if (reloadBtn) reloadBtn.classList.toggle('is-loading', !!state.loading);

    // Tabs strip
    const tabsEl = $id('bpTabs');
    if (tabsEl) {
      if (!state.tabs.length) {
        tabsEl.innerHTML = `<div class="bp-tab is-active"><span class="bp-tab-title">${escHtml(zh ? '新标签页' : 'New Tab')}</span></div>`;
      } else {
        tabsEl.innerHTML = state.tabs.map((t) => {
          const active = t.id === state.activeTargetId || t.active;
          const title = (t.title && t.title !== 'about:blank') ? t.title : (zh ? '新标签页' : 'New Tab');
          return `<div class="bp-tab${active ? ' is-active' : ''}" data-tab-id="${escHtml(t.id)}" title="${escHtml(t.url || title)}">` +
            `<span class="bp-tab-title">${escHtml(title)}</span>` +
            `<button type="button" class="bp-tab-close" data-close-tab="${escHtml(t.id)}" aria-label="${zh ? '关闭标签页' : 'Close tab'}">&times;</button>` +
            `</div>`;
        }).join('');
      }
    }

    // Logged-in sessions badge
    const sessBtn = $id('bpSessionBtn');
    const sessCount = state.loggedInHosts.length;
    if (sessBtn) {
      const label = sessCount > 0
        ? (zh ? `${sessCount} 个站点` : `${sessCount} sites`)
        : (zh ? '会话' : 'Session');
      sessBtn.querySelector('span').textContent = label;
      sessBtn.classList.toggle('has-session', sessCount > 0);
    }

    // Mode toggle button (embedded vs pop-out window)
    const modeBtn = $id('bpModeBtn');
    if (modeBtn) {
      const inWin = state.mode === 'window' && state.running;
      modeBtn.textContent = inWin ? (zh ? '回到内建' : 'Embed') : (zh ? '弹出窗口' : 'Pop out');
      modeBtn.title = inWin
        ? (zh ? '切回内建画布视图（保留全部登录 Cookie）' : 'Return to embedded view (keeps cookies)')
        : (zh ? '弹出真实浏览器窗口登录（支持 Passkey / OAuth / 扫码，登录状态互通）' : 'Open real browser window with shared login profile');
    }

    // AI control bar / banner
    const banner = $id('bpBanner');
    const aiBadge = $id('bpAiBadge');
    if (aiBadge) {
      aiBadge.hidden = !state.aiActive;
      aiBadge.className = 'bp-ai-badge' + (
        state.aiStatus === 'awaiting_login' || state.aiStatus === 'awaiting_approval' ? ' is-warn'
          : state.aiPaused ? ' is-paused' : ' is-running'
      );
      aiBadge.textContent =
        state.aiStatus === 'awaiting_login' ? (zh ? '等待登录' : 'Login needed')
          : state.aiStatus === 'awaiting_approval' ? (zh ? '待确认' : 'Approval')
          : state.aiPaused ? (zh ? '已暂停' : 'Paused')
          : (zh ? 'AI 控制中' : 'AI Active');
    }

    if (banner) {
      if (state.aiStatus === 'awaiting_approval' && state.pendingApproval) {
        const ap = state.pendingApproval;
        banner.hidden = false;
        banner.className = 'bp-banner is-warn';
        banner.innerHTML =
          `<div class="bp-banner-copy"><strong>${escHtml(zh ? '高风险网页操作确认' : 'Confirm action')}</strong><span>${escHtml(ap.reason || ap.target)}</span></div>` +
          `<div class="bp-banner-actions">` +
          `<button type="button" class="bp-btn is-danger" data-bp-ap="deny" data-token="${escHtml(ap.token)}">${zh ? '拒绝' : 'Deny'}</button>` +
          `<button type="button" class="bp-btn is-primary" data-bp-ap="allow" data-token="${escHtml(ap.token)}">${zh ? '允许执行' : 'Allow'}</button>` +
          `</div>`;
      } else if (state.aiStatus === 'awaiting_login') {
        banner.hidden = false;
        banner.className = 'bp-banner is-warn';
        banner.innerHTML =
          `<div class="bp-banner-copy"><strong>${escHtml(zh ? '请完成登录或验证' : 'Sign in or verify')}</strong><span>${escHtml(state.aiMessage || '')}</span></div>` +
          `<div class="bp-banner-actions">` +
          `<button type="button" class="bp-btn" data-bp-act="popout">${zh ? '弹出窗口登录' : 'Pop out'}</button>` +
          `<button type="button" class="bp-btn is-primary" data-bp-act="resume">${zh ? '我已登录，继续 AI' : 'Resume AI'}</button>` +
          `<button type="button" class="bp-btn is-danger" data-bp-act="stop">${zh ? '停止' : 'Stop'}</button>` +
          `</div>`;
      } else if (state.aiActive && state.aiPaused) {
        banner.hidden = false;
        banner.className = 'bp-banner is-info';
        banner.innerHTML =
          `<div class="bp-banner-copy"><strong>${escHtml(zh ? '已暂停 AI 控制' : 'AI Paused')}</strong><span>${escHtml(state.aiMessage || (zh ? '你可以直接点击、输入或登录网页' : 'You have control'))}</span></div>` +
          `<div class="bp-banner-actions">` +
          `<button type="button" class="bp-btn is-primary" data-bp-act="resume">${zh ? '继续 AI' : 'Resume'}</button>` +
          `<button type="button" class="bp-btn is-danger" data-bp-act="stop">${zh ? '停止' : 'Stop'}</button>` +
          `</div>`;
      } else if (state.aiActive) {
        banner.hidden = false;
        banner.className = 'bp-banner is-running';
        banner.innerHTML =
          `<div class="bp-banner-copy"><strong>${escHtml(zh ? 'AI 正在操作网页' : 'AI Operating')}</strong><span>${escHtml(state.aiMessage || '')}</span></div>` +
          `<div class="bp-banner-actions">` +
          `<button type="button" class="bp-btn" data-bp-act="pause">${zh ? '接管 / 暂停' : 'Takeover'}</button>` +
          `<button type="button" class="bp-btn is-danger" data-bp-act="stop">${zh ? '停止' : 'Stop'}</button>` +
          `</div>`;
      } else {
        banner.hidden = true;
        banner.innerHTML = '';
      }
    }

    // Pop-out window notice resume button visibility
    const winResume = $id('bpWinResumeBtn');
    if (winResume) winResume.hidden = !state.aiActive;
  }

  function renderSessionsPopover() {
    const pop = $id('bpSessionPop');
    if (!pop) return;
    const zh = isZh();
    const listHtml = state.loggedInHosts.length
      ? state.loggedInHosts.slice(0, 18).map(h =>
          `<div class="bp-sess-row"><span>${escHtml(h.host)}</span><em>${h.cookies} cookies</em></div>`
        ).join('')
      : `<div class="bp-sess-empty">${escHtml(zh ? '当前尚无已登录站点 Cookie；登录任意网页后会自动持久保存。' : 'No saved site cookies yet. Logins persist automatically.')}</div>`;
    pop.innerHTML =
      `<div class="bp-sess-hdr"><strong>${escHtml(zh ? '持久化登录会话' : 'Persistent Sessions')}</strong>` +
      `<button type="button" class="bp-sess-clear" id="bpClearSessionBtn">${escHtml(zh ? '清除全部 Cookie' : 'Clear cookies')}</button></div>` +
      `<div class="bp-sess-list">${listHtml}</div>`;
    $id('bpClearSessionBtn')?.addEventListener('click', async () => {
      await postJson('/api/browser/action', { action: 'clear_session' });
      pop.hidden = true;
      notify(zh ? '已清除内建浏览器 Cookie 会话' : 'Browser cookies cleared', 'ok');
    });
  }

  function connectWs() {
    if (!state.open || typeof WebSocket === 'undefined') return;
    if (ws && (ws.readyState === 0 || ws.readyState === 1)) return;
    clearTimeout(wsReconnectTimer);
    try {
      ws = new WebSocket(wsOriginUrl());
    } catch {
      return;
    }
    const socket = ws;
    ws.onopen = () => {
      if (socket !== ws) return;
      syncViewportToServer();
    };
    ws.onmessage = (ev) => {
      if (socket !== ws) return;
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === 'frame') {
          if (msg.target_id && state.activeTargetId && msg.target_id !== state.activeTargetId) return;
          drawFrameBase64(msg.data);
        } else if (msg.type === 'state') {
          applyState(msg);
        } else if (msg.type === 'cursor') {
          renderCursor(msg);
        }
      } catch {}
    };
    ws.onclose = () => {
      if (socket !== ws) return;
      ws = null;
      resetFrames();
      if (state.open) {
        wsReconnectTimer = setTimeout(connectWs, 1200);
      }
    };
    ws.onerror = () => {
      try { socket.close(); } catch {}
    };
  }

  function disconnectWs() {
    clearTimeout(wsReconnectTimer);
    resetFrames();
    if (ws) {
      try { ws.close(); } catch {}
      ws = null;
    }
  }

  async function postJson(path, body = {}) {
    const r = await fetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || `HTTP ${r.status}`);
    if (typeof d.running === 'boolean') applyState(d);
    return d;
  }

  async function refreshStatus() {
    try {
      const r = await fetch('/api/browser/status');
      if (r.ok) applyState(await r.json());
    } catch {}
  }

  async function openBrowserPane(initialUrl) {
    const pane = $id('browserPane');
    if (!pane) return;
    // Close code viewer if open to keep split clean
    if (typeof window.ccodeCloseCodeViewer === 'function' && document.body.classList.contains('code-viewer-open')) {
      window.ccodeCloseCodeViewer();
    }
    state.open = true;
    pane.hidden = false;
    document.body.classList.add('browser-pane-open');
    const savedW = Number(localStorage.getItem('ccode_browser_width') || 0);
    if (savedW >= 380 && savedW <= window.innerWidth * 0.72) {
      pane.style.width = `${savedW}px`;
    }
    updateTopbarIndicators();
    connectWs();
    setTimeout(syncViewportToServer, 60);

    try {
      const stage = $id('bpStage');
      const rect = stage?.getBoundingClientRect();
      const w = Math.max(480, Math.round(rect?.width || 960));
      const h = Math.max(360, Math.round(rect?.height || 720));
      if (!state.running || initialUrl) {
        await postJson('/api/browser/start', {
          url: initialUrl || undefined,
          mode: state.mode || 'embedded',
          width: w,
          height: h,
        });
      } else {
        await refreshStatus();
      }
    } catch (e) {
      notify(e.message || '启动内建浏览器失败', 'err');
    }
  }

  function closeBrowserPane() {
    const pane = $id('browserPane');
    if (!pane) return;
    state.open = false;
    pane.hidden = true;
    document.body.classList.remove('browser-pane-open');
    const pop = $id('bpSessionPop');
    if (pop) pop.hidden = true;
    disconnectWs();
    updateTopbarIndicators();
  }

  function toggleBrowserPane() {
    if (state.open) closeBrowserPane();
    else void openBrowserPane();
  }

  function canvasPoint(ev) {
    const canvas = $id('bpCanvas');
    if (!canvas) return { x: 0, y: 0 };
    const rect = canvas.getBoundingClientRect();
    const x = Math.max(0, Math.min(state.viewportW, ((ev.clientX - rect.left) / Math.max(1, rect.width)) * state.viewportW));
    const y = Math.max(0, Math.min(state.viewportH, ((ev.clientY - rect.top) / Math.max(1, rect.height)) * state.viewportH));
    return { x: Math.round(x), y: Math.round(y) };
  }

  function eventModifiers(ev) {
    return (ev.altKey ? 1 : 0) | (ev.ctrlKey ? 2 : 0) | (ev.metaKey ? 4 : 0) | (ev.shiftKey ? 8 : 0);
  }

  function mouseButtonName(btn) {
    return btn === 2 ? 'right' : btn === 1 ? 'middle' : 'left';
  }

  function bindCanvasInteraction() {
    const canvas = $id('bpCanvas');
    const ime = $id('bpImeInput');
    if (!canvas) return;

    const focusIme = () => {
      if (ime) {
        ime.focus({ preventScroll: true });
      } else {
        canvas.focus({ preventScroll: true });
      }
    };

    canvas.addEventListener('mousedown', (ev) => {
      ev.preventDefault();
      focusIme();
      const pt = canvasPoint(ev);
      dragActive = true;
      sendWs({
        type: 'mouse',
        event: 'mousePressed',
        x: pt.x,
        y: pt.y,
        button: mouseButtonName(ev.button),
        clickCount: ev.detail || 1,
        modifiers: eventModifiers(ev),
      });
    });

    canvas.addEventListener('mouseup', (ev) => {
      ev.preventDefault();
      const pt = canvasPoint(ev);
      dragActive = false;
      sendWs({
        type: 'mouse',
        event: 'mouseReleased',
        x: pt.x,
        y: pt.y,
        button: mouseButtonName(ev.button),
        clickCount: ev.detail || 1,
        modifiers: eventModifiers(ev),
      });
    });

    canvas.addEventListener('mousemove', (ev) => {
      const now = performance.now();
      if (!dragActive && now - lastMoveSent < 28) return;
      lastMoveSent = now;
      const pt = canvasPoint(ev);
      sendWs({
        type: 'mouse',
        event: 'mouseMoved',
        x: pt.x,
        y: pt.y,
        modifiers: eventModifiers(ev),
      });
    });

    canvas.addEventListener('contextmenu', (ev) => ev.preventDefault());

    canvas.addEventListener('wheel', (ev) => {
      ev.preventDefault();
      const pt = canvasPoint(ev);
      sendWs({
        type: 'wheel',
        x: pt.x,
        y: pt.y,
        deltaX: Math.round(ev.deltaX),
        deltaY: Math.round(ev.deltaY),
        modifiers: eventModifiers(ev),
      });
    }, { passive: false });

    const keyTarget = ime || canvas;
    if (ime) {
      ime.addEventListener('compositionstart', () => { isComposing = true; });
      ime.addEventListener('compositionend', (ev) => {
        isComposing = false;
        const txt = ev.data || ime.value;
        if (txt) sendWs({ type: 'text', text: txt });
        ime.value = '';
      });
      ime.addEventListener('input', () => {
        if (isComposing) return;
        const txt = ime.value;
        if (txt) {
          sendWs({ type: 'text', text: txt });
          ime.value = '';
        }
      });
      ime.addEventListener('paste', (ev) => {
        const txt = ev.clipboardData?.getData('text/plain');
        if (txt) {
          ev.preventDefault();
          sendWs({ type: 'text', text: txt });
        }
      });
    }

    keyTarget.addEventListener('keydown', (ev) => {
      if (isComposing || ev.key === 'Process') return;
      // Printable single characters are handled cleanly via IME/input event when no Ctrl/Meta modifier is held
      const hasCmd = ev.metaKey || ev.ctrlKey;
      if (ime && ev.key.length === 1 && !hasCmd && !ev.altKey) return;
      if (hasCmd && ev.key.toLowerCase() === 'v') return; // handled by paste event
      ev.preventDefault();
      sendWs({
        type: 'key',
        event: 'keyDown',
        key: ev.key,
        code: ev.code,
        modifiers: eventModifiers(ev),
        vk: ev.keyCode || 0,
      });
    });

    keyTarget.addEventListener('keyup', (ev) => {
      if (isComposing || ev.key === 'Process') return;
      const hasCmd = ev.metaKey || ev.ctrlKey;
      if (ime && ev.key.length === 1 && !hasCmd && !ev.altKey) return;
      sendWs({
        type: 'key',
        event: 'keyUp',
        key: ev.key,
        code: ev.code,
        modifiers: eventModifiers(ev),
        vk: ev.keyCode || 0,
      });
    });
  }

  function bindResizer() {
    const resizer = $id('bpResizerX');
    const pane = $id('browserPane');
    if (!resizer || !pane) return;
    let resizing = false;
    let startX = 0;
    let startW = 0;
    resizer.addEventListener('pointerdown', (ev) => {
      resizing = true;
      startX = ev.clientX;
      startW = pane.getBoundingClientRect().width;
      document.body.classList.add('is-resizing-browser');
      resizer.setPointerCapture?.(ev.pointerId);
    });
    resizer.addEventListener('pointermove', (ev) => {
      if (!resizing) return;
      const maxW = Math.max(460, window.innerWidth * 0.72);
      const next = Math.max(380, Math.min(maxW, startW + (startX - ev.clientX)));
      pane.style.width = `${Math.round(next)}px`;
    });
    const endResize = () => {
      if (!resizing) return;
      resizing = false;
      document.body.classList.remove('is-resizing-browser');
      const finalW = Math.round(pane.getBoundingClientRect().width);
      try { localStorage.setItem('ccode_browser_width', String(finalW)); } catch {}
      syncViewportToServer();
    };
    resizer.addEventListener('pointerup', endResize);
    resizer.addEventListener('pointercancel', endResize);
  }

  function initQuickSites() {
    const grid = $id('bpQuickSites');
    if (!grid) return;
    grid.innerHTML = QUICK_SITES.map(s =>
      `<button type="button" class="bp-quick-card" data-bp-url="${escHtml(s.url)}">` +
      `<strong>${escHtml(s.name)}</strong><span>${escHtml(s.sub)}</span></button>`
    ).join('');
    grid.addEventListener('click', (ev) => {
      const card = ev.target.closest?.('[data-bp-url]');
      if (!card) return;
      void navigateTo(card.dataset.bpUrl);
    });
  }

  async function navigateTo(rawUrl) {
    const u = String(rawUrl || '').trim();
    if (!u) return;
    try {
      await postJson('/api/browser/navigate', { url: u });
    } catch (e) {
      notify(e.message || '打开网页失败', 'err');
    }
  }

  if (typeof document !== 'undefined') {
    document.addEventListener('keydown', (ev) => {
      if ((ev.metaKey || ev.ctrlKey) && ev.shiftKey && ev.key.toLowerCase() === 'b') {
        ev.preventDefault();
        toggleBrowserPane();
      }
    });

    document.addEventListener('DOMContentLoaded', () => {
      initQuickSites();
      bindCanvasInteraction();
      bindResizer();

      $id('tbBrowser')?.addEventListener('click', toggleBrowserPane);
      $id('irBrowser')?.addEventListener('click', toggleBrowserPane);
      $id('bpCloseBtn')?.addEventListener('click', closeBrowserPane);
      $id('bpBackBtn')?.addEventListener('click', () => void postJson('/api/browser/action', { action: 'back' }).catch(e => notify(e.message, 'err')));
      $id('bpFwdBtn')?.addEventListener('click', () => void postJson('/api/browser/action', { action: 'forward' }).catch(e => notify(e.message, 'err')));
      $id('bpReloadBtn')?.addEventListener('click', () => void postJson('/api/browser/action', { action: 'reload' }).catch(e => notify(e.message, 'err')));
      $id('bpNewTabBtn')?.addEventListener('click', () => void postJson('/api/browser/action', { action: 'new_tab', url: 'about:blank' }).catch(e => notify(e.message, 'err')));

      $id('bpUrlForm')?.addEventListener('submit', (ev) => {
        ev.preventDefault();
        const input = $id('bpUrlInput');
        if (input?.value.trim()) {
          void navigateTo(input.value.trim());
          input.blur();
        }
      });

      $id('bpTabs')?.addEventListener('click', (ev) => {
        const closeBtn = ev.target.closest?.('[data-close-tab]');
        if (closeBtn) {
          ev.stopPropagation();
          void postJson('/api/browser/action', { action: 'close_tab', target_id: closeBtn.dataset.closeTab }).catch(e => notify(e.message, 'err'));
          return;
        }
        const tab = ev.target.closest?.('[data-tab-id]');
        if (tab) {
          void postJson('/api/browser/action', { action: 'activate_tab', target_id: tab.dataset.tabId }).catch(e => notify(e.message, 'err'));
        }
      });

      $id('bpModeBtn')?.addEventListener('click', async () => {
        const nextMode = (state.mode === 'window' && state.running) ? 'embedded' : 'window';
        try {
          await postJson('/api/browser/mode', { mode: nextMode });
          if (nextMode === 'embedded') setTimeout(syncViewportToServer, 120);
        } catch (e) {
          notify(e.message || '切换窗口模式失败', 'err');
        }
      });

      $id('bpReturnEmbedBtn')?.addEventListener('click', async () => {
        try {
          await postJson('/api/browser/mode', { mode: 'embedded' });
          setTimeout(syncViewportToServer, 120);
        } catch (e) {
          notify(e.message, 'err');
        }
      });

      $id('bpWinResumeBtn')?.addEventListener('click', async () => {
        try {
          await postJson('/api/browser/mode', { mode: 'embedded' });
          await postJson('/api/browser/agent/resume');
          setTimeout(syncViewportToServer, 120);
        } catch (e) {
          notify(e.message, 'err');
        }
      });

      $id('bpShotBtn')?.addEventListener('click', async () => {
        try {
          const d = await postJson('/api/browser/action', { action: 'screenshot' });
          notify(isZh() ? `已保存当前网页截图（${d.width}×${d.height}）` : 'Browser screenshot captured', 'ok');
        } catch (e) {
          notify(e.message || '截图失败', 'err');
        }
      });

      $id('bpSessionBtn')?.addEventListener('click', async (ev) => {
        ev.stopPropagation();
        const pop = $id('bpSessionPop');
        if (!pop) return;
        const willOpen = pop.hidden;
        if (willOpen) {
          await refreshStatus();
          renderSessionsPopover();
          pop.hidden = false;
        } else {
          pop.hidden = true;
        }
      });

      document.addEventListener('click', (ev) => {
        const pop = $id('bpSessionPop');
        if (pop && !pop.hidden && !pop.contains(ev.target) && !ev.target.closest?.('#bpSessionBtn')) {
          pop.hidden = true;
        }
      });

      $id('bpBanner')?.addEventListener('click', (ev) => {
        const apBtn = ev.target.closest?.('[data-bp-ap]');
        if (apBtn) {
          void postJson('/api/browser/agent/approval', { token: apBtn.dataset.token, decision: apBtn.dataset.bpAp }).catch(e => notify(e.message, 'err'));
          return;
        }
        const actBtn = ev.target.closest?.('[data-bp-act]');
        if (!actBtn) return;
        const act = actBtn.dataset.bpAct;
        if (act === 'pause') void postJson('/api/browser/agent/pause').catch(() => {});
        else if (act === 'resume') void postJson('/api/browser/agent/resume').catch(() => {});
        else if (act === 'stop') void postJson('/api/browser/agent/stop').catch(() => {});
        else if (act === 'popout') void postJson('/api/browser/mode', { mode: 'window' }).catch(e => notify(e.message, 'err'));
      });

      const stage = $id('bpStage');
      if (stage && typeof ResizeObserver === 'function') {
        const ro = new ResizeObserver(() => {
          if (!state.open) return;
          clearTimeout(resizeTimer);
          resizeTimer = setTimeout(syncViewportToServer, 120);
        });
        ro.observe(stage);
      }
    });
  }

  globalThis.ccodeOpenBrowser = (url) => void openBrowserPane(url);
  globalThis.ccodeCloseBrowser = closeBrowserPane;
  globalThis.ccodeToggleBrowser = toggleBrowserPane;
  globalThis.ccodeIsBrowserOpen = () => !!state.open;
  globalThis.ccodeBrowserState = () => ({ ...state });
  globalThis.ccodeBrowserApplyState = applyState;
  globalThis.ccodeBrowserProgress = (event) => {
    if (!event || typeof event !== 'object') return;
    if (event.open_browser && !state.open) {
      void openBrowserPane();
    }
    if (event.phase === 'end') {
      void refreshStatus();
    } else if (state.open && ws?.readyState !== 1) {
      void refreshStatus();
    }
  };
})();
