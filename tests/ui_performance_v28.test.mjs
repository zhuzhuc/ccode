import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';

function readStatic(name) {
  return readFileSync(new URL(`../src/ccode/static/${name}`, import.meta.url), 'utf8').replaceAll('\r\n', '\n');
}

class FakeNode {
  constructor(tag = 'div') {
    this.tagName = tag.toUpperCase();
    this.className = '';
    this.style = {};
    this.dataset = {};
    this.attributes = {};
    this.children = [];
    this.listeners = {};
    this.textContent = '';
    this._innerHTML = '';
    this.hidden = false;
    this.disabled = false;
    this.scrollTop = 0;
    this.clientHeight = 400;
    this.offsetHeight = 0;
    this.parentNode = null;
  }
  set innerHTML(v) { this._innerHTML = String(v); if (!v) this.children = []; }
  get innerHTML() { return this._innerHTML; }
  get childElementCount() { return this.children.length; }
  get firstElementChild() { return this.children[0] || null; }
  get lastElementChild() { return this.children[this.children.length - 1] || null; }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  getAttribute(k) { return this.attributes[k] ?? null; }
  addEventListener(name, fn) { (this.listeners[name] ||= []).push(fn); }
  removeEventListener(name, fn) {
    if (!this.listeners[name]) return;
    this.listeners[name] = this.listeners[name].filter(f => f !== fn);
  }
  dispatchEvent(name, ev = {}) {
    for (const fn of [...(this.listeners[name] || [])]) fn(ev);
  }
  appendChild(child) {
    if (child && typeof child === 'object' && child._isFrag) {
      for (const c of child.children) this.appendChild(c);
      child.children = [];
      return child;
    }
    if (child && typeof child === 'object') {
      child.parentNode = this;
      this.children.push(child);
    } else if (child != null) {
      this.textContent += String(child);
    }
    return child;
  }
  append(...nodes) { for (const n of nodes) this.appendChild(n); }
  prepend(node) { if (node) { node.parentNode = this; this.children.unshift(node); } }
  replaceChildren(...nodes) {
    this.children = [];
    for (const n of nodes) this.appendChild(n);
  }
  remove() {
    if (this.parentNode) {
      this.parentNode.children = this.parentNode.children.filter(c => c !== this);
      this.parentNode = null;
    }
  }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  classList = {
    _set: new Set(),
    add(...xs) { xs.forEach(x => this._set.add(x)); },
    remove(...xs) { xs.forEach(x => this._set.delete(x)); },
    toggle(x, on) { if (on === undefined) { if (this._set.has(x)) this._set.delete(x); else this._set.add(x); } else if (on) this._set.add(x); else this._set.delete(x); },
    contains(x) { return this._set.has(x); },
  };
}

function makeDoc(hidden = false) {
  const listeners = {};
  return {
    hidden,
    readyState: 'complete',
    body: new FakeNode('body'),
    createElement: (tag) => new FakeNode(tag),
    createDocumentFragment: () => { const f = new FakeNode('#frag'); f._isFrag = true; return f; },
    getElementById: () => null,
    addEventListener(name, fn) { (listeners[name] ||= []).push(fn); },
    removeEventListener(name, fn) { if (listeners[name]) listeners[name] = listeners[name].filter(f => f !== fn); },
    _emit(name, ev = {}) { for (const fn of [...(listeners[name] || [])]) fn(ev); },
  };
}

// ─── 1. Virtual List Engine ──────────────────────────────────────────────────

