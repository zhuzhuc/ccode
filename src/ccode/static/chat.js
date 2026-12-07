// Shared interaction state for chat, scanning and conversation navigation.
const pendingMessages = [];
let queueDraining = false;
let dispatchBusy = false, chatRequestActive = false, scanStarting = false, quickToolBusy = false;
function isChatBusy() { return uploadPumping || dispatchBusy || chatRequestActive || scanStarting || quickToolBusy || !!activeRunId; }
function busyMessage() { return lang === 'zh' ? '任务正在运行，请先停止或等待完成。' : 'A task is running. Stop it or wait for it to finish.'; }
function blockThreadChange() { if (!isChatBusy() && !pendingMessages.length && !termInputBusy && !termApprovalsBusy.size) return false; toast(busyMessage(), 'inf'); return true; }
function removeFollowup(item) {
  const index=pendingMessages.indexOf(item);
  if(index>=0) pendingMessages.splice(index,1);
  renderFollowups();updateComposerStatus();
}
async function steerFollowup(item, button) {
  if (!chatRequestActive || item.sending) return;
  item.sending=true;button.disabled=true;
  try {
    await apiJson('/api/chat/'+encodeURIComponent(item.cid)+'/steer', {
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:item.text})
    });
    removeFollowup(item);
    toast(lang==='zh'?'已加入当前任务':'Added to the current task','inf');
  } catch(error) { toast(error.message,'err'); }
  finally {item.sending=false;renderFollowups();scheduleFollowups();}
}
function renderFollowups() {
  const host = $('followupQueue');
  if (!host) return;
  host.hidden = !pendingMessages.length;
  host.replaceChildren();
  const icons={queue:'<path d="M5 4v12a3 3 0 0 0 3 3h10M9 6h9M9 11h5m3 3 4 4-4 4"/>',steer:'<path d="M4 5v6a3 3 0 0 0 3 3h13m-5-5 5 5-5 5"/>',trash:'<path d="M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6m4-6v6"/>',more:'<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>'};
  const icon=name=>'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+icons[name]+'</svg>';
  for (const item of pendingMessages) {
    const row=document.createElement('div');row.className='followup-item';
    const label=document.createElement('span');label.className='followup-label';label.innerHTML=icon('queue');label.title=lang==='zh'?'等待当前任务完成后发送':'Queued for the next turn';
    const text=document.createElement('span');text.className='followup-text';text.textContent=item.text;text.title=item.text;
    const steer=document.createElement('button');steer.type='button';steer.className='followup-steer';steer.innerHTML=icon('steer');
    const caption=document.createElement('span');caption.textContent='Steer';steer.append(caption);
    steer.title=lang==='zh'?'立即引导当前任务':'Steer the current task';steer.setAttribute('aria-label',steer.title);steer.disabled=!chatRequestActive || !!item.sending;
    steer.addEventListener('click',()=>steerFollowup(item,steer));
    const remove=document.createElement('button');remove.type='button';remove.innerHTML=icon('trash');remove.title=lang==='zh'?'删除排队请求':'Delete queued request';remove.setAttribute('aria-label',remove.title);remove.disabled=!!item.sending;remove.addEventListener('click',()=>removeFollowup(item));
    const more=document.createElement('details');more.className='followup-more';
    const toggle=document.createElement('summary');toggle.innerHTML=icon('more');toggle.setAttribute('aria-label',lang==='zh'?'更多排队操作':'More queue actions');
    const menu=document.createElement('div');menu.className='followup-menu';
    const edit=document.createElement('button');edit.type='button';edit.textContent=lang==='zh'?'移回输入框编辑':'Move to composer';edit.disabled=!!item.sending;
    edit.addEventListener('click',()=>{if($('userInput').value.trim()){toast(lang==='zh'?'请先发送或清空当前草稿':'Send or clear the current draft first','inf');return;} $('userInput').value=item.text;removeFollowup(item);autosizeComposer();$('userInput').focus();});
    const first=document.createElement('button');first.type='button';first.textContent=lang==='zh'?'优先发送':'Send next';first.disabled=!!item.sending;
    first.addEventListener('click',()=>{const i=pendingMessages.indexOf(item);if(i>=0){pendingMessages.splice(i,1);pendingMessages.unshift(item);}renderFollowups();});
    menu.append(edit,first);more.append(toggle,menu);row.append(label,text,steer,remove,more);host.append(row);
  }
}
function enqueueFollowup(text) {
  const cid=ensureConversationId();
  if (pendingMessages.some(item=>item.cid===cid && item.text===text)) return;
  pendingMessages.push({cid,text});
  $('userInput').value=''; autosizeComposer(); hideSlashMenu();
  renderFollowups();updateComposerStatus();
}
async function drainFollowups() {
  if (queueDraining || isChatBusy()) return;
  queueDraining=true;
  try {
    while (!isChatBusy() && pendingMessages.length) {
      const item=pendingMessages[0];
      if (item.sending) break;
      if (item.cid!==conversationId || !getModel()) break;
      pendingMessages.shift();renderFollowups();
      await submitMessage(item.text);
    }
  } finally {queueDraining=false;updateComposerStatus();}
}
function scheduleFollowups() { queueMicrotask(drainFollowups); }

