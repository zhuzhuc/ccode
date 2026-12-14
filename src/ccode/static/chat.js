// Shared interaction state for chat, scanning and conversation navigation.
const pendingMessages = [];
let queueDraining = false;
let dispatchBusy = false, chatRequestActive = false, scanStarting = false, quickToolBusy = false;
let activeAccountTurn = false;
let chatMode = 'agent';
try {
  const savedMode = typeof localStorage !== 'undefined' ? localStorage.getItem('ccode.chat_mode') : null;
  if (savedMode && ['agent', 'plan', 'ask'].includes(savedMode)) chatMode = savedMode;
} catch {}

function getChatMode() { return chatMode; }
function setChatMode(next, silent = false) {
  if (!['agent', 'plan', 'ask'].includes(next)) return;
  chatMode = next;
  try { localStorage.setItem('ccode.chat_mode', chatMode); } catch {}
  const btn = typeof $ === 'function' ? $('composerMode') : null;
  const lbl = typeof $ === 'function' ? $('composerModeLabel') : null;
  const inp = typeof $ === 'function' ? $('userInput') : null;
  const mainBox = typeof $ === 'function' ? $('composerMain') : null;
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const labels = {
    agent: zh ? '自动' : 'Agent',
    plan: zh ? '规划' : 'Plan',
    ask: zh ? '问答' : 'Ask',
  };
  const placeholders = {
    agent: zh ? '向 ccode 发送消息…（@ 引用文件 · / 命令 · Shift+Tab 切模式）' : 'Message ccode… (@ files · / commands · Shift+Tab mode)',
    plan: zh ? '规划模式：描述需求，ccode 先只读调研并输出方案，批准后再执行…' : 'Plan mode: describe your task for a read-only plan before editing…',
    ask: zh ? '快速问答：直接交流与解释，不调用本地工具…' : 'Ask mode: fast direct chat without tool calls…',
  };
  const account = typeof selectedProvider !== 'undefined' && ['codex','antigravity'].includes(selectedProvider);
  if (account) {
    labels.agent = zh ? '自动 · 需确认' : 'Agent · Ask first';
    placeholders.agent = zh ? '发送消息，向模型分享本机信息前会询问…' : 'Chat or check device specs. App launches require approval…';
    placeholders.plan = zh ? '仅规划，不操作电脑…' : 'Plan without device access…';
  }
  if (btn) {
    btn.dataset.mode = chatMode;
    btn.title = account && chatMode !== 'agent' ? (zh ? '本模式不调用本机工具。按 Shift+Tab 切换至自动模式。' : 'Device tools are off. Use Shift+Tab to select Agent.') : account ? (zh ? '自动可列出桌面、下载和文档目录，查看配置、PCI、已保存的 Wi-Fi 名称和所选项目文件，打开应用需确认。规划和问答不操作电脑。Shift+Tab 切换' : 'Agent can list Desktop, Downloads and Documents and check device specs. Confirm each app launch. Plan and Ask have no device access. Shift+Tab switches modes.') : (zh ? '切换模式 (Shift+Tab)' : 'Switch mode (Shift+Tab)');
  }
  if (mainBox && mainBox.dataset) mainBox.dataset.mode = chatMode;
  if (lbl) lbl.textContent = labels[chatMode];
  if (inp && !inp.value) inp.placeholder = placeholders[chatMode];
  if (!silent && typeof toast === 'function') {
    const tips = {
      agent: zh ? '已切换至自动执行模式 (Agent)' : 'Switched to Agent mode',
      plan: zh ? '已切换至规划模式 (Plan · 只读调研，批准后执行)' : 'Switched to Plan mode (read-only)',
      ask: zh ? '已切换至快速问答模式 (Ask · 纯对话)' : 'Switched to Ask mode',
    };
    toast(tips[chatMode], 'inf');
  }
}
function cycleChatMode() {
  const order = ['agent', 'plan', 'ask'];
  setChatMode(order[(order.indexOf(chatMode) + 1) % order.length]);
}
async function steerActiveNow(rawText) {
  const inp = typeof $ === 'function' ? $('userInput') : null;
  const msg = String(rawText ?? inp?.value ?? '').trim();
  if (!msg || !chatRequestActive || !conversationId) return false;
  try {
    await apiJson('/api/chat/' + encodeURIComponent(conversationId) + '/steer', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({message: msg})
    });
    globalThis.ccodeShowSteerReceipt?.(msg);
    if (inp && rawText == null) { inp.value = ''; autosizeComposer(); hideSlashMenu(); }
    updateComposerStatus();
    if (typeof toast === 'function') toast((typeof lang === 'undefined' || lang === 'zh') ? '已实时引导当前任务' : 'Steered active turn', 'ok');
    return true;
  } catch (error) {
    if (typeof toast === 'function') toast(error.message, 'err');
    return false;
  }
}
globalThis.ccodeSetChatMode = setChatMode;
globalThis.ccodeCycleChatMode = cycleChatMode;
globalThis.ccodeSteerActiveNow = steerActiveNow;
globalThis.ccodeApprovePlan = () => {
  if (isChatBusy()) { toast(busyMessage(), 'inf'); return; }
  setChatMode('agent', true);
  const zh = typeof lang === 'undefined' || lang === 'zh';
  submitMessage(zh ? '批准上述计划，请立即按步骤开始实施并完成验证。' : 'Approved. Proceed with the plan step by step and verify your changes.');
};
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
    globalThis.ccodeShowSteerReceipt?.(item.text);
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
function queuedAttachment() {
  const provider = typeof selectedProvider === 'string' ? selectedProvider : '';
  return JSON.stringify([provider, typeof accountSlot === 'function' ? accountSlot(provider) : '',selectedFileId, globalThis.ccodeOffice?.scope(selectedFileId) || {}]);
}
function enqueueFollowup(text) {
  const cid=ensureConversationId();
  if (pendingMessages.some(item=>item.cid===cid && item.text===text)) return;
  pendingMessages.push({cid,text,attachment:queuedAttachment()});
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
      item.sending = true;
      renderFollowups();
      try {
        await submitMessage(item.text, {queued:item});
      } finally {
        item.sending = false;
        renderFollowups();
      }
      // Failed preflight: leave the item available for retry or editing.
      if (pendingMessages.includes(item)) break;
    }
  } finally {queueDraining=false;updateComposerStatus();}
}
function scheduleFollowups() { queueMicrotask(drainFollowups); }

