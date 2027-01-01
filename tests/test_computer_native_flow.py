"""Real mouse event on two temporary canvases only. Requires an interactive test desktop."""
import asyncio
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

import pytest

from ccode.api_models import ChatRequest
from ccode.computer_use import ComputerUseController
from ccode.computer_use.adapter import SystemDesktopAdapter
from ccode.computer_use.agent_loop import DesktopRun, intent
from ccode.computer_use.planner import DECISION, DesktopPlanner


class FixtureDesktop(SystemDesktopAdapter):
    """Keep native discovery, capture, hit testing and input confined to the two child processes."""
    def __init__(self):
        self.children = {}

    def list_windows(self, query=""):
        return [w for w in super().list_windows(query)
                if w.pid in self.children and w.title == self.children[w.pid][0]]

    def capture_window(self, hwnd, dest_dir):
        assert any(w.hwnd == hwnd for w in self.list_windows())
        return super().capture_window(hwnd, dest_dir)

    def focus_window(self, hwnd):
        win, = [w for w in self.list_windows() if w.hwnd == hwnd]
        (self.children[win.pid][1] / "activate").touch()
        return super().focus_window(hwnd)

    def click(self, x, y, **kwargs):
        win, = [w for w in self.list_windows() if w.active]
        # Refuse title-bar/edge clicks even if the vision model misreads the image.
        if not (.05 < (x-win.x)/win.width < .95 and .27 < (y-win.y)/win.height < .84):
            return False
        if not self.point_in_window(win.hwnd, x, y):
            return False
        return super().click(x, y, **kwargs)

    def type_text(self, text):
        raise AssertionError("This test never types")

    def scroll(self, *args):
        raise AssertionError("This test never scrolls")


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"} or os.getenv("CCODE_NATIVE_VISUAL") != "1",
                    reason="explicit isolated native test desktop required")
def test_native_two_windows(tmp_path):
    adapter = FixtureDesktop()
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    processes = []
    labels = ["Atlas", "Beacon"]
    codes = [str(100000 + secrets.randbelow(900000)) for _ in labels]
    live = os.getenv("CCODE_VISION_MODEL")
    sides = [secrets.randbits(1) if live else 1 for _ in labels]
    native_ollama = live and os.getenv("CCODE_VISION_PROVIDER") == "ollama"
    req = ChatRequest(conversation_id="canvas", sandbox_mode="computer_use", stream=True,
        provider="ollama" if native_ollama else "custom", model=live or "fixture", api_key="local-test-only",
        ollama_url="http://127.0.0.1:18786" if native_ollama else "http://127.0.0.1:18786/v1", computer_images=True,
        message="@computer Click the blue tile in Atlas, then after seeing its receipt switch to Beacon "
                "and click the blue tile in Beacon. Once Beacon displays a receipt, answer only its six digits.")
    observed = []
    decisions = iter([{"action":"visual_click", "x":270, "y":540, "label":"Blue tile"},
                      {"action":"switch_window", "app":"Beacon"},
                      {"action":"visual_click", "x":270, "y":540, "label":"Blue tile"},
                      {"action":"done", "summary":codes[1]}])
    model = DesktopPlanner(req)

    async def plan(state, image):
        assert image and image.is_file()
        observed.append(state["current_app"])
        if live:
            start = time.monotonic()
            try:
                decision = await model(state, image)
            except Exception as exc:
                print("live error", type(exc).__name__, flush=True)
                raise
            print("live", live, "screenshot_bytes", image.stat().st_size,
                  "inference_seconds", round(time.monotonic() - start, 2), flush=True)
        else:
            decision = DECISION.validate_python(next(decisions))
        print("decision", decision.action, flush=True)
        return decision

    def report(phase, _):
        print(phase, flush=True)
        if live and phase == "authorize":
            raise AssertionError("Live planner requested an unresolved window; no manual selection allowed")
        if phase == "approval":
            card, = ctrl.approvals.pending_for("canvas")
            assert card["action"] in {"observe", "switch_window", "visual_click"}
            assert int(card["scope"].rsplit("#", 1)[1]) in handles
            ctrl.resolve_approval(card["token"], "allow_once")

    try:
        for i in (1, 0):
            folder = tmp_path / labels[i]
            folder.mkdir()
            proc = subprocess.Popen([sys.executable, str(Path(__file__).with_name("computer_canvas_fixture.py")),
                                     str(folder), labels[i], str(sides[i]), codes[i]])
            processes.append(proc)
            deadline = time.monotonic() + 10
            while not (folder / "pid").is_file():
                assert proc.poll() is None and time.monotonic() < deadline, "Test canvas did not start"
                time.sleep(.1)
            # A Windows venv launcher may own a different PID than the Tk GUI child.
            pid = int((folder / "pid").read_text(encoding="ascii"))
            adapter.children[pid] = labels[i], folder
            while not any(w.pid == pid for w in adapter.list_windows()):
                assert proc.poll() is None and time.monotonic() < deadline, "Test canvas did not appear"
                time.sleep(.15)
        windows = adapter.list_windows()
        handles = {w.hwnd for w in windows}
        assert len(handles) == 2
        first, = [w for w in windows if w.title == labels[0]]
        if not first.active:
            adapter.focus_window(first.hwnd)
        ctrl.authorize_window("canvas", hwnd=first.hwnd, capture_initial_preview=False)
        run = DesktopRun(ctrl, req, report, plan)
        reply = asyncio.run(run.run(intent(req)))
        assert run.status == "completed" and reply == codes[1], reply
        assert len(observed) == 4
        if live:
            print("Matched random Beacon receipt, observations:", len(observed), flush=True)
        assert all((tmp_path / title / "clicks").read_text().splitlines() == ["blue"] for title in labels)
        ctrl.takeover("canvas")
        assert "接管" in asyncio.run(DesktopRun(ctrl, req, report).run("preview"))
    finally:
        ctrl.stop("canvas")
        for label in labels:
            if (tmp_path / label).is_dir():
                (tmp_path / label / "close").touch()
        for proc in processes:
            proc.wait(timeout=6)
