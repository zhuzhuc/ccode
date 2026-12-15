import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const chatSrc = fs.readFileSync(new URL('../src/ccode/static/chat.js', import.meta.url), 'utf8');
const appSrc = fs.readFileSync(new URL('../src/ccode/static/app.js', import.meta.url), 'utf8');

test('v0.1.1 UI guards: cancel blocks auto-resend and switched conversation rejects stale write-back', () => {
  // Verify cancel flag stops drainFollowups from auto-resending after user stop
  assert.match(chatSrc, /let turnCancelledByUser = false;/);
  assert.match(chatSrc, /if \(queueDraining \|\| isChatBusy\(\) \|\| turnCancelledByUser\) return;/);
  assert.match(chatSrc, /turnCancelledByUser = true;[\s\S]{0,160}\/cancel/);
  assert.match(chatSrc, /if \(event\.status === 'cancelled' \|\| event\.auto_resend_blocked\) turnCancelledByUser = true;/);
  // Verify switched conversation guard blocks late SSE done/delta/step/error write-backs
  assert.match(chatSrc, /const sameConversation = conversationId === cid;/);
  assert.match(chatSrc, /if \(event\.stale_discarded \|\| !sameConversation\) return;/);
  assert.match(chatSrc, /if \(conversationId === cid\) \{\s*view\.error/);
});

test('v0.1.1 UI capability card renders unavailable capabilities honestly with reasons', async () => {
  const start = appSrc.indexOf('let _capFetchSeq = 0;');
  const end = appSrc.indexOf('// ---- Models ----', start);
  assert.ok(start > 0 && end > start, 'capability helper block should exist in app.js');
  const snippet = appSrc.slice(start, end);

  const children = [];
  const noteChildren = [];
  const mkNode = (list) => ({
    textContent: '',
    className: '',
    hidden: false,
    dataset: {},
    innerHTML: '',
    title: '',
    replaceChildren() { list.length = 0; },
    appendChild(el) { list.push(el); },
  });
  const card = mkNode([]);
  const grid = mkNode(children);
  const badge = mkNode([]);
  const notes = mkNode(noteChildren);
  const titleEl = mkNode([]);

  const elements = {
    modelCapabilityCard: card,
    modelCapabilityGrid: grid,
    modelHealthBadge: badge,
    modelCapabilityNotes: notes,
    modelCapabilityTitle: titleEl,
  };

  const sandbox = {
    window: {},
    selectedProvider: 'deepseek',
    conversationId: 'c-cap-test',
    chatMode: 'agent',
    lang: 'zh',
    URLSearchParams,
    Date,
    Number,
    String,
    $: (id) => elements[id] || null,
    esc: (s) => String(s),
    getModel: () => 'deepseek-chat',
    profileHeaders: () => ({}),
    document: {
      createElement: () => ({ className: '', title: '', dataset: {}, innerHTML: '', textContent: '' }),
    },
    fetch: async () => ({
      ok: true,
      json: async () => ({
        health: { status: 'healthy', last_success_at: '2026-12-15T09:00:00Z' },
        capabilities: {
          streaming_chat: { available: true, reason: '已支持 SSE 实时流式输出' },
          reasoning_summary: { available: false, reason: '模型 deepseek-chat 不返回推理摘要字段' },
          file_read: { available: true, reason: '支持工作区路径边界内的受控文件读取' },
          office_analysis: { available: true, reason: '支持办公文档解析' },
          image_understanding: { available: false, reason: 'DeepSeek 文本对话接口不支持多模态图片输入' },
          desktop_control: { available: false, reason: '规划于 v0.1.3，当前未启用' },
          multi_agent: { available: false, reason: '规划于 v0.1.4，当前为单会话运行时' },
          sandbox_isolation: { available: true, reason: '已启用工作区边界校验' },
        },
      }),
    }),
  };

  vm.runInNewContext(snippet, sandbox);
  await sandbox.window.ccodeRefreshRuntimeCapabilities();

  assert.equal(children.length, 8);
  const byKey = Object.fromEntries(children.map((el) => [el.dataset.cap, el]));
  assert.equal(byKey.streaming_chat.dataset.available, 'true');
  assert.equal(byKey.reasoning_summary.dataset.available, 'false');
  assert.equal(byKey.image_understanding.dataset.available, 'false');
  assert.equal(byKey.desktop_control.dataset.available, 'false');
  assert.equal(byKey.multi_agent.dataset.available, 'false');
  assert.match(byKey.image_understanding.title, /不支持多模态图片输入/);
  assert.equal(notes.hidden, false);
  assert.ok(noteChildren.length >= 3);
  assert.match(badge.textContent, /健康/);
  assert.match(badge.textContent, /最近成功/);
});
