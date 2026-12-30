import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { readFileSync } from 'node:fs';

const harnessSrc = readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8');
const longformSrc = readFileSync(new URL('../src/ccode/static/longform.js', import.meta.url), 'utf8');
const usageDashSrc = readFileSync(new URL('../src/ccode/static/usage-dashboard.js', import.meta.url), 'utf8');
const chatSrc = readFileSync(new URL('../src/ccode/static/chat.js', import.meta.url), 'utf8');

function makeNode(tag = 'div') {
  const cls = new Set();
  const el = {
    tagName: tag.toUpperCase(),
    id: '',
    className: '',
    textContent: '',
    value: '',
    checked: false,
    hidden: false,
    disabled: false,
    title: '',
    dataset: {},
    attributes: {},
    children: [],
    listeners: {},
    style: {},
    classList: {
      add(...xs) { xs.forEach(x => cls.add(x)); el.className = [...cls].join(' '); },
      remove(...xs) { xs.forEach(x => cls.delete(x)); el.className = [...cls].join(' '); },
      toggle(x, on) { const v = on === undefined ? !cls.has(x) : Boolean(on); if (v) cls.add(x); else cls.delete(x); el.className = [...cls].join(' '); return v; },
      contains(x) { return cls.has(x); },
    },
    _html: '',
    set innerHTML(v) {
      this._html = String(v);
      this._slots = {};
    },
    get innerHTML() { return this._html; },
    setAttribute(k, v) { this.attributes[k] = String(v); },
    getAttribute(k) { return this.attributes[k]; },
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },
    append(...nodes) {
      for (const n of nodes) {
        if (n && typeof n === 'object') {
          n.parentNode = this;
          this.children.push(n);
        }
      }
    },
    appendChild(n) { this.append(n); return n; },
    prepend(n) { if (n && typeof n === 'object') { n.parentNode = this; this.children.unshift(n); } },
    before(n) { this.children.unshift(n); },
    replaceChildren(...nodes) { this.children = []; this.append(...nodes); },
    reportValidity() { return true; },
    remove() {
      if (this.parentNode) {
        this.parentNode.children = this.parentNode.children.filter(c => c !== this);
        this.parentNode = null;
      }
    },
    querySelector(sel) {
      if (this._slots && this._slots[sel]) return this._slots[sel];
      for (const c of this.children) {
        if (sel.startsWith('#') && c.id === sel.slice(1)) return c;
        if (sel.startsWith('.') && String(c.className).split(/\s+/).includes(sel.slice(1))) return c;
        const found = c.querySelector?.(sel);
        if (found) return found;
      }
      if (this._slots && (sel === '.hcn-text' || sel === '.hcn-meta' || sel === '.hst-text' || sel === '.hlf-text')) {
        const s = makeNode('span');
        s.className = sel.slice(1);
        this._slots[sel] = s;
        this.children.push(s);
        return s;
      }
      return null;
    },
    querySelectorAll() { return []; },
  };
  return el;
}

