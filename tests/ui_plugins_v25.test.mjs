import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const workspaceSrc = fs.readFileSync(new URL('../src/ccode/static/workspace.js', import.meta.url), 'utf8');
const i18nSrc = fs.readFileSync(new URL('../src/ccode/static/i18n.js', import.meta.url), 'utf8');
const htmlSrc = fs.readFileSync(new URL('../src/ccode/static/index.html', import.meta.url), 'utf8');
const cssSrc = fs.readFileSync(new URL('../src/ccode/static/workspace.css', import.meta.url), 'utf8');

function createWorkspaceHarness(fetchHandler) {
  const elements = {};
  const makeEl = (id = '') => {
    const el = {
      id,
      innerHTML: '',
      textContent: '',
      value: '',
      hidden: false,
      checked: false,
      disabled: false,
      open: false,
      dataset: {},
      classList: {
        _set: new Set(),
        add(c) { this._set.add(c); },
        remove(c) { this._set.delete(c); },
        toggle(c, v) { if (v === undefined) { this._set.has(c) ? this._set.delete(c) : this._set.add(c); } else { v ? this._set.add(c) : this._set.delete(c); } },
        contains(c) { return this._set.has(c); },
      },
      setAttribute() {},
      removeAttribute() {},
      addEventListener() {},
      dispatchEvent() {},
      focus() {},
      click() {},
      showModal() { this.open = true; },
      close() { this.open = false; },
      querySelector() { return null; },
      querySelectorAll() { return []; },
    };
    if (id) elements[id] = el;
    return el;
  };

  makeEl('extensionView');
  makeEl('extensionResults');
  makeEl('workspaceDialog');
  makeEl('workspaceDialogError');
  makeEl('playbookSelect');
  makeEl('composerSkill');
  makeEl('composerSkillLabel');
  makeEl('clearComposerSkill');
  makeEl('composerPlugins');
  makeEl('composerPluginLabel');
  makeEl('workspaceThreadTitle');
  makeEl('pluginImportInput');
  makeEl('skillImportInput');
  makeEl('pluginStatsBody');
  makeEl('pluginStatsRefresh');
  makeEl('pluginEditorForm');
  makeEl('pluginEditorTransport');
  makeEl('pluginUrlField');
  makeEl('pluginEditorUrl');
  makeEl('pluginCommandField');
  makeEl('pluginEditorCommand');
  makeEl('pluginEnvFields');
  makeEl('pluginEditorEnv');
  makeEl('pluginEditorName');
  makeEl('pluginEditorVersion');
  makeEl('pluginEditorEnabled');
  makeEl('pluginEditorPreflightResult');
  makeEl('pluginRollbackConfirm');

  const downloads = [];
  const toasts = [];
  const fetchCalls = [];

  const sandbox = {
    window: {
      ccodeExportFile(payload) { downloads.push(payload); },
    },
    document: {
      body: { dataset: {} },
      activeElement: null,
      addEventListener() {},
      querySelector() { return null; },
      querySelectorAll() { return []; },
      createElement() { return makeEl(); },
    },
    localStorage: {
      _map: new Map(),
      getItem(k) { return this._map.get(k) ?? null; },
      setItem(k, v) { this._map.set(k, String(v)); },
    },
    lang: 'zh',
    SKILL_META: {},
    SKILLS_LIST: [],
    currentThreadKey: null,
    threadTitles: null,
    $: (id) => elements[id] || null,
    esc: (s) => String(s ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;'),
    toast: (msg, kind) => { toasts.push({ msg, kind }); },
    renderSkillPicker() {},
    renderMcpServers() {},
    async loadMcpTools() {},
    buildToolList() {},
    closeSettings() {},
    closeSidebar() {},
    positionChatRail() {},
    AbortController,
    setTimeout,
    clearTimeout,
    requestAnimationFrame: (fn) => fn(),
    Event: class { constructor(type) { this.type = type; } },
    Date,
    JSON,
    Math,
    Number,
    String,
    Array,
    Object,
    Set,
    Map,
    Promise,
    Error,
    TypeError,
    encodeURIComponent,
    fetch: async (url, options = {}) => {
      fetchCalls.push({ url, options });
      if (fetchHandler) return fetchHandler(url, options);
      return { ok: true, status: 200, json: async () => ({}) };
    },
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(workspaceSrc, sandbox);
  return { sandbox, elements, downloads, toasts, fetchCalls, ws: sandbox.window.CCodeWorkspace };
}

test('v2.5 index.html, i18n.js, and workspace.css wire import inputs, keys, and styles', () => {
  assert.match(htmlSrc, /id="pluginImportInput"/);
  assert.match(htmlSrc, /id="skillImportInput"/);
  assert.match(cssSrc, /\.plugin-version-badge/);
  assert.match(cssSrc, /\.plugin-perm-chip/);
  assert.match(cssSrc, /\.plugin-circuit-badge/);
  assert.match(cssSrc, /\.plugin-stats-grid/);
  assert.match(cssSrc, /\.plugin-stderr-box/);

  const i18nCtx = { globalThis: {} };
  vm.runInNewContext(i18nSrc, i18nCtx);
  const { I } = i18nCtx.globalThis.CCodeI18n;
  for (const key of ['mcp_export', 'mcp_import', 'mcp_preflight', 'mcp_upgrade', 'mcp_rollback', 'mcp_stats', 'mcp_circuit_open', 'skills_export_all']) {
    assert.ok(I.zh[key], `missing zh key: ${key}`);
    assert.ok(I.en[key], `missing en key: ${key}`);
  }
});

test('v2.5 plugin card renders version badge, permission chips, circuit breaker, upgrade/rollback/stats actions', () => {
  const { ws } = createWorkspaceHarness();
  const { pluginCard } = ws._v25;

  const html = pluginCard({
    name: 'github-mcp',
    command: 'npx',
    args: ['-y', '@mcp/github'],
    enabled: true,
    connected: true,
    alive: true,
    tool_count: 5,
    version: '2.1.0',
    server_info: { name: 'github-mcp', version: '2.1.3' },
    permissions: ['network', 'env', 'shell'],
    granted_permissions: ['network', 'env'],
    version_history: [{ version: '1.0.0', command: 'npx', saved_at: 1700000000 }],
    circuit_open: true,
    stats: { call_count: 12, error_count: 5, circuit_open: true },
  });

  assert.match(html, /v2\.1\.0 · 2\.1\.3/);
  assert.match(html, /data-perm="network"/);
  assert.match(html, /class="plugin-perm-chip is-granted" data-perm="network"/);
  assert.match(html, /class="plugin-perm-chip is-revoked" data-perm="shell"/);
  assert.match(html, /plugin-circuit-badge/);
  assert.match(html, /熔断保护中/);
  assert.match(html, /data-w-action="pluginStats"/);
  assert.match(html, /data-w-action="upgradePlugin"/);
  assert.match(html, /data-w-action="rollbackPlugin"/);
  assert.match(html, /12 次调用/);

  // Without version history, rollback button is hidden
  const htmlNoHistory = pluginCard({
    name: 'fresh',
    url: 'http://127.0.0.1:8000/mcp',
    enabled: true,
    connected: true,
    version: '1.0.0',
    permissions: [],
    version_history: [],
    circuit_open: false,
  });
  assert.doesNotMatch(htmlNoHistory, /data-w-action="rollbackPlugin"/);
  assert.doesNotMatch(htmlNoHistory, /plugin-circuit-badge/);
});

test('v2.5 page toolbars, plugin editor preflight, stats drawer, and export/import actions work', async () => {
  const { ws, elements, downloads, fetchCalls } = createWorkspaceHarness(async (url, opts) => {
    if (url.startsWith('/api/mcp/export')) {
      return { ok: true, status: 200, json: async () => ({ count: 1, redacted: true, servers: [{ name: 'demo', version: '1.0.0' }] }) };
    }
    if (url.startsWith('/api/skills/export')) {
      return { ok: true, status: 200, json: async () => ({ count: 2, skills: [{ id: 's1' }, { id: 's2' }] }) };
    }
    if (url === '/api/mcp/servers/demo/stats') {
      return {
        ok: true,
        status: 200,
        json: async () => ({
          stats: {
            alive: true,
            version: '1.2.0',
            pid: 43210,
            memory_bytes: 12 * 1024 * 1024,
            uptime_s: 125,
            call_count: 9,
            error_count: 1,
            avg_latency_ms: 14.5,
            p95_latency_ms: 38.2,
            circuit_open: false,
            stderr_tail: ['ready on stdio', '<script>alert(1)</script>'],
          },
        }),
      };
    }
    if (url === '/api/skills/custom_1' && opts.method === 'PATCH') {
      return { ok: true, status: 200, json: async () => ({ skill: { id: 'custom_1', enabled: false }, skills: [] }) };
    }
    if (url === '/api/mcp/servers') {
      return { ok: true, status: 200, json: async () => ({ servers: [] }) };
    }
    if (url === '/api/skills') {
      return { ok: true, status: 200, json: async () => ({ skills: [] }) };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  });

  const { renderPage, pluginEditor, renderPreflightHtml, openPluginStats, exportPlugins, exportAllSkills, skillCard, toggleSkill, state } = ws._v25;

  // Plugins toolbar has Export + Import + Add
  state.view = 'plugins';
  renderPage();
  assert.match(elements.extensionView.innerHTML, /data-w-action="exportPlugins"/);
  assert.match(elements.extensionView.innerHTML, /data-w-action="importPlugins"/);

  // Skills toolbar has Export All + Import + New Skill
  state.view = 'skills';
  renderPage();
  assert.match(elements.extensionView.innerHTML, /data-w-action="exportAllSkills"/);

  // Plugin editor includes version input, 5 permission checkboxes, and Preflight button
  pluginEditor({ name: 'demo', command: 'python', args: ['srv.py'], version: '1.2.0', permissions: ['network', 'filesystem'], enabled: true });
  assert.match(elements.workspaceDialog.innerHTML, /id="pluginEditorVersion"/);
  assert.match(elements.workspaceDialog.innerHTML, /data-plugin-perm="network"/);
  assert.match(elements.workspaceDialog.innerHTML, /data-plugin-perm="shell"/);
  assert.match(elements.workspaceDialog.innerHTML, /data-w-action="preflightPlugin"/);

  // Preflight HTML shows pass/fail checks & warnings
  const pfHtml = renderPreflightHtml({
    ok: false,
    checks: [
      { kind: 'binary', name: 'python', ok: true, detail: '/usr/bin/python' },
      { kind: 'env', name: 'GITHUB_TOKEN', ok: false, detail: 'not set' },
    ],
    warnings: ['Plugin declares elevated permissions: shell'],
  });
  assert.match(pfHtml, /依赖预检未通过/);
  assert.match(pfHtml, /GITHUB_TOKEN/);
  assert.match(pfHtml, /elevated permissions/);

  // Stats modal fetches & formats PID, memory, uptime, latency P95, and escapes stderr
  await openPluginStats('demo');
  assert.match(elements.pluginStatsBody.innerHTML, /43210/);
  assert.match(elements.pluginStatsBody.innerHTML, /12\.0 MB/);
  assert.match(elements.pluginStatsBody.innerHTML, /2m 5s/);
  assert.match(elements.pluginStatsBody.innerHTML, /38\.2 ms/);
  assert.match(elements.pluginStatsBody.innerHTML, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);

  // Export plugins & skills download JSON bundles
  await exportPlugins();
  await exportAllSkills();
  assert.equal(downloads.length, 2);
  assert.equal(downloads[0].filename, 'ccode-mcp-plugins.json');
  assert.equal(downloads[1].filename, 'ccode-skills.json');

  // Skill card toggle switch & PATCH /api/skills/{id}
  const disabledHtml = skillCard({
    id: 'custom_1',
    name: 'Custom Audit',
    description: 'desc',
    source: 'user',
    step_count: 3,
    version: '1.4.0',
    enabled: false,
  });
  assert.match(disabledHtml, /v1\.4\.0/);
  assert.match(disabledHtml, /data-w-action="toggleSkill"/);
  assert.match(disabledHtml, /is-disabled/);
  assert.match(disabledHtml, /data-w-action="selectSkill"[^>]*disabled/);

  state.skills = [{ id: 'custom_1', name: 'Custom Audit', enabled: true, source: 'user' }];
  await toggleSkill('custom_1');
  const patchCall = fetchCalls.find(c => c.url === '/api/skills/custom_1' && c.options.method === 'PATCH');
  assert.ok(patchCall, 'toggleSkill must PATCH /api/skills/{id}');
  assert.deepEqual(JSON.parse(patchCall.options.body), { enabled: false });
});

test('Official GitHub MCP OAuth Connector renders PKCE, Device Code Flow, and authenticated status safely', () => {
  const { ws } = createWorkspaceHarness();
  const { githubConnectorSection, state } = ws._v25;

  // Signed-out state with Device Code Flow pending
  state.githubMcp = {
    repo_url: 'https://github.com/github/github-mcp-server',
    authenticated: false,
    auth_method: 'none',
    mode: 'remote',
    endpoint: 'https://api.githubcopilot.com/mcp',
    toolsets: ['context', 'repos', 'issues', 'pull_requests', 'actions'],
    readonly: false,
    gh_cli_available: true,
    mcp_connected: false,
    mcp_tool_count: 0,
    session: {
      flow: 'device',
      status: 'pending',
      user_code: 'WDJB-MJHT',
      verification_uri: 'https://github.com/login/device',
    },
  };
  const pendingHtml = githubConnectorSection();
  assert.match(pendingHtml, /GitHub Official MCP/);
  assert.match(pendingHtml, /api\.githubcopilot\.com\/mcp/);
  assert.match(pendingHtml, /WDJB-MJHT/);
  assert.match(pendingHtml, /data-w-action="ghLoginPkce"/);
  assert.match(pendingHtml, /data-w-action="ghLoginDevice"/);
  assert.match(pendingHtml, /data-w-action="ghLoginCli"/);

  // Authenticated state escapes login and shows connected tools + sign-out
  state.githubMcp = {
    ...state.githubMcp,
    authenticated: true,
    auth_method: 'oauth_pkce',
    user: { login: 'octo<script>' },
    mcp_connected: true,
    mcp_tool_count: 24,
    session: { status: 'completed' },
  };
  const authedHtml = githubConnectorSection();
  assert.match(authedHtml, /@octo&lt;script&gt;/);
  assert.match(authedHtml, /24 个工具/);
  assert.match(authedHtml, /data-w-action="ghLogout"/);
});
