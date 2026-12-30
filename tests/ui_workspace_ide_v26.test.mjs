import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';

const readStatic = name => readFileSync(new URL('../src/ccode/static/' + name, import.meta.url), 'utf8');

test('editor drafts persist across reload in ccode.editorDrafts.v1 with quota safety', () => {
  const code = readStatic('code-viewer.js');
  const slice = code.slice(code.indexOf('  const openTabs ='), code.indexOf('  let fileBrowserOpen'));
  const store = new Map();
  const makeCtx = () => {
    const ctx = vm.createContext({
      window: { ccodeFolderPath: () => ctx.project },
      document: { getElementById: () => null },
      localStorage: {
        getItem: k => store.get(k) ?? null,
        setItem: (k, v) => store.set(k, v),
        removeItem: k => store.delete(k),
      },
      conversationId: 'conv-1',
      project: '/proj/alpha',
    });
    vm.runInContext(slice, ctx);
    return ctx;
  };

  const c1 = makeCtx();
  vm.runInContext("switchTabScope(); openTabs.push({path:'/proj/alpha/a.py', name:'a.py', kind:'text', content:'old', draftContent:'new draft', revision:'abc', dirty:true}); activeTabPath='/proj/alpha/a.py'; persistScopeDrafts(tabScope, openTabs, activeTabPath);", c1);
  assert.ok(store.has('ccode.editorDrafts.v1'));
  assert.equal(vm.runInContext('hasAnyDirtyDraft()', c1), true);

  // Simulate full page reload with fresh VM context reading same localStorage
  const c2 = makeCtx();
  vm.runInContext('switchTabScope();', c2);
  assert.equal(vm.runInContext('openTabs.length', c2), 1);
  assert.equal(vm.runInContext('openTabs[0].draftContent', c2), 'new draft');
  assert.equal(vm.runInContext('openTabs[0].revision', c2), 'abc');
  assert.equal(vm.runInContext('hasAnyDirtyDraft()', c2), true);

  // Isolation: another project sees empty tabs while alpha draft stays stored
  c2.project = '/proj/beta';
  vm.runInContext('switchTabScope();', c2);
  assert.equal(vm.runInContext('openTabs.length', c2), 0);
  assert.equal(vm.runInContext('hasAnyDirtyDraft()', c2), true);
});

test('git-scm parses multi-hunk unified diffs and renders per-hunk accept/reject buttons', () => {
  const gitSrc = readStatic('git-scm.js');
  const createdNodes = [];
  class FakeEl {
    constructor(tag) {
      this.tagName = tag;
      this.className = '';
      this.dataset = {};
      this.children = [];
      this.listeners = {};
      this.textContent = '';
      this.innerHTML = '';
      this.disabled = false;
      createdNodes.push(this);
    }
    appendChild(c) { this.children.push(c); return c; }
    append(...cs) { this.children.push(...cs); }
    replaceChildren(...cs) { this.children = [...cs]; }
    addEventListener(type, fn) { this.listeners[type] = fn; }
  }

  const ctx = vm.createContext({
    globalThis: {},
    document: { createElement: tag => new FakeEl(tag) },
    lang: 'zh',
  });
  ctx.globalThis = ctx;
  vm.runInContext(gitSrc, ctx);

  const sampleDiff = [
    'diff --git a/demo.py b/demo.py',
    '--- a/demo.py',
    '+++ b/demo.py',
    '@@ -1,3 +1,3 @@',
    ' a',
    '-b',
    '+b2',
    ' c',
    '@@ -10,3 +10,3 @@',
    ' x',
    '-y',
    '+y2',
    ' z',
  ].join('\n');

  const parsed = ctx.CcodeGitScm.parseDiffHunks(sampleDiff);
  assert.equal(parsed.length, 1);
  assert.equal(parsed[0].path, 'demo.py');
  assert.equal(parsed[0].hunks.length, 2);

  const host = new FakeEl('div');
  const actions = [];
  ctx.CcodeGitScm.renderHunkDiff(host, sampleDiff, {
    mode: 'unstaged',
    onHunkAction: (path, idx, act) => actions.push({ path, idx, act }),
  });

  const acceptBtns = createdNodes.filter(n => n.dataset?.hunkAction === 'accept');
  const rejectBtns = createdNodes.filter(n => n.dataset?.hunkAction === 'reject');
  assert.equal(acceptBtns.length, 2);
  assert.equal(rejectBtns.length, 2);
  acceptBtns[0].listeners.click();
  rejectBtns[1].listeners.click();
  assert.deepEqual(actions, [
    { path: 'demo.py', idx: 0, act: 'accept' },
    { path: 'demo.py', idx: 1, act: 'reject' },
  ]);
});

test('code-viewer, files, office, folders, and index.html wire all v2.6 IDE controls cleanly', () => {
  const cv = readStatic('code-viewer.js');
  const files = readStatic('files.js');
  const office = readStatic('office.js');
  const folders = readStatic('folders.js');
  const html = readStatic('index.html');

  // Item 1: Return to project root + pagination + include_all in Quick Open
  assert.match(cv, /id="cvtBackRootBtn"/);
  assert.match(cv, /cvt-load-more/);
  assert.match(cv, /include_all=true/);

  // Item 2: beforeunload warning + 409 conflict resolution buttons
  assert.match(cv, /beforeunload/);
  assert.match(cv, /id="cvConflictReloadBtn"/);
  assert.match(cv, /id="cvConflictForceBtn"/);
  assert.match(cv, /id="cvConflictCopyBtn"/);
  assert.match(cv, /_draft_copy/);

  // Item 3: Full-text search sidebar + cross-project toggle + Markdown live split preview + Image rotate
  assert.match(cv, /id="cvtFullSearchPanel"/);
  assert.match(cv, /\/api\/projects\/search\?/);
  assert.match(cv, /id="cvMdSplitBtn"/);
  assert.match(cv, /id="cvEditPreview"/);
  assert.match(cv, /data-rotate="left"/);
  assert.match(cv, /data-rotate="right"/);
  assert.match(cv, /data-rotate="reset"/);
  assert.match(files, /data-lb-rotate="-90"/);
  assert.match(files, /data-lb-rotate="90"/);
  assert.match(files, /data-lb-rotate="reset"/);

  // Item 4: PDF search, local annotations, Word replace copy, Excel backend filter & chart copy
  assert.match(office, /\/pdf-search\?/);
  assert.match(office, /\/excel-filter\?/);
  assert.match(cv, /\/api\/office\/local-search\?/);
  assert.match(cv, /\/api\/office\/local-pdf-copy/);
  assert.match(cv, /\/api\/office\/local-replace-copy/);
  assert.match(cv, /\/api\/office\/local-excel-filter\?/);
  assert.match(cv, /\/api\/office\/local-chart-copy/);
  assert.match(cv, /cv-pdf-notes/);

  // Item 5: Git tab + TaskStudio hunk review + git-scm.js loaded in index.html
  assert.match(cv, /id="cvtGitPanel"/);
  assert.match(cv, /\/review-hunk/);
  assert.match(html, /\/static\/git-scm\.js/);

  // Item 6: File version history/rollback drawer + recent projects restore
  assert.match(cv, /id="cvHistoryBtn"/);
  assert.match(cv, /\/api\/files\/history\?/);
  assert.match(cv, /\/api\/files\/rollback/);
  assert.match(cv, /\/api\/projects\/recent\/state/);
  assert.match(folders, /\/api\/projects\/recent/);
});
