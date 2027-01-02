// Shared interaction state for chat, scanning and conversation navigation.
const pendingMessages = [];
let queueDraining = false;
let dispatchBusy = false, chatRequestActive = false, scanStarting = false, quickToolBusy = false;
let activeAccountTurn = false;
let chatMode = 'agent';
let sandboxMode = 'workspace';
let sandboxStatusCache = null;
const SANDBOX_MODES_META = [
  { id: 'chat_only', zh: '纯对话', en: 'Chat Only', chatMode: 'ask', scopeZh: '禁止文件 · 仅模型服务 · 禁止桌面', scopeEn: 'No files · Model API only · No desktop' },
  { id: 'read_only', zh: '只读', en: 'Read Only', chatMode: 'plan', scopeZh: '指定范围只读 · 网络受限 · 禁止桌面', scopeEn: 'Scoped read · Restricted net · No desktop' },
  { id: 'workspace', zh: '工作区', en: 'Workspace', chatMode: 'agent', scopeZh: '工作区内读写 · 网络按需审批 · 禁止桌面', scopeEn: 'Workspace RW · Net approval · No desktop' },
  { id: 'office', zh: '办公', en: 'Office', chatMode: 'agent', scopeZh: '已选文档副本优先 · 网络审批 · 指定应用', scopeEn: 'Copy-first docs · Net approval · Scoped app' },
  { id: 'computer_use', zh: 'Computer Use', en: 'Computer Use', chatMode: 'agent', scopeZh: '逐项授权 · 网络受限 · 指定应用', scopeEn: 'Per-item approval · Restricted net · Scoped app' },
  { id: 'isolated', zh: '隔离环境', en: 'Isolated', chatMode: 'agent', scopeZh: '临时工作区 · 默认关闭网络 · 隔离桌面', scopeEn: 'Temp workspace · Net off · Isolated desktop' },
];
try {
  const savedMode = typeof localStorage !== 'undefined' ? localStorage.getItem('ccode.chat_mode') : null;
  if (savedMode && ['agent', 'plan', 'ask'].includes(savedMode)) chatMode = savedMode;
  const savedSb = typeof localStorage !== 'undefined' ? localStorage.getItem('ccode.sandbox_mode') : null;
  if (savedSb && SANDBOX_MODES_META.some(m => m.id === savedSb)) sandboxMode = savedSb;
} catch {}

function getSandboxMode() { return sandboxMode; }
function updateSandboxButton(status = sandboxStatusCache) {
  const btn = typeof $ === 'function' ? $('composerSandboxBtn') : null;
  const lbl = typeof $ === 'function' ? $('composerSandboxLabel') : null;
  if (!btn || !lbl) return;
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const failClosed = !!status?.fail_closed;
  const effMode = failClosed ? 'chat_only' : (status?.mode || sandboxMode || 'workspace');
  const meta = SANDBOX_MODES_META.find(m => m.id === effMode) || SANDBOX_MODES_META[2];
  btn.dataset.sandbox = failClosed ? 'fail_closed' : effMode;
  btn.classList.toggle('is-fail-closed', failClosed);
  lbl.textContent = failClosed ? (zh ? '沙箱封闭' : 'Fail-Closed') : (zh ? meta.zh : meta.en);
  const scopeText = status?.effective_scope
    ? (zh
      ? `${status.effective_scope.file_access_zh} · ${status.effective_scope.network_zh} · ${status.effective_scope.desktop_zh}`
      : `${status.effective_scope.file_access} · ${status.effective_scope.network} · ${status.effective_scope.desktop}`)
    : (zh ? meta.scopeZh : meta.scopeEn);
  btn.title = (zh ? '沙箱隔离范围：' : 'Sandbox scope: ') + scopeText;
}

async function setSandboxMode(nextMode, silent = false) {
  const meta = SANDBOX_MODES_META.find(m => m.id === nextMode);
  if (!meta) return;
  const cid = nextMode === 'computer_use' ? ensureConversationId() :
    (typeof conversationId === 'string' && conversationId ? conversationId : 'default');
  try {
    if (typeof fetch === 'function') {
      const res = await fetch('/api/sandbox/mode', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ conversation_id: cid, mode: nextMode }),
      });
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        if (typeof toast === 'function') toast(d.detail || '切换沙箱模式失败', 'err');
        await refreshSandboxStatus(cid);
        return;
      }
      const data = await res.json();
      if (data.status) sandboxStatusCache = data.status;
    }
  } catch {}
  sandboxMode = nextMode;
  try { localStorage.setItem('ccode.sandbox_mode', sandboxMode); } catch {}
  if (meta.chatMode && meta.chatMode !== chatMode) setChatMode(meta.chatMode, true);
  updateSandboxButton(sandboxStatusCache);
  if (!silent && typeof toast === 'function') {
    const zh = typeof lang === 'undefined' || lang === 'zh';
    toast(zh ? `沙箱模式：${meta.zh}（${meta.scopeZh}）` : `Sandbox: ${meta.en} (${meta.scopeEn})`, 'inf');
  }
  window.ccodeRefreshRuntimeCapabilities?.();
  if (nextMode === 'computer_use' && !silent) window.ccodeShowComputer?.();
}

function syncAutoSandboxMode(nextMode, announce = false) {
  const meta = SANDBOX_MODES_META.find(m => m.id === nextMode);
  if (!meta) return;
  const changed = sandboxMode !== nextMode;
  sandboxMode = nextMode;
  try { localStorage.setItem('ccode.sandbox_mode', sandboxMode); } catch {}
  if (sandboxStatusCache && typeof sandboxStatusCache === 'object') {
    sandboxStatusCache = { ...sandboxStatusCache, mode: nextMode };
  }
  updateSandboxButton(sandboxStatusCache);
  if (announce && changed && typeof toast === 'function') {
    const zh = typeof lang === 'undefined' || lang === 'zh';
    toast(zh ? `已自动切换至 ${meta.zh} 操控桌面` : `Auto-switched to ${meta.en}`, 'inf');
  }
}
globalThis.ccodeSyncAutoSandboxMode = syncAutoSandboxMode;

async function refreshSandboxStatus(cid) {
  const targetCid = cid || (typeof conversationId === 'string' && conversationId ? conversationId : '');
  if (typeof fetch !== 'function') return null;
  try {
    const qs = targetCid ? ('?conversation_id=' + encodeURIComponent(targetCid)) : '';
    const res = await fetch('/api/sandbox/status' + qs);
    if (!res.ok) return null;
    const data = await res.json();
    sandboxStatusCache = data;
    if (data.fail_closed) sandboxMode = 'chat_only';
    updateSandboxButton(data);
    return data;
  } catch {
    return null;
  }
}

function renderSandboxPopover(status, backups = []) {
  const pop = typeof $ === 'function' ? $('composerSandboxPop') : null;
  if (!pop) return;
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const failClosed = !!status?.fail_closed;
  const activeMode = failClosed ? 'chat_only' : (status?.mode || sandboxMode || 'workspace');
  const plat = status?.platform_isolation || {};
  const cred = status?.credential_isolation || {};
  const scope = status?.effective_scope || {};
  const roots = Array.isArray(scope.authorized_roots) ? scope.authorized_roots : [];
  const netGrants = Array.isArray(scope.network_grants) ? scope.network_grants : [];
  const escFn = typeof esc === 'function' ? esc : (s => String(s ?? ''));

  const modeRows = SANDBOX_MODES_META.map(m => {
    const active = m.id === activeMode;
    const disabled = failClosed && m.id !== 'chat_only';
    return `<button type="button" class="sb-mode-opt${active ? ' is-active' : ''}" data-sb-mode="${m.id}"${disabled ? ' disabled' : ''}>` +
      `<span class="sb-mode-name">${escFn(zh ? m.zh : m.en)}</span>` +
      `<span class="sb-mode-desc">${escFn(zh ? m.scopeZh : m.scopeEn)}</span>` +
      `</button>`;
  }).join('');

  const banner = failClosed
    ? `<div class="sb-fail-banner">${escFn(zh ? '隔离初始化失败，已停止受限操作，仅保留纯聊天：' : 'Sandbox init failed (fail-closed, chat only): ')}${escFn(status?.init_error || '')}</div>`
    : '';

  const mechLabel = plat.os_sandbox_mechanism === 'macos_seatbelt_and_rlimit' ? 'macOS Seatbelt + rlimit'
    : plat.os_sandbox_mechanism === 'windows_job_object' ? 'Windows Job Objects'
    : (plat.os_sandbox_mechanism || 'POSIX rlimit');
  const credLabel = cred.backend === 'macos_keychain' ? 'macOS Keychain'
    : cred.backend === 'windows_dpapi' ? 'Windows DPAPI'
    : '0600 Local Vault';

  const bakRows = (backups || []).slice(0, 3).map(b => {
    const shortPath = String(b.original_path || '').split(/[\\/]/).slice(-2).join('/');
    return `<div class="sb-bak-row"><span title="${escFn(b.original_path)}">${escFn(shortPath)}</span>` +
      `<button type="button" class="sb-mini-btn" data-sb-restore="${escFn(b.backup_id)}">${zh ? '恢复' : 'Restore'}</button></div>`;
  }).join('');

  pop.innerHTML =
    `<div class="sb-pop-hdr"><strong>${zh ? '沙箱隔离与权限模式' : 'Sandbox Isolation & Modes'}</strong>` +
    `<span class="sb-badge${failClosed ? ' is-err' : ' is-ok'}">${failClosed ? (zh ? '失败封闭' : 'Fail-Closed') : escFn(mechLabel)}</span></div>` +
    banner +
    `<div class="sb-mode-list">${modeRows}</div>` +
    `<div class="sb-scope-box">` +
    `<div><span>${zh ? '生效边界' : 'Scope'}</span><strong>${escFn(zh ? (scope.file_access_zh || '--') + ' · ' + (scope.network_zh || '--') : (scope.file_access || '--') + ' · ' + (scope.network || '--'))}</strong></div>` +
    `<div><span>${zh ? '凭证隔离' : 'Credentials'}</span><strong>${escFn(credLabel)}</strong></div>` +
    `<div><span>${zh ? '授权目录 / 网络' : 'Dirs / Net Grants'}</span><strong>${roots.length} / ${netGrants.length}</strong></div>` +
    `</div>` +
    (bakRows ? `<div class="sb-bak-sec"><div class="sb-bak-title">${zh ? '最近修改前备份' : 'Pre-edit Backups'}</div>${bakRows}</div>` : '') +
    `<div class="sb-pop-foot">` +
    `<button type="button" class="sb-mini-btn" id="sbRevokeAllBtn">${zh ? '撤销临时授权' : 'Revoke Temp Grants'}</button>` +
    `<button type="button" class="sb-mini-btn" id="sbCloseBtn">${zh ? '关闭' : 'Close'}</button>` +
    `</div>`;

  pop.querySelectorAll('[data-sb-mode]').forEach(btn => {
    btn.addEventListener('click', async () => {
      await setSandboxMode(btn.dataset.sbMode);
      pop.hidden = true;
      const trigger = $('composerSandboxBtn');
      if (trigger) trigger.setAttribute('aria-expanded', 'false');
    });
  });
  pop.querySelectorAll('[data-sb-restore]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const bid = btn.dataset.sbRestore;
      const cid = typeof conversationId === 'string' && conversationId ? conversationId : null;
      try {
        const r = await fetch('/api/sandbox/backups/' + encodeURIComponent(bid) + '/restore', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ conversation_id: cid }),
        });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || '恢复失败');
        toast?.(zh ? '已从备份恢复文件' : 'File restored from backup', 'ok');
        const st = await refreshSandboxStatus(cid);
        renderSandboxPopover(st, backups);
      } catch (e) {
        toast?.(e.message || '恢复失败', 'err');
      }
    });
  });
  pop.querySelector('#sbRevokeAllBtn')?.addEventListener('click', async () => {
    const cid = typeof conversationId === 'string' && conversationId ? conversationId : 'default';
    try {
      await fetch('/api/sandbox/grants/revoke', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ conversation_id: cid, reason: 'user_revoke' }),
      });
      toast?.(zh ? '已撤销本会话全部临时授权' : 'Revoked all temporary grants', 'ok');
      const st = await refreshSandboxStatus(cid);
      void refreshComposerPermissions?.(cid);
      renderSandboxPopover(st, backups);
    } catch {}
  });
  pop.querySelector('#sbCloseBtn')?.addEventListener('click', () => {
    pop.hidden = true;
    const trigger = $('composerSandboxBtn');
    if (trigger) trigger.setAttribute('aria-expanded', 'false');
  });
}

