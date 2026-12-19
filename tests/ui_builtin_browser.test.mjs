import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const htmlSrc = fs.readFileSync(new URL('../src/ccode/static/index.html', import.meta.url), 'utf8');
const bpSrc = fs.readFileSync(new URL('../src/ccode/static/browser-pane.js', import.meta.url), 'utf8');
const appSrc = fs.readFileSync(new URL('../src/ccode/static/app.js', import.meta.url), 'utf8');

test('Built-in Browser pane markup, /browser command, tabs, login banner, and AI cursor render cleanly', () => {
  assert.match(htmlSrc, /id="browserPane"/);
  assert.match(htmlSrc, /id="tbBrowser"/);
  assert.match(htmlSrc, /id="irBrowser"/);
  assert.match(htmlSrc, /id="bpCanvas"/);
  assert.match(htmlSrc, /id="bpModeBtn"/);
  assert.match(htmlSrc, /browser-pane\.js/);
  assert.match(appSrc, /cmd:\s*'\/browser'/);

  const mkClassList = () => {
    const s = new Set();
    return {
      add: (c) => s.add(c),
      remove: (c) => s.delete(c),
      toggle: (c, f) => (f === undefined ? (s.has(c) ? s.delete(c) : s.add(c)) : (f ? s.add(c) : s.delete(c))),
      contains: (c) => s.has(c),
    };
  };
  const mkEl = () => {
    const spanChild = { textContent: '' };
    return {
      textContent: '',
      className: '',
      innerHTML: '',
      value: '',
      title: '',
      hidden: true,
      style: {},
      dataset: {},
      offsetWidth: 28,
      classList: mkClassList(),
      setAttribute() {},
      querySelector: () => spanChild,
      addEventListener() {},
    };
  };

  const els = {
    browserPane: mkEl(),
    tbBrowser: mkEl(),
    irBrowser: mkEl(),
    tbBrowserDot: mkEl(),
    bpUrlInput: mkEl(),
    bpReloadBtn: mkEl(),
    bpTabs: mkEl(),
    bpSessionBtn: mkEl(),
    bpModeBtn: mkEl(),
    bpBanner: mkEl(),
    bpAiBadge: mkEl(),
    bpAiCursor: mkEl(),
    bpAiRipple: mkEl(),
    bpAiTag: mkEl(),
    bpStartScreen: mkEl(),
    bpWindowNotice: mkEl(),
    bpCanvas: mkEl(),
    bpWinResumeBtn: mkEl(),
  };

  const sandbox = {
    globalThis: {},
    window: { devicePixelRatio: 2, innerWidth: 1280 },
    lang: 'zh',
    document: {
      activeElement: null,
      body: { classList: mkClassList() },
      getElementById: (id) => els[id] || null,
      addEventListener() {},
    },
    localStorage: { getItem: () => null, setItem() {} },
    Date,
    Math,
    Array,
    String,
    Number,
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(bpSrc, sandbox);

  // State update with logged-in hosts + awaiting_login banner + AI cursor
  sandbox.ccodeBrowserApplyState({
    running: true,
    mode: 'embedded',
    url: 'https://github.com/login',
    title: 'Sign in to GitHub',
    tabs: [{ id: 't1', title: 'Sign in to GitHub', url: 'https://github.com/login', active: true }],
    active_target_id: 't1',
    logged_in_hosts: [{ host: 'github.com', cookies: 8 }, { host: 'google.com', cookies: 5 }],
    ai_active: true,
    ai_paused: true,
    ai_status: 'awaiting_login',
    ai_message: '请完成 GitHub 登录',
    cursor: { x: 400, y: 300, rel_x: 0.4, rel_y: 0.35, action: 'click', label: 'Sign in', seq: 2 },
  });

  assert.match(els.bpTabs.innerHTML, /Sign in to GitHub/);
  assert.equal(els.bpUrlInput.value, 'https://github.com/login');
  assert.equal(els.bpSessionBtn.classList.contains('has-session'), true);
  assert.equal(els.bpBanner.hidden, false);
  assert.match(els.bpBanner.innerHTML, /我已登录，继续 AI/);
  assert.match(els.bpBanner.innerHTML, /弹出窗口登录/);
  assert.equal(els.bpAiCursor.hidden, false);
  assert.equal(els.bpAiCursor.style.left, '40.0%');
  assert.match(els.bpAiTag.textContent, /点击.*Sign in/);

  // High-risk approval state renders allow/deny buttons
  sandbox.ccodeBrowserApplyState({
    running: true,
    mode: 'embedded',
    ai_active: true,
    ai_paused: true,
    ai_status: 'awaiting_approval',
    pending_approval: { token: 'ap123', action: 'click', target: '删除仓库', reason: '确认删除仓库' },
  });
  assert.match(els.bpBanner.innerHTML, /data-bp-ap="allow"/);
  assert.match(els.bpBanner.innerHTML, /data-bp-ap="deny"/);
  sandbox.ccodeBrowserApplyState({ title: 'Updated while approval is pending' });
  assert.match(els.bpBanner.innerHTML, /ap123/);
});

test('browser drops stale sockets, stale tab frames and excess pending decodes', () => {
  const sockets = [], images = [], drawn = [];
  const classList = { contains: () => false, add() {}, remove() {} };
  const els = {
    browserPane: { style: {} },
    bpCanvas: {
      width: 800, height: 600,
      getContext: () => ({ clearRect() {}, drawImage: img => drawn.push(img.src.split(',')[1]) }),
    },
  };
  const sandbox = {
    window: { innerWidth: 1400 },
    document: { body: { classList }, getElementById: id => els[id], addEventListener() {} },
    localStorage: { getItem: () => null },
    setTimeout() {}, clearTimeout() {},
    Image: class { constructor() { images.push(this); } },
    WebSocket: class { constructor() { sockets.push(this); } close() {} },
    fetch: async () => ({ ok: false }),
  };
  vm.runInNewContext(bpSrc, sandbox);
  sandbox.ccodeBrowserApplyState({ running: true, active_target_id: 'a', url: 'https://example.com' });
  sandbox.ccodeOpenBrowser();
  sandbox.ccodeCloseBrowser();
  sandbox.ccodeOpenBrowser();
  const frame = (i, target_id, data) => sockets[i].onmessage({
    data: JSON.stringify({ type: 'frame', target_id, data }),
  });
  sockets[0].onclose();
  frame(0, 'a', 'stale socket');
  frame(1, 'a', 'stale decode');
  sandbox.ccodeBrowserApplyState({ active_target_id: 'b' });
  frame(1, 'a', 'stale tab');
  frame(1, 'b', 'superseded');
  frame(1, 'b', 'latest');
  assert.equal(images.length, 1);
  images[0].onload();
  images[1].onload();
  assert.deepEqual(drawn, ['latest']);
});
