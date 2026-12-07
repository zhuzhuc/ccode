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

test('workflow steps render book icons for file/command steps and colorful badges for review stages',()=>{
 const c=vm.createContext({Date,Map,window:{},lang:'zh'});
 vm.runInContext(readFileSync(new URL('../src/ccode/static/harness.js',import.meta.url),'utf8'),c);
 assert.ok(c.stepIconFor({tool:'project_file_read',path:'pyproject.toml'}).includes('<svg'));
 assert.ok(c.stepIconFor({tool:'terminal_run',summary:'ls -la'}).includes('<svg'));
 assert.ok(c.planBadgesFor({summary:'Project review'},0).includes('hw-amber'));
 const multi=c.planBadgesFor({summary:'Check rail behavior and Optimization review'},1);
 assert.ok(multi.includes('hw-green') && multi.includes('hw-gold'));
 assert.equal(c.formatStepTitle({tool:'project_file_read',path:'/repo/pyproject.toml'},true,false),'Reading pyproject.toml');
 assert.equal(c.formatStageLabel('Project review'),'Project review started working');
 assert.deepEqual({...c.countDiffLines({diff:'--- a/x.py\n+++ b/x.py\n@@ -1 +1,2 @@\n-old\n+new\n+more\n'})},{added:2,removed:1});
 assert.ok(c.changeFileIcon('chat_agent.py').includes('ext-py'));
 assert.ok(c.changeFileIcon('harness.css').includes('ext-css'));
 assert.ok(c.changeFileIcon('harness.js').includes('ext-js'));
 const editHtml=c.formatStepRichHtml({tool:'project_file_write',path:'/repo/src/harness.js',added:113,removed:5},false,false);
 assert.ok(editHtml.includes('Edited') && editHtml.includes('harness.js') && editHtml.includes('+113') && editHtml.includes('-5'));
 const analyzeHtml=c.formatStepRichHtml({tool:'project_file_read',path:'/repo/src/harness.css',start_line:255,end_line:287},false,false);
 assert.ok(analyzeHtml.includes('Analyzed') && analyzeHtml.includes('harness.css') && analyzeHtml.includes('#L255-287'));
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
