"""Regression coverage for Mac and Windows Computer Use selection and focus."""
import sys
from types import SimpleNamespace

import pytest

from ccode.computer_use import ComputerUseController, SystemDesktopAdapter, WindowInfo
from ccode.computer_use import adapter
from ccode.computer_use.agent_loop import extract_launch_app


@pytest.mark.parametrize("platform,owner", [("darwin", "文本编辑"), ("win32", "Notepad.exe")])
def test_select_owner_not_document_or_partial_process(monkeypatch, tmp_path, platform, owner):
    desktop = SystemDesktopAdapter()
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=desktop)
    monkeypatch.setattr(sys, "platform", platform)
    browser = WindowInfo(1, 11, "chrome.exe", "Notepad", 0, 0, 640, 480, True)
    other = WindowInfo(3, 33, "Notepad++.exe", "Notepad", 0, 0, 620, 480)
    editor = WindowInfo(2, 22, owner, "Example", 0, 0, 600, 480)
    rows = [browser, other, editor]
    desktop.list_windows = lambda: rows

    def focus(hwnd):
        assert hwnd == editor.hwnd
        browser.active, editor.active = False, True
        return True

    desktop.focus_window = focus
    assert desktop.launch_app("记事本") == editor
    assert ctrl.authorize_window("c", app="Notepad", capture_initial_preview=False)["window"]["hwnd"] == 2
    rows.append(WindowInfo(4, 22, owner, "Second", 0, 0, 600, 480))
    with pytest.raises(ValueError, match="多个窗口"):
        ctrl.authorize_window("c", app="记事本", capture_initial_preview=False)


def test_launch_never_returns_stale_window(monkeypatch):
    desktop = SystemDesktopAdapter()
    original = WindowInfo(1, 22, "Firefox", "Doc", 0, 0, 600, 480, True)
    replacement = WindowInfo(1, 33, "Firefox", "Doc", 0, 0, 600, 480, True)
    snapshots = iter([[original], [replacement]])
    desktop.list_windows = lambda: next(snapshots)
    assert desktop.launch_app("Firefox") is None


@pytest.mark.parametrize("present,expected", [(True, "paused_focus_lost"), (None, "paused_focus_lost"),
                                               (False, "paused_window_closed")])
def test_missing_window_never_replays_input(tmp_path, present, expected):
    desktop = SystemDesktopAdapter()
    rows = [WindowInfo(1, 10, "Firefox", "Doc", 0, 0, 600, 480, True)]
    desktop.list_windows = lambda: rows
    desktop.window_present = lambda hwnd, pid: present
    desktop.type_text = lambda text: pytest.fail("unexpected input")
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=desktop)
    ctrl.authorize_window("c", hwnd=1, capture_initial_preview=False)
    win = rows.pop()
    assert ctrl.execute_action("c", action="type_text")["state"] == expected
    rows.append(win)
    assert ctrl.execute_action("c", action="type_text")["paused"]
    ctrl.resume("c")
    win.pid = 100
    assert ctrl.execute_action("c", action="type_text")["state"] == "paused_identity_change"


@pytest.mark.parametrize("bounds,active", [("[10,20,640,400]", [False, True]),
                                           ("[0,0,1,1]", [False, False]), ("", [False, False])])
def test_mac_focus_uses_ax_not_popover(monkeypatch, bounds, active):
    rows = [dict(pid=22, active=True, x=20, y=30, width=123, height=44),
            dict(pid=22, active=False, x=10, y=20, width=640, height=400)]
    monkeypatch.setattr(adapter.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=bounds))
    SystemDesktopAdapter._resolve_mac_focus(rows)
    assert [w["active"] for w in rows] == active


def test_launch_keeps_input_out_of_application_name():
    assert extract_launch_app("打开记事本输入你好") == "记事本"
    assert extract_launch_app("open Notepad type hello") == "Notepad"
    assert extract_launch_app("打开输入法") == "输入法"


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_disabled_field_never_receives_text(monkeypatch, platform):
    desktop = SystemDesktopAdapter()
    win = WindowInfo(1, 10, "Editor", "Doc", 0, 0, 600, 480, True)
    field = adapter.UIControl("text", "AXTextArea", "Text", enabled=False, focused=True)
    monkeypatch.setattr(sys, "platform", platform)
    desktop.type_text = lambda text: pytest.fail("disabled field")
    monkeypatch.setattr(adapter.subprocess, "run", lambda *a, **kw: pytest.fail("disabled field"))
    assert not desktop.type_into_control(win, field, "text")
