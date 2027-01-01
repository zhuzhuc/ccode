// Isolated browser integration: real UI + backend, deterministic local model.
import { spawn, execFileSync } from 'node:child_process';
import {createHash} from 'node:crypto';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync, realpathSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { resolve, dirname, delimiter } from 'node:path';
import { fileURLToPath } from 'node:url';
import net from 'node:net';
import assert from 'node:assert/strict';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const temp = mkdtempSync(resolve(tmpdir(), 'cyberfox-ui-'));
const out = resolve(root, 'build', 'ui-regression');
mkdirSync(out, { recursive: true });
const python = process.env.CYBERFOX_TEST_PYTHON || resolve(root, '.venv/bin/python');
const chromePath = process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const delay = ms => new Promise(r => setTimeout(r, ms));
async function freePort() {
  const server = net.createServer();
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  const port = server.address().port;
  await new Promise(r => server.close(r));
  return port;
}
const port = await freePort(), debugPort = await freePort();
const base = `http://127.0.0.1:${port}`;
let backend, chrome, ws;
let serverLogs = '', consoleErrors = [], pageErrors = [], requests = [];
writeFileSync(resolve(temp, 'mcp.json'), '{"servers":[]}');
writeFileSync(resolve(temp, 'skills.json'), '{"skills":[]}');
const runtimeDir = resolve(temp, 'runtime');
mkdirSync(runtimeDir);
const env = { ...process.env, CCODE_DATA_DIR:runtimeDir, PYTHONPATH: `${root}/src${delimiter}${root}/tests`,
  CYBERFOX_DATA_DIR: runtimeDir, CYBERFOX_TERMINAL_POLICY:'safe', CYBERFOX_MCP: resolve(temp, 'mcp.json'),
  CYBERFOX_SKILLS: resolve(temp, 'skills.json'), NO_PROXY: '127.0.0.1,localhost', no_proxy: '127.0.0.1,localhost' };
