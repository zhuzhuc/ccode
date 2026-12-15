import asyncio

import pytest
from pydantic import ValidationError

from ccode.computer_use import ComputerUseController
from ccode.computer_use.agent_loop import DesktopRun, intent
from ccode.computer_use.planner import DECISION
from ccode.computer_use.visual import locate
from test_computer_agent_loop import CID, drive, request
from test_computer_vision_live import Cards

CLICK = {"action": "visual_click", "x": 265, "y": 525, "label": "blue tile"}
SWITCH = {"action": "switch_window", "app": "Beacon"}
DONE = {"action": "done", "summary": "receipt"}
GOAL = "点击蓝色，切换到 Beacon 再点击蓝色"


@pytest.fixture
def cards(tmp_path):
    adapter = Cards()
    adapter.left = {101: True, 202: True}
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    ctrl.authorize_window(CID, hwnd=101, capture_initial_preview=False)
    return ctrl


def test_two_window_approval_scope_and_evidence(cards):
    approvals = []

    def report(phase):
        if phase == "approval":
            card, = cards.approvals.pending_for(CID)
            approvals.append((card["scope"], card["action"]))
            marker = card["visual_target"]
            if card["action"] == "visual_click":
                assert marker["x"] == 265 and marker["shot_id"] == cards.screenshots.latest(CID).shot_id

    reply, seen = drive(cards, request(GOAL, computer_images=True), [CLICK, SWITCH, CLICK, DONE], on_step=report)
    assert reply == "receipt" and cards.adapter.done == {101, 202}
    assert approvals == [("Atlas#101", "observe"), ("Atlas#101", "visual_click"),
                         ("Beacon#202", "switch_window"), ("Beacon#202", "observe"),
                         ("Beacon#202", "visual_click")]
    assert [state["current_app"] for state, _ in seen] == ["Atlas", "Atlas", "Beacon", "Beacon"]
    assert not seen[0][1].exists()
    assert [step["action"] for step in cards.timeline(CID)] == ["visual_click", "switch_app", "visual_click"]


@pytest.mark.parametrize("scale", [1, 1.25, 1.5, 2])
def test_negative_monitor_and_scaling(cards, scale):
    win = cards.adapter.windows[0]
    win.x, win.y = -1590, -180
    win.width, win.height = 640 / scale, 400 / scale
    run = DesktopRun(cards, request(), lambda *_: None)
    frame = run.capture()
    target = locate(win, frame, DECISION.validate_python(CLICK))
    assert target.screen_x == round(-1590 + 169.6 / scale)
    assert target.screen_y == round(-180 + 210 / scale)
    frame.masks = ((160, 205, 30, 20),)
    with pytest.raises(ValueError, match="隐私"):
        locate(win, frame, DECISION.validate_python(CLICK))
    frame.masks = ()
    win.width += 100
    with pytest.raises(ValueError, match="比例"):
        locate(win, frame, DECISION.validate_python(CLICK))


@pytest.mark.parametrize("failure", ["occlusion", "redraw", "move", "no_change", "stop"])
def test_visual_races_and_verification(cards, failure):
    adapter = cards.adapter

    def change(phase):
        if phase != "execute":
            return
        if failure == "occlusion":
            adapter.point_in_window = lambda *_: False
        elif failure == "redraw":
            adapter.left[101] = False
        elif failure == "move":
            adapter.windows[0].x += 10
        elif failure == "stop":
            cards.stop(CID)
        else:
            adapter.click = lambda x, y: adapter.click_calls.append((x, y)) or True

    reply, seen = drive(cards, request(GOAL, computer_images=True), [CLICK, DONE], on_step=change)
    assert reply != "receipt" and len(seen) == 1
    assert len(adapter.click_calls) == int(failure == "no_change")
    assert not cards.approvals.pending_for(CID)


def test_require_explicit_goal_and_images(cards):
    reply, _ = drive(cards, request("点击蓝色", computer_images=True), [SWITCH])
    assert "跨窗口" in reply and cards._session(CID).authorized_hwnd == 101
    reply, _ = drive(cards, request(GOAL), [CLICK])
    assert "截图" in reply and not cards.adapter.click_calls
    for x in (0, 1000, -1, 0.1, "123", True):
        with pytest.raises(ValidationError):
            DECISION.validate_python(dict(CLICK, x=x))


