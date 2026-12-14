// Shared by the browser, WKWebView and WebView2. Keep the native light/dark
// preference authoritative when switching modes outside this panel.
(() => {
  const key = 'ccode_appearance_v1';
  const palettes = {
    // Mode, canvas, accent, sidebar, controls, foreground, secondary.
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
  const fonts = ['inherit', 'system-ui', 'serif', 'monospace'];
  const ranges = { size: [12,24,1,15], leading: [1.2,2.2,0.1,1.6], radius: [0,30,1,16], opacity: [70,100,1,100] };
  const colors = ['accent','chat','code','terminal'];
  let en = localStorage.getItem('cyberfox_lang') === 'en';
  const t = (zh, english) => en ? english : zh;
  function validate(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw Error();
    for (const [name,v] of Object.entries(value)) {
      if (colors.includes(name) && typeof v === 'string' && /^#[0-9a-f]{6}$/i.test(v)) continue;
      if (name === 'preset' && Object.hasOwn(palettes,v) && typeof v === 'string') continue;
      if (name === 'font' && fonts.includes(v)) continue;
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
  function paint() {
    const dark = body.classList.contains('theme-dark');
    const [mode,base,link,chrome,field,foreground,muted] = palettes[prefs.preset] || [];
    const surface = mode === (dark ? 'dark' : 'light') ? base : null;
    const accent = prefs.accent || (surface && link);
    const ink = dark ? '#ffffff' : '#101827';
    const vars = {};
    if (surface) {
      vars.canvas = surface;
      vars.chrome = chrome || 'color-mix(in srgb,' + surface + ' 95%,' + ink + ')';
      vars.field = field || 'color-mix(in srgb,' + surface + ' 90%,' + ink + ')';
      vars.ink = foreground || ink;
      if (muted) vars.secondary = muted;
      if (prefs.preset === 'High Contrast') vars.secondary = ink;
    }
    if (accent) {
      vars.link = accent;
      vars.action = 'color-mix(in srgb,' + accent + ' 62%, black)';
    }
    if (prefs.chat) vars.canvas = prefs.chat;
    for (const name of ['canvas','chrome','field','ink','secondary','link','action']) {
      body.style.setProperty('--' + name, vars[name] || '');
    }
    if (window.ccodeNative) {
      body.dataset.customStyle = JSON.stringify(prefs);
      body.dataset.customCanvas = vars.canvas || '';
    }
    const css = [];
    if (prefs.size || prefs.leading || prefs.font) {
      const rules = [prefs.size && 'font-size:'+prefs.size+'px', prefs.leading && 'line-height:'+prefs.leading,
        prefs.font && 'font-family:'+prefs.font].filter(Boolean);
      css.push('body .msg .b,body .msg .b p,#userInput{' + rules.join('!important;') + '!important}');
    }
    if (prefs.code) css.push('body .msg pre,body .msg pre code{background:'+prefs.code+'!important}');
    if (prefs.terminal) css.push('#termBody,#termLog,#termPtyScreen{background:'+prefs.terminal+'!important}');
    if (prefs.radius != null) css.push('#composerMain,body .msg pre{border-radius:'+prefs.radius+'px!important}');
    if (prefs.opacity) css.push('#composerMain{background:color-mix(in srgb,var(--field) '+prefs.opacity+'%,transparent)!important}');
    const reduce = '*:not(svg),*::before,*::after{animation-duration:.01ms!important;animation-iteration-count:1!important;transition-duration:0s!important;scroll-behavior:auto!important}';
    css.push(prefs.motion ? reduce : '@media(prefers-reduced-motion:reduce){'+reduce+'}');
    style.textContent = css.join('\n');
  }
  paint();
  let lastDark = body.classList.contains('theme-dark');
  new MutationObserver(() => {
    const dark = body.classList.contains('theme-dark');
    if (lastDark === dark) return;
    lastDark = dark;
    paint();
  }).observe(body,{attributes:true,attributeFilter:['class']});
  document.addEventListener('DOMContentLoaded', () => {
    const panel = document.querySelector('#settings-appearance .block-body');
    if (!panel) return;
    const search = document.createElement('input');
    search.id = 'settingsSearch';
    search.type = 'search';
    const nav = document.querySelector('.settings-nav');
    nav.prepend(search);
    const empty = document.getElementById('settingsEmpty');
    const sections = [...nav.querySelectorAll('[data-settings-section]')];
    const keywords = {model:'模型 账号 登录 额度 api key ollama gpt codex google antigravity claude anthropic account login limits',
      usage:'额度 用量 统计 热力图 连续 峰值 token quota usage streak heatmap antigravity codex claude anthropic',
      appearance:'备份 恢复 快捷键 更新 代码配色 语法高亮 backup restore shortcut update 外观 主题 颜色 语言 字体 字号 密度 theme palette font language syntax',
      mcp:'插件 plugins mcp',windows:'桌面 系统 热键 desktop startup hotkey'};
    function filter() {
      const query = search.value.trim().toLowerCase();
      let first;
      for (const button of sections) {
        const section = document.getElementById(button.getAttribute('aria-controls'));
        const words = [button.textContent, keywords[button.dataset.settingsSection],
          ...Array.from(section.querySelectorAll('label,h4,.set-label,.win-set-info,button,option'),el=>el.textContent)].join(' ').toLowerCase();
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
      if (prefs.preset) window.ccodeApplyTheme(palettes[prefs.preset][0]);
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
      function group(text) {
        const h = document.createElement('h5');
        h.textContent = text;
        box.append(h);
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
        box.append(line);
      }
      function select(name,label,choices,labels) {
        const el = document.createElement('select');
        choices.forEach((v,i) => el.add(new Option(labels?.[i] || v,v)));
        el.id = 'appearance-' + name;
        el.value = prefs[name] || choices[0];
        el.onchange = () => {
          if (name === 'preset') {
            const {preset,accent,chat,code,terminal,...rest} = prefs;
            replace(el.value ? {...rest,preset:el.value} : rest);
          } else { prefs.font = el.value; save(); }
        };
        row(label,el);
      }
      select('preset',t('配色方案','Palette'),['',...Object.keys(palettes)],[t('默认','Default')]);
      const samples = document.createElement('div');
      samples.className = 'palette-samples';
      samples.setAttribute('role','group');
      samples.setAttribute('aria-label',t('快速切换配色','Quick palettes'));
      for (const [name,[mode,canvas,accent,chrome,,ink]] of Object.entries(palettes)) {
        if (!chrome) continue;
        const sample = document.createElement('button');
        sample.type = 'button';
        sample.dataset.palette = name;
        sample.style.setProperty('--swatch',canvas);
        sample.style.setProperty('--swatch-side',chrome);
        sample.style.setProperty('--swatch-text',ink);
        sample.style.setProperty('--swatch-accent',accent);
        sample.textContent = name;
        sample.onclick = () => {
          const menu = document.getElementById('appearance-preset');
          menu.value = name;
          menu.dispatchEvent(new Event('change',{bubbles:true}));
          box.querySelector('.palette-samples [aria-pressed=true]')?.focus({preventScroll:true});
        };
        samples.append(sample);
      }
      box.append(samples);
      syncSwatches();
      select('font',t('对话字体','Font'),fonts,[t('默认','Default'),t('系统','System'),t('衬线','Serif'),t('等宽','Mono')]);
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
        };
        row(label,el);
      });
      const motion = document.createElement('input');
      motion.type = 'checkbox';
      motion.checked = !!prefs.motion;
      motion.onchange = () => { prefs.motion = motion.checked; save(); };
      row(t('减少动态效果','Reduce motion'),motion);
      const actions = document.createElement('div');
      actions.className = 'appearance-actions';
      box.append(actions);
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
      window.ccodeDesktopOptions?.(box,group,row,value=>replace(validate(value)));
    }
    window.ccodeRefreshAppearance = render;
    function syncSwatches() {
      const mode = body.classList.contains('theme-dark') ? 'dark' : 'light';
      for (const button of box.querySelectorAll('[data-palette]')) {
        const name = button.dataset.palette;
        button.setAttribute('aria-pressed',String(name === prefs.preset && palettes[name][0] === mode));
      }
    }
    new MutationObserver(() => {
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
    }).observe(body,{attributes:true,attributeFilter:['data-theme','class']});
    render();
  });
})();
