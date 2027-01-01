"""Isolated Windows/AX simulations. Never access a real desktop, model or account."""
from dataclasses import replace
import time

import pytest

from ccode.computer_use import ComputerUseController
from ccode.computer_use import feedback
from ccode.computer_use.agent_loop import intent
from test_computer_agent_loop import CID, drive, request
from test_computer_use_v013 import FakeDesktopAdapter


@pytest.fixture
def ctrl(tmp_path):
    obj = ComputerUseController(base_dir=tmp_path, adapter=FakeDesktopAdapter())
    obj.authorize_window(CID, hwnd=101, capture_initial_preview=False)
    return obj


def resume(ctrl):
    cp = ctrl.status(CID)["session"]["checkpoint"]
    return request("@computer " + ("重新查看结果 " if cp["recheck"] else "继续任务 ") + cp["id"])


CLICK = {"action": "click", "target": 1}
DONE = {"action": "done", "summary": "已完成"}


@pytest.mark.parametrize("text", ["OpenAI SDK 报错", "openpyxl", "open file.py", "打开 C:\\test.txt",
                                  "打开 src/ccode/web.py", "启动服务器", "OpenAI 的截图 API"])
def test_no_launch(text):
    assert not intent(request(text), has_authorized_window=True)


@pytest.mark.parametrize("replace_process", [False, True])
def test_restore(ctrl, replace_process):
    a = ctrl.adapter
    # Use the actual macOS owner, not the shortcut used in the user prompt.
    w = replace(a.windows[0], app="Google Chrome")
    a.launch_app = lambda _: w
    count = []
    orig = a.capture_window

    def windows():
        count.append(True)
        return [replace(w, width=0, pid=999 if replace_process else w.pid)] if len(count) == 1 else [w]

    a.list_windows = windows
    shots = []
    a.capture_window = lambda *args: shots.append(True) or orig(*args)
    result, _ = drive(ctrl, request("打开 Chrome 截图"), [])
    assert len(shots) == (0 if replace_process else 1), result


@pytest.mark.parametrize("hwnd,pid,app", [(202, 1002, "Safari"), (202, 1001, "TextEdit"), (101, 1003, "TextEdit")])
def test_no_stale_cursor(ctrl, hwnd, pid, app):
    ctrl.capture_preview(CID)
    ctrl._session(CID).last_cursor["action"] = "click"
    ctrl.adapter.windows = [replace(ctrl.adapter.windows[0], hwnd=hwnd, pid=pid, app=app)]
    ctrl.authorize_window(CID, hwnd=hwnd, capture_initial_preview=False)
    assert not ctrl.status(CID)["cursor"] and not ctrl.status(CID)["latest_preview"]


def test_recheck_twice_then_success(ctrl, monkeypatch):
    monkeypatch.setattr(feedback, "CHECK_SECONDS", .01)
    a = ctrl.adapter
    a.click = lambda *args, **kw: a.click_calls.append(args) or True
    result, _ = drive(ctrl, request(), [CLICK])
    assert "待确认" in result
    for _ in range(2):
        result, seen = drive(ctrl, resume(ctrl), [])
        assert "仍无法确认" in result and not seen
    a.controls[101][0].focused = True
    assert "已核对" in drive(ctrl, resume(ctrl), [])[0]
    assert drive(ctrl, resume(ctrl), [DONE])[0] == "已完成"
    assert len(a.click_calls) == 1


def test_login_resume_no_retype(ctrl):
    action = {"action": "type_text", "target": 2, "text": "世界"}
    result, _ = drive(ctrl, request("输入世界"), [action, {"action": "handoff", "summary": "登录"}])
    assert "接管" in result
    cp = resume(ctrl)
    result, seen = drive(ctrl, cp, [action])
    assert seen[0][0]["goal"] == "输入世界"
    assert len(seen[0][0]["verified_actions"]) == 1
    assert "重复" in result and ctrl.adapter.type_calls == ["世界"]
    assert "失效" in drive(ctrl, cp, [])[0]


