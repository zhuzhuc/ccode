"""MC-12 (natural-language multi-window parallel orchestration) & MC-15 (cluster security boundaries)."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from ccode.computer_use import ComputerUseController
from ccode.computer_use.adapter import WindowInfo
from ccode.computer_use.cluster_orchestrator import (
    detect_parallel_desktop_tasks,
    run_parallel_cluster_task,
)
from ccode.computer_use.planner import Click, Finish
from ccode.computer_use.worker_pool import ComputerWorkerPool
from test_computer_use_v013 import FakeDesktopAdapter
from test_worker_pool_and_board import _DualWindowAdapter


def test_mc12_detects_parallel_chinese_and_english_multi_window_prompts():
    wins = [
        WindowInfo(hwnd=101, pid=1001, app="Google Chrome", title="Q4 Market", width=900, height=600, active=True),
        WindowInfo(hwnd=202, pid=1002, app="TextEdit", title="Weekly Summary", width=700, height=500, active=False),
    ]
    zh = detect_parallel_desktop_tasks("同时在 Chrome 搜索季度报表，在 TextEdit 记录摘要", wins)
    assert len(zh) == 2
    assert {t["hwnd"] for t in zh} == {101, 202}

    en = detect_parallel_desktop_tasks("In parallel, open Chrome to check docs and open Calculator to compute totals", wins)
    assert len(en) == 2
    assert {t["app"].lower() for t in en} == {"google chrome", "calculator"}


@pytest.mark.parametrize(
    "prompt",
    [
        "打开 Chrome 截个图我看看",
        "复制公开文本「摘录」，切换到 TextEdit 窗口输入草稿",
        "同时修改 src/ccode/web.py 和 tests/test_web.py",
        "解释一下 Chrome 和 Safari 的渲染区别",
    ],
)
def test_mc12_rejects_single_window_sequential_and_coding_prompts(prompt):
    wins = [
        WindowInfo(hwnd=101, pid=1001, app="Google Chrome", title="Tab", width=900, height=600, active=True),
        WindowInfo(hwnd=202, pid=1002, app="TextEdit", title="Draft", width=700, height=500, active=False),
    ]
    assert detect_parallel_desktop_tasks(prompt, wins) == []


def test_mc12_run_parallel_cluster_task_completes_and_aggregates(tmp_path):
    adapter = _DualWindowAdapter()
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    pool = ComputerWorkerPool(ctrl)

    def _make_done_planner(_req, wid):
        step = 0

        async def _plan(_obs, _img):
            nonlocal step
            step += 1
            await asyncio.sleep(0.02)
            if step == 1:
                return Click(action="click", target=1)
            return Finish(action="done", summary=f"完成 {wid}")

        return _plan

    events: list[tuple[str, str]] = []

    async def _run():
        tasks = [
            {"app": "Notepad", "hwnd": 101, "goal": "在 Notepad 中点击检查文档 A", "label": "Cursor #1"},
            {"app": "Calculator", "hwnd": 202, "goal": "在 Calculator 中点击核对数据 B", "label": "Cursor #2"},
        ]
        return await run_parallel_cluster_task(
            pool,
            tasks,
            planner_factory=_make_done_planner,
            on_event=lambda ph, sm, _ex: events.append((ph, sm)),
            wait=True,
        )

    res = asyncio.run(_run())
    assert res["ok"] is True and res["completed"] == 2 and res["failed"] == 0
    assert "多鼠标集群并行任务汇总" in res["summary"]
    assert any(ph == "cluster_spawn" for ph, _ in events)
    assert any(ph == "cluster_done" for ph, _ in events)


def test_mc15_approval_token_cannot_cross_workers_and_screenshots_isolated(tmp_path):
    """MC-15: Approval cards & privacy screenshots are strictly isolated per worker conversation & hwnd."""
    adapter = FakeDesktopAdapter()
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)

    cid_a = "cuw-worker-a"
    cid_b = "cuw-worker-b"
    ctrl.authorize_window(cid_a, hwnd=101, capture_initial_preview=True)
    ctrl.authorize_window(cid_b, hwnd=202, capture_initial_preview=True)

    # Worker A requests approval on hwnd 101
    req_a = ctrl.execute_action(cid_a, action="click", params={"control_id": "btn-save"})
    assert req_a["approval_required"] is True
    tok_a = req_a["approval_card"]["token"]
    ctrl.resolve_approval(tok_a, "allow_once")

    # Attempting to use Worker A's approved token inside Worker B MUST be blocked!
    adapter.focus_window(202)
    res_b = ctrl.execute_action(cid_b, action="click", params={"control_id": "btn-calc"}, approval_token=tok_a)
    assert res_b["ok"] is False and res_b.get("blocked") is True
    assert adapter.click_calls == []

    # Stopping Worker A wipes ONLY Worker A's screenshots; Worker B keeps its screenshot intact
    assert ctrl.screenshots.count(cid_a) == 1
    assert ctrl.screenshots.count(cid_b) == 1
    ctrl.stop(cid_a)
    assert ctrl.screenshots.count(cid_a) == 0
    assert ctrl.screenshots.count(cid_b) == 1


def test_mc15_single_worker_takeover_isolation_and_global_estop_zero_residual(tmp_path):
    """MC-15: Pausing Worker A doesn't break Worker B; Global E-stop halts all & leaves zero residual."""
    adapter = _DualWindowAdapter()
    ctrl = ComputerUseController(base_dir=tmp_path, adapter=adapter)
    pool = ComputerWorkerPool(ctrl)

    async def _run():
        gate_a = asyncio.Event()

        def _make_planner(hold: bool):
            def _factory(_req, wid):
                step = 0

                async def _plan(_obs, _img):
                    nonlocal step
                    step += 1
                    if hold:
                        await gate_a.wait()
                    await asyncio.sleep(0.02)
                    if step == 1:
                        return Click(action="click", target=1)
                    return Finish(action="done", summary=f"{wid} ok")

                return _plan
            return _factory

        w_a = pool.spawn(goal="在 Notepad 中点击任务 A", hwnd=101, planner_factory=_make_planner(hold=True))
        w_b = pool.spawn(goal="在 Calculator 中点击任务 B", hwnd=202, planner_factory=_make_planner(hold=False))

        # Takeover Worker A immediately; Worker B must still finish cleanly
        pool.control(w_a.worker_id, "takeover")
        await asyncio.wait_for(w_b.task, timeout=4)
        assert w_b.status == "completed"
        assert w_a.status == "takeover"

        # Duplicate hwnd=101 while w_a is still in takeover MUST be rejected
        with pytest.raises(ValueError, match="控制中"):
            pool.spawn(goal="在 Notepad 中点击冲突任务", hwnd=101, planner_factory=_make_planner(hold=True))

        # Spawn w_c on the now-free hwnd=202, add pending approval, then trigger Global E-Stop
        w_c = pool.spawn(goal="在 Calculator 中点击任务 C", hwnd=202, planner_factory=_make_planner(hold=True))
        ctrl.approvals.create_card(
            conversation_id=w_c.conversation_id,
            action="click",
            scope="Calculator#202",
            purpose="pending before estop",
            data_destination="local",
        )
        estop = pool.emergency_stop_all(reason="MC-15 急停验证")
        assert estop["emergency_stopped"] is True
        assert estop["cancelled_approvals"] >= 1
        assert ctrl.screenshots.count() == 0
        assert ctrl.approvals.pending_for(w_c.conversation_id) == []

        # No new worker may spawn while emergency stop is active
        with pytest.raises(PermissionError):
            pool.spawn(goal="被急停拦截", hwnd=202)

    asyncio.run(_run())
