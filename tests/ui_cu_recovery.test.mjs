import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const htmlSrc = fs.readFileSync(new URL('../src/ccode/static/index.html', import.meta.url), 'utf8');
const cuSrc = fs.readFileSync(new URL('../src/ccode/static/computer-use.js', import.meta.url), 'utf8');

function setup() {
  const box = { children: [], append(el) { this.children.push(el); }, replaceChildren() { this.children = []; } };
  const input = {value: ''};
  const calls = [];
  const els = {cuConversationControls: box, userInput: input};
  const sandbox = {document: { getElementById: id => els[id], createElement: () => ({}), addEventListener() {} },
    window: {}, conversationId: 'A', lang: 'zh',
    fetch: async (url, opts) => {
      if (opts?.method === 'POST') calls.push([url, JSON.parse(opts.body)]);
      return {ok:true, json:async () => ({ok:true})};
    }, sendMessage() { calls.push(input.value); }};
  vm.runInNewContext(cuSrc, sandbox);
  return {sandbox, box, calls, input, event: e => sandbox.ccodeComputerProgress(e, 'A')};
}

test('Chat approval names the window, destination and action and never crosses conversations', async () => {
  assert.match(htmlSrc, /id="cuConversationControls"/);
  const {sandbox, box, calls, event} = setup();
  event({phase:'approval', generation:2, pending_approvals:[{
    conversation_id:'A', token:'one', automatic:true, status:'pending', window_title:'Draft', scope:'Editor#2',
    data_destination:'local', purpose:'scroll', allow_task_scope:true, expires_at:Date.now()/1000+60,
  }]});
  assert.match(box.children[0].textContent, /Editor#2.*Draft.*scroll.*local/);
  const allow = box.children.find(el => el.textContent === '本任务允许同类操作');
  await allow.onclick();
  assert.equal(calls[0][1].decision, 'allow_task');
  sandbox.conversationId = 'B';
  await allow.onclick();
  assert.equal(calls.length, 1);
});

test('Window generations reject late frames, recheck preserves drafts and never resends a goal', async () => {
  const {sandbox, box, calls, input, event} = setup();
  const first = {phase:'execute', generation:1, app:'A', preview_url:'/old', cursor:{seq:1}};
  event(first);
  event({phase:'switch', generation:2, app:'B'});
  event(first);
  const state = sandbox.ccodeComputerHudState();
  assert.equal(state.app, 'B');
  assert.equal(state.previewUrl, '');
  assert.equal(state.cursor, null);
  event({phase:'end', generation:2, checkpoint:{id:'abc', recheck:true, pending:true, verified:1}});
  assert.equal(sandbox.ccodeComputerHudState().visible, false);
  const recheck = box.children.find(el => el.textContent === '重新查看结果');
  input.value = 'draft';
  await recheck.onclick();
  assert.equal(input.value, 'draft');
  assert.equal(calls.length, 0);
  input.value = '';
  await recheck.onclick();
  assert.equal(calls[0], '@computer 重新查看结果 abc');
});

const json = data => ({ok:true, json:async () => data});
const tick = () => new Promise(setImmediate);

test('Takeover and E-stop require positive acknowledgement; writes are never retried', async () => {
  const {sandbox} = setup();
  const notices = [], writes = [];
  sandbox.toast = m => notices.push(m);
  const responses = [
    {ok:false, status:503, json:async () => ({})},
    json({ok:false}), null, json({ok:true, emergency_stopped:false}),
    json({ok:true, emergency_stopped:true}),
  ];
  sandbox.fetch = async (url, opts) => {
    if (opts?.method !== 'POST') return json({});
    writes.push(url);
    const response = responses.shift();
    if (!response) throw new Error('offline');
    return response;
  };
  assert.equal(await sandbox.ccodeComputerTakeover(), null);
  assert.equal(await sandbox.ccodeComputerTakeover(), null);
  assert.equal(await sandbox.ccodeComputerEmergencyStop(), null);
  assert.equal(await sandbox.ccodeComputerEmergencyStop(), null);
  assert.equal(notices.length, 4);
  for (const msg of notices) assert.match(msg, /操作未确认/);
  assert.equal((await sandbox.ccodeComputerEmergencyStop()).emergency_stopped, true);
  assert.match(notices[4], /已确认全局紧急停止/);
  assert.equal(writes.length, 5);
});

test('Slow window enumeration does not block status or reset an unchanged approval', async () => {
  const {sandbox} = setup();
  let finish, renders = 0, token = 'first';
  const els = {cuStateBadge:{}, cuWindowPicker:{value:''}, cuApprovalList:{
    set innerHTML(value) { if (value) renders++; }, querySelectorAll:() => [],
  }};
  sandbox.document.getElementById = id => els[id];
  sandbox.fetch = async url => url.endsWith('/windows') ? new Promise(resolve => {finish = resolve;}) :
    json({session:{state:'paused', generation:2, task_active:false, authorized_hwnd:10},
          pending_approvals:[{token, requires_extra_confirm:true}]});
  const first = sandbox.ccodeRefreshComputerPanel(true);
  await tick();
  assert.equal(els.cuStateBadge.textContent, '已暂停');
  await sandbox.ccodeRefreshComputerPanel(false);
  assert.equal(renders, 1);
  finish(json({windows:[{hwnd:10, app:'Editor'}]}));
  await first;
  await tick();
  assert.match(els.cuWindowPicker.innerHTML, /Editor/);
  token = 'second';
  await sandbox.ccodeRefreshComputerPanel(false);
  assert.equal(renders, 2);
  assert.match(els.cuWindowPicker.innerHTML, /Editor/);
});

test('A late session stop and window list cannot clear the new conversation', async () => {
  const {sandbox, box, event} = setup();
  const els = {cuConversationControls:box, cuStateBadge:{}, cuWindowPicker:{value:''}};
  sandbox.document.getElementById = id => els[id];
  let stop, list;
  sandbox.fetch = async url => {
    if (url.endsWith('/windows')) return new Promise(resolve => {list = resolve;});
    if (url.endsWith('/stop')) return new Promise(resolve => {stop = resolve;});
    return json({});
  };
  await sandbox.ccodeRefreshComputerPanel(true);
  event({phase:'execute', generation:1});
  const pending = box.children.find(el => el.textContent === '停止').onclick();
  sandbox.conversationId = 'B';
  sandbox.ccodeResetComputerPanel();
  sandbox.ccodeComputerProgress({phase:'execute', generation:1, app:'Editor B'}, 'B');
  stop(json({ok:true,session:{state:'idle',generation:2,task_active:false}}));
  list(json({windows:[{hwnd:12, app:'Editor A'}]}));
  await pending;
  await tick();
  assert.equal(box.hidden, false);
  assert.doesNotMatch(els.cuWindowPicker.innerHTML, /Editor A/);
  assert.equal(sandbox.ccodeComputerHudState().active, true);
});

test('Concurrent decisions for one approval submit only once, then reconcile', async () => {
  const {sandbox, box, event} = setup();
  let resolve, writes = 0, reads = 0;
  sandbox.fetch = async (url, opts) => {
    if (opts.method === 'POST') {
      writes++;
      return new Promise(done => {resolve = done;});
    }
    reads++;
    return json({});
  };
  event({phase:'approval', generation:2, pending_approvals:[{
    conversation_id:'A', token:'one', automatic:true, status:'pending',
  }]});
  const first = box.children.find(el => el.textContent === '允许一次').onclick();
  await box.children.find(el => el.textContent === '拒绝').onclick();
  assert.equal(writes, 1);
  resolve(json({ok:true}));
  await first;
  assert.equal(reads, 2); // initial approval event and post-decision check
});

test('A delayed progress frame cannot reopen controls after a confirmed E-stop', async () => {
  const {sandbox, box, event} = setup();
  const els = {cuConversationControls:box, cuStateBadge:{}};
  sandbox.document.getElementById = id => els[id];
  sandbox.fetch = async (url, opts) => opts.method === 'POST'
    ? json({ok:true, emergency_stopped:true}) : {ok:false, status:503};
  await sandbox.ccodeComputerEmergencyStop();
  event({phase:'execute', generation:1, summary:'stale'});
  assert.equal(box.hidden, true);
  assert.equal(sandbox.ccodeComputerHudState().active, false);
});
