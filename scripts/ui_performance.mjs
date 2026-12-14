import { spawn } from 'node:child_process';
import { tmpdir } from 'node:os';
import { readFileSync, mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { createServer } from 'node:net';
// From the repository root, run node scripts/ui_performance.mjs with Node 22+.
const out = mkdtempSync(join(tmpdir(), 'ccode-ui-perf-'));
const root = process.cwd();
const delay = ms => new Promise(r => setTimeout(r, ms));
async function port() {
  const s = createServer();
  await new Promise(r => s.listen(0, '127.0.0.1', r));
  const p = s.address().port;
  await new Promise(r => s.close(r));
  return p;
}
async function retry(fn) {
  for (let n = 0; n < 100; n++) {
    try { const r = await fn(); if (r) return r; } catch {}
    await delay(100);
  }
  throw Error('Performance test timed out');
}
const p = await port(), debug = await port();
const base = 'http://127.0.0.1:' + p;
const empty = join(out, 'mcp.json');
writeFileSync(empty, '{"servers":[]}');
const backend = spawn(join(root, '.venv/bin/python'), ['-m', 'uvicorn', 'ccode.web:app', '--host', '127.0.0.1', '--port', String(p)], {
  cwd: out, stdio: 'ignore',
  env: { ...process.env, PYTHONPATH: join(root, 'src'), CCODE_DATA_DIR: out, CCODE_MCP: empty, CCODE_TERMINAL_POLICY: 'off' }
});
let chrome, ws;
try {
  await retry(async () => (await fetch(base + '/api/version')).ok);
  chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', [
    '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
    '--remote-debugging-port=' + debug, '--user-data-dir=' + join(out, 'chrome'), 'about:blank'
  ], { stdio: 'ignore' });
  const tab = await retry(async () => (await (await fetch('http://127.0.0.1:' + debug + '/json/list')).json()).find(t => t.type === 'page'));
  ws = new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise(r => ws.addEventListener('open', r, { once: true }));
  const pending = new Map();
  let id = 0;
  ws.addEventListener('message', event => {
    const msg = JSON.parse(event.data);
    pending.get(msg.id)?.(msg);
    pending.delete(msg.id);
  });
  function cdp(method, params = {}) {
    const next = ++id;
    return new Promise((resolve, reject) => {
      pending.set(next, msg => msg.error ? reject(Error(JSON.stringify(msg.error))) : resolve(msg.result));
      ws.send(JSON.stringify({ id: next, method, params }));
    });
  }
  async function evaluate(expression) {
    const { result, exceptionDetails } = await cdp('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (exceptionDetails) throw Error(exceptionDetails.exception?.description || exceptionDetails.text);
    return result.value;
  }
  await cdp('Emulation.setDeviceMetricsOverride', { width: 1360, height: 870, deviceScaleFactor: 1, mobile: false });
  await cdp('Performance.enable',{timeDomain:'threadTicks'});
  const metrics = async () => Object.fromEntries((await cdp('Performance.getMetrics')).metrics.map(m=>[m.name,m.value]));
  // Measure the actual history renderer with repository text, kept in memory.
  const documentMode = process.argv.includes('--document');
  const paragraphs = documentMode ? readFileSync(join(root,'README.md'),'utf8')
    .split(/\r?\n\s*\r?\n/).filter(s=>s.trim()).slice(0,200) : [];
  for (const scenario of documentMode ? ['document'] : ['terminal','stream','scroll']) {
    await cdp('Page.navigate',{url:base+'/?client=macos&bench='+scenario});
    await retry(()=>evaluate("document.readyState==='complete' && location.search.endsWith('"+scenario+"') && typeof startHarness==='function'"));
    await evaluate(`(async()=>{
      const frame=()=>new Promise(requestAnimationFrame);
      const chat=document.getElementById('chatMessages');
      chat.replaceChildren();
      const viewport=document.getElementById('chatScroll');
      let step;
      if ('${scenario}'==='document') {
        const messages = ${JSON.stringify(paragraphs)}.map(text=>({type:'agent',text}));
        const before = performance.now();
        renderHistoryList(messages);
        if (viewport.scrollHeight <= viewport.clientHeight) throw Error('Document did not overflow');
        window.renderStats={paragraphs:messages.length,layoutMs:performance.now()-before};
        step=i=>viewport.scrollTop=(viewport.scrollHeight-viewport.clientHeight)*i/100;
      } else if ('${scenario}'==='terminal') {
        // Compare incremental updates against a fresh full render.
        const vt=new window.CcodeVtScreen(40,6,12);
        const cached=document.createElement('pre');
        for(const data of ['中文 output\\r\\n'.repeat(28),'next\\r\\n','\\x1b[?1049hALT','\\x1b[?1049l','last','\\x1b[3J']) {
          vt.write(data);
          vt.renderTo(cached);
          const reference=document.createElement('pre');
          const snapshot=vt._paintedHistory;
          vt.renderTo(reference);
          vt._paintedHistory=snapshot;
          if(reference.innerHTML!==cached.innerHTML) throw Error('Terminal rendering mismatch');
          if(cached.firstChild) cached.firstChild.innerHTML='<mark class="vt-match">match</mark>';
          vt.renderTo(cached);
          if(reference.innerHTML!==cached.innerHTML) throw Error('Stale search highlights');
        }
        const screen=document.getElementById('termPtyScreen');
        document.body.append(screen);
        screen.style.cssText='display:block;position:fixed;inset:0;z-index:99999;background:white';
        screen.hidden=false;
        const line='\\x1b[32mPASS\\x1b[0m 测试任务 output 0123456789 abcdefghijklmnopqrstuvwxyz ';
        appendPtyOutput(Array.from({length:450},(_,i)=>line+i+'\\r\\n').join(''));
        step=i=>appendPtyOutput(line+i+'\\r\\n');
      } else if ('${scenario}'==='stream') {
        const turn=startHarness({mode:'agent'});
        turn.text=String.fromCharCode(96).repeat(3)+'js\\n'+'const value = 100;\\n'.repeat(1800);
        turn.renderAnswerText();
        step=i=>{turn.text+='const item'+i+' = 1;\\n';turn.renderAnswerText();viewport.scrollTop=viewport.scrollHeight};
      } else {
        chat.innerHTML=Array.from({length:400},(_,i)=>'<div class="msg a"><div class="b"><p>Message '+i+' 长对话滚动测试</p><pre>const value = '+i+';</pre></div></div>').join('');
        if(viewport.scrollHeight<5000) throw Error('scroll fixture too short');
        step=i=>viewport.scrollTop=(viewport.scrollHeight-viewport.clientHeight)*i/100;
      }
      window.runBench=async count=>{
        const times=[];
        let last=await frame();
        for(let i=1;i<=count;i++) {
          step(i);
          const now=await frame();
          times.push(now-last);last=now;
        }
        const total=times.reduce((a,b)=>a+b,0);
        return {...window.renderStats,fps:1000*count/total,p95:times.sort((a,b)=>a-b)[Math.ceil(.95*count)-1],slow:times.filter(n=>n>25).length};
      };
      await runBench(10);
    })()`);
    for(let trial=1;trial<=3;trial++){
      await cdp('HeapProfiler.collectGarbage');
      const a=await metrics();
      const timing=await evaluate('runBench(100)');
      const b=await metrics();
      await cdp('HeapProfiler.collectGarbage');
      const c=await metrics();
      console.log(JSON.stringify({scenario,trial,...timing,cpuMs:(b.TaskDuration-a.TaskDuration)*1000,heapMiB:c.JSHeapUsedSize/1048576,nodes:c.Nodes}));
    }
  }
} finally {
  ws?.close();
  chrome?.kill();
  backend.kill();
  await delay(300);
  rmSync(out,{recursive:true,force:true,maxRetries:3});
}
