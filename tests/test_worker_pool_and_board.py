"""Tests for Phase 2 Multi-Cursor Worker Pool, Per-Window Lock Table, CursorLease,
and Unified Live Agent & Cluster Board REST API."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ccode.computer_use import ComputerUseController, WindowInfo
from ccode.computer_use.adapter import UIControl
from ccode.computer_use.planner import Click, Finish
from ccode.computer_use.worker_pool import ComputerWorkerPool, get_cursor_lease, get_window_locks
from ccode.key_pool import reset_key_pool_router


class _DualWindowAdapter:
    """Fake desktop adapter hosting two independent windows (hwnd=101 and hwnd=202)."""

    def __init__(self) -> None:
        self.wins = {
            101: WindowInfo(101, 1001, "Notepad", "Doc-A.txt", 10, 10, 600, 480, True),
            202: WindowInfo(202, 1002, "Calculator", "Calc-B", 640, 10, 420, 520, True),
        }
        self.clicks: list[tuple[int, float, float]] = []
        self.clicked_hwnds: set[int] = set()

    def system_permissions(self):
        return {"accessibility": True, "screen_recording": True, "all_granted": True}

    def platform_capabilities(self):
        return {"platform": "test"}

    def list_displays(self):
        return [SimpleNamespace(display_id="d1", name="Primary", x=0, y=0, width=1920, height=1080, scale=1.0, is_primary=True)]

    def list_windows(self):
        return list(self.wins.values())

    def window_present(self, hwnd, pid):
        w = self.wins.get(hwnd)
        return bool(w and w.pid == pid)

    def focus_window(self, hwnd):
        if hwnd in self.wins:
            self.wins[hwnd].active = True
            return True
        return False

    def inspect_controls(self, hwnd):
        w = self.wins[hwnd]
        clicked = hwnd in self.clicked_hwnds
        return [
            UIControl(f"btn-{hwnd}", "Button", f"Run-{hwnd}", value="clicked" if clicked else "",
                      x=w.x + 40, y=w.y + 60, width=120, height=36,
                      focused=clicked, enabled=True, visible=True)
        ]

    def click(self, x, y, *, button="left", double=False):
        target_hwnd = 101 if x < 620 else 202
        self.clicks.append((target_hwnd, x, y))
        self.clicked_hwnds.add(target_hwnd)
        return True

    def capture_window_image(self, hwnd, out_path):
        import fitz
        doc = fitz.open()
        page = doc.new_page(width=400, height=260)
        page.get_pixmap(dpi=72).save(str(out_path))
        doc.close()
        return True


def test_parallel_worker_rechecks_parent_authority(tmp_path):
    from ccode.computer_use.agent_loop import DesktopRun, Halt
    from test_computer_agent_loop import request

    ctrl = ComputerUseController(base_dir=tmp_path, adapter=_DualWindowAdapter())
    modes = {"parent": "computer_use"}
    ctrl.sandbox = SimpleNamespace(is_fail_closed=False, get_mode=modes.get)
    run = DesktopRun(ctrl, request("在计算器窗口点击按钮"), lambda *args: None,
                     parallel_worker=True, parent_cid="parent")
    run.check(authorizing=True)
    modes["parent"] = "read_only"
    with pytest.raises(Halt):
        run.check(authorizing=True)
    modes["parent"] = "computer_use"
    ctrl.pause("parent")
    with pytest.raises(Halt):
        run.check(authorizing=True)


@pytest.mark.parametrize("reject", [False, True])
def test_native_worker_clicks_overlap_without_physical_fallback(tmp_path, reject):
    import threading

    adapter = _DualWindowAdapter()
    for win in adapter.wins.values():
        win.active = False
    gate = threading.Barrier(2, timeout=4)
    invoked = set()

    def invoke(win, control):
        gate.wait()
        invoked.add(win.hwnd)
        if reject:
            return False
        adapter.clicked_hwnds.add(win.hwnd)
        return True

    adapter.background_button = lambda win, c: c.control_id == f"btn-{win.hwnd}"
    adapter.invoke_control = invoke

    async def run():
        pool = ComputerWorkerPool(ComputerUseController(base_dir=tmp_path, adapter=adapter))

        async def plan(obs, img):
            return Click(action="click", target=1)

        workers = [pool.spawn(goal=f"在 {w.app} 窗口只点击一次按钮", hwnd=w.hwnd,
                              planner_factory=lambda req, wid: plan) for w in adapter.wins.values()]
        await asyncio.gather(*(w.task for w in workers))
        assert all(w.status == ("failed" if reject else "completed") for w in workers)

    asyncio.run(run())
    assert invoked == {101, 202}
    assert not adapter.clicks
    assert not any(w.active for w in adapter.wins.values())


def test_parallel_workers_overlap_planning_on_distinct_windows_and_guard_duplicate_hwnd(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("ccode.key_pool._dpapi_protect", lambda _: None)
    monkeypatch.setattr("ccode.key_pool._keychain_set", lambda _k, _v: False)
    reset_key_pool_router(store_path=tmp_path / "kp.json", autoload=True).update_config({"max_parallel_workers": 2})

    async def _run():
        adapter = _DualWindowAdapter()
        ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
        pool = ComputerWorkerPool(ctrl)

        # Barrier proves BOTH workers enter LLM planning concurrently (would deadlock under a single global lock!)
        both_in_plan = asyncio.Event()
        entered = 0

        def make_planner(req, wid):
            step = 0

            async def _plan(obs, img):
                nonlocal entered, step
                step += 1
                if step == 1:
                    entered += 1
                    if entered >= 2:
                        both_in_plan.set()
                    await asyncio.wait_for(both_in_plan.wait(), timeout=3.0)
                    return Click(action="click", target=1)
                return Finish(action="done", summary=f"{wid} 完成点击")

            return _plan

        w1 = pool.spawn(goal="在 Notepad 里点击按钮", hwnd=101, label="Cursor #1", planner_factory=make_planner)
        w2 = pool.spawn(goal="在 Calculator 里点击按钮", hwnd=202, label="Cursor #2", planner_factory=make_planner)

        # Distinct colors & IDs
        assert w1.worker_id != w2.worker_id
        assert w1.color != w2.color

        # 3rd worker hits max_parallel_workers=2 cap
        with pytest.raises(ValueError, match="并行鼠标上限"):
            pool.spawn(goal="第三路", hwnd=303)

        # Raise cap -> duplicate active hwnd=101 must still be rejected
        reset_key_pool_router(store_path=tmp_path / "kp.json", autoload=True).update_config({"max_parallel_workers": 4})
        with pytest.raises(ValueError, match="控制中"):
            pool.spawn(goal="冲突窗口", hwnd=101)

        await asyncio.gather(w1._task, w2._task)
        assert both_in_plan.is_set()
        assert w1.status == "completed"
        assert w2.status == "completed"
        assert len(w1.steps) >= 3
        assert len(w2.steps) >= 3
        assert get_cursor_lease().stats()["leases_granted"] >= 2
        assert get_window_locks().active_count() == 0

        snap = pool.board_snapshot()
        assert snap["summary"]["total_workers"] == 2
        assert snap["summary"]["active_workers"] == 0
        assert all(w["step_count"] >= 3 for w in snap["workers"])

    try:
        asyncio.run(_run())
    finally:
        reset_key_pool_router(autoload=False)


def test_worker_control_and_emergency_stop_all(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("ccode.key_pool._dpapi_protect", lambda _: None)
    monkeypatch.setattr("ccode.key_pool._keychain_set", lambda _k, _v: False)
    reset_key_pool_router(store_path=tmp_path / "kp2.json", autoload=True)

    async def _run():
        adapter = _DualWindowAdapter()
        ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
        pool = ComputerWorkerPool(ctrl)
        started = asyncio.Event()

        def slow_planner(req, wid):
            async def _plan(obs, img):
                started.set()
                await asyncio.sleep(5)
                return Finish(action="done", summary="never")
            return _plan

        w1 = pool.spawn(goal="在 Notepad 里等待", hwnd=101, planner_factory=slow_planner)
        await asyncio.wait_for(started.wait(), timeout=3.0)

        paused = pool.control(w1.worker_id, "pause")
        assert paused["status"] == "paused"
        resumed = pool.control(w1.worker_id, "resume")
        assert resumed["status"] == "running"
        taken = pool.control(w1.worker_id, "takeover")
        assert taken["status"] == "takeover"

        estop = pool.emergency_stop_all(reason="测试急停")
        assert estop["emergency_stopped"] is True
        await asyncio.gather(w1._task, return_exceptions=True)
        assert w1.status == "stopped"
        assert ctrl.is_emergency_stopped() is True

        # Spawning while emergency stopped is blocked
        with pytest.raises(PermissionError, match="紧急停止"):
            pool.spawn(goal="被拦截", hwnd=202)
        ctrl.reset_emergency_stop()

    try:
        asyncio.run(_run())
    finally:
        reset_key_pool_router(autoload=False)


def test_agent_board_rest_api_merges_workers_subagents_and_key_pool(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("ccode.key_pool._dpapi_protect", lambda _: None)
    monkeypatch.setattr("ccode.key_pool._keychain_set", lambda _k, _v: False)
    router = reset_key_pool_router(store_path=tmp_path / "kp_api.json", autoload=True)
    router.upsert_key(provider="openai", api_key="sk-board-secret-55443322", label="OA-Fast", role="fast")

    try:
        from ccode.web import app

        client = TestClient(app)
        resp = client.get("/api/agent-board")
        assert resp.status_code == 200
        data = resp.json()
        assert "workers" in data and "subagents" in data and "key_pool" in data and "summary" in data
        assert data["summary"]["healthy_keys"] == 1
        assert "55443322" not in resp.text  # Never leak raw key

        # Validation on empty goal & unknown worker id
        assert client.post("/api/computer/workers/spawn", json={"goal": ""}).status_code == 400
        assert client.get("/api/computer/workers/nonexistent").status_code == 404
        assert client.post("/api/computer/workers/nonexistent/control", json={"action": "stop"}).status_code == 404
    finally:
        reset_key_pool_router(autoload=False)
