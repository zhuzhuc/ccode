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
