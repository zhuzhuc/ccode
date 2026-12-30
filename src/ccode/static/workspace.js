/* Workspace UI: real MCP plugins + persisted, per-run Skills and plugin selection.
   Kept separate from scan/chat rendering so existing workflows remain intact. */
(() => {
  'use strict';
  const text = (zh, en) => lang === 'zh' ? zh : en;
  const icons = {
    branch: '<circle cx="6" cy="5" r="2.5"/><circle cx="6" cy="19" r="2.5"/><circle cx="18" cy="6" r="2.5"/><path d="M6 8v8m12-7c0 6-12 2-12 7"/>',
    database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14a8 3 0 0 0 16 0V5M4 12a8 3 0 0 0 16 0"/>',
    layers: '<path d="m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5"/>',
    puzzle: '<path d="M9 3H4v6a3 3 0 1 1 0 6v5h6a3 3 0 1 1 6 0h4v-6a3 3 0 1 0 0-6V3h-5a3 3 0 1 0-6 0Z"/>',
    sparkles: '<path d="m12 3 2.6 6.4L21 12l-6.4 2.6L12 21l-2.6-6.4L3 12l6.4-2.6L12 3Z"/><path d="m20 2 .6 1.4L22 4l-1.4.6L20 6l-.6-1.4L18 4l1.4-.6L20 2Z"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    folder: '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
    file: '<path d="M6 3h8l4 4v14H6ZM14 3v5h4M9 13h6m-6 4h6"/>',
    search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    arrow: '<path d="m9 5 7 7-7 7"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    close: '<path d="m6 6 12 12M6 18 18 6"/>',
    settings: '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2" fill="currentColor"/><circle cx="16" cy="12" r="2" fill="currentColor"/><circle cx="10" cy="18" r="2" fill="currentColor"/>',
    model: '<rect x="6" y="6" width="12" height="12" rx="3"/><path d="M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3"/><rect x="10" y="10" width="4" height="4" rx="1"/>',
    display: '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/>',
    target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    moon: '<path d="M20.8 15a9 9 0 0 1-11.9-11.8A9.1 9.1 0 1 0 20.8 15Z"/>',
    upload: '<path d="M12 16V3m-5 5 5-5 5 5M4 16v5h16v-5"/>',
    terminal: '<path d="m5 6 6 6-6 6m9 0h6"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a18 18 0 0 1 0 18 18 18 0 0 1 0-18Z"/>',
  };
  const icon = name => `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name] || icons.puzzle}</svg>`;
  const state = {view: 'chat', query: '', filter: 'all', plugins: [], skills: [], loaded: false, error: '', busy: new Set(), selected: []};
  try {
    const saved = JSON.parse(localStorage.getItem('ccode.selectedPlugins') || '[]');
    if (Array.isArray(saved) && saved.every(name => typeof name === 'string')) state.selected = [...new Set(saved)];
  } catch (_) { /* Corrupt preferences are safely ignored. */ }
  let dialogCancel = null;
  let dialogBusy = false;
  let returnFocus = null;
  let pageRequest = 0;
  const dialog = () => $('workspaceDialog');
  const selectedSkill = () => $('playbookSelect')?.value || '';
  const savePlugins = () => {
    localStorage.setItem('ccode.selectedPlugins', JSON.stringify(state.selected));
    updateSelection();
  };

  async function api(path, options = {}) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 55000);
    try {
      const response = await fetch(path, {...options, signal: controller.signal,
        headers: {'Content-Type': 'application/json', ...options.headers}});
      let data;
      try { data = await response.json(); } catch (_) { throw new Error(text('服务返回了无效响应', 'The server returned an invalid response')); }
      if (!response.ok) {
        const detail = Array.isArray(data.detail) ? data.detail.map(item => `${item.loc?.slice(1).join('.') || ''}: ${item.msg}`).join('; ') : data.detail;
        throw new Error(detail || `HTTP ${response.status}`);
      }
      return data;
    } catch (error) {
      if (error.name === 'AbortError') throw new Error(text('连接超时，请重试或检查插件配置。', 'Connection timed out. Retry or check the plugin configuration.'));
      if (error instanceof TypeError) throw new Error(text('无法连接本地服务，请确认服务仍在运行。', 'Cannot reach the local server. Check that it is running.'));
      throw error;
    } finally { clearTimeout(timer); }
  }

  function fillIcons(root = document) {
    root.querySelectorAll('[data-workspace-icon]').forEach(el => { el.innerHTML = icon(el.dataset.workspaceIcon); });
  }

  function updateSelection() {
    const skill = SKILL_META[selectedSkill()];
    $('composerSkillLabel').textContent = skill?.name || text('自动 · AI 自主规划', 'Auto · AI planning');
    $('composerSkill').classList.toggle('has-selection', !!skill);
    const clear = $('clearComposerSkill');
    clear.hidden = !skill;
    clear.title = text('取消 Skill 并恢复自动规划', 'Clear Skill and return to AI planning');
    clear.setAttribute('aria-label', clear.title);
    $('composerSkill').title = skill?.description || text('选择本次扫描使用的 Skill', 'Choose a Skill for your next scan');
    $('composerPluginLabel').textContent = text('插件', 'Plugins') + (state.selected.length ? ` · ${state.selected.length}` : '');
    $('composerPlugins').classList.toggle('has-selection', state.selected.length > 0);
    $('composerPlugins').title = state.selected.join(', ') || text('未选择外部插件', 'No external plugins selected');
    if (state.view === 'skills') renderResults();
  }

  function updateTitle() {
    const thread = currentThreadKey && (threadTitles ?? indexThreadTitles(readThreads())).find(item => item.id === currentThreadKey);
    $('workspaceThreadTitle').textContent = thread?.title || text('新对话', 'New conversation');
  }

  function show(view = 'chat') {
    if (!['chat', 'plugins', 'skills', 'board'].includes(view)) return;
    state.view = view;
    state.query = '';
    state.filter = 'all';
    document.body.dataset.workspaceView = view;
    $('extensionView').hidden = !['plugins', 'skills'].includes(view);
    if ($('agentBoardView')) $('agentBoardView').hidden = view !== 'board';
    // The extension/board page replaces the chat column entirely — hiding only the
    // view itself would stack the page on top of the transcript + composer.
    const wantTrace = view === 'chat' && document.body.dataset.chatSubview === 'trace';
    $('chatScroll').hidden = view !== 'chat' || wantTrace;
    if ($('traceView')) $('traceView').hidden = !wantTrace;
    $('inputArea').hidden = view !== 'chat';
    document.querySelectorAll('[data-workspace-view]').forEach(button => {
      const active = view === button.dataset.workspaceView;
      button.classList.toggle('is-current', active);
      if (button.closest('.workspace-nav, .icon-rail')) active ? button.setAttribute('aria-current', 'page') : button.removeAttribute('aria-current');
    });
    $('irHome').classList.toggle('on', view === 'chat');
    closeSettings();
    closeSidebar();
    window.ccodeAgentBoard?.setActive(view === 'board');
    if (view === 'plugins' || view === 'skills') {
      renderPage();
      refresh();
    } else if (view === 'chat') {
      updateTitle();
      requestAnimationFrame(() => { positionChatRail(); $('userInput').focus(); });
    }
  }

  async function refresh() {
    const request = ++pageRequest;
    try {
      const [plugins, skills] = await Promise.all([api('/api/mcp/servers'), api('/api/skills')]);
      if (request !== pageRequest) return;
      state.plugins = plugins.servers || [];
      state.skills = skills.skills || [];
      state.loaded = true;
      state.error = '';
      SKILLS_LIST = state.skills;
      renderSkillPicker();
      renderMcpServers(state.plugins);
      await loadMcpTools();
      buildToolList('toolListRight');
      updateSelection();
      renderResults();
      if (dialog().open && dialog().dataset.kind === 'pluginPicker') renderPluginPickerList();
    } catch (error) {
      if (request !== pageRequest) return;
      state.error = error.message;
      renderResults();
      throwIfDialogError(error);
    }
  }

  function throwIfDialogError(error) {
    const el = $('workspaceDialogError');
    if (dialog().open && el) { el.textContent = error.message; el.hidden = false; }
  }

  function renderPage() {
    const plugins = state.view === 'plugins';
    const title = plugins ? text('插件', 'Plugins') : 'Skills';
    $('extensionView').innerHTML = `
      <div class="extension-page">
        <header class="extension-header">
          <div class="extension-identity">
            <span class="extension-symbol" aria-hidden="true">${icon(plugins ? 'puzzle' : 'sparkles')}</span>
            <div><h1>${title}</h1><p>${plugins
              ? text('管理 MCP 连接，在对话中选择要用的工具。', 'Manage MCP connections and choose tools for each chat.')
              : text('查看执行步骤，选择或创建可复用的工作流程。', 'Inspect the steps, choose a workflow or create your own.')}</p></div>
          </div>
          <div class="extension-header-actions">${plugins ? `<button class="wx-button primary" data-w-action="addPlugin">${icon('plus')}${text('添加插件', 'Add plugin')}</button>` : `<button class="wx-button" data-w-action="importSkills">${icon('upload')}${text('导入', 'Import')}</button><button class="wx-button primary" data-w-action="newSkill">${icon('plus')}${text('新建 Skill', 'New Skill')}</button>`}</div>
        </header>
        <div class="extension-toolbar"><div class="extension-tabs" role="group" aria-label="${text('筛选', 'Filter')}">
          <button type="button" class="is-active" aria-pressed="true" data-w-filter="all">${text('全部', 'All')}</button>
          <button type="button" aria-pressed="false" data-w-filter="${plugins ? 'enabled' : 'builtin'}">${plugins ? text('已启用', 'Enabled') : text('内置', 'Built-in')}</button>
          <button type="button" aria-pressed="false" data-w-filter="${plugins ? 'selected' : 'user'}">${plugins ? text('已选择', 'Selected') : text('自定义', 'Custom')}</button>
        </div><label class="extension-search">${icon('search')}<input id="extensionSearch" type="search" placeholder="${plugins ? text('搜索插件…', 'Search plugins…') : text('搜索 Skills…', 'Search Skills…')}" aria-label="${text('搜索扩展', 'Search extensions')}"></label></div>
        <div id="extensionResults" aria-live="polite"></div>
        <p class="extension-hint">${plugins
          ? text('内置办公工具可直接使用。添加外部插件前，请确认服务来源可信。', 'Office tools are built in. Check that you trust a service before adding it.')
          : text('处理 Word、Excel、PPT 或 PDF 时，会自动启用内置办公技能。', 'Office skills activate automatically for Word, Excel, PPT and PDF tasks.')}</p>
        <footer class="extension-page-footer"><span class="local-dot"></span>${text('配置保存在本机', 'Configuration stays on this device')}<span>·</span>${plugins ? 'Model Context Protocol' : text('仅用于已获授权的目标', 'For authorized targets only')}<button class="wx-text-button" data-w-action="refresh">${text('刷新', 'Refresh')}</button></footer>
      </div>`;
    renderResults();
  }

  const PLUGIN_PRESETS = [
    { name: 'filesystem', mark: 'folder', tagEn: 'Files', title: 'Filesystem', desc: { zh: '安全读写指定目录中的本地文件', en: 'Read and write files in allowed directories' }, transport: 'stdio', command: 'npx', args: ['-y', '@modelcontextprotocol/server-filesystem', '.'], tag: '文件' },
    { name: 'fetch', mark: 'globe', tagEn: 'Web', title: 'Web Fetch', desc: { zh: '抓取网页并转换为干净的 Markdown', en: 'Fetch web pages and convert to Markdown' }, transport: 'stdio', command: 'uvx', args: ['mcp-server-fetch'], tag: '网络' },
    { name: 'github', mark: 'branch', tagEn: 'Code', title: 'GitHub', desc: { zh: '检索仓库、Issue、PR 与代码变更', en: 'Search repos, issues, PRs and code' }, transport: 'stdio', command: 'npx', args: ['-y', '@modelcontextprotocol/server-github'], tag: '开发' },
    { name: 'memory', mark: 'layers', tagEn: 'Memory', title: 'Knowledge Memory', desc: { zh: '跨会话持久化实体知识图谱记忆', en: 'Persistent knowledge-graph memory across sessions' }, transport: 'stdio', command: 'npx', args: ['-y', '@modelcontextprotocol/server-memory'], tag: '记忆' },
    { name: 'sqlite', mark: 'database', tagEn: 'Data', title: 'SQLite', desc: { zh: '查询并分析本地 SQLite 数据库', en: 'Query and inspect local SQLite databases' }, transport: 'stdio', command: 'uvx', args: ['mcp-server-sqlite', '--db-path', './data.db'], tag: '数据' },
    { name: 'local-http', mark: 'terminal', tagEn: 'HTTP', title: 'Custom HTTP MCP', desc: { zh: '连接本地或远程 HTTP/SSE MCP 服务', en: 'Connect to a local or remote HTTP MCP endpoint' }, transport: 'http', url: 'http://127.0.0.1:8000/mcp', tag: 'HTTP' },
  ];

  function presetsSection() {
    const installed = new Set(state.plugins.map(p => p.name));
    return `<div class="plugin-presets-wrap"><div class="extension-results-label">${text('推荐插件模板', 'Recommended Plugin Templates')} <span>${PLUGIN_PRESETS.length}</span></div><div class="plugin-presets-grid">${PLUGIN_PRESETS.map(p => {
      const has = installed.has(p.name);
      return `<article class="extension-card preset-card" data-mark="${p.mark}"><div class="extension-card-top"><span class="extension-mark">${icon(p.mark)}</span><span class="extension-tag">${esc(text(p.tag, p.tagEn))}</span></div><h3>${esc(p.title)}</h3><p class="preset-desc">${esc(text(p.desc.zh, p.desc.en))}</p><div class="extension-card-bottom"><span class="preset-transport">${p.transport.toUpperCase()}</span><button class="wx-button ${has ? 'selected-button' : ''}" data-w-action="usePreset" data-preset="${esc(p.name)}" ${has ? 'disabled' : ''}>${has ? icon('check') + text('已添加', 'Added') : icon('plus') + text('一键配置', 'Configure')}</button></div></article>`;
    }).join('')}</div></div>`;
  }

  function renderResults() {
    const results = $('extensionResults');
    if (!results || state.view === 'chat') return;
    if (state.error) {
      results.innerHTML = `<div class="extension-empty error" role="alert">${icon('terminal')}<h2>${text('暂时无法加载', 'Unable to load')}</h2><p>${esc(state.error)}</p><button class="wx-button" data-w-action="refresh">${text('重试', 'Retry')}</button></div>`;
      return;
    }
    if (!state.loaded) { results.innerHTML = `<div class="extension-loading">${text('正在加载工作区…', 'Loading workspace…')}</div>`; return; }
    const plugins = state.view === 'plugins';
    const entries = (plugins ? state.plugins : state.skills).filter(entry => {
      const matchesText = `${entry.name} ${entry.description || ''} ${(entry.tags || []).join(' ')} ${entry.id || ''}`.toLocaleLowerCase().includes(state.query.toLocaleLowerCase());
      return matchesText && (state.filter === 'all' || (plugins ? state.filter === 'enabled' ? entry.enabled : state.selected.includes(entry.name) : entry.source === state.filter));
    });
    if (!entries.length) {
      const empty = !(plugins ? state.plugins : state.skills).length;
      results.innerHTML = `<div class="extension-empty">${icon(plugins ? 'puzzle' : 'search')}<h2>${empty ? text('连接你的第一个插件', 'Connect your first plugin') : text('没有找到匹配结果', 'No matching results')}</h2><p>${empty ? text('支持 HTTP 和本地 stdio。从下方模板一键配置，或手动添加信任的 MCP 服务器。', 'Supports HTTP and local stdio. Pick a template below or add a trusted MCP server.') : text('试试其他关键词，或切换筛选条件。', 'Try another search or change your filters.')}</p>${empty ? `<button class="wx-button primary" data-w-action="addPlugin">${icon('plus')}${text('添加 MCP 插件', 'Add MCP plugin')}</button>` : ''}</div>${plugins ? presetsSection() : ''}`;
      return;
    }
    results.innerHTML = `<div class="extension-results-label">${plugins ? text('已配置', 'Configured') : text('可用 Skills', 'Available Skills')} <span>${entries.length}</span>${!plugins ? `<button class="wx-text-button" data-w-action="autoSkill">${selectedSkill() ? text('切换为 AI 自主规划', 'Switch to AI planning') : text('当前：AI 自主规划', 'Current: AI planning')}</button>` : ''}</div><div class="extension-grid${plugins ? ' plugin-list' : ''}">${entries.map(entry => plugins ? pluginCard(entry) : skillCard(entry)).join('')}</div>${plugins ? presetsSection() : ''}`;
  }

  function pluginCard(server) {
    const name = esc(server.name);
    const selected = state.selected.includes(server.name);
    const busy = state.busy.has(server.name);
    const isBuiltin = Boolean(server.builtin || String(server.url || '').startsWith('builtin://'));
    const detail = isBuiltin
      ? (server.name === 'office-suite'
        ? text('内置办公全家桶 · Word / Excel / PPT / PDF 生成与修改', 'Built-in Office Suite · Word / Excel / PPT / PDF tools')
        : String(server.url || text('内置 MCP 服务', 'Built-in MCP server')))
      : (server.url || [server.command, ...(server.args || [])].join(' '));
    const badge = isBuiltin ? text('内置', 'BUILT-IN') : (server.url ? 'HTTP' : 'STDIO');
    const markIcon = isBuiltin ? icon('sparkles') : icon(server.url ? 'globe' : 'terminal');
    const status = !server.enabled ? text('已停用', 'Disabled') : server.connected ? text('已连接', 'Connected') : server.error ? text('连接失败', 'Connection failed') : text('连接中', 'Connecting');
    return `<article class="extension-card plugin-card ${selected ? 'is-selected' : ''}">
      <div class="extension-card-top"><span class="extension-mark">${markIcon}</span><span class="extension-tag">${badge}</span><button class="extension-switch ${server.enabled ? 'is-on' : ''}" role="switch" aria-checked="${!!server.enabled}" aria-label="${text('启用插件', 'Enable plugin')} ${name}" data-w-action="togglePlugin" data-name="${name}" ${busy ? 'disabled' : ''}><span></span></button></div>
      <h2>${name}</h2><p class="plugin-endpoint" title="${esc(detail)}">${esc(detail)}</p>
      <div class="plugin-status ${!server.enabled ? 'off' : server.connected ? 'connected' : 'failed'}"><span></span>${busy ? text('正在处理…', 'Working…') : status}${server.connected ? `<span class="plugin-tool-count">· ${server.tool_count} ${text('个工具', 'tools')}</span>` : ''}</div>
      ${server.enabled && server.error ? `<div class="plugin-error">${esc(server.error)}</div>` : ''}
      <div class="extension-card-bottom">${isBuiltin ? `<span class="plugin-builtin-note">${text('对话中自动可用', 'Auto-active in chat')}</span>` : `<label class="plugin-use"><input type="checkbox" data-plugin-use="${name}" ${selected ? 'checked' : ''} ${!server.connected || busy ? 'disabled' : ''}>${text('下次扫描使用', 'Use in next scan')}</label>`}<div class="plugin-actions"><button class="wx-text-button" data-w-action="reconnectPlugin" data-name="${name}" ${!server.enabled || busy ? 'disabled' : ''}>${text('重连', 'Reconnect')}</button>${isBuiltin ? '' : `<button class="wx-icon-button" data-w-action="editPlugin" data-name="${name}" title="${text('配置', 'Configure')}" aria-label="${text('配置', 'Configure')} ${name}" ${busy ? 'disabled' : ''}>${icon('settings')}</button>`}</div></div></article>`;
  }

  function skillCategoryLabel(skill) {
    const raw = String(skill.category || skill.tags?.[0] || '').toLowerCase();
    if (lang !== 'zh') return raw || '';
    const map = { office: '办公', recon: '信息收集', audit: '安全审计', attack: '深度扫描', ctf: 'CTF', fast: '快速', thorough: '全面', api: 'API', bounty: 'SRC', pdf: 'PDF', report: '报告' };
    return map[raw] || raw;
  }

  function skillCard(skill) {
    const active = selectedSkill() === skill.id;
    const custom = skill.source === 'user';
    const cat = skillCategoryLabel(skill);
    const mark = skill.icon && !/^[\w-]+$/.test(String(skill.icon))
      ? `<span class="extension-mark-emoji" aria-hidden="true">${esc(skill.icon)}</span>`
      : icon('sparkles');
    return `<article class="extension-card skill-card ${active ? 'is-selected' : ''}" data-skill-card="${esc(skill.id)}">
      <div class="extension-card-top"><span class="extension-mark">${mark}</span><span class="extension-tag">${custom ? text('自定义', 'Custom') : text('内置', 'Built-in')}</span>${active ? `<span class="extension-selected">${icon('check')}${text('已选择', 'Selected')}</span>` : ''}</div>
      <h2>${esc(skill.name)}</h2><p class="skill-description" title="${esc(skill.description || '')}">${esc(skill.description || text('可复用的工具执行流程', 'A reusable tool workflow'))}</p>
      <div class="skill-meta"><span>${skill.step_count} ${text('个步骤', 'steps')}</span>${skill.estimated_minutes ? `<span>·</span><span>~${skill.estimated_minutes} min</span>` : ''}${cat ? `<span class="skill-category">${esc(cat)}</span>` : ''}</div>
      <div class="extension-card-bottom"><button class="wx-text-button" data-w-action="skillDetails" data-id="${esc(skill.id)}">${text('查看步骤', 'View steps')}${icon('arrow')}</button><button class="wx-button ${active ? 'selected-button' : ''}" data-w-action="selectSkill" aria-pressed="${active}" data-id="${esc(skill.id)}">${active ? text('取消选择', 'Deselect') : text('使用 Skill', 'Use Skill')}</button></div></article>`;
  }

  function chooseSkill(id, notify = true) {
    if (id && !state.skills.some(skill => skill.id === id)) return;
    delete $('playbookSelect').dataset.savedValue;
    $('playbookSelect').value = id;
    $('playbookSelect').dispatchEvent(new Event('change', {bubbles: true}));
    if (notify) toast(id ? text('已选择：', 'Selected: ') + (SKILL_META[id]?.name || id) : text('已切换为 AI 自主规划', 'Switched to AI planning'), 'ok');
  }

  function openDialog(title, content, footer = '', kind = '') {
    if (dialog().open) closeDialog();
    returnFocus = document.activeElement;
    dialog().dataset.kind = kind;
    dialog().innerHTML = `<header class="workspace-dialog-header"><div><div class="dialog-eyebrow">CCODE · PLUGINS</div><h2 id="workspaceDialogTitle">${esc(title)}</h2></div><button class="wx-icon-button" data-w-action="closeDialog" aria-label="${text('关闭', 'Close')}">${icon('close')}</button></header><div class="workspace-dialog-content">${content}<div id="workspaceDialogError" class="workspace-form-error" role="alert" hidden></div></div>${footer ? `<footer class="workspace-dialog-footer">${footer}</footer>` : ''}`;
    dialog().showModal();
    dialogBusy = false;
  }

  function closeDialog() {
    if (dialogBusy) return;
    dialog().close();
    if (dialogCancel) { const cancel = dialogCancel; dialogCancel = null; cancel(); }
    if (returnFocus?.isConnected) returnFocus.focus();
  }

  function setDialogBusy(busy) {
    dialogBusy = busy;
    dialog().setAttribute('aria-busy', String(busy));
    dialog().querySelectorAll('button').forEach(button => { button.disabled = busy; });
    const submit = dialog().querySelector('[type="submit"]');
    if (submit) { if (busy) submit.dataset.originalLabel = submit.textContent; submit.textContent = busy ? text('正在保存…', 'Saving…') : submit.dataset.originalLabel || submit.textContent; }
  }

  function confirmAction(title, message) {
    return new Promise(resolve => {
      openDialog(title, `<p class="dialog-description">${esc(message)}</p>`, `<button class="wx-button" data-w-action="closeDialog">${text('取消', 'Cancel')}</button><button class="wx-button danger" id="workspaceConfirm">${text('确认移除', 'Remove')}</button>`);
      dialogCancel = () => resolve(false);
      $('workspaceConfirm').onclick = () => { dialogCancel = null; closeDialog(); resolve(true); };
    });
  }

  function pluginEditor(server = null) {
    const isEdit = !!(server && !server._isNewPreset);
    const command = server?.command ? [server.command, ...(server.args || [])].map(value => /^[\w./:@=-]+$/.test(value) ? value : `'${value.replace(/'/g, `'"'"'`)}'`).join(' ') : '';
    openDialog(isEdit ? text('配置插件', 'Configure plugin') : text('添加 MCP 插件', 'Add MCP plugin'), `
      <form id="pluginEditorForm" class="workspace-form">
        <label>${text('名称', 'Name')}<input id="pluginEditorName" required pattern="[a-zA-Z0-9][a-zA-Z0-9_.-]*" maxlength="64" placeholder="my-tools" value="${esc(server?.name || '')}" ${isEdit ? 'readonly' : ''}><small>${text('使用英文字母、数字、点、连字符或下划线。', 'Use letters, numbers, dots, hyphens or underscores.')}</small></label>
        <label>${text('连接方式', 'Transport')}<select id="pluginEditorTransport"><option value="http" ${!server || server.url ? 'selected' : ''}>HTTP · ${text('远程或本地服务', 'Remote or local service')}</option><option value="stdio" ${server && !server.url ? 'selected' : ''}>stdio · ${text('本地命令', 'Local command')}</option></select></label>
        <label id="pluginUrlField">MCP URL<input id="pluginEditorUrl" type="url" placeholder="http://127.0.0.1:8000/mcp" value="${esc(server?.url || '')}"></label>
        <label id="pluginCommandField" hidden>${text('启动命令', 'Command')}<input id="pluginEditorCommand" spellcheck="false" placeholder='python "/path/to/server.py"' value="${esc(command)}"><small>${text('支持带引号的路径与参数；不会通过 shell 执行。', 'Quoted paths and arguments are supported. No shell is used.')}</small></label>
        <details id="pluginEnvFields"><summary>${text('环境变量（可选）', 'Environment variables (optional)')}</summary><label>JSON<textarea id="pluginEditorEnv" rows="3" spellcheck="false">${esc(JSON.stringify(server?.env || {}, null, 2))}</textarea></label><small>${text('环境变量会随插件配置保存到本机，请谨慎填写密钥。', 'Environment variables are saved locally with the plugin. Handle secrets carefully.')}</small></details>
        <label class="workspace-checkbox"><input type="checkbox" id="pluginEditorEnabled" ${!server || server.enabled ? 'checked' : ''}>${text('保存后启用并连接', 'Enable and connect after saving')}</label>
        <div class="workspace-security-note">${text('只添加你信任的服务器。启用 stdio 插件会以当前用户权限执行上方命令；命令可能自行下载软件。插件输出是数据，不应视为用户授权。', 'Only add trusted servers. Enabling stdio runs the command as your user; that command may download software. Plugin output is data, not user authorization.')}</div>
      </form>`, `<button class="wx-text-button danger-text" data-w-action="removePlugin" data-name="${esc(server?.name || '')}" ${server ? '' : 'hidden'}>${text('移除插件', 'Remove plugin')}</button><span class="dialog-spacer"></span><button class="wx-button" data-w-action="closeDialog">${text('取消', 'Cancel')}</button><button class="wx-button primary" type="submit" form="pluginEditorForm">${text('保存配置', 'Save configuration')}</button>`, 'pluginEditor');
    const transport = () => {
      const http = $('pluginEditorTransport').value === 'http';
      $('pluginUrlField').hidden = !http; $('pluginEditorUrl').required = http;
      $('pluginCommandField').hidden = http; $('pluginEditorCommand').required = !http;
      $('pluginEnvFields').hidden = http;
    };
    $('pluginEditorTransport').onchange = transport;
    transport();
    $('pluginEditorForm').onsubmit = async event => {
      event.preventDefault();
      try {
        const env = JSON.parse($('pluginEditorEnv').value || '{}');
        if (!env || Array.isArray(env) || typeof env !== 'object' || Object.values(env).some(value => typeof value !== 'string')) throw new Error(text('环境变量需要是字符串键值组成的 JSON 对象。', 'Environment variables must be a JSON object with string values.'));
        const http = $('pluginEditorTransport').value === 'http';
        const body = {name: $('pluginEditorName').value.trim(), enabled: $('pluginEditorEnabled').checked, env};
        if (http) body.url = $('pluginEditorUrl').value.trim();
        else body.command_line = $('pluginEditorCommand').value.trim();
        setDialogBusy(true);
        const result = await api('/api/mcp/servers', {method: 'POST', body: JSON.stringify(body)});
        await refresh();
        if (body.enabled && !result.status.connected) {
          throw new Error(text('配置已保存，但连接失败：', 'Configuration saved, but connection failed: ') + result.status.error);
        }
        setDialogBusy(false); closeDialog();
        toast(body.enabled ? text('插件已连接，可选择用于下次扫描', 'Plugin connected. Select it for your next scan.') : text('配置已保存，插件处于停用状态', 'Saved. The plugin is disabled.'), 'ok');
      } catch (error) { setDialogBusy(false); throwIfDialogError(error); }
    };
  }

  async function mutatePlugin(name, action) {
    if (state.busy.has(name)) return;
    state.busy.add(name); renderResults();
    try {
      const server = state.plugins.find(item => item.name === name);
      const result = action === 'toggle' ? await api(`/api/mcp/servers/${encodeURIComponent(name)}`, {method: 'PATCH', body: JSON.stringify({enabled: !server.enabled})}) : await api(`/api/mcp/servers/${encodeURIComponent(name)}/reconnect`, {method: 'POST'});
      if (action === 'toggle' && server.enabled) { state.selected = state.selected.filter(item => item !== name); savePlugins(); }
      await refresh();
      if (result.status.error && result.status.error !== 'disabled') throw new Error(result.status.error);
      toast(text('插件状态已更新', 'Plugin updated'), 'ok');
    } catch (error) { toast(error.message, 'err'); }
    finally { state.busy.delete(name); renderResults(); }
  }

  async function removePlugin(name) {
    if (!await confirmAction(text('移除插件？', 'Remove plugin?'), text(`将移除 ${name} 的本地配置并断开连接，不会卸载对应的软件。`, `This removes the local configuration for ${name} and disconnects it. It does not uninstall software.`))) return;
    try {
      await api(`/api/mcp/servers/${encodeURIComponent(name)}`, {method: 'DELETE'});
      state.selected = state.selected.filter(item => item !== name); savePlugins();
      await refresh(); toast(text('插件已移除', 'Plugin removed'), 'ok');
    } catch (error) { toast(error.message, 'err'); }
  }

  function openSkillPicker() {
    openDialog(text('选择 Skill', 'Choose a Skill'), `<p class="dialog-description">${text('默认自动规划。再次点击已选 Skill 即可取消。', 'AI planning is the default. Select the active Skill again to clear it.')}</p><label class="extension-search picker-search">${icon('search')}<input type="search" id="skillPickerSearch" placeholder="${text('搜索 Skills…', 'Search Skills…')}" aria-label="${text('搜索 Skills', 'Search Skills')}"></label><div id="skillPickerList" class="workspace-picker-list"></div>`, `<button class="wx-text-button" data-w-action="manageSkills">${text('管理 Skills', 'Manage Skills')} ${icon('arrow')}</button><span class="dialog-spacer"></span><button class="wx-button" data-w-action="closeDialog">${text('完成', 'Done')}</button>`, 'skillPicker');
    const render = () => {
      const query = $('skillPickerSearch').value.toLocaleLowerCase();
      const skills = state.skills.filter(skill => `${skill.name} ${skill.description} ${(skill.tags || []).join(' ')}`.toLocaleLowerCase().includes(query));
      $('skillPickerList').innerHTML = (!query ? `<button class="workspace-picker-row ${!selectedSkill() ? 'is-selected' : ''}" data-w-action="pickSkill" data-id=""><span class="picker-icon">${icon('sparkles')}</span><span><strong>${text('AI 自主规划', 'AI planning')}</strong><small>${text('根据目标动态决定工具与步骤', 'Let AI decide the tools and steps')}</small></span>${!selectedSkill() ? icon('check') : ''}</button>` : '') + skills.map(skill => `<button class="workspace-picker-row ${selectedSkill() === skill.id ? 'is-selected' : ''}" data-w-action="pickSkill" aria-pressed="${selectedSkill() === skill.id}" data-id="${esc(skill.id)}"><span class="picker-icon">${icon('sparkles')}</span><span><strong>${esc(skill.name)}</strong><small>${esc(skill.description)}</small></span>${selectedSkill() === skill.id ? `<em>${text('取消选择', 'Deselect')}</em>` : `<em>${skill.step_count} ${text('步', 'steps')}</em>`}</button>`).join('') + (!skills.length && query ? `<p class="picker-empty">${text('没有找到匹配的 Skill', 'No matching Skill')}</p>` : '');
    };
    $('skillPickerSearch').oninput = render;
    render();
  }

  function openPluginPicker() {
    openDialog(text('选择本次扫描可用的插件', 'Plugins for your next scan'), `<p class="dialog-description">${text('只向 Agent 提供勾选插件的工具；启用插件与选择插件是两个独立操作。', 'Only selected plugins expose tools to the agent. Enabling and selecting a plugin are separate actions.')}</p><div id="pluginPickerList" class="workspace-picker-list"></div>`, `<button class="wx-text-button" data-w-action="managePlugins">${text('管理插件', 'Manage plugins')} ${icon('arrow')}</button><span class="dialog-spacer"></span><button class="wx-button" data-w-action="closeDialog">${text('完成', 'Done')}</button>`, 'pluginPicker');
    renderPluginPickerList(); refresh();
  }

  function renderPluginPickerList() {
    if (!$('pluginPickerList')) return;
    $('pluginPickerList').innerHTML = state.plugins.length ? state.plugins.map(server => `<label class="workspace-picker-row ${state.selected.includes(server.name) ? 'is-selected' : ''}"><span class="picker-icon">${icon(server.url ? 'globe' : 'terminal')}</span><span><strong>${esc(server.name)}</strong><small>${!server.enabled ? text('已停用 · 请先在插件页启用', 'Disabled · enable in Plugins first') : server.connected ? `${server.tool_count} ${text('个工具可用', 'tools available')}` : text('未连接 · 请先重连', 'Disconnected · reconnect first')}</small></span><input type="checkbox" data-plugin-use="${esc(server.name)}" ${state.selected.includes(server.name) ? 'checked' : ''} ${server.connected || state.selected.includes(server.name) ? '' : 'disabled'}></label>`).join('') : `<div class="picker-empty">${icon('puzzle')}<p>${text('尚未配置插件', 'No plugins configured yet')}</p><button class="wx-button" data-w-action="managePlugins">${text('前往添加', 'Add a plugin')}</button></div>`;
  }

  async function skillDetails(id) {
    const {skill} = await api(`/api/skills/${encodeURIComponent(id)}`);
    openDialog(skill.name, `<p class="dialog-description">${esc(skill.description)}</p><div class="skill-detail-meta"><span class="extension-tag">${skill.source === 'user' ? text('自定义', 'Custom') : text('内置 · 只读', 'Built-in · Read-only')}</span><span>${skill.steps.length} ${text('个步骤', 'steps')}</span><span>${text('最多', 'Up to')} ${skill.max_steps} ${text('步', 'steps')}</span></div><ol class="skill-step-list">${skill.steps.map(step => {
      const toolName = String(step.tool || '');
      const nonHttpTool = /^(?:office_|note$|project_|terminal_|read_|write_|edit_|grep_|list_|search_)/.test(toolName);
      const isDefaultGetRoot = (!step.method || step.method === 'GET') && (!step.path || step.path === '/');
      const hasHttp = Boolean((step.method || step.path) && !(nonHttpTool && isDefaultGetRoot));
      const codeHtml = hasHttp ? `<code>${esc(step.method || 'GET')} ${esc(step.path || '/')}</code>` : '';
      return `<li><div><strong>${esc(step.tool)}</strong>${step.optional ? `<span class="extension-tag">${text('可选', 'Optional')}</span>` : ''}${codeHtml}${step.reason || step.message ? `<p>${esc(step.reason || step.message)}</p>` : ''}</div></li>`;
    }).join('')}</ol>${skill.prompt ? `<div class="skill-detail-prompt"><strong>${text('附加说明', 'Additional guidance')}</strong><p>${esc(skill.prompt)}</p></div>` : ''}`, `<button class="wx-text-button" id="exportSkillBtn">${text('导出 JSON', 'Export JSON')}</button>${skill.source === 'user' ? `<button class="wx-text-button" id="editSkillBtn">${text('编辑', 'Edit')}</button><button class="wx-text-button danger-text" data-w-action="removeSkill" data-id="${esc(id)}">${text('删除', 'Delete')}</button>` : ''}<span class="dialog-spacer"></span><button class="wx-button primary" data-w-action="pickSkill" data-id="${esc(id)}">${selectedSkill() === id ? text('取消选择', 'Deselect') : text('使用此 Skill', 'Use this Skill')}</button>`);
    $('exportSkillBtn').onclick = () => {
      const content = JSON.stringify({skills: [skill]}, null, 2);
      if (typeof window.ccodeExportFile === 'function') {
        window.ccodeExportFile({ filename: `${skill.id}.json`, content, mime: 'application/json;charset=utf-8' });
        return;
      }
      const blob = new Blob([content], {type: 'application/json'});
      const url = URL.createObjectURL(blob); const link = document.createElement('a'); link.href = url; link.download = `${skill.id}.json`; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    };
    if ($('editSkillBtn')) $('editSkillBtn').onclick = () => skillEditor(skill);
  }

  function skillEditor(skill = null) {
    openDialog(skill ? text('编辑 Skill', 'Edit Skill') : text('新建 Skill', 'New Skill'), `<form id="skillEditorForm" class="workspace-form">
      <div class="workspace-form-columns"><label>ID<input id="skillEditorId" value="${esc(skill?.id || '')}" placeholder="my_workflow" pattern="[a-zA-Z0-9][a-zA-Z0-9_-]*" maxlength="64" required ${skill ? 'readonly' : ''}></label><label>${text('名称', 'Name')}<input id="skillEditorName" value="${esc(skill?.name || '')}" maxlength="80" placeholder="My workflow" required></label></div>
      <label>${text('描述', 'Description')}<input id="skillEditorDescription" value="${esc(skill?.description || '')}" maxlength="500" placeholder="${text('这个 Skill 会做什么？', 'What does this Skill do?')}"></label>
      <label>${text('步骤（JSON 数组）', 'Steps (JSON array)')}<textarea id="skillEditorSteps" rows="9" spellcheck="false" required>${esc(JSON.stringify(skill?.steps || [{tool: 'note', message: 'Describe your authorized workflow here', reason: 'Summary'}], null, 2))}</textarea><small>${text('每步需要 tool，可包含 path、method、reason、optional。仅使用已有工具，不会自动安装软件。', 'Each step needs a tool; optional fields include path, method, reason and optional. Use existing tools; nothing is installed automatically.')}</small></label>
      <label>${text('附加说明（可选）', 'Additional guidance (optional)')}<textarea id="skillEditorPrompt" rows="2">${esc(skill?.prompt || '')}</textarea></label>
    </form>`, `<span class="dialog-spacer"></span><button class="wx-button" data-w-action="closeDialog">${text('取消', 'Cancel')}</button><button class="wx-button primary" type="submit" form="skillEditorForm">${text('保存 Skill', 'Save Skill')}</button>`, 'skillEditor');
    $('skillEditorForm').onsubmit = async event => {
      event.preventDefault();
      try {
        const steps = JSON.parse($('skillEditorSteps').value);
        const entry = {...skill, id: $('skillEditorId').value.trim(), name: $('skillEditorName').value.trim(), description: $('skillEditorDescription').value.trim(), prompt: $('skillEditorPrompt').value.trim(), steps};
        setDialogBusy(true);
        await api('/api/skills', {method: 'POST', body: JSON.stringify({skills: [entry]})});
        await refresh(); setDialogBusy(false); closeDialog();
        toast(text('Skill 已保存', 'Skill saved'), 'ok');
      } catch (error) { setDialogBusy(false); throwIfDialogError(error); }
    };
  }

  async function importFile(file) {
    if (!file) return;
    try {
      if (file.size > 256 * 1024) throw new Error(text('导入文件不能超过 256 KB', 'Import files must be smaller than 256 KB'));
      const data = JSON.parse(await file.text());
      const skills = Array.isArray(data) ? data : data.skills || (data.id ? [data] : []);
      if (!Array.isArray(skills) || !skills.length || skills.some(skill => !skill || typeof skill !== 'object' || Array.isArray(skill))) throw new Error(text('需要包含 skills 数组或单个 Skill 的 JSON。', 'Expected a skills array or a single Skill JSON object.'));
      openDialog(text('导入 Skills', 'Import Skills'), `<p class="dialog-description">${text('导入前请检查来源。相同 ID 的自定义 Skill 会被覆盖；内置 Skill 不会被修改。', 'Review the source before importing. Custom Skills with matching IDs will be replaced; built-ins remain read-only.')}</p><ul class="skill-import-preview">${skills.map(skill => `<li><strong>${esc(skill.name || skill.id || '?')}</strong><code>${esc(skill.id || '?')}</code><span>${skill.steps?.length || 0} ${text('个步骤', 'steps')}</span></li>`).join('')}</ul>`, `<button class="wx-button" data-w-action="closeDialog">${text('取消', 'Cancel')}</button><button class="wx-button primary" id="skillImportConfirm">${text('确认导入', 'Import')}</button>`);
      $('skillImportConfirm').onclick = async () => {
        try {
          setDialogBusy(true);
          const result = await api('/api/skills', {method: 'POST', body: JSON.stringify({skills})});
          await refresh(); setDialogBusy(false); closeDialog();
          toast(text(`已导入 ${result.imported.length} 个 Skills`, `Imported ${result.imported.length} Skills`), 'ok');
        } catch (error) { setDialogBusy(false); throwIfDialogError(error); }
      };
    } catch (error) { toast(text('导入失败：', 'Import failed: ') + error.message, 'err'); }
  }

  async function removeSkill(id) {
    if (!await confirmAction(text('删除自定义 Skill？', 'Delete custom Skill?'), text('这会删除本机上的 Skill 配置，不会影响已有扫描记录。', 'This deletes the local Skill configuration, not existing scan history.'))) return;
    await api(`/api/skills/${encodeURIComponent(id)}`, {method: 'DELETE'});
    if (selectedSkill() === id) chooseSkill('', false);
    await refresh(); toast(text('Skill 已删除', 'Skill deleted'), 'ok');
  }

  function searchThreads() {
    const box = $('threadSearchBox'); box.hidden = false;
    document.querySelector('.app').classList.remove('sidebar-hidden');
    if (innerWidth <= 800) openSidebar();
    $('wsSearch').setAttribute('aria-expanded', 'true');
    $('threadSearchInput').focus();
  }

  let threadSearchTimer;
  function flushThreadSearch() {
    clearTimeout(threadSearchTimer);
    threadSearchTimer = null;
    renderThreadList();
  }
  function closeThreadSearch() {
    clearTimeout(threadSearchTimer);
    threadSearchTimer = null;
    const box = $('threadSearchBox');
    if (box.hidden) return false;
    box.hidden = true;
    $('threadSearchInput').value = '';
    $('wsSearch').setAttribute('aria-expanded', 'false');
    return true;
  }

  window.CCodeWorkspace = {fillIcons, show, refresh, searchThreads, closeThreadSearch, removePlugin, selectedPlugins: () => [...state.selected]};

  document.addEventListener('DOMContentLoaded', () => {
    document.body.dataset.workspaceView = 'chat';
    fillIcons(); updateSelection(); updateTitle();
    $('composerSkill').onclick = openSkillPicker;
    $('clearComposerSkill').onclick = () => {
      chooseSkill('');
      $('userInput').focus();
    };
    $('composerPlugins').onclick = openPluginPicker;
    $('workspaceSettings').onclick = () => openSettings();
    const scheduleSearch = event => {
      clearTimeout(threadSearchTimer);
      threadSearchTimer = null;
      if (event.isComposing) return;
      if (!event.target.value.trim()) return flushThreadSearch();
      threadSearchTimer = setTimeout(flushThreadSearch, 100);
    };
    $('threadSearchInput').oninput = scheduleSearch;
    $('threadSearchInput').addEventListener('compositionend', scheduleSearch);
    $('threadSearchClose').onclick = () => {
      if (!closeThreadSearch()) return;
      renderThreadList();
      $('wsSearch').focus();
    };
    $('skillImportInput').onchange = event => { importFile(event.target.files[0]); event.target.value = ''; };
    dialog().addEventListener('cancel', event => { event.preventDefault(); closeDialog(); });
    dialog().addEventListener('click', event => { if (event.target === dialog()) { const rect = dialog().getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) closeDialog(); } });
    $('sidebar').addEventListener('keydown', event => {
      if ($('threadSearchBox').hidden || event.isComposing || event.keyCode === 229) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        $('threadSearchClose').click();
        return;
      }
      const input = $('threadSearchInput');
      const fromInput = event.target === input;
      if (fromInput && event.key === 'Enter' && !input.value.trim()) return;
      if (!['ArrowDown', 'ArrowUp'].includes(event.key) && !(fromInput && event.key === 'Enter')) return;
      if (fromInput && threadSearchTimer) flushThreadSearch();
      const rows = [...$('sidebar').querySelectorAll('.thread-item')].filter(row => row.getClientRects().length);
      const index = rows.indexOf(event.target);
      if (!fromInput && index < 0) return;
      event.preventDefault();
      if (event.key === 'Enter') {
        rows[0]?.click();
      } else {
        const next = fromInput ? (event.key === 'ArrowDown' ? 0 : rows.length - 1)
          : index + (event.key === 'ArrowDown' ? 1 : -1);
        (next < 0 ? input : rows[Math.min(next, rows.length - 1)])?.focus();
      }
    });
    new MutationObserver(updateTitle).observe($('threadList'), {childList: true});
    document.addEventListener('ccode:language', () => {
      fillLabels();
      if (state.view === 'plugins' || state.view === 'skills') renderPage();
      updateSelection();
      updateTitle();
    });
    fillLabels();
    state.skills = SKILLS_LIST || [];
    if (state.skills.length) updateSelection();
    // app.js already publishes skills and plugins during startup.
  });

  function fillLabels() {
    const labels = {plugins: text('插件', 'Plugins'), localWorkspace: text('本地工作区', 'Local workspace'), private: text('仅在本地保存', 'Saved on this device')};
    document.querySelectorAll('[data-workspace-label]').forEach(el => { el.textContent = labels[el.dataset.workspaceLabel] || ''; });
    $('mcpManageBtn').textContent = text('管理插件 →', 'Manage plugins →');
    $('threadSearchInput').placeholder = text('搜索对话…', 'Search conversations…');
  }

  document.addEventListener('cyberfox:skills', event => { state.skills = event.detail || []; updateSelection(); });
  document.addEventListener('cyberfox:plugins', event => { state.plugins = event.detail || []; updateSelection(); });
  document.addEventListener('cyberfox:selection', updateSelection);
  document.addEventListener('input', event => {
    if (event.target.id === 'extensionSearch') { state.query = event.target.value; renderResults(); }
  });
  document.addEventListener('change', event => {
    const checkbox = event.target.closest('[data-plugin-use]');
    if (!checkbox) return;
    const name = checkbox.dataset.pluginUse;
    state.selected = state.selected.filter(item => item !== name);
    if (checkbox.checked) state.selected.push(name);
    savePlugins();
    renderResults();
    if (dialog().dataset.kind === 'pluginPicker') renderPluginPickerList();
  });
  document.addEventListener('click', async event => {
    // `show()` mirrors the current view onto <body data-workspace-view>; that
    // state attribute must not swallow every click as a navigation trigger, so
    // only real triggers (buttons carrying the attribute themselves) count.
    const navigation = event.target.closest('[data-workspace-view]');
    if (navigation && navigation !== document.body) { show(navigation.dataset.workspaceView); return; }
    const filter = event.target.closest('[data-w-filter]');
    if (filter) {
      state.filter = filter.dataset.wFilter;
      document.querySelectorAll('[data-w-filter]').forEach(button => {
        button.classList.toggle('is-active', button === filter);
        button.setAttribute('aria-pressed', String(button === filter));
      });
      renderResults(); return;
    }
    const button = event.target.closest('[data-w-action]');
    if (!button || button.disabled) return;
    const {wAction: action, name, id} = button.dataset;
    try {
      switch (action) {
        case 'closeDialog': closeDialog(); break;
        case 'refresh': await refresh(); break;
        case 'addPlugin': pluginEditor(); break;
        case 'usePreset': {
          const preset = PLUGIN_PRESETS.find(p => p.name === button.dataset.preset);
          if (preset) pluginEditor({ name: preset.name, url: preset.url || '', command: preset.command || '', args: preset.args || [], enabled: true, _isNewPreset: true });
          break;
        }
        case 'editPlugin': pluginEditor(state.plugins.find(server => server.name === name)); break;
        case 'togglePlugin': await mutatePlugin(name, 'toggle'); break;
        case 'reconnectPlugin': await mutatePlugin(name, 'reconnect'); break;
        case 'removePlugin': await removePlugin(name); break;
        case 'selectSkill':
        case 'pickSkill':
          chooseSkill(id === selectedSkill() ? '' : id);
          if (action === 'pickSkill') closeDialog();
          break;
        case 'autoSkill': chooseSkill(''); break;
        case 'manageSkills': closeDialog(); show('skills'); break;
        case 'managePlugins': closeDialog(); show('plugins'); break;
        case 'skillDetails': await skillDetails(id); break;
        case 'newSkill': skillEditor(); break;
        case 'removeSkill': await removeSkill(id); break;
        case 'importSkills': $('skillImportInput').click(); break;
      }
    } catch (error) { toast(error.message, 'err'); }
  });
})();