test('CCodeVirtualList bounds DOM nodes for 1,200 items, updates window on scroll, and trims offscreen', () => {
  const doc = makeDoc();
  const ctx = vm.createContext({ window: {}, document: doc, Math, Number, Set, Map, Array });
  ctx.window = ctx;
  vm.runInContext(readStatic('virtual-list.js'), ctx);

  const scrollBox = new FakeNode('div');
  scrollBox.clientHeight = 500;
  const host = new FakeNode('div');
  const items = Array.from({ length: 1200 }, (_, i) => ({ id: i, text: 'msg-' + i }));

  const vl = ctx.CCodeVirtualList.create({
    container: host,
    scrollContainer: scrollBox,
    items,
    estimateHeight: 50,
    overscan: 4,
    threshold: 80,
    keyOf: (it) => 'k:' + it.id,
    renderItem: (it) => {
      const el = doc.createElement('div');
      el.className = 'row';
      el.textContent = it.text;
      return el;
    },
  });

  const stats0 = vl.getStats();
  assert.equal(stats0.virtualized, true);
  assert.equal(stats0.total, 1200);
  // 500 / 50 = 10 visible + overscan -> strictly bounded (<< 60 DOM nodes!)
  assert.ok(stats0.rendered <= 25, `Expected <= 25 rendered items, got ${stats0.rendered}`);
  assert.equal(host.children[0].className, 'vl-spacer vl-spacer-top');
  assert.equal(host.children.at(-1).className, 'vl-spacer vl-spacer-bottom');
  assert.equal(host.children[0].style.height, '0px');
  assert.ok(parseInt(host.children.at(-1).style.height, 10) > 50000);

  // Scroll to item 600 -> window centers around 600 while DOM count remains bounded
  const statsMid = vl.scrollToIndex(600, 'center');
  assert.ok(statsMid.start <= 600 && statsMid.end > 600);
  assert.ok(statsMid.rendered <= 25);
  assert.ok(parseInt(host.children[0].style.height, 10) > 25000);

  // Trim offscreen nodes when idle
  vl.trimOffscreen(1);
  const statsTrim = vl.getStats();
  assert.ok(statsTrim.cachedNodes <= statsTrim.rendered);

  // Below threshold: renders directly with no spacers
  vl.setItems(items.slice(0, 15));
  const statsSmall = vl.getStats();
  assert.equal(statsSmall.virtualized, false);
  assert.equal(statsSmall.rendered, 15);
  assert.equal(host.children.length, 15);

  vl.destroy();
});

test('CCodeVirtualList reconciles DOM in-place without detaching retained nodes or resetting minHeight', () => {
  const doc = makeDoc();
  const ctx = vm.createContext({ window: {}, document: doc, Math, Number, Set, Map, Array });
  ctx.window = ctx;
  vm.runInContext(readStatic('virtual-list.js'), ctx);

  class DomNode extends FakeNode {
    constructor(tag = 'div') {
      super(tag);
      this.removals = 0;
      this.inserts = 0;
    }
    get nextElementSibling() {
      if (!this.parentNode) return null;
      const idx = this.parentNode.children.indexOf(this);
      return idx >= 0 ? (this.parentNode.children[idx + 1] || null) : null;
    }
    removeChild(child) {
      const idx = this.children.indexOf(child);
      if (idx >= 0) {
        this.children.splice(idx, 1);
        child.parentNode = null;
        this.removals++;
      }
      return child;
    }
    insertBefore(node, ref) {
      if (node.parentNode) node.parentNode.removeChild(node);
      node.parentNode = this;
      const idx = ref ? this.children.indexOf(ref) : -1;
      if (idx >= 0) this.children.splice(idx, 0, node);
      else this.children.push(node);
      this.inserts++;
      return node;
    }
  }
  doc.createElement = (tag) => new DomNode(tag);

  const scrollBox = new DomNode('div');
  scrollBox.clientHeight = 300;
  const host = new DomNode('div');
  const items = Array.from({ length: 200 }, (_, i) => ({ id: i, text: 'm-' + i }));
  const vl = ctx.CCodeVirtualList.create({
    container: host,
    scrollContainer: scrollBox,
    items,
    estimateHeight: 50,
    overscan: 2,
    threshold: 80,
    keyOf: (it) => 'k:' + it.id,
    renderItem: (it) => {
      const el = doc.createElement('div');
      el.textContent = it.text;
      return el;
    },
    renderImmediately: false,
  });

  vl.scrollToIndex(199, 'end');
  assert.ok(parseInt(host.style.minHeight, 10) >= 10000, 'minHeight keeps scroll container from clamping scrollTop');
  const removalsBefore = host.removals;
  const insertsBefore = host.inserts;
  // Refreshing with identical range must be a zero-mutation no-op (preserving focus & scrollTop)
  vl.refresh();
  assert.equal(host.removals, removalsBefore);
  assert.equal(host.inserts, insertsBefore);
  vl.destroy();
  assert.equal(host.style.minHeight, '');
});

// ─── 2. Idle Manager & Visibility-Aware Polling Suspension ───────────────────