test('v2.4 UI: harness renders estimated/provider badges and pre-compaction context notice cleanly', () => {
  const mkEl = (tag = 'div') => {
    const cls = new Set();
    const el = {
      tagName: tag.toUpperCase(),
      className: '',
      textContent: '',
      innerHTML: '',
      hidden: false,
      open: false,
      dataset: {},
      children: [],
      style: {},
      classList: {
        add(...xs) { xs.forEach(x => cls.add(x)); el.className = [...cls].join(' '); },
        remove(...xs) { xs.forEach(x => cls.delete(x)); el.className = [...cls].join(' '); },
        toggle(x, on) { const v = on === undefined ? !cls.has(x) : Boolean(on); if (v) cls.add(x); else cls.delete(x); el.className = [...cls].join(' '); return v; },
        contains(x) { return cls.has(x); },
      },
      setAttribute() {},
      addEventListener() {},
      insertAdjacentHTML() {},
      remove() {},
      prepend(n) { this.children.unshift(n); },
      before(n) { this.children.unshift(n); },
      append(...nodes) { this.children.push(...nodes); },
      appendChild(n) { this.children.push(n); return n; },
      replaceChildren(...nodes) { this.children = [...nodes]; },
      querySelector(sel) {
        if (sel === '.harness-pending') return this._pending || (this._pending = mkEl('div'));
        if (sel === '.harness-activity') return this._activity || (this._activity = mkEl('details'));
        if (sel === '.harness-steps') return this._steps || (this._steps = mkEl('ul'));
        if (sel === '.harness-answer') return this._answer || (this._answer = mkEl('div'));
        if (sel === '.harness-live-foot') return this._liveFoot || (this._liveFoot = mkEl('div'));
        if (sel === '.ha-title') return this._title || (this._title = mkEl('span'));
        if (sel === '.ha-label') return this._haLabel || (this._haLabel = mkEl('span'));
        if (sel === '.ha-meta') return this._haMeta || (this._haMeta = mkEl('span'));
        if (sel === '.ha-duration') return this._haDur || (this._haDur = mkEl('span'));
        if (sel === '.ha-count') return this._count || (this._count = mkEl('span'));
        if (sel === '.ha-state') return this._state || (this._state = mkEl('span'));
        if (sel === '.hp-label') return this._hpLabel || (this._hpLabel = mkEl('span'));
        if (sel === '.msg-tools') return this._tools || null;
        if (sel === '.hcn-text') return this._hcnText || (this._hcnText = mkEl('span'));
        if (sel === '.hcn-meta') return this._hcnMeta || (this._hcnMeta = mkEl('span'));
        return null;
      },
      querySelectorAll() { return []; },
    };
    return el;
  };

  const chatMessages = mkEl('div');
  const ctx = vm.createContext({
    Date, Map, Set, Array, Number, String, Boolean, Math,
    window: {},
    console,
    lang: 'zh',
    chatHistory: [],
    conversationId: 'c-v24',
    selectedProvider: 'custom',
    getModel: () => 'custom-m',
    $: id => (id === 'chatMessages' ? chatMessages : null),
    fmtMsg: s => `<p>${s}</p>`,
    addMessageTools: el => { const t = mkEl('div'); el._tools = t; el.append(t); },
    regenIcon: () => '<svg></svg>',
    regenerateLast: () => {},
    t: k => k,
    formatTurnDuration: ms => Math.round(ms / 1000) + 's',
    chatNearBottom: () => true,
    scrollDown: () => {},
    saveChatHistory: () => {},
    renderChatRail: () => {},
    copyText: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    document: { addEventListener() {}, createElement: mkEl },
  });
  ctx.window = ctx;
  vm.runInContext(harnessSrc, ctx);

  const turn = ctx.startHarness({ mode: 'agent' });
  turn.step({
    type: 'context',
    ok: true,
    start: 1,
    end: 12,
    keep: 8,
    estimated_release_chars: 18500,
    originals_preserved: true,
    summary: '即将压缩第 1–12 条消息（保留最近 8 条），预计释放 18500 字符，原文保留。',
  });
  const stepsList = turn.root.querySelector('.harness-steps');
  assert.equal(stepsList.children.length, 1);
  const noticeEl = stepsList.children[0];
  assert.equal(noticeEl.className, 'harness-context-notice');
  assert.equal(noticeEl.dataset.start, '1');
  assert.equal(noticeEl.dataset.end, '12');
  assert.equal(noticeEl.dataset.releaseChars, '18500');
  assert.match(noticeEl.querySelector('.hcn-text').textContent, /第 1–12 条/);
  assert.match(noticeEl.querySelector('.hcn-meta').textContent, /18,500/);

  // Answer with estimated telemetry shows explicit 估算 badge
  turn.answer('回复正文', {
    telemetry: { output_tokens: 150, tok_per_sec: 30, tokens_estimated: true, usage_source: 'estimated' },
    persist: false,
  });
  const estPill = turn.answerEl._tools.children.find(c => c.className === 'turn-meta-pill');
  assert.ok(estPill, 'expected turn-meta-pill');
  assert.equal(estPill.dataset.usageSource, 'estimated');
  assert.match(estPill.textContent, /估算/);

  // Provider-reported telemetry shows explicit 服务商上报 badge
  turn.answer('真实上报正文', {
    telemetry: { output_tokens: 240, tok_per_sec: 55, tokens_estimated: false, usage_source: 'provider' },
    persist: false,
  });
  const provPill = turn.answerEl._tools.children.find(c => c.className === 'turn-meta-pill');
  assert.ok(provPill, 'expected provider turn-meta-pill');
  assert.equal(provPill.dataset.usageSource, 'provider');
  assert.match(provPill.textContent, /服务商上报/);

  // chat.js forwards event.type === 'context' hook cleanly
  assert.match(chatSrc, /event\.type === 'context'/);
});

