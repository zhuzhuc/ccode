import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';

const src = readFileSync(new URL('../src/ccode/static/app.js', import.meta.url), 'utf8');
function setup(){
  const data = new Map(), input = {};
  const ctx = vm.createContext({
    localStorage:{getItem:k=>data.get(k),setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k)},
    currentThreadKey:'0', conversationId:'a', indexThreadTitles:()=>[], lang:'zh',
    $:()=>input, updateComposerStatus(){}, requestAnimationFrame:()=>1,
    clearTimeout, setTimeout:()=>1, toast(){}
  });
  vm.runInContext(src.slice(src.indexOf('function writeThreads('),src.indexOf('function renderHistoryList('))+
    src.slice(src.indexOf('let pendingDraft ='),src.indexOf('function estimateComposerTokens(')),ctx);
  return {ctx,input,data};
}

test('recent limit keeps pinned conversations and active snapshot',()=>{
  const {ctx}=setup();
  const saved=ctx.writeThreads(Array.from({length:42},(_,i)=>({id:String(i),pinned:i===41})));
  assert.equal(saved.length,40);
  assert.equal(saved.at(-1).id,'41');
  assert.equal(saved[0].id,'0');
});

test('switching threads restores the latest oversized draft, clearing removes it',()=>{
  const {ctx,input,data}=setup();
  data.set('cyberfox_draft_a','old');
  input.value='文'.repeat(100000);
  ctx.autosizeComposer();
  ctx.conversationId='b';
  ctx.restoreComposerDraft();
  assert.equal(input.value,'');
  ctx.conversationId='a';
  ctx.restoreComposerDraft();
  assert.equal(input.value.length,100000);
  input.value='';
  ctx.autosizeComposer();
  ctx.flushComposerDraft();
  assert.equal(data.has('cyberfox_draft_a'),false);
});

test('unavailable storage never copies text between conversations',()=>{
  const {ctx,input}=setup();
  ctx.localStorage.getItem=ctx.localStorage.setItem=()=>{throw Error('unavailable')};
  input.value='private';
  ctx.autosizeComposer();
  ctx.conversationId='b';
  ctx.restoreComposerDraft();
  assert.equal(input.value,'');
  ctx.conversationId='a';
  ctx.restoreComposerDraft();
  assert.equal(input.value,'private');
});

test('quota fallback cannot silently drop a pinned thread',()=>{
  const {ctx}=setup();
  ctx.localStorage.setItem=(_,value)=>{if (JSON.parse(value).length>1) throw Error('quota')};
  assert.equal(ctx.writeThreads([{id:'0'},{id:'1',pinned:true}]),false);
});

test('discard cancels queued writes and clears temporary drafts',()=>{
  const {ctx,input,data}=setup();
  input.value='a'.repeat(100000);
  ctx.autosizeComposer();
  ctx.flushComposerDraft();
  input.value='edited';
  ctx.autosizeComposer();
  ctx.discardComposerDraft('a');
  ctx.restoreComposerDraft();
  assert.equal(input.value,'');
  assert.equal(data.size,0);
});

test('stream preserves split CRLF events, UTF-8 characters and final unframed event',()=>{
  const chat = readFileSync(new URL('../src/ccode/static/chat.js', import.meta.url), 'utf8');
  const ctx = vm.createContext({TextDecoder});
  vm.runInContext(chat.slice(chat.indexOf('function chatEventDecoder'),chat.indexOf('async function sendToLLM')),ctx);
  const blocks = [];
  const decode = ctx.chatEventDecoder(block=>blocks.push(block));
  const bytes = new TextEncoder().encode('event: delta\r\ndata: 中文\r\n\r\nevent: delta\ndata: hello\n\nevent: done\ndata: {}');
  for (const byte of bytes) decode(Uint8Array.of(byte), false);
  decode(undefined,true);
  assert.deepEqual(blocks,['event: delta\ndata: 中文','event: delta\ndata: hello','event: done\ndata: {}']);
});