def test_two_second_delay(ctrl):
    a = ctrl.adapter
    start = []
    a.click = lambda *args, **kw: start.append(time.monotonic()) or True
    read = a.inspect_controls

    def delayed(hwnd):
        if start and time.monotonic() - start[0] > 2:
            a.controls[hwnd][0].focused = True
        return read(hwnd)

    a.inspect_controls = delayed
    assert drive(ctrl, request(), [CLICK, DONE])[0] == "已完成"
    assert len(start) == 1


def test_stop_cancels_checkpoint(ctrl):
    def pause(phase):
        if phase == "planning":
            ctrl.takeover(CID)

    drive(ctrl, request(), [CLICK], on_step=pause)
    cp = resume(ctrl)
    ctrl.stop(CID)
    assert "失效" in drive(ctrl, cp, [])[0]
    assert not ctrl.adapter.click_calls


def test_wrong_scroll_and_boundary(ctrl):
    a = ctrl.adapter
    action = {"action": "scroll", "direction": "up", "target": 3}
    assert "边界" in drive(ctrl, request("scroll up"), [action])[0]
    assert not a.scroll_calls
    a.controls[101][-1].scroll_y = 30
    assert "待确认" in drive(ctrl, request("scroll up"), [action])[0]
    assert a.scroll_calls == [3]


def test_empty_controls_no_card(ctrl):
    ctrl.adapter.controls[101] = []
    ctrl.adapter.ocr_image = lambda _: []
    phases = []
    reply, seen = drive(ctrl, request(provider="deepseek"), [], on_step=phases.append)
    assert "不支持图片" in reply and not seen and "approval" not in phases


def test_zoom_change_blocks_dispatch(ctrl):
    def step(phase):
        if phase == "execute":
            ctrl.adapter.list_displays = lambda: []

    assert "缩放" in drive(ctrl, request(), [CLICK], on_step=step)[0]
    assert not ctrl.adapter.click_calls


def test_multiline_cjk_draft(ctrl):
    a = ctrl.adapter
    a.controls[101][1].role = "AXTextArea"
    literal = "你好，World！\n下午 3:00。"
    action = {"action": "type_text", "target": 2, "text": literal}
    result, _ = drive(ctrl, request("在草稿输入" + literal), [action, DONE])
    assert result == "已完成" and a.type_calls == [literal]
    assert a.controls[101][1].value == "hello" + literal


def test_single_line_no_enter(ctrl):
    action = {"action": "type_text", "target": 2, "text": "早\n安"}
    result, _ = drive(ctrl, request("输入早\n安"), [action])
    assert "回车" in result and not ctrl.adapter.type_calls


@pytest.mark.parametrize("occupied", [False, True])
def test_local_public_transfer(ctrl, occupied):
    a = ctrl.adapter
    a.windows[1] = replace(a.windows[1], app="TextEdit", title="DraftB")
    a.controls[101][0].role = "AXStaticText"
    a.controls[101][0].name = "摘录"
    a.controls[101][0].value = "公开样例 mixed！"
    a.controls[101][1].focused = False
    a.controls[202] = [replace(a.controls[101][1], x=250, y=240, name="草稿", focused=True,
                               value="原文" if occupied else "")]
    decisions = [{"action": "switch_window", "app": "DraftB"},
                 {"action": "type_text", "target": 1, "text": "{{public_text}}"}, DONE]
    goal = "复制公开文本「摘录」，切换到 DraftB 窗口输入草稿"
    result, seen = drive(ctrl, request(goal), decisions)
    assert "公开样例" not in str(seen)
    assert a.controls[202][0].value == ("原文" if occupied else "公开样例 mixed！"), result
    assert len(a.type_calls) == int(not occupied)


def test_controlled_recheck_cannot_change_target(ctrl):
    drive(ctrl, request(), [{"action": "handoff", "summary": "等待"}])
    cp = resume(ctrl)
    ctrl.adapter.windows[0].title = "Other doc"
    assert "标题" in drive(ctrl, cp, [CLICK])[0]
    assert not ctrl.adapter.click_calls


def test_blocked_secret_never_checkpointed(ctrl):
    _, seen = drive(ctrl, request("输入密码 secret-value"), [])
    assert not seen and not ctrl._session(CID).checkpoint and not ctrl.adapter.type_calls


