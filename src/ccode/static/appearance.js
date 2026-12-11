// Resolve appearance and platform shortcuts before painting the workspace.
// Native shells, topbar, empty-state cards, settings, and shortcut guides all
// consume these shared entry points so macOS and Windows stay in lockstep.
(() => {
  const docEl = document.documentElement;
  const body = document.body;
  const media = window.matchMedia('(prefers-color-scheme: dark)');

  function detectMac() {
    if (docEl?.classList?.contains('mac-client')) return true;
    if (docEl?.classList?.contains('win-client')) return false;
    return typeof navigator !== 'undefined' && /Mac/i.test(navigator.platform || navigator.userAgent || '');
  }

  function buildShortcuts() {
    const mac = detectMac();
    const mod = mac ? '⌘' : 'Ctrl+';
    const shift = mac ? '⌘⇧' : 'Ctrl+Shift+';
    const alt = mac ? '⌘⌥' : 'Ctrl+Alt+';
    const enter = mac ? '↩' : 'Enter';
    return {
      mac,
      mod,
      shift,
      alt,
      enter,
      palette: `${mod}K`,
      quickOpen: `${mod}P`,
      gotoLine: `${mod}G`,
      newChat: `${mod}N`,
      steer: mac ? '⌘↩' : 'Ctrl+Enter',
      settings: `${mod},`,
      toggleSidebar: `${mod}B`,
      toggleTerminal: `${mod}J`,
      toggleCode: `${mod}E`,
      shortcuts: `${mod}/`,
      controlCenter: `${shift}D`,
      quickCapture: `${shift}S`,
      globalHotkey: mac ? '⌃⌥C' : 'Ctrl+Alt+C',
      zoom: mac ? '⌘ +/-/0' : 'Ctrl +/-/0',
      quit: mac ? '⌘Q' : 'Alt+F4',
      steerBanner(zh = true) {
        return zh
          ? `执行中 · ${enter} 排队下一轮 · ${this.steer} 立即引导`
          : `Running · ${enter} queue next · ${this.steer} steer now`;
      },
      syncDom(root = document) {
        if (!root || !root.querySelector) return;
        const lang = localStorage.getItem('cyberfox_lang') || 'zh';
        const zh = lang !== 'en';
        const steerEl = root.querySelector('#composerSteerText');
        if (steerEl) steerEl.textContent = this.steerBanner(zh);
        const palBtn = root.querySelector('#cpPaletteBtn');
        if (palBtn) {
          palBtn.title = (zh ? '命令面板 ' : 'Command Palette ') + this.palette;
          const keys = palBtn.querySelectorAll('.cp-kbd-key');
          if (keys.length >= 2) {
            keys[0].textContent = mac ? '⌘' : 'Ctrl';
            keys[1].textContent = 'K';
          }
        }
        const steerBtn = root.querySelector('#composerSteerBtn');
        if (steerBtn) {
          steerBtn.title = (zh ? '立即中途引导当前任务 ' : 'Steer active turn ') + `(${this.steer})`;
        }
      },
    };
  }

  const shortcuts = buildShortcuts();
  window.CCodeShortcuts = shortcuts;

  function markSelection(selector, key, value) {
    document.querySelectorAll(selector).forEach(button => {
      const selected = button.dataset[key] === value;
      button.classList.toggle('active', selected);
      button.setAttribute('aria-pressed', String(selected));
    });
  }

  function applyDensity(value) {
    const density = value === 'compact' ? 'compact' : 'standard';
    body.dataset.density = density;
    localStorage.setItem('ccode_density', density);
    markSelection('#densityToggle [data-density]', 'density', density);
  }

  function applyTheme(value, systemDark = media.matches) {
    if (value === 'codex') {
      applyDensity('compact');
      value = 'light';
    }
    const theme = ['light', 'dark'].includes(value) ? value : 'system';
    body.dataset.theme = theme;
    body.classList.toggle('theme-dark', theme === 'system' ? systemDark : theme === 'dark');
    localStorage.setItem('cyberfox_theme', theme);
    markSelection('#themeToggle [data-theme]', 'theme', theme);
    document.querySelectorAll('[data-more-theme]').forEach(btn => {
      const selected = btn.dataset.moreTheme === theme;
      btn.classList.toggle('active', selected);
      btn.setAttribute('aria-checked', String(selected));
    });
    window.__ccodeWinState?.({ followSystemTheme: theme === 'system', theme });
  }

  window.ccodeApplyTheme = applyTheme;
  window.ccodeApplyDensity = applyDensity;
  const stored = localStorage.getItem('cyberfox_theme');
  const density = localStorage.getItem('ccode_density');
  const nativeTheme = window.ccodeNative?.initialTheme;
  const nativeDensity = window.ccodeNative?.initialDensity;
  applyDensity(density || nativeDensity || (stored === 'codex' ? 'compact' : 'standard'));
  applyTheme(!density && nativeTheme === 'system' ? 'system' : stored || nativeTheme || 'system');

  media.addEventListener('change', () => {
    if (body.dataset.theme === 'system') applyTheme('system');
  });
  document.addEventListener('DOMContentLoaded', () => {
    markSelection('#themeToggle [data-theme]', 'theme', body.dataset.theme);
    markSelection('#densityToggle [data-density]', 'density', body.dataset.density);
    shortcuts.syncDom(document);
    for (const button of document.querySelectorAll('#themeToggle [data-theme]')) {
      button.addEventListener('click', () => applyTheme(button.dataset.theme));
    }
    for (const button of document.querySelectorAll('#densityToggle [data-density]')) {
      button.addEventListener('click', () => applyDensity(button.dataset.density));
    }
  }, { once: true });
})();
