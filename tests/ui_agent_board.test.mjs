import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const htmlSrc = fs.readFileSync(new URL('../src/ccode/static/index.html', import.meta.url), 'utf8');
const wsSrc = fs.readFileSync(new URL('../src/ccode/static/workspace.js', import.meta.url), 'utf8');
const sharedUi = fs.readFileSync(new URL('../src/ccode/static/ui-components.js', import.meta.url), 'utf8');
const boardSrc = sharedUi + '\n' + fs.readFileSync(new URL('../src/ccode/static/agent-board.js', import.meta.url), 'utf8');

test('Agent & Multi-Cursor Cluster Board markup, nav wiring, live cards, process timeline, drawers, and XSS escaping', () => {
  assert.match(htmlSrc, /id="navBoard"/);
  assert.match(htmlSrc, /data-workspace-view="board"/);
  assert.match(htmlSrc, /id="navBoardBadge"/);
  assert.match(htmlSrc, /id="agentBoardView"/);
  assert.match(htmlSrc, /agent-board\.js/);
  assert.match(wsSrc, /\['chat', 'plugins', 'skills', 'board'\]/);
  assert.match(wsSrc, /ccodeAgentBoard\?\.setActive/);

  const mkEl = () => {
    const cls = new Set();
    return {
      innerHTML: '',
      textContent: '',
      hidden: true,
      dataset: {},
      classList: {
        add: (c) => cls.add(c),
        remove: (c) => cls.delete(c),
        toggle: (c, f) => (f === undefined ? (cls.has(c) ? cls.delete(c) : cls.add(c)) : (f ? cls.add(c) : cls.delete(c))),
        contains: (c) => cls.has(c),
      },
      addEventListener() {},
    };
  };

  const els = {
    agentBoardView: mkEl(),
    navBoardBadge: mkEl(),
  };

  const pushedCursors = [];
  const sandbox = {
    globalThis: {},
    window: {},
    ccodeNative: {
      hasNativeClusterCursors: true,
      updateClusterCursors(list) {
        pushedCursors.push(list);
      },
    },
    lang: 'zh',
    document: {
      getElementById: (id) => els[id] || null,
      addEventListener() {},
    },
    Date,
    Math,
    Array,
    String,
    Number,
    Set,
    JSON,
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(boardSrc, sandbox);

  const snapshot = {
    emergency_stopped: false,
    summary: {
      active_workers: 1,
      total_workers: 1,
      active_subagents: 1,
      total_subagents: 1,
      pending_approvals: 1,
      healthy_keys: 2,
      cooling_keys: 1,
      total_keys: 3,
      failovers: 2,
    },
    workers: [
      {
        id: 'cursor-1',
        worker_id: 'cursor-1',
        kind: 'desktop_worker',
        label: 'Cursor #1',
        color: '#3b82f6',
        goal: '在 Chrome 中检索 <script>alert(1)</script>',
        target_app: 'Google Chrome',
        target_title: 'Search',
        status: 'waiting_approval',
        summary: '正在等待审批点击搜索按钮',
        preview_url: '/api/computer/screenshots/shot123',
        cursor: { rel_x: 0.5, rel_y: 0.4, action: 'click', seq: 2 },
        pending_approvals: [{ token: 'tok-9', action: 'click', scope: 'Chrome#101', purpose: '点击搜索' }],
        route: { channel: 'fast', provider: 'gemini', model: 'gemini-2.5-flash', key_label: 'GM-1', latency_ms: 215, failovers: 1 },
        stages: { plan_ms: { p50_ms: 215 }, exec_ms: { p50_ms: 48 } },
        duration_ms: 1450,
        updated_at: 1700000100,
        step_count: 2,
        steps: [
          { seq: 1, ts: 1700000098, phase: 'observe', summary: '读取到 12 个控件', status: 'ok', duration_ms: 42 },
          { seq: 2, ts: 1700000099, phase: 'approval', summary: '等待用户确认点击', status: 'awaiting_approval', duration_ms: 15 },
        ],
      },
    ],
    subagents: [
      {
        id: 'sa-1',
        subagent_id: 'sa-1',
        kind: 'subagent',
        label: '代码研究子代理',
        color: '#0ea5e9',
        goal: '梳理后端接口延迟',
        target_app: 'research',
        model: 'gpt-4o',
        status: 'running',
        summary: '正在读取 web.py',
        duration_ms: 2300,
        updated_at: 1700000050,
        step_count: 1,
        files: ['src/ccode/web.py'],
        steps: [{ seq: 1, ts: 1700000049, phase: 'tool', summary: 'read_file web.py', status: 'ok', duration_ms: 100 }],
      },
    ],
    key_pool: {
      config: { enabled: true, fast_provider: 'gemini', fast_model: 'gemini-2.5-flash', max_parallel_workers: 4 },
      keys: [
        { key_id: 'k1', provider: 'gemini', label: 'GM-1', role: 'fast', masked: 'AI••••1111', healthy: true, cooldown_remaining_s: 0, in_flight: 1, ewma_latency_ms: 215, rate_limits: 0, rpm_available_ratio: 0.9 },
        { key_id: 'k2', provider: 'openai', label: 'OA-1', role: 'fast', masked: 'sk-••••2222', healthy: false, cooldown_remaining_s: 6.5, in_flight: 0, ewma_latency_ms: 420, rate_limits: 1, rpm_available_ratio: 0.4 },
      ],
      summary: { total: 3, healthy: 2, cooling: 1, failovers: 2 },
    },
    remote_nodes: [
      {
        node_id: 'xvfb-1',
        name: 'Docker-Xvfb-01',
        platform: 'docker-xvfb',
        base_url: 'http://127.0.0.1:9333',
        token_masked: 'no••••xyz',
        healthy: true,
        last_rtt_ms: 8.4,
      },
    ],
    cursors: [
      {
        worker_id: 'cursor-1',
        label: 'Cursor #1',
        color: '#3b82f6',
        app: 'Google Chrome',
        status: 'running',
        cursor: { x: 420, y: 260, rel_x: 0.5, rel_y: 0.4, action: 'click', seq: 2 },
      },
    ],
  };

  sandbox.ccodeAgentBoard.renderSnapshot(snapshot);
  // Native MC-13 multi-cursor overlay receives screen coordinates and deduplicates identical frames
  assert.equal(pushedCursors.length, 1);
  assert.equal(pushedCursors[0][0].workerId, 'cursor-1');
  assert.equal(pushedCursors[0][0].x, 420);
  assert.equal(pushedCursors[0][0].y, 260);
  assert.equal(pushedCursors[0][0].color, '#3b82f6');
  sandbox.ccodeAgentBoard.renderSnapshot(snapshot);
  assert.equal(pushedCursors.length, 1);

  // Emergency stop immediately clears all native overlays
  sandbox.ccodeAgentBoard.renderSnapshot({ ...snapshot, emergency_stopped: true });
  assert.equal(pushedCursors.length, 2);
  assert.equal(pushedCursors[1].length, 0);
  sandbox.ccodeAgentBoard.renderSnapshot(snapshot);
  // Live badge reflects pending approval warning
  assert.equal(els.navBoardBadge.hidden, false);
  assert.equal(els.navBoardBadge.textContent, '1');
  assert.equal(els.navBoardBadge.classList.contains('is-warn'), true);

  // Cards, full process inspector, route info, stages, and XSS escaping render cleanly
  const html = els.agentBoardView.innerHTML;
  assert.match(html, /Agent 与多鼠标集群看板/);
  assert.match(html, /Cursor #1/);
  assert.match(html, /代码研究子代理/);
  assert.match(html, /读取到 12 个控件/);
  assert.match(html, /快通道/);
  assert.match(html, /GM-1/);
  assert.match(html, /P50 215ms/);
  assert.match(html, /data-ab-approve="allow_once"/);
  assert.doesNotMatch(html, /<script>alert\(1\)<\/script>/);
  assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);

  // Switch filter to subagents -> only subagent card remains visible
  sandbox.ccodeAgentBoard.setFilter('subagents');
  assert.match(els.agentBoardView.innerHTML, /代码研究子代理/);
  assert.match(els.agentBoardView.innerHTML, /src\/ccode\/web\.py/);

  // Open Key Pool drawer -> shows masked keys, cooldown reset button, dual-channel form & SoM toggle
  sandbox.ccodeAgentBoard.openDrawer('keys');
  assert.match(els.agentBoardView.innerHTML, /boardKeyPoolDrawer/);
  assert.match(els.agentBoardView.innerHTML, /AI••••1111/);
  assert.match(els.agentBoardView.innerHTML, /data-ab-key-reset="k2"/);
  assert.match(els.agentBoardView.innerHTML, /abDualConfigForm/);
  assert.match(els.agentBoardView.innerHTML, /name="enable_som"/);

  // Open Spawn Worker drawer -> shows MC-12 natural-language cluster dispatch + MC-18 node selector
  sandbox.ccodeAgentBoard.openDrawer('spawn');
  assert.match(els.agentBoardView.innerHTML, /boardSpawnDrawer/);
  assert.match(els.agentBoardView.innerHTML, /abClusterPromptForm/);
  assert.match(els.agentBoardView.innerHTML, /abSpawnForm/);
  assert.match(els.agentBoardView.innerHTML, /Docker-Xvfb-01/);

  // Open Remote Nodes drawer -> shows registered node, probe & delete actions, and registration form
  sandbox.ccodeAgentBoard.openDrawer('nodes');
  assert.match(els.agentBoardView.innerHTML, /boardRemoteNodesDrawer/);
  assert.match(els.agentBoardView.innerHTML, /data-ab-node-probe="xvfb-1"/);
  assert.match(els.agentBoardView.innerHTML, /abAddNodeForm/);
});

test('Board retries failed reads without enumerating windows on each tick', async () => {
  let timer, attempts = 0, lists = 0;
  const root = {dataset:{}, addEventListener() {}};
  const ctx = {lang:'zh', window:{}, document:{
    getElementById:id => id === 'agentBoardView' ? root : null, addEventListener() {},
  }, setTimeout(fn) { timer = fn; return 1; }, clearTimeout() { timer = null; },
  fetch:async url => {
    if (url.endsWith('/windows')) { lists++; return {ok:true,json:async()=>({windows:[]})}; }
    if (++attempts === 1) return {ok:false,status:503};
    return {ok:true,json:async()=>({summary:{active_workers:1},workers:[],subagents:[]})};
  }};
  vm.runInNewContext(boardSrc, ctx);
  const board = ctx.ccodeAgentBoard;
  board.setActive(true);
  await new Promise(setImmediate);
  assert.match(board.getState().error, /503/);
  assert.equal(typeof timer, 'function');
  timer();
  await new Promise(setImmediate);
  assert.equal(board.getState().error, '');
  assert.equal(lists, 0);
  board.openDrawer('spawn');
  await board.refresh(true);
  timer();
  await new Promise(setImmediate);
  assert.equal(attempts, 4);
  assert.equal(lists, 1);
  assert.equal(board.getState().error, '');
});