def test_same_window_grant_not_valid_after_pause(ctrl):
    card = ctrl.approvals.create_card(conversation_id=CID, action="click", scope="TextEdit#101",
                                      purpose="本机操作", data_destination="本机", automatic=True)
    ctrl.pause(CID)
    assert ctrl.resolve_approval(card.token, "allow_task")["card"]["status"] == "cancelled"
    assert not ctrl.adapter.click_calls


def test_diagnostics_contain_no_secrets(ctrl, monkeypatch):
    from ccode import web
    import asyncio
    import json
    monkeypatch.setattr(web, "computer_use", ctrl)
    ctrl._session(CID).metrics.update(phase="execute", category="pending", model_ms=25,
                                     note="/private/secret-token", token="sensitive", url="data:image")
    result = asyncio.run(web.computer_status(CID))["diagnostic"]
    assert set(result) == {"version", "platform", "phase", "category", "duration_ms"}
    assert result["duration_ms"] == {"model_ms": 25}
    assert "private" not in json.dumps(result) and "Draft.txt" not in json.dumps(result)


def test_nested_scroll_100_rows(ctrl):
    a = ctrl.adapter
    nested = replace(a.controls[101][-1], name="Rows", control_id="inner", x=150, width=200,
                     height=140, scroll_y=0, scroll_max_y=100)
    a.controls[101].append(nested)
    def scroll(x, y, delta):
        assert (x, y) == nested.center()
        a.scroll_calls.append(delta)
        nested.scroll_y += 25
        row = int(nested.scroll_y)
        a.controls[101][0].name = f"Row {row}"
        return True
    a.scroll = scroll
    result, seen = drive(ctrl, request("向下滚动到 Row 100"), [
        {"action": "scroll", "target": 4, "direction": "down"}] * 4 + [DONE])
    assert result == "已完成" and seen[-1][0]["controls"][0]["name"] == "Row 100"
    assert len(a.scroll_calls) == 4 and a.controls[101][3].scroll_y == 0


@pytest.mark.parametrize("scale", [1.25, 1.5, 2])
def test_ten_monitor_switches_no_old_cursor(ctrl, scale):
    for i in range(10):
        win = ctrl.adapter.windows[i % 2]
        win.display_id = "secondary" if i % 2 else "primary"
        win.x = -1600 if i % 2 else 100
        win.width, win.height = 640 / scale, 400 / scale
        ctrl.authorize_window(CID, hwnd=win.hwnd, capture_initial_preview=False)
        assert not ctrl.status(CID)["cursor"]
        ctrl.capture_preview(CID)
        assert ctrl.status(CID)["cursor"]["action"] == "preview"
        ctrl._session(CID).last_cursor["action"] = "click"


def test_recheck_visual_click_never_replays(tmp_path):
    from test_computer_vision_live import Cards
    from test_computer_visual import CLICK as VISUAL
    a = Cards()
    a.left = {101: True, 202: True}
    a.click = lambda x, y: a.click_calls.append((x, y)) or True
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=a)
    ctrl.authorize_window(CID, hwnd=101, capture_initial_preview=False)
    result, _ = drive(ctrl, request("点击蓝色", computer_images=True), [VISUAL])
    assert "待确认" in result
    assert "仍无法确认" in drive(ctrl, resume(ctrl), [])[0]
    ctrl.takeover(CID)
    with pytest.raises(RuntimeError):
        ctrl.capture_preview(CID)
    a.done.add(101)
    assert "已核对" in drive(ctrl, resume(ctrl), [])[0]
    assert len(a.click_calls) == 1
    assert ctrl._session(CID).state == "paused_user_takeover"


def test_recheck_missing_button_or_new_document_is_not_confirmation(ctrl):
    a = ctrl.adapter
    w = a.windows[0]
    controls = a.inspect_controls(101)
    receipt = feedback.Receipt.before("click", w, controls, controls[0])
    assert receipt.compare(controls[1:], w)[0] == "missing"
    assert receipt.compare(controls, replace(w, title="Another draft"))[0] == "window_changed"