function ensureConversationId() {
  if (!conversationId) {
    if (typeof flushComposerDraft === 'function') flushComposerDraft();
    discardComposerDraft('new');
    conversationId = 'c' + crypto.randomUUID().replaceAll('-', '');
    saveChatHistory();
  }
  return conversationId;
}
async function apiJson(url, options) {
  const provider = /^\/api\/(codex|antigravity)\//.exec(url)?.[1];
  if (provider && typeof profileHeaders === 'function')
    options = {...options, headers:{...options?.headers,...profileHeaders(provider)}};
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
  if (selectedProvider === 'ollama' || ['codex','antigravity'].includes(selectedProvider)) return selectedModel;
  return $('modelCustom').value || selectedModel;
}

async function sendMessage() {
  const msg = $('userInput').value.trim(); if (!msg) return;
  await submitMessage(msg);
}

// Shared by sendMessage() and 重新生成 (regenerateLast) — one path for turning
// a user message into a full turn.
function pendingSendScope() {
  return JSON.stringify([conversationId, globalThis.ccodeFolderPath?.() || '', chatMode,
    queuedAttachment(), $('userInput').value, typeof threadNavigation === 'number' ? threadNavigation : null]);
}

async function submitMessage(msg, options = {}) {
  if (options.resumeTaskId && isChatBusy()) throw Error(busyMessage());
  if (!options.resumeTaskId && msg.trim() === '/stop') { await stopActiveTask(); return; }
  // Local commands do not need a provider or available quota.
  if (!options.queued && !options.resumeTaskId && msg.startsWith('/') && !isChatBusy()) {
    if (!options.preserveDraft && $('userInput').value.trim() === msg) {
      setComposerValue('');
      hideSlashMenu();
    }
    if (runSlashText(msg)) return;
  }
  const boot = typeof bootstraps !== 'undefined' && bootstraps.get(selectedProvider);
  if (boot && !getModel() && !msg.startsWith('/') && !isChatBusy()) {
    if (boot.waitingForSend) return;
    const scope = pendingSendScope(), version = modelLoadVersion;
    boot.waitingForSend = true;
    toast(codexText('正在连接账号，模型就绪后发送','Connecting. Sending when ready.'), 'inf');
    try { await Promise.race([boot.ready, boot.promise.catch(() => {})]); }
    finally { boot.waitingForSend = false; }
    if (version !== modelLoadVersion || scope !== pendingSendScope()) {
      toast(codexText('对话或附件已变化，请重新确认发送','Chat or attachment changed. Review before sending.'), 'inf');
      return;
    }
  }
  if (typeof selectedProvider !== 'undefined' && selectedProvider === 'codex' && codexAccountData?.blocked) {
    const resetDue = codexAccountData.limits?.some(w => w.resetsAt && w.resetsAt * 1000 <= Date.now());
    if (resetDue || Date.now() - codexCheckedAt > 30000) {
      const scope = pendingSendScope(), model = getModel(), version = modelLoadVersion;
      await refreshCodexLimits();
      if (selectedProvider !== 'codex' || version !== modelLoadVersion || model !== getModel() || scope !== pendingSendScope()) return;
    }
    if (codexAccountData?.blocked) {
      toast(codexLimitNotice(), 'inf');
      return;
    }
  }
  if (isChatBusy()) {
    if ((chatRequestActive || activeRunId || dispatchBusy) && !msg.startsWith('/')) enqueueFollowup(msg);
    else toast(busyMessage(),'inf');
    return;
  }
  if (typeof selectedProvider !== 'undefined' && ['codex','antigravity'].includes(selectedProvider)) {
    if (!getModel()) {
      openSettings('providerSelect');
      toast($(selectedProvider === 'codex' ? 'codexStatus' : 'agyStatus').textContent || codexText('请先登录 ChatGPT','Sign in first'), 'inf');
      return;
    }
    if ((selectedFileId && !window.ccodeOffice?.supports(uploadedFiles[selectedFileId])) || options.resumeTaskId) {
      toast(lang === 'zh' ? '请使用 Word (.docx)、Excel、PDF、PPTX、CSV 或 TSV。' : 'Use DOCX, XLSX, XLS, PDF, PPTX, CSV or TSV.', 'inf');
      return;
    }
  }
  const intent = CCodeIntent.classifyMessage(msg, selectedFileId ? fileKind(uploadedFiles[selectedFileId]) : null);
  if ((options.resumeTaskId || (msg.toLowerCase() !== 'help' && intent.action === 'chat')) && !getModel()) { openSettings(); toast(t('select_model'), 'err'); return; }
  if (options.queued) {
    if (options.queued.cid !== conversationId || pendingMessages[0] !== options.queued) return;
    if (options.queued.attachment !== queuedAttachment()) {
      toast(lang === 'zh' ? '附件或问答范围已变化，请将排队消息移回输入框确认。' : 'Attachment changed. Review the queued message before sending.', 'inf');
      return;
    }
    pendingMessages.shift();
    renderFollowups();
  }
  ensureConversationId();
  dispatchBusy = true;
  lastUserMsg = msg;
  if (!options.queued && !options.preserveDraft) {
    $('userInput').value = '';
    hideSlashMenu();
    autosizeComposer();
  }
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

function confirmLocalApp(name, read, signal, host = $('chatMessages')) {
  if (!host || signal?.aborted) return Promise.resolve(false);
  const scope = [conversationId, selectedProvider, getModel(), queuedAttachment()];
  const zh = lang === 'zh';
  return new Promise(resolve => {
    const card = document.createElement('section');
    card.className = 'chat-consent';
    card.setAttribute('role','group');
    card.setAttribute('aria-live','polite');
    const title = document.createElement('strong');
    const details = document.createElement('p');
    if (!read) {
      title.textContent = zh ? '允许打开「' + name + '」？' : 'Open ' + name + '?';
      details.textContent = zh ? '仅启动一次，不授予后续操作权限。' : 'This launch only. No further control.';
    } else if (read.localOnly) {
      title.textContent = zh ? '允许读取「' + read.label + '」？' : 'Read ' + read.label + '?';
      details.textContent = zh ? '结果保存在本机对话中，不发送给模型。' : 'Saved in local chat only. Not sent to the model.';
    } else {
      title.textContent = zh ? '允许读取并发送「' + read.label + '」？' : 'Read and share ' + read.label + '?';
      const target = read.provider + ' · ' + read.model;
      details.textContent = zh ? '仅本次发送给 ' + target + '。目录只发送名称，不含文件内容。' :
        'Share once with ' + target + '. Directory names only, no file contents.';
    }
    details.textContent += zh ? ' 90 秒未选择将自动拒绝。' : ' Expires in 90 seconds.';
    card.setAttribute('aria-label',title.textContent);
    const actions = document.createElement('div');
    let done = false;
    const cancel = () => finish(false);
    const timer = setTimeout(cancel, 90000);
    function finish(allow) {
      if (done) return;
      done = true;
      clearTimeout(timer);
      signal?.removeEventListener('abort',cancel);
      card.remove();
      resolve(allow && scope[0] === conversationId && scope[1] === selectedProvider &&
        scope[2] === getModel() && scope[3] === queuedAttachment());
    }
    for (const allow of [false,true]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = allow ? (zh ? '仅允许一次' : 'Allow once') : (zh ? '拒绝' : 'Deny');
      button.onclick = () => finish(allow);
      actions.append(button);
    }
    card.onkeydown = e => { if (e.key === 'Escape') { e.stopPropagation(); cancel(); } };
    signal?.addEventListener('abort',cancel,{once:true});
    card.append(title,details,actions);
    host.append(card);
    card.scrollIntoView({block:'nearest'});
  });
}

async function dispatchMessage(msg) {
  if (selectedFileId && window.ccodeOffice?.supports(uploadedFiles[selectedFileId])) {
    return sendToLLM(msg, getModel(), false, {mode:'ask'});
  }
  if (typeof selectedProvider !== 'undefined' && ['codex','antigravity'].includes(selectedProvider)) {
    const local = chatMode === 'agent';
    const app = local && msg.trim().match(/^(?:请)?(?:帮我)?(?:打开|启动)(计算器|系统设置|活动监视器|任务管理器|访达|Finder|资源管理器|文本编辑|记事本)[。！!]?$/i);
    let approvedApp = null;
    if (app) {
      const approved = await confirmLocalApp(app[1]);
      if (!approved) {
        addChat('agent', lang === 'zh' ? '已取消，未打开应用。' : 'Cancelled. No app was opened.');
        saveChatHistory();
        return;
      }
      approvedApp = app[1];
    }
    return sendToLLM(msg, getModel(), local, {mode: chatMode, approvedApp});
  }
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

// Normalize CRLF after joining chunks: either byte of a separator may arrive alone.
function chatEventDecoder(handle) {
  const decoder = new TextDecoder();
  let buffer = '';
  return (value, done) => {
    buffer += decoder.decode(value, {stream: !done});
    let end;
    while ((end = /\r?\n\r?\n/.exec(buffer))) {
      const block = buffer.slice(0, end.index);
      buffer = buffer.slice(end.index + end[0].length);
      if (block.trim()) handle(block.replaceAll('\r\n', '\n'));
    }
    if (done && buffer.trim()) handle(buffer.replaceAll('\r\n', '\n'));
  };
}

async function sendToLLM(msg, model, useTools = true, options = {}) {
  globalThis.CcodeHistoryPages?.returnLatest();
  if (!model) { toast(t('select_model'), 'err'); return; }
  activeAccountTurn = typeof selectedProvider !== 'undefined' && ['codex','antigravity'].includes(selectedProvider);
  chatRequestActive = true;
  renderFollowups();
  setRunControls(false);
  const effectiveMode = options.mode || chatMode || 'agent';
  if (activeAccountTurn && effectiveMode === 'agent' && selectedFileId && typeof uploadedFiles !== "undefined" && globalThis.ccodeOffice?.supports?.(uploadedFiles[selectedFileId]))
    toast(lang === 'zh' ? '附件问答仅使用所选文档，本轮不调用本机工具' : 'Document Q&A uses selected files only. Device tools are off.', 'inf');
  const view = startHarness({ mode: effectiveMode });
  const provider = selectedProvider;
  const pendingLabel = view.pending?.querySelector?.('.hp-shimmer');
  const started = performance.now();
  let firstTextMs, acceptedMs;
  const turnAccount = typeof selectedProvider !== 'undefined' && selectedProvider === 'codex' ? codexAccountData : null;
  let waitTimer, updatePhase;
  if (pendingLabel) {
    let phase = provider === 'codex' ? 'starting' : 'connecting';
    const labels = lang === 'zh'
      ? {starting:'准备 Codex 会话', connecting:'连接模型', waiting:'等待首字', retrying:'连接中断，正在重试'}
      : {starting:'Preparing Codex session', connecting:'Connecting to model', waiting:'Waiting for first token', retrying:'Reconnecting'};
    const tick = () => {
      const seconds = Math.floor((performance.now() - started) / 1000);
      pendingLabel.textContent = labels[phase] + ' · ' + seconds + 's' +
        (seconds < 15 ? '' : lang === 'zh' ? ' · 响应较慢，可停止本轮' : ' · Slow response, you can stop this turn');
    };
    updatePhase = next => {
      if (Object.hasOwn(labels, next)) {
        phase = next;
        tick();
      }
    };
    tick();
    waitTimer = setInterval(tick, 1000);
  }
  const cid = ensureConversationId();
  saveChatHistory();
  let completed = false;
  const approvals = new AbortController();
  async function decideRead(event) {
    const visible = view.pending && !view.pending.hidden;
    if (visible) view.pending.hidden = true;
    const allow = conversationId === cid && await confirmLocalApp(null, event, approvals.signal, view.root);
    if (visible && !approvals.signal.aborted) view.pending.hidden = false;
    if (approvals.signal.aborted) return;
    try {
      const response = await fetch('/api/chat/read-decision', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({token:event.readApproval, allow:allow && conversationId === cid})
      });
      if (!response.ok) throw Error();
    } catch {
      toast(lang === 'zh' ? '授权未送达或已过期' : 'Approval failed or expired', 'err');
    }
  }
  try {
    const response = await fetch('/api/chat/stream', {
      method:'POST', headers:{'Content-Type':'application/json',...(typeof profileHeaders === 'function' ? profileHeaders(selectedProvider) : {})},
      body:JSON.stringify({message:msg, model, provider:selectedProvider,
        ollama_url:getBaseUrl(), api_key:['codex','antigravity'].includes(selectedProvider) ? '' : $('apiKey').value, conversation_id:cid,
        mode: effectiveMode, approved_app:options.approvedApp || undefined, codex_effort: selectedProvider === 'codex' ? codexEffort(model) : undefined,
        deep_think:!!deepThink, reasoning_effort: String(window.ccodeModelTier || (deepThink ? 'High' : 'Medium')).toLowerCase(), use_tools: effectiveMode === 'ask' ? false : (useTools || effectiveMode === 'plan' || !!window.ccodeFolderPath?.()), folder_path:options.root || window.ccodeFolderPath?.() || null, file_id:selectedFileId, ...window.ccodeOffice?.scope(selectedFileId),
        resume_task_id:options.resumeTaskId || null, resume_digest:options.resumeDigest || null,
        target:$('targetUrl')?.value.trim() || null})
    });
    if (!response.ok) { const d = await readResponseJson(response); throw Error(d.detail || ('HTTP ' + response.status)); }
    const reader = response.body.getReader();
    updatePhase?.('waiting');
    const handle = block => {
      if (completed) return;
      const lines = block.split('\n');
      const kind = lines.find(s=>s.startsWith('event:'))?.slice(6).trim();
      const data = lines.filter(s=>s.startsWith('data:')).map(s=>s.slice(5).trimStart()).join('\n');
      if (!data) return;
      const event = JSON.parse(data);
      if (kind === 'step') view.step(event);
      else if (kind === 'delta') {
        if (event.readApproval) { void decideRead(event); return; }
        if (event.codexPhase) {
          if (event.codexPhase === 'waiting' && acceptedMs == null)
            acceptedMs = Math.round(performance.now() - started);
          if (view.pending?.hidden && event.codexPhase === 'retrying') toast(codexText('连接中断，正在重试','Reconnecting'), 'inf');
          else updatePhase?.(event.codexPhase);
          return;
        }
        if (!event.reset && event.text?.trim() && firstTextMs == null) {
          firstTextMs = Math.round(performance.now() - started);
          clearInterval(waitTimer);
        }
        if (event.reset) view.resetStream();
        else view.delta(event.text || '');
      }
      else if (kind === 'error') {
        if (['codex','antigravity'].includes(selectedProvider)) {
          if (event.status === 401 || event.status === 400) loadModels();
          if (event.status === 429) window.ccodeRefreshUsage?.();
          if (!$('userInput').value && conversationId === cid) setComposerValue(msg);
        }
        throw Error(event.detail || t('connection_failed'));
      }
      else if (kind === 'done') {
        if(event.project_root)window.ccodeRememberProject?.(event.project_root,cid);
        if(event.memory)window.CcodeLongform?.setMemory(event.memory);
        if (!event.local_only && firstTextMs == null && event.response?.trim()) firstTextMs = Math.round(performance.now() - started);
        if (firstTextMs != null) {
          event.telemetry = {...event.telemetry, first_text_ms:firstTextMs};
          if (acceptedMs != null && acceptedMs <= firstTextMs) {
            event.telemetry.preparation_ms = acceptedMs;
            event.telemetry.after_accept_ms = firstTextMs - acceptedMs;
          }
        }
        if(event.telemetry)window.ccodeUpdateTelemetry?.(event.telemetry);

        if (!view.steps.size && !view.events?.length && event.steps?.length) for (const step of event.steps) view.step(step);
        view.answer(event.response || (lang === 'zh' ? '没有收到回复，请重试。' : 'No response received. Please retry.'), {mode:event.mode || effectiveMode, status:event.status, directory:event.directory, verification:event.verification, changes:event.changes, taskId:event.task_id, telemetry:event.telemetry, historySeq:event.history_seq, userSeq:event.user_seq});
        completed = true;
        // Display the final answer before updating optional usage widgets.
        if (event.local_only) return;
        if (turnAccount) {
          if (selectedProvider === 'codex' && turnAccount === codexAccountData &&
              !mergeCodexLimits(turnAccount, event.codexLimits)) refreshCodexLimits();
        } else window.ccodeRefreshUsage?.();
      }
    };
    const decode = chatEventDecoder(handle);
    try {
      while (!completed) {
        const {done, value} = await reader.read();
        decode(value, done);
        if (done) break;
      }
      if (!completed) throw Error(lang === 'zh' ? '连接已中断，可以重新生成回复。' : 'Connection interrupted. You can regenerate the reply.');
    } finally {
      reader.cancel().catch(() => {});
      reader.releaseLock();
    }
  } catch (error) {
    const stage = firstTextMs != null ? (lang === 'zh' ? '流式输出' : 'Streaming') :
      pendingLabel?.textContent || (lang === 'zh' ? '等待首字' : 'Waiting for text');
    const elapsed = Math.round((performance.now() - started) / 1000);
    const hint = /timeout|timed out|超时/i.test(error.message || '')
      ? firstTextMs != null ? (lang === 'zh' ? '输出中断，检查网络后重试' : 'Stream timed out. Check the network.')
      : (lang === 'zh' ? '尚未收到首字，请检查模型连接和登录状态' : 'No text received. Check connection and sign-in.') : '';
    view.error([t('chat_error') + (error.message || t('connection_failed')), stage, elapsed + 's', hint].filter(Boolean).join(' · '));
    if (options.resumeTaskId) throw error;
  } finally {
    if (waitTimer) clearInterval(waitTimer);
    approvals.abort();
    chatRequestActive = false;
    activeAccountTurn = false;
    globalThis.CcodeHistoryPages?.refresh();
    setRunControls(!!activeRunId);
    updateComposerStatus();
  }
}
