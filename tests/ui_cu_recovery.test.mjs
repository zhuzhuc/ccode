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
      if (opts) calls.push([url, JSON.parse(opts.body)]);
      return {ok:true, json:async () => ({})};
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
