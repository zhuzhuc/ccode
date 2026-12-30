import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const htmlSrc = fs.readFileSync(new URL('../src/ccode/static/index.html', import.meta.url), 'utf8');
const cuSrc = fs.readFileSync(new URL('../src/ccode/static/computer-use.js', import.meta.url), 'utf8');

function mkEl(id = '') {
  const listeners = {};
  const classes = new Set();
  return {
    id,
    textContent: '',
    innerHTML: '',
    className: '',
    title: '',
    hidden: false,
    disabled: false,
    value: '',
    dataset: {},
    style: {},
    classList: {
      add: c => classes.add(c),
      remove: c => classes.delete(c),
      toggle: (c, f) => (f === undefined ? (classes.has(c) ? classes.delete(c) : classes.add(c)) : (f ? classes.add(c) : classes.delete(c))),
      contains: c => classes.has(c),
    },
    addEventListener(type, fn) { (listeners[type] ||= []).push(fn); },
    dispatch(type, ev = {}) { for (const fn of listeners[type] || []) fn({ currentTarget: this, ...ev }); },
    click() { this.dispatch('click'); },
    focus() { this._focused = true; },
    querySelectorAll: () => [],
    querySelector: () => null,
    replaceChildren() {},
  };
}

function buildSandbox() {
  const els = {
    cuStateBadge: mkEl('cuStateBadge'),
    cuCurrentApp: mkEl('cuCurrentApp'),
    cuPreviewWrap: mkEl('cuPreviewWrap'),
    cuPermLine: mkEl('cuPermLine'),
    cuStageTimings: mkEl('cuStageTimings'),
    cuRecoveryBar: mkEl('cuRecoveryBar'),
    cuRecoveryCategory: mkEl('cuRecoveryCategory'),
    cuRecoveryMessage: mkEl('cuRecoveryMessage'),
    cuRecoveryActionBtn: mkEl('cuRecoveryActionBtn'),
    cuApprovalList: mkEl('cuApprovalList'),
    cuTimeline: mkEl('cuTimeline'),
    cuPauseBtn: mkEl('cuPauseBtn'),
    cuEmergencyBtn: mkEl('cuEmergencyBtn'),
    cuWindowPicker: mkEl('cuWindowPicker'),
    cuCopyReport: mkEl('cuCopyReport'),
    cuScreenSettings: mkEl('cuScreenSettings'),
    composerModel: mkEl('composerModel'),
  };
  els.cuRecoveryBar.hidden = true;
  els.cuStageTimings.hidden = true;
  els.cuScreenSettings.hidden = true;

  const docListeners = {};
  const winListeners = {};
  const fetchCalls = [];
  const copied = [];
  const intervals = [];

  const sandbox = {
    globalThis: {},
    lang: 'zh',
    conversationId: 'c-v22',
    document: {
      hidden: false,
      getElementById: id => els[id] || null,
      createElement: () => mkEl(),
      addEventListener(type, fn) { (docListeners[type] ||= []).push(fn); },
    },
    window: {
      addEventListener(type, fn) { (winListeners[type] ||= []).push(fn); },
    },
    navigator: {
      clipboard: { writeText: async text => { copied.push(text); } },
    },
    fetch: async (url, opts) => {
      fetchCalls.push({ url, method: opts?.method || 'GET', body: opts?.body || null });
      if (url.startsWith('/api/computer/diagnostic')) {
        return {
          ok: true,
          json: async () => ({
            version: '3.0.0',
            platform: 'win32',
            os_version: 'Windows 11',
            phase: 'execute',
            category: 'quota_limit',
            failed_step: { step: 1, action_type: 'click', verification_status: 'failed', reason_code: 'quota_limit' },
            permissions: { accessibility: true, screen_recording: true },
            duration_ms: { queue_ms: 4, model_ms: 88 },
            generated_at: '2026-12-30T00:00:00Z',
          }),
        };
      }
      return {
        ok: true,
        json: async () => ({
          session: { conversation_id: 'c-v22', state: 'running', task_active: false, generation: 1 },
          recheck: { permissions_ok: true, window_present: true, replayed: false },
          diagnostic: { version: '3.0.0', platform: 'win32', phase: 'idle', category: 'none', duration_ms: {} },
        }),
      };
    },
    setInterval(fn, ms) {
      const id = intervals.length + 1;
      intervals.push({ id, fn, ms, cleared: false });
      return id;
    },
    clearInterval(id) {
      const item = intervals.find(x => x.id === id);
      if (item) item.cleared = true;
    },
    toast() {},
    Date, Math, Array, String, Number, Set, JSON, encodeURIComponent,
  };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(cuSrc, sandbox);
  for (const fn of docListeners.DOMContentLoaded || []) fn();
  return { sandbox, els, docListeners, winListeners, fetchCalls, copied, intervals };
}

