// Isolated browser integration: real UI + backend, deterministic local model.
import { spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync, realpathSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { resolve, dirname } from 'node:path';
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
const env = { ...process.env, PYTHONPATH: `${root}/src:${root}/tests`,
  CYBERFOX_DATA_DIR: temp, CYBERFOX_TERMINAL_POLICY:'safe', CYBERFOX_MCP: resolve(temp, 'mcp.json'),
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
async function configure(url = base + '/fixture/v1') {
  await click('#tbSettings');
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
  await configure();
  const folderRoot=resolve(temp,'folder-project');
  mkdirSync(resolve(folderRoot,'nested'),{recursive:true});
  writeFileSync(resolve(folderRoot,'nested','code.txt'),'folder-browser-evidence');
  await click('#attachFolderBtn');
  await waitFor(()=>evaluate("document.querySelector('.folder-dialog').open"),'folder dialog open');
  await field('.folder-dialog input',folderRoot);
  await click('.folder-actions button:first-child');
  await waitFor(()=>evaluate("document.querySelector('.folder-preview').textContent.includes('folder-browser-evidence')"),'recursive folder preview');
  await click('.folder-actions button:nth-child(3)');
  await send('请理解附加的项目');await idle();
  assert.ok(await evaluate("chatHistory.at(-1).text.includes('folder-browser-evidence')"));
  assert.ok(await evaluate("!document.querySelector('.folder-badge').hidden"));
  await click('.folder-badge');
  await click('.folder-actions button:nth-child(4)');
  assert.equal(await evaluate('window.ccodeFolderPath()'),null);
  pass('folder attachment recursively reads nested text and reaches the model');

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
  rmSync(temp,{recursive:true,force:true});
}
