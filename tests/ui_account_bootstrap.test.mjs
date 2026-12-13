import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';

const source = readFileSync(new URL('../src/ccode/static/accounts.js',import.meta.url),'utf8');
test('account stages are shared and models are delivered before slow quota',async () => {
  let calls = 0, feed;
  const response = new Response(new ReadableStream({start(c){feed=c;}}));
  const ctx = vm.createContext({
    window:{},document:{addEventListener(){}},AbortController,TextDecoder,
    fetch:async () => {calls++;return response;}
  });
  vm.runInContext(source,ctx);
  const first = [], second = [];
  const emit = (stage,data) => feed.enqueue(new TextEncoder().encode(JSON.stringify({stage,data})+'\n'));
  const a = ctx.accountBootstrap('codex',stage=>first.push(stage));
  emit('identity',{loggedIn:true});
  emit('models',{models:[{name:'test'}]});
  await new Promise(resolve=>setImmediate(resolve));
  const b = ctx.accountBootstrap('codex',stage=>second.push(stage));
  assert.equal(calls,1);
  assert.deepEqual(first,['identity','models']);
  assert.deepEqual(second,first);
  emit('done',{limits:[{used:15}]});
  feed.close();
  assert.equal((await a).limits[0].used,15);
  assert.equal(await b,await a);
});

test('model cache excludes account details and is removed on sign-out',()=>{
  const cache = new Map();
  const ctx = vm.createContext({window:{},document:{addEventListener(){}},
    localStorage:{getItem:key=>cache.get(key),setItem:(k,v)=>cache.set(k,v),removeItem:k=>cache.delete(k)}});
  vm.runInContext(source,ctx);
  ctx.rememberCatalog('codex',{loggedIn:true,plan:'plus',limits:[{}],models:[{name:'one',label:'One'}]});
  assert.equal(ctx.cachedCatalog('codex')[0].name,'one');
  assert.doesNotMatch([...cache.values()][0],/plan|loggedIn|limits/);
  ctx.rememberCatalog('codex',{loggedIn:false});
  assert.equal(cache.size,0);
});
