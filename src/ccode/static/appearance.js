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
        const newChatKey = root.querySelector('#newChatShortcut');
        if (newChatKey) newChatKey.textContent = this.newChat;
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

  function applyRadius(value) {
    const radius = ['standard', 'soft', 'sharp'].includes(value) ? value : 'standard';
    if (radius === 'standard') delete body.dataset.radius;
    else body.dataset.radius = radius;
    try { localStorage.setItem('ccode_radius', radius); } catch {}
    markSelection('#radiusToggle [data-radius]', 'radius', radius);
  }

  function applyChromeStyle(value) {
    const style = value === 'classic' ? 'classic' : 'quiet';
    if (style === 'quiet') delete body.dataset.chromeStyle;
    else body.dataset.chromeStyle = style;
    try { localStorage.setItem('ccode_chrome_style', style); } catch {}
    markSelection('#chromeStyleToggle [data-chrome-style]', 'chromeStyle', style);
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

  const CODE_THEMES = [
    { id: 'auto', name: '跟随外观', nameEn: 'Auto', kind: 'auto' },
    { id: 'light', name: 'Light', nameEn: 'Light', kind: 'light' },
    { id: 'dark', name: 'Dark', nameEn: 'Dark', kind: 'dark' },
    { id: 'github-light', name: 'GitHub Light', nameEn: 'GitHub Light', kind: 'light' },
    { id: 'github-dark', name: 'GitHub Dark', nameEn: 'GitHub Dark', kind: 'dark' },
    { id: 'tokyo-night', name: 'Tokyo Night', nameEn: 'Tokyo Night', kind: 'dark' },
    { id: 'one-dark-pro', name: 'One Dark Pro', nameEn: 'One Dark Pro', kind: 'dark' },
    { id: 'catppuccin-latte', name: 'Catppuccin Latte', nameEn: 'Catppuccin Latte', kind: 'light' },
    { id: 'catppuccin-mocha', name: 'Catppuccin Mocha', nameEn: 'Catppuccin Mocha', kind: 'dark' },
    { id: 'nord', name: 'Nord', nameEn: 'Nord', kind: 'dark' },
    { id: 'dracula', name: 'Dracula', nameEn: 'Dracula', kind: 'dark' },
    { id: 'solarized-light', name: 'Solarized Light', nameEn: 'Solarized Light', kind: 'light' },
    { id: 'linen', name: 'Linen', nameEn: 'Linen', kind: 'light' },
    { id: 'mint-paper', name: 'Mint Paper', nameEn: 'Mint Paper', kind: 'light' },
    { id: 'glacier', name: 'Glacier', nameEn: 'Glacier', kind: 'light' },
    { id: 'abyss', name: 'Abyss', nameEn: 'Abyss', kind: 'dark' },
    { id: 'ember', name: 'Ember', nameEn: 'Ember', kind: 'dark' },
    { id: 'inkstone', name: 'Inkstone', nameEn: 'Inkstone', kind: 'dark' },
  ];
  const VALID_CODE_THEME_IDS = new Set(CODE_THEMES.map(t => t.id));

  const CODE_THEME_ALIASES = { 'orca-light': 'light', 'orca-dark': 'dark' };

  function applyCodeTheme(value) {
    const normalized = CODE_THEME_ALIASES[value] || value;
    const id = VALID_CODE_THEME_IDS.has(normalized) ? normalized : 'auto';
    if (id === 'auto') delete body.dataset.codeTheme;
    else body.dataset.codeTheme = id;
    try { localStorage.setItem('ccode.code_theme', id); } catch {}
    document.querySelectorAll('#codeThemeGrid [data-code-theme-id]').forEach(btn => {
      const on = btn.dataset.codeThemeId === id;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-pressed', String(on));
    });
    const sel = document.getElementById?.('cvSbThemeSelect');
    if (sel && sel.value !== id) sel.value = id;
  }

  function renderCodeThemePicker() {
    const grid = document.getElementById?.('codeThemeGrid');
    if (!grid) return;
    const isZh = (localStorage.getItem('cyberfox_lang') || 'zh') !== 'en';
    const current = body.dataset.codeTheme || 'auto';
    grid.replaceChildren(...CODE_THEMES.map(theme => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'ct-card' + (theme.id === current ? ' is-active' : '');
      btn.dataset.codeThemeId = theme.id;
      btn.setAttribute('aria-pressed', String(theme.id === current));
      const sample = document.createElement('span');
      sample.className = 'ct-swatch';
      sample.dataset.codeTheme = theme.id;
      sample.setAttribute('aria-hidden', 'true');
      sample.innerHTML = '<b>let</b> x = <i>"Aa"</i>';
      const label = document.createElement('span');
      label.className = 'ct-name';
      label.textContent = isZh ? theme.name : theme.nameEn;
      btn.append(sample, label);
      btn.addEventListener('click', () => applyCodeTheme(theme.id));
      return btn;
    }));
  }

  window.CCodeCodeThemes = CODE_THEMES;
  window.ccodeApplyTheme = applyTheme;
  window.ccodeApplyDensity = applyDensity;
  window.ccodeApplyRadius = applyRadius;
  window.ccodeApplyChromeStyle = applyChromeStyle;
  window.ccodeApplyCodeTheme = applyCodeTheme;
  window.ccodeRenderCodeThemePicker = renderCodeThemePicker;
  const stored = localStorage.getItem('cyberfox_theme');
  const density = localStorage.getItem('ccode_density');
  const storedRadius = localStorage.getItem('ccode_radius');
  const storedChromeStyle = localStorage.getItem('ccode_chrome_style');
  const storedCodeTheme = localStorage.getItem('ccode.code_theme');
  const nativeTheme = window.ccodeNative?.initialTheme;
  const nativeDensity = window.ccodeNative?.initialDensity;
  applyDensity(density || nativeDensity || (stored === 'codex' ? 'compact' : 'standard'));
  applyRadius(storedRadius || 'standard');
  applyChromeStyle(storedChromeStyle || 'quiet');
  applyTheme(!density && nativeTheme === 'system' ? 'system' : stored || nativeTheme || 'system');
  applyCodeTheme(storedCodeTheme || 'auto');

  media.addEventListener('change', () => {
    if (body.dataset.theme === 'system') applyTheme('system');
  });
  document.addEventListener('DOMContentLoaded', () => {
    markSelection('#themeToggle [data-theme]', 'theme', body.dataset.theme);
    markSelection('#densityToggle [data-density]', 'density', body.dataset.density);
    markSelection('#radiusToggle [data-radius]', 'radius', body.dataset.radius || 'standard');
    markSelection('#chromeStyleToggle [data-chrome-style]', 'chromeStyle', body.dataset.chromeStyle || 'quiet');
    renderCodeThemePicker();
    shortcuts.syncDom(document);
    for (const button of document.querySelectorAll('#themeToggle [data-theme]')) {
      button.addEventListener('click', () => applyTheme(button.dataset.theme));
    }
    for (const button of document.querySelectorAll('#densityToggle [data-density]')) {
      button.addEventListener('click', () => applyDensity(button.dataset.density));
    }
    for (const button of document.querySelectorAll('#radiusToggle [data-radius]')) {
      button.addEventListener('click', () => applyRadius(button.dataset.radius));
    }
    for (const button of document.querySelectorAll('#chromeStyleToggle [data-chrome-style]')) {
      button.addEventListener('click', () => window.CCodeScheme ? window.CCodeScheme.select('uiSkin', button.dataset.chromeStyle === 'classic' ? 'classic' : 'hybrid') : applyChromeStyle(button.dataset.chromeStyle));
    }
  }, { once: true });
})();