if (typeof document !== 'undefined') {
  document.addEventListener('DOMContentLoaded', () => {
    updateSandboxButton();
    void refreshSandboxStatus();
    const btn = $('composerSandboxBtn');
    const pop = $('composerSandboxPop');
    if (btn && pop) {
      btn.addEventListener('click', async (ev) => {
        ev.stopPropagation();
        const willOpen = pop.hidden;
        if (!willOpen) {
          pop.hidden = true;
          btn.setAttribute('aria-expanded', 'false');
          return;
        }
        const cid = typeof conversationId === 'string' && conversationId ? conversationId : '';
        const [st, bakRes] = await Promise.all([
          refreshSandboxStatus(cid),
          fetch('/api/sandbox/backups' + (cid ? ('?conversation_id=' + encodeURIComponent(cid) + '&limit=5') : '?limit=5'))
            .then(r => r.ok ? r.json() : { backups: [] })
            .catch(() => ({ backups: [] })),
        ]);
        renderSandboxPopover(st, bakRes.backups || []);
        pop.hidden = false;
        btn.setAttribute('aria-expanded', 'true');
      });
      document.addEventListener('click', (ev) => {
        if (!pop.hidden && !pop.contains(ev.target) && !btn.contains(ev.target)) {
          pop.hidden = true;
          btn.setAttribute('aria-expanded', 'false');
        }
      });
    }
  });
}

globalThis.ccodeGetSandboxMode = getSandboxMode;
globalThis.ccodeSetSandboxMode = setSandboxMode;
globalThis.ccodeRefreshSandboxStatus = refreshSandboxStatus;
globalThis.ccodeRenderSandboxPopover = renderSandboxPopover;

function getChatMode() { return chatMode; }
function setChatMode(next, silent = false) {
  if (!['agent', 'plan', 'ask'].includes(next)) return;
  chatMode = next;
  try { localStorage.setItem('ccode.chat_mode', chatMode); } catch {}
  renderChatMode(silent);
}

