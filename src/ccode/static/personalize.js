// Shared by the browser, WKWebView and WebView2. Keep the native light/dark
// preference authoritative when switching modes outside this panel.
(() => {
  const key = 'ccode_appearance_v1';
  // Adaptive presets use the same schema as the original fixed presets below.
  const adaptive = {
    'Light / Dark': [
      ['light','#ffffff','#0969da','#f5f5f5','#ffffff','#0a0a0a','#595959'],
      ['dark','#0a0a0a','#58a6ff','#1c1c1c','#171717','#f0f0f0','#a8a8a8'],
    ],
    Mono: [
      ['light','#ffffff','#171717','#f5f5f5','#ffffff','#0a0a0a','#595959'],
      ['dark','#0a0a0a','#e5e5e5','#1b1b1b','#161616','#f0f0f0','#a6a6a6'],
    ],
    Dusk: [
      ['light','#fafafa','#0b63d1','#f0f0f2','#ffffff','#111113','#585862'],
      ['dark','#131316','#64a9ff','#1c1c21','#222228','#f2f2f5','#a9a9b5'],
    ],
    Classic: [
      ['light','#fcfcfd','#3655d6','#f1f3f7','#ffffff','#18212f','#536174'],
      ['dark','#181818','#6cb0ff','#202020','#2c2c2e','#ffffff','#a4a4a8'],
    ],
    Lagoon: [
      ['light','#f5fbfb','#006c79','#deeff1','#ffffff','#102f36','#416069'],
      ['dark','#0c2027','#65dbe5','#102e36','#173942','#e1f8fa','#a2c6cd'],
    ],
    Pine: [
      ['light','#f6fbf7','#166442','#e1f0e5','#ffffff','#112f24','#456153'],
      ['dark','#0f211b','#77dfaa','#142e25','#1c3c31','#e3f7ed','#a7caba'],
    ],
    Matcha: [
      ['light','#fafbf1','#526919','#ebefd5','#fffffa','#242e14','#536037'],
      ['dark','#1b2112','#bfde72','#252d19','#323e22','#f1f8dd','#becaa1'],
    ],
    Honey: [
      ['light','#fffbef','#885300','#f8ebc9','#fffefa','#392b10','#6d5936'],
      ['dark','#261d0f','#ffc563','#352812','#49361a','#fff2d6','#ddc397'],
    ],
    Clay: [
      ['light','#fff8f4','#a33e1d','#f7e5db','#ffffff','#3f2019','#765348'],
      ['dark','#251915','#ff9e74','#34221c','#472f25','#ffebe2','#dab6a6'],
    ],
    Rose: [
      ['light','#fff7f9','#aa254f','#fae3eb','#ffffff','#411c29','#795060'],
      ['dark','#27161e','#ff97b8','#361e2a','#482936','#ffe8ef','#dab2c1'],
    ],
    Fjord: [
      ['light','#f6faff','#175bb3','#e0ecfc','#ffffff','#142b48','#435d7a'],
      ['dark','#0e1a2e','#89bdff','#142641','#203756','#e5efff','#afc6e8'],
    ],
    Slate: [
      ['light','#f8f9fa','#3f5367','#e8ebee','#ffffff','#19222c','#52606d'],
      ['dark','#181c21','#c3d4e5','#20262e','#303943','#f2f6fa','#b5c2cf'],
    ],
  };
  const adaptiveNames = {
    'Light / Dark':'Light / Dark', Mono:'极简黑白', Dusk:'曜石深灰', Classic:'经典蓝',
    Lagoon:'潟湖', Pine:'松林', Matcha:'抹茶', Honey:'蜂蜜', Clay:'陶土', Rose:'玫瑰', Fjord:'峡湾', Slate:'岩灰',
  };
  const quietPresets = new Set(['Light / Dark', 'Mono', 'Dusk', 'Light', 'Dark']);
  const palettes = {
    // Mode, canvas, accent, sidebar, controls, foreground, secondary.
    Light: ['light','#ffffff','#0969da','#f5f5f5','#ffffff','#0a0a0a','#595959'],
    Dark: ['dark','#0a0a0a','#58a6ff','#1c1c1c','#171717','#f0f0f0','#a8a8a8'],
    'GitHub Light': ['light','#ffffff','#0969da','#f6f8fa','#ffffff','#1f2328','#59636e'],
    'GitHub Dark': ['dark','#0d1117','#58a6ff','#010409','#161b22','#e6edf3','#9198a1'],
    'GitHub Dimmed': ['dark','#22272e','#65adff','#1c2128','#2d333b','#d1d7e0','#adbac7'],
    'GitHub Light Contrast': ['light','#ffffff','#0349b4','#f0f3f6','#ffffff','#0e1116','#424a53'],
    'GitHub Dark Contrast': ['dark','#010409','#71b7ff','#0d1117','#161b22','#ffffff','#c9d1d9'],
    Plum: ['dark','#201c29','#c6a5ff','#191620','#302a3b','#f2eafb','#b8aec7'],
    Sage: ['light','#f8fbf8','#146747','#edf4ed','#ffffff','#172e25','#486052'],
    Sand: ['light','#fffbf4','#9b491a','#f6efe3','#ffffff','#32281e','#695748'],
    Obsidian: ['dark', '#17191d', '#a4b3ff'],
    Midnight: ['dark', '#101827', '#60a5fa'],
    Graphite: ['dark', '#202124', '#d4d4d8'],
    Forest: ['dark', '#121c19', '#6ee7b7'],
    Paper: ['light', '#faf9f6', '#3655d6'],
    'High Contrast': ['dark', '#000000', '#ffd60a'],
  };
  const fonts = ['inherit', 'geist', 'system-ui', 'inter', 'serif', 'monospace'];
  const fontStacks = {
    geist: "'Geist', -apple-system, BlinkMacSystemFont, 'Segoe UI Variable Text', 'Segoe UI', 'PingFang SC', 'Microsoft YaHei UI', sans-serif",
    'system-ui': "-apple-system, BlinkMacSystemFont, 'Segoe UI Variable Text', 'Segoe UI', 'PingFang SC', 'Microsoft YaHei UI', system-ui, sans-serif",
    inter: "'Inter', 'Geist', -apple-system, BlinkMacSystemFont, 'PingFang SC', 'Microsoft YaHei UI', sans-serif",
    serif: "'Charter', 'Georgia', 'Songti SC', 'STSong', 'Noto Serif CJK SC', serif",
    monospace: "'Geist Mono', 'SF Mono', SFMono-Regular, 'Cascadia Mono', 'JetBrains Mono', ui-monospace, monospace",
  };
  const codeFonts = ['inherit', 'geist-mono', 'sf-mono', 'jetbrains-mono', 'cascadia-mono', 'fira-code'];
  const codeFontStacks = {
    'geist-mono': "'Geist Mono', 'SF Mono', SFMono-Regular, 'Cascadia Mono', 'JetBrains Mono', Menlo, Consolas, ui-monospace, monospace",
    'sf-mono': "'SF Mono', SFMono-Regular, Menlo, Monaco, 'Geist Mono', ui-monospace, monospace",
    'jetbrains-mono': "'JetBrains Mono', 'Geist Mono', 'SF Mono', Consolas, ui-monospace, monospace",
    'cascadia-mono': "'Cascadia Mono', 'Cascadia Code', 'Geist Mono', Consolas, ui-monospace, monospace",
    'fira-code': "'Fira Code', 'Geist Mono', 'SF Mono', Consolas, ui-monospace, monospace",
  };
  const ranges = { size: [12,24,1,15], leading: [1.2,2.2,0.1,1.6], radius: [0,30,1,16], opacity: [70,100,1,100] };
  const colors = ['accent','chat','code','terminal'];
  let en = localStorage.getItem('cyberfox_lang') === 'en';
  const t = (zh, english) => en ? english : zh;
  function validate(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw Error();
    for (const [name,v] of Object.entries(value)) {
      if (colors.includes(name) && typeof v === 'string' && /^#[0-9a-f]{6}$/i.test(v)) continue;
      if (name === 'preset' && typeof v === 'string' && (Object.hasOwn(palettes,v) || Object.hasOwn(adaptive,v))) continue;
      if (name === 'font' && fonts.includes(v)) continue;
      if (name === 'codeFont' && codeFonts.includes(v)) continue;
      if (name === 'motion' && typeof v === 'boolean') continue;
      if (Object.hasOwn(ranges,name) && Number.isFinite(v) && v >= ranges[name][0] && v <= ranges[name][1]) continue;
      throw Error();
    }
    return value;
  }
  let prefs = {};
  try { prefs = validate(JSON.parse(localStorage.getItem(key) || window.ccodeNative?.initialStyle)); } catch {}
  const body = document.body;
  const style = document.createElement('style');
  document.head.append(style);
  function resolvePalette(name, dark) {
    const [mode,canvas,link,side,control,foreground,muted] =
      adaptive[name]?.[dark ? 1 : 0] || palettes[name] || [];
    if (!mode) return {};
    const ink = foreground || (mode === 'dark' ? '#ffffff' : '#101827');
    const tint = weight => 'color-mix(in srgb,' + canvas + ' ' + weight + '%,' + ink + ')';
    return {
      canvas, link, ink, chrome: side || tint(95), field: control || tint(90),
      secondary: muted || (name === 'High Contrast' ? ink : ''),
    };
  }
  function currentPreset() {
    const mode = body.classList.contains('theme-dark') ? 'dark' : 'light';
    return palettes[prefs.preset] && palettes[prefs.preset][0] !== mode ? null : prefs.preset;
  }
  function paint() {
    const dark = body.classList.contains('theme-dark');
    const activePreset = currentPreset();
    const vars = resolvePalette(activePreset, dark);
    const accent = prefs.accent || vars.link;
    if (accent) {
      vars.link = accent;
      vars.action = adaptive[prefs.preset] && !prefs.accent
        ? (dark ? 'color-mix(in srgb,' + accent + ' 54%, black)' : accent)
        : 'color-mix(in srgb,' + accent + ' 62%, black)';
    }
    if (prefs.chat) vars.canvas = prefs.chat;
    for (const name of ['canvas','chrome','field','ink','secondary','link','action']) {
      body.style.setProperty('--' + name, vars[name] || '');
    }
    if (quietPresets.has(activePreset)) {
      body.dataset.paletteFamily = activePreset === 'Mono' ? 'mono' : 'neutral';
    } else {
      delete body.dataset.paletteFamily;
    }
    if (window.ccodeNative) {
      body.dataset.customStyle = JSON.stringify(prefs);
      body.dataset.customCanvas = vars.canvas || '';
    }
    const css = [];
    const uiFontStack = prefs.font && prefs.font !== 'inherit' ? fontStacks[prefs.font] || prefs.font : '';
    const monoFontStack = prefs.codeFont && prefs.codeFont !== 'inherit' ? codeFontStacks[prefs.codeFont] || '' : '';
    if (uiFontStack) {
      css.push('body{--ccode-font-sans:' + uiFontStack + ';--font:' + uiFontStack + ';--win-font:' + uiFontStack + ';--font-ui:' + uiFontStack + ';font-family:' + uiFontStack + '}');
    }
    if (monoFontStack) {
      css.push('body{--ccode-font-mono:' + monoFontStack + ';--mono:' + monoFontStack + ';--win-mono:' + monoFontStack + '}');
    }
    if (prefs.size || prefs.leading || uiFontStack) {
      const rules = [prefs.size && 'font-size:'+prefs.size+'px', prefs.leading && 'line-height:'+prefs.leading,
        uiFontStack && 'font-family:'+uiFontStack].filter(Boolean);
      css.push('body .msg .b,body .msg .b p,#userInput{' + rules.join('!important;') + '!important}');
    }
    if (prefs.code) css.push('body .msg pre,body .msg pre code{--chat-code-bg:'+prefs.code+';background:'+prefs.code+'!important}');
    if (prefs.terminal) css.push('#termBody,#termLog,#termPtyScreen{background:'+prefs.terminal+'!important}');
    if (prefs.radius != null) css.push('#composerMain,body .msg pre{border-radius:'+prefs.radius+'px!important}');
    if (prefs.opacity) css.push('#composerMain{background:color-mix(in srgb,var(--field) '+prefs.opacity+'%,transparent)!important}');
    const reduce = '*:not(svg),*::before,*::after{animation-duration:.01ms!important;animation-iteration-count:1!important;transition-duration:0s!important;scroll-behavior:auto!important}';
    css.push(prefs.motion ? reduce : '@media(prefers-reduced-motion:reduce){'+reduce+'}');
    style.textContent = css.join('\n');
  }
  paint();
  let refreshColors;
  let lastDark = body.classList.contains('theme-dark');
  new MutationObserver(() => {
    const dark = body.classList.contains('theme-dark');
    if (lastDark === dark) return;
    lastDark = dark;
    paint();
    refreshColors?.();
  }).observe(body,{attributes:true,attributeFilter:['class']});
  document.addEventListener('DOMContentLoaded', () => {
    const panel = document.querySelector('#settings-appearance .block-body');
    if (!panel) return;
    const searchWrap = document.createElement('div');
    searchWrap.className = 'settings-search-wrap';
    searchWrap.innerHTML = '<svg class="settings-search-ico" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>';
    const search = document.createElement('input');
    search.id = 'settingsSearch';
    search.type = 'search';
    searchWrap.append(search);
    const nav = document.querySelector('.settings-nav');
    nav.prepend(searchWrap);
    const empty = document.getElementById('settingsEmpty');
    const sections = [...nav.querySelectorAll('[data-settings-section]')];
    const keywords = {model:'模型 账号 登录 额度 api key ollama gpt codex google antigravity claude anthropic account login limits proxy 代理',
      usage:'额度 用量 统计 热力图 连续 峰值 token quota usage streak heatmap antigravity codex claude anthropic',
      appearance:'备份 恢复 快捷键 更新 代码配色 语法高亮 light dark 明暗 极简 静谧 geist 等宽 代码字体 界面风格 backup restore shortcut update 外观 主题 颜色 语言 字体 字号 密度 theme palette font codefont style language syntax',
      mcp:'插件 plugins mcp server',scan:'扫描 目标 url 步骤 代理 scan target steps proxy',windows:'桌面 系统 热键 托盘 desktop startup hotkey tray'};
    function filter() {
      const query = search.value.trim().toLowerCase();
      let first;
      for (const button of sections) {
        const section = document.getElementById(button.getAttribute('aria-controls'));
        const words = [button.textContent, keywords[button.dataset.settingsSection],
          ...Array.from(section.querySelectorAll('label,h4,h5,.set-label,.field-label,.settings-section-desc,.win-set-info,button,option'),el=>el.textContent)].join(' ').toLowerCase();
        const match = query.split(/\s+/).every(word=>words.includes(word));
        button.classList.toggle('filtered-out',!match);
        if (match && !button.hidden) first ||= button;
      }
      empty.hidden = !!first;
      if (!first) selectSettingsSection('');
      else if (query || !nav.querySelector('[aria-pressed="true"]')) first.click();
    }
    search.oninput = filter;
    function clearSearch() {
      search.value = '';
      sections.forEach(b=>b.classList.remove('filtered-out'));
      empty.hidden = true;
      if (!nav.querySelector('[aria-pressed="true"]')) selectSettingsSection('model');
    }
    window.ccodeClearSettingsSearch = clearSearch;
    empty.querySelector('button').onclick = () => { clearSearch(); search.focus(); };
    nav.addEventListener('keydown', event => {
      if (event.key === 'Escape' && search.value) {
        event.preventDefault(); clearSearch(); search.focus(); return;
      }
      const items = sections.filter(b=>!b.hidden && !b.classList.contains('filtered-out'));
      if (!items.length) return;
      if (event.target === search && event.key === 'Enter') {
        event.preventDefault(); items[0].click(); items[0].focus(); return;
      }
      if (!['ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(event.key)) return;
      if (event.target === search && event.key !== 'ArrowDown') return;
      event.preventDefault();
      const direction = ['ArrowUp','ArrowLeft'].includes(event.key) ? -1 : 1;
      const next = items[(items.indexOf(event.target)+direction+items.length)%items.length];
      next.focus(); next.click();
    });
    const box = document.createElement('div');
    box.className = 'appearance-options';
    panel.append(box);
    function save() {
      localStorage.setItem(key, JSON.stringify(prefs));
      paint();
    }
    function replace(next) {
      prefs = next;
      if (palettes[prefs.preset]) window.ccodeApplyTheme(palettes[prefs.preset][0]);
      save();
      render();
    }
    function render() {
      en = localStorage.getItem('cyberfox_lang') === 'en';
      search.placeholder = t('搜索设置','Search settings');
      search.setAttribute('aria-label',search.placeholder);
      empty.querySelector('strong').textContent = t('没有匹配的设置','No matching settings');
      empty.querySelector('button').textContent = t('清除搜索','Clear search');
      box.replaceChildren();
      let currentCard = null;
      function group(text) {
        const sec = document.createElement('section');
        sec.className = 'settings-group';
        const h = document.createElement('h5');
        h.className = 'settings-group-title';
        h.textContent = text;
        const card = document.createElement('div');
        card.className = 'settings-group-card';
        sec.append(h, card);
        box.append(sec);
        currentCard = card;
      }
      group(t('配色与字体','Colors and font'));
      function row(label, control) {
        const line = document.createElement('label');
        line.className = 'row';
        if (typeof label === 'string') {
          const text = document.createElement('span');
          text.textContent = label;
          label = text;
        }
        line.append(label, control);
        (currentCard || box).append(line);
      }
      const font = document.createElement('select');
      font.id = 'appearance-font';
      const fontLabels = [
        t('默认（Geist）','Default (Geist)'),
        'Geist',
        t('系统无衬线','System UI'),
        'Inter',
        t('衬线阅读','Serif'),
        t('等宽（Geist Mono）','Mono (Geist Mono)'),
      ];
      fonts.forEach((value,i) => font.add(new Option(fontLabels[i],value)));
      font.value = prefs.font || fonts[0];
      font.onchange = () => { prefs.font = font.value; save(); };
      row(t('界面与对话字体','Interface & chat font'),font);
      const codeFont = document.createElement('select');
      codeFont.id = 'appearance-code-font';
      const codeFontLabels = [
        t('默认（Geist Mono）','Default (Geist Mono)'),
        'Geist Mono',
        'SF Mono',
        'JetBrains Mono',
        'Cascadia Mono',
        'Fira Code',
      ];
      codeFonts.forEach((value,i) => codeFont.add(new Option(codeFontLabels[i],value)));
      codeFont.value = prefs.codeFont || codeFonts[0];
      codeFont.onchange = () => { prefs.codeFont = codeFont.value; save(); };
      row(t('代码与终端字体','Code & terminal font'),codeFont);
      if (palettes[currentPreset()]) fixed.open = true;
      syncSwatches();
      const labels = en ? ['Accent','Canvas','Code background','Terminal background','Text size','Line height','Corner radius','Composer opacity'] :
        ['强调色','工作区背景','代码背景','终端背景','对话字号','行高','圆角','输入框不透明度'];
      const computed = getComputedStyle(body);
      [...colors,...Object.keys(ranges)].forEach((name,i) => {
        if (name === 'size') group(t('排版与交互','Layout and motion'));
        const el = document.createElement('input');
        el.id = 'appearance-' + name;
        const label = document.createElement('span');
        if (ranges[name]) {
          el.type = 'range';
          const [min,max,step,initial] = ranges[name];
          Object.assign(el,{min,max,step,value:prefs[name] ?? initial});
        } else {
          el.type = 'color';
          el.value = prefs[name] || computed.getPropertyValue(i ? '--canvas' : '--link').trim();
        }
        const output = document.createElement('output');
        output.htmlFor.add(el.id);
        label.append(labels[i], output);
        const update = () => output.textContent = el.value + (['size','radius'].includes(name) ? ' px' : name === 'opacity' ? '%' : '');
        update();
        el.oninput = () => {
          prefs[name] = ranges[name] ? el.valueAsNumber : el.value;
          update();
          save();
          if (name === 'accent' || name === 'chat') syncSwatches();
        };
        row(label,el);
      });
      const motion = document.createElement('input');
      motion.type = 'checkbox';
      motion.className = 'settings-switch';
      motion.setAttribute('role', 'switch');
      motion.checked = !!prefs.motion;
      motion.onchange = () => { prefs.motion = motion.checked; save(); };
      row(t('减少动态效果','Reduce motion'),motion);
      const actions = document.createElement('div');
      actions.className = 'appearance-actions';
      (currentCard || box).append(actions);
      function action(label,fn) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn btn-s';
        button.textContent = label;
        button.onclick = fn;
        actions.append(button);
      }
      action(t('导出外观','Export style'), () => {
        const content = JSON.stringify(prefs, null, 2);
        if (typeof window.ccodeExportFile === 'function') {
          window.ccodeExportFile({ filename: 'ccode-style.json', content, mime: 'application/json;charset=utf-8' });
          return;
        }
        const a = document.createElement('a');
        a.download = 'ccode-style.json';
        a.href = URL.createObjectURL(new Blob([content],{type:'application/json'}));
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href),1000);
      });
      action(t('导入外观','Import style'), () => {
        const file = document.createElement('input');
        file.type = 'file';
        file.accept = '.json';
        file.onchange = async () => {
          try {
            if (file.files[0].size > 8192) throw Error();
            replace(validate(JSON.parse(await file.files[0].text())));
          } catch { alert(t('外观文件格式无效','Invalid style file')); }
        };
        file.click();
      });
      action(t('重置自定义外观','Reset style'), () => replace({}));
      window.ccodeDesktopOptions?.(
        {
          append(...nodes) { (currentCard || box).append(...nodes); },
        },
        group,
        row,
        value => replace(validate(value))
      );
    }
    window.ccodeRefreshAppearance = render;
    const gallery = document.getElementById('workspacePalettes');
    const fixed = gallery.querySelector('details');
    function choosePalette(name) {
      // Only replace workspace colors. Code, terminal and typography are independent.
      const {preset,accent,chat,...rest} = prefs;
      replace(name ? {...rest,preset:name} : rest);
    }
    gallery.querySelector('#resetPalette').onclick = () => choosePalette(null);
    const defaultBundleBtn = gallery.querySelector('#applyLightDarkPreset');
    if (defaultBundleBtn) {
      defaultBundleBtn.onclick = () => {
        const dark = body.classList.contains('theme-dark');
        const {accent,chat,...rest} = prefs;
        window.ccodeApplyChromeStyle?.('quiet');
        window.ccodeApplyCodeTheme?.(dark ? 'dark' : 'light');
        replace({...rest, preset:'Light / Dark', font:'geist', codeFont:'geist-mono'});
      };
    }
    function addSamples(id, names) {
      const grid = document.getElementById(id);
      for (const name of names) {
        const card = document.createElement('button');
        card.type = 'button';
        card.className = 'ct-card';
        card.dataset.palette = name;
        card.innerHTML = '<span class="palette-window" aria-hidden="true">' +
          '<span class="palette-rail"></span><span class="palette-page">Aa</span>' +
          '<span class="palette-input"></span></span><span class="ct-name"></span>';
        card.onclick = () => choosePalette(name);
        grid.append(card);
      }
    }
    addSamples('adaptivePalettes', Object.keys(adaptive));
    addSamples('lightPalettes', Object.keys(palettes).filter(name => palettes[name][0] === 'light'));
    addSamples('darkPalettes', Object.keys(palettes).filter(name => palettes[name][0] === 'dark'));
    function syncSwatches() {
      const dark = body.classList.contains('theme-dark');
      const active = currentPreset();
      const label = name => en ? name : adaptiveNames[name] || name;
      gallery.querySelector('#paletteValue').textContent = prefs.chat || prefs.accent
        ? t('自定义','Custom') : active ? label(active) : t('默认','Default');
      for (const button of gallery.querySelectorAll('[data-palette]')) {
        const name = button.dataset.palette;
        const preview = button.querySelector('.palette-window');
        for (const [token,value] of Object.entries(resolvePalette(name,dark))) {
          preview.style.setProperty('--' + token, value);
        }
        button.querySelector('.ct-name').textContent = label(name);
        button.setAttribute('aria-pressed',String(name === active && !prefs.accent && !prefs.chat));
      }
    }
    refreshColors = () => {
      syncSwatches();
      for (const [i,name] of colors.entries()) {
        if (prefs[name]) continue;
        const el = document.getElementById('appearance-'+name);
        const value = getComputedStyle(body).getPropertyValue(i ? '--canvas' : '--link').trim();
        if (el && /^#[a-f0-9]{6}$/i.test(value)) {
          el.value = value;
          el.closest('label').querySelector('output').textContent = el.value;
        }
      }
    };
    render();
  });
})();
