/* Scheme 7: one set of controls, independent workspace and settings layouts. */
(() => {
  'use strict';
  const body = document.body;
  const byId = id => document.getElementById(id);
  const read = key => { try { return localStorage.getItem('ccode_' + key); } catch { return null; } };
  const labels = {
    ui_skin: ['界面风格','Interface style', {
      hybrid:['旗舰融合','Hybrid'], elements:['工程工作台','Elements'],
      editorial:['温暖人文','Editorial'], precision:['精密键盘流','Precision'], classic:['经典','Classic']
    }],
    settings_layout: ['设置布局','Settings layout', {
      split:['双栏分组','Split'], sheet:['单栏聚焦','Sheet'], inspector:['紧凑索引','Inspector']
    }],
    topbar_tools: ['会话工具','Chat toolbar', {expanded:['展开','Expanded'], compact:['收纳','Compact']}],
    tool_view: ['工具详情','Tool details', {split:['参数与结果','Split'], compact:['紧凑','Compact']}],
    prompt_suggestions: ['快捷建议','Suggestions', {1:['开启','On'], 0:['关闭','Off']}]
  };
  const prefs = {};
  const english = () => document.documentElement.lang?.startsWith('en') || (typeof lang !== 'undefined' && lang === 'en');
  const tr = pair => pair[english() ? 1 : 0];
  function set(key,value,persist = true) {
    const choices = labels[key][2];
    if (!Object.hasOwn(choices,value)) value = key === 'prompt_suggestions' ? '1' : Object.keys(choices)[0];
    prefs[key] = value;
    body.setAttribute('data-' + key.replaceAll('_','-'), value);
    if (persist) {
      try { localStorage.setItem('ccode_' + key,value); } catch {}
      if (key === 'ui_skin') window.ccodeApplyChromeStyle(value === 'classic' ? 'classic' : 'quiet');
      sync();
    }
  }
  for (const key of Object.keys(labels)) {
    const legacy = key === 'ui_skin' && read('chrome_style') === 'classic' ? 'classic' : null;
    set(key, read(key) || legacy, false);
  }
  if ((prefs.ui_skin === 'classic') !== (body.dataset.chromeStyle === 'classic'))
    window.ccodeApplyChromeStyle(prefs.ui_skin === 'classic' ? 'classic' : 'quiet');
  window.ccodeSyncLegacyStyle = style => {
    if ((style === 'classic') !== (prefs.ui_skin === 'classic')) set('ui_skin',style === 'classic' ? 'classic' : 'hybrid');
  };
  if (!read('ui_skin')) {
    try { localStorage.setItem('ccode_ui_skin',prefs.ui_skin); } catch {}
  }
  function button(label) {
    const el = document.createElement('button');
    el.type = 'button';
    el.textContent = label;
    return el;
  }
  function mountChoices() {
    const host = byId('schemePreferences');
    for (const [key,def] of Object.entries(labels)) {
      const row = document.createElement('div');
      row.className = 's7-pref';
      const title = document.createElement('h5');
      title.className = 'settings-group-title';
      title.id = 'pref-' + key;
      const group = document.createElement('div');
      group.setAttribute('role','group');
      group.setAttribute('aria-labelledby',title.id);
      group.dataset.pref = key;
      for (const value of Object.keys(def[2])) {
        const el = button('');
        el.dataset.choice = value;
        el.addEventListener('click',() => set(key,value));
        group.append(el);
      }
      row.append(title,group);
      host.append(row);
    }
  }
  function sync() {
    if (!byId('pref-ui_skin')) return;
    for (const [key,def] of Object.entries(labels)) {
      byId('pref-' + key).textContent = tr(def);
      for (const el of document.querySelectorAll('[data-pref="'+key+'"] button')) {
        el.textContent = tr(def[2][el.dataset.choice]);
        el.setAttribute('aria-pressed',String(prefs[key] === el.dataset.choice));
      }
    }
    const shortcuts = window.CCodeShortcuts;
    if (shortcuts) {
      byId('wsCodeBtn').dataset.shortcut = shortcuts.toggleCode;
      const keys = byId('precisionKeys');
      keys.replaceChildren();
      for (const [index,pair] of [['自动','Agent'],['规划','Plan'],['问答','Ask']].entries()) {
        const el = button(tr(pair) + ' ' + shortcuts.mod + (index + 1));
        el.onclick = () => window.ccodeSetChatMode?.(['agent','plan','ask'][index]);
        keys.append(el);
      }
      const term = button(tr(['终端','Terminal']) + ' ' + shortcuts.toggleTerminal);
      term.onclick = () => window.toggleTerminal?.();
      keys.append(term);
    }
    byId('sessionMore').title = tr(['更多会话工具','More chat tools']);
    byId('sessionMore').setAttribute('aria-label',byId('sessionMore').title);
    if (prefs.topbar_tools !== 'compact') closeTools();
    updatePrompts();
  }
  window.ccodeRefreshScheme = sync;
  function closeTools() {
    byId('sessionOverflow').hidden = true;
    byId('sessionMore').setAttribute('aria-expanded','false');
  }
  function mountToolbar() {
    const toggle = byId('sessionMore'), menu = byId('sessionOverflow');
    toggle.onclick = () => {
      if (!menu.hidden) return closeTools();
      menu.replaceChildren();
      for (const id of ['wsFindBtn','wsCompactBtn','wsExportBtn','wsShortcutsBtn']) {
        const real = byId(id);
        if (real.hidden) continue;
        const el = button(real.textContent.trim() || real.title);
        el.disabled = real.disabled;
        el.onclick = () => { closeTools(); toggle.focus(); real.click(); };
        menu.append(el);
      }
      const rect = toggle.getBoundingClientRect();
      menu.style.top = rect.bottom + 5 + 'px';
      menu.style.right = Math.max(8,innerWidth - rect.right) + 'px';
      menu.hidden = false;
      toggle.setAttribute('aria-expanded','true');
      menu.querySelector('button:not(:disabled)')?.focus();
    };
    document.addEventListener('click',e => {
      if (!menu.hidden && !toggle.contains(e.target) && !menu.contains(e.target)) closeTools();
    });
    window.addEventListener('resize',closeTools);
    document.addEventListener('keydown',e => {
      if (e.isComposing || e.defaultPrevented) return;
      if (prefs.ui_skin === 'precision' && (e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey &&
          /^[1-3]$/.test(e.key) && byId('precisionKeys').getClientRects().length &&
          !document.querySelector('#settingsPanel.open,dialog[open],#cmdkOverlay:not([hidden])') &&
          !e.target.closest('input,textarea:not(#userInput),[contenteditable]')) {
        e.preventDefault(); byId('precisionKeys').children[Number(e.key)-1].click(); return;
      }
      if (!menu.hidden && e.key === 'Escape') {
        e.preventDefault(); e.stopPropagation(); closeTools(); toggle.focus();
      } else if (byId('settingsPanel').classList.contains('open') && /^[1-6]$/.test(e.key)
        && !e.metaKey && !e.ctrlKey && !e.altKey && !e.target.closest('input,textarea,select,[contenteditable]')) {
        const el = document.querySelectorAll('.settings-nav [data-settings-section]')[Number(e.key)-1];
        if (el?.getClientRects().length) { e.preventDefault(); el.click(); el.focus(); }
      }
    },true);
  }
  let ghOnline = null;
  window.ccodeSetGitHubStatus = gh => {
    ghOnline = gh ? Boolean(gh.authenticated && gh.mcp_connected) : null;
    updatePrompts();
  };
  function updatePrompts() {
    const host = byId('promptSuggestions');
    if (!host) return;
    const project = window.ccodeFolderPath?.() || '';
    const home = document.querySelector('#chatMessages .home-title');
    if (home) {
      let info = home.parentNode.querySelector('.s7-workspace');
      if (!info) {
        info = document.createElement('div');
        info.className = 's7-workspace'; home.after(info);
      }
      const status = ghOnline === null ? tr(['状态未知','Unknown']) : ghOnline ? tr(['在线','Connected']) : tr(['未连接','Disconnected']);
      info.textContent = (project || tr(['未选择工作区','No workspace'])) + '  ·  GitHub MCP ' + status;
    }
    const last = byId('chatMessages')?.lastElementChild;
    const reply = last?.matches('.msg.a') && last.querySelector('.msg-tools') ||
      last?.querySelector('.harness-answer:not([hidden]) .msg-tools');
    const busy = typeof chatRequestActive !== 'undefined' && chatRequestActive;
    const entries = [];
    if (!busy && prefs.prompt_suggestions === '1') {
      if (reply) entries.push(['总结要点','Summarize'],['如何验证？','How do I verify this?'],['下一步建议','Suggest next steps']);
      else {
        if (ghOnline) entries.push(['排查 CI 失败','Diagnose CI failures'],['审阅 PR','Review a PR']);
        if (project) entries.push(['解释当前文件','Explain the current file'],['运行测试','Run tests']);
        if (!entries.length && home) entries.push(['制定计划','Make a plan'],['解释代码','Explain code'],['分析报错','Analyze an error']);
      }
    }
    host.hidden = !entries.length;
    host.replaceChildren();
    for (const pair of entries) {
      const el = button(tr(pair));
      el.onclick = () => {
        const input = byId('userInput');
        input.value += (input.value ? '\n' : '') + tr(pair);
        input.dispatchEvent(new Event('input',{bubbles:true}));
        input.focus();
      };
      host.append(el);
    }
  }
  window.ccodeUpdatePrompts = updatePrompts;
  document.addEventListener('DOMContentLoaded',() => {
    mountChoices(); mountToolbar(); sync();
    // Observe turns only, never individual streaming text mutations.
    new MutationObserver(updatePrompts).observe(byId('chatMessages'),{childList:true});
    document.querySelectorAll('.settings-nav [data-settings-section]').forEach((el,i) => {
      el.dataset.jump = String(i+1);
    });
  });
})();

// Render only display-safe fields from tool events. Never dump a raw MCP payload.
window.ccodeStepDetails = (item,step,isShell,command,pre) => {
  const box = command.parentElement;
  const args = step.args && typeof step.args === 'object' ? step.args : {};
  const fields = [];
  for (const key of ['command','path','query','url','start_line','end_line']) {
    const value = step[key] ?? args[key];
    if (typeof value !== 'string' && typeof value !== 'number') continue;
    if (value !== '') fields.push((key === 'command' && isShell ? '$ ' : key + ': ') + value);
  }
  if (Array.isArray(step.args) && step.args.every(arg => typeof arg === 'string')) {
    fields.push('args: ' + JSON.stringify(step.args));
  }
  let params = box.querySelector('.s7-parameters');
  if (!params) {
    params = document.createElement('div');
    params.className = 'hs-command s7-parameters';
    command.after(params);
    command.classList.add('s7-legacy');
  }
  params.hidden = !fields.length;
  params.textContent = fields.join('\n')
    .replace(/((?:bearer\s+|--?(?:password|token|api-key)(?:=|\s+)|(?:token|secret|password|api_key)=))[^\s&]+/gi,'$1•••')
    .replace(/("(?:--(?:token|api-key|password))",")[^"]+/gi,'$1•••');
  box.classList.toggle('has-pair',!params.hidden && !pre.hidden);
  params.dataset.caption = lang === 'zh' ? '参数' : 'PARAMETERS';
  pre.dataset.caption = lang === 'zh' ? '结果' : 'RESULT';
  if (step.duration_ms != null) {
    item.style.setProperty('--s7-time',Math.min(100,Math.sqrt(Math.max(0,Number(step.duration_ms)))) + '%');
  }
};

window.ccodePlanProgress = (activity,steps) => {
  let progress = activity.querySelector('.s7-progress');
  if (steps.length < 2) { progress?.remove(); return; }
  if (!progress) {
    progress = document.createElement('span');
    progress.className = 's7-progress';
    activity.querySelector('.ha-meta').after(progress);
  }
  const completed = steps.filter(s => s.status === 'completed' && s.ok !== false).length;
  progress.textContent = completed + ' / ' + steps.length + (lang === 'zh' ? ' 已完成' : ' Completed');
};

window.ccodeTurnSources = (answer,steps) => {
  const sources = new Map();
  function add(raw) {
    if (!raw || sources.size >= 100) return;
    const source = typeof raw === 'string' ? {url:raw} : raw;
    const href = source.url || source.uri;
    if (typeof href === 'string' && href) {
      let url;
      try { url = new URL(href); } catch { return; }
      if (!['http:','https:'].includes(url.protocol) || url.username || url.password) return;
      if (Array.from(url.searchParams.keys()).some(k => /token|secret|signature|api.key|password/i.test(k))) return;
      const link = document.createElement('a');
      link.href = url.href; link.target = '_blank'; link.rel = 'noopener noreferrer';
      link.textContent = source.title || url.hostname + (url.pathname.match(/\/pull\/\d+/)?.[0] || '');
      link.title = url.href;
      sources.set(url.href,link);
    } else if (typeof source.path === 'string' && source.path && !source.path.includes('\0')) {
      const file = source.path;
      const startLine = parseInt(source.start_line || source.startLine || source.line,10) || null;
      const endLine = parseInt(source.end_line || source.endLine,10) || null;
      const link = document.createElement('button');
      link.type = 'button';
      link.textContent = file.split(/[\\/]/).pop() + (startLine ? ':' + startLine : '');
      link.title = file;
      link.onclick = () => window.ccodeOpenFile?.(file,{startLine,endLine});
      sources.set('file:' + file + ':' + startLine,link);
    }
  }
  for (const step of steps) {
    if (step.status !== 'completed' || step.ok === false) continue;
    if (step.url || step.uri) add(step);
    if (/file_(read|write|patch|outline)|office_|read_attachment/.test(step.tool)) {
      const meta = typeof extractStepMeta === 'function' ? extractStepMeta(step) : {};
      const path = step.path || step.args?.path || (meta.path !== step.summary && meta.path);
      if (path) add({path,startLine:step.start_line || step.line || meta.startLine,endLine:step.end_line || meta.endLine});
    }
    if (/^(mcp__|web_search|search_web)/.test(step.tool) && typeof step.output === 'string') {
      try {
        const result = JSON.parse(step.output);
        for (const list of [result?.results,result?.resources,result?.sources]) if (Array.isArray(list)) list.forEach(add);
        if (result?.html_url) add(result.html_url);
      } catch { /* Plain text is not a trusted source record. */ }
    }
    for (const list of [step.sources,step.results,step.resources]) if (Array.isArray(list)) list.forEach(add);
  }
  const old = answer.previousElementSibling;
  if (old?.classList.contains('s7-sources')) old.remove();
  if (!sources.size) return;
  const bar = document.createElement('nav');
  bar.className = 's7-sources';
  bar.textContent = lang === 'zh' ? '引用 ' + sources.size + ' 个来源' : 'Used ' + sources.size + (sources.size === 1 ? ' source' : ' sources');
  bar.setAttribute('aria-label',bar.textContent);
  bar.append(...sources.values());
  answer.before(bar);
};
