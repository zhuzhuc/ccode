import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';

function loadCore(lang = 'zh') {
  const context = vm.createContext({ lang, globalThis: {} });
  context.globalThis = context;
  vm.runInContext(readFileSync(new URL('../src/ccode/static/longform.js', import.meta.url), 'utf8'), context);
  return context.CcodeLongformCore;
}

test('memory preview never compresses on open and text sharing is bound to one turn and model', async () => {
  const controls = new Map();
  const control = id => {
    if (!controls.has(id)) controls.set(id, {addEventListener() {}, setAttribute() {}});
    return controls.get(id);
  };
  const pop = control('memoryPop');
  pop.hidden = true;
  pop.querySelector = control;
  let model = 'alpha';
  let net = 500;
  const calls = [];
  const context = vm.createContext({
    lang: 'zh', conversationId: 'demo', selectedProvider: 'custom',
    getModel: () => model, getBaseUrl: () => 'http://localhost:9000',
    esc: String, setTimeout, toast() {},
    document: { readyState: 'loading', addEventListener() {}, getElementById: control },
    apiJson: async (url, opts) => {
      calls.push([url, JSON.parse(opts.body)]);
      return {plan: {start: 1, end: 4, keep: 8, released_chars: 700, net_chars: net}, preview_id: 'p',
        preferences: {enabled: false, notes: []}, total: 12, covers: 0, stale: []};
    }
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/longform.js', import.meta.url), 'utf8'), context);
  const ui = context.CcodeLongform;
  await ui.compactNow();
  assert.deepEqual(calls.map(c => c[0]), ['/api/chat/demo/memory/preview']);
  assert.match(pop.innerHTML, /1–4.*500/);
  const share = control('#memShare');
  share.checked = true;
  share.onchange();
  assert.equal(ui.consumeSharing('demo'), 'text');
  assert.equal(ui.consumeSharing('demo'), 'private');
  share.onchange();
  model = 'beta';
  assert.equal(ui.consumeSharing('demo'), 'private');
  model = 'alpha';
  await control('#memCompactBtn').onclick({currentTarget: {}});
  assert.equal(calls[1][1].preview_id, 'p');
  net = -120;
  await ui.compactNow();
  assert.match(pop.innerHTML, /预计增加 120 字符/);
  assert.match(pop.innerHTML, /id="memCompactBtn" disabled/);
  await control('#memCompactBtn').onclick({currentTarget: {}});
  assert.equal(calls.filter(([url]) => url.endsWith('/compact')).length, 1);
});

test('forkPlan locates branch cut and disambiguates duplicate user messages', () => {
  const core = loadCore();
  const history = [
    { type: 'user', text: '继续' },
    { type: 'agent', text: 'a' },
    { type: 'user', text: '改成迭代' },
    { type: 'agent', text: 'b' },
    { type: 'user', text: '继续' },
    { type: 'agent', text: 'c' },
  ];
  assert.deepEqual(Array.from(core.userIndices(history)), [0, 2, 4]);
  const first = core.forkPlan(history, 0);
  assert.equal(first.histIdx, 0);
  assert.equal(first.sameAfter, 1);
  assert.equal(first.userFromEnd, 3);
  assert.equal(first.kept.length, 0);

  const mid = core.forkPlan(history, 1);
  assert.equal(mid.histIdx, 2);
  assert.equal(mid.sameAfter, 0);
  assert.equal(mid.userFromEnd, 2);
  assert.equal(mid.kept.length, 2);
});

test('siblingsAt returns ordered parent and branches for both parent and child views', () => {
  const core = loadCore();
  const parent = { id: 't1', branch: null };
  const b1 = { id: 't2', branch: { root: 't1', parent: 't1', turn: 1, created: 100 } };
  const b2 = { id: 't3', branch: { root: 't1', parent: 't1', turn: 1, created: 200 } };
  const otherTurn = { id: 't4', branch: { root: 't1', parent: 't1', turn: 0, created: 150 } };
  const threads = [b2, parent, otherTurn, b1];

  assert.deepEqual(Array.from(core.siblingsAt(threads, parent, 1).map(t => t.id)), ['t1', 't2', 't3']);
  assert.deepEqual(Array.from(core.siblingsAt(threads, b1, 1).map(t => t.id)), ['t1', 't2', 't3']);
  assert.deepEqual(Array.from(core.siblingsAt(threads, b2, 0)), []);
  assert.deepEqual(Array.from(core.siblingsAt(threads, parent, 0).map(t => t.id)), ['t1', 't4']);
});

test('memoryLabel formats zh and en labels only when overflow exists', () => {
  const zh = loadCore('zh');
  assert.equal(zh.memoryLabel(null), '');
  assert.equal(zh.memoryLabel({ covers: 0 }), '');
  assert.equal(zh.memoryLabel({ covers: 42 }), '记忆 · 42');

  const en = loadCore('en');
  assert.equal(en.memoryLabel({ covers: 42 }), 'Memory · 42');
});

test('stable sequence cursors keep repeated branch text separate across pages', () => {
  const core = loadCore();
  const parent={id:'parent'};
  const a={id:'early',branch:{parent:'parent',turn:0,source_seq:3,origText:'继续',created:1}};
  const b={id:'late',branch:{parent:'parent',turn:0,source_seq:203,origText:'继续',created:2}};
  const threads=[parent,a,b];
  assert.deepEqual(Array.from(core.siblingsAt(threads,parent,0,'继续',203).map(t=>t.id)),['parent','late']);
  assert.deepEqual(Array.from(core.siblingsAt(threads,b,0,'继续',203).map(t=>t.id)),['parent','late']);
  assert.equal(core.forkPlan([{type:'user',text:'继续',seq:203}],0).userSeq,203);
});

test('decorate maps virtualized data-vl-index and live trailing user messages to real turn indices', () => {
  const history = [];
  for (let i = 0; i < 200; i++) {
    history.push({ type: 'user', text: 'turn ' + i, seq: i * 2 + 1 });
    history.push({ type: 'agent', text: 'reply ' + i, seq: i * 2 + 2 });
  }
  history.push({ type: 'user', text: 'live turn 200', seq: 401 });

  const makeEl = (text, vlIndex) => {
    const classes = new Set(['msg', 'u']);
    const children = [];
    const el = {
      dataset: vlIndex !== undefined ? { rawText: text, vlIndex: String(vlIndex) } : { rawText: text },
      classList: {
        add: (...cs) => cs.forEach(c => classes.add(c)),
        remove: (...cs) => cs.forEach(c => classes.delete(c)),
        contains: (c) => classes.has(c),
        toggle: (c, force) => (force ? classes.add(c) : classes.delete(c)),
      },
      children,
      appendChild: (c) => { children.push(c); return c; },
      querySelector: (sel) => {
        if (sel === ':scope > .msg-u-actions') return children.find(c => c.className === 'msg-u-actions') || null;
        return null;
      },
      querySelectorAll: () => [],
    };
    return el;
  };

  const makeGeneric = (tag) => {
    const children = [];
    return {
      tagName: tag, className: '', innerHTML: '', title: '', type: '',
      dataset: {},
      setAttribute() {}, addEventListener() {},
      appendChild(c) { children.push(c); return c; },
      prepend(c) { children.unshift(c); return c; },
      querySelector(sel) {
        if (sel === '.branch-nav') return children.find(c => c.className === 'branch-nav') || null;
        return null;
      },
      querySelectorAll() { return []; },
      remove() {},
      children,
    };
  };

  const vlEl198 = makeEl('turn 198', 396);
  const vlEl199 = makeEl('turn 199', 398);
  const liveEl200 = makeEl('live turn 200');
  const vlHost = { contains: (el) => el === vlEl198 || el === vlEl199 };
  const box = {
    querySelector: (sel) => (sel === '[data-virtual-list-host="1"]' ? vlHost : null),
    querySelectorAll: (sel) => {
      if (sel === '.msg.u') return [vlEl198, vlEl199, liveEl200];
      if (sel === ':scope > .msg.u') return [liveEl200];
      return [];
    },
  };

  const parent = { id: 't-parent', branch: null };
  const branch198 = { id: 't-b198', branch: { root: 't-parent', parent: 't-parent', turn: 198, source_seq: 397, origText: 'turn 198', editedText: 'edited 198', created: 100 } };
  const branch200 = { id: 't-b200', branch: { root: 't-parent', parent: 't-parent', turn: 200, source_seq: 401, origText: 'live turn 200', editedText: 'edited 200', created: 200 } };

  const context = vm.createContext({
    lang: 'zh',
    chatHistory: history,
    currentThreadKey: 't-parent',
    readThreads: () => [parent, branch198, branch200],
    loadThread() {},
    document: {
      readyState: 'loading',
      addEventListener() {},
      getElementById: (id) => (id === 'chatMessages' ? box : null),
      createElement: makeGeneric,
      querySelectorAll: () => [vlEl198, vlEl199, liveEl200],
    },
    setTimeout,
  });
  context.window = context;
  vm.runInContext(readFileSync(new URL('../src/ccode/static/longform.js', import.meta.url), 'utf8'), context);
  context.CcodeLongform.decorate([parent, branch198, branch200]);

  assert.equal(vlEl198.classList.contains('has-branches'), true, 'virtualized turn 198 matches branch at turn 198');
  assert.equal(vlEl199.classList.contains('has-branches'), false, 'virtualized turn 199 has no branch');
  assert.equal(liveEl200.classList.contains('has-branches'), true, 'live trailing turn 200 matches branch at turn 200');
});