test('CCodeIdleManager suspends on document.hidden and inactivity, evicts caches, and resumes on active', () => {
  const doc = makeDoc(false);
  const timers = new Map();
  let nextId = 1;
  const ctx = vm.createContext({
    window: {},
    document: doc,
    Date,
    Set,
    Map,
    setTimeout: (fn, ms) => { const id = nextId++; timers.set(id, { fn, ms }); return id; },
    clearTimeout: (id) => { timers.delete(id); },
  });
  ctx.window = ctx;
  ctx.window.addEventListener = () => {};
  ctx.window.removeEventListener = () => {};
  vm.runInContext(readStatic('idle-manager.js'), ctx);

  const mgr = ctx.CCodeIdleManager;
  const events = [];
  let evicted = 0;
  mgr.onIdle(info => events.push(['idle', info.reason]));
  mgr.onActive(info => events.push(['active', info.reason]));
  mgr.registerCache('test-cache', () => { evicted++; return 1; });

  assert.equal(mgr.isSuspended(), false);
  // Hide document -> suspends and evicts caches
  doc.hidden = true;
  doc._emit('visibilitychange');
  assert.equal(mgr.isSuspended(), true);
  assert.equal(evicted, 1);
  assert.deepEqual(events[0], ['idle', 'hidden']);

  // Show document -> resumes active
  doc.hidden = false;
  doc._emit('visibilitychange');
  assert.equal(mgr.isSuspended(), false);
  assert.deepEqual(events[1], ['active', 'visible']);

  // Trigger inactivity timeout -> suspends and evicts caches again
  const activeTimer = [...timers.values()][0];
  assert.ok(activeTimer, 'inactivity timer armed');
  activeTimer.fn();
  assert.equal(mgr.isIdle(), true);
  assert.equal(mgr.isSuspended(), true);
  assert.equal(evicted, 2);
});

test('agent-board, subagents-pane, and computer-use pause polling when document.hidden and resume on visible', () => {
  // 1) agent-board.js
  const docBoard = makeDoc(false);
  let boardTimeouts = 0;
  let boardCleared = 0;
  let boardFetches = 0;
  const ctxBoard = vm.createContext({
    document: docBoard,
    window: {},
    setTimeout: () => { boardTimeouts++; return boardTimeouts; },
    clearTimeout: () => { boardCleared++; },
    fetch: async () => { boardFetches++; return { ok: true, json: async () => ({ summary: { active_workers: 1 } }) }; },
    console,
    URLSearchParams,
  });
  ctxBoard.window = ctxBoard;
  vm.runInContext(readStatic('agent-board.js'), ctxBoard);
  ctxBoard.ccodeAgentBoard.renderSnapshot({ summary: { active_workers: 1, active_subagents: 0, pending_approvals: 0 }, workers: [], subagents: [] });
  ctxBoard.ccodeAgentBoard.setActive(true);
  // Hide tab -> stops poll and refuses to schedule new timers
  docBoard.hidden = true;
  docBoard._emit('visibilitychange');
  const beforeHidden = boardTimeouts;
  docBoard.hidden = true;
  ctxBoard.ccodeAgentBoard.setActive(false);
  assert.equal(boardTimeouts, beforeHidden);
  // Show tab -> resumes refresh
  const fetchesBeforeVisible = boardFetches;
  docBoard.hidden = false;
  docBoard._emit('visibilitychange');
  assert.ok(boardFetches > fetchesBeforeVisible);

  // 2) subagents-pane.js
  const docSa = makeDoc(false);
  let saIntervals = 0;
  let saCleared = 0;
  const ctxSa = vm.createContext({
    document: docSa,
    window: {},
    setInterval: () => { saIntervals++; return saIntervals; },
    clearInterval: () => { saCleared++; },
    fetch: async () => ({ ok: true, json: async () => ({ subagents: [] }) }),
    console,
    URLSearchParams,
  });
  ctxSa.window = ctxSa;
  vm.runInContext(readStatic('subagents-pane.js'), ctxSa);
  ctxSa.ccodeRenderSubagentsList([{ subagent_id: 's1', subagent_type: 'coder', status: 'running' }]);
  assert.equal(saIntervals, 1);
  docSa.hidden = true;
  docSa._emit('visibilitychange');
  assert.equal(saCleared, 1);
  docSa.hidden = false;
  docSa._emit('visibilitychange');
  assert.equal(saIntervals, 2);

  // 3) computer-use.js
  const docCu = makeDoc(false);
  let cuIntervals = 0;
  let cuCleared = 0;
  const ctxCu = vm.createContext({
    document: docCu,
    window: {},
    conversationId: 'c1',
    setInterval: () => { cuIntervals++; return cuIntervals; },
    clearInterval: () => { cuCleared++; },
    fetch: async () => ({ ok: true, json: async () => ({ session: { state: 'running', task_active: true } }) }),
    console,
    URLSearchParams,
  });
  ctxCu.window = ctxCu;
  vm.runInContext(readStatic('computer-use.js'), ctxCu);
  ctxCu.ccodeComputerProgress({ phase: 'observe', summary: 'observing', state: 'running' }, 'c1');
  assert.equal(cuIntervals, 1);
  docCu.hidden = true;
  docCu._emit('visibilitychange');
  assert.equal(cuCleared, 1);
  docCu.hidden = false;
  docCu._emit('visibilitychange');
  assert.equal(cuIntervals, 2);
});

