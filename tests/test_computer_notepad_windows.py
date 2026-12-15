"""Opt-in Windows Notepad acceptance test: real capture, UIA read, SendInput typing, readback, and takeover."""
import asyncio
import os
import secrets
import subprocess
import sys
import time

import pytest

from ccode.api_models import ChatRequest
from ccode.computer_use import ComputerUseController
from ccode.computer_use.agent_loop import DesktopRun
from ccode.computer_use.planner import DECISION, DesktopPlanner


def _notepad_pids() -> set[int]:
    if sys.platform != "win32":
        return set()
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq Notepad.exe", "/FO", "CSV", "/NH"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        pids: set[int] = set()
        for line in out.splitlines():
            parts = [p.strip().strip('"') for p in line.split(",")]
            if len(parts) >= 2 and parts[1].isdigit():
                pids.add(int(parts[1]))
        return pids
    except Exception:
        return set()


def _current_window_title(hwnd: int) -> str:
    if not hwnd or sys.platform != "win32":
        return ""
    try:
        import ctypes
        import ctypes.wintypes as wt
        u32 = ctypes.windll.user32
        buf = ctypes.create_unicode_buffer(512)
        n = u32.GetWindowTextW(wt.HWND(hwnd), buf, len(buf))
        return buf.value[:n] if n > 0 else ""
    except Exception:
        return ""


def _cleanup_notepad_fixture(window, proc: subprocess.Popen | None, before_pids: set[int], stem: str) -> None:
    """Close only the test-launched Notepad process when it owns our temporary fixture window."""
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    if window is not None and sys.platform == "win32":
        try:
            live_title = _current_window_title(window.hwnd) or (window.title or "")
            if window.pid and window.pid not in before_pids and stem.lower() in live_title.lower():
                subprocess.run(
                    ["taskkill", "/F", "/PID", str(int(window.pid))],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
        except Exception:
            pass


@pytest.mark.skipif(sys.platform != "win32" or os.getenv("CCODE_TEST_NOTEPAD") != "1",
                    reason="requires an interactive Windows test desktop with Notepad")
def test_notepad_capture_input_readback_takeover(tmp_path):
    ctrl = ComputerUseController(base_dir=tmp_path)
    permissions = ctrl.adapter.system_permissions()
    assert permissions.get("win32_gui", True), f"Windows desktop permissions missing: {permissions}"

    fixture_file = tmp_path / ("ccode-notepad-" + secrets.token_hex(6) + ".txt")
    fixture_file.write_text("", encoding="utf-8")
    text = "ccode" + str(100000 + secrets.randbelow(900000))
    cid = "win-notepad"
    live_model = os.getenv("CCODE_VISION_MODEL", "").strip()
    live_provider = os.getenv("CCODE_VISION_PROVIDER", "codex").strip()
    req = ChatRequest(
        conversation_id=cid,
        sandbox_mode="computer_use",
        stream=True,
        provider=live_provider if live_model else "custom",
        model=live_model or "fixture",
        ollama_url=os.getenv("CCODE_VISION_URL", "http://127.0.0.1:11434"),
        api_key="local-test-only",
        reasoning_effort="low",
        computer_images=False,
        message="在当前窗口输入 " + text,
    )

    before_hwnds = {w.hwnd for w in ctrl.adapter.list_windows()}
    before_pids = _notepad_pids()
    proc = subprocess.Popen(["notepad.exe", str(fixture_file)])
    window = None
    live_planner = DesktopPlanner(req) if live_model else None

    def report(phase, detail):
        print("phase", phase, detail, flush=True)
        if phase != "approval":
            return
        card, = ctrl.approvals.pending_for(cid)
        assert card["action"] in {"observe", "type_text"}
        assert card["scope"].endswith(f"#{window.hwnd}")
        ctrl.resolve_approval(card["token"], "allow_once")

    async def plan(state, image):
        if live_planner is not None:
            decision = await live_planner(state, image)
            print("decision", decision.action, flush=True)
            return decision
        if state["verified_actions"]:
            return DECISION.validate_python({"action": "done", "summary": "readback"})
        edit_candidates = [
            c for c in state["controls"]
            if c["focused"] and any(k in c["role"].lower() for k in ("edit", "document", "textarea", "textfield"))
        ]
        assert edit_candidates, f"No focused Notepad edit/document control found in: {state['controls']}"
        return DECISION.validate_python({"action": "type_text", "target": edit_candidates[0]["id"], "text": text})

    try:
        deadline = time.monotonic() + 15
        while True:
            wins = ctrl.adapter.list_windows()
            matches = [
                w for w in wins
                if fixture_file.stem.lower() in w.title.lower()
                and "notepad" in w.app.lower()
            ]
            if not matches:
                matches = [
                    w for w in wins
                    if w.hwnd not in before_hwnds and "notepad" in w.app.lower()
                ]
            if len(matches) == 1:
                window = matches[0]
                break
            assert time.monotonic() < deadline, f"No unique Notepad fixture window found; seen={[w.title for w in wins if 'notepad' in w.app.lower()]}"
            time.sleep(0.25)

        if not window.active:
            ctrl.adapter.focus_window(window.hwnd)
            time.sleep(0.3)

        ctrl.authorize_window(cid, hwnd=window.hwnd, capture_initial_preview=False)
        preview = ctrl.capture_preview(cid)
        assert preview["width"] > 100 and preview["height"] > 80

        run = DesktopRun(ctrl, req, report, plan)
        reply = asyncio.run(run.run("act"))
        assert run.status == "completed", f"Run did not complete cleanly: status={run.status}, reply={reply}"
        if not live_model:
            assert reply == "readback", f"Unexpected reply: {reply}"

        controls_after = ctrl.adapter.inspect_controls(window.hwnd)
        assert any(
            text in (c.value or "")
            for c in controls_after
            if any(k in c.role.lower() for k in ("edit", "document", "textarea", "textfield"))
        ), f"Typed text {text!r} not read back from Notepad UIA controls: {controls_after}"

        ctrl.takeover(cid)
        assert "接管" in asyncio.run(DesktopRun(ctrl, req, report, plan).run("act"))
        assert len(ctrl.timeline(cid)) >= 1
    finally:
        ctrl.stop(cid)
        _cleanup_notepad_fixture(window, proc, before_pids, fixture_file.stem)
        try:
            if fixture_file.exists():
                fixture_file.unlink()
        except Exception:
            pass
