// Artifacts are derived from this conversation's saved answers, never other chats.
(function () {
  let selected = null, thread = null;
  const extensions = {python:'py',javascript:'js',typescript:'ts',bash:'sh',shell:'sh',markdown:'md',html:'html',css:'css',json:'json',csv:'csv',sql:'sql',vim:'vim',ini:'ini',text:'txt',cpp:'cpp','c++':'cpp',c:'c',h:'h',hpp:'hpp',go:'go',rust:'rs',rs:'rs',java:'java',yaml:'yaml',yml:'yml',toml:'toml',xml:'xml'};
  function isInternalToolJson(language, body) {
    const trimmed = String(body || '').trim();
    if (!trimmed.startsWith('{')) return false;
    if (language && language !== 'json' && language !== 'text') return false;
    try {
      const obj = JSON.parse(trimmed);
      if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return false;
      if (typeof obj.name === 'string' && obj.arguments && typeof obj.arguments === 'object') return true;
      if (typeof obj.tool === 'string' && ('reason' in obj || 'command' in obj || 'path' in obj)) return true;
    } catch {}
    return false;
  }
  function collect(messages) {
    const result=[];
    const seenPaths=new Set();
    messages.forEach((message,index)=>{
      if(message.type!=='agent' || message.activity?.status==='cancelled') return;
      for(const change of message.activity?.changes || []){
        const p=String(change?.path || '');
        if(!p || seenPaths.has(p)) continue;
        seenPaths.add(p);
        const name=change.name || p.split(/[\\/]/).pop() || p;
        const ext=name.includes('.') ? name.split('.').pop().toLowerCase() : 'file';
        result.push({id:'file:'+p, name, path:p, dir:change.dir || '', added:change.added, removed:change.removed, diff:change.diff || '', kind:ext, isFile:true});
      }
      if(!message.text) return;
      const blocks=[...message.text.matchAll(/^(`{3,})([\w+-]*)[^\n]*\n([\s\S]*?)^\1\s*$/gm)];
      blocks.forEach((match,n)=>{
        const language=match[2].toLowerCase(), ext=extensions[language] || 'txt';
        if(isInternalToolJson(language, match[3])) return;
        const source=message.text.match(/^`([^`\n]+)` 的内容：/);
        const name=source && n===0 ? source[1].split(/[\\/]/).pop() : `代码 ${index+1}-${n+1}.${ext}`;
        result.push({id:index+':'+n,name,text:match[3],kind:language || 'text'});
      });
      if(message.text.length>=200 && !message.directory) result.push({id:index+':md',name:`回复 ${index+1}.md`,text:message.text,kind:'markdown'});
    });
    return result;
  }
  function preview(item) {
    selected=item.id;
    const host=$('artifactPreview');host.hidden=false;host.replaceChildren();
    const head=document.createElement('div');head.className='artifact-preview-head';
    const title=document.createElement('span');title.textContent=item.name;title.title=item.name;
    const download=document.createElement('button');download.type='button';download.textContent=lang==='zh'?'下载':'Download';
    download.addEventListener('click',()=>{
      const url=URL.createObjectURL(new Blob([item.text],{type:'text/plain;charset=utf-8'}));
      const link=document.createElement('a');link.href=url;link.download=item.name;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    });
    const close=document.createElement('button');close.type='button';close.textContent='×';close.setAttribute('aria-label','关闭预览');close.addEventListener('click',()=>{selected=null;host.hidden=true;});
    head.append(title,download,close);
    const content=document.createElement(item.kind==='markdown'?'div':'pre');content.className='artifact-preview-content';
    // Markdown uses the same escaped renderer as chat; code is always inert text.
    if(item.kind==='markdown') content.innerHTML=fmtMsg(item.text);else content.textContent=item.text;
    host.append(head,content);
  }
  function render() {
    const list=$('artifactList');if(!list) return;
    if(thread!==conversationId){thread=conversationId;selected=null;$('artifactPreview').hidden=true;}
    const items=collect(chatHistory);
    list.replaceChildren();
    for(const item of items) {
      const row=document.createElement('button');row.type='button';row.className='artifact-row';row.title=item.path || item.name;
      const icon=document.createElement('span');
      if(item.isFile && typeof changeFileIcon==='function'){
        icon.className='artifact-file-badge';
        icon.innerHTML=changeFileIcon(item.name);
      } else {
        icon.className='artifact-file-icon';
        icon.textContent=item.kind==='markdown'?'MD':'</>';
      }
      const name=document.createElement('span');name.className='artifact-name';name.textContent=item.name;
      row.append(icon,name);
      if(item.isFile && (item.added!=null || item.removed!=null)){
        const stats=document.createElement('span');stats.className='artifact-stats';
        stats.innerHTML=`<span class="hc-add">+${item.added ?? 0}</span> <span class="hc-del">-${item.removed ?? 0}</span>`;
        row.append(stats);
      } else {
        const hint=document.createElement('span');hint.className='artifact-kind';hint.textContent=item.kind;
        row.append(hint);
      }
      row.addEventListener('click',()=>{
        if(item.isFile && typeof window.ccodeOpenFile==='function'){
          window.ccodeOpenFile(item.path);
          return;
        }
        preview(item);
      });
      list.append(row);
    }
    $('artifactCount').textContent=items.length;
    $('artifactEmpty').hidden=!!items.length;
    if(selected && !selected.startsWith('source:')){const item=items.find(i=>i.id===selected);if(!item){selected=null;$('artifactPreview').hidden=true;}}
    renderOutputs();
  }
  function renderOutputs() {
    const runLog=$('runLog');if(!runLog) return;
    runLog.querySelectorAll('[data-harness-output="1"]').forEach(el=>el.remove());
    const steps=[];
    for(const msg of (typeof chatHistory!=='undefined' && Array.isArray(chatHistory) ? chatHistory : [])){
      if(msg?.type!=='agent' || !Array.isArray(msg.activity?.steps)) continue;
      for(const s of msg.activity.steps){
        if(!s || (!s.output && !s.summary && !s.command)) continue;
        steps.push(s);
      }
    }
    const recent=steps.slice(-20).reverse();
    for(const s of recent){
      const row=document.createElement('div');
      row.className='run-log-item';
      row.setAttribute('data-harness-output','1');
      const ok=s.status!=='failed' && s.ok!==false;
      const title=s.summary || s.command || s.tool || 'output';
      const detail=s.output || s.command || '';
      row.innerHTML=`<span class="rl-dot ${ok?'ok':'err'}"></span><span class="rl-tool">${esc(s.tool || 'tool')}</span><span class="rl-text">${esc(String(title).slice(0,80))}</span>`;
      if(detail && typeof openOutputViewer==='function'){
        row.style.cursor='pointer';
        row.addEventListener('click',()=>openOutputViewer(title, detail));
      }
      runLog.appendChild(row);
    }
    if(typeof updateRightbarCounts==='function') updateRightbarCounts();
  }
  function previewSource(file) {
    selected='source:'+file.file_id;
    const host=$('artifactPreview');host.hidden=false;host.replaceChildren();
    const head=document.createElement('div');head.className='artifact-preview-head';
    const title=document.createElement('span');title.textContent=file.filename;
    const link=document.createElement('a');link.textContent=lang==='zh'?'下载':'Download';link.href='/api/files/'+encodeURIComponent(file.file_id)+'/raw';link.download=file.filename;
    const close=document.createElement('button');close.type='button';close.textContent='×';close.setAttribute('aria-label','关闭预览');close.addEventListener('click',()=>{selected=null;host.hidden=true;});
    head.append(title,link,close);host.append(head);
    if(fileKind(file)==='image'){
      const image=document.createElement('img');image.className='artifact-source-image';image.alt=file.filename;image.src=link.href;host.append(image);
    } else {
      const text=document.createElement('p');text.className='artifact-preview-content';text.textContent=lang==='zh'?'来源文件已选中，可下载查看或在对话中继续分析。':'Source selected. Download it or ask a question about it.';host.append(text);
    }
  }
  window.CcodeArtifacts={collect,render,previewSource};
  function setup(){
    $('artifactPanelClose')?.addEventListener('click',closeRightbar);
    render();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',setup);else setup();
})();
