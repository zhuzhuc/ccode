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
