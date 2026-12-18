import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const source = name => fs.readFileSync(new URL('../src/ccode/static/'+name, import.meta.url),'utf8');

test('stale model jobs abort, time out and cannot lock a new picker', async () => {
  const src = source('code-viewer.js');
  const elements = {customBaseUrl:{value:'https://example.invalid'},apiKey:{value:''}};
  const jobs = [];
  let state, alarm;
  const ctx = {
    window:{ccodeSyncCloudModelPicker:(_,s)=>{state=s;}},
    document:{getElementById:id=>elements[id]}, selectedProvider:'custom',
    localStorage:{getItem:()=>null},AbortController,clearTimeout(){},
    setTimeout(cb,ms){assert.equal(ms,10000);alarm=cb;},
    fetch:(_,opt)=>new Promise((resolve,reject)=>{
      jobs.push(opt.signal);
      opt.signal.addEventListener('abort',()=>reject(Error('aborted')));
    }),
  };
  vm.runInNewContext(src.slice(src.indexOf('  const liveProviderModels ='),src.indexOf('  function ensureModelPop()')),ctx);
  const a = ctx.window.ccodeRefreshCloudModels('custom');
  assert.equal(state.loading,true);
  elements.customBaseUrl.value = 'https://other.invalid';
  ctx.window.ccodeCancelCloudModels('custom');
  assert.equal(jobs[0].aborted,true);
  assert.equal(state.loading,false);
  const b = ctx.window.ccodeRefreshCloudModels('custom');
  await a;
  assert.equal(state.loading,true);
  alarm();
  await b;
  assert.match(state.warning,/超时/);
  assert.ok(!state.loading);
});

test('runtime files do not appear in historical diffs',()=>{
  const src = source('harness.js');
  const filter = vm.runInNewContext('(class T { '+src.slice(src.indexOf('static filterRealChanges('),src.indexOf('  showChanges(changes, taskId)'))+'}).filterRealChanges');
  const changes = ['C:\\AppData\\Local\\CyberFox\\browser_profile\\Default\\Network\\TransportSecurity','browser_profile/Preferences','src/main.py'].map(path=>({path,added:1}));
  assert.deepEqual(filter(changes),[changes[2]]);
});
