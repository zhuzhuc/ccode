"""Desktop tasks always run against a fake window; no OS input or network."""
import asyncio
import base64
import json
from dataclasses import replace

import pytest
from pydantic import ValidationError

from ccode.api_models import ChatRequest
from ccode.computer_use import ComputerUseController
from ccode.computer_use.agent_loop import DesktopRun, intent
from ccode.computer_use.planner import DECISION, DesktopPlanner, messages_for, planner_prompt
from test_computer_use_v013 import FakeDesktopAdapter

CID = "auto-test"


def request(message="点击保存按钮", **kw):
    return ChatRequest(conversation_id=CID, message=message, sandbox_mode="computer_use", stream=True, **kw)


@pytest.mark.parametrize("message, expected", [
    ("运行命令 printf partial", ""), ("运行本地验证", ""), ("运行记事本", "preview"),
    ("点击保存按钮", "act"), ("@computer describe the screen", "observe"),
    ("请帮我截图", "preview"), ("截图分析当前窗口", "observe"),
    ("how to click a button", ""), ("不要截图", ""), ("解释截图功能", ""),
    ("写一个 README", ""), ("@computer scroll down", "act"),
    ("修改输入框样式", ""), ("写一个点击按钮的脚本", ""), ("别点击保存", ""),
    ("never click save", ""), ("take a screenshot", "preview"), ("在记事本中输入 abc", "act"),
    ("切换到记事本窗口", "act"), ("切换到深色模式", ""), ("switch to Notepad", "act"),
    ("打开qq音乐播放回想", "act"), ("打开 QQ Music 并搜索测试", "act"),
    ("打开qq音乐截个图", "preview"), ("打开qq音乐", "preview"),
    ("播放回想", ""), ("别播放回想", ""), ("@computer 搜索测试", "act"),
])
def test_route(message, expected):
    assert intent(request(message)) == expected
    assert not intent(request(message, mode="ask"))
    assert not intent(request(message, mode="plan"))
    assert not intent(request(message, file_id="attachment"))
    assert not intent(request(message, use_tools=False))


@pytest.mark.parametrize("message", [
    "OpenAI SDK 报错", "用 openpyxl 读取 Excel", "launchctl list", "检查 OpenSSL 版本",
    "open Chrome/notes.txt", "打开 src/ccode/app.py", "打开 Chrome/README.md",
    r"打开 C:\docs\a.pdf", r"open docs\notes.txt", "打开 https://docs.python.org",
])
def test_launch_intent_ignores_identifiers_and_paths(message):
    from ccode.computer_use.agent_loop import extract_launch_app

    assert extract_launch_app(message) == ""
    for mode in ("workspace", "office", "read_only", "computer_use"):
        assert not intent(ChatRequest(message=message, sandbox_mode=mode)), mode


@pytest.mark.parametrize("message,app,kind", [
    ("open Chrome and screenshot", "Chrome", "preview"),
    ("Please LAUNCH Notepad", "Notepad", "preview"),
    ("打开Chrome截图", "Chrome", "preview"),
    ("请打开 Chrome 然后点击保存", "Chrome", "act"),
    ("打开记事本并输入 docs/notes.txt", "记事本", "act"),
    ("@computer open TextEdit and type https://docs.python.org", "TextEdit", "act"),
])
def test_launch_intent_keeps_explicit_commands(message, app, kind):
    from ccode.computer_use.agent_loop import extract_launch_app

    assert extract_launch_app(message) == app
    assert intent(ChatRequest(message=message, sandbox_mode="workspace")) == kind
    assert intent(ChatRequest(message=message, sandbox_mode="read_only")) == "enable"


def test_codex_style_auto_computer_use_mode():
    # Workspace & office auto-route clear desktop intents without manually switching sandbox mode
    assert intent(ChatRequest(message="点击保存按钮", sandbox_mode="workspace")) == "act"
    assert intent(ChatRequest(message="打开 Chrome 截个图我看看", sandbox_mode="workspace")) == "preview"
    assert intent(ChatRequest(message="看看当前屏幕显示什么", sandbox_mode="office")) == "observe"
    assert intent(ChatRequest(message="打开记事本", sandbox_mode=None)) == "preview"
    # Normal coding / vague messages never get hijacked in workspace mode
    assert intent(ChatRequest(message="输入 hello", sandbox_mode="workspace")) == ""
    assert intent(ChatRequest(message="修改输入框样式", sandbox_mode="workspace")) == ""
    assert intent(ChatRequest(message="运行命令 printf partial", sandbox_mode="workspace")) == ""
    # Restricted sandboxes never auto-escalate to Computer Use
    assert intent(ChatRequest(message="点击保存按钮", sandbox_mode="isolated")) == "enable"
    assert intent(ChatRequest(message="点击保存按钮", sandbox_mode="read_only")) == "enable"
    assert intent(ChatRequest(message="点击保存按钮", sandbox_mode="chat_only")) == "enable"


@pytest.fixture
def desktop(tmp_path):
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=FakeDesktopAdapter())
    ctrl.authorize_window(CID, hwnd=101, capture_initial_preview=False)
    return ctrl


def drive(ctrl, req, decisions, *, approve=True, on_step=None):
    seen = []

    async def plan(state, image):
        seen.append((state, image))
        assert "Password" not in str(state) and "hello" not in str(state)
        return DECISION.validate_python(decisions.pop(0))

    def report(phase, _):
        if on_step:
            on_step(phase)
        if phase == "approval":
            card, = ctrl.approvals.pending_for(CID)
            assert not card["allow_session_scope"]
            ctrl.resolve_approval(card["token"], "allow_once" if approve else "deny", extra_confirmed=True)

    run = DesktopRun(ctrl, req, report, plan)
    locked = bool(ctrl._session(CID).authorized_hwnd)
    return asyncio.run(run.run(intent(req, has_authorized_window=locked))), seen


def test_scoped_followup_can_act(desktop):
    assert intent(request("播放回想"), has_authorized_window=True) == "act"
    assert not intent(request("别播放回想"), has_authorized_window=True)
    assert intent(request("描述当前窗口的播放列表"), has_authorized_window=True) == "observe"
    reply, seen = drive(desktop, request("选中保存按钮"), [
        {"action": "click", "target": 1}, {"action": "done", "summary": "已选择"}])
    assert reply == "已选择" and seen[0][0]["can_act"]
    assert len(desktop.adapter.click_calls) == 1


