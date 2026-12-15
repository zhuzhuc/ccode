"""Opt-in TextEdit smoke test for an interactive, pre-authorized macOS test desktop."""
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
from ccode.computer_use.planner import DECISION


@pytest.mark.skipif(sys.platform != "darwin" or os.getenv("CCODE_TEST_TEXTEDIT") != "1",
                    reason="requires an interactive Mac with Accessibility and Screen Recording")
def test_textedit_capture_input_readback_takeover(tmp_path):
    ctrl = ComputerUseController(base_dir=tmp_path)
    permissions = ctrl.adapter.system_permissions()
    assert permissions["accessibility"] and permissions["screen_recording"], "macOS permissions are missing"
    file = tmp_path / ("ccode-fixture-" + secrets.token_hex(8) + ".txt")
    file.write_text("", encoding="utf-8")
    text = "ccode" + str(100000 + secrets.randbelow(900000))
    cid = "mac-textedit"
    req = ChatRequest(conversation_id=cid, sandbox_mode="computer_use", stream=True,
                      message="在当前窗口输入 " + text)
    subprocess.run(["/usr/bin/open", "-a", "TextEdit", str(file)], check=True, timeout=10)

    def report(phase, _):
        if phase != "approval":
            return
        card, = ctrl.approvals.pending_for(cid)
        assert card["action"] in {"observe", "type_text"}
        assert card["scope"].endswith(f"#{window.hwnd}")
        ctrl.resolve_approval(card["token"], "allow_once")

    async def plan(state, image):
        if state["verified_actions"]:
            return DECISION.validate_python({"action": "done", "summary": "readback"})
        edit, = [c for c in state["controls"] if c["focused"] and c["role"] == "AXTextArea"]
        return DECISION.validate_python({"action": "type_text", "target": edit["id"], "text": text})

    try:
        deadline = time.monotonic() + 15
        while True:
            matches = [w for w in ctrl.adapter.list_windows() if w.active and file.stem in w.title
                       and w.app in {"TextEdit", "文本编辑", "文字編輯"}]
            if len(matches) == 1:
                window = matches[0]
                break
            assert time.monotonic() < deadline, "No unique foreground TextEdit fixture"
            time.sleep(.25)
        ctrl.authorize_window(cid, hwnd=window.hwnd, capture_initial_preview=False)
        preview = ctrl.capture_preview(cid)
        assert preview["width"] > 0 and preview["height"] > 0
        run = DesktopRun(ctrl, req, report, plan)
        assert asyncio.run(run.run("act")) == "readback"
        assert any(c.role == "AXTextArea" and c.value.strip() == text
                   for c in ctrl.adapter.inspect_controls(window.hwnd))
        ctrl.takeover(cid)
        assert "接管" in asyncio.run(DesktopRun(ctrl, req, report, plan).run("act"))
        assert len(ctrl.timeline(cid)) == 1
    finally:
        ctrl.stop(cid)
        # Match the full, unique temporary path. Never close the front document by index.
        close = """on run argv
        set wanted to item 1 of argv
        tell application "TextEdit"
            repeat with d in documents
                try
                    if (path of d as text) is wanted then
                        close d saving no
                        exit repeat
                    end if
                end try
            end repeat
        end tell
        end run"""
        subprocess.run(["/usr/bin/osascript", "-e", close, str(file)], check=True, timeout=10)
