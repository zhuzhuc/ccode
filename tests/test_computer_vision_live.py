"""Opt-in real model test. Only generated test cards are shared. No OS desktop access."""
import asyncio
import os
import secrets
from pathlib import Path

import fitz
import pytest

from ccode.api_models import ChatRequest
from ccode.computer_use import ComputerUseController
from ccode.computer_use.agent_loop import DesktopRun, intent
from ccode.computer_use.planner import DesktopPlanner
from test_computer_use_v013 import FakeDesktopAdapter


def draw_card(path: Path, code, left, done):
    path.parent.mkdir(parents=True, exist_ok=True)
    with fitz.open() as doc:
        page = doc.new_page(width=640, height=400)
        page.insert_text((32, 63), "RECEIPT" if done else "SELECT THE BLUE TILE", fontsize=28)
        if done:
            page.insert_text((110, 233), code, fontsize=100)
        else:
            for x in (50, 350):
                color = (.06, .3, .92) if (x == 50) == left else (.95, .4, .08)
                page.draw_rect((x, 110, x+240, 310), fill=color, color=color)
        page.get_pixmap().save(str(path))
    return path


class Cards(FakeDesktopAdapter):
    def __init__(self):
        super().__init__()
        self.windows[0].app, self.windows[1].app = "Atlas", "Beacon"
        self.windows[1].width, self.windows[1].height = 640, 400
        self.controls = {}
        self.left = {101: bool(secrets.randbits(1)), 202: bool(secrets.randbits(1))}
        self.codes = {hwnd: str(100000 + secrets.randbelow(900000)) for hwnd in self.left}
        self.done = set()

    def capture_window(self, hwnd, dest_dir):
        return draw_card(dest_dir / "card.png", self.codes[hwnd], self.left[hwnd], hwnd in self.done)

    def ocr_image(self, image_path):
        return []

    def point_in_window(self, hwnd, x, y):
        return any(w.hwnd == hwnd and w.active for w in self.windows)

    def click(self, x, y, **kwargs):
        window, = [w for w in self.windows if w.active]
        self.click_calls.append((x, y))
        origin = 50 if self.left[window.hwnd] else 350
        if origin < x - window.x < origin + 240 and 110 < y - window.y < 310:
            self.done.add(window.hwnd)
        return True


@pytest.mark.skipif(not os.getenv("CCODE_VISION_MODEL"), reason="explicit live model selection required")
def test_real_model_synthetic_probe(tmp_path):
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=Cards())
    req = ChatRequest(conversation_id="probe", sandbox_mode="workspace", stream=True,
        provider=os.getenv("CCODE_VISION_PROVIDER", "codex"), model=os.environ["CCODE_VISION_MODEL"],
        ollama_url=os.getenv("CCODE_VISION_URL", "http://127.0.0.1:11434"), api_key="local-test-only",
        reasoning_effort="low", message="@computer 测试图像通道")
    class ProbePlanner(DesktopPlanner):
        async def __call__(self, observation, image):
            decision = await super().__call__(observation, image)
            print("Synthetic probe:", decision, flush=True)
            return decision

    run = DesktopRun(ctrl, req, lambda *_: None, ProbePlanner(req))
    reply = asyncio.run(run.run(intent(req)))
    assert run.status == "completed", reply
    assert not ctrl._session("probe").authorized_hwnd and not ctrl.screenshots.latest("probe")
    assert not ctrl.adapter.click_calls and run.model_called


@pytest.mark.skipif(not os.getenv("CCODE_VISION_MODEL"), reason="explicit live model selection required")
def test_real_model_two_cards(tmp_path):
    from ccode import codex_provider
    desktop = Cards()
    if os.getenv("CCODE_VISION_REPEATED_DIGITS") == "1":
        desktop.codes[202] = "311112"
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=desktop)
    ctrl.authorize_window("cards", hwnd=101, capture_initial_preview=False)
    request = ChatRequest(conversation_id="cards", sandbox_mode="computer_use", stream=True,
        provider=os.getenv("CCODE_VISION_PROVIDER", "codex"), model=os.environ["CCODE_VISION_MODEL"],
        ollama_url=os.getenv("CCODE_VISION_URL", "http://127.0.0.1:11434"), api_key="local-test-only",
        reasoning_effort="low", computer_images=True,
        message="@computer Click the blue tile in Atlas. After seeing its receipt switch to Beacon "
                "and click its blue tile. When Beacon shows a receipt return only its six digits as summary.")
    approvals = []

    def report(phase, _):
        print(phase, flush=True)
        if phase == "approval":
            card, = ctrl.approvals.pending_for("cards")
            assert card["action"] in {"observe", "visual_click", "switch_window"}
            approvals.append(card["action"])
            ctrl.resolve_approval(card["token"], "allow_once")

    async def scenario():
        class LivePlanner(DesktopPlanner):
            async def __call__(self, observation, image):
                try:
                    decision = await super().__call__(observation, image)
                    print("decision", decision.action, flush=True)
                    return decision
                except Exception as exc:
                    print(type(exc).__name__, getattr(exc, "status_code", None),
                          str(getattr(exc, "detail", ""))[:180], flush=True)
                    raise
        planner = LivePlanner(request)
        run = DesktopRun(ctrl, request, report, planner)
        try:
            reply = await run.run(intent(request))
            assert reply == desktop.codes[202], reply
            assert desktop.done == {101, 202} and len(desktop.click_calls) == 2
            assert approvals == ["observe", "visual_click", "switch_window", "observe", "visual_click"]
            assert run.status == "completed" and len(run.completed) == 3
        finally:
            ctrl.stop("cards")
            await codex_provider.clear_prepared()

    asyncio.run(scenario())
