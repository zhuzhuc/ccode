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
  function decorate() {
    const box = document.getElementById('chatMessages');
    if (!box) return;
    const all = readThreads();
    const cur = currentThread(all);
    box.querySelectorAll('.msg.u').forEach((el, k) => {
      let bar = el.querySelector(':scope > .msg-u-actions');
      if (!bar) {
        bar = document.createElement('div');
        bar.className = 'msg-u-actions';
        const edit = document.createElement('button');
        edit.type = 'button';
        edit.className = 'msg-u-btn msg-u-edit';
        edit.title = isZh() ? '编辑并创建分支' : 'Edit and branch';
        edit.setAttribute('aria-label', edit.title);
        edit.innerHTML = ICON_EDIT;
        edit.addEventListener('click', ev => { ev.stopPropagation(); startEdit(el); });
        bar.appendChild(edit);
        el.appendChild(bar);
      }
      bar.querySelector('.branch-nav')?.remove();
      const siblings = siblingsAt(all, cur, k, el.dataset.rawText || '', chatHistory[userIndices(chatHistory)[k]]?.seq);
      el.classList.toggle('has-branches', siblings.length > 1);
      if (siblings.length < 2) return;
      const pos = Math.max(0, siblings.findIndex(t => t.id === currentThreadKey));
      const nav = document.createElement('span');
      nav.className = 'branch-nav';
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
  function userIndexOf(el) {
    return [...document.querySelectorAll('#chatMessages .msg.u')].indexOf(el);
  }

  function startEdit(el) {
    if (el.classList.contains('is-editing')) return;
    if (typeof isChatBusy === 'function' && isChatBusy()) { toast(busyMessage(), 'inf'); return; }
    document.querySelectorAll('#chatMessages .msg.u.is-editing').forEach(cancelEdit);
    const original = el.dataset.rawText || '';
    el.classList.add('is-editing');
    const editor = document.createElement('div');
    editor.className = 'msg-edit';
    editor.innerHTML =
      '<textarea class="msg-edit-input" rows="2" spellcheck="false"></textarea>' +
      '<div class="msg-edit-bar">' +
        '<span class="msg-edit-hint">' + ICON_BRANCH + '<span>' + (isZh() ? '将从这里创建新分支，原对话保留' : 'Creates a new branch here; the original is kept') + '</span></span>' +
        '<button type="button" class="msg-edit-cancel">' + (isZh() ? '取消' : 'Cancel') + '</button>' +
        '<button type="button" class="msg-edit-send">' + (isZh() ? '分支并发送' : 'Branch & send') + ' <kbd>⌘↩</kbd></button>' +
      '</div>';
    const input = editor.querySelector('textarea');
    input.value = original;
    const size = () => { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 260) + 'px'; };
    input.addEventListener('input', size);
    input.addEventListener('keydown', ev => {
      if (ev.key === 'Escape') { ev.preventDefault(); cancelEdit(el); }
      else if (ev.key === 'Enter' && (ev.metaKey || ev.ctrlKey)) { ev.preventDefault(); submitEdit(el, input.value); }
    });
    editor.querySelector('.msg-edit-cancel').addEventListener('click', () => cancelEdit(el));
    editor.querySelector('.msg-edit-send').addEventListener('click', () => submitEdit(el, input.value));
    el.appendChild(editor);
    requestAnimationFrame(() => { size(); input.focus(); input.setSelectionRange(input.value.length, input.value.length); });
  }

  function cancelEdit(el) {
    el.classList.remove('is-editing');
    el.querySelector(':scope > .msg-edit')?.remove();
  }

  function submitEdit(el, text) {
    const k = userIndexOf(el);
    const clean = String(text || '').trim();
    if (!clean || k < 0) return;
    cancelEdit(el);
    fork(k, clean);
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
    document.addEventListener('click', () => { pop.hidden = true; });
    document.addEventListener('keydown', ev => { if (ev.key === 'Escape') pop.hidden = true; });
    return pop;
  }

  function setMemory(status) {
    memoryState = status || null;
    const pill = ensurePill();
    if (!pill) return;
    const label = memoryLabel(memoryState);
    pill.hidden = !label;
    if (label) {
      pill.innerHTML = ICON_MEMORY + '<span>' + esc(label) + '</span>';
      pill.title = isZh()
        ? `较早的 ${memoryState.covers} 条消息已压缩为记忆摘要，模型仍可引用其中的事实`
        : `${memoryState.covers} earlier messages are summarized into memory the model can still use`;
    }
    const pop = document.getElementById('memoryPop');
    if (pop && !label) pop.hidden = true;
  }

  async function togglePop() {
    const pop = ensurePop();
    if (!pop) return;
    if (!pop.hidden) { pop.hidden = true; return; }
    pop.hidden = false;
    pop.innerHTML = '<div class="mem-loading">' + (isZh() ? '正在读取记忆…' : 'Loading memory…') + '</div>';
    try {
      const data = await apiJson('/api/chat/' + encodeURIComponent(conversationId) + '/memory');
      setMemory(data);
      const stats = isZh()
        ? `共 ${data.total} 条 · 上下文窗口 ${data.in_window} 条 · 已压缩 ${data.covers} 条`
        : `${data.total} messages · ${data.in_window} in context · ${data.covers} summarized`;
      const pct = data.total ? Math.round((data.covers / data.total) * 100) : 0;
      pop.innerHTML =
        '<div class="mem-head">' + ICON_MEMORY + '<strong>' + (isZh() ? '对话记忆' : 'Conversation memory') + '</strong><span class="mem-stats">' + esc(stats) + '</span></div>' +
        '<div class="mem-bar" aria-hidden="true"><span style="width:' + pct + '%"></span></div>' +
        '<pre class="mem-summary"></pre>' +
        '<p class="mem-note">' + (isZh() ? '较早的消息不再逐字发送给模型，而是以此摘要形式保留。每新增若干轮会自动更新。' : 'Older messages are no longer sent verbatim; this summary keeps their facts. It updates automatically every few turns.') + '</p>';
      pop.querySelector('.mem-summary').textContent = data.summary || (isZh() ? '（暂无摘要）' : '(no summary yet)');
    } catch (err) {
      pop.innerHTML = '<div class="mem-loading">' + esc(err?.message || 'Error') + '</div>';
    }
  }

  let refreshSeq = 0;
  async function refresh() {
    decorate();
    const seq = ++refreshSeq;
    const cid = typeof conversationId === 'string' ? conversationId : null;
    if (!cid || !(chatHistory || []).length) { setMemory(null); return; }
    try {
      const r = await fetch('/api/chat/' + encodeURIComponent(cid) + '/memory');
      if (!r.ok || seq !== refreshSeq || cid !== conversationId) return;
      setMemory(await r.json());
    } catch (e) {}
  }

  // ---- In-conversation search (⌘⇧F) & Markdown export (⌘⇧E) -----------------
  let chatSearchMatches = [];
  let chatSearchIdx = -1;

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
      '<input type="search" id="chatSearchInput" class="cs-input" placeholder="' + (isZh() ? '在当前对话中查找…' : 'Find in conversation…') + '" aria-label="' + (isZh() ? '在当前对话中查找' : 'Find in conversation') + '" />' +
      '<span class="cs-count" id="chatSearchCount">0/0</span>' +
      '<button type="button" class="cs-btn" id="chatSearchPrev" title="上一个">↑</button>' +
      '<button type="button" class="cs-btn" id="chatSearchNext" title="下一个">↓</button>' +
      '<button type="button" class="cs-btn" id="chatSearchClose" title="关闭 (Esc)">×</button>';
    main.prepend(bar);
    const inp = bar.querySelector('#chatSearchInput');
    inp.addEventListener('input', () => runChatSearch(inp.value));
    inp.addEventListener('keydown', ev => {
      if (ev.key === 'Enter') { ev.preventDefault(); stepChatSearch(ev.shiftKey ? -1 : 1); }
      else if (ev.key === 'Escape') { ev.preventDefault(); toggleSearch(false); }
    });
    bar.querySelector('#chatSearchPrev').addEventListener('click', () => stepChatSearch(-1));
    bar.querySelector('#chatSearchNext').addEventListener('click', () => stepChatSearch(1));
    bar.querySelector('#chatSearchClose').addEventListener('click', () => toggleSearch(false));
    return bar;
  }

  function runChatSearch(query) {
    const box = document.getElementById('chatMessages');
    const count = document.getElementById('chatSearchCount');
    if (!box) return;
    box.querySelectorAll('.is-chat-match, .is-chat-match-current').forEach(el => {
      el.classList.remove('is-chat-match', 'is-chat-match-current');
    });
    chatSearchMatches = [];
    chatSearchIdx = -1;
    const q = String(query || '').trim().toLowerCase();
    if (!q) { if (count) count.textContent = '0/0'; return; }
    box.querySelectorAll('.msg, .harness-turn').forEach(el => {
      const txt = (el.dataset.rawText || el.textContent || '').toLowerCase();
      if (txt.includes(q)) {
        el.classList.add('is-chat-match');
        chatSearchMatches.push(el);
      }
    });
    if (chatSearchMatches.length) {
      chatSearchIdx = 0;
      chatSearchMatches[0].classList.add('is-chat-match-current');
      chatSearchMatches[0].scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
    if (count) count.textContent = chatSearchMatches.length ? `${chatSearchIdx + 1}/${chatSearchMatches.length}` : '0/0';
  }

  function stepChatSearch(delta) {
    const count = document.getElementById('chatSearchCount');
    if (!chatSearchMatches.length) return;
    chatSearchMatches[chatSearchIdx]?.classList.remove('is-chat-match-current');
    chatSearchIdx = (chatSearchIdx + delta + chatSearchMatches.length) % chatSearchMatches.length;
    const target = chatSearchMatches[chatSearchIdx];
    target.classList.add('is-chat-match-current');
    target.scrollIntoView({ block: 'center', behavior: 'smooth' });
    if (count) count.textContent = `${chatSearchIdx + 1}/${chatSearchMatches.length}`;
  }

  function toggleSearch(force) {
    const bar = ensureSearchBar();
    if (!bar) return;
    const open = typeof force === 'boolean' ? force : bar.hidden;
    bar.hidden = !open;
    const inp = bar.querySelector('#chatSearchInput');
    if (open && inp) {
      requestAnimationFrame(() => { inp.focus(); inp.select(); });
      if (inp.value) runChatSearch(inp.value);
    } else {
      runChatSearch('');
    }
  }

  function exportMarkdown() {
    const items = (typeof chatHistory !== 'undefined' && Array.isArray(chatHistory)) ? chatHistory : [];
    if (!items.length) {
      if (typeof toast === 'function') toast(isZh() ? '当前对话暂无内容可导出' : 'Nothing to export yet', 'inf');
      return;
    }
    const title = typeof threadTitle === 'function' ? threadTitle(items) : 'ccode-chat';
    const lines = [`# ${title}`, ''];
    for (const m of items) {
      if (!m || !m.text) continue;
      const role = m.type === 'user' ? (isZh() ? '## 用户' : '## User')
        : m.type === 'agent' ? '## ccode'
        : (isZh() ? '## 系统' : '## System');
      lines.push(role, '', String(m.text).trim(), '');
    }
    const safeName = String(title).replace(/[\\/:*?"<>|]+/g, '-').slice(0, 48) || 'ccode-chat';
    const url = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url; a.download = `${safeName}.md`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    if (typeof toast === 'function') toast(isZh() ? `已导出 ${safeName}.md` : `Exported ${safeName}.md`, 'ok');
  }

  document.addEventListener('keydown', ev => {
    if ((ev.metaKey || ev.ctrlKey) && ev.shiftKey && ev.key.toLowerCase() === 'f') {
      ev.preventDefault();
      toggleSearch(true);
    } else if ((ev.metaKey || ev.ctrlKey) && ev.shiftKey && ev.key.toLowerCase() === 'e') {
      ev.preventDefault();
      exportMarkdown();
    }
  });

  g.CcodeLongform = { decorate, refresh, fork, startEdit, setMemory, toggleSearch, exportMarkdown, get memory() { return memoryState; } };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', refresh);
  else setTimeout(refresh, 0);
})();