function renderChatMode(silent) {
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
    agent: zh ? '描述任务，输入 @ 引用文件，/ 查看命令' : 'Describe a task, @ a file or type / for commands',
    plan: zh ? '规划模式：描述需求，ccode 先只读调研并输出方案，批准后再执行…' : 'Plan mode: describe your task for a read-only plan before editing…',
    ask: zh ? '快速问答：直接交流与解释，不调用本地工具…' : 'Ask mode: fast direct chat without tool calls…',
  };
  const account = typeof selectedProvider !== 'undefined' && ['codex','antigravity','claude'].includes(selectedProvider);
  if (account) {
    labels.agent = zh ? '自动 · 需确认' : 'Agent · Ask';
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
let turnCancelledByUser = false;
async function drainFollowups() {
  if (queueDraining || isChatBusy() || turnCancelledByUser) return;
  queueDraining=true;
  try {
    while (!isChatBusy() && !turnCancelledByUser && pendingMessages.length) {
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
  const provider = /^\/api\/(codex|antigravity|claude)\//.exec(url)?.[1];
  if (provider && typeof profileHeaders === 'function')
    options = {...options, headers:{...options?.headers,...profileHeaders(provider)}};
  const r = await fetch(url, options);
  const d = await readResponseJson(r);
  if (!r.ok) throw new Error(typeof d.detail === 'string' ? d.detail : ('HTTP ' + r.status));
  return d;
}
async function stopActiveTask() {
  if (chatRequestActive && conversationId) {
    turnCancelledByUser = true;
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
  if (selectedProvider === 'ollama' || ['codex','antigravity','claude'].includes(selectedProvider)) return selectedModel;
  return $('modelCustom').value || selectedModel;
}

async function sendMessage() {
  const rawText = $('userInput').value.trim();
  let msg = rawText;
  let mediaOnly = false;
  if (!msg) {
    const media = typeof globalThis.ccodeGetComposerMediaItems === 'function' ? globalThis.ccodeGetComposerMediaItems() : [];
    if (!media.length) return;
    mediaOnly = true;
    const hasVideo = media.some(m => m.kind === 'video');
    const hasImage = media.some(m => m.kind === 'image');
    const hasAudio = media.some(m => m.kind === 'audio');
    if (hasAudio && !hasVideo && !hasImage) {
      msg = lang === 'zh' ? '请听这段音频并总结核心内容。' : 'Please listen to and summarize this audio.';
    } else if (hasVideo && hasImage) {
      msg = lang === 'zh' ? '请查看并分析这些图片和视频的内容。' : 'Please inspect and analyze these images and videos.';
    } else if (hasVideo) {
      msg = lang === 'zh' ? '请观看并总结这段视频的内容。' : 'Please watch and summarize this video.';
    } else {
      msg = media.length > 1
        ? (lang === 'zh' ? '请查看并分析这些图片的内容。' : 'Please inspect and analyze these images.')
        : (lang === 'zh' ? '请查看并描述这张图片的内容。' : 'Please inspect and describe this image.');
    }
  }
  await submitMessage(msg, mediaOnly ? { displayText: '' } : {});
}

// Shared by sendMessage() and 重新生成 (regenerateLast) — one path for turning
// a user message into a full turn.
function pendingSendScope() {
  return JSON.stringify([conversationId, globalThis.ccodeFolderPath?.() || '', chatMode,
    queuedAttachment(), $('userInput').value, typeof threadNavigation === 'number' ? threadNavigation : null]);
}

async function submitMessage(msg, options = {}) {
  if (!options.queued) turnCancelledByUser = false;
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
  // Non-blocking send: if a cached model is already selected, NEVER wait on account/quota bootstrap.
  // Only await bootstrap when NO model is known at all, bounded by a short timeout cap.
  if (boot && !getModel() && !msg.startsWith('/') && !isChatBusy()) {
    if (boot.waitingForSend) return;
    const scope = pendingSendScope(), version = modelLoadVersion;
    boot.waitingForSend = true;
    toast(codexText('正在连接账号，模型就绪后发送','Connecting. Sending when ready.'), 'inf');
    let capTimer;
    try {
      const racers = [boot.ready, boot.promise.catch(() => {})];
      if (typeof setTimeout === 'function') {
        racers.push(new Promise(resolve => { capTimer = setTimeout(resolve, 4000); }));
      }
      await Promise.race(racers);
    } finally {
      if (capTimer && typeof clearTimeout === 'function') clearTimeout(capTimer);
      boot.waitingForSend = false;
    }
    if (version !== modelLoadVersion || scope !== pendingSendScope()) {
      toast(codexText('对话或附件已变化，请重新确认发送','Chat or attachment changed. Review before sending.'), 'inf');
      return;
    }
  }
  if (typeof selectedProvider !== 'undefined' && selectedProvider === 'codex' && codexAccountData?.blocked) {
    const resetDue = codexAccountData.limits?.some(w => w.resetsAt && w.resetsAt * 1000 <= Date.now());
    if (resetDue || Date.now() - codexCheckedAt > 30000) {
      // Refresh quota asynchronously in background; never block foreground send.
      void refreshCodexLimits();
    }
    if (!resetDue && codexAccountData?.blocked) {
      toast(codexLimitNotice(), 'inf');
      return;
    }
  }
  if (typeof selectedProvider !== 'undefined' && selectedProvider === 'claude' && typeof claudeAccountData !== 'undefined' && claudeAccountData?.blocked) {
    const resetDue = claudeAccountData.limits?.some(w => w.resetsAt && w.resetsAt * 1000 <= Date.now());
    if (resetDue || Date.now() - claudeCheckedAt > 30000) {
      // Refresh quota asynchronously in background; never block foreground send.
      void refreshClaudeUsage();
    }
    if (!resetDue && claudeAccountData?.blocked) {
      toast(claudeLimitNotice(), 'inf');
      return;
    }
  }
  if (isChatBusy()) {
    if ((chatRequestActive || activeRunId || dispatchBusy) && !msg.startsWith('/')) enqueueFollowup(msg);
    else toast(busyMessage(),'inf');
    return;
  }
  if (typeof selectedProvider !== 'undefined' && ['codex','antigravity','claude'].includes(selectedProvider)) {
    if (!getModel()) {
      openSettings('providerSelect');
      const statusId = selectedProvider === 'codex' ? 'codexStatus' : selectedProvider === 'claude' ? 'claudeStatus' : 'agyStatus';
      toast($(statusId)?.textContent || codexText('请先登录账号','Sign in first'), 'inf');
      return;
    }
    const activeKind = selectedFileId && typeof uploadedFiles !== 'undefined' && uploadedFiles[selectedFileId]
      ? (typeof fileKind === 'function' ? fileKind(uploadedFiles[selectedFileId]) : null)
      : null;
    const isMediaAttachment = activeKind === 'image' || activeKind === 'video' || activeKind === 'audio'
      || (typeof globalThis.ccodeGetComposerMediaItems === 'function' && globalThis.ccodeGetComposerMediaItems().length > 0);
    if ((selectedFileId && !isMediaAttachment && !window.ccodeOffice?.supports(uploadedFiles[selectedFileId])) || options.resumeTaskId) {
      toast(lang === 'zh' ? '请使用图片、视频或 Word (.docx)、Excel、PDF、PPTX、CSV、TSV。' : 'Use images, videos, or DOCX, XLSX, XLS, PDF, PPTX, CSV, TSV.', 'inf');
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
  const turnMedia = typeof globalThis.ccodeGetComposerMediaItems === 'function' ? globalThis.ccodeGetComposerMediaItems() : [];
  const turnMediaIds = turnMedia.map(m => m.file_id).filter(Boolean);
  const turnFileId = selectedFileId;
  if (!options.queued && !options.preserveDraft) {
    $('userInput').value = '';
    hideSlashMenu();
    autosizeComposer();
    if (turnMediaIds.length && typeof globalThis.ccodeClearComposerMedia === 'function') {
      globalThis.ccodeClearComposerMedia();
    }
  }
  updateComposerStatus();
  $('sendBtn').disabled = true;
  globalThis.CcodeHistoryPages?.returnLatest();
  const recovery = /^@computer (继续任务|重新查看结果) [0-9a-f]{24}$/.exec(msg);
  const localSecret = /^(?:@computer|@电脑操控)|(?:填写|输入|键入|type\s)/i.test(msg)
    && /密码|口令|验证码|密钥|令牌|password|passcode|secret|bearer\s|api[_ -]?key|sk-[\w-]{10,}/i.test(msg);
  const bubbleText = localSecret ? '已隐藏敏感桌面指令'
    : recovery ? recovery[1] : options.displayText !== undefined ? options.displayText : msg;
  addChat('user', bubbleText, null, turnMedia.length ? { media: turnMedia } : undefined);
  beginTurn();
  try {
    const nextOpts = { ...options, mediaIds: turnMediaIds, fileId: turnFileId };
    if (options.resumeTaskId) await sendToLLM(msg, getModel(), true, nextOpts);
    else await dispatchMessage(msg, nextOpts);
  } finally {
    dispatchBusy = false;
    endTurn();
    globalThis.CcodeHistoryPages?.refresh();
    scheduleFollowups();
    const inp = $('userInput');
    if (inp) { inp.focus(); updateComposerStatus(); }
  }
}

const CC_HAND_SVG = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M18 11V6a2 2 0 0 0-4 0v4"/><path d="M14 10V4a2 2 0 0 0-4 0v6"/><path d="M10 10.5V6a2 2 0 0 0-4 0v8"/><path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15"/></svg>';
const CC_FOLDER_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7V5h6l2 2h10v12H3Z"/></svg>';
const CC_SHIELD_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>';
const CC_APP_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 9h6v6"/><path d="M15 9l-6 6"/></svg>';
const CC_TERM_SVG = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>';
const CC_CHEVRON_SVG = '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>';

function setSidebarApprovalBadge(active) {
  if (typeof document === 'undefined' || typeof document.querySelectorAll !== 'function') return;
  document.querySelectorAll('.thread-approval-pill').forEach(el => el.remove());
  document.querySelectorAll('.thread-item.needs-approval').forEach(el => el.classList.remove('needs-approval'));
  if (!active) return;
  const activeRow = document.querySelector('#pinnedList .thread-item.active, #threadList .thread-item.active');
  if (!activeRow) return;
  activeRow.classList.add('needs-approval');
  const pill = document.createElement('span');
  pill.className = 'thread-approval-pill';
  pill.textContent = lang === 'zh' ? '待授权' : 'Needs approval';
  activeRow.appendChild(pill);
}

let _activeApprovalDockAbort = null;

function showComposerApprovalDock(config) {
  const dock = typeof document !== 'undefined' && typeof document.getElementById === 'function'
    ? document.getElementById('composerApprovalDock')
    : null;
  const inputArea = typeof document !== 'undefined' && typeof document.getElementById === 'function'
    ? document.getElementById('inputArea')
    : null;
  if (!dock || !inputArea) return null;

  if (typeof _activeApprovalDockAbort === 'function') {
    _activeApprovalDockAbort();
    _activeApprovalDockAbort = null;
  }

  const zh = lang === 'zh';
  const totalSec = Number(config.timeoutSec || 0);
  const canRemember = Boolean(config.rememberLabel);
  const extraOpt = config.extraOption || null;
  const hasMenu = Boolean(canRemember || extraOpt);

  const card = document.createElement('section');
  card.className = 'cc-dock-card';
  card.tabIndex = -1;
  card.setAttribute('role', 'region');
  card.setAttribute('aria-live', 'polite');
  card.setAttribute('aria-label', config.ariaLabel || (zh ? '权限请求' : 'Permissions'));

  // Row 1: Compact Codex header (icon + eyebrow + optional badge + quiet timer)
  const eyebrow = document.createElement('div');
  eyebrow.className = 'cc-dock-eyebrow';
  const eyeLeft = document.createElement('span');
  eyeLeft.className = 'cc-dock-eyebrow-left';
  const eyeIcon = document.createElement('span');
  eyeIcon.className = 'cc-dock-eyebrow-ico';
  eyeIcon.setAttribute('aria-hidden', 'true');
  eyeIcon.innerHTML = config.eyebrowIcon || CC_HAND_SVG;
  const eyeTxt = document.createElement('span');
  eyeTxt.textContent = config.eyebrow || (zh ? '权限请求' : 'Permissions');
  eyeLeft.append(eyeIcon, eyeTxt);
  if (config.badge) {
    const badgeEl = document.createElement('span');
    badgeEl.className = 'cc-dock-badge';
    badgeEl.textContent = config.badge;
    eyeLeft.append(badgeEl);
  }
  eyebrow.append(eyeLeft);

  let timerEl = null;
  if (totalSec > 0) {
    timerEl = document.createElement('span');
    timerEl.className = 'cc-dock-timer';
    timerEl.textContent = `${totalSec}s`;
    eyebrow.append(timerEl);
  }

  // Row 2: Crisp 1-line headline (short inline tokens stay inline; long commands move to dedicated code block)
  let commandText = String(config.command || '').trim();
  const headline = document.createElement('div');
  headline.className = 'cc-dock-headline';
  for (const part of (config.headlineParts || [])) {
    if (part.target != null) {
      const targetStr = String(part.target);
      if (!commandText && part.mono && (targetStr.length > 44 || targetStr.includes('\n'))) {
        commandText = targetStr;
        continue;
      }
      const chip = document.createElement('span');
      chip.className = 'cc-dock-target' + (part.mono ? ' is-mono' : '');
      if (part.icon) {
        const ic = document.createElement('span');
        ic.className = 'cc-dock-target-ico';
        ic.setAttribute('aria-hidden', 'true');
        ic.innerHTML = part.icon;
        chip.append(ic);
      }
      const lbl = document.createElement('span');
      lbl.textContent = targetStr;
      chip.append(lbl);
      headline.append(chip);
    } else if (part.text) {
      headline.append(document.createTextNode(part.text));
    }
  }

  // Row 3: Purpose / explanation right under the headline
  const sub = document.createElement('p');
  sub.className = 'cc-dock-sub';
  sub.textContent = config.subtitle || '';

  // Optional Row 3b: Dedicated Codex-style terminal command block (never crammed inline before an orphan "？")
  let cmdBox = null;
  if (commandText) {
    cmdBox = document.createElement('div');
    cmdBox.className = 'cc-dock-cmd-box';

    const cmdBar = document.createElement('div');
    cmdBar.className = 'cc-dock-cmd-bar';
    const cmdLabel = document.createElement('span');
    cmdLabel.className = 'cc-dock-cmd-label';
    cmdLabel.innerHTML =
      '<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>' +
      '<span>' + (config.commandLabel || (zh ? '终端命令' : 'Shell command')) + '</span>';
    const copyCmdBtn = document.createElement('button');
    copyCmdBtn.type = 'button';
    copyCmdBtn.className = 'cc-dock-cmd-copy';
    copyCmdBtn.textContent = zh ? '复制' : 'Copy';
    copyCmdBtn.onclick = () => {
      try {
        navigator?.clipboard?.writeText?.(commandText);
        copyCmdBtn.textContent = zh ? '已复制' : 'Copied';
        setTimeout(() => { copyCmdBtn.textContent = zh ? '复制' : 'Copy'; }, 1400);
      } catch {}
    };
    cmdBar.append(cmdLabel, copyCmdBtn);

    const cmdPre = document.createElement('pre');
    cmdPre.className = 'cc-dock-cmd-code';
    const cmdCode = document.createElement('code');
    cmdCode.textContent = commandText;
    cmdPre.append(cmdCode);

    cmdBox.append(cmdBar, cmdPre);
  }

  // Row 4: Balanced Codex footer (quiet keyboard hint on left + crisp pill actions on right)
  const actions = document.createElement('div');
  actions.className = 'cc-dock-actions';
  const footHint = document.createElement('span');
  footHint.className = 'cc-dock-foot-hint';
  footHint.textContent = canRemember
    ? (zh ? 'Enter 允许一次 · Shift+Enter 本会话记住 · Esc 拒绝' : 'Enter once · Shift+Enter remember · Esc deny')
    : (zh ? 'Enter 允许一次 · Esc 拒绝' : 'Enter allow · Esc deny');
  const btnRow = document.createElement('div');
  btnRow.className = 'cc-dock-btn-row';

  let settled = false;
  let menuOpen = false;
  let remaining = totalSec;
  let timeoutId = 0;
  let tickId = 0;

  const setMenuOpen = (open) => {
    menuOpen = Boolean(open && splitMenu);
    if (splitMenu) splitMenu.hidden = !menuOpen;
    if (caretBtn) caretBtn.setAttribute('aria-expanded', menuOpen ? 'true' : 'false');
  };

  const cleanup = () => {
    if (timeoutId) { clearTimeout(timeoutId); timeoutId = 0; }
    if (tickId) { clearInterval(tickId); tickId = 0; }
    config.signal?.removeEventListener('abort', onAbort);
    document.removeEventListener?.('keydown', onGlobalKey, true);
    document.removeEventListener?.('click', onDocClick, true);
    dock.replaceChildren();
    dock.hidden = true;
    inputArea.classList.remove('has-approval');
    setSidebarApprovalBadge(false);
    if (_activeApprovalDockAbort === onAbort) _activeApprovalDockAbort = null;
  };

  const decide = (allow, remember = false, reason = 'user', decisionScope = 'once') => {
    if (settled) return;
    settled = true;
    setMenuOpen(false);
    cleanup();
    config.onDecide?.(Boolean(allow), Boolean(allow && remember && (canRemember || decisionScope === 'session_all')), reason, decisionScope);
  };

  const onAbort = () => decide(false, false, 'abort', 'once');

  const denyBtn = document.createElement('button');
  denyBtn.type = 'button';
  denyBtn.className = 'cc-pill-deny';
  denyBtn.innerHTML = (zh ? '拒绝' : 'Deny') + ' <span class="cc-pill-hint">Esc</span>';
  denyBtn.onclick = () => decide(false, false, 'user', 'once');

  const splitWrap = document.createElement('div');
  splitWrap.className = 'cc-pill-split-wrap';

  const splitPill = document.createElement('div');
  splitPill.className = 'cc-pill-split' + (hasMenu ? ' has-caret' : '');

  const mainBtn = document.createElement('button');
  mainBtn.type = 'button';
  mainBtn.className = 'cc-pill-main';
  mainBtn.innerHTML = (config.allowOnceLabel || (zh ? '允许一次' : 'Allow once')) + ' <span class="cc-pill-enter" aria-hidden="true">↵</span>';
  mainBtn.onclick = () => decide(true, false, 'user', 'once');
  splitPill.append(mainBtn);

  let caretBtn = null;
  let splitMenu = null;
  if (hasMenu) {
    caretBtn = document.createElement('button');
    caretBtn.type = 'button';
    caretBtn.className = 'cc-pill-caret';
    caretBtn.setAttribute('aria-haspopup', 'menu');
    caretBtn.setAttribute('aria-expanded', 'false');
    caretBtn.setAttribute('aria-label', zh ? '更多授权选项' : 'More approval options');
    caretBtn.innerHTML = CC_CHEVRON_SVG;
    caretBtn.onclick = (e) => {
      e.stopPropagation();
      setMenuOpen(!menuOpen);
    };
    splitPill.append(caretBtn);

    splitMenu = document.createElement('div');
    splitMenu.className = 'cc-split-menu';
    splitMenu.setAttribute('role', 'menu');
    splitMenu.hidden = true;

    const optOnce = document.createElement('button');
    optOnce.type = 'button';
    optOnce.className = 'cc-split-item';
    optOnce.setAttribute('role', 'menuitem');
    optOnce.innerHTML =
      '<span class="cc-split-item-copy"><strong>' + (config.allowOnceLabel || (zh ? '允许一次' : 'Allow once')) + '</strong>' +
      '<span>' + (zh ? '仅放行本次请求' : 'Allow this single request') + '</span></span>' +
      '<span class="cc-split-item-key">↵</span>';
    optOnce.onclick = () => decide(true, false, 'user', 'once');
    splitMenu.append(optOnce);

    if (canRemember) {
      const optRem = document.createElement('button');
      optRem.type = 'button';
      optRem.className = 'cc-split-item';
      optRem.setAttribute('role', 'menuitem');
      const remTitle = document.createElement('strong');
      remTitle.textContent = config.rememberLabel;
      const remSub = document.createElement('span');
      remSub.textContent = config.rememberSub || (zh ? '仅在当前对话内自动允许，随时可撤销' : 'Auto-allow in this chat · revocable anytime');
      const remCopy = document.createElement('span');
      remCopy.className = 'cc-split-item-copy';
      remCopy.append(remTitle, remSub);
      const remKey = document.createElement('span');
      remKey.className = 'cc-split-item-key';
      remKey.textContent = '⇧↵';
      optRem.append(remCopy, remKey);
      optRem.onclick = () => decide(true, true, 'user', 'item');
      splitMenu.append(optRem);
    }

    if (extraOpt) {
      const optExtra = document.createElement('button');
      optExtra.type = 'button';
      optExtra.className = 'cc-split-item is-extra';
      optExtra.setAttribute('role', 'menuitem');
      const exTitle = document.createElement('strong');
      exTitle.textContent = extraOpt.label;
      const exSub = document.createElement('span');
      exSub.textContent = extraOpt.sub || '';
      const exCopy = document.createElement('span');
      exCopy.className = 'cc-split-item-copy';
      exCopy.append(exTitle, exSub);
      optExtra.append(exCopy);
      optExtra.onclick = () => decide(true, true, 'user', extraOpt.value || 'session_all');
      splitMenu.append(optExtra);
    }

    splitWrap.append(splitMenu);
  }

  splitWrap.append(splitPill);
  btnRow.append(denyBtn, splitWrap);
  actions.append(footHint, btnRow);

  const onDocClick = (e) => {
    if (menuOpen && !splitWrap.contains(e.target)) setMenuOpen(false);
  };
  const onGlobalKey = (e) => {
    if (settled) return;
    const tag = String(e.target?.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || e.target?.isContentEditable) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      if (menuOpen) { setMenuOpen(false); return; }
      decide(false, false, 'user', 'once');
    } else if (e.key === 'Enter' && e.shiftKey && canRemember && !e.metaKey && !e.ctrlKey && !e.altKey) {
      e.preventDefault();
      e.stopPropagation();
      decide(true, true, 'user', 'item');
    } else if (e.key === 'Enter' && !e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey) {
      e.preventDefault();
      e.stopPropagation();
      decide(true, false, 'user', 'once');
    }
  };

  if (totalSec > 0) {
    timeoutId = setTimeout(() => decide(false, false, 'timeout', 'once'), totalSec * 1000);
    tickId = setInterval(() => {
      remaining = Math.max(0, remaining - 1);
      if (timerEl) {
        timerEl.textContent = `${remaining}s`;
        timerEl.classList.toggle('is-urgent', remaining <= 15);
      }
    }, 1000);
  }

  document.addEventListener?.('keydown', onGlobalKey, true);
  document.addEventListener?.('click', onDocClick, true);
  config.signal?.addEventListener('abort', onAbort, { once: true });

  card.append(eyebrow, headline);
  if (sub.textContent) card.append(sub);
  if (cmdBox) card.append(cmdBox);
  card.append(actions);

  dock.replaceChildren(card);
  dock.hidden = false;
  inputArea.classList.add('has-approval');
  setSidebarApprovalBadge(true);
  _activeApprovalDockAbort = onAbort;
  card.focus?.({ preventScroll: true });

  return { close: onAbort, decide };
}

globalThis.ccodeShowApprovalDock = showComposerApprovalDock;

// Live session permissions pill & popover right on the composer footer
let _permPopBound = false;
async function refreshComposerPermissions(cid = conversationId) {
  if (typeof document === 'undefined' || typeof document.getElementById !== 'function') return;
  const pill = document.getElementById('composerPermPill');
  const pop = document.getElementById('composerPermPop');
  if (!pill || !pop) return;
  if (!_permPopBound) {
    _permPopBound = true;
    pill.addEventListener('click', (e) => {
      e.stopPropagation();
      const willOpen = pop.hidden;
      pop.hidden = !willOpen;
      pill.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
    });
    document.addEventListener('click', (e) => {
      if (!pop.hidden && !pop.contains(e.target) && e.target !== pill && !pill.contains(e.target)) {
        pop.hidden = true;
        pill.setAttribute('aria-expanded', 'false');
      }
    });
  }
  if (!cid || typeof fetch !== 'function') {
    pill.hidden = true;
    pop.hidden = true;
    return;
  }
  try {
    const r = await fetch('/api/chat/' + encodeURIComponent(cid) + '/permissions');
    if (!r.ok) return;
    const data = await r.json();
    const zh = lang === 'zh';
    const readGrants = Array.isArray(data.read_grants) ? data.read_grants : [];
    const termGrants = Array.isArray(data.terminal_grants) ? data.terminal_grants : [];
    const readAll = Boolean(data.read_all);
    const isTrust = data.terminal_policy === 'trust';
    const total = (readAll ? 1 : 0) + readGrants.length + termGrants.length + (isTrust ? 1 : 0);
    if (!total) {
      pill.hidden = true;
      pop.hidden = true;
      return;
    }
    pill.innerHTML = CC_SHIELD_SVG + '<span>' + (zh ? `已授权 ${total}` : `${total} granted`) + '</span>';
    pill.hidden = false;

    pop.innerHTML = '';
    const hdr = document.createElement('div');
    hdr.className = 'cp-perm-pop-hdr';
    const hTitle = document.createElement('strong');
    hTitle.textContent = zh ? '当前对话已记住的权限' : 'Active chat permissions';
    const clearAllBtn = document.createElement('button');
    clearAllBtn.type = 'button';
    clearAllBtn.className = 'cp-perm-clear';
    clearAllBtn.textContent = zh ? '全部撤销' : 'Revoke all';
    clearAllBtn.onclick = async () => {
      await fetch('/api/chat/' + encodeURIComponent(cid) + '/read-grants/revoke', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      await fetch('/api/terminal/revoke-grant', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: cid }) });
      if (isTrust) {
        await fetch('/api/terminal/policy', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: cid, policy: 'safe' }) });
        if ($('termPolicy')) $('termPolicy').value = 'safe';
      }
      pop.hidden = true;
      pill.setAttribute('aria-expanded', 'false');
      await refreshComposerPermissions(cid);
      toast(zh ? '已撤销本会话全部自动授权' : 'All session permissions revoked', 'inf');
    };
    hdr.append(hTitle, clearAllBtn);
    pop.append(hdr);

    const list = document.createElement('div');
    list.className = 'cp-perm-list';
    const addRow = (titleText, subText, onRevoke) => {
      const row = document.createElement('div');
      row.className = 'cp-perm-row';
      const copy = document.createElement('div');
      copy.className = 'cp-perm-row-copy';
      const st = document.createElement('strong');
      st.textContent = titleText;
      const sb = document.createElement('span');
      sb.textContent = subText;
      copy.append(st, sb);
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'cc-revoke-btn';
      btn.textContent = zh ? '撤销' : 'Revoke';
      btn.onclick = async () => {
        btn.disabled = true;
        await onRevoke();
        await refreshComposerPermissions(cid);
      };
      row.append(copy, btn);
      list.append(row);
    };

    if (readAll) {
      addRow(zh ? '全部本机读取' : 'All local reads', zh ? '桌面 / 文稿 / 下载 / 系统 / 项目列表' : 'Desktop, Documents, Downloads, System, Project', async () => {
        await fetch('/api/chat/' + encodeURIComponent(cid) + '/read-grants/revoke', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ grant_key: '*' }),
        });
      });
    }
    for (const item of readGrants) {
      addRow(item.label || item.key, zh ? '本机读取授权' : 'Local read grant', async () => {
        await fetch('/api/chat/' + encodeURIComponent(cid) + '/read-grants/revoke', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ grant_key: item.key }),
        });
      });
    }
    if (isTrust) {
      addRow(zh ? '终端信任模式' : 'Terminal trust mode', zh ? '自动放行常规命令（高危命令仍拦截）' : 'Auto-runs standard commands (denylist active)', async () => {
        await fetch('/api/terminal/policy', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: cid, policy: 'safe' }),
        });
        if ($('termPolicy')) $('termPolicy').value = 'safe';
      });
    }
    for (const pref of termGrants) {
      addRow(zh ? `终端命令：${pref}` : `Terminal: ${pref}`, zh ? '本会话同类命令免询问' : 'Allowed in this session', async () => {
        await fetch('/api/terminal/revoke-grant', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: cid, prefix: pref }),
        });
      });
    }
    pop.append(list);
  } catch {}
}
globalThis.ccodeRefreshPermissions = refreshComposerPermissions;