@pytest.mark.parametrize("stage", ["observe", "planning", "unstable", "moved"])
def test_media_title_refresh_never_replays_click(tmp_path, stage):
    adapter = FakeDesktopAdapter()
    win = adapter.windows[0]
    win.app, win.title = "QQMusic.exe", "Ready"
    adapter.launch_app = lambda name: win
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    events = []
    changes = 0

    def change():
        nonlocal changes
        changes += 1
        adapter.windows[0] = replace(win, title=f"Track {changes}", x=win.x + int(stage == "moved"))

    inspect = adapter.inspect_controls

    def read(hwnd):
        if stage == "unstable" or (not changes and stage in {"observe", "moved"}):
            change()
        return inspect(hwnd)

    adapter.inspect_controls = read

    def progress(phase):
        cursor = ctrl._session(CID).last_cursor
        if cursor:
            events.append((phase, cursor["action"]))
        if stage == "planning" and phase == "planning" and not changes:
            change()

    decisions = [{"action": "click", "target": 1}, {"action": "done", "summary": "已确认"}]
    if stage == "planning":
        decisions.insert(0, {"action": "click", "target": 99})
    reply, seen = drive(ctrl, request("打开qq音乐播放歌曲"), decisions, on_step=progress)
    assert ("authorize", "preview") in events
    if stage in {"unstable", "moved"}:
        assert "观察期间" in reply and not adapter.click_calls and not seen
        assert changes == (3 if stage == "unstable" else 1)
    else:
        assert reply == "已确认" and len(adapter.click_calls) == 1
        assert ("execute", "click") in events
        assert ctrl._session(CID).authorized_title == "Track 1"


