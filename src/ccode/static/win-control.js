// ─── Desktop Control Center & Native Desktop UX Enhancements (Windows & macOS) ─
(function () {
  const SC = desktopShortcuts();
  const { mac: isMacPlatform, mod: MOD_LABEL, shift: MOD_SHIFT_LABEL, alt: MOD_ALT_LABEL } = SC;
  const isWinPlatform = !isMacPlatform && (document.documentElement.classList.contains('win-client') ||
    /Win/i.test(navigator.platform || navigator.userAgent || ''));
  const isDesktopPlatform = isWinPlatform || isMacPlatform;
  const OS_NAME = isMacPlatform ? 'macOS' : 'Windows';
  const FILE_MGR = isMacPlatform ? 'Finder' : 'Explorer';
  const GLOBAL_HOTKEY_LABEL = SC.globalHotkey || (isMacPlatform ? '⌃⌥C' : 'Ctrl+Alt+C');
  const isEn = () => (typeof lang !== 'undefined' ? lang === 'en' : localStorage.getItem('cyberfox_lang') === 'en');
  const tx = (zhStr, enStr) => (isEn() ? enStr : zhStr);
  const fileMgrLabel = () => (isMacPlatform ? 'Finder' : tx('资源管理器', 'Explorer'));

  function h(tag, cls, text) {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    return el;
  }

  function formatUptime(sec) {
    const total = Math.max(0, Number(sec) || 0);
    const d = Math.floor(total / 86400);
    const hrs = Math.floor((total % 86400) / 3600);
    const mins = Math.floor((total % 3600) / 60);
    if (d > 0) return `${d}天 ${hrs}小时`;
    return `${hrs}小时 ${mins}分`;
  }

  // Normalize shortcut labels to match host OS (Windows: Ctrl/Alt/Shift, macOS: ⌘/⌥/⇧)
  function normalizeDesktopShortcuts(root) {
    if (!isDesktopPlatform || !root) return;
    if (isWinPlatform) {
      const replaceGlyphs = (str) =>
        str
          .replace(/⌘⇧|⇧⌘/g, 'Ctrl+Shift+')
          .replace(/⌘⌥|⌥⌘/g, 'Ctrl+Alt+')
          .replace(/⌘/g, 'Ctrl+')
          .replace(/⌥/g, 'Alt+')
          .replace(/⇧/g, 'Shift+');
      root.querySelectorAll('[title]').forEach((el) => {
        const t = el.getAttribute('title');
        if (t && /[⌘⌥⇧]/.test(t)) el.setAttribute('title', replaceGlyphs(t));
      });
      root.querySelectorAll('.cp-kbd-key, kbd, .cmdk-kbd').forEach((el) => {
        if (el.textContent === '⌘') el.textContent = 'Ctrl';
        else if (el.textContent === '⌥') el.textContent = 'Alt';
        else if (el.textContent === '⇧') el.textContent = 'Shift';
        else if (el.textContent && /[⌘⌥⇧]/.test(el.textContent)) {
          el.textContent = replaceGlyphs(el.textContent);
        }
      });
    } else if (isMacPlatform) {
      const toMacGlyphs = (str) =>
        str
          .replace(/Ctrl\+Shift\+/g, '⌘⇧')
          .replace(/Ctrl\+Alt\+/g, '⌘⌥')
          .replace(/Ctrl\+Enter/g, '⌘↩')
          .replace(/Ctrl\+\//g, '⌘/')
          .replace(/Ctrl\+([A-Za-z,])/g, '⌘$1');
      root.querySelectorAll('[title]').forEach((el) => {
        const t = el.getAttribute('title');
        if (t && /Ctrl\+/.test(t) && !/Ctrl\+C/.test(t)) el.setAttribute('title', toMacGlyphs(t));
      });
      const steerText = root.querySelector ? root.querySelector('#composerSteerText') : null;
      if (steerText && steerText.textContent && /Ctrl\+Enter/.test(steerText.textContent)) {
        steerText.textContent = '执行中 · ↩ 排队下一轮 · ⌘↩ 立即引导';
      }
    }
  }

  const SVG = {
    menu: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><line x1="4" y1="7" x2="20" y2="7"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="17" x2="20" y2="17"/></svg>',
    cpu: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg>',
    window: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2.5"/><line x1="3" y1="9" x2="21" y2="9"/></svg>',
    network: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M2 12h20"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>',
    camera: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>',
    terminal: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>',
    extTerm: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><polyline points="7 10 10 12.5 7 15"/><line x1="12" y1="15" x2="16" y2="15"/></svg>',
    folder: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7V5h6l2 2h10v12H3Z"/></svg>',
    note: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>',
    calc: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="2" width="16" height="20" rx="2"/><line x1="8" y1="6" x2="16" y2="6"/><line x1="8" y1="11" x2="8.01" y2="11"/><line x1="12" y1="11" x2="12.01" y2="11"/><line x1="16" y1="11" x2="16.01" y2="11"/><line x1="8" y1="15" x2="8.01" y2="15"/><line x1="12" y1="15" x2="12.01" y2="15"/><line x1="16" y1="15" x2="16.01" y2="15"/></svg>',
    activity: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>',
    sliders: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="2" y1="14" x2="6" y2="14"/><line x1="10" y1="8" x2="14" y2="8"/><line x1="18" y1="16" x2="22" y2="16"/></svg>',
    sun: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>',
    moon: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>',
    search: '<svg width="13.5" height="13.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>',
    winMin: '<svg width="11" height="11" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.35"><line x1="2" y1="6" x2="10" y2="6"/></svg>',
    winMax: '<svg width="11" height="11" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.25"><rect x="2" y="2" width="8" height="8" rx="1"/></svg>',
    winRestore: '<svg width="11" height="11" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.2"><rect x="2" y="3.5" width="6.5" height="6.5" rx="1"/><path d="M4 3.5V2.3c0-.4.3-.8.8-.8h4.9c.4 0 .8.3.8.8v4.9c0 .4-.3.8-.8.8H8.5"/></svg>',
    winClose: '<svg width="11" height="11" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.35"><line x1="2" y1="2" x2="10" y2="10"/><line x1="10" y1="2" x2="2" y2="10"/></svg>',
    platformLogo: isMacPlatform
      ? '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 3a3 3 0 0 0-3 3v12a3 3 0 0 0 3 3 3 3 0 0 0 3-3 3 3 0 0 0-3-3H6a3 3 0 0 0-3 3 3 3 0 0 0 3 3 3 3 0 0 0 3-3V6a3 3 0 0 0-3-3 3 3 0 0 0-3 3 3 3 0 0 0 3 3h12a3 3 0 0 0 3-3 3 3 0 0 0-3-3z"/></svg>'
      : '<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><rect x="3" y="3" width="8.2" height="8.2" rx="0.9"/><rect x="12.8" y="3" width="8.2" height="8.2" rx="0.9"/><rect x="3" y="12.8" width="8.2" height="8.2" rx="0.9"/><rect x="12.8" y="12.8" width="8.2" height="8.2" rx="0.9"/></svg>',
    platformLogoSm: isMacPlatform
      ? '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M18 3a3 3 0 0 0-3 3v12a3 3 0 0 0 3 3 3 3 0 0 0 3-3 3 3 0 0 0-3-3H6a3 3 0 0 0-3 3 3 3 0 0 0 3 3 3 3 0 0 0 3-3V6a3 3 0 0 0-3-3 3 3 0 0 0-3 3 3 3 0 0 0 3 3h12a3 3 0 0 0 3-3 3 3 0 0 0-3-3z"/></svg>'
      : '<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><rect x="3" y="3" width="8.2" height="8.2" rx="0.9"/><rect x="12.8" y="3" width="8.2" height="8.2" rx="0.9"/><rect x="3" y="12.8" width="8.2" height="8.2" rx="0.9"/><rect x="12.8" y="12.8" width="8.2" height="8.2" rx="0.9"/></svg>',
  };

  // Keep the desktop tools together in Control Center.
  function enhanceEmptyThread() {
    if (!isDesktopPlatform) return;
    const inner = document.querySelector('#homeTools .home-examples');
    if (!inner || inner.querySelector('.win-starters-wrap')) return;

    const wrap = h('div', 'win-starters-wrap');
    const openLink = h('button', 'win-starters-link',
      lang === 'en' ? 'Open Control Center →' : '打开操控中心 →');
    openLink.type = 'button';
    openLink.addEventListener('click', () => openControlCenter());
    wrap.append(openLink);
    inner.append(wrap);
  }

  function desktopStarters() {
    const grid = h('div', 'win-starters');
    const starters = [
      {
        icon: SVG.cpu,
        title: '查看本机系统与进程',
        desc: '实时检查 CPU、内存、磁盘与高占用进程',
        prompt: `帮我查看当前 ${OS_NAME} 系统的 CPU、内存、磁盘占用情况以及内存占用前 10 的进程。`,
      },
      {
        icon: SVG.window,
        title: '管理当前桌面窗口',
        desc: '列出可见桌面窗口并支持切换、整理或关闭',
        prompt: `列出当前 ${OS_NAME} 桌面上所有可见窗口和运行中应用的标题、进程与尺寸。`,
      },
      {
        icon: SVG.network,
        title: '排查本机监听端口',
        desc: '检查本机开放端口与对应服务进程',
        prompt: '检查本机当前所有监听中的 TCP 端口及其对应的进程。',
      },
      {
        icon: SVG.camera,
        title: '截屏并分析当前屏幕',
        desc: `截取 ${OS_NAME} 桌面保存并分析画面内容`,
        prompt: `帮我截取当前 ${OS_NAME} 屏幕并告诉我截图路径与分辨率。`,
      },
    ];

    starters.forEach((item) => {
      const btn = h('button', 'win-starter-card');
      btn.type = 'button';
      const ico = h('span', 'win-starter-ico');
      ico.innerHTML = item.icon;
      const body = h('span', 'win-starter-body');
      body.append(h('strong', '', item.title), h('span', '', item.desc));
      btn.append(ico, body);
      btn.addEventListener('click', () => {
        const input = document.getElementById('userInput');
        if (!input) return;
        closeControlCenter();
        const separator = input.value && !input.value.endsWith('\n') ? '\n\n' : '';
        input.setRangeText(separator + item.prompt, input.value.length, input.value.length, 'end');
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.focus();
      });
      grid.append(btn);
    });
    return grid;
  }

  // ─── Windows Control Center Modal ──────────────────────────────────────────
  const LIVE_MIN_MS = 100;
  const LIVE_MAX_MS = 60000;
  const LIVE_PRESET_MS = [200, 500, 1000, 2000, 5000, 10000];
  const LIVE_STORAGE_INTERVAL = 'ccode_wcc_live_interval';
  const LIVE_STORAGE_ENABLED = 'ccode_wcc_live_enabled';
  const MINI_PILL_STORAGE = 'ccode_tb_telemetry_pill';

  let expandedProcPid = null;
  const procDetailCache = new Map();
  let miniPillEnabled = (() => {
    try { return localStorage.getItem(MINI_PILL_STORAGE) === '1'; } catch (_) { return false; }
  })();
  let miniPillEl = null;
  let miniPillTimer = null;
  let winState = {
    maximized: Boolean(window.ccodeNative?.maximized),
    closeToTray: Boolean(window.ccodeNative?.closeToTray),
    closeBehavior: String(window.ccodeNative?.closeBehavior || (window.ccodeNative?.closeToTray ? 'tray' : 'exit')),
    showMenuBar: window.ccodeNative?.showMenuBar !== undefined ? Boolean(window.ccodeNative.showMenuBar) : true,
    hotKeyEnabled: Boolean(window.ccodeNative?.hotKeyEnabled),
    followSystemTheme: Boolean(window.ccodeNative?.followSystemTheme),
    autostart: Boolean(window.ccodeNative?.autostart),
    contextMenu: Boolean(window.ccodeNative?.contextMenu),
    safeRender: Boolean(window.ccodeNative?.safeRender),
  };
  let winMaxBtnEl = null;
  let winCloseBtnEl = null;
  let closeBehaviorSelectEl = null;
  const menuCheckEls = {};
  let refreshDesktopLabels;
  const settingsSwitchEls = {};

  function syncNativeStateUI() {
    document.documentElement.classList.toggle('win-is-maximized', Boolean(winState.maximized));
    if (winMaxBtnEl) {
      winMaxBtnEl.innerHTML = winState.maximized ? SVG.winRestore : SVG.winMax;
      winMaxBtnEl.title = winState.maximized ? '向下还原' : '最大化';
    }
    if (winCloseBtnEl) {
      const cb = winState.closeBehavior || (winState.closeToTray ? 'tray' : 'exit');
      winCloseBtnEl.title = cb === 'tray'
        ? tx('最小化到系统托盘', 'Minimize to tray')
        : cb === 'minimize'
          ? tx('最小化到任务栏', 'Minimize to taskbar')
          : tx('关闭并退出', 'Close and exit');
    }
    if (closeBehaviorSelectEl) {
      const cb = winState.closeBehavior || (winState.closeToTray ? 'tray' : 'exit');
      if (closeBehaviorSelectEl.value !== cb) {
        closeBehaviorSelectEl.value = cb;
      }
      window.ccodeSyncSettingsSelects?.();
    }
    const syncPair = (key, on, onLabel, offLabel) => {
      if (menuCheckEls[key]) {
        menuCheckEls[key].textContent = on ? onLabel : offLabel;
        menuCheckEls[key].classList.toggle('is-on', on);
      }
      if (settingsSwitchEls[key]) {
        settingsSwitchEls[key].classList.toggle('is-on', on);
        settingsSwitchEls[key].setAttribute('aria-checked', String(on));
      }
    };
    syncPair('closeToTray', winState.closeToTray, '✓ 已开启', '关闭');
    syncPair('showMenuBar', winState.showMenuBar, '✓ 显示', '隐藏');
    syncPair('hotKeyEnabled', winState.hotKeyEnabled, '✓ 已开启', '关闭');
    syncPair('followSystemTheme', winState.followSystemTheme, '✓ 已开启', '关闭');
    syncPair('autostart', winState.autostart, '✓ 已开启', '关闭');
    syncPair('contextMenu', winState.contextMenu, '✓ 已开启', '关闭');
    syncPair('safeRender', winState.safeRender, '✓ 已开启', '关闭');
    syncPair('miniPill', miniPillEnabled, '✓ 显示', '隐藏');
  }

  window.__ccodeWinState = function (patch) {
    if (!patch || typeof patch !== 'object') return;
    if (typeof patch.maximized === 'boolean') winState.maximized = patch.maximized;
    if (typeof patch.closeToTray === 'boolean') {
      winState.closeToTray = patch.closeToTray;
      if (typeof patch.closeBehavior !== 'string') {
        winState.closeBehavior = patch.closeToTray ? 'tray' : (winState.closeBehavior === 'minimize' ? 'minimize' : 'exit');
      }
    }
    if (typeof patch.closeBehavior === 'string' && ['exit', 'minimize', 'tray'].includes(patch.closeBehavior)) {
      winState.closeBehavior = patch.closeBehavior;
      winState.closeToTray = patch.closeBehavior === 'tray';
    }
    if (typeof patch.showMenuBar === 'boolean') winState.showMenuBar = patch.showMenuBar;
    if (typeof patch.hotKeyEnabled === 'boolean') winState.hotKeyEnabled = patch.hotKeyEnabled;
    if (typeof patch.followSystemTheme === 'boolean') winState.followSystemTheme = patch.followSystemTheme;
    if (typeof patch.autostart === 'boolean') winState.autostart = patch.autostart;
    if (typeof patch.contextMenu === 'boolean') winState.contextMenu = patch.contextMenu;
    if (typeof patch.safeRender === 'boolean') winState.safeRender = patch.safeRender;
    if (winMaxBtnEl) {
      if (typeof patch.maxHover === 'boolean') winMaxBtnEl.classList.toggle('is-nc-hover', patch.maxHover);
      if (typeof patch.maxActive === 'boolean') winMaxBtnEl.classList.toggle('is-nc-active', patch.maxActive);
    }
    syncNativeStateUI();
    if (typeof patch.maximized === 'boolean' || patch.dpiChanged) scheduleMaxButtonRectSync();
  };

  // Sync native taskbar/Dock progress & background completion notification
  function installTaskbarProgressObserver() {
    if (!window.ccodeNative?.setTaskbarProgress) return;
    const statusEl = document.getElementById('statusLabel') || document.getElementById('agentStatus');
    if (!statusEl || statusEl.dataset.winTaskbarObserved) return;
    statusEl.dataset.winTaskbarObserved = '1';
    let wasBusy = false;
    let busyStartedAt = 0;

    const syncFromStatus = () => {
      const txt = (statusEl.textContent || '').trim();
      const cls = statusEl.className || '';
      const isErr = /\berr|error|fail/i.test(cls) || /失败|错误/.test(txt);
      const isBusy =
        /\bworking|busy|running|scan/i.test(cls) ||
        /思考|运行|执行|扫描|生成|处理|连接中/.test(txt);

      if (isBusy && !wasBusy) {
        wasBusy = true;
        busyStartedAt = Date.now();
        window.ccodeNative.setTaskbarProgress('indeterminate');
      } else if (!isBusy && wasBusy) {
        wasBusy = false;
        const elapsed = Date.now() - busyStartedAt;
        if (isErr) {
          window.ccodeNative.setTaskbarProgress('error', 100, 100);
          setTimeout(() => window.ccodeNative?.setTaskbarProgress('none'), 3500);
        } else {
          window.ccodeNative.setTaskbarProgress('none');
        }
        if (elapsed >= 4000 && (document.hidden || !document.hasFocus())) {
          window.ccodeNative.notifyBackground?.(
            isErr ? 'ccode 任务异常结束' : 'ccode 任务已完成',
            isErr ? '请点击恢复窗口查看错误详情' : '耗时 ' + Math.round(elapsed / 1000) + ' 秒，点击恢复窗口查看结果'
          );
        }
      }
    };

    new MutationObserver(syncFromStatus).observe(statusEl, {
      attributes: true,
      childList: true,
      characterData: true,
      subtree: true,
    });
    window.addEventListener('focus', () => {
      if (!wasBusy) window.ccodeNative?.setTaskbarProgress('none');
    });
  }

  let maxBtnRectTimer = null;
  function syncMaxButtonRectNow() {
    if (!window.ccodeNative?.setMaxButtonRect || !winMaxBtnEl) return;
    // Disable HTMAXBUTTON hit-test whenever any modal backdrop overlays the titlebar
    const overlayOpen =
      (backdrop && !backdrop.hidden) ||
      Boolean(document.querySelector('.settings-backdrop:not([hidden]), .modal-backdrop.open, .cp-overlay:not([hidden])'));
    if (overlayOpen) {
      window.ccodeNative.setMaxButtonRect(null);
      return;
    }
    const r = winMaxBtnEl.getBoundingClientRect();
    if (!r || r.width <= 0 || r.height <= 0) {
      window.ccodeNative.setMaxButtonRect(null);
      return;
    }
    const dpr = window.devicePixelRatio || 1;
    window.ccodeNative.setMaxButtonRect({
      left: Math.round(r.left * dpr),
      top: Math.round(r.top * dpr),
      right: Math.round(r.right * dpr),
      bottom: Math.round(r.bottom * dpr),
    });
  }
  function scheduleMaxButtonRectSync() {
    if (maxBtnRectTimer) clearTimeout(maxBtnRectTimer);
    maxBtnRectTimer = setTimeout(() => {
      maxBtnRectTimer = null;
      syncMaxButtonRectNow();
    }, 60);
  }

  function updateMiniTelemetryPill(overview) {
    if (!miniPillEl || !overview || !overview.system) return;
    const cpu = Math.round(Number(overview.system.cpu_percent || 0));
    const mem = Math.round(Number(overview.system.memory?.percent || 0));
    const dot = miniPillEl.querySelector('.tb-tele-dot');
    const txt = miniPillEl.querySelector('.tb-tele-txt');
    if (txt) txt.textContent = `CPU ${cpu}% · MEM ${mem}%`;
    if (dot) {
      dot.classList.toggle('is-warn', cpu >= 72 || mem >= 78);
      dot.classList.toggle('is-danger', cpu >= 88 || mem >= 90);
    }
  }

  let miniRequestPending = false;
  async function pollMiniTelemetry() {
    if (miniRequestPending) return;
    if (!miniPillEnabled || !miniPillEl || document.hidden) return;
    if (backdrop && !backdrop.hidden) return;
    miniRequestPending = true;
    try {
      // Lightweight CPU+MEM only: avoids enumerating desktop windows every 3s on macOS.
      const ov = await api('/api/windows/overview?scope=telemetry');
      if (ov && ov.supported !== false) {
        updateMiniTelemetryPill(ov);
        if (cachedOverview && cachedOverview.system && ov.system) {
          cachedOverview.system.cpu_percent = ov.system.cpu_percent;
          if (ov.system.memory) cachedOverview.system.memory = ov.system.memory;
        }
      }
    } catch (_) {} finally { miniRequestPending = false; }
  }

  function startMiniTelemetryLoop() {
    if (miniPillTimer) clearInterval(miniPillTimer);
    miniPillTimer = null;
    if (!miniPillEnabled || !miniPillEl) return;
    pollMiniTelemetry();
    miniPillTimer = setInterval(pollMiniTelemetry, 3000);
  }

  function clampLiveMs(val) {
    const n = Math.round(Number(val));
    if (!Number.isFinite(n)) return 1000;
    return Math.max(LIVE_MIN_MS, Math.min(LIVE_MAX_MS, n));
  }

  function loadStoredInterval() {
    try {
      const raw = localStorage.getItem(LIVE_STORAGE_INTERVAL);
      if (raw != null && raw !== '') return clampLiveMs(raw);
    } catch (_) {}
    return 1000;
  }

  function loadStoredLiveEnabled() {
    try {
      return localStorage.getItem(LIVE_STORAGE_ENABLED) === '1';
    } catch (_) {
      return false;
    }
  }

  let backdrop = null;
  let activeTab = 'overview';
  let cachedOverview = null;
  let cachedNet = null;
  let lastNetFetchTs = 0;
  let searchQuery = '';
  let procSortBy = 'mem';
  let clipDraft = '';
  let loading = false;
  let liveEnabled = loadStoredLiveEnabled();
  let liveIntervalMs = loadStoredInterval();
  let liveTimer = null;
  let liveBtnEl = null;
  let liveInputEl = null;
  let livePresetEl = null;
  let liveGroupEl = null;
  let syncMetaEl = null;
  let tabInkEl = null;
  let closeAnimTimer = null;
  let lastUpdatedAt = null;
  let lastFetchMs = null;
  const cpuHistory = [];
  const memHistory = [];
  const netHistory = [];

  function formatNetRate(kbps) {
    const v = Math.max(0, Number(kbps) || 0);
    if (v >= 1024) return `${(v / 1024).toFixed(2)} MB/s`;
    return `${v.toFixed(1)} KB/s`;
  }

  function formatIntervalLabel(ms) {
    return `${clampLiveMs(ms)}ms`;
  }

  function formatClock(date) {
    if (!date) return '--:--:--';
    const pad = (n) => String(n).padStart(2, '0');
    return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
  }

  function syncLiveControls() {
    if (liveGroupEl) {
      liveGroupEl.classList.toggle('is-live', liveEnabled);
    }
    if (liveBtnEl) {
      liveBtnEl.classList.toggle('is-live', liveEnabled);
      liveBtnEl.setAttribute('aria-pressed', String(liveEnabled));
      liveBtnEl.title = liveEnabled
        ? `实时监控已开启（每 ${formatIntervalLabel(liveIntervalMs)} 刷新）`
        : `开启实时监控（每 ${formatIntervalLabel(liveIntervalMs)} 刷新）`;
    }
    if (liveInputEl && document.activeElement !== liveInputEl) {
      liveInputEl.value = String(liveIntervalMs);
    }
    if (livePresetEl) {
      const isPreset = LIVE_PRESET_MS.includes(liveIntervalMs);
      livePresetEl.value = isPreset ? String(liveIntervalMs) : 'custom';
    }
    if (syncMetaEl) {
      const timeText = lastUpdatedAt ? formatClock(lastUpdatedAt) : '--:--:--';
      const rttText = lastFetchMs != null ? ` · 耗时 ${lastFetchMs}ms` : '';
      syncMetaEl.textContent = liveEnabled
        ? `自动 ${formatIntervalLabel(liveIntervalMs)}${rttText} · ${timeText}`
        : `手动${rttText} · ${timeText}`;
      syncMetaEl.classList.toggle('is-live', liveEnabled);
    }
  }

  function applyLiveInterval(nextRaw, announce = true) {
    const clamped = clampLiveMs(nextRaw);
    liveIntervalMs = clamped;
    if (!liveEnabled) liveEnabled = true;
    if (liveInputEl) liveInputEl.value = String(clamped);
    persistLivePrefs();
    syncLiveControls();
    refreshData(false, true);
    startLiveMonitor();
    if (announce) showToast(`实时监控间隔已设为 ${clamped}ms`, 'ok');
  }

  function persistLivePrefs() {
    try {
      localStorage.setItem(LIVE_STORAGE_INTERVAL, String(liveIntervalMs));
      localStorage.setItem(LIVE_STORAGE_ENABLED, liveEnabled ? '1' : '0');
    } catch (_) {}
  }

  function stopLiveMonitor() {
    if (liveTimer) {
      clearInterval(liveTimer);
      liveTimer = null;
    }
  }

  function startLiveMonitor() {
    stopLiveMonitor();
    if (!liveEnabled || !backdrop || backdrop.hidden) return;
    liveTimer = setInterval(() => {
      if (!liveEnabled || !backdrop || backdrop.hidden || document.hidden || loading) return;
      const activeEl = document.activeElement;
      if (activeEl && activeEl.classList && (activeEl.classList.contains('wcc-search') || activeEl.classList.contains('wcc-live-ms-input'))) return;
      if (activeEl && activeEl.closest && activeEl.closest('.wcc-clip-box')) return;
      refreshData(false, true);
    }, liveIntervalMs);
  }

  function pushTelemetrySample(overview) {
    if (!overview || !overview.system) return;
    const cpu = Math.max(0, Math.min(100, Number(overview.system.cpu_percent || 0)));
    const mem = Math.max(0, Math.min(100, Number(overview.system.memory?.percent || 0)));
    const net = overview.system.network || {};
    const totalKbps = Math.max(0, Number(net.rx_kbps || 0) + Number(net.tx_kbps || 0));
    cpuHistory.push(cpu);
    memHistory.push(mem);
    netHistory.push(totalKbps);
    if (cpuHistory.length > 36) cpuHistory.shift();
    if (memHistory.length > 36) memHistory.shift();
    if (netHistory.length > 36) netHistory.shift();
  }

  function buildScaledSparklineSvg(values, strokeColor, gradId) {
    const peak = Math.max(64, ...values.map((v) => Number(v) || 0));
    const normalized = values.map((v) => Math.min(100, ((Number(v) || 0) / peak) * 100));
    return buildSparklineSvg(normalized, strokeColor, gradId);
  }

  function buildSparklineSvg(values, strokeColor, gradId) {
    const w = 160;
    const hgt = 26;
    const padY = 3;
    const pts = values.length ? values : [0];
    const coords = pts.map((v, idx) => {
      const x = pts.length === 1 ? w : (idx / (pts.length - 1)) * w;
      const clamped = Math.max(0, Math.min(100, Number(v) || 0));
      const y = hgt - padY - (clamped / 100) * (hgt - padY * 2);
      return [Number(x.toFixed(1)), Number(y.toFixed(1))];
    });
    const linePts =
      pts.length === 1
        ? `0,${coords[0][1]} ${w},${coords[0][1]}`
        : coords.map(([x, y]) => `${x},${y}`).join(' ');
    const areaPts = `0,${hgt} ${linePts} ${w},${hgt}`;
    const last = coords[coords.length - 1];
    return (
      `<svg class="wcc-spark" viewBox="0 0 ${w} ${hgt}" preserveAspectRatio="none" aria-hidden="true">` +
      `<defs><linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">` +
      `<stop offset="0%" stop-color="${strokeColor}" stop-opacity="0.28"/>` +
      `<stop offset="100%" stop-color="${strokeColor}" stop-opacity="0.01"/>` +
      `</linearGradient></defs>` +
      `<polygon points="${areaPts}" fill="url(#${gradId})"/>` +
      `<polyline points="${linePts}" fill="none" stroke="${strokeColor}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>` +
      `<circle cx="${last[0]}" cy="${last[1]}" r="2.4" fill="${strokeColor}"/>` +
      `</svg>`
    );
  }

  async function copyQuickText(text, label) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        await api('/api/windows/clipboard', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text }),
        });
      }
      showToast(`已复制 ${label || text}`, 'ok');
    } catch (e) {
      showToast('复制失败：' + e.message, 'err');
    }
  }

  async function api(url, opts) {
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || data.error || `HTTP ${res.status}`);
    return data;
  }

  function showToast(msg, kind = 'inf') {
    if (typeof window.toast === 'function') window.toast(msg, kind);
  }

  function buildDiagnosticMarkdown() {
    if (!cachedOverview || !cachedOverview.system) return '';
    const sys = cachedOverview.system || {};
    const mem = sys.memory || {};
    const net = sys.network || {};
    const lines = [
      `## ${OS_NAME} 系统实时诊断快照 (${formatClock(new Date())})`,
      `- 主机 / 系统：${sys.hostname || '--'} · ${sys.os || OS_NAME} (${sys.arch || ''}) · 运行时间 ${formatUptime(sys.uptime_seconds)}`,
      `- CPU / 内存：CPU ${sys.cpu_percent ?? 0}% (${sys.cpu_cores || 1} 逻辑核心) · 内存 ${mem.used_gb ?? 0}/${mem.total_gb ?? 0} GiB (${mem.percent ?? 0}%)`,
      `- 实时网络：下载 ${formatNetRate(net.rx_kbps)} · 上传 ${formatNetRate(net.tx_kbps)} · IPv4：${(sys.ipv4 || []).join(', ') || '127.0.0.1'}`,
    ];
    if (Array.isArray(sys.drives) && sys.drives.length) {
      lines.push('- 磁盘分区：' + sys.drives.map((d) => `${d.drive} ${d.free_gb}GB可用(${d.percent}%)`).join(' | '));
    }
    const topProcs = (cachedOverview.processes || []).slice(0, 8);
    if (topProcs.length) {
      lines.push('', '### 内存占用 Top 8 进程');
      topProcs.forEach((p) => lines.push(`- \`${p.name}\` (PID ${p.pid}): ${p.memory_mb} MB · CPU ${p.cpu_s}s`));
    }
    if (cachedNet && Array.isArray(cachedNet.ports) && cachedNet.ports.length) {
      lines.push('', '### 监听 TCP 端口（前 10）');
      cachedNet.ports.slice(0, 10).forEach((pt) => lines.push(`- \`${pt.addr}:${pt.port}\` · ${pt.process || 'unknown'} (PID ${pt.pid})`));
    }
    return lines.join('\n');
  }

  function buildModal() {
    if (backdrop) return backdrop;
    backdrop = h('div', 'wcc-backdrop');
    backdrop.id = 'winControlModal';
    backdrop.hidden = true;
    backdrop.addEventListener('click', (e) => {
      if (e.target === backdrop) closeControlCenter();
    });

    const modal = h('div', 'wcc-modal');
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-modal', 'true');
    modal.setAttribute('aria-label', `${OS_NAME} 操控中心`);

    // Header
    const hdr = h('div', 'wcc-hdr');
    const titleGroup = h('div', 'wcc-title-group');
    const logo = h('div', 'wcc-logo');
    logo.innerHTML = SVG.platformLogo;
    const ttext = h('div');
    ttext.append(
      h('h2', '', tx(`${OS_NAME} 控制中心`, `${OS_NAME} Control Center`)),
      h('p', '', tx('系统监控 · 窗口操控 · 进程管理 · 截屏与剪贴板 · 外部终端', 'System monitor · Windows · Processes · Screenshot & Clipboard · Terminal'))
    );
    titleGroup.append(logo, ttext);

    const hdrActions = h('div', 'wcc-hdr-actions');
    liveGroupEl = h('div', 'wcc-live-group');
    liveBtnEl = h('button', 'wcc-btn wcc-live-btn');
    liveBtnEl.type = 'button';
    liveBtnEl.setAttribute('aria-pressed', String(liveEnabled));
    liveBtnEl.append(h('span', 'wcc-live-dot'), h('span', '', tx('实时监控', 'Live')));
    liveBtnEl.addEventListener('click', () => {
      liveEnabled = !liveEnabled;
      persistLivePrefs();
      syncLiveControls();
      if (liveEnabled) {
        refreshData(false, true);
        startLiveMonitor();
      } else {
        stopLiveMonitor();
      }
    });

    const msWrap = h('label', 'wcc-live-ms-wrap');
    msWrap.title = `自定义刷新间隔（${LIVE_MIN_MS}–${LIVE_MAX_MS} ms，按 Enter 生效）`;
    liveInputEl = h('input', 'wcc-live-ms-input');
    liveInputEl.id = 'wccLiveInterval';
    liveInputEl.type = 'number';
    liveInputEl.min = String(LIVE_MIN_MS);
    liveInputEl.max = String(LIVE_MAX_MS);
    liveInputEl.step = '100';
    liveInputEl.value = String(liveIntervalMs);
    liveInputEl.setAttribute('aria-label', '监控刷新间隔（毫秒）');
    liveInputEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        applyLiveInterval(liveInputEl.value, true);
        liveInputEl.blur();
      }
    });
    liveInputEl.addEventListener('change', () => {
      applyLiveInterval(liveInputEl.value, true);
    });
    msWrap.append(liveInputEl, h('span', 'wcc-live-unit', 'ms'));

    livePresetEl = h('select', 'wcc-live-preset');
    livePresetEl.id = 'wccLivePreset';
    livePresetEl.setAttribute('aria-label', '快捷选择毫秒刷新间隔');
    livePresetEl.title = '快捷选择刷新周期 (ms)';
    LIVE_PRESET_MS.forEach((ms) => {
      const opt = h('option', '', `${ms}ms`);
      opt.value = String(ms);
      if (ms === liveIntervalMs) opt.selected = true;
      livePresetEl.append(opt);
    });
    const customOpt = h('option', '', '自定义');
    customOpt.value = 'custom';
    customOpt.disabled = true;
    livePresetEl.append(customOpt);
    livePresetEl.addEventListener('change', () => {
      if (livePresetEl.value === 'custom') return;
      applyLiveInterval(livePresetEl.value, true);
    });

    liveGroupEl.append(liveBtnEl, msWrap, livePresetEl);

    const refreshBtn = h('button', 'wcc-btn', tx('刷新状态', 'Refresh'));
    refreshBtn.type = 'button';
    refreshBtn.addEventListener('click', () => refreshData(true));
    const closeBtn = h('button', 'wcc-btn', tx('关闭', 'Close'));
    closeBtn.type = 'button';
    closeBtn.addEventListener('click', closeControlCenter);
    hdrActions.append(liveGroupEl, refreshBtn, closeBtn);
    hdr.append(titleGroup, hdrActions);

    // Tabs + sliding spring indicator + live sync status clock
    const tabs = h('div', 'wcc-tabs');
    tabInkEl = h('span', 'wcc-tab-ink');
    tabInkEl.setAttribute('aria-hidden', 'true');
    const tabDefs = [
      ['overview', tx('系统总览', 'Overview')],
      ['windows', tx('桌面窗口', 'Windows')],
      ['processes', tx('进程与端口', 'Processes')],
    ];
    tabDefs.forEach(([id, label]) => {
      const btn = h('button', 'wcc-tab' + (id === activeTab ? ' is-active' : ''), label);
      btn.type = 'button';
      btn.dataset.wccTab = id;
      btn.setAttribute('aria-pressed', String(id === activeTab));
      const mark = {overview:'board', windows:'display', processes:'activity'}[id];
      btn.insertAdjacentHTML('afterbegin', window.CCodeUI.icon(mark));
      btn.addEventListener('click', () => {
        if (activeTab === id) return;
        activeTab = id;
        tabs.querySelectorAll('.wcc-tab').forEach(b => {
          b.classList.toggle('is-active', b.dataset.wccTab === id);
          b.setAttribute('aria-pressed', String(b.dataset.wccTab === id));
        });
        updateTabInk();
        if (id === 'processes' && !cachedNet) loadNetServices();
        if (id === 'windows' && (!cachedOverview || !Array.isArray(cachedOverview.windows))) {
          renderBody(true);
          refreshData(false, Boolean(cachedOverview && cachedOverview.windows));
          return;
        }
        renderBody(true);
      });
      tabs.append(btn);
    });
    syncMetaEl = h('span', 'wcc-sync-meta', '等待读取');
    tabs.append(tabInkEl, syncMetaEl);

    const body = h('div', 'wcc-body');
    body.id = 'wccBody';

    const foot = h('div', 'wcc-foot');
    const footKeys = h('div', 'wcc-foot-keys');
    footKeys.innerHTML =
      '<span><kbd>1</kbd><kbd>2</kbd><kbd>3</kbd> 切页</span>' +
      `<span><kbd>${MOD_SHIFT_LABEL}D</kbd> 开关</span>` +
      `<span><kbd>${GLOBAL_HOTKEY_LABEL}</kbd> 全局唤醒</span>` +
      '<span><kbd>Esc</kbd> 关闭</span>';
    const footActs = h('div', 'wcc-foot-acts');
    const copyReportBtn = h('button', 'wcc-btn', '复制诊断报告');
    copyReportBtn.type = 'button';
    copyReportBtn.addEventListener('click', () => {
      const md = buildDiagnosticMarkdown();
      if (!md) return showToast('尚未读取到系统数据', 'inf');
      copyQuickText(md, '系统诊断 Markdown');
    });
    const sendAiBtn = h('button', 'wcc-btn primary', '发送给 AI 诊断');
    sendAiBtn.type = 'button';
    sendAiBtn.addEventListener('click', () => {
      const md = buildDiagnosticMarkdown();
      if (!md) return showToast('尚未读取到系统数据', 'inf');
      const input = document.getElementById('userInput');
      if (!input) return;
      input.value = `请结合以下本机 ${OS_NAME} 实时诊断快照，帮我分析系统健康状况、高占用进程及潜在优化建议：\n\n${md}`;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      closeControlCenter();
      input.focus();
      showToast('已填充系统诊断快照到对话输入框', 'ok');
    });
    footActs.append(copyReportBtn, sendAiBtn);
    foot.append(footKeys, footActs);

    modal.append(hdr, tabs, body, foot);
    backdrop.append(modal);
    document.body.append(backdrop);
    syncLiveControls();
    return backdrop;
  }

  async function refreshData(showNotice = false, silent = false) {
    if (loading) return;
    loading = true;
    if (!silent) renderBody();
    const t0 = performance.now();
    const scope = activeTab === 'windows' ? 'windows' : (activeTab === 'processes' ? 'processes' : 'overview');
    try {
      const res = await api(`/api/windows/overview?scope=${encodeURIComponent(scope)}`);
      if (res && res.supported !== false) {
        cachedOverview = {
          ...(cachedOverview || {}),
          ...res,
          system: { ...(cachedOverview?.system || {}), ...(res.system || {}) },
          windows: Array.isArray(res.windows) ? res.windows : (cachedOverview?.windows || null),
          processes: Array.isArray(res.processes) ? res.processes : (cachedOverview?.processes || []),
          permissions: res.permissions || cachedOverview?.permissions || null,
        };
      } else {
        cachedOverview = res;
      }
      lastFetchMs = Math.max(1, Math.round(performance.now() - t0));
      lastUpdatedAt = new Date();
      pushTelemetrySample(cachedOverview);
      const netDue = !cachedNet || Date.now() - lastNetFetchTs >= 2500;
      if (activeTab === 'processes' && (!silent || netDue)) await loadNetServices(silent);
      if (showNotice) showToast(`${OS_NAME} 系统状态已刷新`, 'ok');
    } catch (err) {
      if (!silent) showToast(`读取 ${OS_NAME} 状态失败：` + err.message, 'err');
    } finally {
      loading = false;
      syncLiveControls();
      if (cachedOverview) updateMiniTelemetryPill(cachedOverview);
      if (silent && activeTab === 'overview' && patchOverviewInPlace()) {
        return;
      }
      if (silent && activeTab === 'windows' && patchWindowsInPlace()) {
        return;
      }
      if (silent && activeTab === 'processes' && patchProcessesInPlace()) {
        return;
      }
      renderBody();
    }
  }

  async function loadNetServices(silent = false) {
    try {
      cachedNet = await api('/api/windows/network-services');
      lastNetFetchTs = Date.now();
    } catch (_) {
      cachedNet = null;
    }
    if (!silent) renderBody();
  }

  async function takeScreenshot(hwnd = null) {
    try {
      showToast(hwnd == null ? `正在截取 ${OS_NAME} 屏幕…` : '正在截取所选窗口…', 'inf');
      const res = await api('/api/windows/screenshot', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ hwnd }),
      });
      if (typeof window.loadFiles === 'function') await window.loadFiles();
      if (typeof window.selectFile === 'function' && res.file_id) {
        window.selectFile(res.file_id, res.filename);
      }
      showToast(`已截屏并附加：${res.filename} (${res.width}×${res.height})`, 'ok');
    } catch (err) {
      showToast('截屏失败：' + err.message, 'err');
    }
  }

  function updateTabInk() {
    if (!tabInkEl || !backdrop) return;
    const activeBtn = backdrop.querySelector('.wcc-tab.is-active');
    if (!activeBtn) {
      tabInkEl.style.opacity = '0';
      return;
    }
    const left = activeBtn.offsetLeft + 10;
    const width = Math.max(18, activeBtn.offsetWidth - 20);
    tabInkEl.style.opacity = '1';
    tabInkEl.style.width = `${width}px`;
    tabInkEl.style.transform = `translateX(${left}px)`;
  }

  function renderBody(animateTab = false) {
    const body = document.getElementById('wccBody');
    if (!body) return;
    const prevScroll = animateTab ? 0 : body.scrollTop;
    body.innerHTML = '';

    if (loading && !cachedOverview) {
      body.append(h('div', 'wcc-empty', `正在读取本机 ${OS_NAME} 状态…`));
      return;
    }
    if (!cachedOverview || cachedOverview.supported === false) {
      body.append(h('div', 'wcc-empty', '当前后端未运行在受支持的桌面环境中。'));
      return;
    }

    if (activeTab === 'overview') renderOverviewTab(body);
    else if (activeTab === 'windows') renderWindowsTab(body);
    else renderProcessesTab(body);
    if (prevScroll > 0) body.scrollTop = prevScroll;
    if (animateTab) {
      body.classList.remove('is-tab-entering');
      void body.offsetWidth;
      body.classList.add('is-tab-entering');
    }
  }

  function patchOverviewInPlace() {
    const body = document.getElementById('wccBody');
    if (!body || !cachedOverview || !cachedOverview.system) return false;
    const grid = body.querySelector('.wcc-kpi-grid');
    if (!grid) return false;
    const sys = cachedOverview.system || {};
    const mem = sys.memory || {};
    const cpuPct = Number(sys.cpu_percent || 0);
    const memPct = Number(mem.percent || 0);
    const cpuColor = cpuPct >= 88 ? 'var(--danger)' : cpuPct >= 72 ? 'var(--warning)' : 'var(--link)';
    const memColor = memPct >= 88 ? 'var(--danger)' : memPct >= 72 ? 'var(--warning)' : 'var(--success)';
    const setText = (k, v) => {
      const el = body.querySelector(`[data-wcc-field="${k}"]`);
      if (el) el.textContent = v;
    };
    setText('cpu-val', `${sys.cpu_percent ?? 0}%`);
    setText('cpu-sub', `${sys.cpu_cores || 1} 逻辑核心 · ${sys.arch || ''}`);
    const cpuSpark = body.querySelector('[data-wcc-field="cpu-spark"]');
    if (cpuSpark) cpuSpark.innerHTML = buildSparklineSvg(cpuHistory, cpuColor, 'wccCpuGrad');

    setText('mem-val', `${mem.percent ?? 0}%`);
    setText('mem-sub', `${mem.used_gb ?? 0} / ${mem.total_gb ?? 0} GiB`);
    const memSpark = body.querySelector('[data-wcc-field="mem-spark"]');
    if (memSpark) memSpark.innerHTML = buildSparklineSvg(memHistory, memColor, 'wccMemGrad');

    const primaryIp = (sys.ipv4 || [])[0] || '127.0.0.1';
    const net = sys.network || {};
    setText('uptime-val', formatUptime(sys.uptime_seconds));
    setText('uptime-sub', `${sys.hostname || ''} · ${primaryIp}`);
    setText('net-val', `↓ ${formatNetRate(net.rx_kbps)}`);
    setText('net-sub', `↑ ${formatNetRate(net.tx_kbps)} · ${(cachedOverview.windows || []).length} 窗口 · ${(cachedOverview.processes || []).length}+ 进程`);
    const netSpark = body.querySelector('[data-wcc-field="net-spark"]');
    if (netSpark) netSpark.innerHTML = buildScaledSparklineSvg(netHistory, 'var(--secondary)', 'wccNetGrad');

    const drives = Array.isArray(sys.drives) ? sys.drives : [];
    const existingDrives = body.querySelectorAll('[data-wcc-drive-idx]');
    if (existingDrives.length !== drives.length) return false;
    drives.forEach((d, idx) => {
      setText(`drive-val-${idx}`, `${d.free_gb} GB 可用`);
      setText(`drive-sub-${idx}`, `已用 ${d.used_gb} / ${d.total_gb} GB (${d.percent}%)`);
      const bar = body.querySelector(`[data-wcc-field="drive-bar-${idx}"]`);
      if (bar) {
        const pct = Number(d.percent || 0);
        bar.className = 'wcc-bar' + (pct >= 88 ? ' is-danger' : pct >= 72 ? ' is-warn' : '');
        const fill = bar.querySelector('i');
        if (fill) fill.style.width = `${Math.max(2, Math.min(100, pct))}%`;
      }
    });
    return true;
  }

  function renderOverviewTab(body) {
    const sys = cachedOverview.system || {};
    const mem = sys.memory || {};

    // KPI grid
    const kpi = h('div', 'wcc-kpi-grid');
    const makeKpi = (label, val, sub, pct, opts = {}) => {
      const card = h('div', 'wcc-kpi');
      if (opts.driveIdx != null) card.dataset.wccDriveIdx = String(opts.driveIdx);
      const top = h('div', 'wcc-kpi-top');
      top.append(h('div', 'wcc-kpi-label', label));
      if (opts.copyValue) {
        const cbtn = h('button', 'wcc-mini-copy', '复制 IP');
        cbtn.type = 'button';
        cbtn.addEventListener('click', () => copyQuickText(opts.copyValue, opts.copyValue));
        top.append(cbtn);
      } else if (opts.tag) {
        top.append(h('span', 'wcc-kpi-tag', opts.tag));
      }
      const valEl = h('div', 'wcc-kpi-val', val);
      if (opts.valKey) valEl.dataset.wccField = opts.valKey;
      card.append(top, valEl);
      if (opts.spark && opts.spark.length) {
        const sparkWrap = h('div', 'wcc-spark-wrap');
        if (opts.sparkKey) sparkWrap.dataset.wccField = opts.sparkKey;
        sparkWrap.innerHTML = opts.scaledSpark
          ? buildScaledSparklineSvg(opts.spark, opts.sparkColor || 'var(--secondary)', opts.gradId || 'wccNetGrad')
          : buildSparklineSvg(opts.spark, opts.sparkColor || 'var(--link)', opts.gradId || 'wccSpark');
        card.append(sparkWrap);
      } else if (typeof pct === 'number') {
        const bar = h('div', 'wcc-bar' + (pct >= 88 ? ' is-danger' : pct >= 72 ? ' is-warn' : ''));
        if (opts.barKey) bar.dataset.wccField = opts.barKey;
        const fill = h('i');
        fill.style.width = `${Math.max(2, Math.min(100, pct))}%`;
        bar.append(fill);
        card.append(bar);
      } else if (opts.pillRow) {
        const pills = h('div', 'wcc-kpi-pills');
        opts.pillRow.forEach((txt) => pills.append(h('span', 'wcc-kpi-pill', txt)));
        card.append(pills);
      }
      const subEl = h('div', 'wcc-kpi-sub', sub);
      if (opts.subKey) subEl.dataset.wccField = opts.subKey;
      card.append(subEl);
      return card;
    };

    const primaryIp = (sys.ipv4 || [])[0] || '127.0.0.1';
    const cpuPct = Number(sys.cpu_percent || 0);
    const memPct = Number(mem.percent || 0);
    const cpuColor = cpuPct >= 88 ? 'var(--danger)' : cpuPct >= 72 ? 'var(--warning)' : 'var(--link)';
    const memColor = memPct >= 88 ? 'var(--danger)' : memPct >= 72 ? 'var(--warning)' : 'var(--success)';
    const osTag = (sys.os || OS_NAME)
      .replace(/\s*\([^)]*\)/g, '')
      .replace(/^Windows\s+/i, 'Win ')
      .trim() || OS_NAME;

    const net = sys.network || {};
    kpi.append(
      makeKpi('CPU 使用率', `${sys.cpu_percent ?? 0}%`, `${sys.cpu_cores || 1} 逻辑核心 · ${sys.arch || ''}`, cpuPct, {
        valKey: 'cpu-val',
        subKey: 'cpu-sub',
        sparkKey: 'cpu-spark',
        spark: cpuHistory,
        sparkColor: cpuColor,
        gradId: 'wccCpuGrad',
        tag: `${sys.cpu_cores || 1}C`,
      }),
      makeKpi('物理内存', `${mem.percent ?? 0}%`, `${mem.used_gb ?? 0} / ${mem.total_gb ?? 0} GiB`, memPct, {
        valKey: 'mem-val',
        subKey: 'mem-sub',
        sparkKey: 'mem-spark',
        spark: memHistory,
        sparkColor: memColor,
        gradId: 'wccMemGrad',
        tag: `${mem.total_gb ?? 0}G`,
      }),
      makeKpi('实时网络吞吐', `↓ ${formatNetRate(net.rx_kbps)}`, `↑ ${formatNetRate(net.tx_kbps)} · ${(cachedOverview.windows || []).length} 窗口 · ${(cachedOverview.processes || []).length}+ 进程`, undefined, {
        valKey: 'net-val',
        subKey: 'net-sub',
        sparkKey: 'net-spark',
        spark: netHistory.length ? netHistory : [0],
        scaledSpark: true,
        sparkColor: 'var(--secondary)',
        gradId: 'wccNetGrad',
        tag: 'NET',
      }),
      makeKpi('主机与运行时间', formatUptime(sys.uptime_seconds), `${sys.hostname || ''} · ${primaryIp}`, undefined, {
        valKey: 'uptime-val',
        subKey: 'uptime-sub',
        copyValue: primaryIp,
        pillRow: [osTag, sys.arch || 'x64'],
      })
    );
    body.append(kpi);

    // macOS TCC permissions status bar (shows one-click System Settings links when missing)
    const permBar = buildMacPermissionsBar();
    if (permBar) body.append(permBar);

    // Drives
    if (Array.isArray(sys.drives) && sys.drives.length) {
      const sec = h('div', 'wcc-section');
      const sh = h('div', 'wcc-section-hdr');
      sh.append(h('h3', '', `磁盘分区 (${sys.drives.length})`));
      sec.append(sh);
      const dgrid = h('div', 'wcc-drives');
      sys.drives.forEach((d, idx) => {
        dgrid.append(
          makeKpi(`本地磁盘 (${d.drive})`, `${d.free_gb} GB 可用`, `已用 ${d.used_gb} / ${d.total_gb} GB (${d.percent}%)`, Number(d.percent || 0), {
            driveIdx: idx,
            valKey: `drive-val-${idx}`,
            subKey: `drive-sub-${idx}`,
            barKey: `drive-bar-${idx}`,
            tag: `${d.percent}%`,
          })
        );
      });
      sec.append(dgrid);
      body.append(sec);
    }

    // Quick desktop controls
    const actSec = h('div', 'wcc-section');
    const actHdr = h('div', 'wcc-section-hdr');
    actHdr.append(h('h3', '', '快捷桌面与控制台操作'));
    actSec.append(actHdr);

    const agrid = h('div', 'wcc-action-grid');
    const addTile = (iconSvg, label, fn) => {
      const btn = h('button', 'wcc-tile');
      btn.type = 'button';
      const ico = h('span', 'wcc-tile-ico');
      ico.innerHTML = iconSvg;
      btn.append(ico, h('span', '', label));
      btn.addEventListener('click', fn);
      agrid.append(btn);
    };

    addTile(SVG.camera, '截取全屏并附加', () => takeScreenshot(null));
    addTile(SVG.terminal, '打开内嵌控制台', () => {
      closeControlCenter();
      if (typeof window.toggleTerminal === 'function') window.toggleTerminal(true);
    });
    addTile(SVG.extTerm, '打开外部终端', async () => {
      try {
        const cid = typeof window.ensureConversationId === 'function' ? window.ensureConversationId() : undefined;
        const r = await api('/api/windows/launch-terminal', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: cid }),
        });
        if (r && r.ok === false) throw new Error(r.error || '启动外部终端失败');
        showToast(`已启动 ${r.launcher || '外部终端'}`, 'ok');
      } catch (e) { showToast(e.message, 'err'); }
    });
    addTile(SVG.folder, `${FILE_MGR} 打开目录`, async () => {
      try {
        const dir = (typeof window.ccodeFolderPath === 'function' && window.ccodeFolderPath()) || '.';
        if (window.ccodeNative?.revealPath && dir && dir !== '.') {
          window.ccodeNative.revealPath(dir);
          return;
        }
        const r = await api('/api/windows/open', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ target: dir, reveal: true }),
        });
        if (r && r.ok === false) throw new Error(r.error || '打开目录失败');
      } catch (e) { showToast(e.message, 'err'); }
    });

    const apps = isMacPlatform
      ? [
          [SVG.note, '文本编辑', 'textedit'],
          [SVG.calc, '计算器', 'calc'],
          [SVG.activity, '活动监视器', 'activity'],
          [SVG.sliders, '系统设置', 'settings'],
        ]
      : [
          [SVG.note, '记事本', 'notepad'],
          [SVG.calc, '计算器', 'calc'],
          [SVG.activity, '任务管理器', 'taskmgr'],
          [SVG.sliders, 'Windows 设置', 'settings'],
        ];
    apps.forEach(([ico, name, target]) => {
      addTile(ico, `启动${name}`, async () => {
        try {
          const r = await api('/api/windows/open', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ target }),
          });
          if (r && r.ok === false) throw new Error(r.error || `启动${name}失败`);
          showToast(`已启动${name}`, 'ok');
        } catch (e) { showToast(e.message, 'err'); }
      });
    });

    actSec.append(agrid);
    body.append(actSec);

    // Clipboard panel
    const clipSec = h('div', 'wcc-section');
    const clipHdr = h('div', 'wcc-section-hdr');
    clipHdr.append(h('h3', '', `${OS_NAME} 剪贴板协同`));
    clipSec.append(clipHdr);

    const clipBox = h('div', 'wcc-clip-box');
    const ta = h('textarea');
    ta.placeholder = '点击“读取剪贴板”获取当前系统剪贴板文本，或在此输入后写入剪贴板…';
    ta.value = clipDraft;
    ta.addEventListener('input', () => { clipDraft = ta.value; });
    const actions = h('div', 'wcc-clip-actions');

    const readBtn = h('button', 'wcc-btn', '读取剪贴板');
    readBtn.type = 'button';
    readBtn.addEventListener('click', async () => {
      try {
        const r = await api('/api/windows/clipboard');
        ta.value = r.text || '';
        clipDraft = ta.value;
        showToast(`已读取 ${OS_NAME} 剪贴板`, 'ok');
      } catch (e) { showToast(e.message, 'err'); }
    });

    const writeBtn = h('button', 'wcc-btn primary', '写入剪贴板');
    writeBtn.type = 'button';
    writeBtn.addEventListener('click', async () => {
      try {
        await api('/api/windows/clipboard', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text: ta.value }),
        });
        showToast(`已写入 ${OS_NAME} 剪贴板`, 'ok');
      } catch (e) { showToast(e.message, 'err'); }
    });

    const sendToChatBtn = h('button', 'wcc-btn', '插入对话输入框');
    sendToChatBtn.type = 'button';
    sendToChatBtn.addEventListener('click', () => {
      const input = document.getElementById('userInput');
      if (!input || !ta.value.trim()) return;
      input.value = (input.value ? input.value + '\n' : '') + ta.value;
      input.dispatchEvent(new Event('input', { bubbles: true }));
      closeControlCenter();
      input.focus();
    });

    const notifyBtn = h('button', 'wcc-btn', '发送桌面通知');
    notifyBtn.type = 'button';
    notifyBtn.addEventListener('click', async () => {
      try {
        await api('/api/windows/notify', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ title: 'ccode', message: ta.value.trim() || `${OS_NAME} 操控中心已就绪` }),
        });
        showToast(`已发送 ${OS_NAME} 桌面通知`, 'ok');
      } catch (e) { showToast(e.message, 'err'); }
    });

    actions.append(readBtn, writeBtn, sendToChatBtn, notifyBtn);
    clipBox.append(ta, actions);
    clipSec.append(clipBox);
    body.append(clipSec, desktopStarters());
  }

  function patchWindowsInPlace() {
    const body = document.getElementById('wccBody');
    if (!body || !cachedOverview) return false;
    const list = body.querySelector('[data-wcc-win-list]');
    const titleEl = body.querySelector('[data-wcc-win-title]');
    if (!list || !titleEl) return false;
    const wins = cachedOverview.windows || [];
    const q = searchQuery.trim().toLowerCase();
    const filtered = wins.filter(
      (w) => !q || (w.title || '').toLowerCase().includes(q) || (w.process || '').toLowerCase().includes(q) || String(w.pid || '').includes(q)
    );
    titleEl.textContent = q ? `可见桌面窗口 (${filtered.length} / ${wins.length})` : `可见桌面窗口 (${wins.length})`;
    const existingRows = Array.from(list.querySelectorAll('.wcc-row[data-hwnd]'));
    if (existingRows.length !== filtered.length) return false;
    for (let i = 0; i < filtered.length; i++) {
      const w = filtered[i];
      const row = existingRows[i];
      if (String(w.hwnd) !== row.dataset.hwnd || windowRowState(w) !== row.dataset.windowState) return false;
    }
    filtered.forEach((w, idx) => {
      const row = existingRows[idx];
      row.classList.toggle('is-active', Boolean(w.active));
      const t = row.querySelector('.wcc-row-title');
      if (t) t.textContent = w.title || '(无标题)';
      const dim = row.querySelector('[data-wcc-dim]');
      if (dim) dim.textContent = `${w.width}×${w.height}`;
    });
    return true;
  }

  function windowRowState(w) {
    return [Boolean(w.active), Boolean(w.minimized), Boolean(w.maximized)].join(',');
  }

  function buildMacPermissionsBar() {
    if (!isMacPlatform) return null;
    const perms = cachedOverview?.permissions;
    if (!perms || !perms.supported || !Array.isArray(perms.items) || !perms.items.length) return null;
    const bar = h('div', 'wcc-perm-bar' + (perms.all_granted ? ' is-all-ok' : ' is-needs-grant'));
    const head = h('div', 'wcc-perm-head');
    const signing = perms.signing || {};
    const signNote = signing.bundled
      ? (signing.adhoc
        ? tx(' · 临时签名（重打包后需重新授权）', ' · Ad-hoc signed (re-prompts after rebuild)')
        : (signing.authority ? tx(` · 稳定签名 (${signing.authority})`, ` · Signed (${signing.authority})`) : tx(' · 稳定签名', ' · Stable signature')))
      : '';
    head.append(
      h('span', 'wcc-perm-title', perms.all_granted ? tx('macOS 系统权限已就绪', 'macOS permissions ready') : tx('macOS 系统权限引导', 'macOS system permissions')),
      h('span', 'wcc-perm-sub', (perms.all_granted
        ? tx('辅助功能与屏幕录制均已开启', 'Accessibility and Screen Recording granted')
        : tx('开启后可获得完整窗口控制、窗口标题与精准截屏能力', 'Enable for full window control, titles, and window capture')) + signNote)
    );
    const itemsRow = h('div', 'wcc-perm-items');
    perms.items.forEach((item) => {
      const pill = h('div', 'wcc-perm-pill' + (item.granted ? ' is-ok' : ' is-missing'));
      const dot = h('span', 'wcc-perm-dot', item.granted ? '✓' : '!');
      const lbl = h('span', 'wcc-perm-lbl', isEn() ? (item.title_en || item.title) : item.title);
      pill.title = isEn() ? (item.desc_en || item.desc) : item.desc;
      pill.append(dot, lbl);
      if (!item.granted) {
        const goBtn = h('button', 'wcc-perm-go', tx('前往授权 →', 'Grant →'));
        goBtn.type = 'button';
        goBtn.addEventListener('click', async () => {
          try {
            await api('/api/windows/open-privacy', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ pane: item.pane || item.id }),
            });
            showToast(tx(`已打开「隐私与安全性 → ${item.title}」，勾选 ccode 后刷新即可`, `Opened Privacy → ${item.title_en || item.title}`), 'inf');
          } catch (e) {
            showToast(e.message, 'err');
          }
        });
        pill.append(goBtn);
      } else {
        pill.append(h('span', 'wcc-perm-state', tx('已授权', 'Granted')));
      }
      itemsRow.append(pill);
    });
    const filesBtn = h('button', 'wcc-perm-files-link', tx('文件与文件夹权限 ↗', 'Files & Folders ↗'));
    filesBtn.type = 'button';
    filesBtn.addEventListener('click', async () => {
      try {
        await api('/api/windows/open-privacy', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ pane: 'files' }),
        });
        showToast(tx('已打开「隐私与安全性 → 文件与文件夹」', 'Opened Privacy → Files and Folders'), 'inf');
      } catch (e) {
        showToast(e.message, 'err');
      }
    });
    itemsRow.append(filesBtn);
    bar.append(head, itemsRow);
    return bar;
  }

  function renderWindowsTab(body) {
    const permBar = buildMacPermissionsBar();
    if (permBar && cachedOverview?.permissions && !cachedOverview.permissions.all_granted) {
      body.append(permBar);
    }
    const sec = h('div', 'wcc-section');
    const hdr = h('div', 'wcc-section-hdr');
    const winsLoaded = Array.isArray(cachedOverview.windows);
    const wins = winsLoaded ? cachedOverview.windows : [];
    const titleEl = h('h3', '', winsLoaded ? `可见桌面窗口 (${wins.length})` : '可见桌面窗口');
    titleEl.dataset.wccWinTitle = '1';
    hdr.append(titleEl);

    const search = h('input', 'wcc-search');
    search.type = 'search';
    search.placeholder = '按窗口标题或进程名筛选…';
    search.value = searchQuery;
    hdr.append(search);
    sec.append(hdr);

    const list = h('div', 'wcc-list');
    list.dataset.wccWinList = '1';
    const populateWindows = () => {
      list.innerHTML = '';
      const q = searchQuery.trim().toLowerCase();
      const filtered = wins.filter(
        (w) => !q || (w.title || '').toLowerCase().includes(q) || (w.process || '').toLowerCase().includes(q) || String(w.pid || '').includes(q)
      );
      titleEl.textContent = q ? `可见桌面窗口 (${filtered.length} / ${wins.length})` : `可见桌面窗口 (${wins.length})`;
      if (!winsLoaded) {
        list.append(h('div', 'wcc-empty', '正在读取桌面窗口列表…'));
        return;
      }
      if (!filtered.length) {
        list.append(h('div', 'wcc-empty', '没有匹配的桌面窗口'));
        return;
      }
      filtered.forEach((w) => {
        const row = h('div', 'wcc-row' + (w.active ? ' is-active' : ''));
        row.dataset.hwnd = String(w.hwnd);
        row.dataset.windowState = windowRowState(w);
        const main = h('div', 'wcc-row-main');
        main.append(h('div', 'wcc-row-title', w.title || '(无标题)'));
        const meta = h('div', 'wcc-row-meta');
        const dimEl = h('span', '', `${w.width}×${w.height}`);
        dimEl.dataset.wccDim = '1';
        meta.append(
          h('span', '', `${w.process || 'unknown'} · PID ${w.pid}`),
          dimEl
        );
        if (w.active) meta.append(h('span', 'wcc-badge', '当前焦点'));
        if (w.minimized) meta.append(h('span', 'wcc-badge muted', '最小化'));
        else if (w.maximized) meta.append(h('span', 'wcc-badge muted', '最大化'));
        main.append(meta);

        const btns = h('div', 'wcc-row-btns');
        const actBtn = (label, act, cls = '') => {
          const b = h('button', 'wcc-btn ' + cls, label);
          b.type = 'button';
          b.addEventListener('click', async () => {
            try {
              const r = await api('/api/windows/window-action', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: act, hwnd: w.hwnd }),
              });
              if (!r.ok) throw new Error(r.error || '操作失败');
              showToast(`已对「${w.title.slice(0, 24)}」执行 ${label}`, 'ok');
              setTimeout(() => refreshData(false), 260);
            } catch (e) { showToast(e.message, 'err'); }
          });
          return b;
        };

        const capBtn = h('button', 'wcc-btn', '截屏');
        capBtn.type = 'button';
        if (cachedOverview.platform === 'macos' && !w.window_id) {
          capBtn.disabled = true;
          capBtn.title = '窗口需处于可见状态';
        }
        capBtn.addEventListener('click', () => takeScreenshot(w.hwnd));

        btns.append(
          actBtn('聚焦', 'focus'),
          actBtn(w.minimized ? '还原' : '最小化', w.minimized ? 'restore' : 'minimize'),
          actBtn('最大化', 'maximize'),
          capBtn,
          actBtn('关闭', 'close', 'danger')
        );
        row.append(main, btns);
        list.append(row);
      });
    };

    search.addEventListener('input', () => {
      searchQuery = search.value;
      populateWindows();
    });
    populateWindows();
    sec.append(list);
    body.append(sec);
  }

  function renderProcDetailCard(container, pid) {
    container.innerHTML = '';
    const cached = procDetailCache.get(pid);
    if (!cached) {
      container.append(h('div', 'wcc-detail-loading', '正在读取进程详细信息…'));
      api(`/api/windows/process-detail?pid=${encodeURIComponent(pid)}`)
        .then((data) => {
          procDetailCache.set(pid, data);
          if (expandedProcPid === pid && container.isConnected) {
            renderProcDetailCard(container, pid);
          }
        })
        .catch((err) => {
          if (container.isConnected) {
            container.innerHTML = '';
            container.append(h('div', 'wcc-detail-loading', err.message || '无法读取详情'));
          }
        });
      return;
    }
    if (!cached.ok) {
      container.append(h('div', 'wcc-detail-loading', cached.error || '无权读取该进程详情'));
      return;
    }
    const grid = h('div', 'wcc-detail-grid');
    grid.append(
      h('span', '', `工作集 ${cached.working_set_mb} MB`),
      h('span', '', `提交内存 ${cached.private_mb} MB`),
      h('span', '', `句柄数 ${cached.handles}`),
      h('span', '', `累计 CPU ${cached.cpu_s}s`)
    );
    container.append(grid);
    if (cached.path) {
      const pathRow = h('div', 'wcc-detail-path', cached.path);
      pathRow.title = cached.path;
      container.append(pathRow);
    }
    if (Array.isArray(cached.ports) && cached.ports.length) {
      const ptxt = cached.ports.slice(0, 6).map((pt) => `${pt.addr}:${pt.port}`).join(' · ');
      container.append(h('div', 'wcc-detail-ports', `监听端口：${ptxt}`));
    }
    const acts = h('div', 'wcc-detail-acts');
    if (cached.path) {
      const locBtn = h('button', 'wcc-btn', '定位文件');
      locBtn.type = 'button';
      locBtn.addEventListener('click', () => {
        if (window.ccodeNative?.revealPath) window.ccodeNative.revealPath(cached.path);
        else api('/api/windows/open', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ target: cached.path, reveal: true }) }).catch((e) => showToast(e.message, 'err'));
      });
      const cpPath = h('button', 'wcc-btn', '复制路径');
      cpPath.type = 'button';
      cpPath.addEventListener('click', () => copyQuickText(cached.path, '路径'));
      acts.append(locBtn, cpPath);
    }
    const cpPid = h('button', 'wcc-btn', `复制 PID (${pid})`);
    cpPid.type = 'button';
    cpPid.addEventListener('click', () => copyQuickText(String(pid), `PID ${pid}`));
    acts.append(cpPid);
    container.append(acts);
  }

  function getSortedFilteredProcs() {
    const procs = (cachedOverview && cachedOverview.processes) || [];
    const q = searchQuery.trim().toLowerCase();
    return procs
      .filter(
        (p) => !q || String(p.name || '').toLowerCase().includes(q) || String(p.pid).includes(q) || String(p.title || '').toLowerCase().includes(q)
      )
      .slice()
      .sort((a, b) => {
        if (procSortBy === 'cpu') return (Number(b.cpu_s) || 0) - (Number(a.cpu_s) || 0);
        if (procSortBy === 'name') return String(a.name || '').localeCompare(String(b.name || ''));
        return (Number(b.memory_mb) || 0) - (Number(a.memory_mb) || 0);
      });
  }

  function patchProcessesInPlace() {
    const body = document.getElementById('wccBody');
    if (!body || !cachedOverview) return false;
    const list = body.querySelector('[data-wcc-proc-list]');
    const titleEl = body.querySelector('[data-wcc-proc-title]');
    if (!list || !titleEl) return false;
    const allCount = (cachedOverview.processes || []).length;
    const filtered = getSortedFilteredProcs();
    const visible = filtered.slice(0, 24);
    const q = searchQuery.trim().toLowerCase();
    const sortLabel = procSortBy === 'cpu' ? '按 CPU' : procSortBy === 'name' ? '按名称' : '按内存';
    titleEl.textContent = q
      ? `活动进程（匹配 ${filtered.length} / ${allCount}）`
      : `活动进程（${sortLabel}排序 · ${allCount}）`;

    const existingRows = Array.from(list.querySelectorAll('.wcc-row-wrap[data-pid]'));
    if (existingRows.length !== visible.length) return false;
    for (let i = 0; i < visible.length; i++) {
      if (String(visible[i].pid) !== existingRows[i].dataset.pid) return false;
    }
    const maxMem = Math.max(1, ...visible.map((p) => Number(p.memory_mb) || 0));
    visible.forEach((p, idx) => {
      const wrap = existingRows[idx];
      const memEl = wrap.querySelector('[data-wcc-pmem]');
      if (memEl) memEl.textContent = `内存 ${p.memory_mb} MB`;
      const cpuEl = wrap.querySelector('[data-wcc-pcpu]');
      if (cpuEl) cpuEl.textContent = `CPU ${p.cpu_s}s`;
      const fill = wrap.querySelector('.wcc-proc-bar > i');
      if (fill) fill.style.width = `${Math.max(2, Math.min(100, ((Number(p.memory_mb) || 0) / maxMem) * 100))}%`;
    });
    return true;
  }

  function renderProcessesTab(body) {
    const procs = cachedOverview.processes || [];
    const sec = h('div', 'wcc-section');
    const hdr = h('div', 'wcc-section-hdr');
    const titleEl = h('h3', '', `活动进程（${procs.length}）`);
    titleEl.dataset.wccProcTitle = '1';
    hdr.append(titleEl);
    const controls = h('div', 'wcc-hdr-tools');
    const sortSel = h('select', 'wcc-sort-select');
    sortSel.setAttribute('aria-label', '进程排序方式');
    [
      ['mem', '按内存 ↓'],
      ['cpu', '按 CPU ↓'],
      ['name', '按名称 A-Z'],
    ].forEach(([val, lbl]) => {
      const o = h('option', '', lbl);
      o.value = val;
      if (val === procSortBy) o.selected = true;
      sortSel.append(o);
    });
    const search = h('input', 'wcc-search');
    search.type = 'search';
    search.placeholder = '按进程名 / PID / 端口 / 服务筛选…';
    search.value = searchQuery;
    controls.append(sortSel, search);
    hdr.append(controls);
    sec.append(hdr);

    const list = h('div', 'wcc-list');
    list.dataset.wccProcList = '1';
    const portsSec = h('div', 'wcc-section');
    const svcsSec = h('div', 'wcc-section');

    const populateAll = () => {
      const q = searchQuery.trim().toLowerCase();
      list.innerHTML = '';
      const filtered = getSortedFilteredProcs();
      const sortLabel = procSortBy === 'cpu' ? '按 CPU' : procSortBy === 'name' ? '按名称' : '按内存';
      titleEl.textContent = q
        ? `活动进程（匹配 ${filtered.length} / ${procs.length}）`
        : `活动进程（${sortLabel}排序 · ${procs.length}）`;
      const visible = filtered.slice(0, 24);
      const maxMem = Math.max(1, ...visible.map((p) => Number(p.memory_mb) || 0));
      if (!filtered.length) {
        list.append(h('div', 'wcc-empty', '没有匹配的进程'));
      } else {
        visible.forEach((p) => {
          const wrap = h('div', 'wcc-row-wrap' + (expandedProcPid === p.pid ? ' is-expanded' : ''));
          wrap.dataset.pid = String(p.pid);
          const row = h('div', 'wcc-row');
          const main = h('div', 'wcc-row-main');
          main.append(h('div', 'wcc-row-title', `${p.name}  (PID ${p.pid})`));
          const meta = h('div', 'wcc-row-meta');
          const memEl = h('span', '', `内存 ${p.memory_mb} MB`);
          memEl.dataset.wccPmem = '1';
          const cpuEl = h('span', '', `CPU ${p.cpu_s}s`);
          cpuEl.dataset.wccPcpu = '1';
          meta.append(memEl, cpuEl);
          if (p.title) meta.append(h('span', '', p.title));
          main.append(meta);
          const mbar = h('div', 'wcc-proc-bar');
          const mfill = h('i');
          mfill.style.width = `${Math.max(2, Math.min(100, ((Number(p.memory_mb) || 0) / maxMem) * 100))}%`;
          mbar.append(mfill);
          main.append(mbar);

          const detailBox = h('div', 'wcc-proc-detail');
          detailBox.hidden = expandedProcPid !== p.pid;
          if (!detailBox.hidden) renderProcDetailCard(detailBox, p.pid);

          const btns = h('div', 'wcc-row-btns');
          const detailBtn = h('button', 'wcc-btn', expandedProcPid === p.pid ? '收起' : '详情');
          detailBtn.type = 'button';
          detailBtn.addEventListener('click', () => {
            const willOpen = expandedProcPid !== p.pid;
            expandedProcPid = willOpen ? p.pid : null;
            if (willOpen) procDetailCache.delete(p.pid);
            populateAll();
          });
          const killBtn = h('button', 'wcc-btn danger', '结束进程');
          killBtn.type = 'button';
          killBtn.addEventListener('click', async () => {
            if (!confirm(`确认强制结束进程 ${p.name} (PID ${p.pid})？`)) return;
            try {
              const r = await api('/api/windows/process-kill', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ pid: p.pid }),
              });
              if (!r.ok) throw new Error(r.error || r.output || '结束进程失败');
              showToast(`已结束进程 ${p.name} (PID ${p.pid})`, 'ok');
              setTimeout(() => refreshData(false), 300);
            } catch (e) { showToast(e.message, 'err'); }
          });
          btns.append(detailBtn, killBtn);
          row.append(main, btns);
          wrap.append(row, detailBox);
          list.append(wrap);
        });
      }

      portsSec.innerHTML = '';
      if (cachedNet && Array.isArray(cachedNet.ports)) {
        const filteredPorts = cachedNet.ports.filter(
          (pt) => !q || String(pt.port).includes(q) || String(pt.process || '').toLowerCase().includes(q) || String(pt.addr || '').toLowerCase().includes(q)
        );
        const phdr = h('div', 'wcc-section-hdr');
        phdr.append(h('h3', '', `监听 TCP 端口 (${filteredPorts.length})`));
        portsSec.append(phdr);
        const plist = h('div', 'wcc-list');
        if (!filteredPorts.length) {
          plist.append(h('div', 'wcc-empty', '没有匹配的监听端口'));
        } else {
          filteredPorts.slice(0, 16).forEach((pt) => {
            const row = h('div', 'wcc-row');
            const endpoint = `${pt.addr}:${pt.port}`;
            const main = h('div', 'wcc-row-main');
            main.append(h('div', 'wcc-row-title', endpoint));
            const meta = h('div', 'wcc-row-meta');
            meta.append(h('span', '', `${pt.process || 'unknown'} · PID ${pt.pid}`));
            main.append(meta);
            const btns = h('div', 'wcc-row-btns');
            const cpBtn = h('button', 'wcc-btn', '复制');
            cpBtn.type = 'button';
            cpBtn.addEventListener('click', () => copyQuickText(endpoint, endpoint));
            btns.append(cpBtn);
            row.append(main, btns);
            plist.append(row);
          });
        }
        portsSec.append(plist);
      }

      svcsSec.innerHTML = '';
      if (cachedNet && Array.isArray(cachedNet.services)) {
        const filteredSvcs = cachedNet.services.filter(
          (sv) => !q || String(sv.name || '').toLowerCase().includes(q) || String(sv.display || '').toLowerCase().includes(q)
        );
        const shdr = h('div', 'wcc-section-hdr');
        shdr.append(h('h3', '', `${OS_NAME} 服务 (${filteredSvcs.length})`));
        svcsSec.append(shdr);
        const slist = h('div', 'wcc-list');
        if (!filteredSvcs.length) {
          slist.append(h('div', 'wcc-empty', `没有匹配的 ${OS_NAME} 服务`));
        } else {
          filteredSvcs.slice(0, 16).forEach((sv) => {
            const row = h('div', 'wcc-row');
            const main = h('div', 'wcc-row-main');
            main.append(h('div', 'wcc-row-title', sv.display || sv.name));
            const meta = h('div', 'wcc-row-meta');
            meta.append(h('span', '', sv.name));
            const isRunning = String(sv.status || '').toLowerCase() === 'running';
            meta.append(h('span', isRunning ? 'wcc-badge ok' : 'wcc-badge muted', sv.status || 'Unknown'));
            main.append(meta);
            row.append(main);
            slist.append(row);
          });
        }
        svcsSec.append(slist);
      }
    };

    sortSel.addEventListener('change', () => {
      procSortBy = sortSel.value || 'mem';
      populateAll();
    });
    search.addEventListener('input', () => {
      searchQuery = search.value;
      populateAll();
    });
    populateAll();
    sec.append(list);
    body.append(sec, portsSec, svcsSec);
  }

  function openControlCenter(tab = null) {
    if (tab) activeTab = tab;
    buildModal();
    if (closeAnimTimer) {
      clearTimeout(closeAnimTimer);
      closeAnimTimer = null;
    }
    backdrop.classList.remove('is-closing');
    backdrop.hidden = false;
    syncMaxButtonRectNow();
    backdrop.querySelectorAll('.wcc-tab').forEach((b) =>
      b.classList.toggle('is-active', b.dataset.wccTab === activeTab)
    );
    syncLiveControls();
    requestAnimationFrame(updateTabInk);
    const hasWarmData = Boolean(cachedOverview && cachedOverview.system && cachedOverview.system.os);
    if (hasWarmData) renderBody(false);
    refreshData(false, hasWarmData);
    if (liveEnabled) startLiveMonitor();
  }

  function closeControlCenter() {
    stopLiveMonitor();
    if (!backdrop || backdrop.hidden) return;
    if (closeAnimTimer) clearTimeout(closeAnimTimer);
    backdrop.classList.add('is-closing');
    closeAnimTimer = setTimeout(() => {
      closeAnimTimer = null;
      if (backdrop) {
        backdrop.hidden = true;
        backdrop.classList.remove('is-closing');
      }
      syncMaxButtonRectNow();
    }, 180);
  }

  let appMenuWrap = null;
  let appMenuPop = null;

  function closeAppMenu() {
    if (!appMenuPop) return;
    appMenuPop.hidden = true;
    const btn = document.getElementById('winAppMenuBtn');
    if (btn) btn.setAttribute('aria-expanded', 'false');
  }

  function mountAppMenu() {
    const tbLeft = document.querySelector('.topbar .tb-left');
    if (!tbLeft || document.getElementById('winAppMenuBtn')) return;
    appMenuWrap = h('div', 'win-menu-wrap');
    const btn = h('button', 'tb-btn win-menu-btn');
    btn.id = 'winAppMenuBtn';
    btn.type = 'button';
    btn.title = '应用菜单';
    btn.setAttribute('aria-label', '应用菜单');
    btn.setAttribute('aria-haspopup', 'menu');
    btn.setAttribute('aria-expanded', 'false');
    btn.innerHTML = SVG.menu;

    appMenuPop = h('div', 'win-menu-pop');
    appMenuPop.setAttribute('role', 'menu');
    appMenuPop.hidden = true;

    const addGroup = (title, items) => {
      const sec = h('div', 'win-menu-sec');
      sec.append(h('div', 'win-menu-kicker', title));
      items.forEach(([label, shortcut, fn, danger, checkKey]) => {
        const row = h('button', 'win-menu-item' + (danger ? ' is-danger' : ''));
        row.type = 'button';
        row.setAttribute('role', 'menuitem');
        row.append(h('span', 'win-menu-lbl', label));
        if (checkKey) {
          const chk = h('span', 'win-menu-check', '');
          menuCheckEls[checkKey] = chk;
          row.append(chk);
        } else if (shortcut) {
          row.append(h('kbd', 'win-menu-kbd', shortcut));
        }
        row.addEventListener('click', () => {
          closeAppMenu();
          fn();
        });
        sec.append(row);
      });
      appMenuPop.append(sec);
    };

    const native = window.ccodeNative;
    addGroup('工作区与项目', [
      ['新建对话', `${MOD_LABEL}N`, () => document.getElementById('newThreadBtn')?.click()],
      ['选择项目文件夹…', '', () => native?.chooseFolder ? native.chooseFolder() : document.getElementById('attachFolderBtn')?.click()],
      [`在 ${FILE_MGR} 中显示项目`, '', () => {
        const dir = window.ccodeFolderPath?.() || '';
        if (native?.revealPath) native.revealPath(dir);
        else api('/api/windows/open', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ target: dir || '.', reveal: true }) }).catch(e => showToast(e.message, 'err'));
      }],
      ['切换控制台', `${MOD_LABEL}J`, () => document.getElementById('tbTerminal')?.click()],
      ['打开设置…', `${MOD_LABEL},`, () => document.getElementById('tbSettings')?.click()],
    ]);

    addGroup(`${OS_NAME} 能力`, [
      [`${OS_NAME} 操控中心`, `${MOD_SHIFT_LABEL}D`, () => openControlCenter()],
      ['截取全屏并附加', `${MOD_SHIFT_LABEL}X`, () => takeScreenshot(null)],
      ['打开外部终端', `${MOD_ALT_LABEL}T`, () => window.ccodeWinControl.launchExternalTerminal()],
      ['打开本地数据目录', '', () => native?.openDataDir?.()],
    ]);

    addGroup('视图与会话', [
      ['任务工作台', `${MOD_SHIFT_LABEL}W`, () => document.getElementById('openTaskStudio')?.click()],
      ['在当前对话中查找', `${MOD_SHIFT_LABEL}F`, () => window.CcodeLongform?.toggleSearch(true)],
      ['导出对话为 Markdown', `${MOD_SHIFT_LABEL}E`, () => window.CcodeLongform?.exportMarkdown()],
      ['顶栏实时状态胶囊', '', () => {
        miniPillEnabled = !miniPillEnabled;
        try { localStorage.setItem(MINI_PILL_STORAGE, miniPillEnabled ? '1' : '0'); } catch (_) {}
        if (miniPillEl) miniPillEl.hidden = !miniPillEnabled;
        syncNativeStateUI();
        startMiniTelemetryLoop();
      }, false, 'miniPill'],
      ['放大 / 缩小 / 重置缩放', isMacPlatform ? '⌘ +/-/0' : 'Ctrl +/-/0', () => native?.zoom?.('reset')],
      ['重新加载页面', `${MOD_LABEL}R`, () => native?.reload ? native.reload() : location.reload()],
    ]);

    if (native) {
      if (isMacPlatform) {
        addGroup('桌面与本地服务', [
          ...(native.toggleCloseToTray ? [
            ['关闭主窗口时继续在后台运行', '', () => native.toggleCloseToTray(), false, 'closeToTray'],
          ] : []),
          ['在菜单栏显示 ccode', '', () => native.toggleMenuBar?.(), false, 'showMenuBar'],
          ['全局热键 ⌃⌥C 唤起 ccode', '', () => native.toggleHotKey?.(), false, 'hotKeyEnabled'],
          ['登录时自动启动', '', () => native.toggleAutostart?.(), false, 'autostart'],
          ['主题跟随 macOS 系统', '', () => native.toggleFollowSystemTheme?.(), false, 'followSystemTheme'],
          ['本地服务状态…', '', () => native.serviceStatus?.()],
          ['重启本地服务', '', () => native.restartServer?.()],
          ...(native.clearCacheAndRestart ? [
            ['清理页面缓存并重新载入…', '', () => native.clearCacheAndRestart()],
          ] : []),
          ['打开 macOS 原生设置…', '', () => native.openNativeSettings?.()],
          ['退出 ccode', '⌘Q', () => native.quit?.(), true],
        ]);
      } else {
        addGroup('桌面与本地服务', [
          ['关闭窗口时最小化到托盘', '', () => native.toggleCloseToTray?.(), false, 'closeToTray'],
          ['开机自动启动（静默到托盘）', '', () => native.toggleAutostart?.(), false, 'autostart'],
          ['右键菜单「使用 ccode 打开」', '', () => native.toggleContextMenu?.(), false, 'contextMenu'],
          ['主题跟随 Windows 系统', '', () => native.toggleFollowSystemTheme?.(), false, 'followSystemTheme'],
          ['本地服务状态…', '', () => native.serviceStatus?.()],
          ['重启本地服务', '', () => native.restartServer?.()],
          ['切换安全渲染模式（解决黑屏）', '', () => native.toggleSafeRender?.()],
          ['清理渲染缓存并重启…', '', () => native.clearCacheAndRestart?.()],
          ['退出 ccode', 'Alt+F4', () => native.quit?.(), true],
        ]);
      }
    }
    syncNativeStateUI();

    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const willOpen = appMenuPop.hidden;
      if (willOpen) {
        const morePop = document.getElementById('moreMenu');
        const moreBtn = document.getElementById('moreMenuBtn');
        if (morePop) morePop.hidden = true;
        if (moreBtn) moreBtn.setAttribute('aria-expanded', 'false');
      }
      appMenuPop.hidden = !willOpen;
      btn.setAttribute('aria-expanded', String(willOpen));
    });
    document.getElementById('moreMenuBtn')?.addEventListener('click', () => closeAppMenu());
    document.addEventListener('click', (e) => {
      if (appMenuPop && !appMenuPop.hidden && !appMenuWrap.contains(e.target)) {
        closeAppMenu();
      }
    });

    appMenuWrap.append(btn, appMenuPop);
    tbLeft.prepend(appMenuWrap);
  }

  function mountWindowsSettingsTab() {
    const navBtn = document.getElementById('settingsNavWindows');
    const body = document.getElementById('settingsWindowsBody');
    if (!navBtn || !body || body.dataset.winMounted) return;
    navBtn.hidden = false;
    body.dataset.winMounted = '1';

    if (isMacPlatform) {
      const icoSpan = navBtn.querySelector('.settings-nav-icon');
      if (icoSpan) icoSpan.innerHTML = SVG.platformLogoSm;
      const lblSpan = navBtn.querySelector('span:last-child');
      if (lblSpan) lblSpan.textContent = tx('macOS 桌面', 'macOS Desktop');
      const titleEl = body.querySelector('.settings-section-title > span:last-child');
      if (titleEl) titleEl.textContent = tx('macOS 桌面与系统集成', 'macOS Desktop & Integration');
    } else {
      const lblSpan = navBtn.querySelector('span:last-child');
      if (lblSpan) lblSpan.textContent = tx('Windows 桌面', 'Windows Desktop');
      const titleEl = body.querySelector('.settings-section-title > span:last-child');
      if (titleEl) titleEl.textContent = tx('Windows 桌面与系统集成', 'Windows Desktop & Integration');
    }

    const native = window.ccodeNative;
    const desktopLabels = {
      closeToTray: isMacPlatform ? ['Keep running after closing the window','Reopen from the Dock or menu bar.'] : ['Minimize to tray on close',`Press ${GLOBAL_HOTKEY_LABEL} to restore the window.`],
      showMenuBar: ['Show ccode in the menu bar','Toggle the window or open Control Center from the menu bar.'],
      hotKeyEnabled: ['Global shortcut ⌃⌥C','Press Control+Option+C in any app to focus ccode.'],
      autostart: isMacPlatform ? ['Open at login','Add ccode to your login items.'] : ['Start minimized at login','Run in the background for this user.'],
      contextMenu: ['Show Open with ccode in Explorer','Right-click a folder to open it in ccode.'],
      miniPill: ['Show system load','Display CPU and memory usage in the toolbar. Click to open Control Center.'],
      safeRender: ['Disable GPU acceleration','Restart in software rendering mode to resolve display issues.']
    };
    const localized = [];
    function localize(el, english) {
      const original = el.textContent;
      localized.push(() => { el.textContent = tx(original, english); });
    }
    const toggleGroup = h('section', 'settings-group');
    const toggleGroupTitle = h('h5', 'settings-group-title', isMacPlatform ? '窗口与菜单栏行为' : '窗口与系统集成');
    localize(toggleGroupTitle, isMacPlatform ? 'Window & menu bar' : 'Window & system integration');
    const toggleList = h('div', 'win-set-list settings-group-card');
    toggleGroup.append(toggleGroupTitle, toggleList);

    const addSwitch = (key, title, desc, onClick, nativeOnly = false) => {
      if (nativeOnly && !native) return;
      const row = h('div', 'win-set-row');
      const info = h('div', 'win-set-info');
      info.append(h('strong', '', title), h('span', '', desc));
      const sw = h('button', 'win-set-switch');
      sw.type = 'button';
      sw.setAttribute('role', 'switch');
      localize(info.firstChild, desktopLabels[key][0]);
      localize(info.lastChild, desktopLabels[key][1]);
      localized.push(() => sw.setAttribute('aria-label', info.firstChild.textContent));
      sw.append(h('i'));
      sw.addEventListener('click', onClick);
      settingsSwitchEls[key] = sw;
      row.append(info, sw);
      toggleList.append(row);
    };

    if (isMacPlatform) {
      if (native?.toggleCloseToTray) {
        addSwitch(
          'closeToTray',
          '关闭主窗口时继续在后台运行',
          '关闭时隐藏主窗口，点击 Dock 或菜单栏图标即可恢复',
          () => native.toggleCloseToTray(),
          true
        );
      }
      addSwitch(
        'showMenuBar',
        '在菜单栏显示 ccode',
        '在 macOS 顶部菜单栏常驻快捷图标，随时显示/隐藏窗口或打开操控中心',
        () => native.toggleMenuBar?.(),
        true
      );
      addSwitch(
        'hotKeyEnabled',
        '全局热键 ⌃⌥C 唤起 ccode',
        '任意应用中按 Control+Option+C 立即呼出并聚焦 ccode 窗口',
        () => native.toggleHotKey?.(),
        true
      );
      addSwitch(
        'autostart',
        '登录时自动打开 ccode',
        '注册为当前用户 macOS 登录项（SMAppService），开机自动就绪',
        () => {
          native.toggleAutostart?.();
        },
        true
      );
      addSwitch(
        'miniPill',
        '顶栏常驻实时负载胶囊',
        '在顶栏右侧显示轻量 CPU / 内存负载指示，点击直达操控中心',
        () => {
          miniPillEnabled = !miniPillEnabled;
          try { localStorage.setItem(MINI_PILL_STORAGE, miniPillEnabled ? '1' : '0'); } catch (_) {}
          if (miniPillEl) miniPillEl.hidden = !miniPillEnabled;
          syncNativeStateUI();
          startMiniTelemetryLoop();
        },
        false
      );
    } else {
      // Explicit 3-way close button behavior selector (Exit / Minimize to taskbar / Minimize to tray)
      const closeRow = h('div', 'win-set-row');
      const closeInfo = h('div', 'win-set-info');
      const closeTitleEl = h('strong', '', '点击关闭按钮 (×) 时');
      const closeDescEl = h('span', '', `自定义点击右上角 × 的行为：直接退出软件、最小化到任务栏或最小化到系统托盘（热键 ${GLOBAL_HOTKEY_LABEL} 唤醒）`);
      localize(closeTitleEl, 'When clicking the Close (×) button');
      localize(closeDescEl, `Choose whether × exits the app, minimizes to taskbar, or minimizes to tray (${GLOBAL_HOTKEY_LABEL} to restore).`);
      closeInfo.append(closeTitleEl, closeDescEl);
      const closeSel = document.createElement('select');
      closeSel.id = 'winCloseBehaviorSelect';
      closeSel.className = 'win-set-select';
      closeSel.setAttribute('aria-label', tx('点击关闭按钮行为', 'Close button behavior'));
      const closeOpts = [
        ['exit', '直接关闭并退出软件', 'Close and exit'],
        ['minimize', '最小化到任务栏', 'Minimize to taskbar'],
        ['tray', '最小化到系统托盘（后台运行）', 'Minimize to system tray'],
      ];
      for (const [val, zhTxt, enTxt] of closeOpts) {
        const o = document.createElement('option');
        o.value = val;
        o.textContent = tx(zhTxt, enTxt);
        localize(o, enTxt);
        closeSel.appendChild(o);
      }
      closeSel.value = winState.closeBehavior || (winState.closeToTray ? 'tray' : 'exit');
      closeSel.addEventListener('change', () => {
        const mode = closeSel.value;
        winState.closeBehavior = mode;
        winState.closeToTray = mode === 'tray';
        if (native?.setCloseBehavior) {
          native.setCloseBehavior(mode);
        } else if (native?.toggleCloseToTray) {
          const wantTray = mode === 'tray';
          if (Boolean(native.closeToTray) !== wantTray) native.toggleCloseToTray();
        }
        syncNativeStateUI();
        const label = mode === 'tray'
          ? tx('最小化到系统托盘', 'Minimize to tray')
          : mode === 'minimize'
            ? tx('最小化到任务栏', 'Minimize to taskbar')
            : tx('直接关闭并退出软件', 'Close and exit');
        showToast(tx(`点击 × 行为已设为：${label}`, `Close button set to: ${label}`), 'ok');
      });
      closeBehaviorSelectEl = closeSel;
      closeRow.append(closeInfo, closeSel);
      toggleList.append(closeRow);
      addSwitch(
        'autostart',
        '开机自动启动（静默最小化）',
        '写入当前用户 HKCU 启动项（无需管理员权限），开机后台静默待命',
        () => {
          native.toggleAutostart?.();
        },
        true
      );
      addSwitch(
        'contextMenu',
        '资源管理器右键「使用 ccode 打开」',
        '在文件夹及目录空白处右键直接以当前目录打开 ccode（HKCU 免提权）',
        () => {
          native.toggleContextMenu?.();
          showToast('已更新资源管理器右键菜单', 'ok');
        },
        true
      );
      addSwitch(
        'miniPill',
        '顶栏常驻实时负载胶囊',
        '在顶栏右侧显示轻量 CPU / 内存负载指示，点击直达操控中心',
        () => {
          miniPillEnabled = !miniPillEnabled;
          try { localStorage.setItem(MINI_PILL_STORAGE, miniPillEnabled ? '1' : '0'); } catch (_) {}
          if (miniPillEl) miniPillEl.hidden = !miniPillEnabled;
          syncNativeStateUI();
          startMiniTelemetryLoop();
        },
        false
      );
      addSwitch(
        'safeRender',
        '安全渲染模式（禁用 GPU 硬件加速）',
        '若遇到显卡驱动兼容导致的黑屏/闪烁，可切换此项并自动重启',
        () => native.toggleSafeRender?.(),
        true
      );
    }
    // Unified theme lives in Settings → 外观与语言 (跟随系统 / 浅色 / 深色)
    const themeRow = h('div', 'win-set-row');
    const themeInfo = h('div', 'win-set-info');
    themeInfo.append(
      h('strong', '', '主题与外观同步'),
      h('span', '', '原生窗口、启动页与工作区共用「外观与语言」中的「跟随系统 / 浅色 / 深色」设置')
    );
    const themeJump = h('button', 'wcc-btn', '前往外观设置 →');
    localize(themeInfo.firstChild, 'Shared theme');
    localize(themeInfo.lastChild, 'The app window, startup screen and workspace use the same appearance settings.');
    localize(themeJump, 'Appearance →');
    themeJump.type = 'button';
    themeJump.addEventListener('click', () => {
      window.ccodeClearSettingsSearch?.();
      const tab = document.querySelector('[data-settings-section="appearance"]');
      tab?.click();
      tab?.focus();
    });
    themeRow.append(themeInfo, themeJump);
    toggleList.append(themeRow);
    body.append(toggleGroup);

      const actsGroup = h('section', 'settings-group');
      const actsTitle = h('h5', 'settings-group-title', '快捷操作与维护');
      localize(actsTitle, 'Quick actions & maintenance');
      const actsCard = h('div', 'settings-group-card settings-group-card-pad');
      const acts = h('div', 'win-set-actions');
      actsCard.append(acts);
      actsGroup.append(actsTitle, actsCard);
      window.ccodeSyncSettingsSelects?.();
    const actionLabels = {
      [`打开 ${OS_NAME} 操控中心`]: `Open ${OS_NAME} Control Center`,
      '查看本地服务状态':'Service status', '重启本地服务':'Restart service',
      '打开本地数据目录':'Open data folder', '打开原生系统设置窗口':'System settings',
      '清理页面缓存并重新载入…':'Clear cache and reload…', '清理渲染缓存并重启':'Clear cache and restart'
    };
    const addAct = (label, fn) => {
      const b = h('button', 'wcc-btn', label);
      b.type = 'button';
      localize(b, actionLabels[label]);
      b.addEventListener('click', fn);
      acts.append(b);
    };
    addAct(`打开 ${OS_NAME} 操控中心`, () => {
      document.getElementById('settingsClose')?.click();
      openControlCenter();
    });
    if (native) {
      addAct('查看本地服务状态', () => native.serviceStatus?.());
      addAct('重启本地服务', () => native.restartServer?.());
      addAct('打开本地数据目录', () => native.openDataDir?.());
      if (isMacPlatform) {
        addAct('打开原生系统设置窗口', () => native.openNativeSettings?.());
        if (native.clearCacheAndRestart) {
          addAct('清理页面缓存并重新载入…', () => native.clearCacheAndRestart());
        }
      } else {
        addAct('清理渲染缓存并重启', () => native.clearCacheAndRestart?.());
      }
    }
    body.append(actsGroup);
    refreshDesktopLabels = () => localized.forEach(apply => apply());
    refreshDesktopLabels();
    syncNativeStateUI();
  }

  function mountTriggers() {
    if (!isDesktopPlatform) return;

    mountAppMenu();
    mountWindowsSettingsTab();
    installTaskbarProgressObserver();

    // 0. Centered topbar Command Palette search trigger (⌘K / Ctrl+K)
    const topbar = document.querySelector('.topbar');
    const topActions = document.querySelector('.topbar .agent-actions');
    if (topbar && topActions && !document.getElementById('tbCmdkBar')) {
      const cmdBtn = h('button', 'tb-cmdk-bar');
      cmdBtn.id = 'tbCmdkBar';
      cmdBtn.type = 'button';
      cmdBtn.title = tx(`打开命令面板 (${MOD_LABEL}K)`, `Open Command Palette (${MOD_LABEL}K)`);
      cmdBtn.setAttribute('aria-label', tx('搜索命令、对话或操作', 'Search commands, chats, or actions'));
      const ico = h('span', 'tb-cmdk-ico');
      ico.innerHTML = SVG.search;
      cmdBtn.append(
        ico,
        h('span', 'tb-cmdk-placeholder', tx('搜索命令、对话或操作…', 'Search commands, chats, or actions…')),
        h('kbd', 'tb-cmdk-kbd', `${MOD_LABEL}K`)
      );
      cmdBtn.addEventListener('click', () => {
        const pal = document.getElementById('cpPaletteBtn');
        if (pal) pal.click();
      });
      topbar.insertBefore(cmdBtn, topActions);
    }

    // 1. Topbar quick theme toggle + Control Center pill + Optional Live Telemetry Pill
    if (topActions && !document.getElementById('openWinControlBtn')) {
      const pill = h('button', 'tb-btn tb-win-pill');
      pill.id = 'openWinControlBtn';
      pill.type = 'button';
      pill.title = tx(`${OS_NAME} 操控中心 (${MOD_SHIFT_LABEL}D)`, `${OS_NAME} Control Center (${MOD_SHIFT_LABEL}D)`);
      pill.setAttribute('aria-label', tx(`${OS_NAME} 操控中心`, `${OS_NAME} Control Center`));
      pill.innerHTML = `${SVG.platformLogoSm}`;
      pill.addEventListener('click', () => openControlCenter());
      topActions.prepend(pill);
    }
    if (topActions && !document.getElementById('tbWinTelemetryPill')) {
      miniPillEl = h('button', 'tb-tele-pill');
      miniPillEl.id = 'tbWinTelemetryPill';
      miniPillEl.type = 'button';
      miniPillEl.title = tx('本机实时负载（点击打开操控中心）', 'Live host telemetry (open Control Center)');
      miniPillEl.hidden = !miniPillEnabled;
      miniPillEl.append(h('span', 'tb-tele-dot'), h('span', 'tb-tele-txt', 'CPU --% · MEM --%'));
      miniPillEl.addEventListener('click', () => openControlCenter('overview'));
      topActions.prepend(miniPillEl);
      startMiniTelemetryLoop();
    }
    if (topActions && !document.getElementById('tbWinThemeBtn')) {
      const tbtn = h('button', 'tb-btn tb-theme-btn');
      tbtn.id = 'tbWinThemeBtn';
      tbtn.type = 'button';
      const syncThemeBtn = () => {
        const isDark = document.body.classList.contains('theme-dark');
        tbtn.innerHTML = isDark ? SVG.sun : SVG.moon;
        tbtn.title = isDark ? tx('切换到浅色模式', 'Switch to light theme') : tx('切换到深色模式', 'Switch to dark theme');
        tbtn.setAttribute('aria-label', tbtn.title);
      };
      syncThemeBtn();
      let themeXfadeTimer = null;
      tbtn.addEventListener('click', () => {
        const next = document.body.classList.contains('theme-dark') ? 'light' : 'dark';
        const rootEl = document.documentElement;
        rootEl.classList.add('win-theme-xfade');
        tbtn.classList.add('is-flipping');
        if (themeXfadeTimer) clearTimeout(themeXfadeTimer);
        if (typeof window.ccodeApplyTheme === 'function') {
          window.ccodeApplyTheme(next);
        } else {
          document.querySelector(`#themeToggle .theme-pill[data-theme="${next}"]`)?.click();
        }
        syncThemeBtn();
        themeXfadeTimer = setTimeout(() => {
          rootEl.classList.remove('win-theme-xfade');
          tbtn.classList.remove('is-flipping');
          themeXfadeTimer = null;
        }, 260);
      });
      new MutationObserver(syncThemeBtn).observe(document.body, {
        attributes: true,
        attributeFilter: ['class'],
      });
      topActions.prepend(tbtn);
    }

    // 1b. Native Frameless Topbar Drag / Zoom (Windows & macOS) + Windows Caption Controls
    if (window.ccodeNative?.frameless && topbar && !topbar.dataset.framelessBound) {
      topbar.dataset.framelessBound = '1';
      topbar.addEventListener('mousedown', (e) => {
        if (e.button !== 0) return;
        if (e.target.closest('button, a, input, select, .win-menu-pop, .more-menu, .win-cap-controls')) return;
        window.ccodeNative.windowDrag?.();
      });
      topbar.addEventListener('dblclick', (e) => {
        if (e.target.closest('button, a, input, select, .win-menu-pop, .more-menu, .win-cap-controls')) return;
        window.ccodeNative.windowToggleMaximize?.();
      });

      if (isWinPlatform && !document.getElementById('winCaptionControls')) {
        document.documentElement.classList.add('win-frameless');
        const cap = h('div', 'win-cap-controls');
        cap.id = 'winCaptionControls';

        const minBtn = h('button', 'win-cap-btn');
        minBtn.type = 'button';
        minBtn.title = '最小化';
        minBtn.setAttribute('aria-label', '最小化');
        minBtn.innerHTML = SVG.winMin;
        minBtn.addEventListener('click', () => window.ccodeNative.windowMinimize?.());

        winMaxBtnEl = h('button', 'win-cap-btn');
        winMaxBtnEl.type = 'button';
        winMaxBtnEl.setAttribute('aria-label', '最大化或还原');
        winMaxBtnEl.addEventListener('click', () => window.ccodeNative.windowToggleMaximize?.());

        const closeBtn = h('button', 'win-cap-btn is-close');
        closeBtn.type = 'button';
        closeBtn.title = '关闭';
        closeBtn.setAttribute('aria-label', '关闭');
        closeBtn.innerHTML = SVG.winClose;
        closeBtn.addEventListener('click', () => window.ccodeNative.windowClose?.());
        winCloseBtnEl = closeBtn;

        cap.append(minBtn, winMaxBtnEl, closeBtn);
        topbar.append(cap);
        syncNativeStateUI();
        scheduleMaxButtonRectSync();
        window.addEventListener('resize', scheduleMaxButtonRectSync);
        if (typeof ResizeObserver === 'function') {
          try {
            new ResizeObserver(scheduleMaxButtonRectSync).observe(winMaxBtnEl);
          } catch (_) {}
        }
        // Keep HTMAXBUTTON disabled whenever Settings / Command Palette / Control Center modal opens
        const modalObserver = new MutationObserver(scheduleMaxButtonRectSync);
        ['settingsPanel', 'cpOverlay'].forEach((id) => {
          const el = document.getElementById(id);
          if (el) modalObserver.observe(el, { attributes: true, attributeFilter: ['hidden', 'class'] });
        });

        // 8-direction invisible edge & corner resize grips for native OS resizing across WebView2
        if (!document.getElementById('winResizeLayer')) {
          const layer = h('div', 'win-resize-layer');
          layer.id = 'winResizeLayer';
          layer.setAttribute('aria-hidden', 'true');
          ['n', 's', 'w', 'e', 'nw', 'ne', 'sw', 'se'].forEach((dir) => {
            const grip = h('div', `win-rz win-rz-${dir}`);
            grip.dataset.rzDir = dir;
            grip.addEventListener('mousedown', (e) => {
              if (e.button !== 0 || winState.maximized) return;
              e.preventDefault();
              e.stopPropagation();
              window.ccodeNative.windowResize?.(dir);
            });
            layer.append(grip);
          });
          document.body.append(layer);
        }
      }
    }

    // 2. Icon rail shortcut
    const railSpacer = document.querySelector('#iconRail .ir-spacer');
    if (railSpacer && !document.getElementById('irWinControl')) {
      const btn = h('button', 'ir-btn');
      btn.id = 'irWinControl';
      btn.type = 'button';
      btn.title = `${OS_NAME} 操控中心 (${MOD_SHIFT_LABEL}D)`;
      btn.setAttribute('aria-label', `${OS_NAME} 操控中心`);
      btn.innerHTML = SVG.platformLogo;
      const label = h('span', 'rail-label', lang === 'en' ? 'Desktop' : '桌面');
      label.dataset.i18n = 'nav_desktop';
      btn.append(label);
      btn.addEventListener('click', () => openControlCenter());
      railSpacer.before(btn);
    }

    // 3. Make conversation project strip clickable to reveal folder in Finder / Explorer
    const projBar = document.getElementById('conversationProject');
    if (projBar && !projBar.dataset.winRevealBound) {
      projBar.dataset.winRevealBound = '1';
      projBar.addEventListener('click', () => {
        const dir = projBar.title || window.ccodeFolderPath?.() || '';
        if (!dir) return;
        if (window.ccodeNative?.revealPath) window.ccodeNative.revealPath(dir);
        else api('/api/windows/open', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ target: dir, reveal: true }) }).catch(() => {});
      });
    }
  }

  window.ccodeWinControl = {
    open: openControlCenter,
    close: closeControlCenter,
    screenshot: () => takeScreenshot(null),
    launchExternalTerminal: async () => {
      try {
        const cid = typeof window.ensureConversationId === 'function' ? window.ensureConversationId() : undefined;
        const r = await api('/api/windows/launch-terminal', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: cid }),
        });
        if (r && r.ok === false) throw new Error(r.error || '启动外部终端失败');
        showToast(`已启动 ${r.launcher || '外部终端'}`, 'ok');
      } catch (e) { showToast(e.message, 'err'); }
    },
  };

  let lastToggleTs = 0;

  function init() {
    normalizeDesktopShortcuts(document);
    mountTriggers();
    enhanceEmptyThread();

    // Coalesce dynamic DOM mutations into at most one rAF pass so high-frequency
    // token streaming never triggers synchronous querySelectorAll scans.
    const chatMessages = document.getElementById('chatMessages');
    if (chatMessages) {
      let emptyRaf = 0;
      new MutationObserver(() => {
        if (emptyRaf) return;
        emptyRaf = requestAnimationFrame(() => {
          emptyRaf = 0;
          enhanceEmptyThread();
        });
      }).observe(chatMessages, {
        childList: true,
      });
    }
    const cmdk = document.getElementById('cmdkList');
    if (cmdk) {
      new MutationObserver(() => normalizeDesktopShortcuts(cmdk)).observe(cmdk, {
        childList: true,
        subtree: true,
      });
    }
    const appBody = document.querySelector('.app-body');
    if (appBody) {
      const pendingNodes = new Set();
      let normRaf = 0;
      new MutationObserver((mutations) => {
        for (const m of mutations) {
          // Generated text and terminal output never contain desktop shortcut UI.
          if (m.target.closest?.('.harness-answer, #termLog, #termPtyScreen')) continue;
          for (const node of m.addedNodes) {
            if (node.nodeType === 1) pendingNodes.add(node);
          }
        }
        if (pendingNodes.size && !normRaf) {
          normRaf = requestAnimationFrame(() => {
            normRaf = 0;
            pendingNodes.forEach((n) => {
              if (n.isConnected) normalizeDesktopShortcuts(n);
            });
            pendingNodes.clear();
          });
        }
      }).observe(appBody, { childList: true, subtree: true });
    }

    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('resize', () => {
        if (backdrop && !backdrop.hidden) updateTabInk();
      });
    }
    if (typeof document.addEventListener === 'function') {
      document.addEventListener('visibilitychange', () => {
        if (!document.hidden && liveEnabled && backdrop && !backdrop.hidden && !loading) {
          refreshData(false, true);
        }
      });
    }

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        if (appMenuPop && !appMenuPop.hidden) {
          e.preventDefault();
          closeAppMenu();
          return;
        }
        if (backdrop && !backdrop.hidden) {
          e.preventDefault();
          closeControlCenter();
          return;
        }
      }
      if (backdrop && !backdrop.hidden && !e.ctrlKey && !e.metaKey && !e.altKey) {
        const tag = (document.activeElement?.tagName || '').toLowerCase();
        if (tag !== 'input' && tag !== 'textarea' && tag !== 'select') {
          const tabMap = { '1': 'overview', '2': 'windows', '3': 'processes' };
          if (tabMap[e.key]) {
            e.preventDefault();
            backdrop.querySelector(`.wcc-tab[data-wcc-tab="${tabMap[e.key]}"]`)?.click();
            return;
          }
        }
      }
      if (!isDesktopPlatform || e.repeat) return;
      const mod = isMacPlatform ? e.metaKey : (e.ctrlKey || e.metaKey);
      const k = (e.key || '').toLowerCase();
      if (mod && e.shiftKey && k === 'd') {
        const now = Date.now();
        if (now - lastToggleTs < 250) return;
        lastToggleTs = now;
        e.preventDefault();
        if (backdrop && !backdrop.hidden) closeControlCenter();
        else openControlCenter();
        return;
      }
      if (mod && e.shiftKey && k === 'x') {
        e.preventDefault();
        takeScreenshot(null);
        return;
      }
      if (mod && e.altKey && k === 't') {
        e.preventDefault();
        window.ccodeWinControl.launchExternalTerminal();
        return;
      }
      if (mod && e.altKey && k === 's') {
        e.preventDefault();
        document.getElementById('tbSidebar')?.click();
        return;
      }
      if (mod && e.shiftKey && k === 'w') {
        e.preventDefault();
        document.getElementById('openTaskStudio')?.click();
        return;
      }
      if (mod && e.shiftKey && k === 'p') {
        e.preventDefault();
        window.CCodeWorkspace?.show('plugins');
        return;
      }
      if (mod && e.shiftKey && k === 's') {
        e.preventDefault();
        window.CCodeWorkspace?.show('skills');
        return;
      }
      if (mod && !e.shiftKey && !e.altKey && k === 'l') {
        e.preventDefault();
        const et = document.getElementById('emptyTarget');
        if (et) { et.focus(); et.select(); }
        else document.getElementById('composerTarget')?.click();
        return;
      }
      if (mod && !e.shiftKey && !e.altKey && k === 'r' && window.ccodeNative?.reload) {
        e.preventDefault();
        window.ccodeNative.reload();
        return;
      }
      if (mod && !e.altKey && window.ccodeNative?.zoom) {
        if (e.key === '=' || e.key === '+') { e.preventDefault(); window.ccodeNative.zoom('in'); }
        else if (e.key === '-') { e.preventDefault(); window.ccodeNative.zoom('out'); }
        else if (e.key === '0') { e.preventDefault(); window.ccodeNative.zoom('reset'); }
      }
    });
  }

  window.ccodeRefreshDesktopI18n = function () {
    refreshDesktopLabels?.();
    const cmdBtn = document.getElementById('tbCmdkBar');
    if (cmdBtn) {
      cmdBtn.title = tx(`打开命令面板 (${MOD_LABEL}K)`, `Open Command Palette (${MOD_LABEL}K)`);
      cmdBtn.setAttribute('aria-label', tx('搜索命令、对话或操作', 'Search commands, chats, or actions'));
      const ph = cmdBtn.querySelector('.tb-cmdk-placeholder');
      if (ph) ph.textContent = tx('搜索命令、对话或操作…', 'Search commands, chats, or actions…');
    }
    const ctrlBtn = document.getElementById('openWinControlBtn');
    if (ctrlBtn) {
      ctrlBtn.title = tx(`${OS_NAME} 操控中心 (${MOD_SHIFT_LABEL}D)`, `${OS_NAME} Control Center (${MOD_SHIFT_LABEL}D)`);
      ctrlBtn.setAttribute('aria-label', tx(`${OS_NAME} 操控中心`, `${OS_NAME} Control Center`));
    }
    if (miniPillEl) {
      miniPillEl.title = tx('本机实时负载（点击打开操控中心）', 'Live host telemetry (open Control Center)');
    }
    const themeBtn = document.getElementById('tbWinThemeBtn');
    if (themeBtn) {
      const isDark = document.body.classList.contains('theme-dark');
      themeBtn.title = isDark ? tx('切换到浅色模式', 'Switch to light theme') : tx('切换到深色模式', 'Switch to dark theme');
      themeBtn.setAttribute('aria-label', themeBtn.title);
    }
    const starterLink = document.querySelector('.win-starters-link');
    if (starterLink) starterLink.textContent = tx('打开操控中心 →', 'Open Control Center →');
    const navBtn = document.getElementById('settingsNavWindows');
    const winBody = document.getElementById('settingsWindowsBody');
    if (navBtn && winBody) {
      const lbl = navBtn.querySelector('span:last-child');
      if (lbl) lbl.textContent = isMacPlatform ? tx('macOS 桌面', 'macOS Desktop') : tx('Windows 桌面', 'Windows Desktop');
      const hdr = winBody.querySelector('.settings-section-title > span:last-child');
      if (hdr) hdr.textContent = isMacPlatform ? tx('macOS 桌面与系统集成', 'macOS Desktop & Integration') : tx('Windows 桌面与系统集成', 'Windows Desktop & Integration');
    }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }
})();
