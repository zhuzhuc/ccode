import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';
const source = readFileSync(new URL('../src/ccode/static/history.js', import.meta.url), 'utf8');
const flush = async () => { for (let i=0;i<10;i++) await Promise.resolve(); };
function core() { const c = vm.createContext({}); vm.runInContext(source,c); return c.CcodeHistoryCore; }

test('history merge deduplicates stable seq and bounds rendered window', () => {
  const current = Array.from({length:200}, (_,i)=>({seq:i+100,type:'user',text:String(i)}));
  const page = Array.from({length:50}, (_,i)=>({seq:i+60,type:'user',text:String(i)}));
  const result = core().prependPage(page,current);
  assert.equal(result.length,200);
  assert.equal(new Set(result.map(m=>m.seq)).size,200);
  assert.equal(result[0].seq,60);
  assert.equal(result.at(-1).seq,259);
});
test('legacy anchors disambiguate repeated message text without assuming local indexes', () => {
  const found = core().anchorFor([{type:'system',text:'scan'}, {type:'user',text:'继续'},
    {type:'agent',text:'answer'}, {type:'user',text:'继续'}]);
  assert.equal(found.type,'user'); assert.equal(found.same_after,1);
});

class Element {
  constructor() { this.children=[]; this.events={}; this.hidden=false; this.disabled=false; this.textContent=''; this.isConnected=false; }
  append(...children) { this.children.push(...children); }
  before(node) { node.isConnected=true; }
  setAttribute() {}
  addEventListener(name,callback) { this.events[name]=callback; }
  querySelector() { return null; }
}
function fixture() {
  const calls=[], nodes=[], box=new Element();
  const context=vm.createContext({window:{}, console, AbortController, URLSearchParams, conversationId:'one', lang:'zh',
    chatHistory:[{type:'user',text:'recent',seq:101},{type:'agent',text:'answer',seq:102}],
    isChatBusy:()=>false, renderHistoryList:()=>{},
    document:{readyState:'complete',createElement:()=>{const n=new Element();nodes.push(n);return n;},
      getElementById:id=>id==='chatMessages'?box:null},
    fetch:(url,options)=>new Promise(resolve=>calls.push({url,signal:options.signal,reply:data=>resolve({ok:true,json:async()=>data})}))});
  context.window=context;
  vm.runInContext(source,context);
  return {context,calls,nodes,api:context.CcodeHistoryPages, earlier:nodes[1],latest:nodes[2]};
}

test('paging keeps recent cache separate and restores it before sending', async()=>{
  const f=fixture();f.calls[0].reply({messages:[{seq:100}],anchor_seq:101,total:102});await flush();
  const pending=f.earlier.events.click();await flush();
  f.calls[1].reply({messages:[{seq:99,type:'user',text:'older'},{seq:100,type:'agent',text:'old answer'}],before:99});
  await pending;
  assert.equal(f.api.isBrowsing(),true);
  assert.equal(f.context.chatHistory[0].seq,99);
  assert.equal(f.api.latestFor('one')[0].seq,101);
  f.api.returnLatest();
  assert.equal(f.api.isBrowsing(),false);
  assert.equal(f.context.chatHistory[0].seq,101);
});

test('a late history response cannot overwrite another conversation', async()=>{
  const f=fixture();f.calls[0].reply({messages:[{seq:100}],anchor_seq:101,total:102});await flush();
  const pending=f.earlier.events.click();await flush();
  f.context.conversationId='two';f.context.chatHistory=[{type:'user',text:'second thread',seq:1}];
  f.api.refresh();
  f.calls[1].reply({messages:[{seq:1,type:'user',text:'wrong thread'}],before:null});await pending;
  assert.equal(f.context.chatHistory[0].text,'second thread');
  assert.equal(f.api.isBrowsing(),false);
});

test('an in-flight page cannot replace messages added while it loads', async()=>{
  const f=fixture();f.calls[0].reply({messages:[{seq:100}],anchor_seq:101,total:102});await flush();
  const pending=f.earlier.events.click();await flush();
  f.context.chatHistory.push({type:'user',text:'new message'});
  f.calls[1].reply({messages:[{seq:1,type:'user',text:'old'}],before:null});await pending;
  assert.equal(f.context.chatHistory.at(-1).text,'new message');
  assert.equal(f.api.isBrowsing(),false);
});

test('switching conversations cancels pending history read',async()=>{
  const f=fixture();
  f.context.conversationId='next';
  f.context.chatHistory=[];
  await f.api.refresh();
  assert.equal(f.calls[0].signal.aborted,true);
  f.calls[0].reply({messages:[{seq:99}],total:100});
  await flush();
  assert.equal(f.context.chatHistory.length,0);
});