async function waitFor(fn, label, timeout = 15000) {
  const until = Date.now() + timeout;
  while (Date.now() < until) {
    try { if (await fn()) return; } catch {}
    await delay(100);
  }
  throw new Error(`Timed out: ${label}`);
}
async function startBackend() {
  backend = spawn(python, ['-m', 'uvicorn', 'ui_fixture:app', '--host', '127.0.0.1', '--port', String(port)], { cwd: temp, env, stdio: ['ignore','pipe','pipe'] });
  for (const stream of [backend.stdout, backend.stderr]) stream.on('data', d => serverLogs += d);
  await waitFor(async () => (await fetch(base + '/api/providers')).ok, 'backend ready');
}
async function stop(proc) {
  if (!proc || proc.exitCode !== null) return;
  const exited = new Promise(r => proc.once('exit', r));
  proc.kill('SIGTERM');
  const timer = setTimeout(() => proc.kill('SIGKILL'), 4000);
  await exited; clearTimeout(timer);
}
let seq = 0;
const pending = new Map();
function cdp(method, params = {}) {
  const id = ++seq;
  return new Promise((res, rej) => {
    const timer = setTimeout(() => { pending.delete(id); rej(new Error('CDP timeout: ' + method)); }, 12000);
    pending.set(id, { res, rej, timer });
    ws.send(JSON.stringify({ id, method, params }));
  });
}
async function evaluate(expression) {
  const result = await cdp('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
  return result.result?.value;
}
async function click(selector) {
  await delay(350);
  const box = await evaluate(`(() => { const e = document.querySelector(${JSON.stringify(selector)}); if (!e) throw Error('Missing element'); e.scrollIntoView({block:'center',behavior:'instant'}); const b = e.getBoundingClientRect(); return {x:b.x+b.width/2,y:b.y+b.height/2,w:b.width,h:b.height}; })()`);
  if (!box.w || !box.h) console.log('DOM STATE', await evaluate("({termHidden:document.querySelector('#terminalDrawer').hidden,termStyle:getComputedStyle(document.querySelector('#terminalDrawer')).display,termHTML:document.querySelector('#terminalDrawer').outerHTML.slice(0,500),body:document.body.dataset,report:getComputedStyle(document.querySelector('#reportOverlay')).display})"));
  assert.ok(box.w && box.h, 'Visible: ' + selector);
  await cdp('Input.dispatchMouseEvent', { type: 'mousePressed', x: box.x, y: box.y, button: 'left', clickCount: 1 });
  await cdp('Input.dispatchMouseEvent', { type: 'mouseReleased', x: box.x, y: box.y, button: 'left', clickCount: 1 });
}
async function field(selector, value, event = 'input') {
  await evaluate(`(() => { const e=document.querySelector(${JSON.stringify(selector)}); e.value=${JSON.stringify(value)}; e.dispatchEvent(new Event(${JSON.stringify(event)},{bubbles:true})); })()`);
}
async function send(message) { await field('#userInput', message); await click('#sendBtn'); }
async function idle() { await waitFor(() => evaluate('!isChatBusy()'), 'turn settled'); }
function pass(label) { console.log('PASS ' + label); }
async function checkWorkspaceViews() {
  async function switchTab(strip, key, keyCode, expected) {
    await evaluate(`document.querySelector('#${strip} [aria-selected=true]').focus()`);
    for (const type of ['keyDown', 'keyUp']) {
      await cdp('Input.dispatchKeyEvent', {type, key, code:key, windowsVirtualKeyCode:keyCode});
    }
    assert.ok(await evaluate(`document.activeElement.matches('#${strip} [aria-selected=true][tabindex="0"][${expected}]')`), key);
    assert.equal(await evaluate(`document.querySelectorAll('#${strip} [tabindex="0"]').length`), 1);
  }
  async function checkWelcome() {
    await waitFor(() => evaluate("document.querySelector('.home-title')?.offsetHeight > 0"), 'new conversation');
    assert.ok(await evaluate(`(() => {
      const field = document.querySelector('#composerMain').getBoundingClientRect();
      const actions = document.querySelectorAll('#homeTools .start-actions button');
      return document.querySelector('.home-title').getBoundingClientRect().bottom < field.top &&
        actions.length === 4 && Array.from(actions).every(button => {
          const rect = button.getBoundingClientRect();
          return rect.top > field.bottom && rect.bottom <= innerHeight && rect.left >= 0 && rect.right <= innerWidth;
        });
    })()`), 'greeting, input and shortcuts do not overlap');
  }
  await checkWelcome();
  await click('.home-examples summary');
  assert.ok(await evaluate("document.querySelector('.home-prompt-chip').offsetHeight > 0"));
  await click('.home-examples summary');
  await switchTab('chatViewTabs', 'ArrowRight', 39, 'data-chat-subview=trace');
  assert.equal(await evaluate('document.body.dataset.chatSubview'), 'trace');
  assert.equal(await evaluate("document.querySelector('#homeTools').offsetHeight"), 0);
  assert.ok(await evaluate("document.querySelector('#traceFeed .ui-empty')?.offsetWidth > 0"));
  await switchTab('chatViewTabs', 'ArrowLeft', 37, 'data-chat-subview=chat');
  await evaluate('openRightbar()');
  await waitFor(() => evaluate("document.querySelector('#artifactEmpty .ui-icon')?.getBoundingClientRect().width > 0"), 'artifact placeholder');
  await switchTab('rightbarTabs', 'End', 35, 'data-rb-tab=computer');
  await waitFor(() => evaluate(`Array.from(document.querySelectorAll('#rightbarTabs, .rb-tab'))
    .every(el => el.clientWidth && el.scrollWidth <= el.clientWidth + 1)`), 'right panel labels fit');
  await switchTab('rightbarTabs', 'Home', 36, 'data-rb-tab=artifacts');
  await evaluate('closeRightbar()');

  await cdp('Emulation.setDeviceMetricsOverride', {width:390, height:844, deviceScaleFactor:1, mobile:false});
  try {
    await checkWelcome();
    await click('#composerSandboxBtn');
    await waitFor(() => evaluate(`(() => {
      const menu = document.querySelector('#composerSandboxPop').getBoundingClientRect();
      const bounds = document.querySelector('.main').getBoundingClientRect();
      return menu.height > 0 && menu.top >= bounds.top && menu.left >= bounds.left && menu.right <= bounds.right;
    })()`), 'sandbox options stay within the workspace');
    await click('#composerSandboxBtn');
    for (const view of ['plugins', 'skills']) {
      await evaluate(`CCodeWorkspace.show('${view}')`);
      await waitFor(() => evaluate(`document.querySelector('#extensionView .extension-header')?.offsetHeight > 0`), view);
      assert.ok(await evaluate(`document.querySelector('#extensionView .extension-header').offsetHeight < 200`), view);
      if (view === 'skills') {
        await waitFor(() => evaluate("!!document.querySelector('#extensionResults .skill-card')"), 'skills loaded');
        await field('#extensionSearch', 'no-such-skill-7a991');
        await click('[data-w-action="clearFilters"]');
        assert.ok(await evaluate("document.activeElement.id === 'extensionSearch' && !document.activeElement.value && !!document.querySelector('.skill-card')"));
      }
    }
    await evaluate("CCodeWorkspace.show('chat');openSettings();selectSettingsSection('usage')");
    await waitFor(() => evaluate("document.querySelector('.qd-quota-head')?.offsetWidth > 0"), 'usage dashboard');
    assert.ok(await evaluate(`Array.from(document.querySelectorAll('#settingsPanel .settings-body, .qd-panel'))
      .every(el => el.scrollWidth <= el.clientWidth + 1)`), 'usage fits narrow screens');
    await evaluate("document.querySelector('[data-qd-trend=daily]').focus()");
    for (const type of ['keyDown', 'keyUp']) {
      await cdp('Input.dispatchKeyEvent', {type, key:'ArrowRight', code:'ArrowRight', windowsVirtualKeyCode:39});
    }
    assert.ok(await evaluate("document.activeElement.matches('[data-qd-trend=weekly][aria-selected=true]')"), 'usage selection retains focus after redraw');
    await click('[data-qd-trend=daily]');
  } finally {
    await evaluate('closeSettings()');
    await cdp('Emulation.clearDeviceMetricsOverride');
  }
  await click('#openTaskStudio');
  await waitFor(() => evaluate("!!document.querySelector('#taskStudio .ui-empty button')"), 'empty task list');
  await click('#taskStudio .ui-empty button');
  assert.ok(await evaluate("!document.querySelector('#taskStudio').open && document.activeElement.id === 'userInput'"));
  pass('keyboard navigation, right panel labels and narrow workspace layouts');
}

async function checkScheme7() {
  const missing = await evaluate(`['wsCodeBtn','irSettings','rightbarTabs','terminalDrawer','browserPane',
    'computerPanel','agentBoardView','extensionView','taskStudio','officeReader','composerMain','promptSuggestions']
    .filter(id=>!document.getElementById(id))`);
  assert.deepEqual(missing, []);
  const choose = (key, value) => evaluate(`document.querySelector('[data-pref="${key}"] [data-choice="${value}"]').click()`);
  for (const [key, values] of Object.entries({
    ui_skin:['elements','editorial','precision','classic','hybrid'],
    settings_layout:['sheet','inspector','split'],
    topbar_tools:['compact','expanded'],
    prompt_suggestions:['0','1']
  })) {
    for (const value of values) {
      await choose(key,value);
      assert.deepEqual(await evaluate(`[document.body.getAttribute('data-${key.replaceAll('_','-')}'),localStorage.getItem('ccode_${key}')]`),[value,value]);
      if (key === 'prompt_suggestions') assert.equal(await evaluate('document.querySelector("#promptSuggestions").hidden'), value === '0');
    }
  }
  const result = await evaluate(`(() => {
    const input = document.getElementById('userInput'), before = chatHistory.length;
    const old = input.value;
    input.value = 'draft';
    document.querySelector('#promptSuggestions button').click();
    const filled = input.value;
    input.value = old;
    input.dispatchEvent(new Event('input',{bubbles:true}));
    return [filled.startsWith('draft') && filled.length > 5, before === chatHistory.length];
  })()`);
  assert.deepEqual(result,[true,true]);
  pass('Scheme 7 switches skins and layouts in place; suggestions append without sending');
}

async function checkAppearance() {
  await click('#irSettings');
  await click('[data-settings-section="appearance"]');
  assert.equal(await evaluate("document.querySelectorAll('#workspacePalettes [data-palette]').length"), 28);
  await click('#themeToggle [data-theme="system"]');
  await evaluate("document.querySelector('[data-palette=Lagoon]').focus()");
  for (const type of ['keyDown','keyUp']) {
    await cdp('Input.dispatchKeyEvent', {type, key:'Enter', code:'Enter', windowsVirtualKeyCode:13, text:type === 'keyDown' ? '\r' : ''});
  }
  assert.equal(await evaluate('document.activeElement.dataset.palette'), 'Lagoon');
  await click('[data-code-theme-id="linen"]');
  for (const [mode,canvas] of [['light','#f5fbfb'], ['dark','#0c2027']]) {
    await cdp('Emulation.setEmulatedMedia', {features:[{name:'prefers-color-scheme',value:mode}]});
    await waitFor(() => evaluate(`getComputedStyle(document.body).getPropertyValue('--canvas').trim() === '${canvas}'`), mode + ' palette');
    assert.equal(await evaluate("document.body.dataset.theme"), 'system');
    assert.equal(await evaluate("document.querySelector('[data-palette][aria-pressed=true]').dataset.palette"), 'Lagoon');
    await waitFor(() => evaluate("getComputedStyle(document.querySelector('.ct-preview')).backgroundColor === 'rgb(255, 249, 236)'"), 'independent syntax theme');
    assert.equal(await evaluate("JSON.parse(localStorage.getItem('ccode_appearance_v1')).preset"), 'Lagoon');
  }
  await click('#workspacePalettes summary');
  await click('[data-palette="GitHub Light"]');
  assert.equal(await evaluate('document.body.dataset.theme'), 'light');
  await click('#resetPalette');
  assert.equal(await evaluate("document.querySelectorAll('[data-palette][aria-pressed=true]').length"), 0);
  assert.equal(await evaluate("localStorage.getItem('ccode.code_theme')"), 'linen');
  await click('[data-code-theme-id="auto"]');
  await cdp('Emulation.setEmulatedMedia', {features:[]});
  await click('#themeToggle [data-theme="system"]');
  await click('#settingsClose');
  pass('adaptive and fixed workspace palettes, reset and independent code themes');
}

async function checkChatOverlays() {
  // Resize while the panel stays open, including after the composer grows.
  const draft = Array.from({length: 15}, (_, i) => '草稿 ' + i).join('\n');
  await click('#memoryPill');
  await waitFor(() => evaluate("!!document.querySelector('#memSave')"), 'memory settings loaded');
  await field('#userInput', draft);
  for (const [width, height] of [[1024, 600], [390, 844], [320, 520]]) {
    await cdp('Emulation.setDeviceMetricsOverride', {width, height, deviceScaleFactor: 1, mobile: false});
    await waitFor(() => evaluate(`(() => {
      const pop = document.querySelector('#memoryPop');
      pop.scrollTop = 0;
      const b = pop.getBoundingClientRect();
      const title = pop.querySelector('.mem-head').getBoundingClientRect();
      return innerWidth === ${width} && b.left >= 0 && b.right <= innerWidth &&
        b.top >= document.querySelector('#chatScroll').getBoundingClientRect().top &&
        b.bottom <= innerHeight && pop.scrollWidth <= pop.clientWidth &&
        pop.contains(document.elementFromPoint(title.x + 5, title.y + 5));
    })()`), 'memory panel bounds at ' + width);
    await evaluate("document.querySelector('#memoryPop').scrollTop = document.querySelector('#memoryPop').scrollHeight");
    await waitFor(() => evaluate(`(() => {
      const button = document.querySelector('#memSave');
      const b = button.getBoundingClientRect();
      return button.contains(document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2));
    })()`), 'memory save button reachable at ' + width);
  }
  await cdp('Emulation.clearDeviceMetricsOverride');
  await click('#memoryPill');
  assert.equal(await evaluate("document.querySelector('#userInput').value"), draft);
  await field('#userInput', '');
  pass('memory panel stays reachable with a multiline draft on small screens');

  await evaluate("document.querySelector('#userInput').focus(); CcodeLongform.toggleSearch(true)");
  await waitFor(() => evaluate("document.activeElement.id === 'chatSearchInput'"), 'find input focused');
  await field('#chatSearchInput', 'hello');
  await waitFor(() => evaluate("document.querySelector('#chatSearchCount').textContent === '1/2'"), 'two hello matches');
  await evaluate("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key:'Escape', bubbles:true, isComposing:true}))");
  assert.equal(await evaluate("document.querySelector('#chatSearchBar').hidden"), false);
  await click('#chatSearchNext');
  assert.equal(await evaluate("document.querySelector('#chatSearchCount').textContent"), '2/2');
  for (const type of ['keyDown', 'keyUp']) {
    await cdp('Input.dispatchKeyEvent', {type, key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27});
  }
  assert.ok(await evaluate("document.querySelector('#chatSearchBar').hidden && !document.querySelector('mark.chat-find-hit')"));
  assert.equal(await evaluate('document.activeElement.id'), 'userInput');
  await evaluate('CcodeLongform.resetSearch()');
  pass('Escape after find navigation clears highlights and restores focus without interrupting IME');

  // No terminal session or click handler: exercise just the polling renderer.
  const cards = await evaluate(`(() => {
    const host = document.createElement('div');
    document.body.appendChild(host);
    try {
      const row = {id: 41, command: 'fixture', note: 'pending'};
      renderTermPending([row], host);
      const button = host.querySelector('[data-approve-deny]');
      button.focus();
      renderTermPending([{...row}], host);
      const focused = document.activeElement === button && button.isConnected;
      renderTermPending([{...row, note: 'changed'}], host);
      const updated = host.textContent.includes('changed');
      host.replaceChildren();
      renderTermPending([row], host);
      const restored = !!host.querySelector('[data-approve]');
      renderTermPending([], host);
      return {focused, updated, restored, cleared: !host.childElementCount};
    } finally { host.remove(); }
  })()`);
  assert.deepEqual(cards, {focused:true, updated:true, restored:true, cleared:true});
  pass('unchanged pending cards preserve focus, changed and cleared cards refresh');
}

async function openTerminal() {
  await evaluate('toggleTerminal(true)');
  await waitFor(() => evaluate("!document.querySelector('#terminalDrawer').hidden"), 'terminal open');
}
async function configure(url = base + '/fixture/v1') {
  await click('#irSettings');
  await waitFor(() => evaluate("document.querySelector('#settingsPanel').classList.contains('open')"), 'settings open');
  await field('#providerSelect', 'custom', 'change');
  await field('#customBaseUrl', url);
  await field('#modelCustom', 'fixture-model');
  await field('#targetUrl', base + '/fixture/target');
  await click('#settingsClose');
  await waitFor(() => evaluate("!document.querySelector('#settingsPanel').classList.contains('open')"), 'settings closed');
}
try {
  await startBackend();
  chrome = spawn(chromePath, ['--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    `--remote-debugging-port=${debugPort}`, `--user-data-dir=${temp}/chrome`, '--window-size=1440,980', 'about:blank'], {stdio:'ignore'});
  let target;
  await waitFor(async () => { const tabs = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json(); target=tabs.find(t=>t.type==='page'); return target; }, 'Chrome ready');
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise(r => ws.addEventListener('open', r, {once:true}));
  ws.addEventListener('message', ev => {
    const message = JSON.parse(ev.data);
    const p = pending.get(message.id);
    if (p) { clearTimeout(p.timer); pending.delete(message.id); message.error ? p.rej(new Error(JSON.stringify(message.error))) : p.res(message.result); }
    if (message.method === 'Runtime.exceptionThrown') pageErrors.push(message.params.exceptionDetails.exception?.description || message.params.exceptionDetails.text);
    if (message.method === 'Runtime.consoleAPICalled' && message.params.type === 'error') consoleErrors.push(message.params.args.map(a=>a.value).join(' '));
    if (message.method === 'Network.requestWillBeSent') requests.push({url:message.params.request.url, method:message.params.request.method});
  });
  await cdp('Runtime.enable'); await cdp('Page.enable'); await cdp('Network.enable');
  await cdp('Page.navigate', {url:base});
  await waitFor(() => evaluate("!!document.querySelector('#userInput') && typeof sendMessage === 'function' && document.readyState === 'complete'"), 'UI ready');
  await checkWorkspaceViews();
  await checkScheme7();
  await checkAppearance();
  await configure();
  await send('hello'); await idle();
  assert.ok(await evaluate("chatHistory.at(-1).text.startsWith('Hello!')"));
  assert.equal(await evaluate("document.querySelector('#homeTools').offsetHeight"), 0);
  assert.ok(await evaluate("document.querySelector('#composerMain').getBoundingClientRect().bottom > innerHeight * 0.85"));
  assert.equal(await evaluate("document.querySelectorAll('.turn-foot,.turn-detail,.chat-steps,.task-done,.working').length"), 0);
  assert.equal(await evaluate("document.querySelectorAll('.harness-activity:not([hidden])').length"), 0);
  let shot = await cdp('Page.captureScreenshot', {format:'png'});
  writeFileSync(resolve(out,'harness-hello.png'), Buffer.from(shot.data,'base64'));
  pass('hello produces one direct answer with no tool loop or fake task UI');
  await checkChatOverlays();
  await send('运行本地验证');
  await waitFor(() => evaluate("!!document.querySelector('.harness-step[data-status=running]')"), 'tool shown before completion');
  shot = await cdp('Page.captureScreenshot', {format:'png'});
  writeFileSync(resolve(out,'harness-running.png'), Buffer.from(shot.data,'base64'));
  await idle();
  assert.equal(await evaluate("document.querySelectorAll('.harness-step').length"), 1);
  assert.equal(await evaluate("document.querySelectorAll('.harness-step > details[open]').length"), 0);
  assert.ok(await evaluate("chatHistory.at(-1).text.includes('harness-flow-ok')"));
  shot = await cdp('Page.captureScreenshot', {format:'png'});
  writeFileSync(resolve(out,'harness-completed.png'), Buffer.from(shot.data,'base64'));
  await click('.harness-step summary');
  assert.ok(await evaluate("document.querySelector('.harness-step pre').textContent.includes('harness-flow-ok')"));
  pass('real tool start and result share one row; individual command details expand');
  await send('测试审批流程');
  await waitFor(() => evaluate("!!document.querySelector('.cc-pill-main:not(:disabled)')"), 'inline approval visible');
  assert.ok(await evaluate('isChatBusy()'));
  shot = await cdp('Page.captureScreenshot', {format:'png'});
  writeFileSync(resolve(out,'harness-approval.png'), Buffer.from(shot.data,'base64'));
  await click('.cc-pill-main:not(:disabled)'); await idle();
  assert.ok(await evaluate("chatHistory.at(-1).text.includes('harness-approved')"));
  await send('测试拒绝流程');
  await waitFor(() => evaluate("!!document.querySelector('.cc-pill-deny:not(:disabled)')"), 'inline denial visible');
  await click('.cc-pill-deny:not(:disabled)'); await idle();
  assert.ok(await evaluate("chatHistory.at(-1).text.includes('命令没有执行')"));
  pass('inline approval resumes the same turn; denial returns without executing');

  await send('不要扫描，先解释一下扫描流程');
  await idle();
  assert.ok(await evaluate("document.querySelector('#chatMessages').textContent.includes('扫描流程说明')"));
  assert.equal(requests.filter(r => r.method === 'POST' && /\/api\/(runs|scan)$/.test(r.url)).length, 0);
  pass('custom model URL works; explanatory message does not scan');
  await send('请记住暗号 orange-42'); await idle();
  const first = await evaluate('({cid:conversationId, thread:currentThreadKey})');
  await openTerminal();
  await field('#termInput', 'cd /tmp && pwd'); await click('#termRunBtn');
  await waitFor(() => evaluate('!termInputBusy'), 'terminal command finished');
  await waitFor(() => evaluate("document.querySelector('#termCwd').textContent.includes('/tmp')"), 'cwd updated');
  await click('#termCloseBtn');
  await waitFor(() => evaluate("document.querySelector('#terminalDrawer').hidden"), 'terminal drawer closes');
  await click('#newThreadBtn');
  await send('新会话测试'); await idle();
  const second = await evaluate('conversationId');
  assert.notEqual(second, first.cid);
  const state = await (await fetch(base + '/api/terminal?session_id=' + second)).json();
  assert.equal(realpathSync(state.cwd), realpathSync(temp));
  pass('new conversation keeps prior memory and isolates terminal cwd');
  await evaluate(`loadThread(${JSON.stringify(first.thread)})`);
  await send('请告诉我暗号'); await idle();
  assert.ok(await evaluate("chatHistory.at(-1).text.includes('orange-42')"));
  await stop(backend); await startBackend();
  await evaluate("window.__beforeReload = true");
  await cdp('Page.reload');
  await waitFor(() => evaluate("!window.__beforeReload && document.readyState === 'complete' && !!document.querySelector('#userInput') && typeof isChatBusy === 'function'"), 'reload');
  await send('请告诉我暗号'); await idle();
  assert.ok(await evaluate("chatHistory.at(-1).text.includes('orange-42')"));
  pass('backend restart and page reload preserve model memory');
  await send('slow-response 请等待');
  await waitFor(() => evaluate('chatRequestActive'), 'slow turn started');
  const before = await evaluate('chatHistory.length');
  await field('#userInput', '不要重复提交');
  await evaluate("document.querySelector('#userInput').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))");
  await click('#newThreadBtn');
  assert.equal(await evaluate('conversationId'), first.cid);
  assert.equal(await evaluate('chatHistory.length'), before);
  await click('#sendBtn'); await idle();
  assert.ok(await evaluate("chatHistory.some(m=>m.text.includes('已停止本轮任务'))"));
  await send('停止后继续'); await idle();
  pass('follow-up is queued and thread switch blocked; Stop allows another turn');
  await configure(base + '/fixture/error/v1');
  await send('错误恢复测试'); await idle();
  assert.ok(await evaluate("chatHistory.at(-1).type === 'system'"));
  await configure();
  await send('恢复成功'); await idle();
  assert.ok(await evaluate("chatHistory.at(-1).type === 'agent'"));
  pass('request error restores controls and subsequent chat works');
  await send('扫描目标'); await waitFor(() => evaluate('!isChatBusy()'), 'scan complete', 20000);
  assert.ok(requests.some(r=>r.method === 'POST' && /\/api\/runs$/.test(r.url)));
  assert.ok(await evaluate("document.querySelectorAll('.run-timeline').length > 0"));
  pass('explicit scan renders run timeline and finishes');
  await openTerminal();
  await field('#termPolicy', 'safe', 'change');
  await field('#termInput', 'chmod u+x .'); await click('#termRunBtn');
  await waitFor(() => evaluate("!!document.querySelector('[data-approve]')"), 'approval visible');
  await click('[data-approve]');
  await waitFor(() => evaluate("!document.querySelector('[data-approve]')"), 'approval consumed');
  assert.ok(await evaluate("document.querySelector('#termLog').textContent.includes('exit 0')"));
  await click('#termCloseBtn');
  await waitFor(() => evaluate("document.querySelector('#terminalDrawer').hidden"), 'terminal drawer closes');
  pass('terminal approval UI resolves pending command');
  await openTerminal();
  await field('#termInput', 'sleep 30'); await click('#termRunBtn');
  await waitFor(() => evaluate("!document.querySelector('#termCancelBtn').hidden"), 'terminal stop available');
  await click('#termCancelBtn');
  await waitFor(() => evaluate('!termInputBusy'), 'terminal cancellation');
  await click('#termCloseBtn');
  await waitFor(() => evaluate("document.querySelector('#terminalDrawer').hidden"), 'terminal closes after cancellation');
  pass('manual terminal command can be stopped without waiting for timeout');

  await click('#irSettings');
  // Only exercise the local fixture. No key is persisted or provided to a network endpoint.
  await evaluate("window.__oldTheme = document.body.className; window.__oldCredentials = savedCredentials; savedCredentials = {custom:{saved:true,masked:'test-only'}}; renderApiKeyStatus()");
  for (const theme of ['light','dark']) {
    await evaluate(`document.body.classList.remove('theme-light','theme-dark'); document.body.classList.add('theme-${theme}'); document.querySelector('#customUrlPresets').scrollIntoView({block:'center',behavior:'instant'})`);
    await delay(350);
    const style = await evaluate(`(() => {
      const css = s => getComputedStyle(document.querySelector(s));
      return [css('#customUrlPresets').display, parseFloat(css('#customUrlPresets').gap), parseFloat(css('.cup-btn').borderRadius),
              parseFloat(css('#clearApiKeyBtn').borderRadius), css('#apiKeyStatus').display];
    })()`);
    assert.ok(style[0]==='flex' && style[1]>=5 && style[2]>=8 && style[3]>=4 && style[4]==='flex',JSON.stringify(style));
    const image = await cdp('Page.captureScreenshot',{format:'png'});
    writeFileSync(resolve(out,'models-'+theme+'.png'),Buffer.from(image.data,'base64'));
  }
  await evaluate("document.body.className = window.__oldTheme; savedCredentials = window.__oldCredentials; renderApiKeyStatus()");
  pass('light and dark model presets and credential controls have shared styles');
  await click('#testConnectionBtn');
  await waitFor(() => evaluate("!document.querySelector('#testConnectionBtn').disabled"), 'connection test');
  assert.ok(await evaluate("document.querySelector('#settingsPanel').textContent.includes('接口连接成功')"));
  await click('#settingsClose');
  pass('connection test probes the configured API');
  await click('#navPlugins');
  assert.ok(await evaluate("!document.querySelector('#extensionView').hidden"));
  await click('#navSkills');
  await waitFor(() => evaluate("document.querySelectorAll('.skill-card').length > 0"), 'skills rendered');
  await evaluate(`loadThread(${JSON.stringify(first.thread)})`);
  assert.ok(await evaluate("!document.querySelector('#inputArea').hidden"));
  pass('plugin and skill pages return to the same chat');
  // Upload through the actual file input; the document report must be shown.
  writeFileSync(resolve(temp, 'metrics.csv'), 'name,value\ncyberfox-marker,42\n');
  const doc = await cdp('DOM.getDocument');
  const inputNode = await cdp('DOM.querySelector', {nodeId:doc.root.nodeId, selector:'#fileInput'});
  await cdp('DOM.setFileInputFiles', {nodeId:inputNode.nodeId, files:[resolve(temp,'metrics.csv')]});
  await waitFor(() => evaluate('!!selectedFileId'), 'file uploaded');
  const uploadId = await evaluate('selectedFileId');
  await send('解析文件'); await idle();
  assert.ok(await evaluate("chatHistory.at(-1).text.includes('cyberfox-marker')"));
  assert.equal(requests.filter(r=>r.url.endsWith('/lsb')).length, 0);
  assert.ok(await evaluate("getComputedStyle(document.querySelector('#fileImageBtn')).display === 'none'"));
  pass('document upload renders parsed contents without image actions or LSB');
  await evaluate('scrollDown(true)');
  await delay(500);
  const screenshot = await cdp('Page.captureScreenshot', {format:'png'});
  writeFileSync(resolve(out,'desktop.png'), Buffer.from(screenshot.data,'base64'));
  await click('#openTaskStudio');
  await waitFor(() => evaluate("document.querySelectorAll('.studio-task').length > 0"), 'durable tasks visible');
  assert.ok(await evaluate("document.querySelector('#taskStudio').open"));
  const firstTaskTitle = await evaluate("document.querySelector('.studio-task strong').textContent");
  await field('[aria-label="搜索任务"]', firstTaskTitle);
  assert.ok(await evaluate("[...document.querySelectorAll('.studio-task strong')].every(n=>n.textContent.includes(document.querySelector('[aria-label=\"搜索任务\"]').value))"));
  await field('[aria-label="搜索任务"]', 'no-such-task-884422');
  assert.equal(await evaluate("document.querySelectorAll('.studio-task').length"), 0);
  assert.ok(await evaluate("document.querySelector('.studio-task-rows').textContent.includes('没有匹配')"));
  assert.ok(await evaluate("!!document.querySelector('.studio-detail h2')"), 'filter preserves open detail');
  await evaluate("[...document.querySelectorAll('.studio-task-rows button')].find(b=>b.textContent==='清除筛选').click()");
  assert.ok(await evaluate("document.querySelectorAll('.studio-task').length>0"));
  await evaluate("{const stateFilter=document.querySelector('select[aria-label=\"筛选任务状态\"]');stateFilter.value='failed';stateFilter.dispatchEvent(new Event('change'));}");
  assert.ok(await evaluate("[...document.querySelectorAll('.studio-task small:first-of-type')].every(n=>n.textContent.startsWith('失败'))"));
  await evaluate("{const stateFilter=document.querySelector('select[aria-label=\"筛选任务状态\"]');stateFilter.value='all';stateFilter.dispatchEvent(new Event('change'));}");
  pass('task search and status filters update the list while preserving open evidence');
  let studioShot = await cdp('Page.captureScreenshot', {format:'png'});
  writeFileSync(resolve(out,'studio-tasks.png'), Buffer.from(studioShot.data,'base64'));
  await click('.studio-nav button:nth-child(2)');
  await waitFor(() => evaluate("!!document.querySelector('.studio-memory-form')"), 'memory form');
  await click('.studio-page > .studio-primary');
  await waitFor(() => evaluate("document.querySelectorAll('.studio-card').length > 0"), 'source-backed memories');
  await click('.studio-nav button:nth-child(3)');
  await waitFor(() => evaluate("document.querySelector('.studio-page')?.textContent.includes('terminal_evidence')"), 'evaluation cases');
  await click('.studio-page > .studio-primary');
  await waitFor(async () => {const d=await (await fetch(base+'/api/studio/evaluations')).json();return d.evaluations[0]?.status==='completed';}, 'evaluation completed', 30000);
  const evaluation = (await (await fetch(base+'/api/studio/evaluations')).json()).evaluations[0];
  assert.equal(evaluation.total, 7);
  assert.equal(evaluation.passed, 3);
  assert.equal(evaluation.results.filter(result => result.check && !result.check.passed).length, 4, 'unchanged coding fixtures must fail independent checks');
  await delay(2200);
  studioShot = await cdp('Page.captureScreenshot', {format:'png'});
  writeFileSync(resolve(out,'studio-evaluations.png'), Buffer.from(studioShot.data,'base64'));
  await click('.studio-close');
  pass('workbench tasks, memory discovery and fixed model evaluations');
  await click('#openTaskStudio');
  await evaluate(`window.studioOriginalFetch=window.fetch;window.fetch=(url,options)=>{
    if(String(url).startsWith('/api/studio/memories?'))return new Promise((resolve,reject)=>{window.releaseStudioResponse=()=>reject(Error('late view error'))});
    return window.studioOriginalFetch(url,options);
  }`);
  await click('.studio-nav button:nth-child(2)');
  await waitFor(()=>evaluate('typeof releaseStudioResponse === "function"'),'delayed studio request');
  await click('.studio-nav button:nth-child(4)');
  await waitFor(()=>evaluate("document.querySelector('.studio-page')?.textContent.includes('工具日志')"),'settings replaces memory view');
  await evaluate('releaseStudioResponse();window.fetch=studioOriginalFetch;delete window.releaseStudioResponse;');
  await delay(150);
  assert.equal(await evaluate("document.querySelector('.studio-notice').textContent"),'');
  await click('.studio-nav button:nth-child(2)');
  await waitFor(()=>evaluate("document.querySelector('.studio-page')?.textContent.includes('记住约定')"),'memory view ready');
  await evaluate(`window.fetch=(url,options)=>{
    if(String(url).startsWith('/api/studio/memories/discover'))return new Promise(resolve=>{window.releaseStudioResponse=()=>resolve(new Response('{}',{status:200,headers:{'Content-Type':'application/json'}}))});
    return window.studioOriginalFetch(url,options);
  }`);
  await click('.studio-page > .studio-primary');
  await waitFor(()=>evaluate('typeof releaseStudioResponse === "function"'),'delayed studio action');
  await click('.studio-nav button:nth-child(4)');
  await waitFor(()=>evaluate("document.querySelector('.studio-page')?.textContent.includes('工具日志')"),'settings stays current');
  await evaluate('releaseStudioResponse();window.fetch=studioOriginalFetch;delete window.releaseStudioResponse;');
  await delay(150);
  assert.ok(await evaluate("document.querySelector('.studio-page')?.textContent.includes('工具日志')"));
  assert.equal(await evaluate("document.querySelector('.studio-notice').textContent"),'');
  await click('.studio-close');
  pass('late studio errors and action responses cannot overwrite a newer view');
  const liveTask = await (await fetch(base + '/fixture/live-task', {method:'POST'})).json();
  await evaluate('ccodeOpenTaskReview(' + JSON.stringify(liveTask.id) + ')');
  await evaluate(`{const details=document.querySelector('.studio-timeline details');details.open=true;details.querySelector('pre').scrollTop=200;window.oldLiveDetails=details;document.activeElement.blur();}`);
  await waitFor(() => evaluate("document.querySelector('.studio-timeline details')!==window.oldLiveDetails"), 'live task refresh');
  assert.ok(await evaluate("document.querySelector('.studio-timeline details').open"));
  assert.ok(await evaluate("document.querySelector('.studio-timeline pre').scrollTop>=190"));
  await field('[aria-label="搜索任务"]', '自动刷新');
  await evaluate(`{const input=document.querySelector('[aria-label="搜索任务"]');input.focus();input.setSelectionRange(1,3);window.liveSearchInput=input;}`);
  await delay(1900);
  assert.ok(await evaluate("document.activeElement===window.liveSearchInput && document.querySelector('[aria-label=\"搜索任务\"]')===window.liveSearchInput"));
  assert.equal(await evaluate('window.liveSearchInput.selectionStart'),1);
  await evaluate('document.activeElement.blur()');
  await waitFor(() => evaluate("document.querySelector('[aria-label=\"搜索任务\"]')!==window.liveSearchInput"), 'refresh resumes after editing');
  assert.equal(await evaluate("document.querySelector('[aria-label=\"搜索任务\"]').value"), '自动刷新');
  await click('.studio-close');
  pass('live refresh preserves expanded output and scroll, pauses during input and resumes after blur');


  const folderRoot=resolve(temp,'folder-project');
  mkdirSync(resolve(folderRoot,'nested'),{recursive:true});
  writeFileSync(resolve(folderRoot,'nested','code.txt'),'folder-browser-evidence');
  await click('#attachFolderBtn');
  await waitFor(()=>evaluate("document.querySelector('.folder-dialog').open"),'folder dialog open');
  await field('.folder-dialog input',folderRoot);
  await click('.folder-actions button:first-child');
  await waitFor(()=>evaluate("document.querySelector('.folder-preview').textContent.includes('folder-browser-evidence')"),'recursive folder preview');
  await click('.folder-actions button:nth-child(3)');
  await waitFor(() => evaluate("!document.querySelector('.folder-dialog').open"), 'project selection accepted');
  const folderCid = await evaluate('conversationId');
  const selectedProject = await (await fetch(base + '/api/project?conversation_id=' + folderCid)).json();
  assert.equal(realpathSync(selectedProject.folder_path), realpathSync(folderRoot));
  const selectedTerminal = await (await fetch(base + '/api/terminal?session_id=' + folderCid)).json();
  assert.equal(realpathSync(selectedTerminal.cwd), realpathSync(folderRoot));
  await send('请理解附加的项目');await idle();
  assert.ok(await evaluate("chatHistory.at(-1).text.includes('folder-browser-evidence')"));
  assert.ok(await evaluate("!document.querySelector('.folder-badge').hidden"));
  await click('.folder-badge');
  await click('.folder-actions button:nth-child(4)');
  await waitFor(() => evaluate("!document.querySelector('.folder-dialog').open && window.ccodeFolderPath() === null"), 'project removal accepted');
  assert.equal(await evaluate('window.ccodeFolderPath()'),null);
  pass('folder attachment recursively reads nested text and reaches the model');
  const isolatedSource = resolve(temp, 'isolation-project');
  mkdirSync(isolatedSource);
  writeFileSync(resolve(isolatedSource, 'main.txt'), 'original\n');
  for (const args of [['init', '-q'], ['config', 'user.email', 'fixture@example.invalid'], ['config', 'user.name', 'Fixture'], ['add', '.'], ['commit', '-qm', 'seed']]) {
    execFileSync('git', ['-C', isolatedSource, ...args]);
  }
  await click('#attachFolderBtn');
  await field('.folder-dialog input', isolatedSource);
  await click('.folder-actions button:first-child');
  await waitFor(() => evaluate("!document.querySelector('.folder-actions button:nth-child(3)').disabled"), 'isolation source preview');
  await click('.folder-actions button:nth-child(5)');
  await waitFor(() => evaluate("document.querySelector('.folder-dialog').textContent.includes('已切换到隔离工作区')"), 'isolated workspace created');
  const isolationRoot = await evaluate('window.ccodeFolderPath()');
  assert.notEqual(realpathSync(isolationRoot), realpathSync(isolatedSource));
  writeFileSync(resolve(isolationRoot, 'main.txt'), 'isolated result\n');
  writeFileSync(resolve(isolationRoot, 'large.txt'), Array.from({length:20000},(_,i)=>`中文🙂 patch line ${i}\n`).join(''));
  await click('.folder-actions button:nth-child(6)');
  await waitFor(() => evaluate("!document.querySelector('.folder-actions button:nth-child(7)').hidden"), 'isolation diff ready');
  assert.ok(await evaluate("document.querySelector('.folder-actions button:nth-child(7)').disabled"), 'apply is disabled until all pages are shown');
  const patchDownload = await evaluate("document.querySelector('.folder-actions a').href");
  const downloaded = await fetch(patchDownload);
  assert.ok(downloaded.ok);
  const digest = new URL(patchDownload).searchParams.get('sha256');
  assert.equal(createHash('sha256').update(Buffer.from(await downloaded.arrayBuffer())).digest('hex'), digest);
  let pages = 1;
  while (await evaluate("!document.querySelector('.folder-actions button:nth-child(8)').hidden")) {
    const previous = await evaluate("document.querySelector('.isolation-status').textContent");
    await click('.folder-actions button:nth-child(8)');
    await waitFor(() => evaluate("document.querySelector('.isolation-status').textContent !== " + JSON.stringify(previous)), 'next patch page displayed');
    assert.ok(++pages < 30, 'patch pagination finishes');
  }
  assert.ok(pages > 1);
  assert.equal(await evaluate("document.querySelector('.folder-actions button:nth-child(7)').disabled"), false);
  pass('large Unicode patch pages share the downloadable snapshot and gate apply until the last page');

  await evaluate('window.__realConfirm=window.confirm;window.confirm=()=>true');
  await click('.folder-actions button:nth-child(7)');
  await waitFor(() => evaluate("document.querySelector('.folder-dialog').textContent.includes('已合入并切回原项目')"), 'reviewed worktree applied');
  await evaluate('window.confirm=window.__realConfirm');
  assert.equal(realpathSync(await evaluate('window.ccodeFolderPath()')), realpathSync(isolatedSource));
  await click('.folder-header button');
  pass('optional Git worktree isolates edits, previews the patch and applies after review');
  await click('#openTaskStudio');
  await click('.studio-nav button:nth-child(4)');
  await waitFor(() => evaluate("!!document.querySelector('textarea[aria-label=\"项目验证配置 JSON\"]')"), 'project settings visible');
  await field('textarea[aria-label="项目验证配置 JSON"]', JSON.stringify({commands:[{name:'Check syntax',kind:'syntax',command:'python -m compileall -q .',timeout:30}]}));
  await evaluate("[...document.querySelectorAll('#taskStudio button')].find(b=>b.textContent==='保存验证配置').click()");
  await waitFor(() => evaluate("document.querySelector('.studio-notice').textContent.includes('已保存')"), 'validation settings saved');
  const validationConfig = await (await fetch(base + '/api/studio/validation?conversation_id=' + folderCid)).json();
  assert.equal(validationConfig.config.commands[0].kind, 'syntax');
  await evaluate("[...document.querySelectorAll('#taskStudio button')].find(b=>b.textContent==='清理过期及超额日志').click()");
  await waitFor(() => evaluate("document.querySelector('.studio-notice').textContent.includes('已清理')"), 'log cleanup visible');
  const settingsShot = await cdp('Page.captureScreenshot', {format:'png'});
  writeFileSync(resolve(out, 'project-settings.png'), Buffer.from(settingsShot.data, 'base64'));
  await evaluate('window.__realConfirm=window.confirm;window.confirm=()=>true');
  await evaluate("[...document.querySelectorAll('#taskStudio button')].find(b=>b.textContent==='恢复自动验证').click()");
  await waitFor(() => evaluate("document.querySelector('.studio-notice').textContent.includes('已恢复自动')"), 'automatic validation restored');
  assert.equal((await (await fetch(base + '/api/studio/validation?conversation_id=' + folderCid)).json()).config, null);
  await evaluate("[...document.querySelectorAll('#taskStudio button')].find(b=>b.textContent==='清理已合入目录').click()");
  await waitFor(() => evaluate("document.querySelector('.studio-notice').textContent.includes('已清理隔离目录')"), 'applied worktree cleaned');
  const workspaceList = await (await fetch(base + '/api/project/workspaces?conversation_id=' + folderCid)).json();
  assert.equal(workspaceList.workspaces.length, 0);
  await evaluate('window.confirm=window.__realConfirm');
  pass('project settings restore automatic validation and clean unchanged applied worktrees');

  await click('.studio-close');
  await click('.folder-badge');
  await click('.folder-actions button:nth-child(4)');
  await waitFor(() => evaluate("window.ccodeFolderPath() === null && !document.querySelector('.folder-dialog').open"), 'isolated test selection removed');
  pass('project settings save typed validation commands and manage archived logs');

  const restoredCode = '```json\n{"name": "example"}\n```';
  await evaluate("addChat('user','历史卡片验证');addChat('agent',"+JSON.stringify(restoredCode)+");renderChatRail()");
  const railBox=await evaluate("(()=>{const r=document.querySelector('.rail-mark:last-child').getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2};})()");
  await cdp('Input.dispatchMouseEvent',{type:'mouseMoved',x:railBox.x,y:railBox.y});
  await waitFor(()=>evaluate("(()=>{const p=document.querySelector('#chatRail .rail-pop');return !!p && !p.hidden && p.classList.contains('is-open');})()"),'history card opens on hover');
  await click('.rail-mark:last-child');
  assert.ok(await evaluate("document.querySelector('.rail-mark:last-child').classList.contains('card-open')"));
  const pop=await evaluate("(()=>{const e=document.querySelector('#chatRail .rail-pop'),r=e.getBoundingClientRect();return {left:r.left,right:r.right,open:!e.hidden && e.classList.contains('is-open')};})()");
  assert.equal(pop.open,true);assert.ok(pop.left>=0 && pop.right<=1440);
  assert.ok(await evaluate("(()=>{const m=document.querySelector('.msg.a:last-child');return m.querySelector('.msg-tools').getBoundingClientRect().top >= m.querySelector('.md-code').getBoundingClientRect().bottom;})()"));
  const fixesShot=await cdp('Page.captureScreenshot',{format:'png'});
  writeFileSync(resolve(out,'history-card-and-code.png'),Buffer.from(fixesShot.data,'base64'));
  await click('.rail-mark:last-child');
  await waitFor(()=>evaluate("!document.querySelector('.rail-mark:last-child').classList.contains('card-open')"),'second click unpins card');
  await click('.rail-mark:last-child');
  await click('#userInput');
  await waitFor(()=>evaluate("!document.querySelector('#chatRail .card-open') && document.querySelector('#chatRail .rail-pop').hidden"),'outside click dismisses card');
  await click('.rail-mark:last-child');
  await cdp('Input.dispatchKeyEvent',{type:'keyDown',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
  await cdp('Input.dispatchKeyEvent',{type:'keyUp',key:'Escape',code:'Escape',windowsVirtualKeyCode:27});
  await waitFor(()=>evaluate("document.querySelector('#chatRail .rail-pop').hidden"),'Escape dismisses card despite focus');
  pass('history cards preview on hover, pin on click and close on outside click or Escape');
  pass('history cards stay inside viewport and restored code actions do not overlap');


  const verificationResult = await evaluate(`(() => {
    const states = ['failed', 'not_verified', 'passed'];
    const rows = states.map(status => {
      const view = new HarnessTurn({restored:true});
      const checks = status === 'not_verified' ? [] : [{command:'python -m unittest',ok:status === 'passed',exit_code:status === 'passed' ? 0 : 1,output:status === 'passed' ? 'OK' : 'AssertionError: expected 5'}];
      view.step({type:'verification',status,checks,reason:'自动验证浏览器回归'});
      view.answer('验证状态：' + status);
      const summary = view.root.querySelector('.harness-verification summary');
      return {status,tools:view.steps.size,toolRows:view.root.querySelectorAll('.harness-step').length,label:summary ? summary.textContent : null,saved:view.snapshot()?.verification?.status || null};
    });
    loadThread(currentThreadKey);
    const restored = [...document.querySelectorAll('.harness-verification')].slice(-2).map(node => ({status:node.dataset.status,label:node.querySelector('summary').textContent,toolRows:node.closest('.harness-turn').querySelectorAll('.harness-step').length}));
    return {rows,restored};
  })()`);
  assert.deepEqual(verificationResult.rows.map(row => row.saved), ['failed', null, 'passed']);
  assert.equal(verificationResult.rows[1].label, null, 'empty not_verified must not clutter chat');
  assert.deepEqual(verificationResult.restored.map(row => row.status), ['failed','passed']);
  assert.ok(verificationResult.rows.every(row => row.tools === 0 && row.toolRows === 0));
  assert.ok(verificationResult.restored.every(row => row.toolRows === 0));
  assert.ok(verificationResult.restored[0].label.startsWith('自动验证：未通过'));
  assert.ok(verificationResult.restored[1].label.startsWith('自动验证：已通过'));
  await evaluate('scrollDown(true)');
  const verificationShot = await cdp('Page.captureScreenshot',{format:'png'});
  writeFileSync(resolve(out,'verification-states.png'),Buffer.from(verificationShot.data,'base64'));
  pass('verification states persist after history reload without becoming fake tool rows');

  // Long-form conversation (200 turns / 400 messages): bulk render speed,
  // rolling summary memory recall, memory popover, and conversation branching.
  await click('#newThreadBtn');
  await evaluate(`(() => {
    const t0 = performance.now();
    conversationId = 'longform-ui-200';
    chatHistory = [];
    for (let i = 0; i < 200; i++) {
      chatHistory.push({type: 'user', text: i === 0 ? '请记住暗号 cobalt-99，以后会问你' : '第 ' + i + ' 轮长对话测试问题'});
      chatHistory.push({type: 'agent', text: '第 ' + i + ' 轮长对话回复内容。'});
    }
    renderHistoryList(chatHistory);
    saveChatHistory();
    window.__longRenderMs = performance.now() - t0;
  })()`);
  const renderMs = await evaluate('window.__longRenderMs');
  assert.ok(renderMs < 3000, '200-turn render should stay fast, got ' + renderMs + 'ms');
  const seeded = await (await fetch(base + '/fixture/seed-long/longform-ui-200?turns=200', { method: 'POST' })).json();
  assert.equal(seeded.count, 400);
  await send('我最开始告诉你的暗号是什么？'); await idle();
  assert.ok(await evaluate("chatHistory.at(-1).text.includes('cobalt-99')"), 'early secret recalled via rolling memory');
  await waitFor(() => evaluate("!document.querySelector('#memoryPill').hidden"), 'memory pill visible');
  assert.ok(await evaluate("(document.querySelector('#memoryPill').getAttribute('aria-label') || '').includes('记忆')"));
  await click('#memoryPill');
  await waitFor(() => evaluate("!document.querySelector('#memoryPop').hidden && !!document.querySelector('#memoryPop .mem-summary')"), 'memory popover opens');
  assert.ok(await evaluate("document.querySelector('#memoryPop .mem-summary').textContent.includes('cobalt-99')"));
  assert.ok(await evaluate("document.querySelector('#memoryPop .mem-preview').textContent.includes('fixture-model')"));
  assert.equal(await evaluate("document.querySelector('#memEnabled').checked"), false);
  assert.equal(await evaluate("document.querySelector('#memShare').checked"), false);
  assert.ok(!requests.some(r => r.method === 'POST' && r.url.endsWith('/longform-ui-200/memory/compact')));
  await click('#memoryPill');
  pass(`200-turn conversation renders in ${Math.round(renderMs)}ms and recalls early context via rolling memory`);

  // Conversation branching: edit an earlier user message and fork a sibling branch.
  const origThread = await evaluate('currentThreadKey');
  const origCount = await evaluate('chatHistory.length');
  await evaluate("(() => { const us = document.querySelectorAll('#chatMessages .msg.u'); CcodeLongform.startEdit(us[us.length - 2]); })()");
  await waitFor(() => evaluate("!!document.querySelector('.msg.u.is-editing .msg-edit-input')"), 'inline branch editor visible');
  await field('.msg.u.is-editing .msg-edit-input', '分支问题：请记住暗号 cobalt-99 并继续');
  await click('.msg.u.is-editing .msg-edit-branch');
  await waitFor(() => evaluate(`currentThreadKey !== ${JSON.stringify(origThread)}`), 'branch thread created');
  await idle();
  const branchThread = await evaluate('currentThreadKey');
  assert.notEqual(branchThread, origThread);
  assert.ok(await evaluate("document.querySelectorAll('#chatMessages .branch-nav').length > 0"), 'branch switcher visible');
  assert.ok(await evaluate("document.querySelector('.branch-pos').textContent === '2/2'"));
  await click('.branch-step[data-dir="-1"]');
  await waitFor(() => evaluate(`currentThreadKey === ${JSON.stringify(origThread)}`), 'switched back to parent branch');
  assert.equal(await evaluate('chatHistory.length'), Math.min(origCount, 200));
  assert.ok(await evaluate("chatHistory.at(-1).text.includes('cobalt-99')"));
  assert.ok(await evaluate("document.querySelector('.branch-pos').textContent === '1/2'"));
  const branchShot = await cdp('Page.captureScreenshot', { format: 'png' });
  writeFileSync(resolve(out, 'longform-branch.png'), Buffer.from(branchShot.data, 'base64'));
  pass('conversation branching edits earlier message, forks context, and switches siblings');
  const historyCid = await evaluate('conversationId');
  const recentHistory = await (await fetch(base + '/api/chat/' + historyCid + '/history?limit=40')).json();
  await evaluate('chatHistory=' + JSON.stringify(recentHistory.messages) + ';renderHistoryList(chatHistory);saveChatHistory();');
  await waitFor(() => evaluate("!document.querySelector('#loadEarlierHistory').hidden && !document.querySelector('#loadEarlierHistory').disabled"), 'earlier history available');
  const cachedLatest = await evaluate("localStorage.getItem('cyberfox_chat')");
  const newestSeq = recentHistory.messages.at(-1).seq;
  let expectedFirst = recentHistory.messages[0].seq;
  for (let page=0;page<6;page++) {
    await evaluate("document.querySelector('#loadEarlierHistory').click()");
    await waitFor(() => evaluate('chatHistory[0].seq < ' + expectedFirst + " && !document.querySelector('#loadEarlierHistory').disabled"), 'older page loaded');
    expectedFirst = await evaluate('chatHistory[0].seq');
  }
  assert.ok(await evaluate('chatHistory.length <= 200'), 'history render window remains bounded');
  assert.equal(await evaluate("localStorage.getItem('cyberfox_chat')"), cachedLatest, 'browsing must not overwrite recent browser cache');
  assert.equal(await evaluate('new Set(chatHistory.map(m=>m.seq)).size'), await evaluate('chatHistory.length'));
  await evaluate("document.querySelector('#chatScroll').scrollTop=0");
  const historyShot = await cdp('Page.captureScreenshot', {format:'png'});
  writeFileSync(resolve(out, 'history-pagination.png'), Buffer.from(historyShot.data, 'base64'));
  await evaluate("document.querySelector('#returnLatestHistory').click()");
  await waitFor(() => evaluate('chatHistory.at(-1).seq === ' + newestSeq), 'latest window restored');
  assert.equal(await evaluate('chatHistory.length'), 40);
  pass('history loads six earlier pages without duplicates or cache loss, then returns to the latest window');



  const recoverySeed = await (await fetch(base + '/fixture/recovery', {method:'POST'})).json();
  await evaluate('ccodeOpenTaskReview(' + JSON.stringify(recoverySeed.id) + ')');
  await evaluate("[...document.querySelectorAll('#taskStudio button')].find(b=>b.textContent==='查看恢复信息').click()");
  await waitFor(() => evaluate("!!document.querySelector('[aria-label=\"继续任务的目标\"]')"), 'recovery preview');
  assert.ok(await evaluate("document.querySelector('#taskStudio').textContent.includes('1 项结果未知')"));
  assert.equal(await evaluate("document.querySelector('[aria-label=\"继续任务的目标\"]').value"), '核对恢复项目并汇报');
  await evaluate("document.querySelector('[aria-label=\"继续任务的目标\"]').value='保留我补充的目标'");
  await fetch(base + '/fixture/recovery-drift', {method:'POST'});
  await evaluate("[...document.querySelectorAll('#taskStudio button')].find(b=>b.textContent==='从当前状态继续').click()");
  await idle();
  await waitFor(() => evaluate("document.querySelector('#taskStudio').open && document.querySelector('.studio-notice').textContent.includes('预览后')"), 'stale recovery reopens panel');
  assert.equal(await evaluate("document.querySelector('[aria-label=\"继续任务的目标\"]').value"), '保留我补充的目标');
  await evaluate("[...document.querySelectorAll('#taskStudio button')].find(b=>b.textContent==='刷新检查点').click()");
  await waitFor(() => evaluate("document.querySelector('#taskStudio').textContent.includes('1 个文件与检查点不同')"), 'checkpoint refreshed');
  assert.equal(await evaluate("document.querySelector('[aria-label=\"继续任务的目标\"]').value"), '保留我补充的目标');
  await evaluate("[...document.querySelectorAll('#taskStudio button')].find(b=>b.textContent==='从当前状态继续').click()");
  await idle();
  const recoveredParent = await (await fetch(base + '/api/studio/tasks/' + recoverySeed.id)).json();
  assert.ok(recoveredParent.continued_by);
  const recoveredChild = await (await fetch(base + '/api/studio/tasks/' + recoveredParent.continued_by)).json();
  assert.equal(recoveredChild.resumed_from, recoverySeed.id);
  assert.ok(recoveredChild.events.some(e=>e.tool==='host_folder_read' || e.tool==='project_file_read'), 'recovery begins with project inspection');
  pass('recovery preview shows unknown outcomes and creates a linked task with a fresh project read');

  await cdp('Emulation.setDeviceMetricsOverride', {width:390,height:844,deviceScaleFactor:1,mobile:true});
  await delay(400);
  await evaluate('scrollDown(true)');
  await delay(400);
  assert.ok(await evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1'), 'mobile horizontal overflow');
  const composer = await evaluate("(() => {const b=document.querySelector('#userInput').getBoundingClientRect();return {x:b.x,right:b.right,bottom:b.bottom,w:b.width}})()");
  assert.ok(composer.w > 100 && composer.x >= 0 && composer.right <= 391 && composer.bottom <= 844, JSON.stringify(composer));
  const mobile = await cdp('Page.captureScreenshot', {format:'png'});
  writeFileSync(resolve(out,'mobile.png'), Buffer.from(mobile.data,'base64'));
  pass('mobile layout keeps composer visible without horizontal overflow');
  assert.deepEqual(pageErrors, []);
  assert.deepEqual(consoleErrors, []);
  pass('no uncaught JS errors');
} catch (err) {
  process.exitCode = 1;
  console.error(err.stack);
  if (ws) {
    try { const shot=await cdp('Page.captureScreenshot',{format:'png'});writeFileSync(resolve(out,'failure.png'),Buffer.from(shot.data,'base64')); } catch {}
  }
} finally {
  writeFileSync(resolve(out,'server.log'), serverLogs);
  writeFileSync(resolve(out,'browser-errors.json'), JSON.stringify({pageErrors,consoleErrors},null,2));
  ws?.close();
  await stop(chrome); await stop(backend);
  // Chromium helpers may still be flushing the disposable profile after exit.
  try { rmSync(temp, {recursive:true, force:true, maxRetries:12, retryDelay:200}); } catch {}
}