function ensureConversationId() {
  if (!conversationId) {
    conversationId = 'c' + crypto.randomUUID().replaceAll('-', '');
    saveChatHistory();
  }
  return conversationId;
}
async function apiJson(url, options) {
  const r = await fetch(url, options);
  const d = await readResponseJson(r);
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : ('HTTP ' + r.status));
  return d;
}
async function stopActiveTask() {
  if (chatRequestActive && conversationId) {
    try {
      await apiJson('/api/chat/' + encodeURIComponent(conversationId) + '/cancel', { method: 'POST' });
      updateComposerStatus(lang === 'zh' ? '正在停止…' : 'Stopping…');
    } catch (e) { toast(e.message, 'err'); }
  } else if (activeRunId) await stopScan();
}

// ---- Chat ----
function getBaseUrl() {
  if (selectedProvider === 'ollama') return $('ollamaUrl').value || 'http://127.0.0.1:11434';
  if (selectedProvider === 'custom') return $('customBaseUrl').value || '';
  return '';
}

function getModel() {
  if (selectedProvider === 'ollama') return selectedModel;
  return $('modelCustom').value || selectedModel;
}

async function sendMessage() {
  const msg = $('userInput').value.trim(); if (!msg) return;
  await submitMessage(msg);
}

// Shared by sendMessage() and 重新生成 (regenerateLast) — one path for turning
// a user message into a full turn.
async function submitMessage(msg, options = {}) {
  if (options.resumeTaskId && isChatBusy()) throw Error(busyMessage());
  if (!options.resumeTaskId && msg.trim() === '/stop') { await stopActiveTask(); return; }
  if (isChatBusy()) {
    if ((chatRequestActive || activeRunId || dispatchBusy) && !msg.startsWith('/')) enqueueFollowup(msg);
    else toast(busyMessage(),'inf');
    return;
  }
  if (!options.resumeTaskId && msg.startsWith('/') && runSlashText(msg)) return;
  const intent = CCodeIntent.classifyMessage(msg, selectedFileId ? fileKind(uploadedFiles[selectedFileId]) : null);
  if ((options.resumeTaskId || (msg.toLowerCase() !== 'help' && intent.action === 'chat')) && !getModel()) { openSettings(); toast(t('select_model'), 'err'); return; }
  ensureConversationId();
  dispatchBusy = true;
  lastUserMsg = msg;
  $('userInput').value = '';
  hideSlashMenu();
  autosizeComposer();
  updateComposerStatus();
  $('sendBtn').disabled = true;
  globalThis.CcodeHistoryPages?.returnLatest();
  addChat('user', msg);
  beginTurn();
  try {
    if (options.resumeTaskId) await sendToLLM(msg, getModel(), true, options);
    else await dispatchMessage(msg);
  } finally {
    dispatchBusy = false;
    endTurn();
    globalThis.CcodeHistoryPages?.refresh();
    scheduleFollowups();
    const inp = $('userInput');
    if (inp) { inp.focus(); updateComposerStatus(); }
  }
}