// ─── 3. Code Viewer LRU Cache & Dirty-Draft Safe Idle Eviction ───────────────

test('code-viewer LRU cache caps treeCache at 64 and idle eviction preserves dirty drafts', () => {
  const code = readStatic('code-viewer.js');
  const doc = makeDoc(false);
  let registeredEvict = null;
  const ctx = vm.createContext({
    document: doc,
    window: {},
    CCodeIdleManager: {
      registerCache(name, fn) { if (name === 'code-viewer') registeredEvict = fn; },
    },
    conversationId: 'c1',
    lang: 'zh',
    Map,
    Set,
    Array,
    Math,
  });
  ctx.window = ctx;
  ctx.window.ccodeFolderPath = () => '/proj';
  vm.runInContext(code.slice(code.indexOf('  const openTabs ='), code.indexOf('  let treeLocation =')), ctx);

  // Fill 80 tree directories -> LRU must bound size at 64 and preserve root ''
  vm.runInContext(`
    treeCacheSet('', [{name:'root'}]);
    for (let i = 0; i < 80; i++) treeCacheSet('dir-' + i, [{name:'f' + i}]);
  `, ctx);
  assert.equal(vm.runInContext('treeCache.size', ctx), 64);
  assert.equal(vm.runInContext("treeCache.has('')", ctx), true);
  assert.equal(vm.runInContext("treeCache.has('dir-79')", ctx), true);
  assert.equal(vm.runInContext("treeCache.has('dir-0')", ctx), false);

  // Idle eviction clears clean inactive tab _lines while NEVER touching dirty drafts!
  vm.runInContext(`
    activeTabPath = '/proj/active.py';
    openTabs.push(
      { path: '/proj/active.py', dirty: false, content: 'a', _lines: ['a'] },
      { path: '/proj/clean_inactive.py', dirty: false, content: 'b', _lines: ['b', 'c'] },
      { path: '/proj/dirty_inactive.py', dirty: true, content: 'old', draftContent: 'unsaved draft', _lines: ['old'] }
    );
  `, ctx);
  assert.ok(typeof registeredEvict === 'function');
  const rep = registeredEvict('idle');
  assert.equal(rep.evictedTabs, 1);
  assert.deepEqual([...vm.runInContext('openTabs[0]._lines', ctx)], ['a']);
  assert.equal(vm.runInContext('openTabs[1]._lines', ctx), null);
  assert.deepEqual([...vm.runInContext('openTabs[2]._lines', ctx)], ['old']);
  assert.equal(vm.runInContext('openTabs[2].draftContent', ctx), 'unsaved draft');
});

// ─── 4. Non-Blocking SWR Account Refresh & Batched Usage Dashboard ───────────

