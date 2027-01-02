import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';
import '../src/ccode/static/markdown.js';
const render=globalThis.CCodeMarkdown.render;
test('Markdown keeps paragraphs, lists, tables and fenced code as blocks',()=>{
 const html=render('## 结果\n\n这是 **重点** 和 `code`。\n\n- 文件一\n- 文件二\n\n| 名称 | 大小 |\n| --- | --- |\n| a.txt | 12 B |\n\n```js\nconst x = "<b>";\n```');
 for(const tag of ['<h2>','<p>','<strong>','<ul>','<li>','<table>','<th>','<td>','<pre><code>'])assert.ok(html.includes(tag),tag);
 assert.ok(html.includes('&lt;b&gt;'));assert.equal((html.match(/<li>/g)||[]).length,2);
});
test('Markdown cannot inject HTML or javascript URLs',()=>{
 const html=render('<img src=x onerror=alert(1)>\n\n[x](javascript:alert(1))\n\n[安全](https://example.test)');
 assert.ok(!html.includes('<img'));assert.ok(!html.includes('href="javascript:'));assert.ok(html.includes('rel="noopener noreferrer"'));
});
function chatContext(){
 const input={value:'草稿',focus(){}};
 const context=vm.createContext({console,queueMicrotask,crypto:globalThis.crypto,
 uploadPumping:false,activeRunId:null,conversationId:'same-chat',selectedFileId:null,lang:'zh',
 termInputBusy:false,termApprovalsBusy:new Set(),lastUserMsg:'',CCodeIntent:{classifyMessage:()=>({action:'chat',useTools:false})},
 $:()=>input,autosizeComposer(){},hideSlashMenu(){},saveChatHistory(){},updateComposerStatus(){},beginTurn(){},endTurn(){},toast(){},addChat(){},runSlashText(){return false},openSettings(){},t:s=>s});
 vm.runInContext(readFileSync(new URL('../src/ccode/static/chat.js',import.meta.url),'utf8'),context);
 vm.runInContext('renderFollowups=()=>{};getModel=()=>"fake";',context);
 return context;
}
test('a question during generation is queued once without stopping the current turn',async()=>{
 const c=chatContext();vm.runInContext('chatRequestActive=true',c);
 await vm.runInContext('submitMessage("追加问题")',c);
 await vm.runInContext('submitMessage("追加问题")',c);
 assert.equal(vm.runInContext('pendingMessages.length',c),1);
 assert.equal(vm.runInContext('pendingMessages[0].text',c),'追加问题');
 assert.equal(vm.runInContext('chatRequestActive',c),true);
});
test('follow-up queue drains in order and stays in the original conversation',async()=>{
 const c=chatContext();
 vm.runInContext('var seen=[];dispatchMessage=async text=>{seen.push(text)};chatRequestActive=true;',c);
 await vm.runInContext('submitMessage("第一问")',c);await vm.runInContext('submitMessage("第二问")',c);
 vm.runInContext('chatRequestActive=false;',c);
 await vm.runInContext('drainFollowups()',c);
 assert.deepEqual(Array.from(vm.runInContext('seen',c)),['第一问','第二问']);
 assert.equal(vm.runInContext('pendingMessages.length',c),0);
 assert.equal(vm.runInContext('conversationId',c),'same-chat');
});

test('artifact exports include assistant code and exclude user prompts and cancelled turns',()=>{
 const c=vm.createContext({window:{},document:{readyState:'loading',addEventListener(){}}});
 vm.runInContext(readFileSync(new URL('../src/ccode/static/artifacts.js',import.meta.url),'utf8'),c);
 const collect=c.window.CcodeArtifacts.collect;
 const items=collect([{type:'user',text:'```python\nprivate prompt\n```'},
  {type:'agent',text:'```html\n<script>alert(1)</script>\n```'},
  {type:'agent',text:'```bash\nunfinished\n```',activity:{status:'cancelled'}},
  {type:'agent',text:'document '.repeat(40)}]);
 assert.equal(items.length,2);
 assert.equal(items[0].kind,'html');
 assert.equal(items[0].text,'<script>alert(1)</script>\n');
 assert.equal(items[1].kind,'markdown');
 assert.equal(collect([]).length,0);
});

test('execution history preserves explanation and tool ordering across reloads',()=>{
 const c=vm.createContext({Date,Map,window:{}});
 vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js',import.meta.url),'utf8'),c);
 const snapshot=vm.runInContext(`(()=>{
  const turn=Object.create(HarnessTurn.prototype);
  turn.steps=new Map([['a',{call_id:'a',tool:'terminal_run',status:'failed',exit_code:1,output:'first'}],['b',{call_id:'b',tool:'terminal_run',status:'completed',output:'second'}]]);
  turn.events=[{type:'think',summary:'Inspect sizes'},{call_id:'a'},{type:'think',summary:'Check the failure'},{call_id:'b'}];
  turn.activity={dataset:{state:'completed'}};turn.elapsed=500;
  return turn.snapshot();
 })()`,c);
 assert.deepEqual(Array.from(snapshot.steps,s=>s.type || s.call_id),['think','a','think','b']);
 assert.equal(snapshot.steps[1].exit_code,1);
 assert.equal(snapshot.steps[3].output,'second');
});

test('workspace icons use only SVG and share shapes with inline file badges', () => {
  const ctx = vm.createContext({window:{}, lang:'zh'});
  for (const script of ['markdown', 'harness']) {
    vm.runInContext(readFileSync(new URL('../src/ccode/static/' + script + '.js', import.meta.url), 'utf8'), ctx);
  }
  for (const name of ['app.ts', 'index.jsx', 'page.html', 'main.py', 'data.sql', 'site.css', 'config.yaml',
    'Dockerfile', 'Makefile', '.env.local', '.gitignore', 'photo.jpg', 'report.pdf', 'audio.wav',
    'movie.mp4', 'archive.zip', 'README.md', 'LICENSE', 'unknown.zzz', 'a.<img>', 'file.constructor']) {
    const html = ctx.changeFileIcon(name);
    assert.match(html, /^<span [^>]+><svg .*<\/svg><\/span>$/, name);
    assert.equal(html.replace(/<[^>]+>/g, ''), '', name);
    assert.doesNotMatch(html, /<text|<img|<script/i);
  }
  for (const name of ['app.ts', 'main.py', 'README.md', 'data.json']) {
    const inline = ctx.CCodeMarkdown.render('`' + name + '`');
    assert.ok(inline.includes(ctx.changeFileIcon(name).replace('hc-icon', 'md-file-badge')), name);
  }
  assert.equal(ctx.changeFileIcon('SRC/APP.TS'), ctx.changeFileIcon('app.ts'));
});

test('workflow steps use language file icons for file read/edit steps and monochrome icons without flower badges',()=>{
 const c=vm.createContext({Date,Map,window:{},lang:'zh'});
 vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js',import.meta.url),'utf8'),c);
 assert.ok(c.stepIconFor({tool:'project_file_read',path:'chat_agent.py'}).includes('ext-py'));
 assert.ok(c.stepIconFor({tool:'project_file_write',path:'win-ui.css'}).includes('ext-css'));
 assert.ok(c.stepIconFor({tool:'project_file_patch',path:'intent.js'}).includes('ext-js'));
 assert.ok(c.stepIconFor({tool:'terminal_run',summary:'ls -la'}).includes('<svg'));
 assert.ok(c.stepIconFor({tool:'win_system_info',reason:'读取本机系统与硬件配置信息'}).includes('<svg'));
 assert.ok(!c.stepIconFor({tool:'win_system_info'}).includes('hw-badge'));
 assert.ok(!c.planBadgesFor({summary:'Project review'},0).includes('hw-badge'));
 assert.ok(c.planBadgesFor({summary:'Check rail behavior and Optimization review'},1).includes('<svg'));
 assert.ok(!c.planBadgesFor({summary:'Check rail behavior and Optimization review'},1).includes('hw-gold'));
 assert.equal(c.formatStepTitle({tool:'project_file_read',path:'/repo/pyproject.toml'},true,false),'Reading pyproject.toml');
 assert.equal(c.formatStageLabel('Project review'),'Project review started working');
 assert.deepEqual({...c.countDiffLines({diff:'--- a/x.py\n+++ b/x.py\n@@ -1 +1,2 @@\n-old\n+new\n+more\n'})},{added:2,removed:1});
 assert.ok(c.changeFileIcon('chat_agent.py').includes('ext-py'));
 assert.ok(c.changeFileIcon('harness.css').includes('ext-css'));
 assert.ok(c.changeFileIcon('harness.js').includes('ext-js'));
 const editHtml=c.formatStepRichHtml({tool:'project_file_write',path:'/repo/src/harness.js',added:113,removed:5},false,false);
 assert.ok(editHtml.includes('Edited') && editHtml.includes('harness.js') && editHtml.includes('+113') && editHtml.includes('-5'));
 const analyzeHtml=c.formatStepRichHtml({tool:'project_file_read',path:'/repo/src/harness.css',start_line:255,end_line:287},false,false);
 assert.ok(analyzeHtml.includes('已读取') && analyzeHtml.includes('harness.css') && analyzeHtml.includes('#L255-287'));
 const chipHtml=render('Updated `ui_rendering.test.mjs` and `chat_agent.py`');
 assert.ok(chipHtml.includes('ext-js') && chipHtml.includes('ext-py'));
 const cppLine=c.highlightCodeLine('    std::cout << "Factorial of " << n << " is " << factorial(n) << std::endl;', 'cpp');
 assert.ok(cppLine.includes('<span class="tok-str">&quot;Factorial of &quot;</span>'));
 assert.ok(!cppLine.includes('class=&quot;') && !cppLine.includes('class="tok-kw"'), cppLine);
});

test('math renders fractions, limits and derivatives with all four delimiters',()=>{
 const c=vm.createContext({});
 vm.runInContext(readFileSync(new URL('../src/ccode/static/vendor/katex/katex.min.js',import.meta.url),'utf8'),c);
 vm.runInContext(readFileSync(new URL('../src/ccode/static/markdown.js',import.meta.url),'utf8'),c);
 const render=c.CCodeMarkdown.render;
 for(const input of [String.raw`$f'(0)=1$`,String.raw`\( f(0)=0 \)`,String.raw`\[\lim_{x\to0}\frac{f(x)}x=1\]`,String.raw`$$\frac{f(x)-f(0)}{x-0}$$`,String.raw`\\[ \\lim_{x \\to 0} \\frac{f(x)}{x}=1 \\]`]) {
  const html=render(input);assert.ok(html.includes('class="katex"'),input);assert.ok(!html.includes('math-error'),input);
 }
 const block=render(String.raw`$$\lim_{x\to0}
\frac{f(x)}x=1$$`);
 assert.ok(block.includes('katex-display'));assert.ok(block.includes('<math'));
 const code=render('```tex\n$not_math$\n```\n\n`\\(raw\\)`');
 assert.ok(!code.includes('class="katex"'));assert.ok(code.includes('$not_math$'));
 const broken=render(String.raw`$\invalidcommand{x}$`);assert.ok(broken.includes('math-error'));
 const unsafe=render(String.raw`$\href{javascript:alert(1)}{bad}$`);assert.ok(!unsafe.includes('href="javascript:'));
 assert.ok(!render('价格 $5 和 $10').includes('class="katex"'));
});

test('recovery is rejected while busy and never enters the follow-up queue',async()=>{
 const c=chatContext();vm.runInContext('chatRequestActive=true',c);
 await assert.rejects(vm.runInContext('submitMessage("恢复目标",{resumeTaskId:"original"})',c));
 assert.equal(vm.runInContext('pendingMessages.length',c),0);
});
test('recovery goal bypasses slash commands and errors reach the recovery panel',async()=>{
 const c=chatContext();
 vm.runInContext('var received;ensureConversationId=()=>conversationId;sendToLLM=async(text,model,tools,options)=>{received={text,tools,id:options.resumeTaskId};throw Error("stale checkpoint")};scheduleFollowups=()=>{};',c);
 await assert.rejects(vm.runInContext('submitMessage("/stop",{resumeTaskId:"original"})',c),/stale checkpoint/);
 assert.equal(vm.runInContext('received.text',c),'/stop');
 assert.equal(vm.runInContext('received.id',c),'original');
 assert.equal(vm.runInContext('isChatBusy()',c),false);
});

