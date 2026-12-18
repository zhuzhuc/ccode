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

test('v0.1.3.4 Floating PiP Mini-Window HUD renders live preview, animated AI cursor, ripple, and native macOS bridge', () => {
  assert.match(htmlSrc, /id="cuFloatingHud"/);
  assert.match(htmlSrc, /id="cuHudCursor"/);
  assert.match(htmlSrc, /id="cuHudRipple"/);
  assert.match(htmlSrc, /id="cuHudToggleBtn"/);

  const mkClassList = () => {
    const set = new Set();
    return {
      add: (c) => set.add(c),
      remove: (c) => set.delete(c),
      toggle: (c, force) => (force === undefined ? (set.has(c) ? set.delete(c) : set.add(c)) : (force ? set.add(c) : set.delete(c))),
      contains: (c) => set.has(c),
    };
  };
  const mkEl = () => ({
    textContent: '',
    className: '',
    innerHTML: '',
    src: '',
    title: '',
    hidden: true,
    value: '',
    offsetWidth: 26,
    style: {},
    dataset: {},
    classList: mkClassList(),
    querySelectorAll: () => [],
    querySelector: () => null,
    addEventListener() {},
  });
  const els = {
    cuFloatingHud: mkEl(),
    cuHudDot: mkEl(),
    cuHudApp: mkEl(),
    cuHudState: mkEl(),
    cuHudImg: mkEl(),
    cuHudEmpty: mkEl(),
    cuHudEmptyText: mkEl(),
    cuHudRes: mkEl(),
    cuHudStep: mkEl(),
    cuHudCursor: mkEl(),
    cuHudRipple: mkEl(),
    cuHudCursorTag: mkEl(),
    cuHudPauseBtn: mkEl(),
    cuHudEmergencyBtn: mkEl(),
    cuTaskStatus: mkEl(),
    cuShareImage: mkEl(),
  };

  const nativeUpdates = [];
  const sandbox = {
    globalThis: {},
    window: {
      ccodeNative: {
        hasNativeComputerHud: false,
        updateComputerHud: (payload) => nativeUpdates.push(payload),
      },
    },
    lang: 'zh',
    conversationId: 'c-hud',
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

  // Incoming Computer Use progress auto-shows HUD, positions virtual AI cursor & fires click ripple
  sandbox.ccodeComputerProgress({
    phase: 'execute',
    summary: '正在点击 Google Chrome 中的搜索框',
    app: 'Google Chrome',
    window_title: 'GitHub',
    state: 'running',
    preview_url: '/api/computer/screenshots/abc12345678901',
    preview_ts: 1700000000,
    preview_width: 1512,
    preview_height: 827,
    cursor: { x: 640, y: 420, rel_x: 0.42, rel_y: 0.35, action: 'click', label: 'Search', seq: 3 },
  }, 'c-hud');

  assert.equal(els.cuFloatingHud.hidden, false);
  assert.match(els.cuHudApp.textContent, /Google Chrome/);
  assert.equal(els.cuHudImg.hidden, false);
  assert.match(els.cuHudImg.src, /screenshots\/abc12345678901/);
  assert.equal(els.cuHudCursor.hidden, false);
  assert.equal(els.cuHudCursor.style.left, '42.0%');
  assert.equal(els.cuHudCursor.style.top, '35.0%');
  assert.match(els.cuHudCursorTag.textContent, /点击.*Search/);
  assert.equal(els.cuHudRipple.classList.contains('is-pop'), true);
  assert.equal(nativeUpdates.length >= 1, true);
  assert.equal(nativeUpdates.at(-1).visible, true);
  assert.equal(nativeUpdates.at(-1).cursor.seq, 3);

  let scheduled;
  sandbox.setTimeout = (cb, ms) => { if (ms === 5000) scheduled = cb; };
  sandbox.ccodeComputerProgress({phase:'end', state:'idle'}, 'c-hud');
  assert.equal(els.cuFloatingHud.classList.contains('is-collapsed'), false);
  assert.equal(typeof scheduled, 'function');
  scheduled();
  assert.equal(els.cuFloatingHud.classList.contains('is-collapsed'), true);
  sandbox.ccodeComputerProgress({phase:'execute', state:'running'}, 'c-hud');
  assert.equal(els.cuFloatingHud.classList.contains('is-collapsed'), false);

  // When running inside native macOS app (hasNativeComputerHud=true), DOM HUD stays hidden to avoid double overlay
  sandbox.window.ccodeNative.hasNativeComputerHud = true;
  sandbox.ccodeComputerHudShow();
  assert.equal(els.cuFloatingHud.hidden, true);
  assert.equal(nativeUpdates.at(-1).visible, true);
});

test('v0.1.3.4 Floating HUD renders inline approval, screen coordinates, quick window picker, and native approval bridge', () => {
  assert.match(htmlSrc, /id="cuHudCoord"/);
  assert.match(htmlSrc, /id="cuHudPickerWrap"/);
  assert.match(htmlSrc, /id="cuHudApproval"/);
  assert.match(htmlSrc, /id="cuQuickPrompts"/);

  const mkClassList = () => {
    const set = new Set();
    return {
      add: (c) => set.add(c),
      remove: (c) => set.delete(c),
      toggle: (c, force) => (force === undefined ? (set.has(c) ? set.delete(c) : set.add(c)) : (force ? set.add(c) : set.delete(c))),
      contains: (c) => set.has(c),
    };
  };
  const mkEl = () => ({
    textContent: '',
    className: '',
    innerHTML: '',
    src: '',
    title: '',
    hidden: true,
    value: '',
    offsetWidth: 26,
    style: {},
    dataset: {},
    classList: mkClassList(),
    querySelectorAll: () => [],
    querySelector: () => null,
    addEventListener() {},
  });
  const els = {
    cuFloatingHud: mkEl(),
    cuHudDot: mkEl(),
    cuHudApp: mkEl(),
    cuHudState: mkEl(),
    cuHudImg: mkEl(),
    cuHudEmpty: mkEl(),
    cuHudEmptyText: mkEl(),
    cuHudRes: mkEl(),
    cuHudCoord: mkEl(),
    cuHudPickerWrap: mkEl(),
    cuHudWindowPicker: mkEl(),
    cuHudApproval: mkEl(),
    cuHudStep: mkEl(),
    cuHudCursor: mkEl(),
    cuHudRipple: mkEl(),
    cuHudCursorTag: mkEl(),
    cuHudPauseBtn: mkEl(),
    cuHudEmergencyBtn: mkEl(),
    cuTaskStatus: mkEl(),
    cuShareImage: mkEl(),
    cuStateBadge: mkEl(),
  };

  const nativeUpdates = [];
  const sandbox = {
    globalThis: {},
    window: {
      ccodeNative: {
        hasNativeComputerHud: false,
        updateComputerHud: (payload) => nativeUpdates.push(payload),
      },
    },
    lang: 'zh',
    conversationId: 'c-hud-ap',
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

  // When unauthorized with windows available, quick picker renders in HUD
  sandbox.ccodeComputerHudShow();
  sandbox.ccodeRenderComputerPanel(
    { emergency_stopped: false, session: { state: 'idle' }, pending_approvals: [], timeline: [] },
    [{ hwnd: 77, app: 'Safari', title: 'Docs' }]
  );
  assert.equal(els.cuHudPickerWrap.hidden, false);
  assert.match(els.cuHudWindowPicker.innerHTML, /Safari/);

  // Incoming pending approval renders inline in HUD, shows coordinates, and forwards pendingApproval to native macOS HUD
  sandbox.ccodeComputerProgress({
    phase: 'approval',
    summary: '等待你批准桌面操作',
    app: 'Google Chrome',
    state: 'running',
    cursor: { x: 812, y: 304, rel_x: 0.5, rel_y: 0.4, action: 'click', label: 'Submit', seq: 5 },
    pending_approvals: [{
      token: 'tok-hud-1',
      action: 'click',
      scope: 'Google Chrome#101',
      purpose: '点击提交按钮',
      requires_extra_confirm: false,
      allow_session_scope: false,
    }],
  }, 'c-hud-ap');

  assert.equal(els.cuHudCoord.hidden, false);
  assert.equal(els.cuHudCoord.textContent, '812, 304');
  assert.equal(els.cuHudApproval.hidden, false);
  assert.match(els.cuHudApproval.innerHTML, /点击提交按钮/);
  assert.match(els.cuHudApproval.innerHTML, /data-hud-decision="allow_once"/);
  assert.equal(els.cuHudState.textContent, '待审批');
  assert.equal(nativeUpdates.at(-1).pendingApproval?.token, 'tok-hud-1');
  assert.equal(nativeUpdates.at(-1).stateLabel, '待审批');
});
