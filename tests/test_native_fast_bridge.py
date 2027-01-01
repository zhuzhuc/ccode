"""Tests for MC-07 (low-latency in-process bridges), MC-10 (focus-free background control),
and MC-13 (multi-cursor click-through overlay parity across macOS, Windows, and Linux).
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from ccode.computer_use import ComputerUseController, native_bridge
from ccode.computer_use.adapter import SystemDesktopAdapter, UIControl, WindowInfo
from test_computer_use_v013 import FakeDesktopAdapter

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS in-process CoreGraphics fast display probe")
def test_mc07_macos_list_displays_in_process_under_20ms():
    t0 = time.perf_counter()
    rows = native_bridge.mac_list_displays_fast()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert isinstance(rows, list) and len(rows) >= 1
    assert rows[0]["width"] > 0 and rows[0]["height"] > 0
    assert rows[0]["scale"] >= 1.0
    # Warm in-process CoreGraphics call should never take osascript-level latency (~200ms)
    t1 = time.perf_counter()
    rows2 = native_bridge.mac_list_displays_fast()
    warm_ms = (time.perf_counter() - t1) * 1000.0
    assert len(rows2) == len(rows)
    assert warm_ms < 20.0, f"expected <20ms in-process CG display list, got {warm_ms:.2f}ms (first={elapsed_ms:.2f}ms)"


def test_mc07_macos_click_prefers_in_process_fast_path(monkeypatch):
    # Isolate both platform selectors. On Windows the adapter checks os.name
    # before sys.platform and would otherwise dispatch a real desktop click.
    from types import SimpleNamespace
    from ccode.computer_use import adapter as adapter_module
    monkeypatch.setattr(adapter_module, "os", SimpleNamespace(name="posix", environ={}))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("CCODE_SMOOTH_CURSOR", raising=False)
    calls: list[tuple[float, float, str, bool]] = []
    monkeypatch.setattr(
        native_bridge,
        "mac_click_fast",
        lambda x, y, button="left", double=False: calls.append((x, y, button, double)) or True,
    )
    def _no_osascript(*_args, **_kwargs):
        raise AssertionError("osascript must not be spawned when in-process CoreGraphics succeeds")
    monkeypatch.setattr(subprocess, "run", _no_osascript)

    adapter = SystemDesktopAdapter()
    assert adapter.click(320.0, 240.0, button="left", double=False) is True
    assert calls == [(320.0, 240.0, "left", False)]


def test_mc10_background_control_priority_and_physical_fallback(tmp_path):
    """Controller prefers focus-free invoke_control / scroll_control and cleanly falls back to physical click/scroll."""

    class BgAwareAdapter(FakeDesktopAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.bg_click_calls: list[str] = []
            self.bg_scroll_calls: list[tuple[str, int]] = []
            self.bg_click_succeeds = True
            self.bg_scroll_succeeds = True

        def invoke_control(self, win: WindowInfo, ctrl: UIControl) -> bool:
            self.bg_click_calls.append(ctrl.control_id)
            if not self.bg_click_succeeds:
                return False
            # Simulate AXPress/PostMessage activating the control in the real window state
            for c in self.controls.get(win.hwnd, []):
                if c.control_id == ctrl.control_id:
                    c.focused = True
            return True

        def scroll_control(self, win: WindowInfo, ctrl: UIControl | None, delta_y: int) -> bool:
            self.bg_scroll_calls.append((ctrl.control_id if ctrl else "", delta_y))
            if not self.bg_scroll_succeeds:
                return False
            for c in self.controls.get(win.hwnd, []):
                if ctrl is not None and c.control_id == ctrl.control_id:
                    c.scroll_y = max(0.0, min(c.scroll_max_y, c.scroll_y - delta_y / 10.0))
            return True

    adapter = BgAwareAdapter()
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    cid = "bg-test"
    ctrl.authorize_window(cid, hwnd=101, capture_initial_preview=False)

    # 1. Background-first click succeeds without calling physical click()
    req = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"})
    tok = req["approval_card"]["token"]
    ctrl.resolve_approval(tok, "allow_once")
    res = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"}, approval_token=tok)
    assert res["ok"] is True and res["verified"] is True
    assert res["background_control"] is True
    assert adapter.bg_click_calls == ["btn-save"]
    assert adapter.click_calls == []

    # 2. When background invoke_control returns False, controller seamlessly falls back to physical click()
    adapter.bg_click_succeeds = False
    adapter.controls[101][0].focused = False
    req2 = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"})
    tok2 = req2["approval_card"]["token"]
    ctrl.resolve_approval(tok2, "allow_once")
    res2 = ctrl.execute_action(cid, action="click", params={"control_id": "btn-save"}, approval_token=tok2)
    assert res2["ok"] is True and res2["background_control"] is False
    assert len(adapter.click_calls) == 1

    # 3. Background-first scroll succeeds without calling physical scroll()
    req3 = ctrl.execute_action(cid, action="scroll", params={"delta_y": -200})
    tok3 = req3["approval_card"]["token"]
    ctrl.resolve_approval(tok3, "allow_once")
    res3 = ctrl.execute_action(cid, action="scroll", params={"delta_y": -200}, approval_token=tok3)
    assert res3["ok"] is True and res3["background_control"] is True
    assert len(adapter.bg_scroll_calls) == 1
    assert adapter.scroll_calls == []


def test_mc10_system_adapter_blocks_sensitive_and_disabled_background_controls():
    adapter = SystemDesktopAdapter()
    win = WindowInfo(hwnd=101, pid=42, app="Demo", title="Demo", width=800, height=600, active=True)
    secret = UIControl("pwd", "AXSecureTextField", "Password", x=10, y=10, width=100, height=24, sensitive=True)
    disabled = UIControl("btn", "AXButton", "Save", x=10, y=50, width=80, height=24, enabled=False)
    assert adapter.invoke_control(win, secret) is False
    assert adapter.invoke_control(win, disabled) is False


def test_mc10_linux_window_and_mpx_bridge_parsing(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(native_bridge.shutil, "which", lambda name: f"/usr/bin/{name}")

    def _fake_run(cmd, **_kwargs):
        exe = cmd[0]
        if exe == "wmctrl":
            return subprocess.CompletedProcess(
                cmd, 0,
                stdout="0x03200007  0 1234 100 120 1280 720  myhost Chrome - Reports\n",
                stderr="",
            )
        if exe == "xdotool" and cmd[1] == "getactivewindow":
            return subprocess.CompletedProcess(cmd, 0, stdout="52428807\n", stderr="")
        if exe == "xinput":
            return subprocess.CompletedProcess(
                cmd, 0,
                stdout=(
                    "⎡ Virtual core pointer                    \tid=2\t[master pointer  (3)]\n"
                    "⎡ CursorCluster2 pointer                  \tid=14\t[master pointer (15)]\n"
                ),
                stderr="",
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(native_bridge.subprocess, "run", _fake_run)
    monkeypatch.setattr(native_bridge, "_linux_proc_name", lambda pid: "chrome" if pid == 1234 else "")

    caps = native_bridge.linux_detect_capabilities()
    assert caps["platform"] == "linux" and caps["mpx_supported"] is True

    wins = native_bridge.linux_list_windows("chrome")
    assert len(wins) == 1
    assert wins[0]["hwnd"] == 0x03200007 and wins[0]["active"] is True and wins[0]["process"] == "chrome"

    masters = native_bridge.linux_list_mpx_masters()
    assert len(masters) == 2
    assert masters[1] == {"name": "CursorCluster2 pointer", "id": 14}


def test_mc13_native_multi_cursor_overlay_parity():
    mac_hud = (ROOT / "mac/CCode/DesktopControlView.swift").read_text(encoding="utf-8")
    mac_web = (ROOT / "mac/CCode/WebView.swift").read_text(encoding="utf-8")
    mac_app = (ROOT / "mac/CCode/CCodeApp.swift").read_text(encoding="utf-8")
    win_overlay = (ROOT / "win/src/cursor_overlay.rs").read_text(encoding="utf-8")
    win_main = (ROOT / "win/src/main.rs").read_text(encoding="utf-8")
    board_js = (ROOT / "src/ccode/static/agent-board.js").read_text(encoding="utf-8")

    # macOS click-through multi-cursor overlay
    assert "func updateClusterCursors(" in mac_hud
    assert "ignoresMouseEvents = true" in mac_hud
    assert "ClusterCursorOverlayView" in mac_hud
    assert "clearClusterCursors()" in mac_hud
    assert "hasNativeClusterCursors: true" in mac_web
    assert 'case "clusterCursors":' in mac_web
    assert "updateClusterCursors:" in mac_app

    # Windows click-through multi-cursor overlay
    assert "WS_EX_LAYERED" in win_overlay
    assert "WS_EX_TRANSPARENT" in win_overlay
    assert "WS_EX_NOACTIVATE" in win_overlay
    assert "UpdateLayeredWindow" in win_overlay
    assert "ClusterCursorOverlayManager" in win_overlay
    assert "hasNativeClusterCursors: true" in win_main
    assert '"clusterCursors"' in win_main
    assert "cluster_cursors.shutdown()" in win_main

    # Frontend bridge
    assert "syncNativeClusterCursors" in board_js
    assert "updateClusterCursors" in board_js