function renderConsentReceipt(host, { granted = true, expired = false, label = '', verb = '', remembered = false, autoApproved = false, grantKey = '', cid = '' } = {}) {
  if (!host || typeof document === 'undefined') return null;
  const zh = lang === 'zh';
  const card = document.createElement('section');
  card.className = 'chat-consent is-resolved ' +
    (granted ? 'is-allowed' : (expired ? 'is-expired' : 'is-denied')) +
    (remembered || autoApproved ? ' is-remembered' : '');
  const receipt = document.createElement('div');
  receipt.className = 'cc-receipt';
  const iconSpan = document.createElement('span');
  iconSpan.className = 'cc-receipt-mark';
  iconSpan.textContent = granted ? '✓' : (expired ? '⏱' : '✕');
  const txtSpan = document.createElement('span');
  txtSpan.className = 'cc-receipt-text';
  if (autoApproved) {
    txtSpan.textContent = zh
      ? `已按本会话授权自动读取「${label}」`
      : `Auto-allowed in this session: "${label}"`;
  } else if (remembered) {
    txtSpan.textContent = zh
      ? `已允许并在本会话记住${verb}「${label}」`
      : `Allowed & remembered for this session: ${verb} "${label}"`;
  } else if (expired) {
    txtSpan.textContent = zh
      ? `授权超时，已自动拒绝${verb}「${label}」`
      : `Timed out · denied ${verb} "${label}"`;
  } else {
    txtSpan.textContent = granted
      ? (zh ? `已允许本次${verb}「${label}」` : `Allowed once: ${verb} "${label}"`)
      : (zh ? `已拒绝${verb}「${label}」` : `Denied ${verb} "${label}"`);
  }
  receipt.append(iconSpan, txtSpan);
  if (granted && (remembered || autoApproved) && grantKey && cid) {
    const revokeBtn = document.createElement('button');
    revokeBtn.type = 'button';
    revokeBtn.className = 'cc-revoke-btn';
    revokeBtn.textContent = zh ? '撤销记住' : 'Revoke';
    revokeBtn.onclick = async () => {
      revokeBtn.disabled = true;
      try {
        await fetch('/api/chat/' + encodeURIComponent(cid) + '/read-grants/revoke', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ grant_key: grantKey }),
        });
        revokeBtn.textContent = zh ? '已撤销' : 'Revoked';
        revokeBtn.classList.add('is-done');
        toast(zh ? '已撤销本会话自动授权，下次将重新询问' : 'Session grant revoked', 'inf');
      } catch {
        revokeBtn.disabled = false;
        toast(zh ? '撤销失败，请稍后重试' : 'Failed to revoke grant', 'err');
      }
    };
    receipt.append(revokeBtn);
  }
  card.append(receipt);
  host.append(card);
  return card;
}

