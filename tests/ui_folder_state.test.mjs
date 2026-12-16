import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';

class Element {
  constructor(tag) { this.tagName = tag; this.children = []; this.events = {}; this.value = ''; this.hidden = false; this.disabled = false; this.open = false; }
  append(...children) { this.children.push(...children); }
  after(element) { this.afterElement = element; }
  before(element) { this.beforeElement = element; }
  setAttribute() {}
  addEventListener(name, callback) { this.events[name] = callback; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  focus() {}
}
const flush = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
function fixture(initialId = 'chat', initialCache = {}) {
  const storage = new Map(Object.entries(initialCache));
  const calls = [];
  const body = new Element('body');
  const attach = new Element('button');
  const foot = new Element('div');
  const leave = new Element('button');
  let tick;
  const context = vm.createContext({
    window: {}, conversationId: initialId, console, URLSearchParams,
    document: {body, createElement: tag => new Element(tag), getElementById: id => id === 'leaveWorkspace' ? leave : ['attachBtn', 'composerModel'].includes(id) ? attach : null, querySelector: () => foot},
    localStorage: {getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key)},
    setInterval: callback => { tick = callback; },
    isChatBusy: () => false, busyMessage: () => '', toast() {},
    ensureConversationId: () => context.conversationId ||= 'created',
    fetch: (url, options = {}) => new Promise(resolve => calls.push({url, options, reply: (data, ok = true) => resolve({ok, json: async () => data})}))
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/folders.js', import.meta.url), 'utf8'), context);
  const dialog = body.children[0];
  const launch = attach.afterElement;
  const badge = launch?.afterElement || foot.beforeElement;
  return {context, calls, storage, dialog, leave, launch, badge, tick: () => tick(),
    actions: dialog.children.find(element => element.className === 'folder-actions').children};
}

test('effective terminal cwd does not become an attached project', async () => {
  const f = fixture();
  f.calls[0].reply({root: '/default/cwd', folder_path: null});
  await flush();
  assert.equal(f.context.window.ccodeFolderPath(), null);
  assert.equal(f.badge.hidden, true);
});

test('leave workspace keeps the binding on failure and clears only this thread on success', async () => {
  const f = fixture('chat', {ccode_folder_other: '/other'});
  f.calls[0].reply({root: '/repo', folder_path: '/repo'});
  await flush();
  assert.equal(f.leave.hidden, false);
  const first = f.leave.events.click();
  await f.leave.events.click();
  await flush();
  assert.equal(f.calls.length, 2);
  f.calls[1].reply({detail: 'busy'}, false);
  await first;
  assert.equal(f.context.window.ccodeFolderPath(), '/repo');
  assert.equal(f.leave.disabled, false);
  const retry = f.leave.events.click();
  await flush();
  assert.deepEqual(JSON.parse(f.calls[2].options.body), {conversation_id:'chat', folder_path:null});
  f.calls[2].reply({root:'/default', folder_path:null});
  await retry;
  assert.equal(f.leave.hidden, true);
  assert.equal(f.context.window.ccodeFolderPath(), null);
  assert.equal(f.context.conversationId, 'chat');
  assert.equal(f.storage.get('ccode_folder_other'), '/other');
});

test('legacy selection migration cannot overwrite a newer project selection', async () => {
  const f = fixture('chat', {ccode_folder_chat: '/legacy'});
  f.calls[0].reply({root: '/default', folder_path: null});
  await flush();
  assert.equal(JSON.parse(f.calls[1].options.body).folder_path, '/legacy');
  const removing = f.actions[3].events.click();
  await flush();
  assert.equal(f.calls.length, 2, 'new selection waits for the in-flight migration');
  f.calls[1].reply({root: '/legacy', folder_path: '/legacy'});
  await flush();
  assert.equal(JSON.parse(f.calls[2].options.body).folder_path, null);
  f.calls[2].reply({root: '/default', folder_path: null});
  await removing;
  assert.equal(f.context.window.ccodeFolderPath(), null);
  assert.equal(f.badge.hidden, true);
});

test('first folder preview survives observing its newly created conversation', async () => {
  const f = fixture(null);
  const reading = f.context.window.ccodeAttachFolder('/project');
  const project = f.calls.find(call => call.url.startsWith('/api/project'));
  const preview = f.calls.find(call => call.url === '/api/folders/read');
  f.tick();
  project.reply({root: '/default', folder_path: null});
  preview.reply({path: '/project', entries: [{kind: 'file', path: 'app.js'}], output: 'content', file_count: 1, skipped: [], next_offset: null});
  await reading;
  assert.equal(f.actions[2].disabled, false);
  const setting = f.actions[2].events.click();
  await flush();
  assert.equal(f.context.window.ccodeFolderPath(), null, 'do not cache before the server accepts');
  assert.equal(f.dialog.open, true);
  f.calls.at(-1).reply({root: '/project', folder_path: '/project'});
  await setting;
  assert.equal(f.context.window.ccodeFolderPath(), '/project');
  assert.equal(f.dialog.open, false);
});

test('a late preview response cannot enable attachment in another conversation', async () => {
  const f = fixture('first');
  f.calls[0].reply({root: '/default', folder_path: null});
  await flush();
  const reading = f.context.window.ccodeAttachFolder('/project');
  const preview = f.calls.find(call => call.url === '/api/folders/read');
  f.context.conversationId = 'second';
  f.tick();
  preview.reply({path: '/project', entries: [], output: 'old response', file_count: 0, skipped: [], next_offset: null});
  await reading;
  assert.equal(f.actions[2].disabled, true);
  assert.equal(f.context.window.ccodeFolderPath(), null);
});

test('large patch pages gate apply and reset scroll position when continuing', async () => {
  const f = fixture('chat', {'ccode_folder_chat': '/isolated'});
  f.calls[0].reply({root:'/isolated', folder_path:'/isolated'});
  await flush();
  const initial = f.actions[5].events.click();
  await flush();
  f.calls.at(-1).reply({root:'/isolated', source:'/source', sha256:'a'.repeat(64), bytes:200000,
    next_offset:100000, offset:0, diff:'first page', limited:true});
  await initial;

  f.calls[0].reply({root: '/isolated', folder_path: '/isolated'});
  await flush();
  const first = f.actions[5].events.click();
  await flush();
  f.calls.at(-1).reply({root:'/isolated', source:'/source', sha256:'a'.repeat(64), bytes:200000,
    offset:0, next_offset:100000, diff:'first page', limited:true});
  await first;
  assert.equal(f.actions[6].disabled, true);
  assert.equal(f.actions[7].hidden, false);
  const previews = f.dialog.children.filter(e => e.className === 'folder-preview');
  const diff = previews.at(-1);
  diff.scrollTop = 100;
  const next = f.actions[7].events.click();
  await flush();
  assert.ok(f.calls.at(-1).url.includes('offset=100000'));
  f.calls.at(-1).reply({root:'/isolated', source:'/source', sha256:'a'.repeat(64), bytes:200000,
    offset:100000, next_offset:null, diff:'last page', limited:false});
  await next;
  assert.equal(f.actions[6].disabled, false);
  assert.equal(f.actions[7].hidden, true);
  assert.equal(diff.scrollTop, 0);
  assert.equal(diff.textContent, 'last page');
});
