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


def test_windows_waits_for_delayed_foreground_without_stealing_focus(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(adapter.time, "sleep", lambda _: None)
    desktop = SystemDesktopAdapter()
    win = WindowInfo(101, 22, "QQMusic.exe", "Ready", 0, 0, 600, 480, False)
    attempts, focus_calls = [], []

    def windows():
        attempts.append(1)
        win.active = len(attempts) >= 8
        return [win]

    desktop.list_windows = windows
    desktop.focus_window = lambda hwnd: focus_calls.append(hwnd) or True
    assert desktop.launch_app("qq音乐") is win
    assert focus_calls == [101]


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


def test_mac_focus_handles_fullscreen_chrome_and_tcc_denied(monkeypatch):
    # Fullscreen Chrome splits AXFocusedWindow [0,0,1512,982] into toolbar/notch strips + main 1512x827 content CGWindow
    rows = [
        dict(pid=2975, active=True, x=0, y=0, width=1512, height=33),
        dict(pid=2975, active=True, x=0, y=155, width=1512, height=827),
        dict(pid=2975, active=True, x=0, y=38, width=1512, height=81),
    ]
    monkeypatch.setattr(adapter.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout="[0,0,1512,982]", stderr=""))
    SystemDesktopAdapter._resolve_mac_focus(rows)
    assert [w["active"] for w in rows] == [False, True, False]

    # When osascript lacks System Events TCC (-25211), keep the single largest main window active instead of wiping all siblings
    rows2 = [
        dict(pid=2975, active=True, x=0, y=0, width=1512, height=33),
        dict(pid=2975, active=True, x=0, y=155, width=1512, height=827),
    ]
    monkeypatch.setattr(
        adapter.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(stdout="", stderr="osascript is not allowed assistive access. (-25211)"),
    )
    SystemDesktopAdapter._resolve_mac_focus(rows2)
    assert [w["active"] for w in rows2] == [False, True]


def test_cursor_telemetry_recorded_on_actions_and_preview(tmp_path):
    from test_computer_use_v013 import FakeDesktopAdapter

    fake = FakeDesktopAdapter()
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=fake)
    ctrl.authorize_window("c-cur", hwnd=101, capture_initial_preview=True)
    st0 = ctrl.status("c-cur")
    assert st0["cursor"] is not None
    assert st0["cursor"]["action"] == "preview"
    assert 0.0 <= st0["cursor"]["rel_x"] <= 1.0
    assert 0.0 <= st0["cursor"]["rel_y"] <= 1.0
    seq0 = st0["cursor"]["seq"]

    # Approve and execute click -> cursor updates to control center with bumped seq
    gate = ctrl.execute_action("c-cur", action="click", params={"control_id": "btn-save"})
    token = gate["approval_card"]["token"]
    ctrl.resolve_approval(token, "allow_once")
    res = ctrl.execute_action("c-cur", action="click", params={"control_id": "btn-save"}, approval_token=token)
    assert res["ok"] is True
    st1 = ctrl.status("c-cur")
    assert st1["cursor"]["action"] == "click"
    assert st1["cursor"]["seq"] > seq0
    assert st1["session"]["cursor"]["seq"] == st1["cursor"]["seq"]

    # Verify macOS smooth glide JXA snippet contains CGEventMouseMoved
    jxa = SystemDesktopAdapter._mac_smooth_glide_jxa(420.0, 310.0, steps=6)
    assert "kCGEventMouseMoved" in jxa and "420.0" in jxa and "310.0" in jxa


def test_windows_and_macos_native_floating_hud_parity():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    mac_wv = (root / "mac" / "CCode" / "WebView.swift").read_text(encoding="utf-8")
    mac_hud = (root / "mac" / "CCode" / "DesktopControlView.swift").read_text(encoding="utf-8")
    win_main = (root / "win" / "src" / "main.rs").read_text(encoding="utf-8")
    win_hud = (root / "win" / "src" / "computer_hud.rs").read_text(encoding="utf-8")

    for src in (mac_wv, win_main):
        assert "hasNativeComputerHud: true" in src
        assert "updateComputerHud:" in src
        assert '"computerHud"' in src

    # Both native shells use the same 312x196 minimalist Codex-style HUD + hover-only 3 actions
    assert "width: 312, height: 196" in mac_hud
    assert "HUD_LOGICAL_WIDTH: f64 = 312.0" in win_hud
    assert "HUD_LOGICAL_HEIGHT: f64 = 196.0" in win_hud
    for label in ("暂停", "接管", "停止"):
        assert label in mac_hud
        assert label in win_hud

    # Windows native HUD is always-on-top, non-activating, off-taskbar, with click-through cursor ring
    for token in (
        "WS_EX_TOPMOST",
        "WS_EX_NOACTIVATE",
        "WS_EX_TOOLWINDOW",
        "MA_NOACTIVATE",
        "SW_SHOWNOACTIVATE",
        "WS_EX_TRANSPARENT",
        "UpdateLayeredWindow",
    ):
        assert token in win_hud