@pytest.mark.parametrize("deny", ["switch_window", "second_observe"])
def test_switch_denied_or_destination_not_shared(cards, deny):
    req = request(GOAL, computer_images=True)
    seen = []

    async def plan(state, image):
        seen.append(state["current_app"])
        return DECISION.validate_python(SWITCH)

    def report(phase, _):
        if phase == "approval":
            card, = cards.approvals.pending_for(CID)
            blocked = card["action"] == deny or (card["scope"] == "Beacon#202" and card["action"] == "observe")
            cards.resolve_approval(card["token"], "deny" if blocked else "allow_once")

    run = DesktopRun(cards, req, report, plan)
    asyncio.run(run.run(intent(req)))
    assert run.status == "cancelled" and seen == ["Atlas"]
    assert cards._session(CID).authorized_hwnd == (101 if deny == "switch_window" else 202)
    assert not cards.adapter.click_calls


def test_ambiguous_app_requires_manual_selection(cards):
    cards.adapter.windows[1].app = "chrome.exe"
    cards.adapter.windows[1].title = "Document"
    seen = []

    def select(phase):
        seen.append(phase)
        if phase == "authorize":
            cards.authorize_window(CID, hwnd=202, capture_initial_preview=False)

    req = request("切换到浏览器窗口并查看内容", computer_images=True)
    reply, _ = drive(cards, req, [{"action":"switch_window", "app":"浏览器"}, DONE], on_step=select)
    assert reply == "receipt" and "authorize" in seen and seen.count("approval") == 2
    assert cards.adapter.windows[1].active and not cards.adapter.click_calls


def test_recycled_window_handle_cannot_inherit_approval(cards):
    def replace(phase):
        if phase == "approval":
            card, = cards.approvals.pending_for(CID)
            if card["action"] == "switch_window":
                cards.adapter.windows[1].pid += 1
    reply, _ = drive(cards, request(GOAL, computer_images=True), [SWITCH], on_step=replace)
    assert "身份" in reply and cards._session(CID).authorized_hwnd == 101
    assert not cards.adapter.click_calls


def test_stream_visual_marker_and_scope_change(cards, monkeypatch):
    import uuid
    import httpx
    from ccode import web
    from ccode.computer_use.planner import DesktopPlanner

    cid = "visual-stream-" + uuid.uuid4().hex
    cards.authorize_window(cid, hwnd=101, capture_initial_preview=False)
    monkeypatch.setattr(web, "computer_use", cards)
    plan = iter([CLICK, SWITCH, CLICK, DONE])

    async def predict(self, state, image):
        assert image and image.is_file()
        return DECISION.validate_python(next(plan))

    monkeypatch.setattr(DesktopPlanner, "__call__", predict)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="http://test") as client:
            body = request(GOAL, computer_images=True).model_dump()
            body["conversation_id"] = cid
            task = asyncio.create_task(client.post("/api/chat/stream", json=body))
            approvals = []
            for _ in range(250):
                if task.done():
                    break
                state = (await client.get("/api/computer/status", params={"conversation_id": cid})).json()
                for card in state["pending_approvals"]:
                    approvals.append(card["action"])
                    if card["action"] == "visual_click":
                        marker = card["visual_target"]
                        assert marker["shot_id"] == state["latest_preview"]["shot_id"]
                        png = await client.get(state["latest_preview"]["url"])
                        assert png.status_code == 200 and png.content.startswith(b"\x89PNG")
                    approved = await client.post("/api/computer/approval",
                        json={"token":card["token"], "decision":"allow_once"})
                    approved.raise_for_status()
                await asyncio.sleep(.025)
            response = await asyncio.wait_for(task, 2)
            assert response.status_code == 200 and "receipt" in response.text
            assert "data:image" not in response.text and "_computer_screenshots" not in response.text
            assert approvals == ["observe", "visual_click", "switch_window", "observe", "visual_click"]
            assert cards.adapter.done == {101, 202}
    asyncio.run(scenario())