function confirmLocalApp(name, read, signal, host = $('chatMessages'), options = {}) {
  const returnDetail = Boolean(options && options.returnDetail);
  const emptyResult = returnDetail ? { allow: false, remember: false } : false;
  if (!host || signal?.aborted) return Promise.resolve(emptyResult);
  const scope = [conversationId, selectedProvider, getModel(), queuedAttachment()];
  const zh = lang === 'zh';
  const TOTAL_SEC = 90;
  const canRemember = Boolean(read);
  const grantKey = read?.grantKey || '';
  const activeCid = conversationId || '';
  const verb = !read ? (zh ? '打开' : 'open') : (zh ? '读取' : 'read');
  const ICONS = {
    app: CC_APP_SVG,
    local: CC_SHIELD_SVG,
    share: CC_FOLDER_SVG,
  };

  let badgeText = '';
  let iconSvg = ICONS.share;
  let headingText = '';
  let descText = '';
  let subjectLabel = '';
  let headlineParts = [];
  const metaChips = [];

  if (!read) {
    iconSvg = ICONS.app;
    badgeText = zh ? '本机应用' : 'Local App';
    subjectLabel = name;
    headingText = zh ? `允许打开「${name}」？` : `Open "${name}"?`;
    descText = zh ? '仅启动这一次，不会授予后续窗口控制或输入权限。' : 'Launches this app once without granting further control.';
    headlineParts = zh
      ? [{ text: '允许 ccode 打开本机应用 ' }, { target: name, icon: CC_APP_SVG }, { text: '？' }]
      : [{ text: 'Allow ccode to open ' }, { target: name, icon: CC_APP_SVG }, { text: '?' }];
    metaChips.push(
      [zh ? '目标应用' : 'App', name],
      [zh ? '权限范围' : 'Scope', zh ? '仅本次启动' : 'Single launch'],
    );
  } else if (read.localOnly) {
    iconSvg = ICONS.local;
    badgeText = zh ? '仅限本机' : 'Local Only';
    subjectLabel = read.label;
    headingText = zh ? `允许读取「${read.label}」？` : `Read "${read.label}"?`;
    descText = zh ? '读取结果仅保存在当前本机对话中，不会发送给云端模型。' : 'Results stay in this local conversation and are not sent to any cloud model.';
    headlineParts = zh
      ? [{ text: '允许 ccode 读取本机 ' }, { target: read.label, icon: CC_SHIELD_SVG }, { text: '？' }]
      : [{ text: 'Allow ccode to read ' }, { target: read.label, icon: CC_SHIELD_SVG }, { text: '?' }];
    metaChips.push(
      [zh ? '读取对象' : 'Target', read.label],
      [zh ? '数据去向' : 'Destination', zh ? '仅留在本机' : 'Local chat only'],
    );
  } else {
    iconSvg = ICONS.share;
    badgeText = zh ? '本机读取授权' : 'Permissions';
    subjectLabel = read.label;
    const providerLabel = read.provider === 'codex' ? 'Codex' : read.provider === 'antigravity' ? 'Antigravity' : read.provider === 'claude' ? 'Claude' : (read.provider || '模型');
    const targetModel = [read.provider, read.model].filter(Boolean).join(' · ');
    headingText = zh ? `允许读取「${read.label}」并发送给模型？` : `Read "${read.label}" and share with model?`;
    descText = zh
      ? `仅限本次对话使用（发送至 ${targetModel || providerLabel}）；目录只包含文件名列表，不会上传文件内容。`
      : `Shared for this turn only (${targetModel || providerLabel}). Directories send names only, never file contents.`;
    headlineParts = zh
      ? [{ text: `允许 ${providerLabel} 读取 ` }, { target: read.label, icon: CC_FOLDER_SVG }, { text: '？' }]
      : [{ text: `Allow ${providerLabel} to read ` }, { target: read.label, icon: CC_FOLDER_SVG }, { text: '?' }];
    metaChips.push(
      [zh ? '读取对象' : 'Target', read.label],
      [zh ? '范围' : 'Scope', zh ? '仅本次 · 不含文件内容' : 'Once · Names only'],
      ...(targetModel ? [[zh ? '发送至' : 'Share with', targetModel]] : []),
    );
  }

  // Primary experience: Codex-style bottom composer permission dock!
  const hasDock = typeof document !== 'undefined' && typeof document.getElementById === 'function'
    && Boolean(document.getElementById('composerApprovalDock')) && Boolean(document.getElementById('inputArea'));
  if (hasDock) {
    return new Promise(resolve => {
      showComposerApprovalDock({
        eyebrow: zh ? '权限请求' : 'Permissions',
        ariaLabel: headingText,
        headlineParts,
        subtitle: descText,
        timeoutSec: TOTAL_SEC,
        allowOnceLabel: zh ? '允许一次' : 'Allow once',
        rememberLabel: canRemember ? (zh ? `本会话记住「${subjectLabel}」` : `Always allow "${subjectLabel}" in chat`) : '',
        rememberSub: zh ? '当前对话内自动允许此项，随时可撤销' : 'Auto-allow this item in this chat · revocable anytime',
        extraOption: canRemember ? {
          label: zh ? '本会话允许全部本机读取' : 'Allow all local reads in chat',
          sub: zh ? '当前对话内免重复询问桌面 / 文稿 / 系统 / 项目列表' : 'Skip repeat prompts for local reads in this chat',
          value: 'session_all',
        } : null,
        signal,
        onDecide: (allow, remember, reason, decisionScope) => {
          const sameScope = scope[0] === conversationId && scope[1] === selectedProvider &&
            scope[2] === getModel() && scope[3] === queuedAttachment();
          const granted = Boolean(allow && sameScope);
          const remembered = Boolean(granted && remember && canRemember);
          const effScope = granted ? (decisionScope === 'session_all' ? 'session_all' : (remembered ? 'item' : 'once')) : 'once';
          resolve(returnDetail ? { allow: granted, remember: remembered, scope: effScope } : granted);
        },
      });
    });
  }

  return new Promise(resolve => {
    const card = document.createElement('section');
    card.className = 'chat-consent';
    card.tabIndex = -1;
    card.setAttribute('role', 'region');
    card.setAttribute('aria-live', 'polite');
    card.setAttribute('aria-label', headingText);

    const head = document.createElement('div');
    head.className = 'cc-head';

    const headLeft = document.createElement('div');
    headLeft.className = 'cc-head-left';

    const iconWrap = document.createElement('span');
    iconWrap.className = 'cc-icon';
    iconWrap.setAttribute('aria-hidden', 'true');
    iconWrap.innerHTML = iconSvg;

    const title = document.createElement('strong');
    title.className = 'cc-title';
    title.textContent = headingText;

    headLeft.append(iconWrap, title);

    const topMeta = document.createElement('div');
    topMeta.className = 'cc-top-row';
    const badge = document.createElement('span');
    badge.className = 'cc-badge';
    badge.textContent = badgeText;
    const countdown = document.createElement('span');
    countdown.className = 'cc-timer';
    countdown.textContent = `${TOTAL_SEC}s`;
    topMeta.append(badge, countdown);

    head.append(headLeft, topMeta);

    const metaGrid = document.createElement('div');
    metaGrid.className = 'cc-meta-grid';
    for (const [k, v] of metaChips) {
      const chip = document.createElement('div');
      chip.className = 'cc-chip';
      const kl = document.createElement('span');
      kl.className = 'cc-chip-k';
      kl.textContent = k;
      const vl = document.createElement('span');
      vl.className = 'cc-chip-v';
      vl.textContent = v;
      chip.append(kl, vl);
      metaGrid.append(chip);
    }

    const details = document.createElement('p');
    details.className = 'cc-desc';
    details.textContent = descText;

    const progressTrack = document.createElement('div');
    progressTrack.className = 'cc-progress';
    const progressFill = document.createElement('i');
    progressFill.style.width = '100%';
    progressTrack.append(progressFill);

    const foot = document.createElement('div');
    foot.className = 'cc-foot';
    const kbdHint = document.createElement('span');
    kbdHint.className = 'cc-kbd-hint';
    kbdHint.textContent = canRemember
      ? (zh ? '仅本次或本会话生效，随时可撤销' : 'Scoped to this turn or chat · revocable anytime')
      : (zh ? '仅启动这一次，不授予持续控制权限' : 'Single launch only · no persistent control');

    const actions = document.createElement('div');
    actions.className = 'cc-actions';

    let done = false;
    let remaining = TOTAL_SEC;
    const finish = (allow, reason = 'user', remember = false) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      clearInterval(ticker);
      signal?.removeEventListener('abort', onAbort);
      if (typeof document !== 'undefined') document.removeEventListener?.('keydown', onGlobalKey, true);

      const sameScope = scope[0] === conversationId && scope[1] === selectedProvider &&
        scope[2] === getModel() && scope[3] === queuedAttachment();
      const granted = Boolean(allow && sameScope);
      const remembered = Boolean(granted && remember && canRemember);

      if (reason === 'abort' || !sameScope) {
        card.remove();
      } else {
        // Transform cleanly into a calm 1-line resolved receipt instead of vanishing abruptly.
        card.className = 'chat-consent is-resolved ' +
          (granted ? 'is-allowed' : (reason === 'timeout' ? 'is-expired' : 'is-denied')) +
          (remembered ? ' is-remembered' : '');
        card.removeAttribute?.('tabindex');
        const mark = granted ? '✓' : (reason === 'timeout' ? '⏱' : '✕');
        const verb = !read
          ? (zh ? '打开' : 'open')
          : (zh ? '读取' : 'read');
        const receiptText = granted
          ? remembered
            ? (zh ? `已允许并在本会话记住${verb}「${subjectLabel}」` : `Allowed & remembered for this session: ${verb} "${subjectLabel}"`)
            : (zh ? `已允许本次${verb}「${subjectLabel}」` : `Allowed once: ${verb} "${subjectLabel}"`)
          : reason === 'timeout'
            ? (zh ? `授权超时，已自动拒绝${verb}「${subjectLabel}」` : `Timed out · denied ${verb} "${subjectLabel}"`)
            : (zh ? `已拒绝${verb}「${subjectLabel}」` : `Denied ${verb} "${subjectLabel}"`);
        const receipt = document.createElement('div');
        receipt.className = 'cc-receipt';
        const iconSpan = document.createElement('span');
        iconSpan.className = 'cc-receipt-mark';
        iconSpan.textContent = mark;
        const txtSpan = document.createElement('span');
        txtSpan.className = 'cc-receipt-text';
        txtSpan.textContent = receiptText;
        receipt.append(iconSpan, txtSpan);
        if (remembered && grantKey && activeCid) {
          const revokeBtn = document.createElement('button');
          revokeBtn.type = 'button';
          revokeBtn.className = 'cc-revoke-btn';
          revokeBtn.textContent = zh ? '撤销记住' : 'Revoke';
          revokeBtn.onclick = async () => {
            revokeBtn.disabled = true;
            try {
              await fetch('/api/chat/' + encodeURIComponent(activeCid) + '/read-grants/revoke', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ grant_key: grantKey }),
              });
              revokeBtn.textContent = zh ? '已撤销' : 'Revoked';
              revokeBtn.classList.add('is-done');
              toast(zh ? '已撤销本会话自动授权，下次将重新询问' : 'Session grant revoked', 'inf');
            } catch {
              revokeBtn.disabled = false;
              toast(zh ? '撤销失败，请稍后重试' : 'Failed to revoke grant', 'err');
            }
          };
          receipt.append(revokeBtn);
        }
        card.replaceChildren(receipt);
      }
      resolve(returnDetail ? { allow: granted, remember: remembered } : granted);
    };

    const onAbort = () => finish(false, 'abort');
    const timer = setTimeout(() => finish(false, 'timeout'), TOTAL_SEC * 1000);
    const ticker = setInterval(() => {
      remaining = Math.max(0, remaining - 1);
      countdown.textContent = `${remaining}s`;
      countdown.classList.toggle('is-urgent', remaining <= 15);
      progressFill.style.width = `${Math.max(0, (remaining / TOTAL_SEC) * 100).toFixed(1)}%`;
    }, 1000);

    const denyBtn = document.createElement('button');
    denyBtn.type = 'button';
    denyBtn.className = 'cc-btn cc-btn-deny';
    denyBtn.title = zh ? '拒绝 (Esc)' : 'Deny (Esc)';
    denyBtn.textContent = zh ? '拒绝' : 'Deny';
    denyBtn.onclick = () => finish(false, 'user', false);

    let sessionBtn = null;
    if (canRemember) {
      sessionBtn = document.createElement('button');
      sessionBtn.type = 'button';
      sessionBtn.className = 'cc-btn cc-btn-session';
      sessionBtn.title = zh ? '本会话记住 (⇧↵)，切换新对话后自动失效' : 'Remember in this chat (⇧↵)';
      sessionBtn.textContent = zh ? '本会话记住' : 'Always in chat';
      sessionBtn.onclick = () => finish(true, 'user', true);
    }

    const allowBtn = document.createElement('button');
    allowBtn.type = 'button';
    allowBtn.className = 'cc-btn cc-btn-allow';
    allowBtn.title = zh ? '允许一次 (Enter)' : 'Allow once (Enter)';
    allowBtn.innerHTML = (zh ? '允许' : 'Allow') + ' <span class="cc-enter-glyph" aria-hidden="true">↵</span>';
    allowBtn.onclick = () => finish(true, 'user', false);

    if (sessionBtn) actions.append(denyBtn, sessionBtn, allowBtn);
    else actions.append(denyBtn, allowBtn);
    foot.append(kbdHint, actions);

    const onGlobalKey = e => {
      if (done) return;
      const tag = String(e.target?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || e.target?.isContentEditable) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        finish(false, 'user', false);
      } else if (e.key === 'Enter' && e.shiftKey && canRemember && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault();
        e.stopPropagation();
        finish(true, 'user', true);
      } else if (e.key === 'Enter' && !e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault();
        e.stopPropagation();
        finish(true, 'user', false);
      }
    };
    card.onkeydown = e => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); finish(false, 'user', false); }
      else if (e.key === 'Enter' && e.shiftKey && canRemember && e.target === card) { e.preventDefault(); e.stopPropagation(); finish(true, 'user', true); }
      else if (e.key === 'Enter' && !e.shiftKey && e.target === card) { e.preventDefault(); e.stopPropagation(); finish(true, 'user', false); }
    };
    if (typeof document !== 'undefined') document.addEventListener('keydown', onGlobalKey, true);
    signal?.addEventListener('abort', onAbort, { once: true });

    card.append(head, metaGrid, details, progressTrack, foot);
    host.append(card);
    card.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' });
    card.focus?.({ preventScroll: true });
  });
}