test('long replies coalesce updates and keep the scroll intent from before rendering', () => {
  let now = 1000;
  let timer;
  let nearBottom = true;
  const scrolls = [];
  const context = vm.createContext({
    window: {}, Date: {now: () => now},
    chatNearBottom: () => nearBottom,
    scrollDown: (_, follow) => scrolls.push(follow),
    fmtMsg: text => { nearBottom = false; return text; },
    setTimeout: (callback, delay) => { timer = {callback, delay}; return 1; }
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8'), context);
  const turn = vm.runInContext('Object.create(HarnessTurn.prototype)', context);
  turn.answerEl = {insertAdjacentHTML(_, html) { this.innerHTML = html; }};
  turn.text = 'a'.repeat(4500);
  turn._flushStreamRender();
  now += 20;
  turn.text += 'b';
  turn._flushStreamRender();
  const pending = timer;
  turn.text += 'c';
  turn._flushStreamRender();
  assert.equal(timer, pending);
  assert.equal(timer.delay, 44);
  assert.deepEqual(scrolls, [true]);
  now += 44;
  timer.callback();
  assert.deepEqual(scrolls, [true, false]);
  assert.equal(turn.answerEl.innerHTML, turn.text);
});

test('clipboard attachments preserve text paste and avoid duplicate uploads', () => {
  const c = vm.createContext({});
  vm.runInContext(readFileSync(new URL('../src/ccode/static/files.js', import.meta.url), 'utf8'), c);
  const received = [];
  c.enqueueUploads = files => received.push(...files);
  const image = {name: 'screen.png'};
  const item = {kind: 'file', getAsFile: () => image};
  function paste(files, items, text) {
    let prevented = false;
    c.pasteComposerAttachments({
      clipboardData: {files, items, getData: () => text},
      preventDefault() { prevented = true; }
    });
    return prevented;
  }
  assert.equal(paste([image], [item], ''), true);
  assert.equal(paste([], [item], 'caption'), false);
  assert.equal(paste([], [], 'text'), false);
  assert.equal(paste([image], [], ''), true);
  assert.deepEqual(received, [image, image, image]);
});

test('oversized attachments are skipped before starting an upload', () => {
  const warnings = [];
  let started = 0;
  const c = vm.createContext({lang:'zh', isChatBusy:()=>false,
    toast:message=>warnings.push(message), ensureConversationId:()=>started++});
  vm.runInContext(readFileSync(new URL('../src/ccode/static/files.js', import.meta.url), 'utf8'), c);
  c.pumpUploadQueue = () => {};
  const max = 50 * 1024 * 1024;
  const huge = {name:'large.png', size:max + 1};
  const valid = {name:'valid.png', size:max};
  c.enqueueUploads([huge]);
  assert.equal(started, 0);
  c.enqueueUploads([huge, valid]);
  assert.equal(started, 1);
  assert.deepEqual(Array.from(vm.runInContext('uploadQueue', c)), [valid]);
  assert.match(warnings[0], /50 MiB/);
});

test('attachment restore batches rows and keeps concurrent uploads unique', async () => {
  const files = Array.from({length:500}, (_, i) => ({id:'f' + i, filename:i + '.txt'}));
  const rows = [];
  let commits = 0, refreshes = 0;
  const list = {appendChild(batch) { commits++; rows.push(...batch.children); }};
  const context = vm.createContext({
    uploadedFiles:{}, selectedFileId:null,
    $:id=>id === 'fileList' ? list : null,
    fetch:async()=>({ok:true, json:async()=>({files})}),
    document:{createDocumentFragment:()=>({
      children:[], appendChild(node) { this.children.push(node); },
      get childElementCount() { return this.children.length; }
    })},
    updateRightbarCounts:()=>refreshes++
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/files.js', import.meta.url), 'utf8'), context);
  context.createFileRow = data => data.file_id;
  context.selectFile = () => {};
  await context.loadFiles();
  assert.equal(commits, 1);
  assert.equal(refreshes, 1);
  assert.deepEqual(rows, files.map(file => file.id));
  context.addFileToList({file_id:'f12', filename:'12.txt', md5:'from-upload'});
  await context.loadFiles();
  assert.equal(commits, 1);
  assert.equal(context.uploadedFiles.f12.md5, 'from-upload');
});

test('attachment selection updates individual rows and persists removal only after success', async () => {
  const active = new Set(), removed = [], saved = [];
  const rows = new Map(['a', 'b'].map(id => ['source-file-' + id, {
    classList: {add: () => active.add(id), remove: () => active.delete(id)},
    remove: () => removed.push(id)
  }]));
  const c = vm.createContext({
    $: key => rows.get(key), selectedFileId: null, uploadedFiles: {a:{}, b:{}},
    persistThreadSnapshot: () => saved.push(c.selectedFileId),
    isChatBusy: () => false, toast() {}, updateRightbarCounts() {},
    apiJson: async () => { throw Error('offline'); }
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/files.js', import.meta.url), 'utf8'), c);
  c.selectFile('a');
  c.selectFile('b');
  c.selectFile('b');
  await c.removeFile('b');
  assert.deepEqual([...active], ['b']);
  assert.deepEqual(saved, ['a', 'b']);
  c.apiJson = async () => ({});
  await c.removeFile('a');
  assert.equal(c.selectedFileId, 'b');
  await c.removeFile('b');
  assert.deepEqual([...active], []);
  assert.deepEqual(removed, ['a', 'b']);
  assert.deepEqual(saved, ['a', 'b', null]);
});

test('snapshot save recovers after quota failures and renders the stored list', () => {
  const app = readFileSync(new URL('../src/ccode/static/app.js', import.meta.url), 'utf8');
  const saved = [{id:'thread', title:'saved'}];
  let warnings = 0, renders = 0, writable = false;
  const c = vm.createContext({
    window:{}, conversationId:'c', chatHistory:[{text:'draft'}], selectedFileId:null,
    savingThreadSnapshot:false, snapshotSaveWarned:false, currentThreadKey:'thread',
    readThreads:()=>[], threadTitle:()=>'', threadSummary:()=>'', threadMeta:()=>'',
    writeThreads:()=>writable && saved, localStorage:{setItem(){throw Error('quota');}},
    renderThreadList:list=>{assert.equal(list,saved); renders++;}, renderChatRail(){},
    lang:'zh', toast:()=>warnings++
  });
  vm.runInContext(app.slice(app.indexOf('function persistThreadSnapshot()'), app.indexOf('// Renders thread rows')), c);
  c.persistThreadSnapshot();
  c.persistThreadSnapshot();
  assert.equal(warnings, 1);
  writable = true;
  c.persistThreadSnapshot();
  assert.equal(renders, 1);
  assert.equal(c.savingThreadSnapshot, false);
  assert.equal(c.snapshotSaveWarned, false);
});

test('long code blocks render collapsible chrome, wrap toggle, and shell run button', () => {
  const longPy = Array.from({length: 30}, (_, i) => `print("line ${i + 1}")`).join('\n');
  const html = render('```python\n' + longPy + '\n```\n\n```powershell\nGet-Process | Select-Object -First 5\n```');
  assert.ok(html.includes('is-long-code is-code-collapsed'));
  assert.ok(html.includes('30 行'));
  assert.ok(html.includes('data-fold-code'));
  assert.ok(html.includes('data-wrap-code'));
  assert.ok(html.includes('md-code-expand-bar'));
  assert.ok(html.includes('data-run-code'));
});

test('adaptive streaming throttle scales intervals for very long replies', () => {
  let now = 2000;
  let lastDelay = null;
  const context = vm.createContext({
    window: {}, Date: {now: () => now},
    chatNearBottom: () => true,
    scrollDown: () => {},
    fmtMsg: text => text,
    setTimeout: (_cb, delay) => { lastDelay = delay; return 1; }
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8'), context);
  const turn = vm.runInContext('Object.create(HarnessTurn.prototype)', context);
  turn.answerEl = {insertAdjacentHTML() {}};
  turn.text = 'x'.repeat(20000);
  turn._flushStreamRender();
  now += 10;
  turn.text += 'y';
  turn._flushStreamRender();
  assert.equal(lastDelay, 100); // 110ms - 10ms
  turn._trailingTimer = 0;
  turn.text = 'x'.repeat(45000);
  turn._flushStreamRender();
  assert.equal(lastDelay, 150); // 160ms - 10ms
});

test('syntax highlighting tokenizes multi-language code safely with pure-CSS line numbers', () => {
  const sample = [
    '# comment',
    'def greet(name: str, count: int = 3) -> str:',
    '    return f"hi {name} <script>" * count',
    'print(greet("ccode", 2))',
    'x = 42',
    'y = True',
  ].join('\n');
  const html = render('```python\n' + sample + '\n```');
  assert.ok(html.includes('has-linenos'));
  assert.ok(html.includes('data-linenos-code'));
  assert.ok(html.includes('class="md-cl"'));
  assert.ok(html.includes('class="tok-kw">def</span>'));
  assert.ok(html.includes('class="tok-fn">greet</span>'));
  assert.ok(html.includes('class="tok-com"># comment</span>'));
  assert.ok(html.includes('class="tok-num">42</span>'));
  assert.ok(html.includes('&lt;script&gt;'));
  assert.ok(!html.includes('<script>'));
});

test('giant plain-text paste automatically converts to a .txt attachment while short text pastes inline', () => {
  const received = [];
  const c = vm.createContext({File: globalThis.File, Date, toast() {}, lang: 'zh'});
  vm.runInContext(readFileSync(new URL('../src/ccode/static/files.js', import.meta.url), 'utf8'), c);
  c.enqueueUploads = files => received.push(...files);
  let preventedShort = false;
  c.pasteComposerAttachments({
    clipboardData: {files: [], items: [], getData: () => 'hello short paste'},
    preventDefault() { preventedShort = true; }
  });
  assert.equal(preventedShort, false);
  assert.equal(received.length, 0);

  let preventedGiant = false;
  const giant = Array.from({length: 140}, (_, i) => `log line ${i}: ccode diagnostic payload`).join('\n');
  c.pasteComposerAttachments({
    clipboardData: {files: [], items: [], getData: () => giant},
    preventDefault() { preventedGiant = true; }
  });
  assert.equal(preventedGiant, true);
  assert.equal(received.length, 1);
  assert.match(received[0].name, /^pasted-\d{6}\.txt$/);
  assert.equal(received[0].size, Buffer.byteLength(giant, 'utf8'));
});

test('diff code blocks color added/removed/hunk lines and tables include copy actions', () => {
  const md = [
    '```diff',
    '--- a/app.py',
    '+++ b/app.py',
    '@@ -1,2 +1,2 @@',
    '-old_call()',
    '+new_call()',
    '```',
    '',
    '| 项 | 状态 |',
    '| --- | --- |',
    '| FTS5 | 启用 |',
  ].join('\n');
  const html = render(md);
  assert.ok(html.includes('tok-diff-hdr'));
  assert.ok(html.includes('tok-diff-hunk'));
  assert.ok(html.includes('tok-diff-del'));
  assert.ok(html.includes('tok-diff-add'));
  assert.ok(html.includes('data-copy-table="tsv"'));
  assert.ok(html.includes('data-copy-table="md"'));
});

test('chat mode cycles agent -> plan -> ask and live steer posts only while active', async () => {
  const posted = [];
  const modeBtn = {dataset: {}};
  const modeLabel = {textContent: ''};
  const input = {value: '改用 SQLite FTS5', placeholder: '', focus() {}};
  const store = new Map();
  const c = vm.createContext({
    console, queueMicrotask, crypto: globalThis.crypto,
    localStorage: {getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v)},
    uploadPumping: false, activeRunId: null, conversationId: 'cid-steer', selectedFileId: null, lang: 'zh',
    termInputBusy: false, termApprovalsBusy: new Set(), lastUserMsg: '',
    CCodeIntent: {classifyMessage: () => ({action: 'chat', useTools: false})},
    $: id => id === 'composerMode' ? modeBtn : id === 'composerModeLabel' ? modeLabel : input,
    fetch: async (url, opts) => {
      posted.push({url, body: JSON.parse(opts.body)});
      return {ok: true, status: 200, text: async () => JSON.stringify({queued: 1})};
    },
    readResponseJson: async r => JSON.parse(await r.text()),
    autosizeComposer() {}, hideSlashMenu() {}, saveChatHistory() {}, updateComposerStatus() {},
    beginTurn() {}, endTurn() {}, toast() {}, addChat() {}, runSlashText() { return false; }, openSettings() {}, t: s => s
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/chat.js', import.meta.url), 'utf8'), c);
  assert.equal(c.getChatMode(), 'agent');
  c.cycleChatMode();
  assert.equal(c.getChatMode(), 'plan');
  assert.equal(modeBtn.dataset.mode, 'plan');
  assert.equal(modeLabel.textContent, '规划');
  assert.equal(store.get('ccode.chat_mode'), 'plan');
  c.cycleChatMode();
  assert.equal(c.getChatMode(), 'ask');
  assert.equal(modeLabel.textContent, '问答');
  c.cycleChatMode();
  assert.equal(c.getChatMode(), 'agent');

  // Idle turn ignores live steer; active turn posts immediately to /steer and clears composer
  assert.equal(await c.steerActiveNow(), false);
  assert.equal(posted.length, 0);
  vm.runInContext('chatRequestActive = true;', c);
  assert.equal(await c.steerActiveNow(), true);
  assert.equal(posted.length, 1);
  assert.equal(posted[0].url, '/api/chat/cid-steer/steer');
  assert.equal(posted[0].body.message, '改用 SQLite FTS5');
  assert.equal(input.value, '');
});

test('harness formats colored inline diffs, auto-collapses healthy turns, and preserves plan/reasoning/steer snapshots', () => {
  const c = vm.createContext({Date, Map, window: {}, lang: 'zh'});
  vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8'), c);
  const diffHtml = c.renderColoredDiffHtml('--- a/web.py\n+++ b/web.py\n@@ -10,2 +10,2 @@\n-old <tag>\n+new <tag>');
  assert.ok(diffHtml.includes('hc-dl is-hdr'));
  assert.ok(diffHtml.includes('hc-dl is-hunk'));
  assert.ok(diffHtml.includes('hc-dl is-del') && diffHtml.includes('&lt;tag&gt;'));
  assert.ok(diffHtml.includes('hc-dl is-add'));
  assert.ok(!diffHtml.includes('<tag>'));

  const result = vm.runInContext(`(() => {
    const labelEl = {textContent: '', classList: {cls: new Set(), add(x){this.cls.add(x)}, remove(x){this.cls.delete(x)}}};
    const metaEl = {textContent: '', hidden: true};
    const durEl = {textContent: ''};
    const turn = Object.create(HarnessTurn.prototype);
    turn.mode = 'plan';
    turn.started = Date.now() - 4000;
    turn.elapsed = 4000;
    turn.finished = false;
    turn._userToggledActivity = false;
    turn.steps = new Map([['r1', {call_id: 'r1', tool: 'project_file_read', path: 'src/app.py', status: 'completed'}]]);
    turn.events = [
      {type: 'reasoning', content: '先分析依赖再写计划'},
      {call_id: 'r1'},
      {type: 'steer', message: '注意兼容 Windows'}
    ];
    turn.pending = {hidden: false};
    turn.liveFoot = {hidden: false, textContent: ''};
    turn.answerEl = {classList: {remove(){}}, querySelector(){return null;}};
    turn.root = {classList: {remove(){}}};
    turn.activity = {
      open: true,
      dataset: {state: 'running'},
      classList: {toggle(){}},
      querySelector(sel) { return sel === '.ha-label' ? labelEl : sel === '.ha-meta' ? metaEl : durEl; }
    };
    turn.finish('completed', {skipFlush: true});
    const snap = turn.snapshot();
    return {
      openAfterOk: turn.activity.open,
      label: labelEl.textContent,
      meta: metaEl.textContent,
      shimmerRemoved: !labelEl.classList.cls.has('is-shimmer'),
      snap
    };
  })()`, c);
  assert.equal(result.openAfterOk, false);
  assert.equal(result.label, '方案规划完成');
  assert.equal(result.meta, '读取 1');
  assert.equal(result.shimmerRemoved, true);
  assert.equal(result.snap.mode, 'plan');
  assert.deepEqual(Array.from(result.snap.steps, s => s.type || s.call_id), ['reasoning', 'r1', 'steer']);
});

test('mention trigger parser detects @file queries and diffstat bar scales 5 proportional blocks', () => {
  const appSrc = readFileSync(new URL('../src/ccode/static/app.js', import.meta.url), 'utf8');
  const start = appSrc.indexOf('function parseMentionTrigger(');
  const end = appSrc.indexOf('\nfunction hideMentionMenu(');
  const mc = vm.createContext({});
  vm.runInContext(appSrc.slice(start, end), mc);

  assert.deepEqual({...mc.parseMentionTrigger('@har', 4)}, {start: 0, end: 4, query: 'har'});
  assert.deepEqual({...mc.parseMentionTrigger('检查一下 @src/web.py', 16)}, {start: 5, end: 16, query: 'src/web.py'});
  assert.deepEqual({...mc.parseMentionTrigger('修改，@app', 7)}, {start: 3, end: 7, query: 'app'});
  // Emails must not trigger @ file mentions
  assert.equal(mc.parseMentionTrigger('contact user@example.com', 24), null);
  assert.equal(mc.parseMentionTrigger('hello @file done', 16), null);

  const hc = vm.createContext({Date, Map, window: {}, lang: 'zh'});
  vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8'), hc);
  assert.equal(hc.renderDiffStatBar(0, 0), '');
  const mixed = hc.renderDiffStatBar(40, 10);
  assert.equal((mixed.match(/is-add/g) || []).length, 4);
  assert.equal((mixed.match(/is-del/g) || []).length, 1);
  const allAdd = hc.renderDiffStatBar(12, 0);
  assert.equal((allAdd.match(/is-add/g) || []).length, 5);
  assert.equal((allAdd.match(/is-del/g) || []).length, 0);
});

test('user @file mentions render clickable escaped chips and live reasoning replace deduplicates slots', () => {
  const appSrc = readFileSync(new URL('../src/ccode/static/app.js', import.meta.url), 'utf8');
  const start = appSrc.indexOf('function formatUserMessageHtml(');
  const end = appSrc.indexOf('\nfunction addChatDOM(');
  const uc = vm.createContext({
    esc: s => String(s ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]))
  });
  vm.runInContext(appSrc.slice(start, end), uc);
  const html = uc.formatUserMessageHtml('检查 @src/ccode/web.py 和 @README.md，联系 dev@example.com <script>');
  assert.ok(html.includes('class="user-mention-chip" data-open-path="src/ccode/web.py"'));
  assert.ok(html.includes('<span>web.py</span>'));
  assert.ok(html.includes('data-open-path="README.md"'));
  assert.ok(!html.includes('data-open-path="example.com"'));
  assert.ok(!html.includes('<script>') && html.includes('&lt;script&gt;'));

  const hc = vm.createContext({
    Date, Map, window: {}, lang: 'zh',
    scrollDown() {},
    document: {
      createElement: () => ({
        className: '', innerHTML: '',
        classList: {toggle() {}, remove() {}},
        querySelector: () => ({textContent: ''}),
      })
    }
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8'), hc);
  const snap = vm.runInContext(`(() => {
    const turn = Object.create(HarnessTurn.prototype);
    turn.mode = 'agent';
    turn.steps = new Map();
    turn.events = [];
    turn.pending = {hidden: false};
    turn.answerEl = {before() {}};
    turn.activity = {dataset: {state: 'completed'}};
    turn.elapsed = 1000;
    turn.step({type: 'reasoning', id: 'r1', replace: true, output: '第一步草稿'});
    turn.step({type: 'reasoning', id: 'r1', replace: true, output: '第一步完整思考'});
    turn.step({type: 'reasoning', id: 'r2', replace: true, output: '第二步思考'});
    return {
      chunks: turn._reasoningChunks,
      snap: turn.snapshot()
    };
  })()`, hc);
  assert.deepEqual(Array.from(snap.chunks), ['第一步完整思考', '第二步思考']);
  assert.equal(snap.snap.steps.length, 2);
  assert.equal(snap.snap.steps[0].output, '第一步完整思考');
});

test('Markdown renders semantic Callout alerts, Task list checkboxes, and Windows-aware file run commands', () => {
  const md = [
    '> [!TIP] 直接按 `Shift+Tab` 切换模式',
    '> 支持自动 / 规划 / 问答三种模式。',
    '',
    '> [!WARNING]',
    '> 生产环境执行变更前请先在 Plan 模式核对范围。',
    '',
    '> 普通引用段落',
    '',
    '- [x] 打通实时流式思考管道',
    '- [ ] 补充端到端视觉回归',
  ].join('\n');
  const html = render(md);
  assert.ok(html.includes('md-callout is-tip') && html.includes('提示'));
  assert.ok(html.includes('md-callout is-warning') && html.includes('注意'));
  assert.ok(html.includes('<blockquote><p>普通引用段落</p></blockquote>'));
  assert.ok(html.includes('class="md-task-list"'));
  assert.ok(html.includes('class="md-task is-checked"'));
  assert.ok(html.includes('class="md-task is-unchecked"'));

  const cvSrc = readFileSync(new URL('../src/ccode/static/code-viewer.js', import.meta.url), 'utf8');
  const start = cvSrc.indexOf('function runCommandForFile(');
  const end = cvSrc.indexOf('\n  function ensurePane(');
  const winCtx = vm.createContext({navigator: {platform: 'Win32', userAgent: 'Windows NT 10.0'}});
  vm.runInContext(cvSrc.slice(start, end), winCtx);
  assert.equal(winCtx.runCommandForFile({path: 'src/app.py', name: 'app.py'}), 'python "src/app.py"');
  assert.ok(winCtx.runCommandForFile({path: 'scripts/build.ps1', name: 'build.ps1'}).includes('powershell -ExecutionPolicy Bypass'));
  assert.ok(winCtx.runCommandForFile({path: 'main.cpp', name: 'main.cpp'}).includes('ccode_run.exe'));

  const macCtx = vm.createContext({navigator: {platform: 'MacIntel', userAgent: 'Macintosh'}});
  vm.runInContext(cvSrc.slice(start, end), macCtx);
  assert.equal(macCtx.runCommandForFile({path: 'src/app.py', name: 'app.py'}), 'python3 "src/app.py"');

  const nStart = cvSrc.indexOf('function normalizeTreeRelPath(');
  const nEnd = cvSrc.indexOf('\n  function invalidateReviewCache(');
  const tc = vm.createContext({});
  vm.runInContext(cvSrc.slice(nStart, nEnd), tc);
  assert.equal(
    tc.normalizeTreeRelPath('C:\\Users\\demo\\repo\\src\\ccode\\web.py', 'c:/Users/demo/repo'),
    'src/ccode/web.py'
  );
  assert.deepEqual(
    Array.from(tc.ancestorDirsOf('src/ccode/static/harness.js')),
    ['src', 'src/ccode', 'src/ccode/static']
  );
  assert.deepEqual(Array.from(tc.ancestorDirsOf('README.md')), []);

  const hc = vm.createContext({Date, Map, window: {}, lang: 'zh'});
  vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8'), hc);
  const outlineHtml = hc.formatStepRichHtml({
    tool: 'project_file_outline',
    path: 'src/ccode/web.py',
    output: 'Outline: src/ccode/web.py (python · 2800 lines · 42 symbols)'
  }, false, false);
  assert.ok(outlineHtml.includes('Outlined') && outlineHtml.includes('web.py') && outlineHtml.includes('42 symbols'));
});

test('Markdown keeps loose ordered lists with nested bullets inside a single <ol> and respects start', () => {
  const md = [
    '1. 检查改动：',
    '   - 确认所有改动已应用',
    '',
    '2. 运行测试：',
    '   - 执行单元测试',
    '',
    '3. 验证结果：',
    '   - 核对输出',
  ].join('\n');
  const html = render(md);
  assert.equal((html.match(/<ol\b/g) || []).length, 1);
  assert.equal((html.match(/<\/ol>/g) || []).length, 1);
  assert.ok(html.includes('检查改动') && html.includes('运行测试') && html.includes('验证结果'));

  const started = render('3. 第三步\n\n4. 第四步');
  assert.ok(started.includes('<ol start="3">'));
});

test('harness deduplicates matching think/tool rows, hides redundant live footer, and formats tok/s telemetry', () => {
  const mkEl = (tag = 'div') => {
    const el = {
      tagName: tag.toUpperCase(),
      className: '',
      hidden: false,
      open: false,
      _text: '',
      get textContent() { return this._text; },
      set textContent(v) { this._text = String(v ?? ''); this.children = []; },
      _html: '',
      dataset: {},
      children: [],
      parentNode: null,
      classList: {
        _s: new Set(),
        add(...xs) { xs.forEach(x => this._s.add(x)); },
        remove(...xs) { xs.forEach(x => this._s.delete(x)); },
        toggle(x, f) { if (f === undefined) { if (this._s.has(x)) this._s.delete(x); else this._s.add(x); } else if (f) this._s.add(x); else this._s.delete(x); },
        contains(x) { return this._s.has(x); },
      },
      setAttribute() {},
      addEventListener() {},
      remove() {
        if (this.parentNode) {
          this.parentNode.children = this.parentNode.children.filter(c => c !== this);
          this.parentNode = null;
        }
      },
      append(...nodes) { for (const n of nodes) { if (n && typeof n === 'object') { n.parentNode = this; this.children.push(n); } } },
      appendChild(n) { this.append(n); return n; },
      prepend(n) { if (n && typeof n === 'object') { n.parentNode = this; this.children.unshift(n); } },
      before(n) { if (this.parentNode && n) this.parentNode.append(n); },
      replaceChildren(...nodes) { this.children = []; this.append(...nodes); },
      insertAdjacentHTML(_, h) { this._html += h; },
      set innerHTML(v) { this._html = String(v); },
      get innerHTML() { return this._html; },
      querySelector(sel) {
        if (sel === '.msg-tools') return this._tools || null;
        if (sel === '.harness-pending') return this._pending || (this._pending = mkEl('div'));
        if (sel === '.harness-activity') return this._activity || (this._activity = mkEl('details'));
        if (sel === '.harness-live-foot') return this._liveFoot || (this._liveFoot = mkEl('div'));
        if (sel === '.harness-answer') return this._answer || (this._answer = mkEl('div'));
        if (sel === '.harness-steps') return this._steps || (this._steps = mkEl('ol'));
        if (sel === '.ha-label') return this._haLabel || (this._haLabel = mkEl('span'));
        if (sel === '.ha-meta') return this._haMeta || (this._haMeta = mkEl('span'));
        if (sel === '.ha-duration') return this._haDur || (this._haDur = mkEl('span'));
        if (sel === '.hs-icon') return this._hsIcon || (this._hsIcon = mkEl('span'));
        if (sel === '.hs-title') return this._hsTitle || (this._hsTitle = mkEl('span'));
        if (sel === '.hs-status') return this._hsStatus || (this._hsStatus = mkEl('span'));
        if (sel === '.hs-reason') return this._hsReason || (this._hsReason = mkEl('p'));
        if (sel === '.hs-output') return this._hsOutput || (this._hsOutput = mkEl('div'));
        if (sel === '.hs-approval') return this._hsApproval || (this._hsApproval = mkEl('div'));
        if (sel === '.hs-copy') return this._hsCopy || (this._hsCopy = mkEl('button'));
        if (sel === '.hs-command') return this._hsCmd || null;
        if (sel === 'pre') return this._pre || (this._pre = mkEl('pre'));
        if (sel === 'summary') return this._sum || (this._sum = mkEl('summary'));
        if (sel === 'details') return this._det || (this._det = mkEl('details'));
        return null;
      },
      querySelectorAll() { return []; },
    };
    return el;
  };
  const chatMessages = mkEl('div');
  const ctx = vm.createContext({
    Date, Map, Set, Array, Number, String, Boolean, Math,
    window: {}, lang: 'zh', conversationId: 'c-dedup', chatHistory: [],
    document: { createElement: mkEl },
    $: (id) => id === 'chatMessages' ? chatMessages : null,
    fmtMsg: (s) => `<p>${s}</p>`,
    addMessageTools: (el) => { const t = mkEl('div'); el._tools = t; el.append(t); },
    regenIcon: () => '<svg></svg>',
    regenerateLast: () => {},
    t: (k) => k,
    formatTurnDuration: (ms) => Math.round(ms / 1000) + 's',
    chatNearBottom: () => true,
    scrollDown: () => {},
    saveChatHistory: () => {},
    renderChatRail: () => {},
    copyText: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8'), ctx);
  const turn = ctx.startHarness({ mode: 'agent' });
  turn.step({ type: 'think', tool: 'think', summary: '读取本机系统与硬件配置信息', ok: true });
  assert.equal(turn.root.querySelector('.harness-steps').children.length, 1);
  turn.step({ type: 'tool_start', call_id: 'c1', tool: 'win_system_info', reason: '读取本机系统与硬件配置信息', summary: '读取本机系统与硬件配置信息', status: 'running' });
  // Duplicate think DOM node was absorbed by matching tool row, leaving 1 clean row, while events keep both.
  assert.equal(turn.root.querySelector('.harness-steps').children.length, 1);
  assert.equal(turn.liveFoot.hidden, true);
  assert.deepEqual(Array.from(turn.snapshot().steps, s => s.call_id || s.type), ['think', 'c1']);

  turn.elapsed = 18000;
  turn.answer('本机配置如下', { telemetry: { out_tokens: 342, tok_per_sec: 42 } });
  const pill = turn.answerEl._tools.children.find(c => c.className === 'turn-meta-pill');
  assert.ok(pill && pill.textContent.includes('342 tok') && pill.textContent.includes('42 tok/s'), pill?.textContent);

  assert.ok(ctx.formatStepRichHtml({ tool: 'win_process_list' }, false, false).includes('本机运行进程'));
  assert.ok(ctx.formatStepRichHtml({ tool: 'win_network_services' }, false, false).includes('监听端口与网络服务'));
  assert.ok(ctx.formatStepRichHtml({ tool: 'project_file_search', summary: 'run_chat_turn' }, false, false).includes('已搜索'));
  // Phase 3: semantic icons & natural hints for browser, desktop, subagent, office, mcp, bg terminal
  assert.ok(ctx.stepIconFor({ tool: 'builtin_browser' }).includes('is-browser'));
  assert.ok(ctx.stepIconFor({ tool: 'computer_use' }).includes('is-desktop'));
  assert.ok(ctx.stepIconFor({ tool: 'invoke_subagent', role: 'research' }).includes('is-subagent'));
  assert.ok(ctx.stepIconFor({ tool: 'office_excel_create' }).includes('is-excel'));
  assert.ok(ctx.stepIconFor({ tool: 'mcp__github__list_prs' }).includes('is-mcp'));
  assert.ok(ctx.stepIconFor({ tool: 'terminal_start' }).includes('is-bgterm'));
  const bpHtml = ctx.formatStepRichHtml({ tool: 'builtin_browser', phase: 'navigate', url: 'https://github.com/zhuzhuc/ccode', summary: '打开仓库' }, false, false);
  assert.ok(bpHtml.includes('已打开网页') && bpHtml.includes('github.com') && !bpHtml.includes('builtin_browser'));
  const cuHtml = ctx.formatStepRichHtml({ tool: 'computer_use', app: 'Google Chrome', summary: '截取当前窗口' }, false, false);
  assert.ok(cuHtml.includes('桌面操控') && cuHtml.includes('Google Chrome') && !cuHtml.includes('computer_use'));
  const subHtml = ctx.formatStepRichHtml({ tool: 'invoke_subagent', subagent_type: 'browser', summary: '检查页面登录态' }, true, false);
  assert.ok(subHtml.includes('浏览器代理') && subHtml.includes('hs-role-badge'));
  const mcpHtml = ctx.formatStepRichHtml({ tool: 'mcp__github__list_prs', summary: '列出 PR' }, false, false);
  assert.ok(mcpHtml.includes('hs-mcp-pill') && mcpHtml.includes('github') && mcpHtml.includes('list_prs') && !mcpHtml.includes('mcp__'));
  const xlsHtml = ctx.formatStepRichHtml({ tool: 'office_excel_create', summary: '销售报表.xlsx' }, false, false);
  assert.ok(xlsHtml.includes('已生成 Excel') && !xlsHtml.includes('office_excel_create'));
  // Phase 2.3: live subagent card exposes inline Stop button while running, and cleans it on completion
  const turn2 = ctx.startHarness({ mode: 'agent' });
  turn2.step({
    type: 'subagent',
    tool: 'invoke_subagent',
    call_id: 'sub-sa-demo1',
    subagent_id: 'sa-demo1',
    subagent_type: 'research',
    role: '调研代理',
    status: 'running',
    summary: '扫描认证路由',
  });
  const liveRow = turn2.rows.get('sub-sa-demo1');
  const stopBtn = liveRow.querySelector('.hs-status').children.find(c => c.className === 'hs-subagent-stop');
  assert.ok(stopBtn && stopBtn.dataset.killSubagent === 'sa-demo1');
  turn2.step({
    type: 'subagent',
    tool: 'invoke_subagent',
    call_id: 'sub-sa-demo1',
    subagent_id: 'sa-demo1',
    subagent_type: 'research',
    role: '调研代理',
    status: 'completed',
    ok: true,
    duration_ms: 820,
    summary: '找到 4 条认证路由',
    output: 'GET /api/auth/status ...',
  });
  assert.equal(liveRow.querySelector('.hs-status').textContent, '完成 · 820ms');
  assert.equal(liveRow.querySelector('.hs-status').children.filter(c => c.className === 'hs-subagent-stop').length, 0);

  turn2.step({type:'subagent',tool:'invoke_subagent',call_id:'sub-paused',subagent_id:'example',
    status:'paused',subagent_type:'research',timeline:[{status:'running',active_ms:110,attempt:1},{status:'paused',active_ms:135,attempt:1,tokens:13}]});
  const pausedRow = turn2.rows.get('sub-paused');
  assert.match(pausedRow.querySelector('.hs-status').textContent,/已暂停/);
  assert.match(pausedRow.querySelector('.hs-output').querySelector('pre').textContent,/运行中.*110ms.*\n已暂停.*13 tok/);
  assert.doesNotMatch(pausedRow.querySelector('.hs-title').innerHTML,/子代理完成/);

  // Phase 2.3 full: Subagents right-sidebar panel renders role badges, worktree pill, stop button, and escapes prompt
  const badgeEl = mkEl('span');
  const summaryEl = mkEl('span');
  const listEl = mkEl('div');
  const saWin = {};
  const saCtx = vm.createContext({
    window: saWin,
    lang: 'zh',
    conversationId: 'conv-sa-panel',
    setInterval: () => 99,
    clearInterval: () => {},
    document: {
      readyState: 'complete',
      getElementById: (id) => ({ rbTabAgentsCount: badgeEl, saStatusSummary: summaryEl, subagentsList: listEl }[id] || null),
    },
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/subagents-pane.js', import.meta.url), 'utf8'), saCtx);
  saWin.ccodeRenderSubagentsList([
    {
      subagent_id: 'sa-run1',
      subagent_type: 'coder',
      role: '编码代理',
      workspace_mode: 'worktree',
      status: 'running',
      duration_ms: 1500,
      prompt: '修复 <script> 边界',
      summary: '正在修改文件',
      step_count: 2,
      steps: [{ summary: '读取 web.py' }],
    },
    {
      subagent_id: 'sa-done1',
      subagent_type: 'research',
      role: '调研代理',
      workspace_mode: 'inherit',
      status: 'completed',
      duration_ms: 620,
      prompt: '扫描路由',
      summary: '找到 8 条路由',
      step_count: 1,
      steps: [],
    },
  ]);
  assert.equal(badgeEl.textContent, '1/2');
  assert.ok(badgeEl.classList.contains('is-live'));
  assert.ok(listEl.innerHTML.includes('Worktree'));
  assert.ok(listEl.innerHTML.includes('data-sa-kill="sa-run1"'));
  assert.ok(!listEl.innerHTML.includes('data-sa-kill="sa-done1"'));
  assert.ok(listEl.innerHTML.includes('data-sa-send="sa-done1"'));
  assert.ok(listEl.innerHTML.includes('&lt;script&gt;') && !listEl.innerHTML.includes('<script>'));
});

test('multimodal composer media tray and user chat bubble render images, videos, and capability hints safely', () => {
  const tray = { hidden: true, innerHTML: '', dataset: {}, addEventListener() {} };
  const fCtx = vm.createContext({
    lang: 'zh',
    selectedProvider: 'gemini',
    getModel: () => 'gemini-2.5-flash',
    selectedFileId: null,
    uploadedFiles: {
      img1: { file_id: 'img1', filename: 'shot<1>.png', file_type: 'PNG image', media_kind: 'image', width: 1280, height: 720, size: 102400 },
      vid1: { file_id: 'vid1', filename: 'demo.mp4', file_type: 'Video (MP4)', media_kind: 'video', duration_s: 18, poster_url: '/api/files/vid1/poster', size: 2048000 },
    },
    $: (id) => id === 'composerMediaTray' ? tray : null,
    esc: s => String(s ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch])),
    updateComposerStatus() {},
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/files.js', import.meta.url), 'utf8'), fCtx);
  fCtx.addComposerMedia('img1');
  fCtx.addComposerMedia('vid1');
  assert.equal(tray.hidden, false);
  assert.ok(tray.innerHTML.includes('/api/files/img1/raw'));
  assert.ok(tray.innerHTML.includes('/api/files/vid1/poster'));
  assert.ok(tray.innerHTML.includes('0:18'));
  assert.ok(tray.innerHTML.includes('Gemini 原生视频 + 音频理解'));
  assert.ok(!tray.innerHTML.includes('<1>'));

  // Switching to text-only DeepSeek switches capability hint honestly to warning
  fCtx.selectedProvider = 'deepseek';
  fCtx.renderComposerMediaTray();
  assert.ok(tray.innerHTML.includes('is-warn') && tray.innerHTML.includes('OCR'));

  // Chat bubble user media gallery renders images + inline HTML5 video player
  const appSrc = readFileSync(new URL('../src/ccode/static/app.js', import.meta.url), 'utf8');
  const mStart = appSrc.indexOf('function formatUserMediaHtml(');
  const mEnd = appSrc.indexOf('\nfunction addChatDOM(');
  const mc = vm.createContext({
    esc: s => String(s ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch])),
  });
  vm.runInContext(appSrc.slice(mStart, mEnd), mc);
  const singleImgHtml = mc.formatUserMediaHtml([{ file_id: 'img1', filename: 'ui.png', kind: 'image', url: '/api/files/img1/raw' }]);
  assert.ok(singleImgHtml.includes('user-media-grid is-single') && singleImgHtml.includes('data-lightbox-img="/api/files/img1/raw"'));
  const mixedHtml = mc.formatUserMediaHtml([
    { file_id: 'img1', filename: 'ui.png', kind: 'image', url: '/api/files/img1/raw' },
    { file_id: 'vid1', filename: 'demo.mp4', kind: 'video', url: '/api/files/vid1/raw', poster_url: '/api/files/vid1/poster', duration_s: 18 },
  ]);
  assert.ok(mixedHtml.includes('user-media-grid is-multi') && mixedHtml.includes('<video class="user-media-video"') && mixedHtml.includes('poster="/api/files/vid1/poster"'));
});

test('Markdown auto-wraps bare SVG blocks and renders sanitized data-URI preview', () => {
  const raw = '绘制结果：\n\n<svg width="200" height="150" onload="alert(1)"><script>alert(1)</script><circle cx="50" cy="100" r="15" fill="gray" /></svg>';
  const html = render(raw);
  assert.ok(html.includes('has-svg-preview'));
  assert.ok(html.includes('class="md-svg-img"'));
  assert.ok(html.includes('data:image/svg+xml;charset=utf-8,'));
  assert.ok(!html.includes('alert(1)"'), 'event handler must be stripped from preview data URI');
  const uriMatch = html.match(/src="(data:image\/svg\+xml;charset=utf-8,[^"]+)"/);
  assert.ok(uriMatch);
  const decoded = decodeURIComponent(uriMatch[1].slice('data:image/svg+xml;charset=utf-8,'.length));
  assert.ok(!/<script/i.test(decoded) && !/onload=/i.test(decoded));
  assert.ok(decoded.includes('xmlns="http://www.w3.org/2000/svg"'));
});

test('history rail shows floating preview card on hover/click and closes cleanly on Escape', () => {
  const listeners = new Map();
  const makeNode = (attrs = {}) => {
    const cls = new Set();
    const ev = new Map();
    return {
      ...attrs,
      hidden: Boolean(attrs.hidden),
      textContent: '',
      innerText: attrs.innerText || '',
      dataset: {},
      style: {
        _p: {},
        setProperty(k, v) { this._p[k] = v; },
        removeProperty(k) { delete this._p[k]; },
      },
      classList: {
        add(...xs) { xs.forEach(x => cls.add(x)); },
        remove(...xs) { xs.forEach(x => cls.delete(x)); },
        toggle(x, f) { if (f === undefined) { if (cls.has(x)) cls.delete(x); else cls.add(x); } else if (f) cls.add(x); else cls.delete(x); },
        contains(x) { return cls.has(x); },
      },
      setAttribute() {},
      getBoundingClientRect() { return { top: 200, left: 800, right: 830, bottom: 320, width: 30, height: 120 }; },
      addEventListener(type, fn) { ev.set(type, fn); },
      fire(type, arg = { stopPropagation() {} }) { ev.get(type)?.(arg); },
      scrollTo() {},
    };
  };
  const msg1 = makeNode({ innerText: '读取本机的电脑配置' });
  const msg2 = makeNode({ innerText: '请生成一个 SVG 骑车鹈鹕' });
  const pop = makeNode({ hidden: true });
  const popIcon = makeNode();
  const popMeta = makeNode();
  const popHint = makeNode();
  const popTitle = makeNode();
  const popSum = makeNode();
  pop.querySelector = (s) => ({ '.rail-pop-icon': popIcon, '.rail-pop-meta-text': popMeta, '.rail-pop-hint': popHint, '.rail-pop-title': popTitle, '.rail-pop-summary': popSum }[s] || null);
  const marks = [makeNode(), makeNode()];
  const rail = makeNode();
  let scrolledTo = null;
  const chat = makeNode();
  chat.scrollTop = 0;
  chat.scrollTo = (opts) => { scrolledTo = opts; };
  rail.querySelector = (s) => {
    if (s === '.rail-pop') return pop;
    const m = s.match(/data-rail-index="(\d+)"/);
    return m ? marks[Number(m[1])] : null;
  };
  rail.querySelectorAll = (s) => {
    if (s.includes('card-open')) return marks.filter(m => m.classList.contains('card-open') || m.classList.contains('is-hovered'));
    return marks;
  };
  const messages = { querySelectorAll: () => [msg1, msg2] };
  const doc = {
    addEventListener(type, fn) { listeners.set(type, fn); },
    createElement: () => makeNode(),
  };
  const win = { innerWidth: 1280, innerHeight: 900, addEventListener() {} };
  const ctx = vm.createContext({
    window: win, document: doc, lang: 'zh',
    chatHistory: [
      { type: 'user', text: '读取本机的电脑配置' },
      { type: 'agent', text: 'AMD Ryzen 9 9955HX + RTX 5070' },
      { type: 'user', text: '请生成一个 SVG 骑车鹈鹕' },
      { type: 'agent', text: '<svg width="200"></svg>' },
    ],
    esc: (s) => String(s ?? ''),
    $: (id) => ({ chatRail: rail, chatMessages: messages, chatScroll: chat, rightbar: null }[id] || null),
    setTimeout, clearTimeout,
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/history-rail.js', import.meta.url), 'utf8'), ctx);
  win.CcodeHistoryRail.render();

  // Hover opens floating preview card immediately with turn metadata and summary.
  marks[1].fire('mouseenter');
  assert.equal(pop.hidden, false);
  assert.ok(pop.classList.contains('is-open'));
  assert.equal(popIcon.textContent, '#2');
  assert.ok(popTitle.textContent.includes('SVG'));
  assert.ok(popMeta.textContent.includes('含代码'));

  // Clicking pins card-open and scrolls smoothly to target message.
  marks[0].fire('click');
  assert.ok(marks[0].classList.contains('card-open'));
  assert.equal(popIcon.textContent, '#1');
  assert.ok(scrolledTo && typeof scrolledTo.top === 'number');

  // Escape closes floating preview cleanly.
  listeners.get('keydown')?.({ key: 'Escape' });
  assert.equal(pop.hidden, true);
  assert.ok(!pop.classList.contains('is-open'));
});

test('finished long fenced SVG block without trailing newline exits streaming fast-path and renders preview', () => {
  const mkEl = (tag = 'div') => {
    const el = {
      tagName: tag.toUpperCase(),
      className: '',
      hidden: false,
      textContent: '',
      _html: '',
      dataset: {},
      children: [],
      parentNode: null,
      get lastChild() { return this.children[this.children.length - 1] || null; },
      classList: {
        _s: new Set(),
        add(...xs) { xs.forEach(x => this._s.add(x)); },
        remove(...xs) { xs.forEach(x => this._s.delete(x)); },
        toggle(x, f) { if (f) this._s.add(x); else this._s.delete(x); },
      },
      setAttribute() {},
      addEventListener() {},
      remove() {
        if (this.parentNode) {
          this.parentNode.children = this.parentNode.children.filter(c => c !== this);
          this.parentNode = null;
        }
      },
      append(...nodes) { for (const n of nodes) { if (n && typeof n === 'object') { n.parentNode = this; this.children.push(n); } } },
      appendChild(n) { this.append(n); return n; },
      prepend(n) { if (n && typeof n === 'object') { n.parentNode = this; this.children.unshift(n); } },
      replaceChildren() { this.children = []; this._html = ''; },
      insertAdjacentHTML(_, h) { this._html += h; },
      set innerHTML(v) { this._html = String(v); },
      get innerHTML() { return this._html; },
      querySelector(sel) {
        if (sel === '.harness-pending') return this._pending || (this._pending = mkEl('div'));
        if (sel === '.harness-activity') return this._activity || (this._activity = mkEl('details'));
        if (sel === '.harness-live-foot') return this._liveFoot || (this._liveFoot = mkEl('div'));
        if (sel === '.harness-answer') return this._answer || (this._answer = mkEl('div'));
        if (sel === '.msg-tools') return this._tools || null;
        if (sel === 'summary') return this._sum || (this._sum = mkEl('summary'));
        return null;
      },
      querySelectorAll() { return []; },
    };
    return el;
  };
  const chatMessages = mkEl('div');
  const ctx = vm.createContext({
    Date, Map, Set, Array, Number, String, Boolean, Math,
    window: {}, lang: 'zh', conversationId: 'c-svg', chatHistory: [],
    document: { createElement: mkEl },
    $: (id) => id === 'chatMessages' ? chatMessages : null,
    fmtMsg: render,
    addMessageTools: (el) => { const t = mkEl('div'); el._tools = t; el.append(t); },
    regenIcon: () => '<svg></svg>',
    regenerateLast: () => {},
    t: (k) => k,
    formatTurnDuration: (ms) => Math.round(ms / 1000) + 's',
    chatNearBottom: () => true,
    scrollDown: () => {},
    saveChatHistory: () => {},
    renderChatRail: () => {},
    copyText: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8'), ctx);
  const turn = ctx.startHarness({ mode: 'agent' });
  const paddingLines = Array.from({ length: 40 }, (_, i) => `  <circle cx="${10 + i}" cy="100" r="3" fill="#333"/>`).join('\n');
  const partialSvg = '```svg\n<svg width="400" height="300" xmlns="http://www.w3.org/2000/svg">\n' + paddingLines;
  turn.delta(partialSvg);
  // While streaming an unclosed >1200-char code block, fast-path creates live node.
  assert.ok(turn._liveCodePre && turn._liveCodePre.className.includes('is-streaming-code'));

  const live = turn._liveCodeNode;
  const appended = [];
  live.firstChild = {appendData(value) { appended.push(value); live.textContent += value; }};
  turn.delta('\n</svg>\n``');
  assert.equal(turn._liveCodeNode, live);
  assert.deepEqual(appended, ['\n</svg>\n``']);
  turn.delta('`');
  assert.equal(turn._liveCodeNode, null);
  // On completion with closing ``` and NO trailing newline, full Markdown + SVG preview renders.
  const finalSvg = partialSvg + '\n</svg>\n```';
  turn.answer(finalSvg);
  assert.equal(turn._liveCodePre, null);
  assert.ok(turn.answerEl.innerHTML.includes('has-svg-preview'));
  assert.ok(turn.answerEl.innerHTML.includes('data-copy-code'));
});


test('Think label, Trajectory event classification, and Codex sidebar preview triggers work end-to-end', () => {
  // 1. Markdown code blocks emit Codex right-sidebar preview triggers
  const svgHtml = render('```svg\n<svg width="200" height="120" xmlns="http://www.w3.org/2000/svg"><circle cx="60" cy="60" r="30"/></svg>\n```');
  assert.ok(svgHtml.includes('data-sidebar-code'), 'SVG code block should have sidebar preview button');
  assert.ok(svgHtml.includes('右侧查看'), 'Code block header should include 右侧查看');
  assert.ok(svgHtml.includes('md-svg-open-hint'), 'SVG preview should have clickable sidebar hint');

  // 2. CcodeArtifacts collects fenced SVG, bare SVG without duplication, and respects filename hints
  const artCtx = vm.createContext({ window: {}, document: { readyState: 'loading', addEventListener() {} } });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/artifacts.js', import.meta.url), 'utf8'), artCtx);
  const collect = artCtx.window.CcodeArtifacts.collect;
  const fencedItems = collect([
    { type: 'agent', text: '```svg\n<svg width="100" height="100"><rect width="100" height="100"/></svg>\n```' },
    { type: 'agent', text: '直接输出：<svg width="80" height="80"><circle cx="40" cy="40" r="20"/></svg>' },
    { type: 'agent', text: '```python\n# filename: pelican.py\nprint("ok")\n```' },
  ]);
  const svgItems = fencedItems.filter(i => i.kind === 'svg');
  assert.equal(svgItems.length, 2, 'Should capture both fenced SVG (once) and bare SVG');
  assert.ok(svgItems[0].name.endsWith('.svg'));
  assert.ok(svgItems[1].name.endsWith('.svg'));
  const pyItem = fencedItems.find(i => i.kind === 'python');
  assert.equal(pyItem?.name, 'pelican.py');

  // 3. HarnessTurn uses "Thinking…" / "Think" labels and Trajectory classifies INPUT / THINK / TOOL / ASSISTANT cleanly
  const mkEl = (tag = 'div') => {
    const cls = new Set();
    const el = {
      tagName: tag.toUpperCase(),
      className: '',
      dataset: {},
      hidden: false,
      children: [],
      _html: '',
      textContent: '',
      classList: {
        add(...a) { a.forEach(x => cls.add(x)); el.className = [...cls].join(' '); },
        remove(...a) { a.forEach(x => cls.delete(x)); el.className = [...cls].join(' '); },
        toggle(k, force) { const on = force === undefined ? !cls.has(k) : !!force; on ? cls.add(k) : cls.delete(k); el.className = [...cls].join(' '); return on; },
        contains(k) { return cls.has(k); },
      },
      setAttribute() {},
      addEventListener() {},
      before() {},
      remove() {},
      append(...nodes) { this.children.push(...nodes); },
      appendChild(n) { this.children.push(n); return n; },
      prepend(n) { this.children.unshift(n); },
      replaceChildren() { this.children = []; },
      insertAdjacentHTML(_, h) { this._html += h; },
      set innerHTML(v) { this._html = String(v); },
      get innerHTML() { return this._html; },
      querySelector(sel) {
        if (sel === '.ht-title') return this._htTitle || (this._htTitle = mkEl('span'));
        if (sel === '.ht-preview') return this._htPreview || (this._htPreview = mkEl('span'));
        if (sel === '.ht-meta') return this._htMeta || (this._htMeta = mkEl('span'));
        if (sel === '.ht-body') return this._htBody || (this._htBody = mkEl('div'));
        if (sel === '.harness-pending') return this._pending || (this._pending = mkEl('div'));
        if (sel === '.harness-activity') return this._activity || (this._activity = mkEl('details'));
        if (sel === '.harness-live-foot') return this._liveFoot || (this._liveFoot = mkEl('div'));
        if (sel === '.harness-answer') return this._answer || (this._answer = mkEl('div'));
        if (sel === 'summary') return this._sum || (this._sum = mkEl('summary'));
        return null;
      },
      querySelectorAll() { return []; },
    };
    return el;
  };
  const chatHistory = [
    { type: 'user', text: '查看当前系统配置' },
    {
      type: 'agent',
      text: '你的电脑是 AMD Ryzen 9 9955HX + RTX 5070。',
      activity: {
        duration_ms: 4200,
        steps: [
          { type: 'reasoning', tool: 'reasoning', output: '需要先调用 win_system_info 读取配置' },
          { tool: 'win_system_info', summary: '读取系统配置', output: 'CPU: AMD Ryzen 9 9955HX\nGPU: RTX 5070', status: 'completed', ok: true, duration_ms: 350 },
        ],
      },
    },
  ];
  const chatMessages = mkEl('div');
  const ctx = vm.createContext({
    Date, Map, Set, Array, Number, String, Boolean, Math, JSON,
    window: {}, lang: 'zh', conversationId: 'c-trace', chatHistory,
    document: { readyState: 'loading', createElement: mkEl, addEventListener() {} },
    $: (id) => id === 'chatMessages' ? chatMessages : null,
    fmtMsg: render,
    formatTurnDuration: (ms) => Math.round(ms / 1000) + 's',
    chatNearBottom: () => true,
    scrollDown: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8'), ctx);
  const turn = ctx.startHarness({ mode: 'agent' });
  turn.showReasoning('正在推理步骤…');
  assert.equal(turn._reasoningEl.querySelector('.ht-title').textContent, 'Thinking…');
  assert.equal(turn._reasoningEl.querySelector('.ht-preview').textContent, '正在推理步骤…');
  // Whitespace-only delta must not prematurely settle Thinking
  turn.delta('   ');
  assert.equal(turn._reasoningEl.querySelector('.ht-title').textContent, 'Thinking…');
  // Transitioning into real streamed answer settles Thinking immediately
  turn.delta('最终结论');
  assert.equal(turn._reasoningEl.querySelector('.ht-title').textContent, 'Thinking');
  assert.equal(turn._reasoningEl.querySelector('.ht-preview').hidden, true);
  // Second reasoning round before turn finish re-engages Thinking…
  turn.showReasoning('第二轮校验…', { id: 'r2' });
  assert.equal(turn._reasoningEl.querySelector('.ht-title').textContent, 'Thinking…');
  turn.finish('completed');
  assert.equal(turn._reasoningEl.querySelector('.ht-title').textContent, 'Thinking');

  const events = ctx.window.ccodeBuildTraceEvents();
  assert.equal(events.length, 4);
  assert.deepEqual(Array.from(events, e => [e.badge, e.track, e.category]), [
    ['INPUT', 'input', 'turns'],
    ['THINKING', 'model', 'subcalls'],
    ['TOOL', 'tool', 'calls'],
    ['ASSISTANT', 'model', 'turns'],
  ]);
  assert.equal(events[2].tool, 'win_system_info');
  assert.equal(events[2].turnIndex, 1);
  assert.equal(events[3].durationMs, 4200);
  assert.ok(events[3].thinkingText.includes('win_system_info'), 'Assistant event should attach turn Thinking text for right inspector');
});

test('legacy minimal theme migrates once and density stays independent of brightness', () => {
  const saved = new Map([['cyberfox_theme', 'codex']]);
  const classes = new Set();
  const body = { dataset: {}, classList: { toggle(key, on) { if (on) classes.add(key); else classes.delete(key); } } };
  const media = { matches: false, addEventListener(_, change) { this.change = change; } };
  const window = { matchMedia: () => media };
  const context = vm.createContext({
    window,
    document: { body, querySelectorAll: () => [], addEventListener() {} },
    localStorage: { getItem: key => saved.get(key), setItem: (key, value) => saved.set(key, value) }
  });
  const script = readFileSync(new URL('../src/ccode/static/appearance.js', import.meta.url), 'utf8');
  vm.runInContext(script, context);
  assert.deepEqual(body.dataset, { density: 'compact', theme: 'light' });
  window.ccodeApplyTheme('system');
  media.matches = true;
  media.change();
  assert.ok(classes.has('theme-dark'));
  assert.equal(saved.get('cyberfox_theme'), 'system');
  window.ccodeApplyDensity('standard');
  window.ccodeApplyTheme('light');
  media.change();
  vm.runInContext(script, context);
  assert.deepEqual(body.dataset, { density: 'standard', theme: 'light' });
  assert.ok(!classes.has('theme-dark'));
});

test('CCodeShortcuts provides unified macOS and Windows labels and syncs DOM hints', () => {
  const script = readFileSync(new URL('../src/ccode/static/appearance.js', import.meta.url), 'utf8');
  for (const [clientClass, expectedPalette, expectedSteer, expectedQuit] of [
    ['mac-client', '⌘K', '⌘↩', '⌘Q'],
    ['win-client', 'Ctrl+K', 'Ctrl+Enter', 'Alt+F4'],
  ]) {
    const saved = new Map();
    const body = { dataset: {}, classList: { toggle() {} } };
    const steerEl = { textContent: '' };
    const keyEls = [{ textContent: '' }, { textContent: '' }];
    const palBtn = { title: '', querySelectorAll: () => keyEls };
    const steerBtn = { title: '' };
    const media = { matches: false, addEventListener() {} };
    const windowObj = { matchMedia: () => media };
    const doc = {
      documentElement: { classList: { contains: c => c === clientClass } },
      body,
      querySelector: sel => sel === '#composerSteerText' ? steerEl : sel === '#cpPaletteBtn' ? palBtn : sel === '#composerSteerBtn' ? steerBtn : null,
      querySelectorAll: () => [],
      addEventListener() {},
    };
    const ctx = vm.createContext({
      window: windowObj,
      document: doc,
      localStorage: { getItem: k => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, v) },
    });
    vm.runInContext(script, ctx);
    const sc = windowObj.CCodeShortcuts;
    assert.equal(sc.palette, expectedPalette);
    assert.equal(sc.steer, expectedSteer);
    assert.equal(sc.quit, expectedQuit);
    sc.syncDom(doc);
    assert.ok(steerEl.textContent.includes(expectedSteer));
    assert.ok(palBtn.title.includes(expectedPalette));
    assert.equal(keyEls[0].textContent, clientClass === 'mac-client' ? '⌘' : 'Ctrl');
    assert.equal(keyEls[1].textContent, 'K');
  }
});

test('Code Viewer formats single-line and multi-line @file#L citations and tokens.css covers responsive + reduced motion', () => {
  const cvSrc = readFileSync(new URL('../src/ccode/static/code-viewer.js', import.meta.url), 'utf8');
  const start = cvSrc.indexOf('function formatLineCitation(');
  const end = cvSrc.indexOf('\n    let selAnchorLine');
  assert.ok(start > 0 && end > start);
  const ctx = vm.createContext({});
  vm.runInContext(cvSrc.slice(start, end), ctx);
  assert.equal(ctx.formatLineCitation('src/ccode/web.py', 0, 0), '@src/ccode/web.py');
  assert.equal(ctx.formatLineCitation('src/ccode/web.py', 42, 42), '@src/ccode/web.py#L42');
  assert.equal(ctx.formatLineCitation('src/ccode/web.py', 10, 25), '@src/ccode/web.py#L10-L25');
  assert.equal(ctx.formatLineCitation('src/ccode/web.py', 25, 10), '@src/ccode/web.py#L10-L25');

  const tokensCss = readFileSync(new URL('../src/ccode/static/tokens.css', import.meta.url), 'utf8');
  assert.ok(tokensCss.includes('@media (max-width: 1100px)'));
  assert.ok(tokensCss.includes('@media (prefers-reduced-motion: reduce)'));
  for (const token of ['--canvas: #181818', '--chrome: #202020', '--field: #353434']) assert.ok(tokensCss.includes(token));
  assert.ok(tokensCss.includes('.mp-status-bar'));
  assert.ok(tokensCss.includes('.chat-unread-pill'));
  assert.ok(tokensCss.includes('.file-chip-thumb'));
  assert.ok(tokensCss.includes('.steer-receipt'));
  assert.ok(tokensCss.includes('.fqo-overlay'));

  const indexHtml = readFileSync(new URL('../src/ccode/static/index.html', import.meta.url), 'utf8');
  assert.ok(indexHtml.includes('id="chatUnreadPill"'));
  assert.ok(indexHtml.includes('id="fileChipThumb"'));
  assert.ok(indexHtml.includes('id="srLiveStatus"'));
  assert.ok(cvSrc.includes('window.ccodeOpenFileQuickOpen'));

  const appSrc = readFileSync(new URL('../src/ccode/static/app.js', import.meta.url), 'utf8');
  const rStart = appSrc.indexOf("const CMDK_RECENT_KEY = 'ccode.cmdk_recent';");
  const rEnd = appSrc.indexOf('\nfunction paletteCommands()');
  assert.ok(rStart > 0 && rEnd > rStart);
  const store = new Map();
  const rCtx = vm.createContext({
    localStorage: { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) },
  });
  vm.runInContext(appSrc.slice(rStart, rEnd), rCtx);
  rCtx.rememberRecentCmd('a');
  rCtx.rememberRecentCmd('b');
  rCtx.rememberRecentCmd('c');
  rCtx.rememberRecentCmd('d');
  rCtx.rememberRecentCmd('b');
  assert.deepEqual(Array.from(rCtx.readRecentCmdIds()), ['b', 'd', 'c']);

  // Verify formatUserMessageHtml turns @path#L10-L25 into clickable chip carrying start/end line attributes.
  const fStart = appSrc.indexOf('function formatUserMessageHtml(');
  const fEnd = appSrc.indexOf('\nfunction addChatDOM(');
  assert.ok(fStart > 0 && fEnd > fStart);
  const fCtx = vm.createContext({
    esc: s => String(s ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch])),
  });
  vm.runInContext(appSrc.slice(fStart, fEnd), fCtx);
  const chipHtml = fCtx.formatUserMessageHtml('请检查 @src/ccode/web.py#L10-L25 这里的逻辑');
  assert.ok(chipHtml.includes('data-open-path="src/ccode/web.py"'));
  assert.ok(chipHtml.includes('data-start-line="10"'));
  assert.ok(chipHtml.includes('data-end-line="25"'));
  assert.ok(chipHtml.includes('web.py#L10-L25'));
});

test('history rail hides automatically (is-crowded) when right gutter is too narrow and reappears with clean margin', () => {
  const cls = new Set();
  const rail = {
    style: { _p: {}, setProperty(k, v) { this._p[k] = v; }, removeProperty(k) { delete this._p[k]; } },
    classList: {
      add(x) { cls.add(x); },
      remove(x) { cls.delete(x); },
      toggle(x, f) { if (f) cls.add(x); else cls.delete(x); },
      contains(x) { return cls.has(x); },
    },
    querySelector: () => null,
    querySelectorAll: () => [],
  };
  let chatRect = { top: 80, left: 60, right: 820, bottom: 720, width: 760, height: 640 };
  let msgsRect = { top: 80, left: 80, right: 800, bottom: 720, width: 720, height: 640 }; // gutterRight = 20px < 40px
  const chat = { getBoundingClientRect: () => chatRect };
  const msgs = { getBoundingClientRect: () => msgsRect };
  const win = { innerWidth: 1280, innerHeight: 800 };
  const ctx = vm.createContext({
    window: win,
    document: { addEventListener() {} },
    $: id => ({ chatRail: rail, chatScroll: chat, chatMessages: msgs, rightbar: null }[id] || null),
    setTimeout, clearTimeout,
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/history-rail.js', import.meta.url), 'utf8'), ctx);
  win.CcodeHistoryRail.position();
  assert.equal(cls.has('is-crowded'), true, 'should hide rail when gutter < 40px to prevent overlapping code/SVG cards');

  // Now widen right gutter (e.g. rightbar closed): gutterRight = 140px >= 40px
  chatRect = { top: 80, left: 60, right: 1240, bottom: 720, width: 1180, height: 640 };
  msgsRect = { top: 80, left: 260, right: 1020, bottom: 720, width: 760, height: 640 };
  win.CcodeHistoryRail.position();
  assert.equal(cls.has('is-crowded'), false, 'should show rail cleanly when right gutter has room');
  assert.ok(parseInt(rail.style.right, 10) > 40);
});

test('SVG artifacts with xmlns URL are named *.svg (never www.w3.org) and code block header displays svg', () => {
  const svgCode = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><circle cx="50" cy="50" r="20"/></svg>';
  const mdHtml = render('```xml\n' + svgCode + '\n```');
  assert.ok(mdHtml.includes('<span class="md-code-lang">svg'), 'xml-fenced SVG header should display svg');

  const artSrc = readFileSync(new URL('../src/ccode/static/artifacts.js', import.meta.url), 'utf8');
  const ctx = vm.createContext({
    document: { addEventListener() {}, getElementById: () => null, readyState: 'loading' },
    $: () => null,
    closeRightbar() {},
    globalThis: {},
  });
  ctx.window = ctx;
  ctx.globalThis = ctx;
  vm.runInContext(artSrc, ctx);
  const items = ctx.CcodeArtifacts.collect([{ type: 'agent', text: '```xml\n' + svgCode + '\n```' }]);
  assert.equal(items.length, 1);
  assert.equal(items[0].kind, 'svg');
  assert.match(items[0].name, /^graphic-.*\.svg$/);
  assert.ok(!items[0].name.includes('w3.org'));

  // Regression guard: collapsed sidebar must never keep 240px ghost width on macOS or narrow Windows.
  const winUiCss = readFileSync(new URL('../src/ccode/static/win-ui.css', import.meta.url), 'utf8');
  assert.ok(!/html\.mac-client body \.app \.sidebar\s*\{/.test(winUiCss), 'macOS sidebar width rule must exclude .sidebar-hidden');
  assert.ok(winUiCss.includes('html.mac-client body .app:not(.sidebar-hidden) .sidebar'));
  const tokensCss = readFileSync(new URL('../src/ccode/static/tokens.css', import.meta.url), 'utf8');
  assert.ok(tokensCss.includes('html.mac-client body .app.sidebar-hidden .sidebar'));
});

test('terminal parses every packet but paints once per frame and preserves scrollback', () => {
  const source = readFileSync(new URL('../src/ccode/static/terminal.js', import.meta.url), 'utf8');
  const frames = [];
  const screen = {scrollTop: 50, scrollHeight: 800, clientHeight: 200};
  const stats = {writes: 0, paints: 0, searches: 0};
  const ctx = vm.createContext({
    $: () => screen,
    requestAnimationFrame: cb => frames.push(cb),
    window: {CcodeVtScreen: class {
      write() { stats.writes++; }
      renderTo() { stats.paints++; screen.scrollHeight += 100; }
    }},
    stats,
  });
  vm.runInContext(source.slice(source.indexOf('let termPtyVt ='), source.indexOf('function measurePtyGrid')), ctx);
  vm.runInContext('termPtyRefreshSearch = () => stats.searches++', ctx);
  for (let n = 0; n < 100; n++) ctx.appendPtyOutput(String(n));
  assert.equal(frames.length, 1);
  frames.shift()();
  assert.deepEqual(stats, {writes: 100, paints: 1, searches: 1});
  assert.equal(screen.scrollTop, 50);
  screen.scrollTop = 700;
  ctx.appendPtyOutput('end');
  frames.shift()();
  assert.equal(screen.scrollTop, screen.scrollHeight);
});

test('automatic follow-up leaves the next unsent draft intact', async()=>{
 const c=chatContext();
 vm.runInContext("dispatchMessage=async()=>{};enqueueFollowup('first');$('userInput').value='next draft'",c);
 await vm.runInContext('drainFollowups()',c);
 assert.equal(vm.runInContext("$('userInput').value",c),'next draft');
});

test('failed preflight keeps the queued item editable', async()=>{
 const c=chatContext();
 vm.runInContext("enqueueFollowup('first');var selectedProvider='codex',codexAccountData={blocked:true,limits:[]},codexCheckedAt=Date.now(),codexLimitNotice=()=>''",c);
 await vm.runInContext('drainFollowups()',c);
 assert.equal(vm.runInContext('pendingMessages[0].text',c),'first');
 assert.equal(vm.runInContext('pendingMessages[0].sending',c),false);
});

test('queued follow-up cannot silently move to a different attachment', async()=>{
 const c=chatContext();
 vm.runInContext("var seen=[];dispatchMessage=async msg=>seen.push(msg);enqueueFollowup('check');selectedFileId='another';uploadedFiles={another:{}};fileKind=()=> 'doc'",c);
 await vm.runInContext('drainFollowups()',c);
 assert.equal(vm.runInContext('seen.length',c),0);
 assert.equal(vm.runInContext('pendingMessages.length',c),1);
});

test('retry preserves a new unsent composer draft',async()=>{
 const c=chatContext();
 vm.runInContext("dispatchMessage=async()=>{}; $('userInput').value='unsent'",c);
 await vm.runInContext("submitMessage('retry',{preserveDraft:true})",c);
 assert.equal(vm.runInContext("$('userInput').value",c),'unsent');
});

test('changing file while account loads cancels delayed send without clearing draft',async()=>{
 const c=chatContext();
 vm.runInContext(`
   var resolveReady,boot={ready:new Promise(resolve=>resolveReady=resolve),promise:new Promise(()=>{})};
   var selectedProvider='codex',modelLoadVersion=1,bootstraps=new Map([['codex',boot]]);
   var codexText=zh=>zh,delivered=false;
   getModel=()=>'';
   dispatchMessage=async()=>{delivered=true};
   var waiting=submitMessage('草稿');
   selectedFileId='another';
   resolveReady();
 `,c);
 await c.waiting;
 assert.equal(c.delivered,false);
 assert.equal(c.$().value,'草稿');
 assert.equal(c.boot.waitingForSend,false);
});

test('inline permission consent card supports Enter/Esc, ignores inputs, transforms into receipt, and aborts cleanly', async () => {
  const keyListeners = new Set();
  const makeEl = (tag = 'div') => {
    const cls = new Set();
    const el = {
      tagName: tag.toUpperCase(),
      className: '',
      textContent: '',
      _html: '',
      style: {},
      children: [],
      parentNode: null,
      attributes: {},
      classList: {
        add(...xs) { xs.forEach(x => cls.add(x)); el.className = [...cls].join(' '); },
        remove(...xs) { xs.forEach(x => cls.delete(x)); el.className = [...cls].join(' '); },
        toggle(x, on) { if (on) cls.add(x); else cls.delete(x); el.className = [...cls].join(' '); },
        contains(x) { return cls.has(x); },
      },
      set innerHTML(v) { this._html = String(v); },
      get innerHTML() { return this._html; },
      setAttribute(k, v) { this.attributes[k] = String(v); },
      removeAttribute(k) { delete this.attributes[k]; },
      append(...nodes) { for (const n of nodes) { if (n && typeof n === 'object') { n.parentNode = this; this.children.push(n); } } },
      replaceChildren(...nodes) { this.children = []; this.append(...nodes); },
      remove() {
        if (this.parentNode) {
          this.parentNode.children = this.parentNode.children.filter(c => c !== this);
          this.parentNode = null;
        }
      },
      scrollIntoView() {},
      focus() {},
    };
    return el;
  };
  const doc = {
    createElement: makeEl,
    addEventListener(type, fn) { if (type === 'keydown') keyListeners.add(fn); },
    removeEventListener(type, fn) { if (type === 'keydown') keyListeners.delete(fn); },
  };
  const fireKey = (ev) => { for (const fn of [...keyListeners]) fn(ev); };
  const host = makeEl('div');
  const ctx = vm.createContext({
    console, queueMicrotask, setTimeout, clearTimeout, setInterval, clearInterval,
    document: doc,
    conversationId: 'c-perm', selectedProvider: 'codex', selectedFileId: null, lang: 'zh',
    uploadPumping: false, activeRunId: null, termInputBusy: false, termApprovalsBusy: new Set(),
    lastUserMsg: '', CCodeIntent: { classifyMessage: () => ({ action: 'chat', useTools: false }) },
    $: (id) => id === 'chatMessages' ? host : { value: '', focus() {} },
    autosizeComposer() {}, hideSlashMenu() {}, saveChatHistory() {}, updateComposerStatus() {},
    beginTurn() {}, endTurn() {}, toast() {}, addChat() {}, runSlashText() { return false; },
    openSettings() {}, t: s => s,
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/chat.js', import.meta.url), 'utf8'), ctx);
  vm.runInContext('getModel=()=>"gpt-5.4";', ctx);

  // 1. Read permission card: Enter inside textarea is ignored; Enter outside approves & turns into 1-line receipt.
  const p1 = ctx.confirmLocalApp('', { label: '桌面文件', localOnly: false, provider: 'codex', model: 'gpt-5.4' }, null, host);
  assert.equal(host.children.length, 1);
  const card1 = host.children[0];
  assert.equal(card1.className, 'chat-consent');
  assert.equal(card1.children[1].className, 'cc-meta-grid');
  assert.equal(card1.children[1].children.length, 3); // Target, Scope, Share with
  assert.equal(keyListeners.size, 1);

  fireKey({ key: 'Enter', target: { tagName: 'TEXTAREA' }, preventDefault() {}, stopPropagation() {} });
  assert.equal(keyListeners.size, 1, 'Enter inside textarea must not resolve permission card');

  fireKey({ key: 'Enter', target: { tagName: 'BODY' }, preventDefault() {}, stopPropagation() {} });
  assert.equal(await p1, true);
  assert.equal(keyListeners.size, 0, 'Global key listener must be removed after decision');
  assert.ok(card1.className.includes('is-resolved') && card1.className.includes('is-allowed'));
  assert.equal(card1.children[0].className, 'cc-receipt');
  assert.ok(card1.children[0].children[1].textContent.includes('桌面文件'));

  // 2. Local app launch: Escape denies and turns into denied receipt.
  const p2 = ctx.confirmLocalApp('计算器', null, null, host);
  const card2 = host.children[1];
  fireKey({ key: 'Escape', target: { tagName: 'DIV' }, preventDefault() {}, stopPropagation() {} });
  assert.equal(await p2, false);
  assert.ok(card2.className.includes('is-resolved') && card2.className.includes('is-denied'));
  assert.ok(card2.children[0].children[1].textContent.includes('计算器'));

  // 3. AbortSignal removes card cleanly and cleans up listeners.
  const ac = new AbortController();
  const p3 = ctx.confirmLocalApp('', { label: '系统配置', localOnly: true }, ac.signal, host);
  assert.equal(host.children.length, 3);
  ac.abort();
  assert.equal(await p3, false);
  assert.equal(host.children.length, 2);
  assert.equal(keyListeners.size, 0);

  // 4. Shift+Enter remembers grant for current session (returnDetail) and shows Revoke button.
  const p4 = ctx.confirmLocalApp(
    '',
    { label: '文档', localOnly: false, provider: 'codex', model: 'gpt-5.4', grantKey: 'share:Documents::codex' },
    null,
    host,
    { returnDetail: true },
  );
  const card4 = host.children[2];
  fireKey({ key: 'Enter', shiftKey: true, target: { tagName: 'BODY' }, preventDefault() {}, stopPropagation() {} });
  assert.deepEqual({ ...(await p4) }, { allow: true, remember: true });
  assert.ok(card4.className.includes('is-remembered'));
  assert.equal(card4.children[0].children[2].className, 'cc-revoke-btn');

  // 5. Unified styling rules exist in tokens.css for Codex permission dock, .chat-consent, .hs-approval, and .wcc-perm-bar.
  const tokensCss = readFileSync(new URL('../src/ccode/static/tokens.css', import.meta.url), 'utf8');
  for (const sel of ['.cc-dock-card', '.cc-pill-deny', '.cc-pill-split', '.cc-split-menu', '.thread-approval-pill', '.chat-consent', '.chat-consent.is-resolved', '.cc-btn-session', '.cc-revoke-btn', '.wcc-perm-bar', 'body .app .hs-approval', 'body .app .hs-approval.is-resolved']) {
    assert.ok(tokensCss.includes(sel), `tokens.css should style ${sel}`);
  }
});

test('Codex-style bottom composer approval dock mounts at #composerApprovalDock, toggles has-approval, and restores composer', async () => {
  const keyListeners = new Set();
  const makeEl = (tag = 'div') => {
    const cls = new Set();
    const el = {
      tagName: tag.toUpperCase(),
      className: '',
      textContent: '',
      _html: '',
      hidden: false,
      style: {},
      children: [],
      parentNode: null,
      attributes: {},
      classList: {
        add(...xs) { xs.forEach(x => cls.add(x)); el.className = [...cls].join(' '); },
        remove(...xs) { xs.forEach(x => cls.delete(x)); el.className = [...cls].join(' '); },
        toggle(x, on) { if (on) cls.add(x); else cls.delete(x); el.className = [...cls].join(' '); },
        contains(x) { return cls.has(x); },
      },
      set innerHTML(v) { this._html = String(v); },
      get innerHTML() { return this._html; },
      setAttribute(k, v) { this.attributes[k] = String(v); },
      removeAttribute(k) { delete this.attributes[k]; },
      append(...nodes) { for (const n of nodes) { if (n && typeof n === 'object') { n.parentNode = this; this.children.push(n); } } },
      appendChild(n) { this.append(n); return n; },
      replaceChildren(...nodes) { this.children = []; this.append(...nodes); },
      remove() {
        if (this.parentNode) {
          this.parentNode.children = this.parentNode.children.filter(c => c !== this);
          this.parentNode = null;
        }
      },
      contains() { return false; },
      focus() {},
    };
    return el;
  };
  const dock = makeEl('div');
  dock.hidden = true;
  const inputArea = makeEl('div');
  const host = makeEl('div');
  const doc = {
    createElement: makeEl,
    createTextNode: (t) => ({ nodeType: 3, textContent: String(t) }),
    getElementById: (id) => ({ composerApprovalDock: dock, inputArea }[id] || null),
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener(type, fn) { if (type === 'keydown') keyListeners.add(fn); },
    removeEventListener(type, fn) { if (type === 'keydown') keyListeners.delete(fn); },
  };
  const ctx = vm.createContext({
    console, queueMicrotask, setTimeout, clearTimeout, setInterval, clearInterval,
    document: doc,
    conversationId: 'c-dock', selectedProvider: 'codex', selectedFileId: null, lang: 'zh',
    uploadPumping: false, activeRunId: null, termInputBusy: false, termApprovalsBusy: new Set(),
    lastUserMsg: '', CCodeIntent: { classifyMessage: () => ({ action: 'chat', useTools: false }) },
    $: (id) => id === 'chatMessages' ? host : { value: '', focus() {} },
    autosizeComposer() {}, hideSlashMenu() {}, saveChatHistory() {}, updateComposerStatus() {},
    beginTurn() {}, endTurn() {}, toast() {}, addChat() {}, runSlashText() { return false; },
    openSettings() {}, t: s => s,
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/chat.js', import.meta.url), 'utf8'), ctx);
  vm.runInContext('getModel=()=>"gpt-5.4";', ctx);

  const pending = ctx.confirmLocalApp(
    '',
    { label: 'MetaTrace', localOnly: false, provider: 'codex', model: 'gpt-5.4', grantKey: 'share:project:MetaTrace:codex' },
    null,
    host,
    { returnDetail: true },
  );
  assert.equal(dock.hidden, false, 'Dock should become visible');
  assert.equal(inputArea.classList.contains('has-approval'), true, 'Input area should hide composer while approval dock is open');
  assert.equal(dock.children[0].className, 'cc-dock-card');
  assert.equal(host.children.length, 0, 'Pending prompt should not clutter chat message stream');

  // Press Shift+Enter to allow & remember for this session
  for (const fn of [...keyListeners]) fn({ key: 'Enter', shiftKey: true, target: { tagName: 'BODY' }, preventDefault() {}, stopPropagation() {} });
  assert.deepEqual({ ...(await pending) }, { allow: true, remember: true, scope: 'item' });
  assert.equal(dock.hidden, true, 'Dock should close immediately after decision');
  assert.equal(inputArea.classList.contains('has-approval'), false, 'Composer should be restored');
  assert.equal(host.children.length, 0, 'Approved dock decision must not clutter chat stream with redundant gray receipt boxes');
});

test('transient activity heartbeats stay inside pending/live-foot without duplicating Activity blocks and non-shell steps omit $ prefix', () => {
  const mkEl = (tag = 'div') => {
    const cls = new Set();
    const el = {
      tagName: tag.toUpperCase(), className: '', textContent: '', innerHTML: '', hidden: false, open: false,
      dataset: {}, children: [], style: {},
      classList: {
        add(...xs) { xs.forEach(x => cls.add(x)); },
        remove(...xs) { xs.forEach(x => cls.delete(x)); },
        toggle(x, f) { const on = f === undefined ? !cls.has(x) : Boolean(f); if (on) cls.add(x); else cls.delete(x); return on; },
        contains(x) { return cls.has(x); },
      },
      setAttribute() {}, addEventListener() {}, remove() {}, insertAdjacentHTML() {},
      append(...xs) { this.children.push(...xs); },
      appendChild(x) { this.children.push(x); return x; },
      prepend(x) { this.children.unshift(x); },
      before() {},
      querySelector(sel) {
        if (sel === '.harness-pending') return this._pending || (this._pending = mkEl('div'));
        if (sel === '.hp-shimmer') return this._shimmer || (this._shimmer = mkEl('span'));
        if (sel === '.harness-activity') return this._act || (this._act = mkEl('details'));
        if (sel === '.harness-live-foot') return this._liveFoot || (this._liveFoot = mkEl('div'));
        if (sel === '.hlf-text') return this._hlfText || (this._hlfText = mkEl('span'));
        if (sel === '.harness-answer') return this._ans || (this._ans = mkEl('div'));
        if (sel === '.harness-steps') return this._steps || (this._steps = mkEl('ol'));
        if (sel === '.ha-label') return this._haLabel || (this._haLabel = mkEl('span'));
        if (sel === '.ha-meta') return this._haMeta || (this._haMeta = mkEl('span'));
        if (sel === '.ha-duration') return this._haDur || (this._haDur = mkEl('span'));
        if (sel === '.hs-icon') return this._hsIcon || (this._hsIcon = mkEl('span'));
        if (sel === '.hs-title') return this._hsTitle || (this._hsTitle = mkEl('span'));
        if (sel === '.hs-status') return this._hsStatus || (this._hsStatus = mkEl('span'));
        if (sel === '.hs-reason') return this._hsReason || (this._hsReason = mkEl('p'));
        if (sel === '.hs-output') return this._hsOutput || (this._hsOutput = mkEl('div'));
        if (sel === '.hs-command') return this.children.find(c => c.className === 'hs-command') || null;
        if (sel === 'pre') return this._pre || (this._pre = mkEl('pre'));
        if (sel === '.hs-approval') return this._hsAppr || (this._hsAppr = mkEl('div'));
        if (sel === 'details') return this._det || (this._det = mkEl('details'));
        if (sel === 'summary') return this._sum || (this._sum = mkEl('summary'));
        return null;
      },
      querySelectorAll: () => [],
    };
    return el;
  };
  const chatMessages = mkEl('div');
  const ctx = vm.createContext({
    console, setTimeout, clearTimeout, setInterval: () => 1, clearInterval() {},
    document: { createElement: tag => mkEl(tag), hidden: false },
    window: {}, $: id => id === 'chatMessages' ? chatMessages : null,
    conversationId: 'c-act', lang: 'en', scrollDown() {}, chatNearBottom: () => true,
    renderMd: s => s, fmtMsg: s => s, enhanceCodeBlocks() {}, formatTurnDuration: ms => `${Math.round(ms / 1000)}s`,
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8'), ctx);
  const turn = vm.runInContext('new HarnessTurn({ mode: "agent" })', ctx);

  // 1. Transient activity heartbeat before steps updates pending shimmer, never spawns a second Activity thinking box
  turn.step({ type: 'reasoning', id: 'activity', output: 'Antigravity 已启动，正在处理本轮消息。', replace: true });
  assert.equal(turn._reasoningEl, null, 'activity heartbeat must not spawn a duplicate harness-thinking details block');
  assert.equal(turn.pending.querySelector('.hp-shimmer').textContent, 'Antigravity connected, processing…');

  // 2. Non-shell project_file_read step omits "$ " prefix while terminal_run keeps "$ "
  turn.step({ type: 'tool_result', call_id: 'r1', tool: 'project_file_read', summary: '需求.md', command: 'read_project_file 需求.md', ok: true, duration_ms: 4, output: '# 需求' });
  const fileRow = turn.rows.get('r1');
  const fileCmd = fileRow.querySelector('.hs-output').querySelector('.hs-command');
  assert.equal(fileCmd.textContent, '需求.md · 4 ms');
  assert.equal(fileCmd.classList.contains('is-meta'), true);

  turn.step({ type: 'tool_result', call_id: 'c1', tool: 'terminal_run', summary: 'pytest -q', command: 'pytest -q', ok: true, output: 'ok' });
  const termRow = turn.rows.get('c1');
  const termCmd = termRow.querySelector('.hs-output').querySelector('.hs-command');
  assert.equal(termCmd.textContent, '$ pytest -q');
  assert.equal(termCmd.classList.contains('is-meta'), false);

  // 3. Transient activity heartbeat after steps shows inside liveFoot and clears on first text delta
  turn.step({ type: 'reasoning', id: 'activity', output: '已读取结果，正在等待模型分析…', replace: true });
  assert.equal(turn._reasoningEl, null);
  assert.equal(turn.liveFoot.hidden, false);
  turn.delta('Here is the summary.');
  assert.equal(turn.liveFoot.hidden, true);
  turn.finish('completed');
});

test('Code Viewer highlights Markdown, XML, Java, JSON, Shell cleanly and file tree badges classify common project types', () => {
  const ctx = vm.createContext({ console, document: undefined, window: {} });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8'), ctx);
  const hl = (line, ext) => ctx.highlightCodeLine(line, ext);

  // Markdown headings must highlight as tok-heading (never gray tok-comment!)
  const mdHead = hl('## 2. 技术方案', 'md');
  assert.ok(mdHead.includes('class="tok-heading"'), mdHead);
  assert.ok(!mdHead.includes('tok-comment'), mdHead);

  const mdInline = hl('1. **导入** `pom.xml` | 详情', 'md');
  assert.ok(mdInline.includes('class="tok-bold"'), mdInline);
  assert.ok(mdInline.includes('class="tok-code"'), mdInline);
  assert.ok(mdInline.includes('class="tok-punct"'), mdInline);

  // XML / FXML tags + attributes + strings
  const xmlLine = hl('<dependency scope="test">', 'xml');
  assert.ok(xmlLine.includes('class="tok-tag">&lt;dependency</span>'), xmlLine);
  assert.ok(xmlLine.includes('class="tok-attr">scope</span>'), xmlLine);
  assert.ok(xmlLine.includes('class="tok-str">&quot;test&quot;</span>'), xmlLine);

  // Java annotations, keywords, types, methods
  const javaAnno = hl('@Override public String formatValue(int count) {', 'java');
  assert.ok(javaAnno.includes('class="tok-meta">@Override</span>'), javaAnno);
  assert.ok(javaAnno.includes('class="tok-kw">public</span>'), javaAnno);
  assert.ok(javaAnno.includes('class="tok-type">String</span>'), javaAnno);
  assert.ok(javaAnno.includes('class="tok-fn">formatValue</span>'), javaAnno);

  // JSON distinguishes keys (tok-attr) from string values (tok-str)
  const jsonLine = hl('  "name": "MetaTrace", "count": 42', 'json');
  assert.ok(jsonLine.includes('class="tok-attr">&quot;name&quot;</span>'), jsonLine);
  assert.ok(jsonLine.includes('class="tok-str">&quot;MetaTrace&quot;</span>'), jsonLine);
  assert.ok(jsonLine.includes('class="tok-num">42</span>'), jsonLine);

  // Shell (.command) shebang + variables + keywords
  assert.ok(hl('#!/bin/bash', 'command').includes('class="tok-meta"'));
  const shLine = hl('export JAVA_HOME="$HOME/jdk"', 'command');
  assert.ok(shLine.includes('class="tok-kw">export</span>'), shLine);
  assert.ok(shLine.includes('class="tok-str"'), shLine);

  // File tree badges cover Java, Shell .command, Git, Images, XML, Markdown, JSON
  assert.ok(ctx.changeFileIcon('App.java').includes('ext-java'));
  assert.ok(ctx.changeFileIcon('启动净迹.command').includes('ext-sh'));
  assert.ok(ctx.changeFileIcon('.gitignore').includes('ext-git'));
  assert.ok(ctx.changeFileIcon('home.png').includes('ext-img'));
  assert.ok(ctx.changeFileIcon('pom.xml').includes('ext-html'));
  assert.ok(ctx.changeFileIcon('需求.md').includes('ext-md'));
  assert.ok(ctx.changeFileIcon('package.json').includes('ext-json'));
});

test('Beta release UI: Groq removed, active tree border artifact removed, 10 open-source code themes, quiet first-token, and Quotio dashboard helpers', () => {
  const indexHtml = readFileSync(new URL('../src/ccode/static/index.html', import.meta.url), 'utf8');
  const cvSrc = readFileSync(new URL('../src/ccode/static/code-viewer.js', import.meta.url), 'utf8');
  const tokensCss = readFileSync(new URL('../src/ccode/static/tokens.css', import.meta.url), 'utf8');
  const appSrc = readFileSync(new URL('../src/ccode/static/appearance.js', import.meta.url), 'utf8');
  const chatSrc = readFileSync(new URL('../src/ccode/static/chat.js', import.meta.url), 'utf8');

  // 1. Groq and standalone OpenAI removed from provider UI (Codex covers OpenAI)
  assert.ok(!indexHtml.includes('value="groq"'), 'Groq option must be removed from settings providerSelect');
  assert.ok(!cvSrc.includes("id: 'groq'"), 'Groq must be removed from composer modelPop PROVIDERS');
  assert.ok(!indexHtml.includes('value="openai"'), 'Standalone OpenAI option must be removed from settings providerSelect');
  assert.ok(!cvSrc.includes("id: 'openai'"), 'Standalone OpenAI must be removed from composer modelPop PROVIDERS');
  assert.ok(indexHtml.includes('id="accountProxyGroup"'), 'Dedicated account proxy controls must exist in settings');
  assert.ok(indexHtml.includes('id="accountProxySyncBtn"'), 'Account proxy sync button must exist in settings');
  assert.ok(indexHtml.includes('id="cloudFetchModelsBtn"'), 'Custom/cloud fetch models button must exist in settings');
  assert.ok(indexHtml.includes('id="cloudModelSelect"'), 'Custom/cloud fetched model selector must exist in settings');

  // 2. Curved blue left accent on active file tree node removed
  assert.ok(!tokensCss.includes('inset 2px 0 0 var(--win-accent)'), 'Curved left blue border artifact must be removed from .cvt-node.is-active');

  // 3. Settings has Quotio usage section and 10 open-source code themes
  assert.ok(indexHtml.includes('data-settings-section="usage"'));
  assert.ok(indexHtml.includes('id="usageDashboardRoot"'));
  assert.ok(indexHtml.includes('id="codeThemeGrid"'));
  for (const th of ['github-light', 'github-dark', 'tokyo-night', 'one-dark-pro', 'catppuccin-latte', 'catppuccin-mocha', 'nord', 'dracula', 'solarized-light']) {
    assert.ok(tokensCss.includes(`data-code-theme="${th}"`), `Missing CSS theme ${th}`);
    assert.ok(appSrc.includes(`'${th}'`), `Missing theme registration ${th}`);
  }

  // 4. Waiting ticker no longer flashes "Waiting for first token" / "等待首字" on every turn
  assert.ok(!chatSrc.includes("waiting:'等待首字'"));
  assert.ok(!chatSrc.includes("waiting:'Waiting for first token'"));

  // 5. Quotio dashboard formatters work cleanly
  const qCtx = vm.createContext({
    document: { getElementById: () => null },
    window: {},
    lang: 'zh',
  });
  qCtx.window = qCtx;
  vm.runInContext(readFileSync(new URL('../src/ccode/static/usage-dashboard.js', import.meta.url), 'utf8'), qCtx);
  const h = qCtx.ccodeUsageDashboardHelpers;
  assert.equal(h.fmtTokens(2200000000), '2.2B');
  assert.equal(h.fmtTokens(385400000), '385.4M');
  assert.equal(h.fmtTokens(12400), '12.4K');
  assert.equal(h.fmtDuration(44 * 60000 + 33000), '44m 33s');
  assert.equal(h.sliceDaily(Array.from({ length: 365 }, (_, i) => ({ date: `2026-01-${i}`, tokens: i })), '7d').length, 7);
});

test('Markdown files render rich preview by default with heading anchors, local images/links, and Preview/Source switcher', () => {
  const mdCtx = vm.createContext({});
  vm.runInContext(readFileSync(new URL('../src/ccode/static/markdown.js', import.meta.url), 'utf8'), mdCtx);
  const md = mdCtx.CCodeMarkdown;

  const sample = '# 快速开始\n\n参见 [中文说明](README.zh-CN.md) 或 [跳转](#快速开始)。\n\n![演示截图](docs/demo.png)\n\n| 项目 | 状态 |\n| --- | --- |\n| 预览 | 正常 |\n';

  // Default chat mode keeps strict security (no arbitrary external/relative images or local link attributes)
  const chatHtml = md.render(sample);
  assert.ok(chatHtml.includes('<h1>快速开始</h1>'));
  assert.ok(!chatHtml.includes('data-md-local-link'));
  assert.ok(!chatHtml.includes('<img '));

  // Local document preview options enable heading anchors, safe relative images, and relative file links
  const docHtml = md.render(sample, {
    headingIds: true,
    resolveImage: (u) => `/api/file-raw?path=${encodeURIComponent(u)}`,
    resolveLink: (u) => u.startsWith('#') ? { anchor: md.slugifyHeading(u.slice(1)) } : { local: u },
  });
  assert.ok(docHtml.includes('data-md-heading="快速开始"'));
  assert.ok(docHtml.includes('data-md-local-link="README.zh-CN.md"'));
  assert.ok(docHtml.includes('data-md-anchor="快速开始"'));
  assert.ok(docHtml.includes('src="/api/file-raw?path=docs%2Fdemo.png"'));
  assert.ok(docHtml.includes('<table>'));

  // Code viewer, files, and artifacts expose Preview/Source switcher & uploaded .md preview
  const cvSrc = readFileSync(new URL('../src/ccode/static/code-viewer.js', import.meta.url), 'utf8');
  const filesSrc = readFileSync(new URL('../src/ccode/static/files.js', import.meta.url), 'utf8');
  const artSrc = readFileSync(new URL('../src/ccode/static/artifacts.js', import.meta.url), 'utf8');
  assert.ok(cvSrc.includes('id="cvMdModeGroup"'));
  assert.ok(cvSrc.includes('id="cvMdPreviewBtn"'));
  assert.ok(cvSrc.includes('id="cvMdSourceBtn"'));
  assert.ok(cvSrc.includes("defaultMdMode = (extLow === 'md'"));
  assert.ok(cvSrc.includes('window.ccodeOpenMarkdownAttachment = openMarkdownAttachment'));
  assert.ok(filesSrc.includes('ccodeOpenMarkdownAttachment'));
  assert.ok(artSrc.includes('ap-md-expand-btn'));
});

test('native desktop drag-drop upload renders image thumbnail inside composer tray across custom and text-only models', () => {
  const tray = { hidden: true, innerHTML: '', dataset: {}, addEventListener() {} };
  const fileChip = { style: { display: 'inline-flex' } };
  const fileList = { children: [], appendChild(el) { this.children.push(el); } };
  const userInput = { focused: false, focus() { this.focused = true; } };
  const toasts = [];
  const uploadedFiles = {};
  const els = { composerMediaTray: tray, fileChip, fileList, userInput };
  const c = vm.createContext({
    console, Date, Promise,
    lang: 'zh',
    selectedProvider: 'custom',
    selectedFileId: null,
    conversationId: 'cid-native-drop',
    uploadedFiles,
    document: {
      createElement() { return { className: '', id: '', dataset: {}, innerHTML: '', classList: { add() {}, remove() {} }, addEventListener() {} }; },
      getElementById: id => els[id] || null,
      addEventListener() {},
    },
    $: id => els[id] || null,
    getModel: () => 'glm5.3',
    esc: s => String(s ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch])),
    fmtRunTime: () => '09:15',
    ensureConversationId: () => 'cid-native-drop',
    updateRightbarCounts() {},
    persistThreadSnapshot() {},
    appendRunLog() {},
    updateComposerStatus() {},
    toast: (msg, kind) => toasts.push({ msg, kind }),
    t: k => k,
  });
  c.window = c;
  vm.runInContext(readFileSync(new URL('../src/ccode/static/files.js', import.meta.url), 'utf8'), c);

  const payload = JSON.stringify({
    file_id: 'img-drop-1480',
    filename: 'IMG_1480.JPG',
    size: 4512000,
    file_type: 'JPEG image data',
    media_kind: 'image',
    width: 1920,
    height: 1080,
    uploaded_at: '2026-12-17T09:15:26',
  });
  const ok = c.ccodeHandleUploadedFile(payload, { source: 'native_drop' });
  assert.equal(ok, true);
  assert.equal(tray.hidden, false);
  assert.ok(tray.innerHTML.includes('/api/files/img-drop-1480/raw'));
  assert.ok(tray.innerHTML.includes('IMG_1480.JPG'));
  assert.ok(tray.innerHTML.includes('API Key 视觉直传'));
  assert.equal(fileChip.style.display, 'none');
  assert.equal(userInput.focused, true);
  assert.equal(c.ccodeGetComposerMediaItems().length, 1);
  assert.ok(toasts.some(x => x.kind === 'ok' && x.msg.includes('IMG_1480.JPG') && x.msg.includes('输入框')));

  // Switching to a text-only model keeps the thumbnail visible in composer and updates capability badge
  c.selectedProvider = 'deepseek';
  c.ccodeRenderComposerMediaTray();
  assert.equal(tray.hidden, false);
  assert.ok(tray.innerHTML.includes('IMG_1480.JPG'));
  assert.ok(tray.innerHTML.includes('纯文本模型'));
});

test('attaching an image enables Send immediately with zero text and sends clean media-only user bubble', async () => {
  const sendBtn = { disabled: true, dataset: {}, title: '', innerHTML: '', firstElementChild: null, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k] || ''; } };
  const userInput = { value: '', placeholder: '向 ccode 发送消息...', dataset: {}, focus() {} };
  const tray = { hidden: true, innerHTML: '', dataset: {}, addEventListener() {} };
  const fileChip = { style: { display: 'none' } };
  const fileList = { children: [], appendChild(el) { this.children.push(el); } };
  const composerStatus = { hidden: true, textContent: '', title: '', classList: { add() {}, remove() {}, toggle() {} } };
  const els = { sendBtn, userInput, composerMediaTray: tray, fileChip, fileList, composerStatus, modelCustom: { value: 'glm5.3' } };
  const addedChats = [];
  const llmCalls = [];
  const c = vm.createContext({
    console, Date, Promise, queueMicrotask, crypto: globalThis.crypto,
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    lang: 'zh',
    selectedProvider: 'custom',
    selectedModel: 'glm5.3',
    selectedFileId: null,
    conversationId: 'cid-zero-text',
    chatRequestActive: false,
    activeRunId: null,
    lastUserMsg: '',
    termInputBusy: false,
    termApprovalsBusy: new Set(),
    uploadedFiles: {},
    document: {
      createElement() { return { className: '', id: '', dataset: {}, innerHTML: '', classList: { add() {}, remove() {} }, addEventListener() {} }; },
      getElementById: id => els[id] || null,
      addEventListener() {},
    },
    $: id => els[id] || null,
    getModel: () => 'glm5.3',
    esc: s => String(s ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch])),
    fmtRunTime: () => '09:47',
    ensureConversationId: () => 'cid-zero-text',
    updateRightbarCounts() {},
    persistThreadSnapshot() {},
    appendRunLog() {},
    autosizeComposer() {},
    hideSlashMenu() {},
    saveChatHistory() {},
    beginTurn() {},
    endTurn() {},
    toast() {},
    openSettings() {},
    runSlashText() { return false; },
    t: k => k,
    CCodeIntent: { classifyMessage: () => ({ action: 'chat', useTools: false }) },
    addChat: (type, text, id, extra) => addedChats.push({ type, text, extra }),
  });
  c.window = c;
  c.globalThis = c;
  // Pull real updateComposerStatus from app.js by slicing its function body
  const appSrc = readFileSync(new URL('../src/ccode/static/app.js', import.meta.url), 'utf8');
  const startIdx = appSrc.indexOf('function updateComposerStatus(');
  const endIdx = appSrc.indexOf('\nfunction ', startIdx + 10);
  vm.runInContext(appSrc.slice(startIdx, endIdx), c);
  vm.runInContext(readFileSync(new URL('../src/ccode/static/files.js', import.meta.url), 'utf8'), c);
  vm.runInContext(readFileSync(new URL('../src/ccode/static/chat.js', import.meta.url), 'utf8'), c);
  c.sendToLLM = async (msg, model, useTools, opts) => { llmCalls.push({ msg, model, useTools, opts }); };

  // Initially empty composer -> send button disabled
  c.updateComposerStatus();
  assert.equal(sendBtn.disabled, true);

  // Drop image with NO text typed -> send button immediately enabled & placeholder updated!
  c.ccodeHandleUploadedFile({
    file_id: 'img-zero-1',
    filename: 'IMG_1480.JPG',
    size: 120000,
    file_type: 'JPEG image data',
    media_kind: 'image',
  }, { source: 'native_drop' });
  assert.equal(sendBtn.disabled, false);
  assert.ok(userInput.placeholder.includes('直接按 Enter 发送图片'));

  // Clicking send / pressing Enter with zero text sends cleanly with empty display bubble + valid LLM prompt!
  await c.sendMessage();
  assert.equal(addedChats.length, 1);
  assert.equal(addedChats[0].type, 'user');
  assert.equal(addedChats[0].text, '');
  assert.equal(addedChats[0].extra.media.length, 1);
  assert.equal(addedChats[0].extra.media[0].file_id, 'img-zero-1');
  assert.equal(llmCalls.length, 1);
  assert.ok(llmCalls[0].msg.includes('图片'));
  assert.deepEqual(Array.from(llmCalls[0].opts.mediaIds), ['img-zero-1']);
  // After sending, tray clears, send button disables again, and original placeholder is restored!
  assert.equal(tray.hidden, true);
  assert.equal(sendBtn.disabled, true);
  assert.equal(userInput.placeholder, '向 ccode 发送消息...');
});

test('multimodal M2-M6 UI: detail switcher, audio card, Ollama vision map, PDF visual button, and re-attach work cleanly', async () => {
  const tray = { hidden: true, innerHTML: '', dataset: {}, addEventListener() {} };
  const fileChip = { style: { display: 'none' } };
  const pdfVisualBtn = { hidden: true, onclick: null };
  const userInput = { value: '', placeholder: '向 ccode 发送消息...', dataset: {}, focus() {} };
  const store = new Map();
  const els = { composerMediaTray: tray, fileChip, pdfVisualBtn, userInput, modelCustom: { value: '' } };
  const uploadedFiles = {};
  const c = vm.createContext({
    console, Date, Promise,
    localStorage: { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) },
    lang: 'zh',
    selectedProvider: 'ollama',
    selectedModel: 'my-custom-box:latest',
    selectedFileId: null,
    conversationId: 'cid-m2m6',
    uploadedFiles,
    document: {
      createElement() { return { className: '', id: '', dataset: {}, innerHTML: '', classList: { add() {}, remove() {} }, addEventListener() {} }; },
      getElementById: id => els[id] || null,
      addEventListener() {},
    },
    $: id => els[id] || null,
    getModel: () => c.selectedModel,
    esc: s => String(s ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch])),
    fmtRunTime: () => '10:15',
    ensureConversationId: () => 'cid-m2m6',
    updateRightbarCounts() {},
    persistThreadSnapshot() {},
    appendRunLog() {},
    updateComposerStatus() {},
    toast() {},
    t: k => k,
  });
  c.window = c;
  c.globalThis = c;
  vm.runInContext(readFileSync(new URL('../src/ccode/static/files.js', import.meta.url), 'utf8'), c);

  // 1. Ollama /api/show vision map overrides regex fallback
  assert.equal(c.ccodeIsVisionCapable(), false);
  c.ccodeSetOllamaVisionMap({ 'my-custom-box:latest': true });
  assert.equal(c.ccodeIsVisionCapable(), true);

  // 2. Detail switcher updates token estimate & persists in localStorage
  c.ccodeHandleUploadedFile({
    file_id: 'img-hd-1', filename: 'screen.png', size: 400000,
    file_type: 'PNG image', media_kind: 'image', width: 1920, height: 1080,
  }, { source: 'native_drop' });
  assert.ok(tray.innerHTML.includes('data-cm-detail="high"'));
  c.ccodeSetMediaDetail('low');
  assert.equal(store.get('ccode.media_detail'), 'low');
  assert.equal(c.ccodeGetComposerMediaItems()[0].est_tokens, 85);
  c.ccodeSetMediaDetail('high');
  assert.ok(c.ccodeGetComposerMediaItems()[0].est_tokens > 85);

  // 3. Audio file renders audio card in composer tray & switches placeholder
  c.ccodeClearComposerMedia();
  c.selectedProvider = 'gemini';
  c.ccodeHandleUploadedFile({
    file_id: 'aud-1', filename: 'meeting.mp3', size: 820000,
    file_type: 'Audio (MP3)', media_kind: 'audio', duration_s: 95,
  }, { source: 'native_drop' });
  assert.equal(tray.hidden, false);
  assert.ok(tray.innerHTML.includes('is-audio'));
  assert.ok(tray.innerHTML.includes('Gemini 原生音频理解'));
  assert.ok(userInput.placeholder.includes('音频'));

  // 4. Re-attaching earlier image puts it right back in composer tray
  const okRe = await c.ccodeReattachMedia('img-hd-1');
  assert.equal(okRe, true);
  assert.ok(c.ccodeGetComposerMediaItems().some(m => m.file_id === 'img-hd-1'));

  // 5. Selecting a PDF reveals #pdfVisualBtn
  c.uploadedFiles['pdf-1'] = { file_id: 'pdf-1', filename: 'architecture.pdf', size: 500000, file_type: 'PDF document' };
  c.selectFile('pdf-1');
  assert.equal(pdfVisualBtn.hidden, false);
});

test('subagent control states, dependencies and unknown usage are rendered without invented charges', () => {
  const list = {innerHTML:''};
  const ctx = vm.createContext({window:{}, lang:'zh', setInterval:()=>1, clearInterval:()=>{},
    document:{readyState:'complete',getElementById:id=>id==='subagentsList'?list:null}});
  vm.runInContext(readFileSync(new URL('../src/ccode/static/subagents-pane.js',import.meta.url),'utf8'),ctx);
  const render = ctx.window.ccodeRenderSubagentsList;
  for (const [status, action] of [['queued','pause'],['running','pause'],['paused','resume'],['failed','retry']]) {
    render([{subagent_id:'safe',status,task:'a',depends_on:['b'],prompt:'hello',acceptance:'<script>',usage:{tokens:null}}]);
    assert.ok(list.innerHTML.includes('data-sa-action="' + action + '"'));
    assert.ok(list.innerHTML.includes('← b'));
    assert.ok(list.innerHTML.includes('用量未报告'));
    assert.ok(!list.innerHTML.includes('<script>'));
  }
  render([{subagent_id:'safe',status:'completed',prompt:'hello',usage:{tokens:21,estimated_usd:0.02}}]);
  assert.match(list.innerHTML,/21 tok/);
  assert.ok(!list.innerHTML.includes('data-sa-action='));
});

test('automatic subagents preview before dispatch and preserve per-task acceptance and budgets', async () => {
  const calls = [];
  const listeners = {};
  const elements = {
    saSpawnRole: {value:'auto', addEventListener(){}},
    saSpawnPrompt: {value:'inspect', addEventListener(){}},
    saSpawnBtn: {addEventListener:(key, f)=>{listeners[key]=f;}},
    saPreview: {}, subagentsPanel:{dataset:{}}, saTokens:{value:'100'},
    apiKey:{value:'private-key'},
  };
  const ctx = vm.createContext({
    window:{}, lang:'zh', conversationId:'cid', selectedProvider:'custom', getModel:()=> 'example',
    document:{readyState:'complete',getElementById:id=>elements[id] || null,
      querySelector:()=>({querySelectorAll:q=>q==='[data-field]'?
        [{dataset:{field:'required'},value:'one,two'}]:[{dataset:{limit:'tokens'},value:'30'}]})},
    fetch:async (url, opts)=>{
      calls.push([url,JSON.parse(opts?.body || '{}')]);
      return {ok:true,json:async()=>({models:{research:'example'},tasks:[
        {key:'a',role:'research',depends_on:[],prompt:'<task>',acceptance:'cite'}]})};
    }
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/subagents-pane.js',import.meta.url),'utf8'),ctx);
  listeners.click();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(calls.length,1);
  assert.equal(calls[0][0],'/api/subagents/preview');
  assert.equal(calls[0][1].api_key,undefined);
  assert.ok(elements.saPreview.innerHTML.includes('&lt;task&gt;'));
  listeners.click();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(calls[1][0],'/api/subagents/plans');
  assert.deepEqual(calls[1][1].tasks[0].required,['one','two']);
  assert.equal(calls[1][1].tasks[0].budget.tokens,30);
  assert.equal(calls[1][1].api_key,'private-key');
});

test('group controls bind conversation and plan; lifecycle labels and evidence are escaped', async () => {
  const calls = [];
  const handlers = {};
  const elements = {
    saReports: {querySelectorAll:()=>[]}, saBatch: {}, subagentsList: {},
    subagentsPanel: {dataset:{}, addEventListener:(name, fn)=>{handlers[name]=fn;}},
  };
  elements.subagentsList.addEventListener = ()=>{};
  const ctx=vm.createContext({
    window:{}, lang:'zh', conversationId:'A', URLSearchParams, setInterval:()=>1,clearInterval:()=>{},
    document:{readyState:'complete',getElementById:k=>elements[k] || null},
    fetch:async (url, opts)=>{
      if (opts?.method === 'POST') calls.push(url);
      return {ok:true,json:async()=>({
        plans:[{plan_id:'p',outstanding:[{status:'paused',acceptance:'ok'}],
          results:[{task:'doc',summary:'doc',files:['a.xlsx'],evidence:['<img>']}]}],
        subagents:[{status:'paused',subagent_id:'s',timeline:[{status:'paused',attempt:1,active_ms:5,tokens:8}]}]
      })};
    }
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/subagents-pane.js',import.meta.url),'utf8'),ctx);
  await ctx.window.ccodeRefreshSubagentsPanel();
  assert.match(elements.saBatch.innerHTML,/全部继续/);
  assert.match(elements.saReports.innerHTML,/继续计划/);
  assert.match(elements.saReports.innerHTML,/&lt;img&gt;/);
  assert.match(elements.subagentsList.innerHTML,/已暂停 · 5ms · #1 · 8 tok/);
  const target={closest:()=>({dataset:{cid:'A',plan:'p',saBatch:'resume'}})};
  handlers.click({target});
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(calls,['/api/subagents/batch?conversation_id=A&action=resume&plan_id=p']);
  ctx.conversationId='B';
  handlers.click({target});
  assert.equal(calls.length,1);
});

test('subagent preview forwards only current Ollama candidate capability observations', async () => {
  let click, body;
  const elements = {
    saSpawnRole: {value:'auto', addEventListener(){}},
    saSpawnPrompt: {value:'浏览器查看页面', addEventListener(){}},
    saSpawnBtn: {addEventListener:(key, f)=>{click=f;}},
    saPreview:{}, subagentsPanel:{dataset:{}},
    modelSelect:{options:[{value:'vision-old'}, {value:'local-42'}, {value:'unknown'}]}
  };
  const ctx=vm.createContext({
    window:{}, lang:'zh', conversationId:'cid',selectedProvider:'ollama',
    ollamaVisionMap:{foreign:true, 'vision-old':false, 'local-42':true},
    document:{readyState:'complete',getElementById:id=>elements[id] || null},
    fetch:async (url, opts)=>{
      body=JSON.parse(opts.body);
      return {ok:true,json:async()=>({models:{},tasks:[]})};
    }
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/subagents-pane.js',import.meta.url),'utf8'),ctx);
  click();
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(body.vision,{'vision-old':false, 'local-42':true});
});

test('context meter scopes restoration to conversation, account and model, rejecting late replies', async () => {
  const calls = [];
  let model = 'A + B', slot = '1';
  const ring = {
    setAttribute(k,v) { this[k] = v; },
    querySelector() { return {setAttribute() {}}; }
  };
  const ctx = vm.createContext({
    window: {}, lang: 'en', conversationId: 'mixed', selectedProvider: 'codex',
    getModel: () => model, accountSlot: () => slot,
    profileHeaders: () => ({'X-Ccode-Profile': slot}),
    URLSearchParams, AbortController,
    document: {addEventListener() {}, getElementById: id => id === 'composerInlineRing' ? ring : null},
    chatHistory: [{activity:{telemetry:{context_scope:'history', context_chars:999, context_budget:1000}}}],
    apiJson: (url, opts) => new Promise(resolve => calls.push({url, opts, resolve}))
  });
  vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8'), ctx);
  const old = ctx.window.ccodeRestoreUsage();
  const url = new URL(calls[0].url, 'http://localhost');
  assert.equal(url.searchParams.get('model'), model);
  assert.equal(url.searchParams.get('provider'), 'codex');
  assert.equal(calls[0].opts.headers['X-Ccode-Profile'], '1');
  model = 'B'; slot = '2';
  const fresh = ctx.window.ccodeRestoreUsage();
  assert.equal(calls[1].opts.headers['X-Ccode-Profile'], '2');
  assert.equal(ring['data-usage'], '—');
  const response = context_chars => ({context_scope:'history',context_chars,context_budget:100});
  calls[1].resolve(response(2));
  await fresh;
  calls[0].resolve(response(99));
  await old;
  assert.equal(ring['data-usage'], '≈2%');
  ctx.window.ccodeUpdateTelemetry({...response(80), context_provider:'codex', context_model:'B', context_profile:'1'});
  assert.equal(ring['data-usage'], '≈2%');
  const late = ctx.window.ccodeRestoreUsage();
  slot = '3';
  calls[2].resolve(response(77));
  await late;
  assert.equal(ring['data-usage'], '—');
});