async function dispatchMessage(msg) {
  if (msg.toLowerCase() === 'help') { showHelp(); return; }
  const intent = CCodeIntent.classifyMessage(msg, selectedFileId ? fileKind(uploadedFiles[selectedFileId]) : null);
  switch (intent.action) {
    case 'scan': maybeApplyTargetFromMessage(msg); await startFullScan(); return;
    case 'lsb': await decodeLSB(false); return;
    case 'image': await analyzeImage(false); return;
    case 'strings': await listStrings(false); return;
    case 'file': await analyzeFile(false); return;
    default: await sendToLLM(msg, getModel(), intent.useTools);
  }
}

globalThis.ccodeResumeTask = info => {
  if (isChatBusy()) throw Error(busyMessage());
  if (!getModel()) { openSettings(); throw Error(t("select_model")); }
  return submitMessage(info.goal, {resumeTaskId:info.task_id, resumeDigest:info.digest, root:info.root});
};

async function sendToLLM(msg, model, useTools = true, options = {}) {
  globalThis.CcodeHistoryPages?.returnLatest();
  if (!model) { toast(t('select_model'), 'err'); return; }
  chatRequestActive = true;
  renderFollowups();
  setRunControls(false);
  globalThis.CcodeHistoryPages?.returnLatest();
  const view = startHarness();
  const cid = ensureConversationId();
  saveChatHistory();
  let completed = false;
  try {
    const response = await fetch('/api/chat/stream', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({message:msg, model, provider:selectedProvider,
        ollama_url:getBaseUrl(), api_key:$('apiKey').value, conversation_id:cid,
        deep_think:!!deepThink, use_tools:useTools || !!window.ccodeFolderPath?.(), folder_path:options.root || window.ccodeFolderPath?.() || null, file_id:selectedFileId,
        resume_task_id:options.resumeTaskId || null, resume_digest:options.resumeDigest || null,
        target:$('targetUrl')?.value.trim() || null})
    });
    if (!response.ok) { const d = await readResponseJson(response); throw Error(d.detail || ('HTTP ' + response.status)); }
    const reader = response.body.getReader(), decoder = new TextDecoder();
    let buffer = '';
    const handle = block => {
      const lines = block.split('\n');
      const kind = lines.find(s=>s.startsWith('event:'))?.slice(6).trim();
      const data = lines.filter(s=>s.startsWith('data:')).map(s=>s.slice(5).trimStart()).join('\n');
      if (!data) return;
      const event = JSON.parse(data);
      if (kind === 'step') view.step(event);
      else if (kind === 'delta') { if (event.reset) view.resetStream(); else view.delta(event.text || ''); }
      else if (kind === 'error') throw Error(event.detail || t('connection_failed'));
      else if (kind === 'done') {
        if(event.project_root)window.ccodeRememberProject?.(event.project_root,cid);
        if(event.memory)window.CcodeLongform?.setMemory(event.memory);
        if(event.telemetry)window.ccodeUpdateTelemetry?.(event.telemetry);
        window.ccodeRefreshUsage?.();
        if (!view.steps.size && event.steps?.length) for (const step of event.steps) view.step(step);
        view.answer(event.response || (lang === 'zh' ? '没有收到回复，请重试。' : 'No response received. Please retry.'), {status:event.status, directory:event.directory, verification:event.verification, changes:event.changes, taskId:event.task_id, telemetry:event.telemetry, historySeq:event.history_seq, userSeq:event.user_seq});
        completed = true;
      }
    };
    try {
      while (true) {
        const {done, value} = await reader.read();
        buffer += decoder.decode(value || new Uint8Array(), {stream:!done}).replaceAll('\r\n','\n');
        let boundary;
        while ((boundary = buffer.indexOf('\n\n')) !== -1) {
          const block = buffer.slice(0,boundary); buffer = buffer.slice(boundary+2); handle(block);
        }
        if (done) break;
      }
      if (buffer.trim()) handle(buffer);
      if (!completed) throw Error(lang === 'zh' ? '连接已中断，可以重新生成回复。' : 'Connection interrupted. You can regenerate the reply.');
    } finally { reader.releaseLock(); }
  } catch (error) {
    view.error(t('chat_error') + (error.message || t('connection_failed')));
    if (options.resumeTaskId) throw error;
  } finally {
    chatRequestActive = false;
    globalThis.CcodeHistoryPages?.refresh();
    setRunControls(!!activeRunId);
    updateComposerStatus();
  }
}