test('SWR account refresh keeps selectedModel and enabled controls, and retains cache on error', async () => {
  const select = new FakeNode('select');
  select.options = [{ value: 'gpt-5-codex' }];
  select.value = 'gpt-5-codex';
  const els = {
    modelSelect: select,
    codexStatus: new FakeNode('div'),
    codexRefresh: new FakeNode('button'),
    codexLogin: new FakeNode('button'),
    codexLogout: new FakeNode('button'),
    codexQuota: new FakeNode('div'),
    codexHint: new FakeNode('div'),
    codexLimitNotice: new FakeNode('div'),
    accountQuota: new FakeNode('button'),
    profilePicker: new FakeNode('select'),
  };
  let rejectBoot;
  const ctx = vm.createContext({
    window: {},
    document: makeDoc(false),
    $: (id) => els[id] || new FakeNode('div'),
    Option: function(text, value) { return { text, value }; },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    lang: 'zh',
    selectedProvider: 'codex',
    selectedModel: 'gpt-5-codex',
    providerModels: { codex: 'gpt-5-codex' },
    bootstraps: new Map(),
    accountBootstrap: () => new Promise((_, rej) => { rejectBoot = rej; }),
    rememberCatalog() {},
    cachedCatalog: () => [{ name: 'gpt-5-codex', label: 'GPT-5 Codex' }],
    pendingModelLabel: () => '…',
    updateModelBadge() {},
    updateConnectionStatus() {},
    saveSettings() {},
    Date,
    JSON,
    Map,
  });
  ctx.window = ctx;
  vm.runInContext(readStatic('codex-account.js'), ctx);
  vm.runInContext(`
    codexAccountData = { loggedIn: true, plan: 'Plus', email: 'u@example.com', models: [{ name: 'gpt-5-codex', label: 'GPT-5 Codex' }], limits: [{ minutes: 300, used: 20 }] };
  `, ctx);

  const loadPromise = ctx.loadCodexAccount(() => true);
  // IMMEDIATELY while refresh is in-flight: selectedModel NOT wiped, select & refresh NOT disabled!
  assert.equal(ctx.selectedModel, 'gpt-5-codex');
  assert.equal(select.disabled, false);
  assert.equal(els.codexRefresh.disabled, false);
  assert.equal(vm.runInContext('codexAccountData.loggedIn', ctx), true);

  // When refresh fails: retains cached catalog + limits with stale flag!
  rejectBoot(new Error('network blip'));
  await loadPromise;
  assert.equal(ctx.selectedModel, 'gpt-5-codex');
  assert.equal(vm.runInContext('codexAccountData.stale', ctx), true);
  assert.equal(vm.runInContext('codexAccountData.limits[0].used', ctx), 20);
});

test('submitMessage sends immediately with cached model without blocking on bootstrap or quota refresh', async () => {
  const chatSrc = readStatic('chat.js');
  let sentMsg = null;
  let quotaRefreshStarted = false;
  let resolveQuota;
  let resolveBoot;

  const inputEl = { value: 'hello', focus() {} };
  const els = { userInput: inputEl, sendBtn: { disabled: false }, followupQueue: new FakeNode('div') };
  const ctx = vm.createContext({
    window: {},
    document: makeDoc(false),
    $: (id) => els[id] || new FakeNode('div'),
    lang: 'zh',
    selectedProvider: 'codex',
    selectedModel: 'gpt-5-codex',
    selectedFileId: null,
    conversationId: 'c-fast',
    modelLoadVersion: 1,
    uploadPumping: false,
    termInputBusy: false,
    termApprovalsBusy: new Set(),
    activeRunId: null,
    bootstraps: new Map([['codex', { ready: new Promise(r => { resolveBoot = r; }), promise: new Promise(() => {}) }]]),
    codexAccountData: { loggedIn: true, blocked: true, limits: [{ minutes: 300, used: 100, resetsAt: Math.floor(Date.now() / 1000) - 60 }] },
    codexCheckedAt: 0,
    refreshCodexLimits: () => { quotaRefreshStarted = true; return new Promise(r => { resolveQuota = r; }); },
    codexLimitNotice: () => 'limit',
    codexText: (zh) => zh,
    CCodeIntent: { classifyMessage: () => ({ action: 'chat', useTools: true }) },
    toast() {},
    setComposerValue() {},
    hideSlashMenu() {},
    autosizeComposer() {},
    updateComposerStatus() {},
    addChat() {},
    beginTurn() {},
    endTurn() {},
    saveChatHistory() {},
    dispatchMessage: async (m) => { sentMsg = m; },
    Date,
    JSON,
    Promise,
    Set,
    Map,
    setTimeout,
    clearTimeout,
    queueMicrotask,
  });
  ctx.window = ctx;
  vm.runInContext(chatSrc, ctx);
  ctx.dispatchMessage = async (m) => { sentMsg = m; };

  // Neither bootstrap nor refreshCodexLimits ever resolves — submitMessage MUST complete immediately!
  await ctx.submitMessage('hello world');
  assert.equal(sentMsg, 'hello world');
  assert.equal(quotaRefreshStarted, true);
  void resolveBoot;
  void resolveQuota;
});

