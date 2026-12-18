/* The backend owns full history. Browser storage remains a recent-window cache. */
(() => {
  const g = typeof window === 'undefined' ? globalThis : window;
  function anchorFor(messages) {
    const index = messages.findIndex(m => ['user', 'agent'].includes(m.type) && m.text);
    if (index < 0) return null;
    const item = messages[index];
    return {item, seq: item.seq, type: item.type, text: item.text,
      same_after: messages.slice(index + 1).filter(m => m.type === item.type && m.text === item.text).length};
  }
  function prependPage(page, current, limit = 200) {
    const existing = new Set(current.filter(m => m.seq).map(m => m.seq));
    return [...page.filter(m => !existing.has(m.seq)), ...current].slice(0, limit);
  }
  g.CcodeHistoryCore = {anchorFor, prependPage};
  if (typeof document === 'undefined') return;
  let state = {cid:null, key:null, before:null, remaining:0, canRestore:false, latest:null, browsing:false, busy:false, generation:0};
  let rendering = false;
  const bar = document.createElement('div'); bar.className = 'history-pager'; bar.id = 'historyPager'; bar.hidden = true;
  const earlier = document.createElement('button'); earlier.type = 'button'; earlier.id = 'loadEarlierHistory';
  const latest = document.createElement('button'); latest.type = 'button'; latest.id = 'returnLatestHistory';
  const notice = document.createElement('span'); notice.setAttribute('role', 'status');
  bar.append(earlier, latest, notice);
  const cid = () => typeof conversationId === 'string' ? conversationId : null;
  const busy = () => typeof isChatBusy === 'function' && isChatBusy();
  const zh = () => typeof lang === 'undefined' || lang === 'zh';
  function draw() {
    const box = document.getElementById('chatMessages');
    if (box && !bar.isConnected) box.before(bar);
    const rem = state.remaining > 0 ? (zh() ? `（还有 ${state.remaining} 条）` : ` (${state.remaining} more)`) : '';
    earlier.textContent = state.busy ? (zh() ? '正在读取…' : 'Loading…') : ((zh() ? '加载更早消息' : 'Load earlier messages') + rem);
    earlier.hidden = state.before === null;
    earlier.disabled = state.busy || busy();
    latest.textContent = state.browsing ? (zh() ? '返回最新消息' : 'Back to latest') : (zh() ? '读取已保存消息' : 'Read saved messages');
    latest.hidden = !state.browsing && !state.canRestore;
    bar.hidden = !state.before && !state.browsing && !state.canRestore && !notice.textContent;
  }
  let historyRequest;
  async function request(query, id, anchor = null) {
    historyRequest?.abort();
    historyRequest = new AbortController();
    const {signal} = historyRequest;
    const base = '/api/chat/' + encodeURIComponent(id) + '/history';
    const response = anchor ? await fetch(base + '/anchor', {signal, method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({type:anchor.type, text:anchor.text, same_after:anchor.same_after, limit:1})}) : await fetch(base + '?' + query, {signal});
    const value = await response.json();
    if (!response.ok) throw Error(typeof value.detail === 'string' ? value.detail : 'History request failed');
    return value;
  }
  function sameThread(id, generation) { return id === cid() && generation === state.generation; }
  function render(messages, prependTo) {
    rendering = true;
    try { chatHistory = messages; renderHistoryList(chatHistory, prependTo); }
    finally { rendering = false; }
  }
  function returnLatest() {
    if (!state.browsing || state.cid !== cid()) return;
    const messages = state.latest;
    state.browsing = false; state.latest = null; state.key = null; state.busy = false; state.generation++;
    notice.textContent = '';
    render(messages);
    refresh();
  }
  async function refresh() {
    if (rendering) return;
    const id = cid();
    if (id !== state.cid) {
      historyRequest?.abort();
      state = {cid:id, key:null, before:null, remaining:0, canRestore:false, latest:null, browsing:false, busy:false, generation:state.generation + 1};
      notice.textContent = '';
    }
    draw();
    if (!id || state.browsing || !chatHistory.length) return;
    const anchor = anchorFor(chatHistory);
    if (!anchor) return;
    const key = JSON.stringify([id, anchor.seq || null, anchor.type, anchor.text, anchor.same_after]);
    if (state.key === key) return;
    state.key = key;
    state.busy = false;
    const generation = ++state.generation;
    const query = new URLSearchParams({limit:'1'});
    if (anchor.seq) query.set('before', String(anchor.seq));
    try {
      const result = await request(query, id, anchor.seq ? null : anchor);
      if (!sameThread(id, generation)) return;
      notice.textContent = '';
      const boundary = anchor.seq || result.anchor_seq;
      if (boundary && !anchor.item.seq) anchor.item.seq = boundary;
      state.before = result.messages.length ? boundary : null;
      state.remaining = result.messages.length ? Math.max(Number(result.remaining || 0) + result.messages.length, result.messages.length) : 0;
      state.canRestore = !boundary && result.total > 0;
      draw();
    } catch (error) {
      if (!sameThread(id, generation)) return;
      state.key = null;
      notice.textContent = zh() ? '旧消息暂不可用' : 'Earlier history unavailable';
      draw();
    }
  }
  async function loadEarlier(targetSeq, stillCurrent) {
    if (state.busy || busy() || !state.before) return;
    const id = cid(), generation = ++state.generation, original = chatHistory, tail = original.at(-1);
    state.busy = true; notice.textContent = ''; draw();
    try {
      const jump = Number.isInteger(targetSeq) && targetSeq > 0 && targetSeq < state.before;
      const before = jump ? targetSeq + 1 : state.before;
      const page = await request(new URLSearchParams({before:String(before), limit:'40'}), id);
      if (jump && (!stillCurrent() || !page.messages.some(m => m.seq === targetSeq))) return;
      if (!sameThread(id, generation) || busy() || original !== chatHistory || tail !== chatHistory.at(-1)) return;
      const scroll = document.getElementById('chatScroll');
      const box = document.getElementById('chatMessages');
      const anchor = anchorFor(original);
      const oldNode = box?.children[original.indexOf(anchor?.item)];
      const oldTop = oldNode?.getBoundingClientRect().top;
      if (!state.browsing) state.latest = [...original];
      state.browsing = true;
      state.before = page.before;
      state.remaining = Number(page.remaining || 0);
      if (jump) render(page.messages);
      else render(prependPage(page.messages, original), original);
      if (!jump && scroll && oldTop !== undefined) {
        const node = oldNode.isConnected ? oldNode : box.querySelector('[data-history-seq="' + anchor.seq + '"]');
        if (node) scroll.scrollTop += node.getBoundingClientRect().top - oldTop;
      }
      notice.textContent = zh() ? '正在浏览历史，发送消息时会返回最新位置' : 'Browsing history; sending returns to the latest messages';
      return true;
    } catch (error) {
      if (sameThread(id, generation)) notice.textContent = error.message;
    } finally {
      if (sameThread(id, generation)) { state.busy = false; draw(); }
    }
  }
  earlier.addEventListener('click', loadEarlier);
  latest.addEventListener('click', async () => {
    if (state.browsing) { returnLatest(); return; }
    if (!state.canRestore || state.busy || busy()) return;
    const id = cid(), generation = ++state.generation, original = chatHistory, tail = original.at(-1);
    state.busy = true; draw();
    try {
      const page = await request(new URLSearchParams({limit:'100'}), id);
      if (!sameThread(id, generation) || busy() || original !== chatHistory || tail !== chatHistory.at(-1)) return;
      state.latest = [...original]; state.browsing = true; state.before = page.before; state.remaining = Number(page.remaining || 0);
      render(page.messages);
      notice.textContent = zh() ? '已读取已保存消息，浏览器缓存已保留' : 'Saved history loaded; browser cache is preserved';
    } catch (error) {
      if (sameThread(id, generation)) notice.textContent = error.message;
    } finally {
      if (sameThread(id, generation)) { state.busy = false; draw(); }
    }
  });
  g.CcodeHistoryPages = {refresh, returnLatest, loadEarlier,
    before: () => state.cid === cid() ? state.before : null,
    isBrowsing: () => state.browsing && state.cid === cid(),
    latestFor: id => state.cid === id && state.browsing ? state.latest : null};
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', refresh);
  else refresh();
})();
