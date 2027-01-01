/* Long-form conversations: branch from any earlier user message, switch
   between sibling branches, and surface the rolling memory that keeps early
   turns available after they leave the model's context window. */
(function () {
  'use strict';
  const g = typeof window !== 'undefined' ? window : globalThis;
  const isZh = () => (typeof lang === 'undefined' ? 'zh' : lang) === 'zh';

  // ---- Pure helpers (unit tested) ------------------------------------------
  function userIndices(history) {
    const out = [];
    (history || []).forEach((m, i) => { if (m && m.type === 'user') out.push(i); });
    return out;
  }

  // Where a branch from the k-th user message starts, and how the backend can
  // find the same message even if the UI history was trimmed.
  function forkPlan(history, k) {
    const users = userIndices(history);
    const histIdx = users[k];
    if (histIdx == null) return null;
    const original = String(history[histIdx].text || '');
    return {
      histIdx,
      original,
      userSeq: history[histIdx].seq || null,
      sameAfter: users.slice(k + 1).filter(i => String(history[i].text || '') === original).length,
      userFromEnd: users.length - k,
      kept: history.slice(0, histIdx),
    };
  }

  // Branches that diverge at user turn `turn` (or matching `rawText` after
  // long-thread history slicing), as seen from thread `cur`.
  function siblingsAt(threads, cur, turn, rawText, sourceSeq) {
    if (!cur) return [];
    const matchesChild = (b, isCurChild) => {
      if (!b) return false;
      if (sourceSeq && b.source_seq) return sourceSeq === b.source_seq;
      if (b.turn === turn) return true;
      if (rawText) {
        if (isCurChild && b.editedText && b.editedText === rawText) return true;
        if (!isCurChild && b.origText && b.origText === rawText) return true;
      }
      return false;
    };
    const curIsChild = !!(cur.branch && matchesChild(cur.branch, true));
    const parentId = curIsChild ? cur.branch.parent : cur.id;
    const anchorTurn = curIsChild ? cur.branch.turn : turn;
    const anchorOrig = curIsChild ? cur.branch.origText : rawText;
    const anchorSeq = curIsChild ? cur.branch.source_seq : sourceSeq;
    const children = (threads || [])
      .filter(t => t && t.branch && t.branch.parent === parentId &&
        (anchorSeq && t.branch.source_seq ? anchorSeq === t.branch.source_seq :
         (t.branch.turn === anchorTurn || (anchorOrig && t.branch.origText === anchorOrig))))
      .sort((a, b) => (a.branch.created || 0) - (b.branch.created || 0));
    const parent = (threads || []).find(t => t && t.id === parentId);
    const list = (parent ? [parent] : []).concat(children);
    return list.length > 1 ? list : [];
  }

  function memoryLabel(status) {
    if (!status || !status.covers) return '';
    return (isZh() ? '记忆 · ' : 'Memory · ') + status.covers;
  }

  g.CcodeLongformCore = { userIndices, forkPlan, siblingsAt, memoryLabel };
  if (typeof document === 'undefined' || !document.addEventListener) return;

  // ---- Icons ------------------------------------------------------------------
  const ICON_EDIT = '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>';
  const ICON_BRANCH = '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="6" cy="5" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="8" r="2"/><path d="M6 7v10"/><path d="M18 10c0 4-6 3-11.5 7"/></svg>';
  const ICON_MEMORY = '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 2 5 3 3 0 0 0 3 3h1V4Z"/><path d="M15 4a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-2 5 3 3 0 0 1-3 3h-1V4Z"/></svg>';

  const currentThread = all => (all || readThreads()).find(t => t.id === currentThreadKey) || null;

  // ---- Branch decoration ---------------------------------------------------
  function decorate(threads) {
    const box = document.getElementById('chatMessages');
    if (!box) return;
    const all = Array.isArray(threads) ? threads : readThreads();
    const cur = currentThread(all);
    const indices = userIndices(chatHistory);
    const hasBranches = all.some(thread => thread?.branch);
    box.querySelectorAll('.msg.u').forEach((el, domIdx) => {
      // Auto-fold overly long user pastes (>520 chars or >9 lines) so they don't dominate the viewport.
      if (!el.dataset.longUserReady) {
        const raw = el.dataset.rawText || el.querySelector(':scope > .b')?.textContent || '';
        const lineCount = raw ? raw.split('\n').length : 0;
        if (raw.length > 520 || lineCount > 9) {
          el.dataset.longUserReady = '1';
          el.classList.add('is-long-user', 'is-user-collapsed');
          const foldBar = document.createElement('div');
          foldBar.className = 'msg-u-fold-bar';
          const meta = document.createElement('span');
          meta.className = 'msg-u-fold-meta';
          meta.textContent = isZh()
            ? `共 ${lineCount} 行 · ${raw.length.toLocaleString()} 字`
            : `${lineCount} lines · ${raw.length.toLocaleString()} chars`;
          const toggleBtn = document.createElement('button');
          toggleBtn.type = 'button';
          toggleBtn.className = 'msg-u-fold-btn';
          toggleBtn.textContent = isZh() ? '展开全文' : 'Expand';
          toggleBtn.setAttribute('aria-expanded', 'false');
          toggleBtn.addEventListener('click', ev => {
            ev.stopPropagation();
            const collapsed = el.classList.toggle('is-user-collapsed');
            toggleBtn.textContent = collapsed ? (isZh() ? '展开全文' : 'Expand') : (isZh() ? '收起' : 'Collapse');
            toggleBtn.setAttribute('aria-expanded', String(!collapsed));
          });
          foldBar.append(meta, toggleBtn);
          const bubble = el.querySelector(':scope > .b');
          if (bubble) bubble.after(foldBar);
          else el.appendChild(foldBar);
        }
      }
      let bar = el.querySelector(':scope > .msg-u-actions');
      if (!bar) {
        bar = document.createElement('div');
        bar.className = 'msg-u-actions';
        const edit = document.createElement('button');
        edit.type = 'button';
        edit.className = 'msg-u-btn msg-u-edit';
        edit.title = isZh() ? '编辑并重发（可选择不分支或创建分支）' : 'Edit and resend (in place or branch)';
        edit.setAttribute('aria-label', edit.title);
        edit.innerHTML = ICON_EDIT;
        edit.addEventListener('click', ev => { ev.stopPropagation(); startEdit(el); });
        bar.appendChild(edit);
        if (typeof edit.cloneNode === 'function') {
          const quick = edit.cloneNode(true);
          quick.className = 'msg-u-btn s7-edit';
          quick.addEventListener('click', () => edit.click());
          el.appendChild(quick);
        }
        el.appendChild(bar);
        const bubble = el.querySelector(':scope > .b');
        if (bubble && !bubble.dataset.dblEditBound) {
          bubble.dataset.dblEditBound = '1';
          bubble.title = isZh() ? '双击编辑并重发' : 'Double-click to edit & resend';
          bubble.addEventListener('dblclick', ev => {
            if (ev.target.closest('button, a')) return;
            ev.preventDefault();
            startEdit(el);
          });
        }
      }
      const existingNav = bar.querySelector('.branch-nav');
      const k = userIndexOf(el, indices, domIdx);
      const siblings = hasBranches && k >= 0 ? siblingsAt(all, cur, k, el.dataset.rawText || '', chatHistory[indices[k]]?.seq) : [];
      el.classList.toggle('has-branches', siblings.length > 1);
      if (siblings.length < 2) { existingNav?.remove(); return; }
      const pos = Math.max(0, siblings.findIndex(t => t.id === currentThreadKey));
      const branchSig = `${currentThreadKey}|${pos}|${siblings.map(t => t.id).join(',')}|${isZh() ? 'zh' : 'en'}`;
      if (existingNav && existingNav.dataset && existingNav.dataset.branchSig === branchSig) return;
      existingNav?.remove();
      const nav = document.createElement('span');
      nav.className = 'branch-nav';
      if (nav.dataset) nav.dataset.branchSig = branchSig;
      nav.innerHTML =
        '<span class="branch-ico" aria-hidden="true">' + ICON_BRANCH + '</span>' +
        '<button type="button" class="branch-step" data-dir="-1" aria-label="' + (isZh() ? '上一个分支' : 'Previous branch') + '"' + (pos === 0 ? ' disabled' : '') + '>‹</button>' +
        '<span class="branch-pos">' + (pos + 1) + '/' + siblings.length + '</span>' +
        '<button type="button" class="branch-step" data-dir="1" aria-label="' + (isZh() ? '下一个分支' : 'Next branch') + '"' + (pos === siblings.length - 1 ? ' disabled' : '') + '>›</button>';
      nav.querySelectorAll('.branch-step').forEach(btn => btn.addEventListener('click', ev => {
        ev.stopPropagation();
        const target = siblings[pos + Number(btn.dataset.dir)];
        if (target) loadThread(target.id);
      }));
      bar.prepend(nav);
    });
  }

  // ---- Inline editor ---------------------------------------------------------
  function userIndexOf(el, indices, fallbackIdx = -1) {
    if (!el) return -1;
    const list = Array.isArray(indices) ? indices : userIndices(chatHistory);
    if (el.dataset && el.dataset.vlIndex !== undefined && el.dataset.vlIndex !== '') {
      const histIdx = Number(el.dataset.vlIndex);
      if (Number.isInteger(histIdx) && histIdx >= 0) {
        const idx = list.indexOf(histIdx);
        if (idx >= 0) return idx;
      }
    }
    const box = document.getElementById('chatMessages');
    const vlHost = box?.querySelector('[data-virtual-list-host="1"]');
    if (vlHost && !vlHost.contains(el)) {
      const liveUsers = [...box.querySelectorAll(':scope > .msg.u')];
      const livePos = liveUsers.indexOf(el);
      if (livePos >= 0 && list.length >= liveUsers.length) {
        return list.length - liveUsers.length + livePos;
      }
    }
    if (fallbackIdx >= 0) return fallbackIdx;
    return [...document.querySelectorAll('#chatMessages .msg.u')].indexOf(el);
  }

  function startEdit(el) {
    if (!el || el.classList.contains('is-editing')) return;
    if (typeof isChatBusy === 'function' && isChatBusy()) { toast(busyMessage(), 'inf'); return; }
    document.querySelectorAll('#chatMessages .msg.u.is-editing').forEach(cancelEdit);
    const original = el.dataset.rawText || '';
    el.classList.add('is-editing');
    const editor = document.createElement('div');
    editor.className = 'msg-edit';
    const sendKbd = window.CCodeShortcuts?.steer || (/win/i.test(navigator.platform || navigator.userAgent || '') ? 'Ctrl+Enter' : '⌘↩');
    editor.innerHTML =
      '<textarea class="msg-edit-input" rows="2" spellcheck="false"></textarea>' +
      '<div class="msg-edit-bar">' +
        '<span class="msg-edit-hint">' + ICON_EDIT + '<span>' + (isZh() ? '默认直接修改重发，不创建分支' : 'Resends in place without branching') + '</span></span>' +
        '<button type="button" class="msg-edit-cancel">' + (isZh() ? '取消' : 'Cancel') + '</button>' +
        '<button type="button" class="msg-edit-branch" title="' + (isZh() ? '保留原对话并从此处创建新分支' : 'Keep original thread and create a new branch') + '">' + ICON_BRANCH + '<span>' + (isZh() ? '分支并发送' : 'Branch') + '</span></button>' +
        '<button type="button" class="msg-edit-send" title="' + (isZh() ? '直接修改当前对话并重新发送（不分支）' : 'Edit and resend in place without branching') + '">' + (isZh() ? '修改并发送' : 'Send') + ' <kbd>' + sendKbd + '</kbd></button>' +
      '</div>';
    const input = editor.querySelector('textarea');
    input.value = original;
    const size = () => { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 260) + 'px'; };
    input.addEventListener('input', size);
    input.addEventListener('keydown', ev => {
      if (ev.key === 'Escape') { ev.preventDefault(); cancelEdit(el); }
      else if (ev.key === 'Enter' && (ev.metaKey || ev.ctrlKey)) {
        ev.preventDefault();
        submitEdit(el, input.value, { branch: !!ev.shiftKey });
      }
    });
    editor.querySelector('.msg-edit-cancel').addEventListener('click', () => cancelEdit(el));
    editor.querySelector('.msg-edit-branch').addEventListener('click', () => submitEdit(el, input.value, { branch: true }));
    editor.querySelector('.msg-edit-send').addEventListener('click', () => submitEdit(el, input.value, { branch: false }));
    el.appendChild(editor);
    requestAnimationFrame(() => { size(); input.focus(); input.setSelectionRange(input.value.length, input.value.length); });
  }

  function cancelEdit(el) {
    el.classList.remove('is-editing');
    el.querySelector(':scope > .msg-edit')?.remove();
  }

  function submitEdit(el, text, { branch = false } = {}) {
    const k = userIndexOf(el);
    const clean = String(text || '').trim();
    if (!clean || k < 0) return;
    cancelEdit(el);
    if (branch) fork(k, clean);
    else editInPlace(k, clean);
  }

  // ---- Edit & resend in place (no branch) -------------------------------------
  async function editInPlace(k, newText) {
    if (typeof blockThreadChange === 'function' && blockThreadChange()) return null;
    const plan = forkPlan(chatHistory, k);
    if (!plan) return null;
    const cid = conversationId;
    let memoryInfo = null;
    if (cid) {
      try {
        const res = await apiJson('/api/chat/' + encodeURIComponent(cid) + '/rewind', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({user_text: plan.original, same_after: plan.sameAfter, user_from_end: plan.userFromEnd, user_seq: plan.userSeq}),
        });
        memoryInfo = res?.memory || null;
      } catch (err) {
        toast((isZh() ? '无法原位修改，请重新载入历史后重试：' : 'Could not edit in place; reload history and retry: ') + (err?.message || ''), 'err');
        return null;
      }
    }
    const kept = plan.kept.map(m => ({...m}));
    chatHistory = kept;
    lastUserMsg = '';
    if (kept.length) renderHistoryList(chatHistory);
    else if (typeof drawGreeting === 'function') drawGreeting();
    saveChatHistory();
    renderThreadList();
    setMemory(memoryInfo);
    await submitMessage(newText);
    decorate();
    return currentThreadKey;
  }

  // ---- Fork --------------------------------------------------------------------
  async function fork(k, newText) {
    if (typeof blockThreadChange === 'function' && blockThreadChange()) return null;
    const plan = forkPlan(chatHistory, k);
    if (!plan) return null;
    persistThreadSnapshot();
    const sourceKey = currentThreadKey;
    const sourceCid = conversationId;
    const source = readThreads().find(t => t.id === sourceKey) || null;
    const newCid = 'c' + crypto.randomUUID().replaceAll('-', '');
    if (sourceCid) {
      try {
        await apiJson('/api/chat/' + encodeURIComponent(sourceCid) + '/fork', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({new_id: newCid, user_text: plan.original, same_after: plan.sameAfter, user_from_end: plan.userFromEnd, user_seq: plan.userSeq}),
        });
      } catch (err) {
        toast((isZh() ? '未能创建分支，请重新载入历史后重试：' : 'Could not create branch; reload history and retry: ') + (err?.message || ''), 'err');
        return null;
      }
      try {
        const folder = localStorage.getItem('ccode_folder_' + sourceCid);
        if (folder) localStorage.setItem('ccode_folder_' + newCid, folder);
      } catch (e) {}
    }
    const now = Date.now();
    const newKey = 'thread_' + now;
    const kept = plan.kept.map(m => ({...m}));
    const list = readThreads();
    list.unshift({
      id: newKey,
      title: threadTitle(kept.length ? kept : [{type: 'user', text: newText}]),
      custom_title: false,
      summary: threadSummary(kept),
      meta: threadMeta(kept),
      updated_at: now,
      conv_id: newCid,
      file_id: typeof selectedFileId === 'undefined' ? null : selectedFileId,
      pinned: false,
      project_root: source?.project_root,
      branch: {root: source?.branch?.root || sourceKey, parent: sourceKey, turn: k, source_seq: plan.userSeq, origText: plan.original, editedText: newText, created: now},
      messages: kept.slice(-200),
    });
    writeThreads(list);
    currentThreadKey = newKey;
    localStorage.setItem('cyberfox_current_thread', newKey);
    conversationId = newCid;
    chatHistory = kept;
    lastUserMsg = '';
    if (typeof resetTerminalView === 'function') resetTerminalView();
    if (kept.length) renderHistoryList(chatHistory);
    else if (typeof drawGreeting === 'function') drawGreeting();
    saveChatHistory();
    renderThreadList();
    setMemory(null);
    await submitMessage(newText);
    decorate();
    return newKey;
  }

  // ---- Memory pill -------------------------------------------------------------
  let memoryState = null;
  function ensurePill() {
    let pill = document.getElementById('memoryPill');
    if (pill) return pill;
    const anchor = document.getElementById('composerStatus');
    if (!anchor) return null;
    pill = document.createElement('button');
    pill.type = 'button';
    pill.id = 'memoryPill';
    pill.className = 'cp-memory';
    pill.hidden = true;
    pill.addEventListener('click', ev => { ev.stopPropagation(); togglePop(); });
    anchor.after(pill);
    return pill;
  }

  function fitMemoryPop(pop) {
    if (pop.hidden || !pop.parentElement) return;
    const wrap = pop.parentElement.getBoundingClientRect();
    const chat = document.getElementById('chatScroll')?.getBoundingClientRect();
    const top = Math.max(0, chat?.top || 0) + 8;
    const bottom = wrap.top - 8;
    // On very short screens allow a scrollable panel to cover part of the draft.
    const edge = Math.min(innerHeight - 8, Math.max(bottom, top + 144));
    pop.style.setProperty('--mem-room', Math.max(0, edge - top) + 'px');
    pop.style.setProperty('--mem-overlap', (edge - bottom) + 'px');
  }

  function ensurePop() {
    let pop = document.getElementById('memoryPop');
    if (pop) return pop;
    const wrap = document.querySelector('.input-wrap');
    if (!wrap) return null;
    pop = document.createElement('div');
    pop.id = 'memoryPop';
    pop.className = 'memory-pop';
    pop.hidden = true;
    pop.setAttribute('role', 'dialog');
    pop.setAttribute('aria-label', isZh() ? '对话记忆' : 'Conversation memory');
    pop.addEventListener('click', ev => ev.stopPropagation());
    wrap.appendChild(pop);
    const observer = new ResizeObserver(() => fitMemoryPop(pop));
    for (const element of [wrap, wrap.closest('.main'), document.getElementById('chatScroll')]) {
      if (element) observer.observe(element);
    }
    document.addEventListener('click', () => { pop.hidden = true; });
    document.addEventListener('keydown', ev => { if (ev.key === 'Escape') pop.hidden = true; });
    return pop;
  }

  function setMemory(status) {
    memoryState = status || null;
    if (!status) resetSharing();
    const pill = ensurePill();
    if (!pill) return;
    const memLbl = memoryLabel(memoryState);
    const total = Number(memoryState?.total || 0);
    const label = memLbl || (isZh() ? '上下文与记忆' : 'Context and memory');
    pill.hidden = !label;
    if (label) {
      pill.innerHTML = ICON_MEMORY + '<span>' + esc(String(memoryState?.covers || total)) + '</span>';
      pill.setAttribute("aria-label", label);
      pill.title = memLbl
        ? (isZh()
          ? `较早的 ${memoryState.covers} 条消息已压缩为记忆摘要，模型仍可引用其中的事实`
          : `${memoryState.covers} earlier messages are summarized into memory the model can still use`)
        : (isZh()
          ? `当前共 ${total} 条消息，点击查看上下文窗口并可手动压缩记忆`
          : `${total} messages in this conversation; click to inspect context window or compact memory`);
    }
  }

  function target() {
    return { provider: selectedProvider, model: getModel() || '', ollama_url: getBaseUrl() || '' };
  }

  function scopeKey(cid) {
    return JSON.stringify([cid, target(), typeof accountSlot === 'function' ? accountSlot(selectedProvider) : '1']);
  }

  let grant = '';
  function resetSharing() {
    grant = '';
    const pop = document.getElementById('memoryPop');
    if (pop) pop.hidden = true;
  }
  function consumeSharing(cid) {
    const allowed = grant && grant === scopeKey(cid);
    grant = '';
    const checkbox = document.getElementById('memShare');
    if (checkbox) checkbox.checked = false;
    return allowed ? 'text' : 'private';
  }

  function contextRequest(url, method = 'POST', fields = {}) {
    const headers = { ...(typeof profileHeaders === 'function' ? profileHeaders(selectedProvider) : {}) };
    const opts = { method, headers };
    if (method !== 'GET' && method !== 'DELETE') {
      headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify({ ...target(), ...fields });
    }
    return apiJson(url, opts);
  }

  function postContext(url, fields = {}) {
    return contextRequest(url, 'POST', fields);
  }

  function contextQuery() {
    const t = target();
    const params = new URLSearchParams({ provider: t.provider || '', model: t.model || '' });
    if (t.ollama_url) params.set('ollama_url', t.ollama_url);
    return params.toString();
  }

  function renderMemoryPop(pop, data) {
    const key = scopeKey(conversationId);
    const zh = isZh();
    const plan = data.plan;
    const source = data.context_source === 'manual' ? (zh ? '手动设置' : 'manual') : data.context_source;
    const capacity = data.context_tokens ? data.context_tokens.toLocaleString() + ' tokens · ' + source :
      (zh ? '服务未上报窗口，当前使用估算预算' : 'Window unknown, using an estimated budget');
    const net = plan.net_chars ?? plan.released_chars;
    const canCompact = plan.start && net > 0;
    let range = zh ? '暂无需要压缩的新消息' : 'No new messages to compact';
    if (plan.start) {
      range = zh ? '第 ' + plan.start + '–' + plan.end + ' 条，保留最近 ' + plan.keep + ' 条。' :
        'Messages ' + plan.start + '–' + plan.end + ', keep ' + plan.keep + ' recent messages. ';
      const amount = Math.abs(net).toLocaleString();
      if (canCompact) {
        range += zh ? '预计节省约 ' + amount + ' 字符' : 'Estimated savings ≈' + amount + ' characters';
      } else {
        range += zh ? '预计增加 ' + amount + ' 字符，暂不压缩' : 'Would add ' + amount + ' characters. Compaction disabled.';
      }
      if (plan.excerpted) range += zh ? '。完整记录保存在本机，模型仅接收摘要摘录。' :
        ' Full records stay local. The model receives an excerpt.';
    }
    const stats = zh ? '共 ' + data.total + ' 条 · 已压缩 ' + data.covers + ' 条' : data.total + ' messages · ' + data.covers + ' compacted';
    const noteItems = Array.isArray(data.preferences?.note_items)
      ? data.preferences.note_items
      : (Array.isArray(data.preferences?.notes) ? data.preferences.notes.map((text, idx) => ({ id: 'legacy-' + idx, text })) : []);
    pop.innerHTML =
      '<div class="mem-head">' + ICON_MEMORY + '<strong>' + (zh ? '上下文与记忆' : 'Context and memory') + '</strong><span class="mem-stats">' + esc(stats) + '</span></div>' +
      '<div class="mem-preview">' + esc(getModel() + ' · ' + capacity) + '<br>' + esc(range) +
      (data.stale.length ? '<br>' + esc((zh ? '已排除旧文件信息 · ' : 'Stale files excluded · ') + data.stale.join(', ')) : '') + '</div>' +
      '<pre class="mem-summary"></pre>' +
      '<div class="mem-actions">' +
        '<button type="button" class="mem-act-btn is-primary" id="memCompactBtn"' + (canCompact ? '' : ' disabled') + '>' + (zh ? '确认压缩' : 'Confirm compaction') + '</button>' +
        '<button type="button" class="mem-act-btn" id="memCopyBtn"' + (data.summary ? '' : ' disabled') + '>' + (zh ? '复制摘要' : 'Copy summary') + '</button>' +
        '<button type="button" class="mem-act-btn" id="memClearBtn"' + (data.summary ? '' : ' disabled') + '>' + (zh ? '清除摘要' : 'Clear summary') + '</button>' +
      '</div>' +
      '<div class="mem-options">' +
      '<label><input id="memShare" type="checkbox">' + (zh ? '仅下一条共享本对话其他模型的用户和助手文字' : 'Share user and assistant text from other models on the next turn only') + '</label>' +
      '<small>' + (zh ? '默认隔离其他模型和来源未知的旧记录。历史附件、工具记录及仅本机消息不共享。' : 'Other models and legacy history are private by default. No past attachments, tools or local-only messages.') + '</small>' +
      '<label><input id="memEnabled" type="checkbox">' + (zh ? '允许当前模型和账号跨对话使用以下长期记忆' : 'Use these notes across chats for this model and profile') + '</label>' +
      '<div class="mem-note-add">' +
        '<input id="memNoteAddInput" type="text" maxlength="400" placeholder="' + (zh ? '新增一条长期记忆…' : 'Add a long-term memory note…') + '">' +
        '<button type="button" class="mem-act-btn" id="memNoteAddBtn">' + (zh ? '新增' : 'Add') + '</button>' +
      '</div>' +
      '<ul class="mem-note-list" id="memNoteList"></ul>' +
      '<textarea id="memNotes" maxlength="4000" rows="3" aria-label="Memory" placeholder="' + (zh ? '每行一条，删除对应行后保存。关闭后停止发送。' : 'One note per line. Remove a line and save to delete.') + '"></textarea>' +
      '<label>' + (zh ? '未上报时的窗口上限' : 'Fallback window') + '<input id="memTokens" type="number" min="512" max="100000000" placeholder="tokens"></label>' +
      '<button class="mem-act-btn" type="button" id="memSave">' + (zh ? '保存设置' : 'Save settings') + '</button></div>';
    pop.querySelector('.mem-summary').textContent = data.summary || (zh ? '尚无摘要' : 'No summary yet');
    const check = pop.querySelector('#memShare');
    check.checked = grant === key;
    check.onchange = () => { grant = check.checked ? key : ''; };
    const enabled = pop.querySelector('#memEnabled');
    const notes = pop.querySelector('#memNotes');
    const tokens = pop.querySelector('#memTokens');
    const noteList = pop.querySelector('#memNoteList');
    const noteAddInput = pop.querySelector('#memNoteAddInput');
    const noteAddBtn = pop.querySelector('#memNoteAddBtn');
    enabled.checked = data.preferences.enabled;
    notes.value = data.preferences.notes.join('\n');
    tokens.value = data.preferences.window_tokens || '';

    const renderNoteItems = items => {
      if (!noteList) return;
      if (typeof noteList.replaceChildren === 'function') noteList.replaceChildren();
      else noteList.innerHTML = '';
      for (const item of items) {
        if (typeof document?.createElement !== 'function') break;
        const li = document.createElement('li');
        li.className = 'mem-note-item';
        if (li.dataset) li.dataset.noteId = item.id;
        const txt = document.createElement('span');
        txt.className = 'mem-note-text';
        txt.textContent = item.text;
        const editBtn = document.createElement('button');
        editBtn.type = 'button';
        editBtn.className = 'mem-note-edit';
        if (editBtn.dataset) editBtn.dataset.noteEdit = item.id;
        editBtn.textContent = zh ? '编辑' : 'Edit';
        const delBtn = document.createElement('button');
        delBtn.type = 'button';
        delBtn.className = 'mem-note-del';
        if (delBtn.dataset) delBtn.dataset.noteDel = item.id;
        delBtn.textContent = zh ? '删除' : 'Delete';

        editBtn.onclick = async () => {
          if (key !== scopeKey(conversationId)) return togglePop(true);
          const next = typeof prompt === 'function' ? prompt(zh ? '修改长期记忆条目' : 'Edit memory note', item.text) : null;
          if (next == null || !next.trim() || next.trim() === item.text) return;
          try {
            const updated = await contextRequest('/api/context/memory/notes/' + encodeURIComponent(item.id), 'PATCH', { text: next.trim() });
            if (key === scopeKey(conversationId)) {
              data.preferences = { ...data.preferences, ...updated };
              notes.value = (updated.notes || []).join('\n');
              renderNoteItems(updated.note_items || []);
              toast(zh ? '已更新记忆条目' : 'Memory note updated', 'ok');
            }
          } catch (e) { toast(e.message, 'err'); }
        };
        delBtn.onclick = async () => {
          if (key !== scopeKey(conversationId)) return togglePop(true);
          try {
            const updated = await contextRequest('/api/context/memory/notes/' + encodeURIComponent(item.id) + '?' + contextQuery(), 'DELETE');
            if (key === scopeKey(conversationId)) {
              data.preferences = { ...data.preferences, ...updated };
              notes.value = (updated.notes || []).join('\n');
              renderNoteItems(updated.note_items || []);
              toast(zh ? '已删除记忆条目' : 'Memory note deleted', 'ok');
            }
          } catch (e) { toast(e.message, 'err'); }
        };
        if (typeof li.append === 'function') li.append(txt, editBtn, delBtn);
        else if (typeof li.appendChild === 'function') { li.appendChild(txt); li.appendChild(editBtn); li.appendChild(delBtn); }
        if (typeof noteList.append === 'function') noteList.append(li);
        else if (typeof noteList.appendChild === 'function') noteList.appendChild(li);
      }
      noteList.hidden = !items.length;
    };
    renderNoteItems(noteItems);

    const addSingleNote = async () => {
      if (key !== scopeKey(conversationId)) return togglePop(true);
      const val = (noteAddInput?.value || '').trim();
      if (!val) return;
      try {
        const updated = await postContext('/api/context/memory/notes', { text: val });
        if (key === scopeKey(conversationId)) {
          noteAddInput.value = '';
          data.preferences = { ...data.preferences, ...updated };
          notes.value = (updated.notes || []).join('\n');
          renderNoteItems(updated.note_items || []);
          toast(zh ? '已添加长期记忆' : 'Memory note added', 'ok');
        }
      } catch (e) { toast(e.message, 'err'); }
    };
    if (noteAddBtn) noteAddBtn.onclick = addSingleNote;
    noteAddInput?.addEventListener('keydown', ev => { if (ev.key === 'Enter') { ev.preventDefault(); addSingleNote(); } });

    pop.querySelector('#memSave').onclick = async () => {
      if (key !== scopeKey(conversationId)) return togglePop(true);
      if (!tokens.reportValidity()) return;
      try {
        await postContext('/api/context/preferences', {enabled: enabled.checked, notes: notes.value.split('\n'),
          window_tokens: tokens.value ? Number(tokens.value) : null});
        if (key === scopeKey(conversationId)) {
          toast(zh ? '已保存记忆设置' : 'Memory settings saved', 'ok');
          if (!pop.hidden) await togglePop(true);
        }
      } catch (e) { toast(e.message, 'err'); }
    };
    pop.querySelector('#memCompactBtn').onclick = async ev => {
      if (!canCompact) return;
      const btn = ev.currentTarget;
      if (key !== scopeKey(conversationId)) return togglePop(true);
      btn.disabled = true;
      try {
        const updated = await postContext('/api/chat/' + encodeURIComponent(conversationId) + '/memory/compact', {preview_id: data.preview_id});
        if (key !== scopeKey(conversationId)) return;
        setMemory(updated);
        renderMemoryPop(pop, updated);
        toast(zh ? '已压缩，原始记录仍可检索' : 'Compacted. Originals remain searchable.', 'ok');
      } catch (err) {
        btn.disabled = false;
        toast(err.message, 'err');
      }
    };
    pop.querySelector('#memClearBtn')?.addEventListener('click', async () => {
      if (!data.summary || key !== scopeKey(conversationId)) return;
      try {
        await contextRequest('/api/chat/' + encodeURIComponent(conversationId) + '/memory', 'DELETE');
        if (key === scopeKey(conversationId)) {
          toast(zh ? '已清除压缩摘要，原文保留' : 'Summary cleared. Originals preserved.', 'ok');
          if (!pop.hidden) await togglePop(true);
        }
      } catch (err) { toast(err.message, 'err'); }
    });
    pop.querySelector('#memCopyBtn')?.addEventListener('click', async () => {
      if (!data.summary) return;
      try {
        await navigator.clipboard.writeText(data.summary);
        if (typeof toast === 'function') toast(isZh() ? '已复制对话记忆摘要' : 'Copied memory summary', 'ok');
      } catch (_) {}
    });
  }

  async function togglePop(force = false) {
    const pop = ensurePop();
    if (!pop) return;
    if (!pop.hidden && !force) { pop.hidden = true; return; }
    pop.hidden = false;
    fitMemoryPop(pop);
    pop.innerHTML = '<div class="mem-loading">' + (isZh() ? '正在读取记忆…' : 'Loading memory…') + '</div>';
    const cid = conversationId || ensureConversationId();
    const key = scopeKey(cid);
    try {
      const data = await postContext('/api/chat/' + encodeURIComponent(cid) + '/memory/preview');
      if (key !== scopeKey(conversationId) || pop.hidden) return;
      setMemory(data);
      renderMemoryPop(pop, data);
    } catch (err) {
      if (cid !== conversationId || pop.hidden) return;
      pop.innerHTML = '<div class="mem-loading">' + esc(err?.message || 'Error') + '</div>';
    }
  }

  let refreshSeq = 0;
  async function refresh(threads) {
    decorate(threads);
    const seq = ++refreshSeq;
    const cid = typeof conversationId === 'string' ? conversationId : null;
    if (!cid || !(chatHistory || []).length) { setMemory(null); return; }
    try {
      const qs = contextQuery();
      const hdrs = typeof profileHeaders === 'function' ? profileHeaders(selectedProvider) : {};
      const r = await fetch('/api/chat/' + encodeURIComponent(cid) + '/memory' + (qs ? '?' + qs : ''), { headers: hdrs });
      if (!r.ok || seq !== refreshSeq || cid !== conversationId) return;
      const status = await r.json();
      if (seq === refreshSeq && cid === conversationId) setMemory(status);
    } catch (e) {}
  }

  // ---- In-conversation search (⌘⇧F) & Full Markdown export (⌘⇧E) -----------------
  let chatSearchMatches = [];
  let chatSearchIdx = -1;
  let searchReturnFocus = null;
  let localSearchTimer = 0;
  let chatRemoteSearchTimer = 0;
  let chatRemoteSearchSeq = 0;

  function ensureSearchBar() {
    let bar = document.getElementById('chatSearchBar');
    if (bar) return bar;
    const main = document.querySelector('.main');
    if (!main) return null;
    bar = document.createElement('div');
    bar.id = 'chatSearchBar';
    bar.className = 'chat-search-bar';
    bar.hidden = true;
    bar.setAttribute('role', 'search');
    bar.innerHTML =
      '<input type="search" id="chatSearchInput" class="cs-input" placeholder="' + (isZh() ? '在当前对话中查找（支持全历史）…' : 'Find in conversation…') + '" aria-label="' + (isZh() ? '在当前对话中查找' : 'Find in conversation') + '" />' +
      '<span class="cs-count" id="chatSearchCount">0/0</span>' +
      '<button type="button" class="cs-deep-hint" id="chatSearchDeep" hidden></button>' +
      '<button type="button" class="cs-btn" id="chatSearchPrev" title="上一个 (Shift+Enter)">↑</button>' +
      '<button type="button" class="cs-btn" id="chatSearchNext" title="下一个 (Enter)">↓</button>' +
      '<button type="button" class="cs-btn" id="chatSearchClose" title="关闭 (Esc)">×</button>';
    main.prepend(bar);
    const inp = bar.querySelector('#chatSearchInput');
    function scheduleSearch() {
      if (!inp.value.trim()) return runChatSearch('');
      ++chatRemoteSearchSeq;
      clearTimeout(chatRemoteSearchTimer);
      clearTimeout(localSearchTimer);
      bar.querySelector('#chatSearchDeep').hidden = true;
      localSearchTimer = setTimeout(() => runChatSearch(inp.value), 90);
    }
    inp.addEventListener('input', ev => { if (!ev.isComposing) scheduleSearch(); });
    inp.addEventListener('compositionend', scheduleSearch);
    inp.addEventListener('keydown', ev => {
      if (ev.isComposing || ev.keyCode === 229) return;
      if (ev.key === 'Enter') { ev.preventDefault(); stepChatSearch(ev.shiftKey ? -1 : 1); }
    });
    bar.addEventListener('keydown', ev => {
      if (ev.key !== 'Escape' || ev.defaultPrevented) return;
      ev.stopPropagation();
      if (ev.isComposing || ev.keyCode === 229) return;
      ev.preventDefault();
      toggleSearch(false);
    });
    bar.querySelector('#chatSearchPrev').addEventListener('click', () => stepChatSearch(-1));
    bar.querySelector('#chatSearchNext').addEventListener('click', () => stepChatSearch(1));
    bar.querySelector('#chatSearchClose').addEventListener('click', () => toggleSearch(false));
    bar.querySelector('#chatSearchDeep').addEventListener('click', async ev => {
      const seq = chatRemoteSearchSeq;
      const current = () => seq === chatRemoteSearchSeq && !bar.hidden;
      const target = Number(ev.currentTarget.dataset.target);
      if (await g.CcodeHistoryPages?.loadEarlier(target, current) && current()) runChatSearch(inp.value, target);
    });
    return bar;
  }

  function clearChatSearchMarks(box) {
    if (!box) return;
    const parents = new Set();
    box.querySelectorAll('mark.chat-find-hit').forEach(mark => {
      const parent = mark.parentNode;
      mark.replaceWith(document.createTextNode(mark.textContent || ''));
      if (parent) parents.add(parent);
    });
    parents.forEach(parent => parent.normalize());
    box.querySelectorAll('.is-chat-match, .is-chat-match-current').forEach(el => {
      el.classList.remove('is-chat-match', 'is-chat-match-current');
    });
  }

  function revealMatchContainer(mark) {
    if (!mark) return;
    const longUser = mark.closest('.msg.u.is-user-collapsed');
    if (longUser) {
      longUser.classList.remove('is-user-collapsed');
      const btn = longUser.querySelector('.msg-u-fold-btn');
      if (btn) { btn.textContent = isZh() ? '收起' : 'Collapse'; btn.setAttribute('aria-expanded', 'true'); }
    }
    const longCode = mark.closest('.md-code.is-code-collapsed');
    if (longCode) {
      longCode.classList.remove('is-code-collapsed');
      const btn = longCode.querySelector('.md-code-head [data-fold-code]');
      if (btn) { btn.textContent = isZh() ? '收起' : 'Collapse'; btn.setAttribute('aria-expanded', 'true'); }
    }
  }

  function highlightMatchesInNode(root, query) {
    const marks = [];
    const lowQ = query.toLowerCase();
    const qLen = query.length;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (!node.nodeValue || !node.nodeValue.trim()) return NodeFilter.FILTER_SKIP;
        const p = node.parentElement;
        if (!p || p.closest('.msg-tools, .msg-u-actions, .msg-u-fold-bar, .md-code-head, .md-code-expand-bar, button, script, style')) {
          return NodeFilter.FILTER_REJECT;
        }
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    const nodes = [];
    let cur;
    while ((cur = walker.nextNode())) nodes.push(cur);
    for (const node of nodes) {
      const val = node.nodeValue || '';
      const low = val.toLowerCase();
      let pos = low.indexOf(lowQ);
      if (pos === -1) continue;
      const frag = document.createDocumentFragment();
      let idx = 0;
      while (pos !== -1) {
        if (pos > idx) frag.appendChild(document.createTextNode(val.slice(idx, pos)));
        const mark = document.createElement('mark');
        mark.className = 'chat-find-hit';
        mark.textContent = val.slice(pos, pos + qLen);
        frag.appendChild(mark);
        marks.push(mark);
        idx = pos + qLen;
        pos = low.indexOf(lowQ, idx);
      }
      if (idx < val.length) frag.appendChild(document.createTextNode(val.slice(idx)));
      node.parentNode?.replaceChild(frag, node);
    }
    return marks;
  }

  function runChatSearch(query, targetSeq) {
    clearTimeout(localSearchTimer);
    localSearchTimer = 0;
    const box = document.getElementById('chatMessages');
    const count = document.getElementById('chatSearchCount');
    const deepBtn = document.getElementById('chatSearchDeep');
    if (!box) return;
    clearChatSearchMarks(box);
    chatSearchMatches = [];
    chatSearchIdx = -1;
    const seq = ++chatRemoteSearchSeq;
    clearTimeout(chatRemoteSearchTimer);
    if (deepBtn) { deepBtn.hidden = true; deepBtn.textContent = ''; }
    const q = String(query || '').trim();
    if (!q) { if (count) count.textContent = '0/0'; return; }

    box.querySelectorAll('.msg, .harness-turn').forEach(el => {
      if (el.parentElement?.closest('.msg, .harness-turn')) return;
      const hits = highlightMatchesInNode(el, q);
      if (hits.length) {

        el.classList.add('is-chat-match');
        chatSearchMatches.push(...hits);
      }
    });
    if (chatSearchMatches.length) {
      chatSearchIdx = targetSeq ? Math.max(0, chatSearchMatches.findIndex(mark =>
        Number(mark.closest('[data-history-seq]')?.dataset.historySeq) === targetSeq)) : 0;
      const first = chatSearchMatches[chatSearchIdx];
      revealMatchContainer(first);
      first.classList.add('is-current');
      first.closest('.msg, .harness-turn')?.classList.add('is-chat-match-current');
      first.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
    if (count) count.textContent = chatSearchMatches.length ? `${chatSearchIdx + 1}/${chatSearchMatches.length}` : '0/0';
    // Also check SQLite full history for older unloaded turns
    const cid = typeof conversationId === 'string' ? conversationId : '';
    const boundary = g.CcodeHistoryPages?.before();
    if (cid && q.length >= 2 && boundary) {
      chatRemoteSearchTimer = setTimeout(async () => {
        try {
          const r = await fetch('/api/chat/' + encodeURIComponent(cid) + '/search?q=' + encodeURIComponent(q) + '&limit=1&before=' + boundary);
          if (!r.ok || seq !== chatRemoteSearchSeq) return;
          const data = await r.json();
          if (seq !== chatRemoteSearchSeq || cid !== conversationId) return;
          const before = g.CcodeHistoryPages.before();
          const earlier = data.matches.filter(m => m.seq < before);
          if (deepBtn && earlier.length) {
            deepBtn.dataset.target = earlier.at(-1).seq;
            deepBtn.textContent = isZh() ? '跳到更早匹配' : 'Earlier match';
            deepBtn.hidden = false;
          }
        } catch (_) {}
      }, 220);
    }
  }

  function stepChatSearch(delta) {
    if (localSearchTimer) {
      runChatSearch(document.getElementById('chatSearchInput').value);
      if (delta > 0) return;
    }
    const count = document.getElementById('chatSearchCount');
    if (!chatSearchMatches.length) return;
    const prev = chatSearchMatches[chatSearchIdx];
    prev?.classList.remove('is-current');
    prev?.closest('.msg, .harness-turn')?.classList.remove('is-chat-match-current');
    chatSearchIdx = (chatSearchIdx + delta + chatSearchMatches.length) % chatSearchMatches.length;
    const target = chatSearchMatches[chatSearchIdx];
    revealMatchContainer(target);
    target.classList.add('is-current');
    target.closest('.msg, .harness-turn')?.classList.add('is-chat-match-current');
    target.scrollIntoView({ block: 'center', behavior: 'smooth' });
    if (count) count.textContent = `${chatSearchIdx + 1}/${chatSearchMatches.length}`;
  }

  function resetSearch() {
    searchReturnFocus = null;
    const bar = document.getElementById('chatSearchBar');
    if (!bar) return;
    bar.hidden = true;
    bar.querySelector('#chatSearchInput').value = '';
    runChatSearch('');
  }

  function toggleSearch(force) {
    const bar = ensureSearchBar();
    if (!bar) return;
    const open = typeof force === 'boolean' ? force : bar.hidden;
    if (open && bar.hidden) searchReturnFocus = document.activeElement;
    const restoreFocus = !open && bar.contains(document.activeElement);
    bar.hidden = !open;
    const inp = bar.querySelector('#chatSearchInput');
    if (open && inp) {
      requestAnimationFrame(() => { if (!bar.hidden) { inp.focus(); inp.select(); } });
      if (inp.value) runChatSearch(inp.value);
    } else {
      runChatSearch('');
      if (restoreFocus) {
        const target = searchReturnFocus;
        if (target?.isConnected && target !== document.body) target.focus({preventScroll: true});
        if (document.activeElement === document.body) document.getElementById('userInput')?.focus({preventScroll: true});
      }
      searchReturnFocus = null;
    }
  }

  async function exportDocument(extension) {
    const cid = conversationId;
    if (!cid || !['docx','pdf'].includes(extension)) {
      toast(isZh() ? '暂无已保存的对话' : 'No saved conversation', 'inf');
      return;
    }
    const stamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
    const filename = `ccode-${stamp}.${extension}`;
    const label = isZh()
      ? `已导出${extension === 'pdf' ? ' PDF ' : ' Word '}文档 ${filename}`
      : `Exported ${extension.toUpperCase()} ${filename}`;
    try {
      if (typeof window.ccodeExportFile === 'function') {
        await window.ccodeExportFile({ filename, conversationId: cid, exportFormat: extension, label });
        return;
      }
      const response = await fetch('/api/chat/' + encodeURIComponent(cid) + '/export/' + extension +
        '?lang=' + (isZh() ? 'zh' : 'en'), {cache:'no-store'});
      if (!response.ok) throw Error((await response.json()).detail);
      const blob = await response.blob();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = filename;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 30000);
      window.ccodeNotifyExportSaved?.({ filename, label });
    } catch (error) {
      toast((isZh() ? '导出失败 · ' : 'Export failed · ') + error.message, 'err');
    }
  }

  async function exportMarkdown() {
    const items = (typeof chatHistory !== 'undefined' && Array.isArray(chatHistory)) ? chatHistory : [];
    const cid = typeof conversationId === 'string' ? conversationId : '';
    const title = typeof threadTitle === 'function' ? threadTitle(items) : 'ccode-chat';
    let mdText = '';
    let exportCount = items.length;
    if (cid) {
      try {
        const r = await fetch('/api/chat/' + encodeURIComponent(cid) + '/export?title=' + encodeURIComponent(title) + '&lang=' + (isZh() ? 'zh' : 'en'));
        if (r.ok) {
          const data = await r.json();
          if (data && data.markdown && data.count > 0) {
            mdText = data.markdown;
            exportCount = data.count;
          }
        }
      } catch (_) {}
    }
    const fullHistory = !!mdText;
    if (!mdText) {
      if (!items.length) {
        if (typeof toast === 'function') toast(isZh() ? '当前对话暂无内容可导出' : 'Nothing to export yet', 'inf');
        return;
      }
      const lines = [`# ${title}`, ''];
      for (const m of items) {
        if (!m || !m.text) continue;
        const role = m.type === 'user' ? (isZh() ? '## 用户' : '## User')
          : m.type === 'agent' ? '## ccode'
          : (isZh() ? '## 系统' : '## System');
        lines.push(role, '', String(m.text).trim(), '');
      }
      mdText = lines.join('\n');
    }
    const safeName = String(title).replace(/[\\/:*?"<>|]+/g, '-').slice(0, 48) || 'ccode-chat';
    const filename = `${safeName}.md`;
    const label = isZh()
      ? `已导出${fullHistory ? '已保存对话' : '当前可见记录'} ${filename}（${exportCount} 条）`
      : `Exported ${fullHistory ? 'saved chat' : 'visible messages'} ${filename} (${exportCount} messages)`;
    if (typeof window.ccodeExportFile === 'function') {
      await window.ccodeExportFile({ filename, content: mdText, mime: 'text/markdown;charset=utf-8', label });
      return;
    }
    const url = URL.createObjectURL(new Blob([mdText], { type: 'text/markdown;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url; a.download = filename; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    if (typeof toast === 'function') toast(label, 'ok');
  }

  document.addEventListener('keydown', ev => {
    if (ev.defaultPrevented || ev.isComposing || document.querySelector('dialog[open]')) return;
    if ((ev.metaKey || ev.ctrlKey) && ev.shiftKey && ev.key.toLowerCase() === 'f') {
      ev.preventDefault();
      toggleSearch(true);
    } else if ((ev.metaKey || ev.ctrlKey) && ev.shiftKey && ev.key.toLowerCase() === 'e') {
      ev.preventDefault();
      exportMarkdown();
    }
  });

  async function compactNow() {
    // Let the invoking menu click finish before opening the preview.
    await new Promise(resolve => setTimeout(resolve, 0));
    return togglePop(true);
  }

  g.CcodeLongform = { resetSearch, decorate, refresh, fork, editInPlace, startEdit, setMemory, toggleSearch, exportMarkdown, exportDocument, compactNow, consumeSharing, resetSharing, get memory() { return memoryState; } };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => {
    if (!refreshSeq) refresh();
  });
  else setTimeout(refresh, 0);
})();