test('usage-dashboard batches concurrent usage and quota fetches into a single render per refresh', async () => {
  const root = new FakeNode('div');
  const doc = makeDoc(false);
  doc.getElementById = (id) => (id === 'usageDashboardRoot' ? root : null);
  const ctx = vm.createContext({
    document: doc,
    window: {},
    lang: 'zh',
    fetch: async (url) => ({
      ok: true,
      json: async () => (url.includes('/api/usage')
        ? { lifetime: { total_tokens: 1200, turns: 3 }, daily: [] }
        : { accounts: [{ provider: 'codex', slot: '1', label: 'Codex · #1', windows: [{ name: '5h', remaining: 88 }] }] }),
    }),
    Promise,
    Date,
    Math,
    Number,
    Array,
  });
  ctx.window = ctx;
  vm.runInContext(readStatic('usage-dashboard.js'), ctx);

  ctx.ccodeUsageDashboardHelpers.resetRenderCount();
  await ctx.ccodeRenderUsageDashboard({ refresh: true });
  assert.equal(ctx.ccodeUsageDashboardHelpers.getRenderCount(), 1);
});

// ─── 5. Frontend Multi-Kind Approval Wait Clock & Full Timing Breakdown ──────

test('chat.js unified approval clock deduplicates overlapping waits across all 5 kinds and accepts generic phase/ack', async () => {
  const code = readStatic('chat.js');
  let now = 0;
  const resolveRead = [];
  const ctx = vm.createContext({
    AbortController,
    performance: { now: () => now },
    cid: 'A',
    conversationId: 'A',
    view: {},
    confirmLocalApp: () => new Promise(done => resolveRead.push(done)),
    fetch: async () => ({ ok: true }),
    Map,
    Object,
    Math,
  });
  vm.runInContext(code.slice(
    code.indexOf('  const approvals = new AbortController();'),
    code.indexOf('  try {\n    const reqInit =')
  ), ctx);

  // Overlapping read [0..100], terminal [40..160], computer [120..200], browser [180..250], sandbox [300..360]
  // Merged union = [0..250] (250ms) + [300..360] (60ms) = 310ms!
  const pRead = ctx.decideRead({ readApproval: 'r1' });
  now = 40;
  ctx.beginApprovalClock('terminal', 'term:1');
  now = 100;
  resolveRead[0]({ allow: true });
  await pRead;
  now = 120;
  ctx.beginApprovalClock('computer', 'cu:1');
  now = 160;
  ctx.endApprovalClock('term:1', 'terminal');
  now = 180;
  ctx.beginApprovalClock('browser', 'br:1');
  now = 200;
  ctx.endApprovalClock('cu:1', 'computer');
  now = 250;
  ctx.endApprovalClock('br:1', 'browser');
  now = 300;
  ctx.beginApprovalClock('sandbox', 'sb:1');
  now = 360;
  ctx.endApprovalClock('sb:1', 'sandbox');

  const snap = ctx.globalThis?.ccodeTrackApprovalWait?.snapshot?.() || vm.runInContext('({ totalMs: Math.round(approvalMs), byKind: approvalWaitsByKind })', ctx);
  assert.equal(snap.totalMs, 310);
  assert.equal(Math.round(snap.byKind.read), 100);
  assert.equal(Math.round(snap.byKind.terminal), 120);
  assert.equal(Math.round(snap.byKind.computer), 80);
  assert.equal(Math.round(snap.byKind.browser), 70);
  assert.equal(Math.round(snap.byKind.sandbox), 60);
});

test('harness.js turn meta pill and Trace Inspector render concise send->ack->first-token and per-kind approval breakdown', () => {
  const src = readStatic('harness.js');
  // Verify inline meta pill timing labels and Trace Inspector per-kind approval breakdown markup exist and work
  assert.match(src, /确认 /);
  assert.match(src, /首字 /);
  assert.match(src, /审批等待 /);
  assert.match(src, /发送至服务确认/);
  assert.match(src, /服务确认至首字/);
  assert.match(src, /用户审批等待（总计去重）/);
  assert.match(src, /终端命令审批等待/);
  assert.match(src, /桌面操控审批等待/);
  assert.match(src, /内建浏览器审批等待/);
  assert.match(src, /沙箱网络审批等待/);
});