test('v2.4 UI: usage dashboard displays explicit estimated vs provider-reported badge', async () => {
  const root = makeNode('div');
  const responses = [
    {
      lifetime: { total_tokens: 4200, turns: 5, cache_hit_rate: 10, estimated_turns: 2, provider_reported_turns: 3, has_estimated: true },
      today: { total_tokens: 800, turns: 2, estimated_turns: 1, has_estimated: true },
      yesterday: { total_tokens: 0, turns: 0 },
      last_30d: { total_tokens: 4200, turns: 5 },
      daily: [],
      has_estimated: true,
      estimated_turns: 2,
      provider_reported_turns: 3,
    },
    {
      lifetime: { total_tokens: 9000, turns: 4, cache_hit_rate: 45, estimated_turns: 0, provider_reported_turns: 4, has_estimated: false },
      today: { total_tokens: 1200, turns: 1 },
      yesterday: { total_tokens: 0, turns: 0 },
      last_30d: { total_tokens: 9000, turns: 4 },
      daily: [],
      has_estimated: false,
      estimated_turns: 0,
      provider_reported_turns: 4,
    },
  ];
  let idx = 0;
  const ctx = vm.createContext({
    window: {},
    console,
    lang: 'zh',
    document: { getElementById: id => (id === 'usageDashboardRoot' ? root : null) },
    fetch: async url => {
      if (url === '/api/usage') return { ok: true, json: async () => responses[idx++] };
      return { ok: true, json: async () => ({ accounts: [] }) };
    },
  });
  ctx.window = ctx;
  vm.runInContext(usageDashSrc, ctx);

  await ctx.window.ccodeRenderUsageDashboard();
  assert.match(root.innerHTML, /data-usage-source="estimated"/);
  assert.match(root.innerHTML, /含估算 \(2\/5\)/);

  await ctx.window.ccodeRenderUsageDashboard();
  assert.match(root.innerHTML, /data-usage-source="provider"/);
  assert.match(root.innerHTML, /服务商上报/);
});

test('v2.4 UI: composer ring restores /history-usage for non-account providers with ollama_url and marks estimated source', async () => {
  const calls = [];
  const sub = { cirSpeed: { textContent: '' }, cirCache: { textContent: '' }, cirContext: { textContent: '' }, cirArc: { setAttribute() {} } };
  const ring = {
    attrs: {},
    title: '',
    setAttribute(k, v) { this.attrs[k] = v; },
    querySelector(sel) {
      return { '.cir-speed': sub.cirSpeed, '.cir-cache': sub.cirCache, '.cir-context': sub.cirContext, '.cir-arc': sub.cirArc }[sel];
    },
  };
  const ctx = vm.createContext({
    window: {},
    lang: 'en',
    conversationId: 'ol-chat',
    selectedProvider: 'ollama',
    getModel: () => 'qwen2.5:7b',
    getBaseUrl: () => 'http://127.0.0.1:11434',
    accountSlot: () => '1',
    profileHeaders: () => ({}),
    URLSearchParams,
    AbortController,
    document: { addEventListener() {}, getElementById: id => (id === 'composerInlineRing' ? ring : null) },
    chatHistory: [{ activity: { telemetry: { tokens_estimated: true, usage_source: 'estimated', tok_per_sec: 42, cache_hit_rate: null } } }],
    apiJson: (url, opts) => new Promise(resolve => calls.push({ url, opts, resolve })),
  });
  ctx.window = ctx;
  vm.runInContext(harnessSrc, ctx);

  const req = ctx.window.ccodeRestoreUsage();
  assert.equal(calls.length, 1);
  const parsed = new URL(calls[0].url, 'http://localhost');
  assert.equal(parsed.pathname, '/api/chat/ol-chat/history-usage');
  assert.equal(parsed.searchParams.get('provider'), 'ollama');
  assert.equal(parsed.searchParams.get('model'), 'qwen2.5:7b');
  assert.equal(parsed.searchParams.get('ollama_url'), 'http://127.0.0.1:11434');

  calls[0].resolve({
    context_scope: 'history',
    context_chars: 1200,
    context_budget: 10000,
    context_tokens: 8192,
    context_source: 'ollama/ps',
  });
  await req;
  assert.equal(ring.attrs['data-usage'], '≈12%');
  assert.equal(ring.attrs['data-usage-source'], 'estimated');
  assert.match(sub.cirSpeed.textContent, /Est\./);
  assert.equal(sub.cirCache.textContent, 'Cache —');
});

