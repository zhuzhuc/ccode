import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const htmlSrc = fs.readFileSync(new URL('../src/ccode/static/index.html', import.meta.url), 'utf8');
const cuSrc = fs.readFileSync(new URL('../src/ccode/static/computer-use.js', import.meta.url), 'utf8');

test('v0.1.3 UI Computer panel renders preview, controls, high-risk approval card, timeline, and C17 emergency hotkey', () => {
  assert.match(htmlSrc, /data-rb-tab="computer"/);
  assert.match(htmlSrc, /data-sec="computer"/);
  assert.match(htmlSrc, /id="cuEmergencyBtn"/);
  assert.match(htmlSrc, /computer-use\.js/);

  const mkEl = () => ({
    textContent: '',
    className: '',
    innerHTML: '',
    hidden: false,
    value: '',
    dataset: {},
    querySelectorAll: () => [],
    querySelector: () => null,
    addEventListener() {},
  });
  const els = {
    cuStateBadge: mkEl(),
    cuCurrentApp: mkEl(),
    cuPreviewWrap: mkEl(),
    cuPermLine: mkEl(),
    cuApprovalList: mkEl(),
    cuTimeline: mkEl(),
    cuPauseBtn: mkEl(),
    cuEmergencyBtn: mkEl(),
    cuWindowPicker: mkEl(),
    cuShareImage: mkEl(),
    cuTaskStatus: mkEl(),
    rbTabComputerCount: mkEl(),
  };

  const sandbox = {
    globalThis: {},
    window: {},
    lang: 'zh',
    conversationId: 'c-cu-ui',
    document: {
      getElementById: (id) => els[id] || null,
      addEventListener() {},
    },
    Date,
    Math,
    Array,
    String,
    Number,
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(cuSrc, sandbox);

  els.cuShareImage.checked = true;
  const approval = {phase:'approval', summary:'请核对本次操作'};
  sandbox.ccodeComputerProgress(approval, 'other');
  assert.equal(els.cuShareImage.checked, true);
  assert.equal(els.cuTaskStatus.textContent, '');
  sandbox.ccodeComputerProgress(approval, 'c-cu-ui');
  assert.equal(els.cuShareImage.checked, false);
  assert.equal(els.cuTaskStatus.textContent, approval.summary);
  els.cuShareImage.checked = true;
  sandbox.ccodeResetComputerPanel();
  assert.equal(els.cuShareImage.checked, false);
  assert.notEqual(els.cuTaskStatus.textContent, approval.summary);

  // C17 global emergency stop hotkey detection
  assert.equal(sandbox.ccodeIsEmergencyStopKey({ key: 'Escape', shiftKey: true, metaKey: true, ctrlKey: false }), true);
  assert.equal(sandbox.ccodeIsEmergencyStopKey({ key: 'Escape', shiftKey: true, metaKey: false, ctrlKey: true }), true);
  assert.equal(sandbox.ccodeIsEmergencyStopKey({ key: 'Escape', shiftKey: false, metaKey: true, ctrlKey: false }), false);

  // Render Computer panel with preview, high-risk approval card, and C20 timeline
  sandbox.ccodeRenderComputerPanel(
    {
      emergency_stopped: false,
      session: { state: 'running', authorized_app: 'TextEdit', authorized_hwnd: 101, authorized_title: 'Draft.txt' },
      latest_preview: { url: '/api/computer/screenshots/s1', app: 'TextEdit', width: 640, height: 400, redacted_regions: 2, created_at: 1000 },
      system_permissions: { accessibility: true, screen_recording: true },
      pending_approvals: [
        {
          token: 'tok-high',
          action: 'delete',
          scope: 'TextEdit#101',
          purpose: '删除旧文档',
          data_destination: '本机回收站',
          requires_extra_confirm: true,
          allow_session_scope: false,
        },
      ],
      timeline: [
        { action: 'click', target: 'Save', duration_ms: 42, status: 'ok', verification_detail: '已验证界面变化' },
      ],
    },
    [{ hwnd: 101, app: 'TextEdit', title: 'Draft.txt' }]
  );

  assert.equal(els.cuStateBadge.textContent, '执行中');
  assert.match(els.cuCurrentApp.textContent, /TextEdit/);
  assert.match(els.cuPreviewWrap.innerHTML, /已遮挡 2 处隐私区/);
  assert.match(els.cuPermLine.textContent, /辅助功能 已允许/);
  assert.equal(els.cuApprovalList.hidden, false);
  assert.match(els.cuApprovalList.innerHTML, /操作/);
  assert.match(els.cuApprovalList.innerHTML, /范围/);
  assert.match(els.cuApprovalList.innerHTML, /用途/);
  assert.match(els.cuApprovalList.innerHTML, /数据去向/);
  assert.match(els.cuApprovalList.innerHTML, /cu-extra-cb/);
  assert.doesNotMatch(els.cuApprovalList.innerHTML, /allow_session/);
  assert.match(els.cuTimeline.innerHTML, /42 ms/);

  // macOS nested items[] permission parsing
  sandbox.ccodeRenderComputerPanel(
    {
      emergency_stopped: false,
      session: { state: 'idle' },
      system_permissions: {
        supported: true,
        items: [
          { id: 'accessibility', granted: true },
          { id: 'screen_recording', granted: false },
        ],
      },
      pending_approvals: [],
      timeline: [],
    },
    []
  );
  assert.match(els.cuPermLine.textContent, /辅助功能 已允许 · 屏幕录制 未授权/);

  // Windows UAC/UIPI permission status display
  sandbox.ccodeRenderComputerPanel(
    {
      emergency_stopped: false,
      session: { state: 'idle' },
      system_permissions: { platform: 'windows', accessibility: true, screen_recording: true, elevated: false },
      pending_approvals: [],
      timeline: [],
    },
    []
  );
  assert.match(els.cuPermLine.textContent, /Windows/);
  assert.match(els.cuPermLine.textContent, /UAC\/UIPI/);
  sandbox.ccodeRenderComputerPanel({pending_approvals:[{
    action:'visual_click', token:'point', purpose:'<tile>', visual_target:{shot_id:'abcdef01234567', x:265, y:525}
  }]});
  assert.match(els.cuApprovalList.innerHTML, /left:26.5%;top:52.5%/);
  assert.match(els.cuApprovalList.innerHTML, /screenshots\/abcdef01234567/);
  assert.match(els.cuApprovalList.innerHTML, /data-token="point" disabled/);
  assert.doesNotMatch(els.cuApprovalList.innerHTML, /<tile>/);
});

test('Floating PiP HUD defaults to pure target-window preview, reveals minimal hover/focus controls, and auto-hides on finish/failure', () => {
  assert.match(htmlSrc, /id="cuFloatingHud"/);
  assert.match(htmlSrc, /id="cuHudCursor"/);
  assert.match(htmlSrc, /id="cuHudRipple"/);
  assert.match(htmlSrc, /id="cuHudControls"/);
  assert.match(htmlSrc, /id="cuHudToggleBtn"/);
  // Clutter removed from floating HUD markup (moved to Computer panel / expandable chat activity)
  for (const removedId of ['cuHudApp', 'cuHudState', 'cuHudRes', 'cuHudCoord', 'cuHudCursorTag', 'cuHudStep', 'cuHudApproval', 'cuHudRefreshBtn']) {
    assert.doesNotMatch(htmlSrc, new RegExp(`id="${removedId}"`), `Floating HUD must not render ${removedId}`);
  }

  const mkClassList = () => {
    const set = new Set();
    return {
      add: (c) => set.add(c),
      remove: (c) => set.delete(c),
      toggle: (c, force) => (force === undefined ? (set.has(c) ? set.delete(c) : set.add(c)) : (force ? set.add(c) : set.delete(c))),
      contains: (c) => set.has(c),
    };
  };
  const mkEl = (id) => {
    const listeners = {};
    const el = {
      id,
      textContent: '',
      className: '',
      innerHTML: '',
      src: '',
      title: '',
      hidden: true,
      disabled: false,
      checked: false,
      value: '',
      offsetWidth: 26,
      style: {},
      dataset: {},
      attrs: {},
      classList: mkClassList(),
      querySelectorAll: () => [],
      querySelector: () => null,
      setAttribute(k, v) { this.attrs[k] = v; },
      addEventListener(type, fn) { (listeners[type] ||= []).push(fn); },
      dispatch(type, ev = {}) { for (const fn of listeners[type] || []) fn(ev); },
      contains(target) { return target === el || target === els.cuHudPauseBtn || target === els.cuHudTakeoverBtn || target === els.cuHudEmergencyBtn; },
      blur() {},
    };
    return el;
  };
  const els = {
    cuFloatingHud: mkEl('cuFloatingHud'),
    cuHudStage: mkEl('cuHudStage'),
    cuHudImg: mkEl('cuHudImg'),
    cuHudEmpty: mkEl('cuHudEmpty'),
    cuHudCursor: mkEl('cuHudCursor'),
    cuHudRipple: mkEl('cuHudRipple'),
    cuHudControls: mkEl('cuHudControls'),
    cuHudPauseBtn: mkEl('cuHudPauseBtn'),
    cuHudTakeoverBtn: mkEl('cuHudTakeoverBtn'),
    cuHudEmergencyBtn: mkEl('cuHudEmergencyBtn'),
    cuTaskStatus: mkEl('cuTaskStatus'),
    cuShareImage: mkEl('cuShareImage'),
    cuShareImageWrap: mkEl('cuShareImageWrap'),
    cuShareImageText: mkEl('cuShareImageText'),
    cuStateBadge: mkEl('cuStateBadge'),
    cuApprovalList: mkEl('cuApprovalList'),
    cuCurrentApp: mkEl('cuCurrentApp'),
    cuPreviewWrap: mkEl('cuPreviewWrap'),
    cuPermLine: mkEl('cuPermLine'),
    cuTimeline: mkEl('cuTimeline'),
    cuPauseBtn: mkEl('cuPauseBtn'),
    cuEmergencyBtn: mkEl('cuEmergencyBtn'),
    cuWindowPicker: mkEl('cuWindowPicker'),
    rbTabComputerCount: mkEl('rbTabComputerCount'),
  };

  const docListeners = {};
  const nativeUpdates = [];
  const pointers = [];
  let resetPulse;
  let panelOpened = 0;
  const sandbox = {
    globalThis: {},
    window: {
      addEventListener() {},
      ccodeNative: {
        updateComputerCursor: item => pointers.push(item),
        hasNativeComputerHud: false,
        updateComputerHud: (payload) => nativeUpdates.push(payload),
      },
    },
    lang: 'zh',
    selectedProvider: 'deepseek',
    conversationId: 'c-hud',
    setTimeout(fn) { resetPulse = fn; },
    clearTimeout() {},
    document: {
      getElementById: (id) => els[id] || null,
      addEventListener(type, fn) { (docListeners[type] ||= []).push(fn); },
    },
    openRightbar() { panelOpened++; },
    activateRightbarTab() { panelOpened++; },
    Date,
    Math,
    Array,
    String,
    Number,
    Set,
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(cuSrc, sandbox);
  for (const fn of docListeners.DOMContentLoaded || []) fn();

  // DeepSeek does not accept images -> share checkbox disabled with truthful copy
  assert.equal(els.cuShareImage.disabled, true);
  assert.equal(els.cuShareImage.checked, false);
  assert.match(els.cuShareImageText.textContent, /不支持图片输入/);

  // Switching to an image-capable provider re-enables target-window share checkbox
  sandbox.selectedProvider = 'openai';
  sandbox.ccodeComputerSyncShareCapability();
  assert.equal(els.cuShareImage.disabled, false);
  assert.match(els.cuShareImageText.textContent, /目标窗口脱敏截图/);

  sandbox.ccodeComputerProgress({phase:'authorize', state:'running',
    cursor:{x:400, y:310, rel_x:.5, rel_y:.5, action:'preview', seq:2}}, 'c-hud');
  assert.equal(pointers.at(-1).action, 'move');
  assert.equal(pointers.at(-1).animate, false);
  assert.equal(els.cuHudRipple.classList.contains('is-pop'), false);

  // 1. Default running state: preview + pointer only; minimal controls stay hidden
  sandbox.ccodeComputerProgress({
    phase: 'execute',
    summary: '正在点击 QQMusic.exe 中的搜索框',
    app: 'QQMusic.exe',
    window_title: 'QQ音乐',
    state: 'running',
    preview_url: '/api/computer/screenshots/abc12345678901',
    preview_ts: 1700000000,
    preview_width: 1200,
    preview_height: 760,
    cursor: { x: 640, y: 420, rel_x: 0.42, rel_y: 0.35, action: 'click', label: 'Search', seq: 3 },
  }, 'c-hud');

  assert.equal(els.cuFloatingHud.hidden, false);
  assert.equal(els.cuHudImg.hidden, false);
  assert.match(els.cuHudImg.src, /screenshots\/abc12345678901/);
  assert.equal(els.cuHudCursor.hidden, false);
  assert.equal(pointers.at(-1).action, 'click');
  assert.equal(pointers.at(-1).x, 640);
  assert.equal(pointers.at(-1).animate, true);
  resetPulse();
  assert.equal(pointers.at(-1).action, 'move');
  assert.equal(els.cuHudCursor.style.left, '42.0%');
  assert.equal(els.cuHudCursor.style.top, '35.0%');
  assert.equal(els.cuHudRipple.classList.contains('is-pop'), true);
  assert.equal(els.cuHudControls.hidden, true);
  assert.equal(els.cuFloatingHud.dataset.controls, 'hidden');
  assert.equal(nativeUpdates.at(-1).visible, true);
  assert.equal(nativeUpdates.at(-1).minimal, true);

  // 2. Hover shows only minimal controls (Pause / Takeover / Stop); mouseleave hides them
  els.cuFloatingHud.dispatch('mouseenter');
  assert.equal(els.cuHudControls.hidden, false);
  assert.equal(els.cuFloatingHud.dataset.controls, 'visible');
  assert.equal(els.cuHudPauseBtn.textContent, '暂停');
  assert.equal(els.cuHudTakeoverBtn.textContent, '接管');
  assert.equal(els.cuHudEmergencyBtn.textContent, '停止');
  els.cuFloatingHud.dispatch('mouseleave');
  assert.equal(els.cuHudControls.hidden, true);
  assert.equal(els.cuFloatingHud.dataset.controls, 'hidden');

  // 3. Keyboard focusin reveals minimal controls; focusout hides them
  els.cuFloatingHud.dispatch('focusin');
  assert.equal(els.cuHudControls.hidden, false);
  assert.equal(els.cuFloatingHud.dataset.controls, 'visible');
  els.cuFloatingHud.dispatch('focusout', { relatedTarget: null });
  assert.equal(els.cuHudControls.hidden, true);
  assert.equal(els.cuFloatingHud.dataset.controls, 'hidden');

  // 4. Approval phase opens Computer panel instead of cluttering floating HUD
  sandbox.ccodeShowComputer = () => { panelOpened++; };
  sandbox.ccodeComputerProgress({
    phase: 'approval',
    summary: '请在 Computer 面板核对本次操作与数据去向。',
    app: 'QQMusic.exe',
    state: 'running',
    pending_approvals: [{ token: 'tok-1', action: 'observe', scope: 'QQMusic.exe#101', purpose: '测试' }],
  }, 'c-hud');
  assert.equal(panelOpened >= 1, true);
  assert.equal(els.cuHudControls.hidden, true);

  // 5. Task failure auto-hides floating HUD and never shows contradictory "已就绪"
  sandbox.ccodeComputerProgress({ phase: 'end', status: 'failed', ok: false, state: 'running', summary: '桌面任务未完成' }, 'c-hud');
  assert.equal(els.cuFloatingHud.hidden, true);
  assert.equal(nativeUpdates.at(-1).visible, false);
  sandbox.ccodeRenderComputerPanel({
    emergency_stopped: false,
    session: { state: 'running', task_active: false, authorized_app: 'QQMusic.exe', authorized_hwnd: 101 },
    pending_approvals: [],
    timeline: [],
  }, []);
  assert.equal(els.cuFloatingHud.hidden, true);
  assert.equal(els.cuStateBadge.textContent, '任务未完成');
  assert.doesNotMatch(els.cuStateBadge.textContent, /已就绪|待命/);

  // 6. Task completion also auto-hides floating HUD
  sandbox.ccodeComputerProgress({ phase: 'execute', state: 'running', app: 'QQMusic.exe', preview_url: '/api/computer/screenshots/s2' }, 'c-hud');
  assert.equal(els.cuFloatingHud.hidden, false);
  sandbox.ccodeComputerProgress({ phase: 'end', status: 'completed', ok: true, state: 'running', summary: '桌面任务已完成' }, 'c-hud');
  assert.equal(els.cuFloatingHud.hidden, true);
  assert.equal(nativeUpdates.at(-1).visible, false);

  assert.equal(pointers.at(-1), null);

  // 7. Native macOS bridge hides DOM HUD when hasNativeComputerHud=true
  sandbox.window.ccodeNative.hasNativeComputerHud = true;
  sandbox.ccodeComputerHudShow();
  assert.equal(els.cuFloatingHud.hidden, true);
  assert.equal(nativeUpdates.at(-1).visible, true);
});

test('Failed Computer Use chat turn collapses steps, shows failure once, and offers switch-model + takeover actions', () => {
  const harnessSrc = fs.readFileSync(new URL('../src/ccode/static/harness.js', import.meta.url), 'utf8');
  const mkNode = (tag = 'div') => {
    const cls = new Set();
    const listeners = {};
    const node = {
      tag,
      className: '',
      textContent: '',
      innerHTML: '',
      hidden: false,
      open: true,
      dataset: {},
      children: [],
      classList: {
        add: (c) => cls.add(c),
        remove: (c) => cls.delete(c),
        toggle: (c, f) => (f === undefined ? (cls.has(c) ? cls.delete(c) : cls.add(c)) : (f ? cls.add(c) : cls.delete(c))),
        contains: (c) => cls.has(c),
      },
      appendChild(child) { this.children.push(child); return child; },
      prepend(child) { this.children.unshift(child); return child; },
      setAttribute() {},
      before() {},
      remove() {},
      replaceChildren(...items) { this.children = items; },
      querySelector(sel) {
        if (sel === '.ha-label') return labelEl;
        if (sel === '.ha-meta') return metaEl;
        if (sel === '.ha-duration') return durEl;
        return null;
      },
      querySelectorAll: () => [],
      addEventListener(type, fn) { (listeners[type] ||= []).push(fn); },
      click() { for (const fn of listeners.click || []) fn(); },
    };
    return node;
  };
  const labelEl = mkNode('span');
  const metaEl = mkNode('span');
  const durEl = mkNode('span');
  const modelBtn = mkNode('button');
  let modelPickerClicks = 0;
  let takeoverCalls = 0;
  modelBtn.addEventListener('click', () => { modelPickerClicks++; });

  const ctx = {
    Date, Map, Set, Array, String, Number,
    lang: 'zh',
    chatHistory: [],
    window: {
      __ccodeBulkRender: true,
      ccodeComputerTakeover: () => { takeoverCalls++; },
    },
    document: {
      createElement: (tag) => mkNode(tag),
      getElementById: (id) => (id === 'composerModel' ? modelBtn : null),
    },
    chatNearBottom: () => false,
    addMessageTools() {},
    bindListedNames() {},
    saveChatHistory() {},
    formatTurnDuration: () => '2s',
    renderMarkdown: (t) => t,
    regenIcon: () => '',
    regenerateLast() {},
    t: (k) => k,
  };
  vm.runInNewContext(harnessSrc + '\nglobalThis.__HarnessTurn = HarnessTurn;', ctx);
  const turn = Object.create(ctx.__HarnessTurn.prototype);
  turn.mode = 'agent';
  turn.started = Date.now() - 2000;
  turn.elapsed = 2000;
  turn.finished = false;
  turn._userToggledActivity = false;
  turn.steps = new Map([
    ['cu-1', { call_id: 'cu-1', type: 'computer', tool: 'computer_use', phase: 'launch', summary: '已打开并锁定窗口 · QQMusic.exe', status: 'completed', ok: true }],
    ['cu-2', { call_id: 'cu-2', type: 'computer', tool: 'computer_use', phase: 'end', summary: '桌面任务未完成', status: 'failed', ok: false }],
  ]);
  turn.events = [{ call_id: 'cu-1' }, { call_id: 'cu-2' }];
  turn.pending = mkNode('div');
  turn.liveFoot = mkNode('div');
  turn.answerEl = mkNode('div');
  turn.root = mkNode('div');
  turn.activity = mkNode('details');
  turn.activity.open = true;
  turn.renderAnswerText = function () { this.answerEl.textContent = this.text; };

  const errMsg = '当前窗口「QQMusic.exe」没有可读取的控件（悬浮窗画面仅为本地预览，未发送给模型）。当前通道 deepseek / deepseek-flash 不支持图片输入，无法使用视觉定位。请切换至支持图片的模型后重试，或手动接管完成操作。';
  turn.answer(errMsg, {
    status: 'failed',
    persist: false,
    computerRecovery: { kind: 'switch_vision_model', provider: 'deepseek', model: 'deepseek-flash', app: 'QQMusic.exe' },
  });

  // Steps stay collapsed by default and concise heading avoids duplicating the error body
  assert.equal(turn.activity.open, false);
  assert.equal(labelEl.textContent, '桌面任务未完成');
  assert.equal(turn.answerEl.textContent, errMsg);
  assert.equal([...turn.steps.values()].some(s => s.summary === errMsg), false);

  // Actionable recovery chips open model picker (without silent switch) and trigger manual takeover
  const nextBar = turn.root.children.find(c => c.className.includes('harness-next-bar'));
  assert.ok(nextBar, 'Expected recovery action bar');
  const switchChip = nextBar.children.find(b => b.dataset.hnb === 'switch-vision-model');
  const takeoverChip = nextBar.children.find(b => b.dataset.hnb === 'computer-takeover');
  assert.ok(switchChip && takeoverChip);
  switchChip.click();
  takeoverChip.click();
  assert.equal(modelPickerClicks, 1);
  assert.equal(takeoverCalls, 1);
});

test('macOS: only a confirmed missing grant offers settings, with no automatic prompt', async () => {
  assert.match(htmlSrc, /id="cuScreenSettings" hidden/);
  const calls = [];
  let ready, click, focus;
  const btn = { hidden: true, addEventListener(type, cb) { if (type === 'click') click = cb; } };
  const els = { cuStateBadge: {}, cuPermLine: {}, cuScreenSettings: btn };
  const app = {
    lang: 'zh',
    document: {
      getElementById: id => els[id],
      addEventListener(type, cb) { if (type === 'DOMContentLoaded') ready = cb; },
    },
    window: { addEventListener(type, cb) { if (type === 'focus') focus = cb; } },
    fetch: async (url, opts) => {
      calls.push([url, opts]);
      return { ok: true, json: async () => ({}) };
    },
  };
  vm.runInNewContext(cuSrc, app);
  ready();
  const render = data => app.ccodeRenderComputerPanel({ system_permissions: { platform: 'macos', ...data } });
  app.ccodeResetComputerPanel();
  assert.match(els.cuPermLine.textContent, /屏幕录制 待检测/);
  render({ screen_recording: false, probe_errors: ['screen_recording'] });
  assert.match(els.cuPermLine.textContent, /屏幕录制 检测失败/);
  assert.equal(btn.hidden, true);
  render({ screen_recording: false, signing: { adhoc: true } });
  assert.match(els.cuPermLine.textContent, /临时签名/);
  assert.equal(btn.hidden, false);
  assert.equal(calls.length, 0);
  await click({ currentTarget: btn });
  assert.equal(calls[0][0], '/api/windows/open-privacy');
  assert.equal(calls[0][1].method, 'POST');
  assert.deepEqual(JSON.parse(calls[0][1].body), { pane: 'screen_recording' });
  focus();
  assert.match(calls[1][0], /^\/api\/computer\/status\?/);
  render({ screen_recording: true });
  assert.equal(btn.hidden, true);
  assert.match(els.cuPermLine.textContent, /屏幕录制 已允许/);
});