function autoAttachUploadedDocForMessage(msg) {
  if (selectedFileId) return selectedFileId;
  if (typeof uploadedFiles !== 'object' || !uploadedFiles) return null;
  const text = String(msg || '').trim();
  if (!text) return null;
  if (/[A-Za-z]:\\|\/(?:Users|home|tmp)\/|桌面|desktop|下载目录|downloads|文件夹|目录下/i.test(text)) return null;
  if (!/\b(pdf|docx?|xlsx?|pptx?|csv|tsv)\b|word|excel|ppt|附件|上传的(?:文件|文档|资料|pdf)|(?:这个|这份|整个|该)(?:pdf|文档|文件|表格|报告)/i.test(text)) return null;
  const low = text.toLowerCase();
  const wantExt = low.includes('pdf') ? /\.pdf$/i
    : (low.includes('docx') || low.includes('word')) ? /\.docx$/i
    : (low.includes('xlsx') || low.includes('xls') || low.includes('excel') || low.includes('表格')) ? /\.(xlsx?|csv|tsv)$/i
    : (low.includes('pptx') || low.includes('ppt')) ? /\.pptx$/i
    : null;
  const all = Object.values(uploadedFiles).filter(f => f && window.ccodeOffice?.supports(f) && (!wantExt || wantExt.test(f.filename || '')));
  if (!all.length) return null;
  all.sort((a, b) => String(b.uploaded_at || '').localeCompare(String(a.uploaded_at || '')));
  const recent = (typeof chatHistory !== 'undefined' && Array.isArray(chatHistory))
    ? chatHistory.slice(-10).map(m => String(m?.text || '').toLowerCase()).join('\n')
    : '';
  const picked = all.find(f => (f.filename && (low.includes(f.filename.toLowerCase()) || recent.includes(f.filename.toLowerCase())))) || (all.length === 1 ? all[0] : all[0]);
  if (picked?.file_id && typeof selectFile === 'function') {
    selectFile(picked.file_id);
    if (typeof toast === 'function') {
      toast((lang === 'zh' ? '已自动关联上传附件：' : 'Attached uploaded file: ') + picked.filename, 'inf');
    }
    return picked.file_id;
  }
  return null;
}

