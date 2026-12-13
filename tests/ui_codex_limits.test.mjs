import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';

test('sparse quota events retain reset times, reject stale accounts and refresh at 100%', () => {
  const ctx = vm.createContext({document:{addEventListener() {}}, window:{}, $:()=>null});
  vm.runInContext(readFileSync(new URL('../src/ccode/static/codex-account.js',import.meta.url),'utf8'),ctx);
  const account = {loggedIn:true,limits:[{minutes:300,used:10,resetsAt:42},{minutes:10080,used:20}]};
  ctx.account = account;
  vm.runInContext('codexAccountData=account;codexQuotaView=()=>{}',ctx);
  assert.equal(ctx.mergeCodexLimits(account,[{minutes:300,used:11}]),true);
  const next = vm.runInContext('codexAccountData',ctx);
  assert.equal(next.limits[0].used,11);
  assert.equal(next.limits[0].resetsAt,42);
  assert.equal(next.limits[1].used,20);
  assert.equal(ctx.mergeCodexLimits(account,[{minutes:300,used:12}]),false);
  assert.equal(ctx.mergeCodexLimits(next,[{minutes:300,used:100}]),false);
  assert.equal(ctx.mergeCodexLimits(next,[]),false);
});