@pytest.mark.parametrize("app,priority", [
    ("QQMusic.exe", True), ("cloudmusic.exe", True), ("QQMusicHelper.exe", False), ("other.exe", False),
])
def test_player_transport_controls_are_prioritized_before_limit(monkeypatch, app, priority):
    from types import SimpleNamespace
    from ccode import windows_tools
    from ccode.computer_use import adapter as module

    adapter = module.SystemDesktopAdapter()
    win = replace(FakeDesktopAdapter().windows[0], app=app)
    monkeypatch.setattr(adapter, "list_windows", lambda: [win])
    monkeypatch.setattr(module, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(windows_tools, "_require_windows", lambda: None)
    scripts = []

    def simulate_query(script, timeout):
        scripts.append(script)
        return 0, json.dumps([dict(control_id="media-42", role="ControlType.Button",
                                   name="播放", value="", sensitive=False, x=20, y=40, width=30, height=25)]), ""

    monkeypatch.setattr(windows_tools, "_run_ps_hidden", simulate_query)
    controls = adapter.inspect_controls(win.hwnd)
    assert controls and controls[0].name == "播放"
    script, = scripts
    assert ("$priority = $root.FindAll" in script) == priority
    assert "$limit = 60" in script
    if priority:
        assert "HasKeyboardFocusProperty" in script and "暂停" in script
        assert script.index("$priority[") < script.index("$all[")
        assert "GetRuntimeId" in script and "$seen.ContainsKey" in script


@pytest.mark.parametrize("scale", [1, 1.5])
def test_native_player_rejects_virtualized_frame(monkeypatch, scale):
    from types import SimpleNamespace
    from ccode import windows_tools
    from ccode.computer_use import adapter as module

    adapter = module.SystemDesktopAdapter()
    win = replace(FakeDesktopAdapter().windows[0], app="QQMusic.exe",
                  x=-11, y=-11, width=2582, height=1550)
    monkeypatch.setattr(adapter, "list_windows", lambda: [win])
    monkeypatch.setattr(module, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(module, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(windows_tools, "inspect_window_controls", lambda *a, **k: [])
    def native(hwnd, pid):
        assert (hwnd, pid) == (win.hwnd, win.pid)
        return [dict(control_id="transport", role="ControlType.Button", name="播放",
                     frame=[round(n / scale) for n in (win.x, win.y, win.width, win.height)],
                     x=1415, y=1427, width=60, height=45)]
    monkeypatch.setattr(windows_tools, "native_player_controls", native)
    controls = adapter.inspect_controls(win.hwnd)
    assert [c.name for c in controls] == (["播放"] if scale == 1 else [])


def test_ordered_buttons_use_fresh_ids_and_only_unambiguous_names():
    from ccode.computer_use.agent_loop import ordered_button_ids
    from ccode.computer_use.planner import _ollama_decision_schema
    original = FakeDesktopAdapter().controls[101][0]
    controls = [replace(original, name=name, role="ControlType.Button", control_id=name)
                for name in ("Three", "Two", "Plus", "Equals")]
    goal = "在计算器窗口依次点击 Two Plus Three Equals"
    assert ordered_button_ids(goal, controls, []) == [2, 3, 1, 4]
    first = [{"action": "click", "target": "Two"}]
    assert ordered_button_ids(goal, controls[::-1], first) == [2, 4, 1]
    assert ordered_button_ids(goal, controls + [controls[0]], []) is None
    assert ordered_button_ids(goal, controls, [{"action": "click", "target": "Three"}]) is None
    schema = _ollama_decision_schema({"mode": "act", "next_button_id": 2})
    assert schema["$defs"]["Click"]["properties"]["target"]["enum"] == [2]


def test_calculator_expression_change_verifies_an_unfocused_button():
    from ccode.computer_use.feedback import Receipt
    adapter = FakeDesktopAdapter()
    win = replace(adapter.windows[0], app="CalculatorApp.exe")
    plus = replace(adapter.controls[101][0], role="Button", name="Plus", focused=False)
    display = replace(plus, role="Text", control_id="display-CalculatorExpression", name="2")
    receipt = Receipt.before("click", win, [plus, display], plus)
    results = replace(display, control_id="display-CalculatorResults")
    initial = Receipt.before("click", win, [plus, results], plus)
    assert initial.compare([plus, results, replace(display, name="2 +")], win)[0] == "verified"
    assert initial.compare([plus, display], win)[0] != "verified"
    assert receipt.compare([plus, replace(display, name="2 +")], win)[0] == "verified"
    for other in (display, replace(display, sensitive=True, name="2 +"),
                  replace(display, name="2 +", control_id="another")):
        assert receipt.compare([plus, other], win)[0] != "verified"
    assert receipt.compare([plus, display], replace(win, pid=9999))[0] != "verified"


def test_media_click_requires_matching_control_transition():
    from ccode.computer_use.feedback import Receipt

    adapter = FakeDesktopAdapter()
    win = replace(adapter.windows[0], app="QQMusic.exe", title="QQ音乐")
    play = replace(adapter.controls[101][0], role="Button", name="播放")
    receipt = Receipt.before("click", win, [play], play)
    track = replace(win, title="Track 2")
    pause = replace(play, name="暂停")
    assert receipt.compare([pause], track)[0] == "verified"
    assert receipt.compare([replace(play, focused=not play.focused)], win)[0] != "verified"
    for other in (play, replace(pause, sensitive=True), replace(pause, x=pause.x + 10)):
        assert receipt.compare([other], track)[0] != "verified"
    assert receipt.compare([pause], replace(track, pid=9999))[0] != "verified"


@pytest.mark.parametrize("before,after", [("播放", "暂停"), ("暂停", "播放")])
def test_single_toggle_stops_after_verified_transition(tmp_path, before, after):
    adapter = FakeDesktopAdapter()
    win = adapter.windows[0]
    win.app, win.title = "QQMusic.exe", "Ready"
    adapter.launch_app = lambda name: win
    button = replace(adapter.controls[101][0], role="Button", name=before)
    adapter.controls[101] = [button]

    def click(x, y, **kwargs):
        adapter.click_calls.append((x, y))
        adapter.controls[101] = [replace(button, name=after)]
        return True

    adapter.click = click
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    reply, seen = drive(ctrl, request(f"打开QQ音乐，只点击一次{before}按钮"),
                        [{"action": "click", "target": 1}])
    assert len(seen) == len(adapter.click_calls) == 1
    assert f"按钮已切换为「{after}」" in reply


def test_launch_waits_for_stable_window_and_executes_once(tmp_path):
    adapter = FakeDesktopAdapter()
    win = adapter.windows[0]
    win.app, win.title = "QQMusic.exe", "Ready"
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    launches = []
    adapter.launch_app = lambda name: launches.append(name) or replace(win, title="Starting")
    snapshots = iter([[replace(win, active=False)], [win], [win]])
    adapter.list_windows = lambda: next(snapshots, [win])
    reply, seen = drive(ctrl, request("打开qq音乐搜索测试"), [
        {"action": "type_text", "target": 2, "text": "测试"}, {"action": "done", "summary": "已输入"}])
    assert reply == "已输入" and seen[0][0]["can_act"]
    assert launches == ["qq音乐"] and adapter.type_calls == ["测试"]
    assert ctrl._session(CID).authorized_title == "Ready"


@pytest.mark.parametrize("change,reason", [
    ({"pid": 42}, "窗口已更换"), ({"hwnd": 90}, "已关闭"), ({"active": False}, "未稳定"),
    ({"width": 0}, "未稳定"), ({"pid": 42, "width": 0}, "窗口已更换"),
    ({"title": "Different document"}, "标题已改变"),
])
def test_unstable_or_replaced_window_never_authorized(tmp_path, change, reason):
    adapter = FakeDesktopAdapter()
    win = adapter.windows[0]
    win.app = "Firefox"
    adapter.launch_app = lambda name: replace(win)
    adapter.list_windows = lambda: [replace(win, **change)]
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    reply, seen = drive(ctrl, request("打开Firefox截图"), [])
    assert reason in reply and not seen and not ctrl._session(CID).authorized_hwnd
    assert not ctrl.screenshots.latest(CID)


@pytest.mark.parametrize("options,reason", [
    ({"provider": "unknown"}, "未接入"), ({"model": " "}, "选择模型"),
    ({"provider": "deepseek", "computer_images": True}, "图片输入"),
])
def test_planner_rejected_before_launch(tmp_path, options, reason):
    adapter = FakeDesktopAdapter()
    adapter.launch_app = lambda name: pytest.fail("unexpected launch")
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    reply, seen = drive(ctrl, request("打开qq音乐播放回想", **options), [])
    assert reason in reply and not seen and not ctrl._session(CID).authorized_hwnd


def test_local_preview_and_multimodal_payloads(desktop):
    reply, seen = drive(desktop, request("截图"), [])
    assert "未发送" in reply and not seen
    reply, seen = drive(desktop, request("描述当前窗口", computer_images=True),
                        [{"action": "done", "summary": "Notes"}])
    assert reply == "Notes"
    image = seen[0][1]
    assert desktop.screenshots.latest(CID).redacted_regions > 0
    data = messages_for("ollama", "task", image)[1]["images"][0]
    assert base64.b64decode(data) == image.read_bytes()
    assert messages_for("openai", "task", image)[1]["content"][1]["image_url"]["url"].endswith(data)


@pytest.mark.parametrize("goal,decision", [
    ("点击保存按钮", {"action": "click", "target": 1}),
    ("输入世界", {"action": "type_text", "target": 2, "text": "世界"}),
    ("向下滚动", {"action": "scroll", "direction": "down"}),
])
@pytest.mark.parametrize("stale_reads", [0, 2], ids=["instant", "delayed"])
def test_input_feedback_rechecks_without_replaying(desktop, goal, decision, stale_reads):
    adapter = desktop.adapter
    read = adapter.inspect_controls
    initial = read(101)
    pending = [initial] * stale_reads
    phases = []

    def delayed(hwnd):
        if pending and (adapter.click_calls or adapter.type_calls or adapter.scroll_calls):
            return pending.pop()
        return read(hwnd)

    adapter.inspect_controls = delayed
    reply, seen = drive(desktop, request(goal), [decision, {"action": "done", "summary": "已确认"}],
                        on_step=phases.append)
    assert reply == "已确认" and not pending
    assert len(adapter.click_calls + adapter.type_calls + adapter.scroll_calls) == 1
    assert len(seen) == 2 and phases.count("approval") == 2
    assert phases.count("wait") == int(stale_reads > 0)
    assert phases.count("verified") == 1 and desktop.timeline(CID)[-1]["verified"]
    assert not desktop.screenshots.latest(CID)


@pytest.mark.parametrize("mode", ["rejected", "unchanged", "empty", "takeover", "stop", "pause", "focus", "replaced"])
def test_input_feedback_stops_without_replaying(desktop, mode):
    adapter = desktop.adapter
    read = adapter.inspect_controls
    phases, reads = [], []

    def click(x, y, **kwargs):
        adapter.click_calls.append((x, y))
        return mode != "rejected"

    def inspect(hwnd):
        if adapter.click_calls:
            reads.append(hwnd)
            if mode == "empty":
                return []
        return read(hwnd)

    def report(phase):
        phases.append(phase)
        if phase != "wait":
            return
        if mode in {"takeover", "stop", "pause"}:
            getattr(desktop, mode)(CID)
        elif mode == "focus":
            adapter.focus_window(202)
        elif mode == "replaced":
            adapter.windows[0].pid += 1

    adapter.click = click
    adapter.inspect_controls = inspect
    reply, seen = drive(desktop, request(), [{"action": "click", "target": 1}], on_step=report)
    assert len(adapter.click_calls) == len(seen) == 1
    assert "verified" not in phases and not desktop.timeline(CID)[-1]["verified"]
    assert phases.count("wait") == int(mode != "rejected")
    if mode == "rejected":
        assert not reads and "系统未确认点击" in reply
    elif mode in {"unchanged", "empty"}:
        assert 1 < len(reads) <= 5 and "不会重复" in reply and "点击" in reply
    else:
        assert len(reads) == 1 and desktop._session(CID).state != "running"


def test_input_feedback_timeline_shows_one_wait(desktop, monkeypatch):
    from ccode import web

    adapter = desktop.adapter
    adapter.launch_app = lambda name: adapter.windows[0]
    read = adapter.inspect_controls
    stale = [read(101)]
    adapter.inspect_controls = lambda hwnd: stale.pop() if stale and adapter.click_calls else read(hwnd)
    decisions = iter([{"action": "click", "target": 1}, {"action": "done", "summary": "已确认"}])

    async def plan(self, observation, image):
        return DECISION.validate_python(next(decisions))

    events = []
    monkeypatch.setattr(DesktopPlanner, "__call__", plan)
    monkeypatch.setattr(web, "computer_use", desktop)
    monkeypatch.setitem(web.conversations, CID, [])
    monkeypatch.setattr(web, "_progress_add", lambda cid, step: events.append(dict(step)))
    result = asyncio.run(web._desktop_turn(request("打开 TextEdit 并点击保存按钮"), "act"))
    assert result["status"] == "completed" and result["tool_calls"] == 1
    wait, = [step for step in result["steps"] if step["phase"] == "wait"]
    assert "等待界面更新" in wait["summary"] and wait["status"] == "completed"
    assert [s["status"] for s in events if s["call_id"] == wait["call_id"]] == ["running", "completed"]


@pytest.mark.parametrize("delta,verified", [(-3, False), (3, True)])
def test_input_feedback_scroll_at_top(desktop, delta, verified):
    # At the top edge only scrolling up can be considered already at the boundary.
    calls = []
    desktop.adapter.scroll = lambda x, y, dy: calls.append(dy) is None
    params = {"delta_y": delta}
    card = desktop.execute_action(CID, action="scroll", params=params)["approval_card"]
    desktop.resolve_approval(card["token"], "allow_once")
    result = desktop.execute_action(CID, action="scroll", params=params, approval_token=card["token"])
    assert result["verified"] is verified and calls == [delta]


def test_click_verify_reobserve(desktop):
    reply, seen = drive(desktop, request(), [{"action": "click", "target": 1},
                                          {"action": "done", "summary": "已确认"}])
    assert reply == "已确认" and len(desktop.adapter.click_calls) == 1
    assert len(seen) == 2 and seen[1][0]["verified_actions"][0]["action"] == "click"
    assert not desktop.screenshots.latest(CID)
    assert not desktop.status(CID)["session"]["task_active"]


@pytest.mark.parametrize("initial", [True, False], ids=["immediate", "deferred"])
@pytest.mark.parametrize("change", [
    {"hwnd": 202, "app": "Safari", "pid": 1002},
    {"hwnd": 202},
    {"pid": 42},
], ids=["other-app", "same-app", "reused-handle"])
def test_preview_cursor_follows_window_identity(desktop, initial, change):
    from unittest.mock import Mock

    adapter = desktop.adapter
    desktop.authorize_window("other", hwnd=101)
    other = desktop.status("other")["cursor"]
    reply, _ = drive(desktop, request(), [{"action": "click", "target": 1},
                                         {"action": "done", "summary": "已确认"}])
    assert reply == "已确认"
    old = desktop.status(CID)["cursor"]
    assert old["action"] == "click" and old["label"] == "Save"
    assert desktop.authorize_window(CID, hwnd=101)["session"]["cursor"] == old
    history = desktop.timeline(CID)

    target = replace(adapter.windows[0], x=300, y=250, **change)
    adapter.windows = [target]
    adapter.capture_window = Mock(wraps=adapter.capture_window)
    auth = desktop.authorize_window(CID, hwnd=target.hwnd, capture_initial_preview=initial)
    if not initial:
        assert auth["session"]["cursor"] is None
        assert desktop.status(CID)["cursor"] is None
        adapter.capture_window.assert_not_called()
        desktop.capture_preview(CID)

    status = desktop.status(CID)
    cur = status["cursor"]
    assert status["latest_preview"]["hwnd"] == target.hwnd
    assert cur == status["session"]["cursor"]
    assert cur["action"] == "preview" and cur["label"] == target.app
    assert cur["seq"] == old["seq"] + 1
    assert (cur["rel_x"], cur["rel_y"]) == (0.5, 0.5)
    assert (cur["x"], cur["y"]) == (target.x + target.width / 2, target.y + target.height / 2)
    assert desktop.status("other")["cursor"] == other
    assert desktop.timeline(CID) == history and len(adapter.click_calls) == 1
    adapter.capture_window.assert_called_once()


def test_denial_and_read_only(desktop):
    reply, seen = drive(desktop, request(), [], approve=False)
    assert "未获允许" in reply and not seen
    reply, _ = drive(desktop, request("查看当前窗口"), [{"action": "click", "target": 1}])
    assert "范围" in reply and not desktop.adapter.click_calls


def test_stale_focus(desktop):
    def change(phase):
        if phase == "execute":
            desktop.adapter.windows[0].active = False
    reply, _ = drive(desktop, request(), [{"action": "click", "target": 1}], on_step=change)
    assert not desktop.adapter.click_calls and "窗口" in reply


def test_typing_is_literal_and_never_replayed(desktop):
    act = {"action": "type_text", "target": 2, "text": "世界"}
    reply, _ = drive(desktop, request("输入世界"), [act, act])
    assert "重复" in reply and desktop.adapter.type_calls == ["世界"]
    reply, _ = drive(desktop, request("输入其他内容"), [act])
    assert "原文" in reply and desktop.adapter.type_calls == ["世界"]


def test_stop_during_planning(desktop):
    async def plan(*_):
        desktop.stop(CID)
        return DECISION.validate_python({"action": "click", "target": 1})

    def report(phase, _):
        if phase == "approval":
            card, = desktop.approvals.pending_for(CID)
            desktop.resolve_approval(card["token"], "allow_once", extra_confirmed=True)

    asyncio.run(DesktopRun(desktop, request(), report, plan).run("act"))
    assert not desktop.adapter.click_calls and not desktop.approvals.pending_for(CID)


@pytest.mark.parametrize("event", ["pause", "takeover", "emergency_stop", "stop"])
def test_interrupt_pending_model_and_contention(desktop, event):
    async def scenario():
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def stalled(*_):
            started.set()
            try:
                await asyncio.sleep(10)
            finally:
                cancelled.set()

        def report(phase, _):
            if phase == "approval":
                card, = desktop.approvals.pending_for(CID)
                desktop.resolve_approval(card["token"], "allow_once")

        run = DesktopRun(desktop, request(), report, stalled)
        task = asyncio.create_task(run.run("act"))
        await asyncio.wait_for(started.wait(), 2)
        other = DesktopRun(desktop, request("截图"), report)
        assert "已有" in await other.run("preview")
        if event == "emergency_stop":
            desktop.emergency_stop()
        else:
            getattr(desktop, event)(CID)
            if event == "pause":
                desktop.resume(CID)
        await asyncio.wait_for(task, 1)
        assert run.status == "cancelled" and cancelled.is_set()
        assert not desktop.adapter.click_calls and not desktop.screenshots.latest(CID)
    asyncio.run(scenario())


def test_stale_control_and_automatic_token(desktop):
    def change(phase):
        if phase == "execute":
            desktop.adapter.controls[101][0].x += 10
    reply, _ = drive(desktop, request(), [{"action": "click", "target": 1}], on_step=change)
    assert "变化" in reply and not desktop.adapter.click_calls
    card = desktop.approvals.create_card(conversation_id=CID, action="click", scope="TextEdit#101",
                                         purpose="click", data_destination="local", automatic=True)
    desktop.resolve_approval(card.token, "allow_once")
    assert desktop.execute_action(CID, action="click", approval_token=card.token)["blocked"]


def test_unauthorized_capture(desktop):
    with pytest.raises(PermissionError):
        desktop.capture_preview(CID, hwnd=999)
    assert not desktop.screenshots.latest(CID)
    assert not desktop.inspect_controls(CID, 202)
    desktop.capture_preview(CID)
    desktop.authorize_window(CID, hwnd=202, capture_initial_preview=False)
    assert not desktop.screenshots.latest(CID)


def test_obstruction_and_sensitive_fields(desktop, monkeypatch):
    monkeypatch.setattr(desktop.adapter, "point_in_window", lambda *_: False, raising=False)
    reply, _ = drive(desktop, request(), [{"action": "click", "target": 1}])
    assert "遮挡" in reply and not desktop.adapter.click_calls
    desktop.adapter.controls[101][2].focused = True
    reply, seen = drive(desktop, request("描述当前窗口", computer_images=True), [])
    assert "敏感" in reply and not seen and not desktop.screenshots.latest(CID)
    reply, seen = drive(desktop, request("点击登录"), [])
    assert "接管" in reply and not seen


def test_scroll_budget_and_unsupported_provider(desktop, monkeypatch):
    from ccode.computer_use import agent_loop
    monkeypatch.setattr(agent_loop, "MAX_ACTIONS", 1)
    scroll = {"action": "scroll", "direction": "down"}
    reply, seen = drive(desktop, request("scroll down"), [scroll, scroll])
    assert "步数上限" in reply and len(seen) == 2 and desktop.adapter.scroll_calls == [-3]
    reply, seen = drive(desktop, request("查看当前窗口", provider="unknown"), [])
    assert "未接入" in reply and not seen


def test_strict_schema():
    for bad in [{"action": "shell"}, {"action": "click", "target": 2, "x": 4},
                {"action": "type_text", "text": "go\n", "target": 1}]:
        with pytest.raises(ValidationError):
            DECISION.validate_python(bad)


def test_planner_only_advertises_current_actions():
    visual = {"mode": "act", "visual_click": True, "controls": []}
    system = planner_prompt(visual)
    assert '"visual_click"' in system and '"click"' not in system and '"type_text"' not in system
    observe = planner_prompt({**visual, "mode": "observe"})
    assert '"visual_click"' not in observe and '"wait"' in observe
    focused = planner_prompt({"mode": "act", "controls": [{"role": "edit", "focused": True}]})
    assert '"type_text"' in focused and '"click"' in focused and '"visual_click"' not in focused


def test_wait_keeps_repeat_guard_and_reobserves(desktop):
    click = {"action": "click", "target": 1}
    reply, seen = drive(desktop, request(), [click, {"action": "wait", "seconds": 1}, click])
    assert "重复" in reply and len(seen) == 3
    assert len(desktop.adapter.click_calls) == 1
    assert seen[-1][0]["verified_actions"] == seen[-2][0]["verified_actions"]
    with pytest.raises(ValidationError):
        DECISION.validate_python({"action": "wait", "seconds": 4})


@pytest.mark.parametrize("goal", ["点击保存按钮，只返回六位数字", "click Save and return only its six digits"])
def test_numeric_readback_never_replays_input(desktop, goal):
    click = {"action": "click", "target": 1}
    short = {"action": "done", "summary": "31112"}
    reply, seen = drive(desktop, request(goal), [click, short, {"action": "done", "summary": "311112"}])
    assert reply == "311112" and len(desktop.adapter.click_calls) == 1
    assert seen[-1][0]["mode"] == "observe" and not seen[-1][0]["can_act"]
    reply, _ = drive(desktop, request("描述当前窗口，只返回6位数字"), [short, click])
    assert "复核只允许读取" in reply and len(desktop.adapter.click_calls) == 1


@pytest.mark.parametrize("provider", ["ollama", "custom", "openai", "codex", "gemini"])
def test_vision_probe_without_desktop(tmp_path, monkeypatch, provider):
    from ccode import codex_provider, llm
    from ccode.computer_use import agent_loop
    import httpx

    ctrl = ComputerUseController(base_dir=tmp_path, adapter=FakeDesktopAdapter())
    req = request("@computer 测试图像通道", provider=provider, api_key="fixture")
    assert intent(req) == "vision_probe"
    monkeypatch.setattr(agent_loop.secrets, "randbelow", lambda n: 234567)
    images, paths = [], []
    answer = '{"action":"done","summary":"334567"}'

    async def codex(turn, history, delta, *, desktop_prompt, desktop_image):
        assert not history and "334567" not in turn.message and "334567" not in desktop_prompt
        paths.append(desktop_image)
        images.append(desktop_image.read_bytes())
        return answer, {}

    async def post(self, url, payload, **kw):
        if provider == "gemini":
            parts = payload["contents"][-1]["parts"]
            assert "334567" not in parts[-1]["text"]
            images.append(base64.b64decode(parts[0]["inline_data"]["data"]))
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": answer}]}}]})
        msg = payload["messages"][-1]
        if provider == "ollama":
            assert url.endswith("/api/chat") and "334567" not in msg["content"]
            images.append(base64.b64decode(msg["images"][0]))
            return httpx.Response(200, json={"message": {"content": answer}, "done": True})
        assert url.endswith("/chat/completions") and "334567" not in msg["content"][0]["text"]
        images.append(base64.b64decode(msg["content"][1]["image_url"]["url"].split(",")[1]))
        return httpx.Response(200, json={"choices": [{"message": {"content": answer}, "finish_reason": "stop"}]})

    monkeypatch.setattr(codex_provider, "generate", codex)
    monkeypatch.setattr(llm.LLMProvider, "_post_with_retry", post)
    run = DesktopRun(ctrl, req, lambda *_: None)
    assert "正确读出" in asyncio.run(run.run(intent(req)))
    assert run.status == "completed" and not run.completed
    assert len(images) == 1 and images[0].startswith(b"\x89PNG")
    assert not any(path.exists() for path in paths)
    assert not ctrl.screenshots.latest(CID) and not ctrl._session(CID).authorized_hwnd


def test_vision_probe_rejects_guess_and_never_acts(desktop):
    for decision in [{"action": "done", "summary": "000000"}, {"action": "click", "target": 1}]:
        reply, seen = drive(desktop, request("@computer test vision"), [decision])
        assert "未正确读出" in reply and not seen[0][1].exists()
    assert not desktop.adapter.click_calls


@pytest.mark.parametrize("with_image", [False, True])
def test_claude_desktop_payload_is_isolated(desktop, monkeypatch, with_image):
    import httpx
    from ccode import claude_provider

    req = request(provider="claude", model="claude-sonnet-4-6", clear_replies=True)
    req._media_bundle = object()
    req._memory_extra = "unrelated chat memory"
    state = {"mode": "observe", "goal": "test"}
    desktop.capture_preview(CID)
    image = desktop.screenshots.latest(CID).path if with_image else None
    async def credentials():
        return {"accessToken": "fixture", "authMode": "oauth"}

    def respond(http_request):
        body = json.loads(http_request.content)
        assert body["system"] == planner_prompt(state) and "tools" not in body
        message, = body["messages"]
        content = message["content"]
        if with_image:
            block, text = content
            assert base64.b64decode(block["source"]["data"]) == image.read_bytes()
            content = text["text"]
        assert json.loads(content) == state
        event = {"type": "content_block_delta", "delta": {
            "type": "text_delta", "text": '{"action":"done","summary":"ok"}'}}
        return httpx.Response(200, text="data: " + json.dumps(event) + "\n")

    monkeypatch.setattr(claude_provider, "ensure_credentials", credentials)
    monkeypatch.setattr(claude_provider, "_http_client",
                        lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    decision = asyncio.run(DesktopPlanner(req)(state, image))
    assert decision.summary == "ok"


def test_claude_desktop_auth_failure_does_not_fall_back_to_cli(desktop, monkeypatch):
    import httpx
    from ccode import claude_provider

    async def credentials():
        return {"accessToken": "fixture", "authMode": "oauth"}

    def cli(*args, **kwargs):
        pytest.fail("desktop observations must not fall back to a tool-enabled CLI")

    def respond(http_request):
        return httpx.Response(403, json={"error": {"message": "private provider detail"}})

    monkeypatch.setattr(claude_provider, "ensure_credentials", credentials)
    monkeypatch.setattr(claude_provider, "_generate_via_cli", cli)
    monkeypatch.setattr(claude_provider, "_http_client",
                        lambda **kw: httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    req = request("查看当前窗口", provider="claude", model="claude-sonnet-4-6")
    def report(phase, _):
        if phase == "approval":
            card, = desktop.approvals.pending_for(CID)
            desktop.resolve_approval(card["token"], "allow_once", extra_confirmed=True)
    reply = asyncio.run(DesktopRun(desktop, req, report).run("observe"))
    assert "调用权限" in reply and "private provider detail" not in reply
    assert not desktop.adapter.click_calls


def test_codex_planner(desktop, monkeypatch):
    from ccode import codex_provider

    async def generate(turn, history, delta, **kw):
        assert kw["desktop_image"] == desktop.screenshots.latest(CID).path
        assert turn.mode == "ask" and not turn.use_tools and not history
        return json.dumps({"action": "done", "summary": "ok"}), {"prompt_tokens": 2}

    monkeypatch.setattr(codex_provider, "generate", generate)
    desktop.capture_preview(CID)
    planner = DesktopPlanner(request(provider="codex"))
    decision = asyncio.run(planner({}, desktop.screenshots.latest(CID).path))
    assert decision.summary == "ok" and planner.usage["prompt_tokens"] == 2


def test_workspace_preflight_keeps_mode_and_never_launches(desktop, monkeypatch):
    import uuid
    import httpx
    from ccode import web

    cid = "desktop-test-" + uuid.uuid4().hex
    monkeypatch.setattr(web, "computer_use", desktop)
    desktop.adapter.launch_app = lambda name: pytest.fail("unexpected launch")
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="http://test") as client:
            response = await client.post("/api/chat", json={
                "conversation_id": cid, "message": "打开qq音乐播放回想",
                "sandbox_mode": "workspace", "provider": "antigravity", "model": "fixture",
            })
            response.raise_for_status()
            result = response.json()
            assert result["status"] == "failed" and result["local_only"]
            assert "antigravity" in result["response"] and "未接入" in result["response"]
            assert result["sandbox_mode"] == web.sandbox.get_mode(cid) == "workspace"
            step, = result["steps"]
            assert step["phase"] == "end" and not desktop._session(cid).authorized_hwnd
    asyncio.run(scenario())


@pytest.mark.parametrize("auto_launch", [False, True])
def test_stream_authorize_and_approve(desktop, monkeypatch, auto_launch):
    import uuid
    import httpx
    from ccode import web

    cid = "desktop-test-" + uuid.uuid4().hex
    monkeypatch.setattr(web, "computer_use", desktop)
    launches = []
    if auto_launch:
        win = desktop.adapter.windows[0]
        win.app = "QQMusic.exe"
        desktop.adapter.launch_app = lambda query: launches.append(query) or win

    async def plan(self, state, image):
        assert image is None
        assert state["can_act"]
        if state["verified_actions"]:
            return DECISION.validate_python({"action": "done", "summary": "完成回读"})
        return DECISION.validate_python({"action": "click", "target": 1})
    monkeypatch.setattr(DesktopPlanner, "__call__", plan)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="http://test") as client:
            body = request().model_dump()
            body["conversation_id"] = cid
            if auto_launch:
                body.update(message="打开qq音乐搜索测试", sandbox_mode="workspace")
            task = asyncio.create_task(client.post("/api/chat/stream", json=body))
            decisions = []
            for _ in range(250):
                if task.done():
                    break
                state = (await client.get("/api/computer/status", params={"conversation_id": cid})).json()
                if not auto_launch and not state["session"]["authorized_hwnd"] and desktop._session(cid).state == "idle":
                    auth = await client.post("/api/computer/authorize", json={"conversation_id": cid, "hwnd": 101})
                    auth.raise_for_status()
                for card in state["pending_approvals"]:
                    decisions.append(card["action"])
                    approved = await client.post("/api/computer/approval", json={
                        "token": card["token"], "decision": "allow_once", "extra_confirmed": True})
                    approved.raise_for_status()
                await asyncio.sleep(.03)
            response = await asyncio.wait_for(task, 2)
            assert response.status_code == 200 and "完成回读" in response.text, response.text[-900:]
            assert decisions == ([] if auto_launch else ["observe", "click"])
            assert launches == (["qq音乐"] if auto_launch else [])
            assert len(desktop.adapter.click_calls) == 1
            assert "s3cr3t" not in response.text
    asyncio.run(scenario())


@pytest.mark.parametrize("platform,owner", [("darwin", "Google Chrome"), ("win32", "chrome.exe")])
def test_auto_launch_app_with_typo_and_inline_screenshot(tmp_path, monkeypatch, platform, owner):
    from types import SimpleNamespace
    from ccode.computer_use import adapter as system_adapter
    from ccode.computer_use.adapter import resolve_app_spec
    from ccode.computer_use.agent_loop import extract_launch_app

    monkeypatch.setattr(system_adapter, "sys", SimpleNamespace(platform=platform))
    assert extract_launch_app("打开chorme 截个图我看看") == "chorme"
    assert resolve_app_spec("chorme")["label"] == "Google Chrome"
    assert extract_launch_app("打开 README.md") == ""

    req = request("打开chorme 截个图我看看")
    assert intent(req) == "preview"

    adapter = FakeDesktopAdapter()
    adapter.windows[0].app = owner
    adapter.windows[0].title = "New Tab - Google Chrome"
    launched = []

    def fake_launch(query):
        launched.append(query)
        return adapter.windows[0]

    adapter.launch_app = fake_launch
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    # Deliberately NOT pre-authorized: DesktopRun must auto-launch and auto-authorize!
    phases = []
    run = DesktopRun(ctrl, req, lambda p, m: phases.append((p, m)))
    reply = asyncio.run(run.run("preview"))
    assert run.status == "completed"
    assert launched == ["chorme"]
    assert "Google Chrome" in reply and "未发送" in reply
    assert "![Google Chrome 窗口截图](/api/computer/screenshots/" in reply
    assert any(p == "launch" for p, _ in phases)
    assert ctrl.screenshots.latest(CID) is not None


def test_chrome_preview_waits_for_same_window_to_regain_bounds(tmp_path):
    from unittest.mock import Mock

    adapter = FakeDesktopAdapter()
    adapter.capture_window = Mock(wraps=adapter.capture_window)
    win = adapter.windows[0]
    win.app = "Google Chrome"
    adapter.launch_app = lambda name: replace(win)
    frames = iter([[replace(win, width=0, height=0)], [win]])
    adapter.list_windows = lambda: next(frames, [win])
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    reply, seen = drive(ctrl, request("打开Chrome截图"), [])
    assert not seen and "![Google Chrome 窗口截图]" in reply
    adapter.capture_window.assert_called_once()
    assert ctrl.screenshots.latest(CID).hwnd == win.hwnd


@pytest.mark.parametrize("owner", ["Google Chrome Helper", "Safari"])
def test_chrome_caption_cannot_authorize_another_application(tmp_path, owner):
    adapter = FakeDesktopAdapter()
    win = adapter.windows[0]
    win.app, win.title = owner, "New Tab - Google Chrome"
    adapter.launch_app = lambda name: replace(win)
    adapter.capture_window = lambda *args: pytest.fail("unexpected capture")
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    reply, seen = drive(ctrl, request("打开Chrome截图"), [])
    assert "无法确认" in reply and "Google Chrome" in reply
    assert not seen and not ctrl._session(CID).authorized_hwnd
    assert not ctrl.screenshots.latest(CID)


@pytest.mark.parametrize("change,reason", [({"pid": 42}, "窗口已更换"), ({"hwnd": 90}, "已关闭")])
def test_chrome_replacement_during_restore_never_authorized(tmp_path, change, reason):
    adapter = FakeDesktopAdapter()
    win = adapter.windows[0]
    win.app = "Google Chrome"
    adapter.launch_app = lambda name: replace(win)
    frames = [[replace(win, height=0)], [replace(win, **change)]]
    adapter.list_windows = lambda: frames.pop(0)
    adapter.capture_window = lambda *args: pytest.fail("unexpected capture")
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    reply, seen = drive(ctrl, request("打开Chrome截图"), [])
    assert not frames and reason in reply
    assert not seen and not ctrl._session(CID).authorized_hwnd
    assert not ctrl.screenshots.latest(CID)


def test_planner_fenced_json_extraction_and_natural_phrases():
    from ccode.computer_use.adapter import resolve_app_spec
    from ccode.computer_use.agent_loop import extract_launch_app
    from ccode.computer_use.planner import _extract_decision_json

    fenced = '```json\n{"action": "click", "target": 2}\n```'
    dec = DECISION.validate_json(_extract_decision_json(fenced))
    assert dec.action == "click" and dec.target == 2

    prose = '思考中：\n{"action": "done", "summary": "已完成"}\n完毕'
    dec2 = DECISION.validate_json(_extract_decision_json(prose))
    assert dec2.action == "done" and dec2.summary == "已完成"

    with pytest.raises(ValueError, match="Ambiguous"):
        _extract_decision_json('{"action":"click","target":1} {"action":"done","summary":"x"}')

    # Expanded natural Chinese/English desktop phrases
    assert intent(ChatRequest(message="打开 Chrome 截张图", sandbox_mode="workspace")) == "preview"
    assert intent(ChatRequest(message="点一下保存按钮", sandbox_mode="workspace")) == "act"
    assert intent(ChatRequest(message="右键点击当前窗口的按钮", sandbox_mode="workspace")) == "act"
    assert intent(ChatRequest(message="打开 Cursor 看下显示什么", sandbox_mode="workspace")) == "observe"
    assert extract_launch_app("帮我打开 Cursor 截张图") == "Cursor"
    assert resolve_app_spec("cursor")["label"] == "Cursor"
    assert resolve_app_spec("飞书")["label"] == "Feishu"
    assert resolve_app_spec("终端")["label"] == "Terminal"


def test_post_approval_auto_refocuses_target_window(desktop):
    focused_hwnds = []

    def fake_focus(hwnd):
        focused_hwnds.append(hwnd)
        for w in desktop.adapter.windows:
            w.active = (w.hwnd == hwnd)
        return True

    desktop.adapter.focus_window = fake_focus

    def on_step(phase):
        # Simulate user clicking "允许一次" inside ccode, temporarily stealing focus from the target app
        if phase == "approval":
            desktop.adapter.windows[0].active = False

    reply, _ = drive(
        desktop,
        request("点击保存按钮"),
        [{"action": "click", "target": 1}, {"action": "done", "summary": "自动回焦并点击成功"}],
        on_step=on_step,
    )
    assert reply == "自动回焦并点击成功"
    assert len(desktop.adapter.click_calls) == 1
    assert 101 in focused_hwnds


def test_explicit_app_continuous_standard_ops_zero_approvals(tmp_path):
    adapter = FakeDesktopAdapter()
    win = adapter.windows[0]
    win.app, win.title = "QQMusic.exe", "QQ音乐"
    adapter.launch_app = lambda query: win
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    approvals = []
    decisions = [
        {"action": "click", "target": 1},
        {"action": "type_text", "target": 2, "text": "测试"},
        {"action": "scroll", "direction": "down"},
        {"action": "done", "summary": "已搜索并浏览结果"},
    ]

    async def plan(state, image):
        assert image is None
        return DECISION.validate_python(decisions.pop(0))

    def report(phase, _):
        if phase == "approval":
            approvals.extend(c["action"] for c in ctrl.approvals.pending_for(CID))

    req = request("打开 QQ 音乐，搜索测试并向下滚动", provider="deepseek", model="deepseek-flash")
    run = DesktopRun(ctrl, req, report, plan)
    reply = asyncio.run(run.run(intent(req)))
    assert run.status == "completed" and reply == "已搜索并浏览结果"
    assert approvals == []
    assert len(adapter.click_calls) == 1
    assert adapter.type_calls == ["测试"]
    assert adapter.scroll_calls == [-3]
    assert run._task_grant is None


@pytest.mark.parametrize("already_allowed", [True, False])
def test_empty_controls_vision_channel_continues_without_replay(tmp_path, already_allowed):
    from test_computer_vision_live import Cards

    adapter = Cards()
    win = adapter.windows[0]
    win.app, win.title = "QQMusic.exe", "QQ音乐"
    adapter.left[101] = True
    # Step 1 has a clickable control; after step 1 verifies, the app renders a custom canvas with empty controls.
    base_controls = list(FakeDesktopAdapter().controls[101])
    adapter.controls = {101: base_controls}
    orig_click = adapter.click

    def fake_click(x, y, **kwargs):
        ok = orig_click(x, y, **kwargs)
        if adapter.controls.get(101):
            adapter.controls[101][0].focused = True
            adapter.controls[101][0].value = "opened"
        return ok

    adapter.click = fake_click
    adapter.launch_app = lambda query: win
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)

    approvals = []
    seen = []
    decisions = [
        {"action": "click", "target": 1},
        {"action": "visual_click", "x": 265, "y": 525, "label": "blue tile"},
        {"action": "done", "summary": "视觉点击完成"},
    ]

    async def plan(state, image):
        seen.append((state, image))
        return DECISION.validate_python(decisions.pop(0))

    def report(phase, _):
        if phase == "verified" and adapter.controls.get(101):
            adapter.controls[101] = []
        if phase == "approval":
            card, = ctrl.approvals.pending_for(CID)
            approvals.append((card["action"], card["purpose"]))
            ctrl.resolve_approval(card["token"], "allow_once")

    req = request("打开 QQ 音乐，搜索测试", provider="openai", model="gpt-4o", computer_images=already_allowed)
    run = DesktopRun(ctrl, req, report, plan)
    reply = asyncio.run(run.run(intent(req)))
    assert run.status == "completed" and reply == "视觉点击完成"
    # Step 1 (control click) was never replayed; step 2 switched seamlessly to visual localization.
    assert len(adapter.click_calls) == 2
    assert 101 in adapter.done
    assert seen[0][0]["verified_actions"] == []
    assert [a["action"] for a in seen[1][0]["verified_actions"]] == ["click"]
    assert seen[1][0]["visual_click"] is True and seen[1][1] is not None
    if already_allowed:
        assert approvals == []
    else:
        assert len(approvals) == 1
        assert approvals[0][0] == "observe"
        assert "仅限此窗口" in approvals[0][1]


def test_empty_controls_non_vision_channel_skips_empty_approval_and_guides_recovery(tmp_path):
    adapter = FakeDesktopAdapter()
    win = adapter.windows[0]
    win.app, win.title = "QQMusic.exe", "QQ音乐"
    adapter.controls[101] = []
    adapter.ocr_image = lambda _: []
    adapter.launch_app = lambda query: win
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    approvals = []

    def report(phase, _):
        if phase == "approval":
            approvals.append(phase)

    req = request("打开 QQ 音乐，搜索测试", provider="deepseek", model="deepseek-flash", computer_images=False)
    run = DesktopRun(ctrl, req, report)
    reply = asyncio.run(run.run(intent(req)))
    assert run.status == "failed"
    assert approvals == []
    assert not run.model_called
    assert "本地预览" in reply and "不支持图片输入" in reply
    assert "启用本次截图分享" not in reply
    assert run.recovery == {
        "kind": "switch_vision_model",
        "provider": "deepseek",
        "model": "deepseek-flash",
        "app": "QQMusic.exe",
    }


def test_task_grant_stops_on_window_replacement_and_never_carries_across_apps(tmp_path):
    # 1. Window replaced (PID changes mid-task) -> task immediately stops and revokes grant.
    adapter = FakeDesktopAdapter()
    win = adapter.windows[0]
    win.app, win.title = "QQMusic.exe", "QQ音乐"
    adapter.launch_app = lambda query: win
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    decisions = [
        {"action": "click", "target": 1},
        {"action": "scroll", "direction": "down"},
        {"action": "done", "summary": "done"},
    ]

    async def plan_replace(state, image):
        if state["verified_actions"]:
            win.pid += 99
        return DECISION.validate_python(decisions.pop(0))

    req = request("打开 QQ 音乐，搜索测试")
    run = DesktopRun(ctrl, req, lambda *_: None, plan_replace)
    reply = asyncio.run(run.run(intent(req)))
    assert run.status == "failed"
    assert "身份" in reply
    assert len(adapter.click_calls) == 1 and adapter.scroll_calls == []
    assert run._task_grant is None

    # 2. Sensitive ops remain protected even on an explicitly named app.
    adapter2 = FakeDesktopAdapter()
    win2 = adapter2.windows[0]
    win2.app, win2.title = "QQMusic.exe", "QQ音乐"
    adapter2.launch_app = lambda query: win2
    ctrl2 = ComputerUseController(base_dir=tmp_path / "s2", adapter=adapter2)
    req_sensitive = request("打开 QQ 音乐并登录账号")
    run_sensitive = DesktopRun(ctrl2, req_sensitive, lambda *_: None)
    reply_s = asyncio.run(run_sensitive.run(intent(req_sensitive)))
    assert "手动接管" in reply_s and not adapter2.click_calls

    # 3. Switching to a second app revokes first app's task grant and requires fresh approval.
    adapter3 = FakeDesktopAdapter()
    adapter3.windows[0].app, adapter3.windows[0].title = "QQMusic.exe", "QQ音乐"
    adapter3.windows[1].app, adapter3.windows[1].title = "Beacon", "Beacon"
    adapter3.windows[1].x, adapter3.windows[1].y = adapter3.windows[0].x, adapter3.windows[0].y
    adapter3.controls[202] = list(FakeDesktopAdapter().controls[101])
    adapter3.launch_app = lambda query: adapter3.windows[0]
    ctrl3 = ComputerUseController(base_dir=tmp_path / "s3", adapter=adapter3)
    approvals = []
    plan3 = [
        {"action": "click", "target": 1},
        {"action": "switch_window", "app": "Beacon"},
        {"action": "click", "target": 1},
        {"action": "done", "summary": "两窗口完成"},
    ]

    async def predict3(state, image):
        return DECISION.validate_python(plan3.pop(0))

    def report3(phase, _):
        if phase == "approval":
            card, = ctrl3.approvals.pending_for(CID)
            approvals.append((card["scope"], card["action"]))
            ctrl3.resolve_approval(card["token"], "allow_once")

    req3 = request("打开 QQ 音乐搜索测试，切换到 Beacon 点击保存")
    run3 = DesktopRun(ctrl3, req3, report3, predict3)
    reply3 = asyncio.run(run3.run(intent(req3)))
    assert run3.status == "completed" and reply3 == "两窗口完成"
    # QQMusic.exe needed 0 approvals; Beacon (second app) required fresh switch + observe + click approvals.
    assert approvals == [
        ("Beacon#202", "switch_window"),
        ("Beacon#202", "observe"),
        ("Beacon#202", "click"),
    ]


def test_desktop_turn_failure_not_duplicated_and_exposes_recovery(tmp_path, monkeypatch):
    from ccode import web

    adapter = FakeDesktopAdapter()
    win = adapter.windows[0]
    win.app, win.title = "QQMusic.exe", "QQ音乐"
    adapter.controls[101] = []
    adapter.ocr_image = lambda _: []
    adapter.launch_app = lambda query: win
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    monkeypatch.setattr(web, "computer_use", ctrl)
    cid = "cu-recovery-test"
    monkeypatch.setitem(web.conversations, cid, [])
    events = []
    monkeypatch.setattr(web, "_progress_add", lambda _cid, step: events.append(step))

    req = ChatRequest(
        conversation_id=cid,
        message="打开 QQ 音乐，搜索测试",
        provider="deepseek",
        model="deepseek-flash",
        sandbox_mode="computer_use",
        stream=True,
    )
    result = asyncio.run(web._desktop_turn(req, "act"))
    assert result["status"] == "failed"
    assert result["computer_recovery"] == {
        "kind": "switch_vision_model",
        "provider": "deepseek",
        "model": "deepseek-flash",
        "app": "QQMusic.exe",
    }
    assert "不支持图片输入" in result["response"]
    assert all(step["summary"] != result["response"] for step in result["steps"])
    assert events[-1]["phase"] == "end" and events[-1]["ok"] is False and not events[-1]["task_active"]