test('v2.4 UI: longform memory popover supports individual note add/edit/delete while preserving bulk textarea', async () => {
  const apiCalls = [];
  const slots = {};
  const pop = {
    hidden: true,
    style: {},
    _html: '',
    set innerHTML(v) {
      this._html = String(v);
      for (const id of ['memShare', 'memEnabled', 'memNotes', 'memTokens', 'memSave', 'memCompactBtn', 'memCopyBtn', 'memClearBtn', 'memNoteAddInput', 'memNoteAddBtn', 'memNoteList']) {
        slots['#' + id] = makeNode(id === 'memNoteList' ? 'ul' : 'div');
      }
      slots['.mem-summary'] = makeNode('pre');
    },
    get innerHTML() { return this._html; },
    querySelector: sel => slots[sel] || null,
    getBoundingClientRect: () => ({ top: 400 }),
  };

  let promptReply = '修改后的长期记忆';
  const ctx = vm.createContext({
    window: {},
    console,
    setTimeout,
    clearTimeout,
    lang: 'zh',
    conversationId: 'mem-ui-1',
    selectedProvider: 'deepseek',
    chatHistory: [{ type: 'user', text: 'hi' }],
    esc: s => String(s ?? ''),
    getModel: () => 'deepseek-chat',
    getBaseUrl: () => '',
    profileHeaders: () => ({}),
    URLSearchParams,
    prompt: () => promptReply,
    toast: () => {},
    apiJson: async (url, opts = {}) => {
      apiCalls.push({ url, method: opts.method || 'GET', body: opts.body ? JSON.parse(opts.body) : null });
      if (url.includes('/memory/preview')) {
        return {
          total: 2, covers: 1, summary: '已有摘要', stale: [], context_tokens: 131072, context_source: 'DeepSeek · published',
          plan: { start: null, end: 0, keep: 2, net_chars: 0 },
          preferences: {
            enabled: false,
            notes: ['初始记忆'],
            note_items: [{ id: 'n-init', text: '初始记忆' }],
            window_tokens: null,
          },
        };
      }
      if (url === '/api/context/memory/notes' && opts.method === 'POST') {
        return {
          note: { id: 'n-added', text: '新增单条记忆' },
          notes: ['初始记忆', '新增单条记忆'],
          note_items: [{ id: 'n-init', text: '初始记忆' }, { id: 'n-added', text: '新增单条记忆' }],
        };
      }
      if (url.startsWith('/api/context/memory/notes/n-added') && opts.method === 'PATCH') {
        return {
          note: { id: 'n-added', text: '修改后的长期记忆' },
          notes: ['初始记忆', '修改后的长期记忆'],
          note_items: [{ id: 'n-init', text: '初始记忆' }, { id: 'n-added', text: '修改后的长期记忆' }],
        };
      }
      if (url.startsWith('/api/context/memory/notes/n-added') && opts.method === 'DELETE') {
        return {
          deleted: 'n-added',
          notes: ['初始记忆'],
          note_items: [{ id: 'n-init', text: '初始记忆' }],
        };
      }
      return { ok: true };
    },
    fetch: async () => ({ ok: true, json: async () => ({ total: 2, covers: 1, summary: '已有摘要' }) }),
    document: {
      readyState: 'loading',
      addEventListener() {},
      getElementById: id => (id === 'memoryPop' ? pop : null),
      querySelector: () => null,
      createElement: tag => makeNode(tag),
    },
  });
  ctx.window = ctx;
  vm.runInContext(longformSrc, ctx);

  // Open popover live via compactNow()
  await ctx.window.CcodeLongform.compactNow();
  assert.equal(slots['#memNoteList'].children.length, 1);
  assert.equal(slots['#memNotes'].value, '初始记忆');

  // 1. Add individual note
  slots['#memNoteAddInput'].value = '新增单条记忆';
  await slots['#memNoteAddBtn'].onclick();
  assert.equal(slots['#memNoteList'].children.length, 2);
  assert.equal(slots['#memNotes'].value, '初始记忆\n新增单条记忆');

  // 2. Edit added note
  const addedRow = slots['#memNoteList'].children[1];
  const editBtn = addedRow.children.find(c => c.className === 'mem-note-edit');
  await editBtn.onclick();
  assert.equal(slots['#memNotes'].value, '初始记忆\n修改后的长期记忆');

  // 3. Delete added note
  const editedRow = slots['#memNoteList'].children[1];
  const delBtn = editedRow.children.find(c => c.className === 'mem-note-del');
  await delBtn.onclick();
  assert.equal(slots['#memNoteList'].children.length, 1);
  assert.equal(slots['#memNotes'].value, '初始记忆');

  // 4. Bulk save textarea compatibility still posts to /api/context/preferences
  slots['#memEnabled'].checked = true;
  slots['#memNotes'].value = '初始记忆\n批量新增';
  await slots['#memSave'].onclick();

  // 5. Clear summary button issues DELETE /api/chat/mem-ui-1/memory
  for (const fn of (slots['#memClearBtn'].listeners.click || [])) await fn();

  assert.ok(apiCalls.some(c => c.url === '/api/context/memory/notes' && c.method === 'POST' && c.body.text === '新增单条记忆'));
  assert.ok(apiCalls.some(c => c.url === '/api/context/memory/notes/n-added' && c.method === 'PATCH' && c.body.text === '修改后的长期记忆'));
  assert.ok(apiCalls.some(c => c.url.startsWith('/api/context/memory/notes/n-added?') && c.method === 'DELETE'));
  assert.ok(apiCalls.some(c => c.url === '/api/context/preferences' && c.method === 'POST' && c.body.enabled === true));
  assert.ok(apiCalls.some(c => c.url === '/api/chat/mem-ui-1/memory' && c.method === 'DELETE'));
});
