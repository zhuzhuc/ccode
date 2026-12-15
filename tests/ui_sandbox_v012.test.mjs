import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const chatSrc = fs.readFileSync(new URL('../src/ccode/static/chat.js', import.meta.url), 'utf8');
const htmlSrc = fs.readFileSync(new URL('../src/ccode/static/index.html', import.meta.url), 'utf8');

test('v0.1.2 UI exposes 6 sandbox modes, live isolation scope, fail-closed banner, and backup restore', () => {
  assert.match(htmlSrc, /id="composerSandboxBtn"/);
  assert.match(htmlSrc, /id="composerSandboxPop"/);
  assert.match(chatSrc, /sandbox_mode:\s*typeof getSandboxMode === 'function'/);

  const start = chatSrc.indexOf('let chatMode = \'agent\';');
  const end = chatSrc.indexOf('function getChatMode()', start);
  assert.ok(start >= 0 && end > start, 'sandbox UI helpers should exist in chat.js');
  const snippet = chatSrc.slice(start, end);

  const btn = { dataset: {}, title: '', classList: { _set: new Set(), toggle(c, v) { v ? this._set.add(c) : this._set.delete(c); } }, setAttribute() {} };
  const lbl = { textContent: '' };
  const pop = { innerHTML: '', hidden: true, querySelectorAll: () => [], querySelector: () => null };
  const elements = { composerSandboxBtn: btn, composerSandboxLabel: lbl, composerSandboxPop: pop };

  const sandbox = {
    globalThis: {},
    window: {},
    lang: 'zh',
    conversationId: 'c-sb-ui',
    $: (id) => elements[id] || null,
    esc: (s) => String(s ?? ''),
    setChatMode() {},
    toast() {},
    Promise,
    Array,
    String,
  };
  sandbox.globalThis = sandbox;

  vm.runInNewContext(snippet, sandbox);

  // Healthy workspace mode renders 6 modes + real OS sandbox & credential backend + backup restore
  sandbox.ccodeRenderSandboxPopover(
    {
      fail_closed: false,
      mode: 'isolated',
      platform_isolation: { os_sandbox_mechanism: 'macos_seatbelt_and_rlimit' },
      credential_isolation: { backend: 'macos_keychain' },
      effective_scope: {
        file_access_zh: '临时工作区',
        network_zh: '默认关闭',
        desktop_zh: '隔离桌面',
        authorized_roots: ['/tmp/ws'],
        network_grants: [],
      },
    },
    [{ backup_id: 'bak123', original_path: '/tmp/ws/app.py' }]
  );
  assert.match(pop.innerHTML, /纯对话/);
  assert.match(pop.innerHTML, /只读/);
  assert.match(pop.innerHTML, /工作区/);
  assert.match(pop.innerHTML, /办公/);
  assert.match(pop.innerHTML, /Computer Use/);
  assert.match(pop.innerHTML, /隔离环境/);
  assert.match(pop.innerHTML, /macOS Seatbelt \+ rlimit/);
  assert.match(pop.innerHTML, /macOS Keychain/);
  assert.match(pop.innerHTML, /data-sb-restore="bak123"/);

  // Fail-closed status shows banner, disables non-chat modes, and updates button badge
  sandbox.ccodeRenderSandboxPopover({
    fail_closed: true,
    init_error: 'disk readonly',
    mode: 'chat_only',
    platform_isolation: { os_sandbox_mechanism: 'macos_seatbelt_and_rlimit' },
    credential_isolation: { backend: 'macos_keychain' },
    effective_scope: { file_access_zh: '禁止（沙箱未就绪）', network_zh: '仅模型服务', desktop_zh: '禁止' },
  });
  assert.match(pop.innerHTML, /隔离初始化失败/);
  assert.match(pop.innerHTML, /data-sb-mode="workspace" disabled/);
  assert.doesNotMatch(pop.innerHTML, /data-sb-mode="chat_only" disabled/);

  sandbox.updateSandboxButton({ fail_closed: true, mode: 'chat_only' });
  assert.equal(btn.dataset.sandbox, 'fail_closed');
  assert.equal(lbl.textContent, '沙箱封闭');
  assert.equal(btn.classList._set.has('is-fail-closed'), true);
});