test('CU-07 preview badge distinguishes local-only vs shared-with-model and shows OCR redaction warning', () => {
  const { sandbox, els } = buildSandbox();

  sandbox.ccodeRenderComputerPanel({
    session: { conversation_id: 'c-v22', state: 'running', generation: 1 },
    latest_preview: {
      url: '/api/computer/screenshots/shot0000000001',
      app: 'Notepad',
      width: 640,
      height: 400,
      redacted_regions: 1,
      shared_with_model: false,
      ocr_redaction_warning: true,
      created_at: 100,
    },
  });
  assert.match(els.cuPreviewWrap.innerHTML, /仅本地预览/);
  assert.match(els.cuPreviewWrap.innerHTML, /OCR 脱敏不可用/);

  sandbox.ccodeRenderComputerPanel({
    session: { conversation_id: 'c-v22', state: 'running', generation: 1 },
    latest_preview: {
      url: '/api/computer/screenshots/shot0000000002',
      app: 'Notepad',
      width: 640,
      height: 400,
      redacted_regions: 3,
      shared_with_model: true,
      ocr_redaction_warning: false,
      created_at: 200,
    },
  });
  assert.match(els.cuPreviewWrap.innerHTML, /已脱敏共享给模型（遮挡 3 处）/);
  assert.doesNotMatch(els.cuPreviewWrap.innerHTML, /OCR 脱敏不可用/);
});

test('CU-16 recovery bar renders all 5 canonical categories with ONE primary action and reconnect recheck never replays', async () => {
  assert.match(htmlSrc, /id="cuRecoveryBar"/);
  assert.match(htmlSrc, /id="cuRecoveryActionBtn"/);
  const { sandbox, els, winListeners, fetchCalls } = buildSandbox();

  const cases = [
    ['permission_missing', '权限缺失', 'open_permissions'],
    ['target_closed', '目标已关闭', 'reselect_window'],
    ['model_offline', '模型不可用', 'switch_model'],
    ['quota_limit', '额度受限', 'switch_account'],
    ['action_unconfirmed', '结果待确认', 'recheck_state'],
  ];

  for (const [cat, zhLabel, action] of cases) {
    sandbox.ccodeRenderComputerPanel({
      session: { conversation_id: 'c-v22', state: 'paused', generation: 1 },
      error: {
        category: cat,
        message: 'err-' + cat,
        next_step: { action, label: '主操作-' + cat, detail: 'detail' },
      },
    });
    assert.equal(els.cuRecoveryBar.hidden, false);
    assert.equal(els.cuRecoveryBar.dataset.category, cat);
    assert.equal(els.cuRecoveryCategory.textContent, zhLabel);
    assert.equal(els.cuRecoveryActionBtn.textContent, '主操作-' + cat);
    assert.equal(els.cuRecoveryActionBtn.dataset.action, action);
  }

  // Reconnect (`online` event) triggers read-only GET /api/computer/status?recheck=1 and NEVER POSTs /action
  fetchCalls.length = 0;
  for (const fn of winListeners.online || []) fn();
  await new Promise(setImmediate);
  assert.equal(fetchCalls.length, 1);
  assert.equal(fetchCalls[0].method, 'GET');
  assert.match(fetchCalls[0].url, /\/api\/computer\/status\?conversation_id=c-v22&recheck=1$/);
  assert.equal(fetchCalls.some(c => c.url.includes('/action')), false);
});

test('CU-18 polling pauses when document.hidden is true and renders all stage timings', () => {
  assert.match(htmlSrc, /id="cuStageTimings"/);
  const { sandbox, els, fetchCalls, intervals } = buildSandbox();

  sandbox.ccodeRenderComputerPanel({
    session: { conversation_id: 'c-v22', state: 'running', task_active: true, generation: 1 },
    diagnostic: {
      version: '3.0.0',
      platform: 'win32',
      phase: 'execute',
      category: 'none',
      duration_ms: { queue_ms: 5, window_ms: 12, controls_ms: 18, first_frame_ms: 42, model_ms: 210, verification_ms: 33 },
    },
  });
  assert.equal(els.cuStageTimings.hidden, false);
  assert.match(els.cuStageTimings.textContent, /队列 5ms/);
  assert.match(els.cuStageTimings.textContent, /首帧 42ms/);
  assert.match(els.cuStageTimings.textContent, /校验 33ms/);

  // Polling timer skips fetches while document is hidden
  assert.equal(intervals.length, 1);
  fetchCalls.length = 0;
  sandbox.document.hidden = true;
  intervals[0].fn();
  assert.equal(fetchCalls.length, 0);

  sandbox.document.hidden = false;
  intervals[0].fn();
  assert.equal(fetchCalls.length, 1);
});

test('CU-23 copy report fetches fresh sanitized /api/computer/diagnostic before copying to clipboard', async () => {
  const { els, fetchCalls, copied } = buildSandbox();
  fetchCalls.length = 0;
  els.cuCopyReport.click();
  await new Promise(r => setTimeout(r, 15));
  assert.equal(fetchCalls.some(c => c.url.startsWith('/api/computer/diagnostic?conversation_id=c-v22')), true);
  assert.equal(copied.length, 1);
  const parsed = JSON.parse(copied[0]);
  assert.equal(parsed.category, 'quota_limit');
  assert.equal(parsed.failed_step.action_type, 'click');
});
