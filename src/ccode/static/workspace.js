/* Workspace UI: real MCP plugins + persisted, per-run Skills and plugin selection.
   Kept separate from scan/chat rendering so existing workflows remain intact. */
(() => {
  'use strict';
  const text = (zh, en) => lang === 'zh' ? zh : en;
  const fallbackIcons = {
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
    download: '<path d="M12 3v13m-5-5 5 5 5-5M4 16v5h16v-5"/>',
    shield: '<path d="M12 3 4 7v6c0 5 3.4 8.2 8 9 4.6-.8 8-4 8-9V7l-8-4Z"/>',
    activity: '<polyline points="3 12 7 12 10 5 14 19 17 12 21 12"/>',
    history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 2"/>',
    upgrade: '<path d="M12 19V5m-6 6 6-6 6 6"/>',
    terminal: '<path d="m5 6 6 6-6 6m9 0h6"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a18 18 0 0 1 0 18 18 18 0 0 1 0-18Z"/>',
    github: '<path d="M9 19c-4.3 1.4-4.3-2.5-6-3m12 5v-3.5c0-1 .1-1.4-.5-2 2.8-.3 5.5-1.4 5.5-6a4.6 4.6 0 0 0-1.3-3.2 4.2 4.2 0 0 0-.1-3.2s-1.1-.3-3.5 1.3a12.3 12.3 0 0 0-6.2 0C6.5 2.8 5.4 3.1 5.4 3.1a4.2 4.2 0 0 0-.1 3.2A4.6 4.6 0 0 0 4 9.5c0 4.6 2.7 5.7 5.5 6-.6.6-.6 1.2-.5 2V21"/>',
    key: '<circle cx="7.5" cy="15.5" r="4.5"/><path d="m11 12 9-9m-3 3 2 2m-4.5-1.5 2 2"/>',
    copy: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    external: '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6m4-3h6v6m-11 5L21 3"/>',
  };
  const icon = name => {
    if (typeof window !== 'undefined' && window.CCodeUI && typeof window.CCodeUI.icon === 'function' && !['shield', 'history', 'upgrade', 'github', 'key', 'copy', 'external'].includes(name)) {
      const rendered = window.CCodeUI.icon(name);
      if (rendered) return rendered;
    }
    return `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${fallbackIcons[name] || fallbackIcons.puzzle}</svg>`;
  };
  const PLUGIN_PERM_OPTIONS = ['network', 'filesystem', 'shell', 'env', 'mutating'];
  const permLabel = perm => {
    const map = {
      network: text('网络', 'Network'),
      filesystem: text('文件系统', 'Filesystem'),
      shell: text('终端命令', 'Shell'),
      env: text('环境变量', 'Env'),
      mutating: text('写入变更', 'Mutating'),
      read_only: text('只读', 'Read-only'),
    };
    return map[String(perm || '').toLowerCase()] || String(perm || '');
  };
  const formatBytes = bytes => {
    if (bytes == null || !Number.isFinite(Number(bytes)) || Number(bytes) < 0) return '—';
    const b = Number(bytes);
    if (b < 1024) return `${b} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
    if (b < 1024 * 1024 * 1024) return `${(b / (1024 * 1024)).toFixed(1)} MB`;
    return `${(b / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  };
  const formatUptime = secs => {
    const s = Number(secs || 0);
    if (!Number.isFinite(s) || s <= 0) return '0s';
    if (s < 60) return `${Math.round(s)}s`;
    if (s < 3600) return `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
    return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
  };
  function downloadJsonFile(filename, data) {
    const content = JSON.stringify(data, null, 2);
    if (typeof window.ccodeExportFile === 'function') {
      window.ccodeExportFile({ filename, content, mime: 'application/json;charset=utf-8' });
      return;
    }
    const blob = new Blob([content], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  const state = {view: 'chat', query: '', filter: 'all', plugins: [], skills: [], loaded: false, error: '', busy: new Set(), selected: [], githubMcp: null, githubBusy: false};
  let githubPollTimer = null;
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
      requestAnimationFrame(() => {
        positionChatRail();
        if (state.view === 'chat' && !$('settingsPanel')?.classList.contains('open') && !$('taskStudio')?.open && !dialog()?.open) {
          $('userInput').focus();
        }
      });
    }
  }

  function stopGitHubPoll() {
    if (githubPollTimer) {
      clearInterval(githubPollTimer);
      githubPollTimer = null;
    }
  }

  function ensureGitHubSelectedIfConnected(gh) {
    if (gh?.authenticated && gh?.mcp_connected && !state.selected.includes('github')) {
      state.selected.push('github');
      savePlugins();
    }
  }

  function startGitHubPoll() {
    stopGitHubPoll();
    githubPollTimer = setInterval(async () => {
      if (state.view !== 'plugins' && !dialog().open) {
        stopGitHubPoll();
        return;
      }
      try {
        const gh = await api('/api/mcp/github/status');
        state.githubMcp = gh && typeof gh === 'object' ? gh : state.githubMcp;
        const st = gh?.session?.status;
        if (st === 'completed') {
          stopGitHubPoll();
          ensureGitHubSelectedIfConnected(gh);
          await refresh();
          const login = gh?.user?.login ? ` @${gh.user.login}` : '';
          toast(text(`GitHub MCP 已登录${login}，Agent 现在可直接操控仓库/Issue/PR/Actions`, `Signed in to GitHub MCP${login}. Agent can now operate repos, issues, PRs & Actions.`), 'ok');
        } else if (st === 'failed' || st === 'cancelled') {
          stopGitHubPoll();
          renderResults();
          if (st === 'failed' && gh?.session?.error) toast(gh.session.error, 'err');
        } else {
          renderResults();
        }
      } catch (_) {
        // Keep polling transiently if local server is busy.
      }
    }, 2000);
  }

  async function refresh() {
    const request = ++pageRequest;
    try {
      const [plugins, skills, gh] = await Promise.all([
        api('/api/mcp/servers'),
        api('/api/skills'),
        api('/api/mcp/github/status').catch(() => null),
      ]);
      if (request !== pageRequest) return;
      state.plugins = plugins.servers || [];
      state.skills = skills.skills || [];
      if (gh && typeof gh === 'object' && ('repo_url' in gh || 'mode' in gh)) {
        state.githubMcp = gh;
        if (gh.session?.status === 'pending') startGitHubPoll();
        else stopGitHubPoll();
      }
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
          <div class="extension-header-actions">${plugins ? `<button class="wx-button" data-w-action="exportPlugins">${icon('download')}${text('导出配置', 'Export')}</button><button class="wx-button" data-w-action="importPlugins">${icon('upload')}${text('导入配置', 'Import')}</button><button class="wx-button primary" data-w-action="addPlugin">${icon('plus')}${text('添加插件', 'Add plugin')}</button>` : `<button class="wx-button" data-w-action="exportAllSkills">${icon('download')}${text('全部导出', 'Export All')}</button><button class="wx-button" data-w-action="importSkills">${icon('upload')}${text('导入', 'Import')}</button><button class="wx-button primary" data-w-action="newSkill">${icon('plus')}${text('新建 Skill', 'New Skill')}</button>`}</div>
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
    { name: 'filesystem', mark: 'folder', tagEn: 'Files', title: 'Filesystem', desc: { zh: '安全读写指定目录中的本地文件', en: 'Read and write files in allowed directories' }, transport: 'stdio', command: 'npx', args: ['-y', '@modelcontextprotocol/server-filesystem', '.'], tag: '文件', version: '1.0.0', permissions: ['filesystem'] },
    { name: 'fetch', mark: 'globe', tagEn: 'Web', title: 'Web Fetch', desc: { zh: '抓取网页并转换为干净的 Markdown', en: 'Fetch web pages and convert to Markdown' }, transport: 'stdio', command: 'uvx', args: ['mcp-server-fetch'], tag: '网络', version: '1.0.0', permissions: ['network'] },
    { name: 'github', mark: 'github', tagEn: 'OAuth 2.1', title: 'GitHub Official MCP', desc: { zh: '官方 GitHub MCP（OAuth PKCE / Device Code / api.githubcopilot.com/mcp），免手贴 PAT 操控仓库、Issue、PR 与 Actions', en: 'Official GitHub MCP with OAuth 2.1 PKCE, Device Code Flow & hosted api.githubcopilot.com/mcp endpoint' }, transport: 'http', url: 'https://api.githubcopilot.com/mcp', tag: '官方 OAuth', version: '1.0.0', permissions: ['network'] },
    { name: 'memory', mark: 'layers', tagEn: 'Memory', title: 'Knowledge Memory', desc: { zh: '跨会话持久化实体知识图谱记忆', en: 'Persistent knowledge-graph memory across sessions' }, transport: 'stdio', command: 'npx', args: ['-y', '@modelcontextprotocol/server-memory'], tag: '记忆', version: '1.0.0', permissions: ['filesystem'] },
    { name: 'sqlite', mark: 'database', tagEn: 'Data', title: 'SQLite', desc: { zh: '查询并分析本地 SQLite 数据库', en: 'Query and inspect local SQLite databases' }, transport: 'stdio', command: 'uvx', args: ['mcp-server-sqlite', '--db-path', './data.db'], tag: '数据', version: '1.0.0', permissions: ['filesystem'] },
    { name: 'local-http', mark: 'terminal', tagEn: 'HTTP', title: 'Custom HTTP MCP', desc: { zh: '连接本地或远程 HTTP/SSE MCP 服务', en: 'Connect to a local or remote HTTP MCP endpoint' }, transport: 'http', url: 'http://127.0.0.1:8000/mcp', tag: 'HTTP', version: '1.0.0', permissions: ['network'] },
  ];

  const GITHUB_TOOLSET_LABELS = {
    context: { zh: '上下文', en: 'Context' },
    repos: { zh: '仓库代码', en: 'Repos' },
    issues: { zh: 'Issues', en: 'Issues' },
    pull_requests: { zh: 'Pull Requests', en: 'Pull Requests' },
    actions: { zh: 'Actions CI', en: 'Actions' },
    releases: { zh: 'Releases', en: 'Releases' },
    code_security: { zh: '安全审计', en: 'Code Security' },
  };

  function githubConnectorSection() {
    const gh = state.githubMcp || {
      repo_url: 'https://github.com/github/github-mcp-server',
      authenticated: false,
      auth_method: 'none',
      user: {},
      mode: 'remote',
      endpoint: 'https://api.githubcopilot.com/mcp',
      gh_host: 'https://github.com',
      oauth_client_id: '',
      toolsets: ['context', 'repos', 'issues', 'pull_requests', 'actions'],
      available_toolsets: ['context', 'repos', 'issues', 'pull_requests', 'actions', 'releases', 'code_security'],
      readonly: false,
      local_binary_available: false,
      gh_cli_available: false,
      mcp_connected: false,
      mcp_tool_count: 0,
      mcp_error: '',
      session: null,
    };
    const busy = state.githubBusy;
    const auth = Boolean(gh.authenticated);
    const connected = Boolean(gh.mcp_connected);
    const user = gh.user || {};
    const session = gh.session || null;
    const isPending = session?.status === 'pending';
    const needsCid = session?.status === 'needs_client_id';
    const methodLabelMap = {
      oauth_pkce: 'OAuth 2.1 · PKCE',
      device_flow: 'Device Code (RFC 8628)',
      gh_cli: 'GitHub CLI (gh)',
      local_native: 'Local Binary OAuth',
    };
    const methodLabel = methodLabelMap[gh.auth_method] || 'OAuth 2.1 · PKCE';
    const modeChip = gh.mode === 'local'
      ? text(`本地二进制 · ${gh.local_command || gh.local_binary || 'github-mcp-server'}`, `Local binary · ${gh.local_command || gh.local_binary || 'github-mcp-server'}`)
      : text(`官方远程端点 · ${String(gh.endpoint || 'https://api.githubcopilot.com/mcp').replace(/^https?:\/\//, '')}`, `Hosted remote · ${String(gh.endpoint || 'https://api.githubcopilot.com/mcp').replace(/^https?:\/\//, '')}`);

    const safeLogin = user.login ? esc(user.login) : '';
    const statusBadge = auth
      ? `<span class="gh-status-pill ${connected ? 'is-connected' : 'is-warn'}"><i class="gh-dot"></i>${connected
        ? text(`已连接${safeLogin ? ` · @${safeLogin}` : ''} · ${gh.mcp_tool_count || 0} 个工具`, `Connected${safeLogin ? ` · @${safeLogin}` : ''} · ${gh.mcp_tool_count || 0} tools`)
        : text(`已登录${safeLogin ? ` @${safeLogin}` : ''} · 待重连`, `Signed in${safeLogin ? ` @${safeLogin}` : ''} · Reconnect`)}</span>`
      : isPending
        ? `<span class="gh-status-pill is-pending"><i class="gh-dot"></i>${text('等待浏览器完成 GitHub 授权…', 'Waiting for GitHub authorization…')}</span>`
        : `<span class="gh-status-pill"><i class="gh-dot"></i>${text('未登录 · 免手贴 PAT', 'Not signed in · Zero PAT setup')}</span>`;

    let pendingHtml = '';
    if (isPending && session.flow === 'device' && session.user_code) {
      pendingHtml = `<div class="gh-flow-banner">
        <div class="gh-flow-main">
          <span class="gh-flow-kicker">${text('DEVICE CODE FLOW · RFC 8628', 'DEVICE CODE FLOW · RFC 8628')}</span>
          <div class="gh-device-code-row">
            <code class="gh-device-code">${esc(session.user_code)}</code>
            <button type="button" class="wx-button" data-w-action="ghCopyCode" data-id="${esc(session.user_code)}">${icon('copy')}${text('复制设备码', 'Copy code')}</button>
            <a class="wx-button primary" href="${esc(session.verification_uri || 'https://github.com/login/device')}" target="_blank" rel="noopener noreferrer">${icon('external')}${text('打开 GitHub 验证页', 'Open verification page')}</a>
          </div>
          <p class="gh-flow-sub">${text('在打开的 GitHub 页面中输入上方一次性验证码，授权完成后 Ccode 会自动拉起并连接 GitHub MCP。', 'Enter the one-time code above on GitHub. Ccode will automatically finish connecting once approved.')}</p>
        </div>
        <button type="button" class="wx-text-button" data-w-action="ghCancelFlow">${text('取消', 'Cancel')}</button>
      </div>`;
    } else if (isPending && session.flow === 'pkce') {
      pendingHtml = `<div class="gh-flow-banner">
        <div class="gh-flow-main">
          <span class="gh-flow-kicker">${text('OAUTH 2.1 + PKCE 本地回环回调', 'OAUTH 2.1 + PKCE LOOPBACK CALLBACK')}</span>
          <div class="gh-device-code-row">
            ${session.authorize_url ? `<a class="wx-button primary" href="${esc(session.authorize_url)}" target="_blank" rel="noopener noreferrer">${icon('external')}${text('前往浏览器授权 GitHub', 'Open GitHub Sign-in')}</a>` : ''}
            <code class="gh-loopback-uri">${esc(session.redirect_uri || 'http://127.0.0.1/oauth/callback')}</code>
          </div>
          <p class="gh-flow-sub">${text('已在 127.0.0.1 启动一次性回环回调服务，完成授权后将自动交换令牌并激活 GitHub MCP 工具。', 'Listening on a local 127.0.0.1 loopback callback. Tokens exchange automatically once approved.')}</p>
        </div>
        <button type="button" class="wx-text-button" data-w-action="ghCancelFlow">${text('取消', 'Cancel')}</button>
      </div>`;
    } else if (needsCid || (session?.status === 'failed' && session?.error)) {
      pendingHtml = `<div class="gh-flow-banner is-notice">
        <div class="gh-flow-main">
          <span class="gh-flow-kicker">${needsCid ? text('需要 OAuth Client ID 或快捷登录方式', 'OAuth Client ID or Quick Connect') : text('授权未完成', 'Authorization incomplete')}</span>
          <p class="gh-flow-sub">${esc(session.error || '')}</p>
        </div>
        <button type="button" class="wx-button" data-w-action="ghConfigure">${text('填写 --oauth-client-id', 'Configure Client ID')}</button>
      </div>`;
    }

    const toolsets = Array.isArray(gh.toolsets) ? gh.toolsets : ['context', 'repos', 'issues', 'pull_requests', 'actions'];
    const toolsetHtml = toolsets.map(ts => {
      const lbl = GITHUB_TOOLSET_LABELS[ts];
      return `<span class="gh-toolset-chip">${esc(lbl ? text(lbl.zh, lbl.en) : ts)}</span>`;
    }).join('');

    const actionsHtml = auth
      ? `<button type="button" class="wx-button primary" data-w-action="ghReconnect" ${busy ? 'disabled' : ''}>${text('重新连接 MCP', 'Reconnect MCP')}</button>
         <button type="button" class="wx-button" data-w-action="ghConfigure" ${busy ? 'disabled' : ''}>${icon('settings')}${text('端点与 Toolsets', 'Endpoint & Toolsets')}</button>
         <button type="button" class="wx-text-button danger-text" data-w-action="ghLogout" ${busy ? 'disabled' : ''}>${text('退出登录', 'Sign out')}</button>`
      : `<button type="button" class="wx-button primary" data-w-action="ghLoginPkce" ${busy ? 'disabled' : ''}>${icon('github')}${busy ? text('正在启动…', 'Starting…') : text('OAuth 2.1 浏览器登录', 'Sign in with OAuth 2.1')}</button>
         <button type="button" class="wx-button" data-w-action="ghLoginDevice" ${busy ? 'disabled' : ''}>${icon('key')}${text('Device Code 登录', 'Device Code Flow')}</button>
         ${gh.gh_cli_available ? `<button type="button" class="wx-button" data-w-action="ghLoginCli" ${busy ? 'disabled' : ''}>${icon('terminal')}${text('一键复用本机 gh 登录态', 'Use local gh auth')}</button>` : ''}
         <button type="button" class="wx-button" data-w-action="ghConfigure" ${busy ? 'disabled' : ''}>${icon('settings')}${text('端点与 OAuth 配置', 'Configure')}</button>`;

    return `<section class="gh-connector-wrap" aria-label="${text('官方 OAuth 连接器', 'Official OAuth Connectors')}">
      <div class="extension-results-label">${text('官方 OAuth 连接器 · 登录即操控', 'Official OAuth Connectors')} <span>MCP OAuth 2.1</span></div>
      <article class="extension-card gh-connector-card ${auth && connected ? 'is-connected' : ''}" data-gh-connector="official">
        <div class="gh-conn-head">
          <div class="gh-conn-identity">
            <span class="extension-mark gh-conn-mark">${icon('github')}</span>
            <div class="gh-conn-titles">
              <div class="gh-conn-title-row">
                <h2>GitHub Official MCP</h2>
                <span class="gh-proto-pill">${esc(methodLabel)}</span>
                ${gh.readonly ? `<span class="gh-proto-pill">${text('只读模式', 'Read-only')}</span>` : ''}
              </div>
              <p class="gh-conn-desc">${text('官方 github/github-mcp-server 集成：原生 OAuth 2.1 + PKCE 本地回调与 Device Code 兜底，支持远程托管端点 api.githubcopilot.com/mcp（免装二进制）与本地二进制。登录后 Agent 可直接操作代码仓库、Issues、PR 审阅/合并、GitHub Actions 日志与 Release。', 'Official github/github-mcp-server connector with native OAuth 2.1 + PKCE loopback, Device Code Flow fallback, and hosted api.githubcopilot.com/mcp endpoint. Operate repos, issues, PRs, Actions logs & Releases directly.')}</p>
            </div>
          </div>
          <div class="gh-conn-status-col">
            ${statusBadge}
          </div>
        </div>
        <div class="gh-conn-meta-row">
          <span class="gh-endpoint-chip" title="${esc(gh.endpoint || '')}">${icon(gh.mode === 'local' ? 'terminal' : 'globe')}<span>${esc(modeChip)}</span></span>
          <div class="gh-toolset-row" aria-label="${text('已启用能力集', 'Active toolsets')}">${toolsetHtml}</div>
          <a class="gh-repo-link" href="${esc(gh.repo_url || 'https://github.com/github/github-mcp-server')}" target="_blank" rel="noopener noreferrer">github-mcp-server ${icon('external')}</a>
        </div>
        ${pendingHtml}
        ${auth && !connected && gh.mcp_error ? `<div class="plugin-error">${esc(gh.mcp_error)}</div>` : ''}
        <div class="gh-conn-actions">${actionsHtml}</div>
      </article>
    </section>`;
  }

  function openGitHubMcpDialog() {
    const gh = state.githubMcp || {
      mode: 'remote',
      endpoint: 'https://api.githubcopilot.com/mcp',
      gh_host: 'https://github.com',
      oauth_client_id: '',
      toolsets: ['context', 'repos', 'issues', 'pull_requests', 'actions'],
      available_toolsets: ['context', 'repos', 'issues', 'pull_requests', 'actions', 'releases', 'code_security'],
      readonly: false,
      local_command: '',
      local_binary: '',
      local_binary_available: false,
      persist_token: true,
    };
    const chosenToolsets = new Set(Array.isArray(gh.toolsets) ? gh.toolsets : ['context', 'repos', 'issues', 'pull_requests', 'actions']);
    const availToolsets = Array.isArray(gh.available_toolsets) ? gh.available_toolsets : Object.keys(GITHUB_TOOLSET_LABELS);
    openDialog(text('配置 GitHub Official MCP', 'Configure GitHub Official MCP'), `
      <p class="dialog-description">${text('支持官方托管远程端点（https://api.githubcopilot.com/mcp，免安装本地二进制）或本地 github-mcp-server stdio 二进制。OAuth 令牌不会写入 mcp.json。', 'Use GitHub’s hosted remote endpoint (https://api.githubcopilot.com/mcp, zero local binary) or a local github-mcp-server binary. OAuth tokens are never written to mcp.json.')}</p>
      <form id="ghMcpConfigForm" class="workspace-form">
        <label>${text('运行模式', 'Server mode')}
          <select id="ghMcpMode">
            <option value="remote" ${gh.mode !== 'local' ? 'selected' : ''}>${text('官方托管远程端点（推荐 · api.githubcopilot.com/mcp）', 'Official Hosted Remote Endpoint (Recommended)')}</option>
            <option value="local" ${gh.mode === 'local' ? 'selected' : ''}>${text('本地官方 github-mcp-server 二进制（stdio / --oauth-client-id）', 'Local github-mcp-server Binary (stdio)')}</option>
          </select>
        </label>
        <label id="ghMcpEndpointWrap">${text('远程 MCP 端点 URL', 'Remote MCP Endpoint URL')}
          <input id="ghMcpEndpoint" type="url" value="${esc(gh.endpoint || 'https://api.githubcopilot.com/mcp')}" placeholder="https://api.githubcopilot.com/mcp">
          <small>${text('官方默认地址：https://api.githubcopilot.com/mcp（只读端点 /mcp/readonly）。', 'Official default: https://api.githubcopilot.com/mcp.')}</small>
        </label>
        <label id="ghMcpLocalWrap" hidden>${text('本地二进制路径（可选）', 'Local Binary Path (optional)')}
          <input id="ghMcpLocalCmd" spellcheck="false" value="${esc(gh.local_command || gh.local_binary || '')}" placeholder="github-mcp-server">
          <small>${gh.local_binary_available ? text(`已自动检测到本机二进制：${esc(gh.local_binary)}`, `Detected local binary: ${esc(gh.local_binary)}`) : text('留空则从 PATH 查找 github-mcp-server（可从 github.com/github/github-mcp-server/releases 下载）。', 'Leave blank to use github-mcp-server from PATH.')}</small>
        </label>
        <div class="workspace-form-columns">
          <label>${text('自定义 GitHub App Client ID（--oauth-client-id）', 'GitHub OAuth Client ID (--oauth-client-id)')}
            <input id="ghMcpClientId" spellcheck="false" maxlength="128" value="${esc(gh.oauth_client_id || '')}" placeholder="Ov23li...">
            <small>${text('用于自建 GitHub App / OAuth App 的 PKCE 本地回调与 Device Code Flow。', 'Used for PKCE loopback & Device Code Flow with your GitHub App / OAuth App.')}</small>
          </label>
          <label>${text('GitHub Host（--gh-host）', 'GitHub Host (--gh-host)')}
            <input id="ghMcpHost" type="url" value="${esc(gh.gh_host || 'https://github.com')}" placeholder="https://github.com">
            <small>${text('企业版 GHE 可填 https://your-ghe.example.com。', 'Set custom host for GitHub Enterprise Server.')}</small>
          </label>
        </div>
        <fieldset class="plugin-perm-fieldset" id="ghMcpToolsets">
          <legend>${text('启用工具集（X-MCP-Toolsets / --toolsets）', 'Enabled Toolsets (X-MCP-Toolsets / --toolsets)')}</legend>
          <div class="plugin-perm-checkboxes">${availToolsets.map(ts => {
            const lbl = GITHUB_TOOLSET_LABELS[ts];
            return `<label class="plugin-perm-option"><input type="checkbox" data-gh-toolset="${esc(ts)}" ${chosenToolsets.has(ts) ? 'checked' : ''}><span>${esc(lbl ? text(lbl.zh, lbl.en) : ts)}</span><code>${esc(ts)}</code></label>`;
          }).join('')}</div>
        </fieldset>
        <label class="workspace-checkbox"><input type="checkbox" id="ghMcpReadonly" ${gh.readonly ? 'checked' : ''}>${text('启用只读保护（X-MCP-Readonly: true，禁止 Agent 写入仓库/合并 PR）', 'Enable read-only mode (X-MCP-Readonly: true)')}</label>
        <label class="workspace-checkbox"><input type="checkbox" id="ghMcpPersist" ${gh.persist_token !== false ? 'checked' : ''}>${text('在隔离目录（0o600）保存登录态（取消勾选则仅在内存中持有令牌）', 'Persist token in isolated 0o600 store (uncheck for memory-only mode)')}</label>
      </form>`,
      `<span class="dialog-spacer"></span><button class="wx-button" data-w-action="closeDialog">${text('取消', 'Cancel')}</button><button class="wx-button primary" type="submit" form="ghMcpConfigForm">${text('保存并应用', 'Save & Apply')}</button>`,
      'ghMcpConfig'
    );
    const syncMode = () => {
      const local = $('ghMcpMode')?.value === 'local';
      if ($('ghMcpEndpointWrap')) $('ghMcpEndpointWrap').hidden = local;
      if ($('ghMcpLocalWrap')) $('ghMcpLocalWrap').hidden = !local;
    };
    if ($('ghMcpMode')) $('ghMcpMode').onchange = syncMode;
    syncMode();
    if ($('ghMcpConfigForm')) {
      $('ghMcpConfigForm').onsubmit = async event => {
        event.preventDefault();
        try {
          setDialogBusy(true);
          const toolsets = [...document.querySelectorAll('#ghMcpToolsets input[data-gh-toolset]:checked')].map(el => el.dataset.ghToolset);
          const payload = {
            mode: $('ghMcpMode').value,
            endpoint: $('ghMcpEndpoint').value.trim(),
            local_command: $('ghMcpLocalCmd').value.trim(),
            oauth_client_id: $('ghMcpClientId').value.trim(),
            gh_host: $('ghMcpHost').value.trim() || 'https://github.com',
            toolsets,
            readonly: Boolean($('ghMcpReadonly').checked),
            persist_token: Boolean($('ghMcpPersist').checked),
            reconnect: true,
          };
          const updated = await api('/api/mcp/github/configure', { method: 'POST', body: JSON.stringify(payload) });
          state.githubMcp = updated;
          ensureGitHubSelectedIfConnected(updated);
          await refresh();
          setDialogBusy(false);
          closeDialog();
          toast(text('GitHub MCP 配置已保存', 'GitHub MCP configuration saved'), 'ok');
        } catch (error) {
          setDialogBusy(false);
          throwIfDialogError(error);
        }
      };
    }
  }

  async function runGitHubAuthAction(kind) {
    if (state.githubBusy) return;
    state.githubBusy = true;
    renderResults();
    try {
      if (kind === 'pkce') {
        const res = await api('/api/mcp/github/auth/pkce', { method: 'POST', body: JSON.stringify({ open_browser: true }) });
        state.githubMcp = res.connector || state.githubMcp;
        if (res.status === 'pending') {
          startGitHubPoll();
          toast(text('已唤起浏览器进行 GitHub OAuth 2.1 + PKCE 授权', 'Opened browser for GitHub OAuth 2.1 + PKCE sign-in'), 'ok');
        } else if (res.status === 'needs_client_id') {
          toast(text('请先配置 --oauth-client-id，或点击「一键复用本机 gh 登录态」', 'Configure --oauth-client-id or use local gh auth'), 'warn');
        }
      } else if (kind === 'device') {
        const res = await api('/api/mcp/github/auth/device', { method: 'POST', body: JSON.stringify({ open_browser: true }) });
        state.githubMcp = res.connector || state.githubMcp;
        if (res.status === 'pending') {
          startGitHubPoll();
          toast(text(`设备码已生成：${res.user_code || ''}，请在浏览器确认授权`, `Device code ready: ${res.user_code || ''}`), 'ok');
        }
      } else if (kind === 'gh_cli') {
        const res = await api('/api/mcp/github/auth/gh-cli', { method: 'POST' });
        state.githubMcp = res.connector || state.githubMcp;
        ensureGitHubSelectedIfConnected(state.githubMcp);
        await refresh();
        const login = res.user?.login ? ` @${res.user.login}` : '';
        toast(text(`已通过本机 gh CLI 连接 GitHub MCP${login}`, `Connected GitHub MCP via local gh CLI${login}`), 'ok');
      } else if (kind === 'cancel') {
        stopGitHubPoll();
        state.githubMcp = await api('/api/mcp/github/auth/cancel', { method: 'POST' });
        toast(text('已取消 GitHub 授权流程', 'Cancelled GitHub sign-in'), 'ok');
      } else if (kind === 'logout') {
        stopGitHubPoll();
        state.githubMcp = await api('/api/mcp/github/logout', { method: 'POST' });
        state.selected = state.selected.filter(item => item !== 'github');
        savePlugins();
        await refresh();
        toast(text('已退出 GitHub MCP 并清除本地令牌', 'Signed out of GitHub MCP'), 'ok');
      } else if (kind === 'reconnect') {
        state.githubMcp = await api('/api/mcp/github/configure', { method: 'POST', body: JSON.stringify({ reconnect: true }) });
        ensureGitHubSelectedIfConnected(state.githubMcp);
        await refresh();
        toast(text('已重新连接 GitHub Official MCP', 'Reconnected GitHub Official MCP'), 'ok');
      }
    } catch (error) {
      toast(error.message, 'err');
    } finally {
      state.githubBusy = false;
      renderResults();
    }
  }

  function presetsSection() {
    const installed = new Set(state.plugins.map(p => p.name));
    return `<div class="plugin-presets-wrap"><div class="extension-results-label">${text('推荐插件模板', 'Recommended Plugin Templates')} <span>${PLUGIN_PRESETS.length}</span></div><div class="plugin-presets-grid">${PLUGIN_PRESETS.map(p => {
      const has = installed.has(p.name);
      return `<article class="extension-card preset-card" data-mark="${p.mark}"><div class="extension-card-top"><span class="extension-mark">${icon(p.mark)}</span><span class="extension-tag">${esc(text(p.tag, p.tagEn))}</span></div><h3>${esc(p.title)}</h3><p class="preset-desc">${esc(text(p.desc.zh, p.desc.en))}</p><div class="extension-card-bottom"><span class="preset-transport">${p.transport.toUpperCase()}</span><button class="wx-button ${has ? 'selected-button' : ''}" data-w-action="usePreset" data-preset="${esc(p.name)}" ${has ? 'disabled' : ''}>${has ? icon('check') + text('已添加', 'Added') : icon('plus') + text('一键配置', 'Configure')}</button></div></article>`;
    }).join('')}</div></div>`;
  }

  function renderResults() {
    window.ccodeSetGitHubStatus?.(state.githubMcp);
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
      const title = !empty ? text('没有匹配结果', 'No matching results')
        : plugins ? text('还没有插件', 'No plugins yet') : text('还没有技能', 'No skills yet');
      const detail = !empty ? text('更换关键词或清除筛选条件。', 'Change the search or clear your filters.')
        : plugins ? text('从下方模板开始，或添加信任的 MCP 服务。', 'Choose a template or add a trusted MCP server.')
          : text('导入已有技能，或创建可重复使用的工作流程。', 'Import a skill or create a reusable workflow.');
      const message = window.CCodeUI.emptyState(empty ? (plugins ? 'puzzle' : 'sparkles') : 'search', title, detail);
      const action = document.createElement('button');
      action.type = 'button';
      action.className = 'wx-button';
      action.dataset.wAction = !empty ? 'clearFilters' : plugins ? 'addPlugin' : 'newSkill';
      action.textContent = !empty ? text('清除筛选', 'Clear filters')
        : plugins ? text('添加插件', 'Add plugin') : text('新建技能', 'Create skill');
      message.append(action);
      results.replaceChildren(message);
      if (plugins && empty) {
        results.insertAdjacentHTML('afterbegin', githubConnectorSection());
        results.insertAdjacentHTML('beforeend', presetsSection());
      }
      return;
    }
    results.innerHTML = `${plugins ? githubConnectorSection() : ''}<div class="extension-results-label">${plugins ? text('已配置', 'Configured') : text('可用 Skills', 'Available Skills')} <span>${entries.length}</span>${!plugins ? `<button class="wx-text-button" data-w-action="autoSkill">${selectedSkill() ? text('切换为 AI 自主规划', 'Switch to AI planning') : text('当前：AI 自主规划', 'Current: AI planning')}</button>` : ''}</div><div class="extension-grid${plugins ? ' plugin-list' : ''}">${entries.map(entry => plugins ? pluginCard(entry) : skillCard(entry)).join('')}</div>${plugins ? presetsSection() : ''}`;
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
    const cfgVer = String(server.version || '1.0.0');
    const infoVer = String(server.server_info?.version || '');
    const verLabel = infoVer && infoVer !== cfgVer ? `v${cfgVer} · ${infoVer}` : `v${cfgVer}`;
    const verTitle = infoVer
      ? text(`配置版本 v${cfgVer} · 服务端报告 ${infoVer}`, `Config v${cfgVer} · Server reported ${infoVer}`)
      : `v${cfgVer}`;
    const perms = Array.isArray(server.permissions) ? server.permissions : [];
    const grantedSet = new Set(Array.isArray(server.granted_permissions) ? server.granted_permissions : []);
    const permChips = perms.length
      ? `<div class="plugin-perm-list" aria-label="${text('权限声明', 'Declared permissions')}">${perms.map(p => {
        const granted = server.enabled && (grantedSet.has(p) || p === 'read_only');
        return `<span class="plugin-perm-chip ${granted ? 'is-granted' : 'is-revoked'}" data-perm="${esc(p)}" title="${granted ? text('已授权', 'Granted') : text('未授权/已撤销', 'Not granted / revoked')}">${esc(permLabel(p))}</span>`;
      }).join('')}</div>`
      : '';
    const circuitOpen = Boolean(server.circuit_open || server.stats?.circuit_open);
    const historyCount = Array.isArray(server.version_history) ? server.version_history.length : 0;
    const statusClass = !server.enabled ? 'off' : circuitOpen ? 'circuit' : server.connected ? 'connected' : 'failed';
    const statusText = !server.enabled
      ? text('已停用', 'Disabled')
      : circuitOpen
        ? text('熔断保护中', 'Circuit open')
        : server.connected
          ? text('已连接', 'Connected')
          : server.error
            ? text('连接失败', 'Connection failed')
            : text('连接中', 'Connecting');
    const callCount = Number(server.stats?.call_count || 0);
    return `<article class="extension-card plugin-card ${selected ? 'is-selected' : ''} ${circuitOpen ? 'is-circuit-open' : ''}" data-plugin-card="${name}">
      <div class="extension-card-top"><span class="extension-mark">${markIcon}</span><span class="extension-tag">${badge}</span><span class="plugin-version-badge" title="${esc(verTitle)}">${esc(verLabel)}</span>${circuitOpen ? `<span class="plugin-circuit-badge" title="${text('连续错误触发熔断，请重连复位', 'Circuit breaker open; reconnect to reset')}">${text('熔断', 'Tripped')}</span>` : ''}<button class="extension-switch ${server.enabled ? 'is-on' : ''}" role="switch" aria-checked="${!!server.enabled}" aria-label="${text('启用插件', 'Enable plugin')} ${name}" data-w-action="togglePlugin" data-name="${name}" ${busy ? 'disabled' : ''}><span></span></button></div>
      <h2>${name}</h2><p class="plugin-endpoint" title="${esc(detail)}">${esc(detail)}</p>
      ${permChips}
      <div class="plugin-status ${statusClass}"><span></span>${busy ? text('正在处理…', 'Working…') : statusText}${server.connected ? `<span class="plugin-tool-count">· ${server.tool_count} ${text('个工具', 'tools')}</span>` : ''}${callCount > 0 ? `<span class="plugin-call-count">· ${callCount} ${text('次调用', 'calls')}</span>` : ''}</div>
      ${server.enabled && server.error ? `<div class="plugin-error">${esc(server.error)}</div>` : ''}
      <div class="extension-card-bottom">${isBuiltin ? `<span class="plugin-builtin-note">${text('对话中自动可用', 'Auto-active in chat')}</span>` : `<label class="plugin-use"><input type="checkbox" data-plugin-use="${name}" ${selected ? 'checked' : ''} ${!server.connected || circuitOpen || busy ? 'disabled' : ''}>${text('下次扫描使用', 'Use in next scan')}</label>`}<div class="plugin-actions"><button class="wx-text-button" data-w-action="pluginStats" data-name="${name}" title="${text('资源统计', 'Runtime stats')}" ${busy ? 'disabled' : ''}>${text('统计', 'Stats')}</button>${isBuiltin ? '' : `<button class="wx-text-button" data-w-action="upgradePlugin" data-name="${name}" ${busy ? 'disabled' : ''}>${text('升级', 'Upgrade')}</button>`}${!isBuiltin && historyCount > 0 ? `<button class="wx-text-button" data-w-action="rollbackPlugin" data-name="${name}" ${busy ? 'disabled' : ''}>${text('回滚', 'Rollback')}</button>` : ''}<button class="wx-text-button" data-w-action="reconnectPlugin" data-name="${name}" ${!server.enabled || busy ? 'disabled' : ''}>${text('重连', 'Reconnect')}</button>${isBuiltin ? '' : `<button class="wx-icon-button" data-w-action="editPlugin" data-name="${name}" title="${text('配置', 'Configure')}" aria-label="${text('配置', 'Configure')} ${name}" ${busy ? 'disabled' : ''}>${icon('settings')}</button>`}</div></div></article>`;
  }

  function skillCategoryLabel(skill) {
    const raw = String(skill.category || skill.tags?.[0] || '').toLowerCase();
    if (lang !== 'zh') return raw || '';
    const map = { office: '办公', recon: '信息收集', audit: '安全审计', attack: '深度扫描', ctf: 'CTF', fast: '快速', thorough: '全面', api: 'API', bounty: 'SRC', pdf: 'PDF', report: '报告' };
    return map[raw] || raw;
  }

  function skillCard(skill) {
    const enabled = skill.enabled !== false;
    const active = enabled && selectedSkill() === skill.id;
    const custom = skill.source === 'user';
    const busy = state.busy.has(`skill:${skill.id}`);
    const cat = skillCategoryLabel(skill);
    const ver = String(skill.version || '1.0.0');
    const builtInMarks = {office:'file', recon:'search', audit:'tasks', report:'chart',
      api:'code', pdf:'file', fast:'activity', thorough:'layers', ctf:'terminal'};
    const mark = custom && skill.icon && !/^[\w-]+$/.test(String(skill.icon))
      ? `<span class="extension-mark-emoji" aria-hidden="true">${esc(skill.icon)}</span>`
      : icon(builtInMarks[skill.category] || 'sparkles');
    return `<article class="extension-card skill-card ${active ? 'is-selected' : ''} ${enabled ? '' : 'is-disabled'}" data-skill-card="${esc(skill.id)}">
      <div class="extension-card-top"><span class="extension-mark">${mark}</span><span class="extension-tag">${custom ? text('自定义', 'Custom') : text('内置', 'Built-in')}</span><span class="plugin-version-badge">v${esc(ver)}</span>${active ? `<span class="extension-selected">${icon('check')}${text('已选择', 'Selected')}</span>` : ''}<button class="extension-switch ${enabled ? 'is-on' : ''}" role="switch" aria-checked="${enabled}" aria-label="${text('启用 Skill', 'Enable Skill')} ${esc(skill.name)}" data-w-action="toggleSkill" data-id="${esc(skill.id)}" ${busy ? 'disabled' : ''}><span></span></button></div>
      <h2>${esc(skill.name)}</h2><p class="skill-description" title="${esc(skill.description || '')}">${esc(skill.description || text('可复用的工具执行流程', 'A reusable tool workflow'))}</p>
      <div class="skill-meta"><span>${skill.step_count} ${text('个步骤', 'steps')}</span>${skill.estimated_minutes ? `<span>·</span><span>~${skill.estimated_minutes} min</span>` : ''}${!enabled ? `<span class="skill-disabled-tag">${text('已停用', 'Disabled')}</span>` : ''}${cat ? `<span class="skill-category">${esc(cat)}</span>` : ''}</div>
      <div class="extension-card-bottom"><button class="wx-text-button" data-w-action="skillDetails" data-id="${esc(skill.id)}">${text('查看步骤', 'View steps')}${icon('arrow')}</button><button class="wx-button ${active ? 'selected-button' : ''}" data-w-action="selectSkill" aria-pressed="${active}" data-id="${esc(skill.id)}" ${!enabled ? 'disabled' : ''}>${active ? text('取消选择', 'Deselect') : text('使用 Skill', 'Use Skill')}</button></div></article>`;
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

  function renderPreflightHtml(result) {
    const checks = Array.isArray(result?.checks) ? result.checks : [];
    const warnings = Array.isArray(result?.warnings) ? result.warnings : [];
    const ok = Boolean(result?.ok);
    return `<div class="preflight-summary ${ok ? 'is-ok' : 'is-fail'}">${ok ? icon('check') : icon('close')}<span>${ok ? text('依赖预检通过，可以安全连接', 'Preflight passed — ready to connect') : text('依赖预检未通过，请先补齐缺失项', 'Preflight failed — missing dependencies')}</span></div>
      <ul class="preflight-check-list">${checks.map(c => `<li class="preflight-check-row ${c.ok ? 'is-ok' : 'is-fail'}"><span class="pf-mark">${c.ok ? '✓' : '✗'}</span><span class="pf-kind">${esc(c.kind || '')}</span><strong>${esc(c.name || '')}</strong><small>${esc(c.detail || '')}</small></li>`).join('')}</ul>
      ${warnings.length ? `<div class="preflight-warnings">${warnings.map(w => `<p>⚠ ${esc(w)}</p>`).join('')}</div>` : ''}`;
  }

  function renderStatsHtml(stats) {
    const alive = Boolean(stats?.alive ?? stats?.connected);
    const circuit = Boolean(stats?.circuit_open);
    const stderrLines = Array.isArray(stats?.stderr_tail) ? stats.stderr_tail : [];
    return `<div class="plugin-stats-grid">
        <div class="stat-cell"><span>${text('运行状态', 'Status')}</span><strong class="${circuit ? 'is-warn' : alive ? 'is-ok' : 'is-fail'}">${circuit ? text('熔断保护中', 'Circuit open') : alive ? text('运行中', 'Alive') : text('未运行', 'Stopped')}</strong></div>
        <div class="stat-cell"><span>${text('版本', 'Version')}</span><strong>v${esc(stats?.version || '1.0.0')}</strong></div>
        <div class="stat-cell"><span>PID</span><strong>${stats?.pid != null ? esc(stats.pid) : '—'}</strong></div>
        <div class="stat-cell"><span>${text('内存占用', 'Memory')}</span><strong>${esc(formatBytes(stats?.memory_bytes))}</strong></div>
        <div class="stat-cell"><span>${text('运行时长', 'Uptime')}</span><strong>${esc(formatUptime(stats?.uptime_s))}</strong></div>
        <div class="stat-cell"><span>${text('调用 / 错误', 'Calls / Errors')}</span><strong>${Number(stats?.call_count || 0)} / ${Number(stats?.error_count || 0)}</strong></div>
        <div class="stat-cell"><span>${text('平均延迟', 'Avg Latency')}</span><strong>${Number(stats?.avg_latency_ms || 0).toFixed(1)} ms</strong></div>
        <div class="stat-cell"><span>P95 ${text('延迟', 'Latency')}</span><strong>${Number(stats?.p95_latency_ms || 0).toFixed(1)} ms</strong></div>
      </div>
      ${stats?.last_error ? `<div class="plugin-error"><strong>${text('最近错误：', 'Last error: ')}</strong>${esc(stats.last_error)}</div>` : ''}
      <div class="plugin-stderr-section"><div class="plugin-stderr-header">${text('最近标准错误输出 (stderr ring buffer)', 'Recent stderr output (ring buffer)')}<span>${stderrLines.length} ${text('行', 'lines')}</span></div><pre class="plugin-stderr-box">${stderrLines.length ? esc(stderrLines.join('\n')) : esc(text('（暂无 stderr 输出）', '(no stderr output)'))}</pre></div>`;
  }

  function _collectPluginFormPayload(formPrefix = 'pluginEditor') {
    const envRaw = $(`${formPrefix}Env`)?.value || '{}';
    const env = JSON.parse(envRaw);
    if (!env || Array.isArray(env) || typeof env !== 'object' || Object.values(env).some(value => typeof value !== 'string')) {
      throw new Error(text('环境变量需要是字符串键值组成的 JSON 对象。', 'Environment variables must be a JSON object with string values.'));
    }
    const http = $(`${formPrefix}Transport`).value === 'http';
    const permissions = [...document.querySelectorAll(`#${formPrefix}Permissions input[data-plugin-perm]:checked`)].map(el => el.dataset.pluginPerm);
    const body = {
      name: $(`${formPrefix}Name`).value.trim(),
      version: ($(`${formPrefix}Version`)?.value || '1.0.0').trim() || '1.0.0',
      permissions,
      env,
    };
    const enabledEl = $(`${formPrefix}Enabled`);
    if (enabledEl) body.enabled = enabledEl.checked;
    if (http) body.url = $(`${formPrefix}Url`).value.trim();
    else body.command_line = $(`${formPrefix}Command`).value.trim();
    return body;
  }

  async function runFormPreflight(formPrefix = 'pluginEditor') {
    const box = $(`${formPrefix}PreflightResult`);
    if (!box) return;
    try {
      const payload = _collectPluginFormPayload(formPrefix);
      box.hidden = false;
      box.innerHTML = `<div class="preflight-loading">${text('正在执行依赖预检…', 'Running dependency preflight…')}</div>`;
      const res = await api('/api/mcp/preflight', { method: 'POST', body: JSON.stringify(payload) });
      box.innerHTML = renderPreflightHtml(res);
    } catch (error) {
      box.hidden = false;
      box.innerHTML = `<div class="preflight-summary is-fail">${icon('close')}<span>${esc(error.message)}</span></div>`;
    }
  }

  function _permissionCheckboxesHtml(formPrefix, selectedPerms = []) {
    const chosen = new Set(Array.isArray(selectedPerms) ? selectedPerms : []);
    return `<fieldset class="plugin-perm-fieldset" id="${formPrefix}Permissions"><legend>${text('权限声明（用于沙箱兼容性校验）', 'Declared permissions (enforced by sandbox mode)')}</legend><div class="plugin-perm-checkboxes">${PLUGIN_PERM_OPTIONS.map(p => `<label class="plugin-perm-option"><input type="checkbox" data-plugin-perm="${p}" ${chosen.has(p) ? 'checked' : ''}><span>${esc(permLabel(p))}</span><code>${p}</code></label>`).join('')}</div></fieldset>`;
  }

  function pluginEditor(server = null) {
    const isEdit = !!(server && !server._isNewPreset);
    const command = server?.command ? [server.command, ...(server.args || [])].map(value => /^[\w./:@=-]+$/.test(value) ? value : `'${value.replace(/'/g, `'"'"'`)}'`).join(' ') : '';
    openDialog(isEdit ? text('配置插件', 'Configure plugin') : text('添加 MCP 插件', 'Add MCP plugin'), `
      <form id="pluginEditorForm" class="workspace-form">
        <div class="workspace-form-columns">
          <label>${text('名称', 'Name')}<input id="pluginEditorName" required pattern="[a-zA-Z0-9][a-zA-Z0-9_.-]*" maxlength="64" placeholder="my-tools" value="${esc(server?.name || '')}" ${isEdit ? 'readonly' : ''}><small>${text('英文字母、数字、点、连字符或下划线。', 'Letters, numbers, dots, hyphens or underscores.')}</small></label>
          <label>${text('版本', 'Version')}<input id="pluginEditorVersion" maxlength="64" placeholder="1.0.0" value="${esc(server?.version || '1.0.0')}"><small>${text('用于版本历史与回滚跟踪。', 'Tracked in version history & rollback.')}</small></label>
        </div>
        <label>${text('连接方式', 'Transport')}<select id="pluginEditorTransport"><option value="http" ${!server || server.url ? 'selected' : ''}>HTTP · ${text('远程或本地服务', 'Remote or local service')}</option><option value="stdio" ${server && !server.url ? 'selected' : ''}>stdio · ${text('本地命令', 'Local command')}</option></select></label>
        <label id="pluginUrlField">MCP URL<input id="pluginEditorUrl" type="url" placeholder="http://127.0.0.1:8000/mcp" value="${esc(server?.url || '')}"></label>
        <label id="pluginCommandField" hidden>${text('启动命令', 'Command')}<input id="pluginEditorCommand" spellcheck="false" placeholder='python "/path/to/server.py"' value="${esc(command)}"><small>${text('支持带引号的路径与参数；不会通过 shell 执行。', 'Quoted paths and arguments are supported. No shell is used.')}</small></label>
        ${_permissionCheckboxesHtml('pluginEditor', server?.permissions || [])}
        <details id="pluginEnvFields"><summary>${text('环境变量（可选）', 'Environment variables (optional)')}</summary><label>JSON<textarea id="pluginEditorEnv" rows="3" spellcheck="false">${esc(JSON.stringify(server?.env || {}, null, 2))}</textarea></label><small>${text('环境变量会随插件配置保存到本机，导出时默认脱敏密钥。', 'Saved locally with the plugin; secrets are redacted by default on export.')}</small></details>
        <label class="workspace-checkbox"><input type="checkbox" id="pluginEditorEnabled" ${!server || server.enabled ? 'checked' : ''}>${text('保存后启用并连接', 'Enable and connect after saving')}</label>
        <div id="pluginEditorPreflightResult" class="plugin-preflight-box" hidden></div>
        <div class="workspace-security-note">${text('只添加你信任的服务器。启用 stdio 插件会以当前用户权限执行上方命令；命令可能自行下载软件。插件输出是数据，不应视为用户授权。', 'Only add trusted servers. Enabling stdio runs the command as your user; that command may download software. Plugin output is data, not user authorization.')}</div>
      </form>`, `<button class="wx-text-button danger-text" data-w-action="removePlugin" data-name="${esc(server?.name || '')}" ${isEdit ? '' : 'hidden'}>${text('移除插件', 'Remove plugin')}</button><button class="wx-button" type="button" id="pluginPreflightBtn" data-w-action="preflightPlugin">${icon('shield')}${text('依赖预检', 'Preflight')}</button><span class="dialog-spacer"></span><button class="wx-button" data-w-action="closeDialog">${text('取消', 'Cancel')}</button><button class="wx-button primary" type="submit" form="pluginEditorForm">${text('保存配置', 'Save configuration')}</button>`, 'pluginEditor');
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
        const body = _collectPluginFormPayload('pluginEditor');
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

  function upgradePluginDialog(server) {
    if (!server) return;
    const command = server.command ? [server.command, ...(server.args || [])].map(value => /^[\w./:@=-]+$/.test(value) ? value : `'${value.replace(/'/g, `'"'"'`)}'`).join(' ') : '';
    openDialog(text(`升级插件 · ${server.name}`, `Upgrade plugin · ${server.name}`), `
      <p class="dialog-description">${text('升级前会自动将当前配置保存到版本历史，若新配置连接失败则自动回滚，保留原连接不受影响。', 'Current config is snapshotted to version history first. If the candidate fails to connect, ccode automatically rolls back.')}</p>
      <form id="pluginUpgradeForm" class="workspace-form">
        <div class="workspace-form-columns">
          <label>${text('名称', 'Name')}<input id="pluginUpgradeName" value="${esc(server.name)}" readonly></label>
          <label>${text('新版本号', 'New version')}<input id="pluginUpgradeVersion" required maxlength="64" value="${esc(server.version || '1.0.0')}"></label>
        </div>
        <label>${text('连接方式', 'Transport')}<select id="pluginUpgradeTransport"><option value="http" ${server.url ? 'selected' : ''}>HTTP</option><option value="stdio" ${!server.url ? 'selected' : ''}>stdio</option></select></label>
        <label id="pluginUpgradeUrlField">MCP URL<input id="pluginUpgradeUrl" type="url" value="${esc(server.url || '')}"></label>
        <label id="pluginUpgradeCommandField" hidden>${text('启动命令', 'Command')}<input id="pluginUpgradeCommand" spellcheck="false" value="${esc(command)}"></label>
        ${_permissionCheckboxesHtml('pluginUpgrade', server.permissions || [])}
        <details id="pluginUpgradeEnvFields"><summary>${text('环境变量（可选）', 'Environment variables (optional)')}</summary><label>JSON<textarea id="pluginUpgradeEnv" rows="3" spellcheck="false">${esc(JSON.stringify(server.env || {}, null, 2))}</textarea></label></details>
        <div id="pluginUpgradePreflightResult" class="plugin-preflight-box" hidden></div>
      </form>`, `<button class="wx-button" type="button" data-w-action="preflightUpgrade">${icon('shield')}${text('依赖预检', 'Preflight')}</button><span class="dialog-spacer"></span><button class="wx-button" data-w-action="closeDialog">${text('取消', 'Cancel')}</button><button class="wx-button primary" type="submit" form="pluginUpgradeForm">${text('验证并升级', 'Verify & Upgrade')}</button>`, 'pluginUpgrade');
    const syncTransport = () => {
      const http = $('pluginUpgradeTransport').value === 'http';
      $('pluginUpgradeUrlField').hidden = !http; $('pluginUpgradeUrl').required = http;
      $('pluginUpgradeCommandField').hidden = http; $('pluginUpgradeCommand').required = !http;
      $('pluginUpgradeEnvFields').hidden = http;
    };
    $('pluginUpgradeTransport').onchange = syncTransport;
    syncTransport();
    $('pluginUpgradeForm').onsubmit = async event => {
      event.preventDefault();
      try {
        const body = _collectPluginFormPayload('pluginUpgrade');
        delete body.name;
        setDialogBusy(true);
        await api(`/api/mcp/servers/${encodeURIComponent(server.name)}/upgrade`, { method: 'POST', body: JSON.stringify(body) });
        await refresh();
        setDialogBusy(false); closeDialog();
        toast(text(`插件 ${server.name} 已升级至 v${body.version}`, `Upgraded ${server.name} to v${body.version}`), 'ok');
      } catch (error) { setDialogBusy(false); throwIfDialogError(error); }
    };
  }

  function rollbackPluginDialog(server) {
    if (!server) return;
    const history = [...(server.version_history || [])].reverse();
    if (!history.length) {
      toast(text('该插件暂无历史版本可回滚', 'No version history available to roll back'), 'err');
      return;
    }
    openDialog(text(`回滚插件 · ${server.name}`, `Rollback plugin · ${server.name}`), `
      <p class="dialog-description">${text(`当前版本 v${server.version || '1.0.0'}。选择一个历史快照以原子恢复配置并重连：`, `Current version v${server.version || '1.0.0'}. Pick a previous snapshot to restore atomically:`)}</p>
      <div class="workspace-picker-list">${history.map((snap, idx) => `<label class="workspace-picker-row"><input type="radio" name="rollbackTarget" value="${esc(snap.version)}" ${idx === 0 ? 'checked' : ''}><span><strong>v${esc(snap.version)}</strong><small>${esc(snap.url || [snap.command, ...(snap.args || [])].join(' '))}</small></span><em>${snap.saved_at ? new Date(snap.saved_at * 1000).toLocaleString() : ''}</em></label>`).join('')}</div>`,
      `<span class="dialog-spacer"></span><button class="wx-button" data-w-action="closeDialog">${text('取消', 'Cancel')}</button><button class="wx-button primary" id="pluginRollbackConfirm">${text('确认回滚', 'Confirm rollback')}</button>`, 'pluginRollback');
    $('pluginRollbackConfirm').onclick = async () => {
      try {
        const picked = document.querySelector('input[name="rollbackTarget"]:checked')?.value || null;
        setDialogBusy(true);
        await api(`/api/mcp/servers/${encodeURIComponent(server.name)}/rollback`, { method: 'POST', body: JSON.stringify({ target_version: picked }) });
        await refresh();
        setDialogBusy(false); closeDialog();
        toast(text(`已回滚 ${server.name} 至 v${picked || '上一版本'}`, `Rolled back ${server.name}`), 'ok');
      } catch (error) { setDialogBusy(false); throwIfDialogError(error); }
    };
  }

  async function openPluginStats(name) {
    openDialog(text(`资源统计 · ${name}`, `Runtime Stats · ${name}`), `<div id="pluginStatsBody" class="extension-loading">${text('正在读取运行指标…', 'Loading runtime metrics…')}</div>`,
      `<button class="wx-button" id="pluginStatsRefresh">${text('刷新指标', 'Refresh')}</button><button class="wx-button" data-w-action="reconnectPlugin" data-name="${esc(name)}">${text('重连 / 复位熔断', 'Reconnect / Reset')}</button><span class="dialog-spacer"></span><button class="wx-button primary" data-w-action="closeDialog">${text('关闭', 'Close')}</button>`, 'pluginStats');
    const load = async () => {
      try {
        const data = await api(`/api/mcp/servers/${encodeURIComponent(name)}/stats`);
        const body = $('pluginStatsBody');
        if (body) body.innerHTML = renderStatsHtml(data.stats || data);
      } catch (error) { throwIfDialogError(error); }
    };
    $('pluginStatsRefresh').onclick = load;
    await load();
  }

  async function exportPlugins() {
    const bundle = await api('/api/mcp/export?redact_secrets=true');
    downloadJsonFile('ccode-mcp-plugins.json', bundle);
    toast(text(`已导出 ${bundle.count ?? (bundle.servers || []).length} 个插件配置（密钥已脱敏）`, `Exported ${bundle.count ?? (bundle.servers || []).length} plugin configs (secrets redacted)`), 'ok');
  }

  async function importPluginsFile(file) {
    if (!file) return;
    try {
      if (file.size > 512 * 1024) throw new Error(text('配置文件不能超过 512 KB', 'Config file must be smaller than 512 KB'));
      const data = JSON.parse(await file.text());
      const servers = Array.isArray(data) ? data : data.servers || [];
      if (!Array.isArray(servers) || !servers.length) throw new Error(text('需要包含 servers 数组的 MCP 配置 JSON。', 'Expected a JSON bundle with a non-empty servers array.'));
      openDialog(text('导入插件配置', 'Import plugin configs'), `
        <p class="dialog-description">${text('导入前请确认来源。同名插件会自动备份旧版本至历史记录，已脱敏的密钥将保留本地原值。', 'Review the bundle before importing. Matching plugins snapshot their previous config; redacted secrets preserve existing local values.')}</p>
        <ul class="skill-import-preview">${servers.map(s => `<li><strong>${esc(s.name || '?')}</strong><code>v${esc(s.version || '1.0.0')}</code><span>${esc(s.url || s.command || '')}</span></li>`).join('')}</ul>
        <label class="workspace-checkbox"><input type="checkbox" id="pluginImportMerge" checked>${text('合并导入（保留未在文件中的现有插件）', 'Merge import (keep existing plugins not in file)')}</label>`,
        `<button class="wx-button" data-w-action="closeDialog">${text('取消', 'Cancel')}</button><button class="wx-button primary" id="pluginImportConfirm">${text('确认导入', 'Import')}</button>`, 'pluginImport');
      $('pluginImportConfirm').onclick = async () => {
        try {
          setDialogBusy(true);
          const merge = Boolean($('pluginImportMerge')?.checked);
          const res = await api('/api/mcp/import', { method: 'POST', body: JSON.stringify({ servers, merge, connect: true }) });
          await refresh();
          setDialogBusy(false); closeDialog();
          toast(text(`已导入：新增 ${(res.added || []).length}，更新 ${(res.updated || []).length}`, `Imported: ${(res.added || []).length} added, ${(res.updated || []).length} updated`), 'ok');
        } catch (error) { setDialogBusy(false); throwIfDialogError(error); }
      };
    } catch (error) { toast(text('导入失败：', 'Import failed: ') + error.message, 'err'); }
  }

  async function toggleSkill(id) {
    const key = `skill:${id}`;
    if (state.busy.has(key)) return;
    const skill = state.skills.find(item => item.id === id);
    if (!skill) return;
    const nextEnabled = skill.enabled === false;
    state.busy.add(key); renderResults();
    try {
      await api(`/api/skills/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify({ enabled: nextEnabled }) });
      if (!nextEnabled && selectedSkill() === id) chooseSkill('', false);
      await refresh();
      toast(nextEnabled ? text('Skill 已启用', 'Skill enabled') : text('Skill 已停用', 'Skill disabled'), 'ok');
    } catch (error) { toast(error.message, 'err'); }
    finally { state.busy.delete(key); renderResults(); }
  }

  async function exportAllSkills() {
    const hasCustom = state.skills.some(s => s.source === 'user');
    const includeBuiltin = state.filter !== 'user' && !hasCustom;
    const bundle = await api(`/api/skills/export?include_builtin=${includeBuiltin ? 'true' : 'false'}`);
    downloadJsonFile('ccode-skills.json', bundle);
    toast(text(`已导出 ${bundle.count ?? (bundle.skills || []).length} 个 Skills`, `Exported ${bundle.count ?? (bundle.skills || []).length} Skills`), 'ok');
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
      <div class="workspace-form-columns"><label>${text('描述', 'Description')}<input id="skillEditorDescription" value="${esc(skill?.description || '')}" maxlength="500" placeholder="${text('这个 Skill 会做什么？', 'What does this Skill do?')}"></label><label>${text('版本', 'Version')}<input id="skillEditorVersion" value="${esc(skill?.version || '1.0.0')}" maxlength="64" placeholder="1.0.0"></label></div>
      <label>${text('步骤（JSON 数组）', 'Steps (JSON array)')}<textarea id="skillEditorSteps" rows="9" spellcheck="false" required>${esc(JSON.stringify(skill?.steps || [{tool: 'note', message: 'Describe your authorized workflow here', reason: 'Summary'}], null, 2))}</textarea><small>${text('每步需要 tool，可包含 path、method、reason、optional。仅使用已有工具，不会自动安装软件。', 'Each step needs a tool; optional fields include path, method, reason and optional. Use existing tools; nothing is installed automatically.')}</small></label>
      <label>${text('附加说明（可选）', 'Additional guidance (optional)')}<textarea id="skillEditorPrompt" rows="2">${esc(skill?.prompt || '')}</textarea></label>
    </form>`, `<span class="dialog-spacer"></span><button class="wx-button" data-w-action="closeDialog">${text('取消', 'Cancel')}</button><button class="wx-button primary" type="submit" form="skillEditorForm">${text('保存 Skill', 'Save Skill')}</button>`, 'skillEditor');
    $('skillEditorForm').onsubmit = async event => {
      event.preventDefault();
      try {
        const steps = JSON.parse($('skillEditorSteps').value);
        const entry = {...skill, id: $('skillEditorId').value.trim(), name: $('skillEditorName').value.trim(), version: ($('skillEditorVersion')?.value || '1.0.0').trim() || '1.0.0', description: $('skillEditorDescription').value.trim(), prompt: $('skillEditorPrompt').value.trim(), steps};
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

  function isPersistentSearch() {
    return document.body?.dataset?.chromeStyle !== 'classic';
  }

  function syncSearchBoxState() {
    const box = $('threadSearchBox');
    const input = $('threadSearchInput');
    if (!box || !input) return;
    box.classList.toggle('has-value', Boolean(input.value.trim()));
  }

  function searchThreads() {
    const box = $('threadSearchBox'); box.hidden = false;
    document.querySelector('.app').classList.remove('sidebar-hidden');
    if (innerWidth <= 800) openSidebar();
    $('wsSearch').setAttribute('aria-expanded', 'true');
    syncSearchBoxState();
    $('threadSearchInput').focus();
    $('threadSearchInput').select?.();
  }

  let threadSearchTimer;
  function flushThreadSearch() {
    clearTimeout(threadSearchTimer);
    threadSearchTimer = null;
    syncSearchBoxState();
    renderThreadList();
  }
  function closeThreadSearch() {
    clearTimeout(threadSearchTimer);
    threadSearchTimer = null;
    const box = $('threadSearchBox');
    const input = $('threadSearchInput');
    const hadValue = Boolean(input?.value);
    if (!isPersistentSearch()) {
      if (box.hidden) return false;
      box.hidden = true;
      $('wsSearch').setAttribute('aria-expanded', 'false');
    } else if (!hadValue) {
      return false;
    }
    if (input) input.value = '';
    syncSearchBoxState();
    return true;
  }

  window.CCodeWorkspace = {
    fillIcons,
    show,
    refresh,
    searchThreads,
    closeThreadSearch,
    removePlugin,
    selectedPlugins: () => [...state.selected],
    _v25: {
      pluginCard,
      skillCard,
      renderPreflightHtml,
      renderStatsHtml,
      renderPage,
      pluginEditor,
      upgradePluginDialog,
      rollbackPluginDialog,
      openPluginStats,
      toggleSkill,
      exportPlugins,
      exportAllSkills,
      githubConnectorSection,
      openGitHubMcpDialog,
      state,
    },
  };

  document.addEventListener('DOMContentLoaded', () => {
    // Don't wait for the full plugins page to load before decorating the welcome view.
    if (window.ccodeSetGitHubStatus) api('/api/mcp/github/status').then(gh => {
      if (!state.githubMcp) {
        state.githubMcp = gh;
        window.ccodeSetGitHubStatus(gh);
      }
    }).catch(() => {});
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
      syncSearchBoxState();
      if (event.isComposing) return;
      if (!event.target.value.trim()) return flushThreadSearch();
      threadSearchTimer = setTimeout(flushThreadSearch, 100);
    };
    $('threadSearchInput').oninput = scheduleSearch;
    $('threadSearchInput').addEventListener('compositionend', scheduleSearch);
    syncSearchBoxState();
    $('threadSearchClose').onclick = () => {
      if (!closeThreadSearch()) return;
      renderThreadList();
      if (isPersistentSearch()) $('threadSearchInput').focus();
      else $('wsSearch').focus();
    };
    $('skillImportInput').onchange = event => { importFile(event.target.files[0]); event.target.value = ''; };
    if ($('pluginImportInput')) {
      $('pluginImportInput').onchange = event => { importPluginsFile(event.target.files[0]); event.target.value = ''; };
    }
    dialog().addEventListener('cancel', event => { event.preventDefault(); closeDialog(); });
    dialog().addEventListener('click', event => { if (event.target === dialog()) { const rect = dialog().getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) closeDialog(); } });
    $('sidebar').addEventListener('keydown', event => {
      if ($('threadSearchBox').hidden || event.isComposing || event.keyCode === 229) return;
      const input = $('threadSearchInput');
      const fromInput = event.target === input;
      if (event.key === 'Escape') {
        if (input?.value.trim() || !isPersistentSearch()) {
          event.preventDefault();
          event.stopPropagation();
          $('threadSearchClose').click();
        } else if (fromInput) {
          event.preventDefault();
          input.blur();
        }
        return;
      }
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
        case 'clearFilters': {
          state.query = '';
          const search = $('extensionSearch');
          search.value = '';
          $('extensionView').querySelector('[data-w-filter="all"]').click();
          search.focus();
          break;
        }
        case 'refresh': await refresh(); break;
        case 'addPlugin': pluginEditor(); break;
        case 'usePreset': {
          const preset = PLUGIN_PRESETS.find(p => p.name === button.dataset.preset);
          if (preset?.name === 'github') {
            openGitHubMcpDialog();
            break;
          }
          if (preset) pluginEditor({ name: preset.name, url: preset.url || '', command: preset.command || '', args: preset.args || [], version: preset.version || '1.0.0', permissions: preset.permissions || [], enabled: true, _isNewPreset: true });
          break;
        }
        case 'ghLoginPkce': await runGitHubAuthAction('pkce'); break;
        case 'ghLoginDevice': await runGitHubAuthAction('device'); break;
        case 'ghLoginCli': await runGitHubAuthAction('gh_cli'); break;
        case 'ghCancelFlow': await runGitHubAuthAction('cancel'); break;
        case 'ghLogout': await runGitHubAuthAction('logout'); break;
        case 'ghReconnect': await runGitHubAuthAction('reconnect'); break;
        case 'ghConfigure': openGitHubMcpDialog(); break;
        case 'ghCopyCode': {
          const code = button.dataset.id || '';
          if (code && navigator?.clipboard?.writeText) {
            await navigator.clipboard.writeText(code);
            toast(text(`已复制设备码 ${code}`, `Copied device code ${code}`), 'ok');
          }
          break;
        }
        case 'editPlugin': pluginEditor(state.plugins.find(server => server.name === name)); break;
        case 'upgradePlugin': upgradePluginDialog(state.plugins.find(server => server.name === name)); break;
        case 'rollbackPlugin': rollbackPluginDialog(state.plugins.find(server => server.name === name)); break;
        case 'pluginStats': await openPluginStats(name); break;
        case 'preflightPlugin': await runFormPreflight('pluginEditor'); break;
        case 'preflightUpgrade': await runFormPreflight('pluginUpgrade'); break;
        case 'exportPlugins': await exportPlugins(); break;
        case 'importPlugins': $('pluginImportInput')?.click(); break;
        case 'togglePlugin': await mutatePlugin(name, 'toggle'); break;
        case 'reconnectPlugin': await mutatePlugin(name, 'reconnect'); break;
        case 'removePlugin': await removePlugin(name); break;
        case 'toggleSkill': await toggleSkill(id); break;
        case 'exportAllSkills': await exportAllSkills(); break;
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