async function dispatchMessage(msg, options = {}) {
  const effectiveFileId = options.fileId !== undefined ? options.fileId : selectedFileId;
  const mediaIds = Array.isArray(options.mediaIds) ? options.mediaIds : [];
  if (!mediaIds.length) autoAttachUploadedDocForMessage(msg);
  if (effectiveFileId && window.ccodeOffice?.supports(uploadedFiles[effectiveFileId]) && !window.ccodeFolderPath?.()) {
    return sendToLLM(msg, getModel(), false, { ...options, mode: 'ask' });
  }
  if (typeof selectedProvider !== 'undefined' && ['codex','antigravity','claude'].includes(selectedProvider)) {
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
    return sendToLLM(msg, getModel(), local, { ...options, mode: chatMode, approvedApp });
  }
  if (msg.toLowerCase() === 'help') { showHelp(); return; }
  const activeFile = effectiveFileId && typeof uploadedFiles !== 'undefined' ? uploadedFiles[effectiveFileId] : null;
  const activeKind = activeFile ? fileKind(activeFile) : (mediaIds.length ? 'image' : null);
  const intent = CCodeIntent.classifyMessage(msg, activeKind);
  switch (intent.action) {
    case 'scan': maybeApplyTargetFromMessage(msg); await startFullScan(); return;
    case 'lsb': await decodeLSB(false); return;
    case 'image':
      if ((typeof globalThis.ccodeIsVisionCapable === 'function' && globalThis.ccodeIsVisionCapable()) && !/exif|元数据|metadata|隐写|steg/i.test(msg)) {
        await sendToLLM(msg, getModel(), false, { ...options, mode: 'ask' });
      } else {
        await analyzeImage(false);
      }
      return;
    case 'strings': await listStrings(false); return;
    case 'file': await analyzeFile(false); return;
    default: await sendToLLM(msg, getModel(), intent.useTools, options);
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
  activeAccountTurn = typeof selectedProvider !== 'undefined' && ['codex','antigravity','claude'].includes(selectedProvider);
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
  const turnAccount = typeof selectedProvider !== 'undefined'
    ? (selectedProvider === 'codex' ? codexAccountData : selectedProvider === 'claude' ? (typeof claudeAccountData !== 'undefined' ? claudeAccountData : null) : null)
    : null;
  let waitTimer, updatePhase;
  if (pendingLabel) {
    let phase = 'thinking';
    const zhWait = lang === 'zh';
    const computerTask = effectiveMode === 'agent' && useTools && /^@(?:computer\b|电脑操控)|^(?:请|帮我)?打开.{1,24}截(?:图|屏|个图)/i.test(msg);
    const baseLabel = computerTask ? (zhWait ? '正在检查目标窗口…' : 'Checking the target window…')
      : effectiveMode === 'plan'
      ? (zhWait ? '正在规划方案…' : 'Planning…')
      : (zhWait ? '正在思考…' : 'Thinking…');
    const tick = () => {
      if (view._liveStatus) return;
      const seconds = Math.floor((performance.now() - started) / 1000);
      if (phase === 'retrying') {
        pendingLabel.textContent = zhWait ? '连接中断，正在重试…' : 'Reconnecting…';
      } else if (seconds >= 20) {
        pendingLabel.textContent = baseLabel + ' · ' + seconds + 's' + (zhWait ? ' · 可随时停止' : ' · You can stop anytime');
      } else {
        pendingLabel.textContent = baseLabel;
      }
    };
    updatePhase = next => {
      if (next === 'retrying') {
        phase = 'retrying';
        tick();
      } else if (phase === 'retrying' && next === 'waiting') {
        phase = 'thinking';
        tick();
      }
    };
    tick();
    waitTimer = setInterval(tick, 1000);
  }
  const cid = ensureConversationId();
  queueMicrotask(() => { try { saveChatHistory(); } catch {} });
  let completed = false;
  const approvals = new AbortController();
  // Unified overlapping approval clock across ALL approval kinds
  // (read, terminal, computer, browser, sandbox). Counts overlapping user waits ONCE.
  // Excludes decision POSTs, background denials, and auto-approved grants.
  let approvalMs = 0, approvalDepth = 0, approvalStart = 0;
  const approvalWaitsByKind = {};
  const kindClocks = {};
  const activeApprovalTokens = new Map();

  function beginApprovalClock(kind = 'read', token = null) {
    const normKind = String(kind || 'read').toLowerCase();
    const tok = token != null ? String(token) : `${normKind}:${activeApprovalTokens.size + 1}`;
    if (activeApprovalTokens.has(tok)) return tok;
    const now = performance.now();
    activeApprovalTokens.set(tok, { kind: normKind, start: now });
    if (approvalDepth++ === 0) approvalStart = now;
    const kc = kindClocks[normKind] || (kindClocks[normKind] = { depth: 0, start: 0 });
    if (kc.depth++ === 0) kc.start = now;
    return tok;
  }

  function endApprovalClock(token, kind = null) {
    const tok = token != null ? String(token) : '';
    const rec = activeApprovalTokens.get(tok);
    if (!rec) return;
    activeApprovalTokens.delete(tok);
    const now = performance.now();
    if (--approvalDepth === 0) approvalMs += Math.max(0, now - approvalStart);
    else if (approvalDepth < 0) approvalDepth = 0;
    const normKind = String(kind || rec.kind || 'read').toLowerCase();
    const kc = kindClocks[normKind];
    if (kc) {
      if (--kc.depth === 0) {
        approvalWaitsByKind[normKind] = (approvalWaitsByKind[normKind] || 0) + Math.max(0, now - kc.start);
      } else if (kc.depth < 0) {
        kc.depth = 0;
      }
    }
  }

  function settleApprovalClocks() {
    for (const [tok, rec] of [...activeApprovalTokens.entries()]) {
      endApprovalClock(tok, rec.kind);
    }
  }

  if (typeof globalThis !== 'undefined') {
    globalThis.ccodeTrackApprovalWait = {
      cid,
      begin: (kind, token) => (conversationId === cid ? beginApprovalClock(kind, token) : null),
      end: (token, kind) => endApprovalClock(token, kind),
      snapshot: () => ({
        totalMs: Math.round(approvalMs + (approvalDepth > 0 ? Math.max(0, performance.now() - approvalStart) : 0)),
        byKind: Object.fromEntries(
          Object.entries(approvalWaitsByKind).map(([k, v]) => [k, Math.round(v)])
        ),
      }),
    };
  }

  async function decideRead(event) {
    const visible = view.pending && !view.pending.hidden;
    if (visible) view.pending.hidden = true;
    let decision = { allow: false, remember: false };
    if (conversationId === cid) {
      const waitTok = beginApprovalClock('read', 'read:' + String(event.readApproval || ''));
      try {
        decision = await confirmLocalApp(null, event, approvals.signal, view.root, { returnDetail: true });
      } catch {
        // If a dialog is lost, explicitly deny instead of leaving a request waiting.
      } finally {
        endApprovalClock(waitTok, 'read');
      }
    }
    if (visible && !approvals.signal.aborted) view.pending.hidden = false;
    if (approvals.signal.aborted) return;
    try {
      const allow = Boolean(decision.allow && conversationId === cid);
      const remember = Boolean(allow && decision.remember);
      const scopeVal = allow ? (decision.scope || (remember ? 'item' : 'once')) : 'once';
      const response = await fetch('/api/chat/read-decision', {
        method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({token:event.readApproval, allow, remember, scope: scopeVal})
      });
      if (!response.ok) throw Error();
      if (remember) void refreshComposerPermissions(cid);
    } catch {
      toast(lang === 'zh' ? '授权未送达或已过期' : 'Approval failed or expired', 'err');
    }
  }
  try {
    const reqInit = {
      method:'POST', headers:{'Content-Type':'application/json',...(typeof profileHeaders === 'function' ? profileHeaders(selectedProvider) : {})},
      body:JSON.stringify({message:msg, model, provider:selectedProvider, clear_replies:window.ccodeClearReplies?.() ?? true,
        computer_images: effectiveMode === 'agent' && ['computer_use', 'workspace', 'office'].includes(getSandboxMode()) && !$('cuShareImage')?.disabled && !!$('cuShareImage')?.checked,
        browser_open: !!window.ccodeIsBrowserOpen?.(),
        context_share: window.CcodeLongform?.consumeSharing?.(cid) || 'private',
        ollama_url:getBaseUrl(), api_key:['codex','antigravity','claude'].includes(selectedProvider) ? '' : $('apiKey').value, conversation_id:cid,
        mode: effectiveMode, sandbox_mode: typeof getSandboxMode === 'function' ? getSandboxMode() : 'workspace', approved_app:options.approvedApp || undefined, codex_effort: selectedProvider === 'codex' ? codexEffort(model) : selectedProvider === 'claude' && typeof claudeEffort === 'function' ? claudeEffort(model) : undefined,
        deep_think:!!deepThink, reasoning_effort: selectedProvider === 'claude' && typeof claudeEffort === 'function' ? claudeEffort(model) : String(window.ccodeModelTier || (deepThink ? 'High' : 'Medium')).toLowerCase(), max_output_tokens: typeof getMaxOutputTokens === 'function' ? getMaxOutputTokens() : null, use_tools: effectiveMode === 'ask' ? false : (useTools || effectiveMode === 'plan' || !!window.ccodeFolderPath?.()), folder_path:options.root || window.ccodeFolderPath?.() || null, file_id:(options.fileId !== undefined ? options.fileId : selectedFileId), media_ids:(Array.isArray(options.mediaIds) ? options.mediaIds : []), media_detail:(typeof globalThis.ccodeGetMediaDetail === 'function' ? globalThis.ccodeGetMediaDetail() : 'auto'), ...window.ccodeOffice?.scope(options.fileId !== undefined ? options.fileId : selectedFileId),
        resume_task_id:options.resumeTaskId || null, resume_digest:options.resumeDigest || null,
        target:$('targetUrl')?.value.trim() || null})
    };
    let response = await fetch('/api/chat/stream', reqInit);
    if (response.status === 409) {
      const d409 = await readResponseJson(response);
      if (/already has a running turn/i.test(String(d409.detail || ''))) {
        await new Promise(r => setTimeout(r, 450));
        if (conversationId !== cid || reqInit.signal?.aborted || turnCancelledByUser) {
          throw new DOMException('Turn cancelled before retry', 'AbortError');
        }
        response = await fetch('/api/chat/stream', reqInit);
      } else {
        throw Error(d409.detail || ('HTTP ' + response.status));
      }
    }
    if (!response.ok) {
      const d = await readResponseJson(response);
      const detail = /already has a running turn/i.test(String(d.detail || ''))
        ? (lang === 'zh' ? '上一轮对话仍在收尾，请稍后再试或点击停止。' : 'Previous turn is still finishing. Please retry in a moment or stop it.')
        : (d.detail || ('HTTP ' + response.status));
      throw Error(detail);
    }
    const reader = response.body.getReader();
    updatePhase?.('waiting');
    const handle = block => {
      if (completed) return;
      const lines = block.split('\n');
      const kind = lines.find(s=>s.startsWith('event:'))?.slice(6).trim();
      const data = lines.filter(s=>s.startsWith('data:')).map(s=>s.slice(5).trimStart()).join('\n');
      if (!data) return;
      const event = JSON.parse(data);
      const sameConversation = conversationId === cid;
      if (kind === 'step' && sameConversation) {
        if (event.type === 'computer') {
          if (event.sandbox_mode === 'computer_use') syncAutoSandboxMode('computer_use', !!event.auto_switched);
          window.ccodeComputerProgress?.(event, cid);
        } else if (event.type === 'browser' || event.open_browser) {
          window.ccodeBrowserProgress?.(event, cid);
        } else if (event.type === 'subagent' || event.tool === 'invoke_subagent' || event.tool === 'kill_subagent') {
          window.ccodeSubagentProgress?.(event, cid);
        } else if (event.type === 'context') {
          window.ccodeContextNotice?.(event, cid);
        }
        view.step(event);
      }
      else if (kind === 'delta') {
        if (event.readApproval) { void decideRead(event); return; }
        if (event.approvalWait && typeof event.approvalWait === 'object') {
          const aw = event.approvalWait;
          if (sameConversation && aw.waiting) beginApprovalClock(aw.kind || 'terminal', aw.token || null);
          else endApprovalClock(aw.token || null, aw.kind || null);
          return;
        }
        if (event.readAutoApproved) {
          if (sameConversation) void refreshComposerPermissions(cid);
          return;
        }
        const phaseVal = event.codexPhase || event.phase;
        if (phaseVal || event.ack === true) {
          if ((phaseVal === 'waiting' || event.ack === true) && acceptedMs == null)
            acceptedMs = Math.round(performance.now() - started);
          if (!sameConversation) return;
          if (phaseVal) {
            if (view.pending?.hidden && phaseVal === 'retrying') toast(codexText('连接中断，正在重试','Reconnecting'), 'inf');
            else updatePhase?.(phaseVal);
          }
          return;
        }
        if (!event.reset && event.text?.trim() && firstTextMs == null) {
          firstTextMs = Math.round(performance.now() - started);
          clearInterval(waitTimer);
        }
        if (!sameConversation) return;
        if (event.reset) view.resetStream();
        else view.delta(event.text || '');
      }
      else if (kind === 'error') {
        if (['codex','antigravity','claude'].includes(selectedProvider)) {
          if (event.status === 401 || event.status === 400) loadModels();
          if (event.status === 429) window.ccodeRefreshUsage?.();
          if (!$('userInput').value && sameConversation && !turnCancelledByUser) setComposerValue(msg);
        }
        const hint = event.error?.recovery_hint ? (' · ' + event.error.recovery_hint) : '';
        throw Error((event.detail || t('connection_failed')) + hint);
      }
      else if (kind === 'done') {
        completed = true;
        if (event.status === 'cancelled' || event.auto_resend_blocked) turnCancelledByUser = true;
        // The stream's completed guard suppresses duplicate terminal events.
        if (!event.stale_discarded && !turnCancelledByUser && event.response?.trim()) {
          window.ccodeTaskComplete?.(event.status);
        }
        // R07 isolation: never write an old/switched request back into a different active conversation.
        if (event.stale_discarded || !sameConversation) return;
        if(event.project_root)window.ccodeRememberProject?.(event.project_root,cid);
        if(event.sandbox_mode === 'computer_use') syncAutoSandboxMode('computer_use', false);
        if(event.memory)window.CcodeLongform?.setMemory(event.memory);
        settleApprovalClocks();
        if (!event.local_only && firstTextMs == null && event.response?.trim()) firstTextMs = Math.round(performance.now() - started);
        const backendTel = event.telemetry || {};
        const mergedTel = { ...backendTel };
        if (firstTextMs != null) {
          mergedTel.first_text_ms = firstTextMs;
          if (acceptedMs != null && acceptedMs <= firstTextMs) {
            mergedTel.preparation_ms = acceptedMs;
            mergedTel.send_to_ack_ms = acceptedMs;
            const rawAfter = firstTextMs - acceptedMs;
            const waitDeduct = Math.max(Number(backendTel.approval_wait_ms || 0), Math.round(approvalMs));
            mergedTel.after_accept_ms = Number.isFinite(backendTel.ack_to_first_token_ms) ? backendTel.ack_to_first_token_ms : Math.max(0, rawAfter - waitDeduct);
            mergedTel.ack_to_first_token_ms = mergedTel.after_accept_ms;
          } else if (Number.isFinite(backendTel.send_to_ack_ms)) {
            mergedTel.preparation_ms = backendTel.send_to_ack_ms;
            mergedTel.after_accept_ms = Number.isFinite(backendTel.ack_to_first_token_ms)
              ? backendTel.ack_to_first_token_ms
              : Math.max(0, firstTextMs - backendTel.send_to_ack_ms);
          }
        }
        const totalApprovalMs = Math.max(Number(backendTel.approval_wait_ms || 0), Math.round(approvalMs));
        if (totalApprovalMs > 0) {
          mergedTel.approval_wait_ms = totalApprovalMs;
          const byKind = { ...(backendTel.approval_waits_by_kind || {}) };
          for (const [k, v] of Object.entries(approvalWaitsByKind)) {
            const rounded = Math.round(v);
            if (rounded > 0) byKind[k] = Math.max(Number(byKind[k] || 0), rounded);
          }
          mergedTel.approval_waits_by_kind = byKind;
          if (byKind.read > 0 || approvalMs > 0) {
            mergedTel.read_approval_ms = byKind.read || Math.round(approvalMs);
          }
        }
        event.telemetry = mergedTel;
        if(event.telemetry)window.ccodeUpdateTelemetry?.(event.telemetry);

        if (!view.steps.size && !view.events?.length && event.steps?.length) for (const step of event.steps) view.step(step);
        view.answer(event.response || (lang === 'zh' ? '没有收到回复，请重试。' : 'No response received. Please retry.'), {mode:event.mode || effectiveMode, status:event.status, directory:event.directory, verification:event.verification, changes:event.changes, taskId:event.task_id, telemetry:event.telemetry, historySeq:event.history_seq, userSeq:event.user_seq, computerRecovery:event.computer_recovery || null});
        window.ccodeRefreshRuntimeCapabilities?.();
        // Display the final answer before updating optional usage widgets.
        if (event.local_only) return;
        try {
          if (turnAccount) {
            if (selectedProvider === 'codex' && turnAccount === codexAccountData &&
                !mergeCodexLimits(turnAccount, event.codexLimits)) refreshCodexLimits();
            else if (selectedProvider === 'claude' && typeof claudeAccountData !== 'undefined' && turnAccount === claudeAccountData &&
                !mergeClaudeLimits?.(turnAccount, event.codexLimits)) refreshClaudeUsage?.();
          } else window.ccodeRefreshUsage?.();
        } catch {}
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
    if (conversationId === cid) {
      view.error([t('chat_error') + (error.message || t('connection_failed')), stage, elapsed + 's', hint].filter(Boolean).join(' · '));
    }
    if (options.resumeTaskId) throw error;
  } finally {
    if (waitTimer) clearInterval(waitTimer);
    settleApprovalClocks();
    if (typeof globalThis !== 'undefined' && globalThis.ccodeTrackApprovalWait?.cid === cid) {
      globalThis.ccodeTrackApprovalWait = null;
    }
    approvals.abort();
    chatRequestActive = false;
    activeAccountTurn = false;
    globalThis.CcodeHistoryPages?.refresh();
    setRunControls(!!activeRunId);
    updateComposerStatus();
  }
}