def test_expired_checkpoint_and_different_owner_never_replay(ctrl):
    drive(ctrl, request(), [{"action": "handoff", "summary": "等待"}])
    cp = resume(ctrl)
    ctrl._session(CID).checkpoint.expires = time.monotonic() - 1
    assert "失效" in drive(ctrl, cp, [CLICK])[0]
    assert not ctrl.status(CID)["session"]["checkpoint"]
    drive(ctrl, request(), [{"action": "handoff", "summary": "等待"}])
    cp = resume(ctrl).model_copy(update={"model": "different-model"})
    assert "更换" in drive(ctrl, cp, [CLICK])[0]
    assert not ctrl.status(CID)["session"]["checkpoint"] and not ctrl.adapter.click_calls


@pytest.mark.parametrize("global_stop", [False, True])
def test_stop_revokes_live_window_before_worker_cleanup(ctrl, global_stop):
    session = ctrl._session(CID)
    generation = session.generation
    session.task_active = True
    session.last_verified_at = time.time()
    session.last_cursor = {"seq": 7}
    assert session.authorized_hwnd == 101

    result = ctrl.emergency_stop() if global_stop else ctrl.stop(CID)
    assert result["ok"]
    assert session.generation > generation
    assert not session.task_active
    assert session.last_verified_at is None and session.last_cursor is None
    assert not session.owner and not session.checkpoint
    assert not session.authorized_hwnd and not session.authorized_pid
    assert not session.authorized_title and not session.authorized_app
    assert not session.identity_fingerprint and not session.last_foreground_fingerprint
    if global_stop:
        assert session.state == "emergency_stopped"
        ctrl.reset_emergency_stop()
    assert ctrl.resume(CID)["session"]["state"] == "idle"


def test_single_action_skips_cluster_enumeration():
    from ccode.computer_use.cluster_orchestrator import detect_parallel_desktop_tasks
    assert detect_parallel_desktop_tasks("点击保存按钮", lambda: pytest.fail("unnecessary window scan")) == []


def test_chat_cluster_passes_parent_scope(ctrl, monkeypatch):
    import asyncio
    from ccode import web
    from ccode.computer_use import cluster_orchestrator as cluster

    async def dispatch(pool, tasks, **kwargs):
        assert kwargs["parent_cid"] == CID
        assert len(tasks) == 2
        return {"summary": "ok", "completed": 2, "ok": True}

    monkeypatch.setattr(web, "computer_use", ctrl)
    monkeypatch.setattr(web, "conversations", {CID: []})
    monkeypatch.setattr(cluster, "run_parallel_cluster_task", dispatch)
    result = asyncio.run(web._desktop_turn(
        request("同时在计算器窗口点击数字；在记事本窗口点击菜单"), "act"))
    assert result["status"] == "completed" and result["tool_calls"] == 2


@pytest.mark.parametrize("control", ["stop", "takeover", "emergency_stop", "pause"])
def test_preflight_control_wins_before_cluster_dispatch(ctrl, monkeypatch, control):
    import asyncio
    import threading
    from ccode import web
    from ccode.computer_use import cluster_orchestrator as cluster

    started, release = threading.Event(), threading.Event()

    def delayed():
        started.set()
        if not release.wait(2):
            raise AssertionError("event loop blocked")
        return ctrl.adapter.windows

    async def exercise():
        pending = asyncio.create_task(web._desktop_turn(
            request("同时在 TextEdit 写总结；在 Safari 查资料"), "act"))
        try:
            assert await asyncio.to_thread(started.wait, 1)
            if control == "emergency_stop":
                ctrl.emergency_stop()
            else:
                getattr(ctrl, control)(CID)
        finally:
            release.set()
        result = await pending
        assert result["status"] == "cancelled" and not result["tool_calls"]
        assert not ctrl.adapter.click_calls

    monkeypatch.setattr(web, "computer_use", ctrl)
    monkeypatch.setattr(ctrl.adapter, "list_windows", delayed)
    monkeypatch.setattr(cluster, "run_parallel_cluster_task",
                        lambda *a, **k: pytest.fail("stopped job dispatched"))
    asyncio.run(exercise())
