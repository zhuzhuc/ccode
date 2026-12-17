"""Orchestration regressions: no provider credentials or external network needed."""
import asyncio
import time
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from ccode.api_models import ChatRequest
from ccode.project_files import project_root, write_project_file
from ccode.subagents import SubagentManager
from ccode.subagents.control import checkpoint
from ccode.subagents.planning import Budget, TaskSpec, decompose, route_models


def task(key, deps=(), kind="research", **fields):
    return TaskSpec(key=key, role=kind, prompt="inspect " + key, acceptance="cite findings",
                    depends_on=list(deps), **fields)


def submit(m, specs, **kwargs):
    return m.submit(specs, cid="A", request=ChatRequest(message="owner", model="base"),
                    mode="workspace", **kwargs)


async def finish(m):
    for item in m.list_for("A"):
        rec = await m.wait_for(item["subagent_id"], timeout=2)
        assert rec._done_event.is_set(), rec.status


def test_preview_is_local_and_routes_only_listed_models():
    goal = "调研前端；调研后端；然后修复布局，最后复核"
    specs = decompose(goal)
    assert [t.role for t in specs] == ["research", "research", "coder", "reviewer"]
    assert specs[2].depends_on == [specs[0].key, specs[1].key]
    assert all(t.acceptance for t in specs)
    assert {t.role for t in decompose(goal, read_only=True)} == {"research", "reviewer"}
    models = route_models(["ui-coder", "tiny-mini", "pro"], "base")
    assert models == dict(research="tiny-mini", coder="ui-coder", reviewer="pro", browser="base")


def test_atomic_plan_validation():
    m = SubagentManager()
    for specs in [[task("a"), task("a")], [task("a", ["b"])],
                  [task("a", ["b"]), task("b", ["a"])]]:
        with pytest.raises(ValueError):
            submit(m, specs)
    with pytest.raises(PermissionError):
        m.submit([task("a"), task("b", kind="coder")], cid="A", mode="read_only", request=None)
    with pytest.raises(ValueError):
        task("f", kind="coder", writes=["../outside"])
    assert not m.list_for("A")


def test_queue_fifo_and_conversation_independence():
    async def scenario():
        entered, gate = [], asyncio.Event()

        async def runner(r, *_):
            entered.append(r.prompt)
            await gate.wait()
            return "ok"

        m = SubagentManager(runner_cb=runner)
        rows = [await m.spawn(parent_conversation_id="A", subagent_type="research",
                              prompt=str(i)) for i in range(6)]
        await m.spawn(parent_conversation_id="B", subagent_type="research", prompt="other")
        await asyncio.sleep(0)
        assert entered == ["0", "1", "2", "other"]
        m.control_task(rows[3].subagent_id, "pause")
        await m.kill(rows[0].subagent_id)
        await asyncio.sleep(0)
        assert entered[-1] == "4"
        gate.set()
        m.control_task(rows[3].subagent_id, "resume")
        await finish(m)
        assert rows[0].status == "cancelled"
        assert all(r.status == "completed" for r in rows[1:])
        assert Counter(entered)["3"] == 1

    asyncio.run(scenario())


def test_retry_failure_only_and_propagate_in_reverse_graph():
    async def scenario():
        counts = Counter()

        async def runner(r, prompt, req):
            key = r.spec.key
            counts[key] += 1
            if key == "b" and counts[key] == 1:
                return {"response": "missing proof", "usage": {"total_tokens": 2}}
            if key == "c":
                assert "verified b" in prompt
                assert req.model == "review-model"
            return {"response": "Evidence: verified " + key, "usage": {"total_tokens": 3}}

        m = SubagentManager(runner_cb=runner)
        submit(m, [task("c", ["b"], "reviewer"), task("b", ["a"], required=["verified"]),
                   task("a")], models={"reviewer": "review-model"})
        await finish(m)
        rows = {r["task"]: r for r in m.list_for("A")}
        assert rows["b"]["status"] == "failed" and rows["c"]["status"] == "blocked"
        assert "verified" in rows["b"]["missing"]
        assert len(m.reports("A")[0]["outstanding"]) == 2
        with pytest.raises(ValueError):
            m.control_task(rows["a"]["subagent_id"], "retry")
        b = m.control_task(rows["b"]["subagent_id"], "retry")
        await finish(m)
        assert counts == {"a": 1, "b": 2, "c": 1}
        assert b.tokens == 5 and not m.reports("A")[0]["outstanding"]
        assert len(m.reports("A")[0]["results"]) == 3

    asyncio.run(scenario())


def test_pause_safe_point_does_not_repeat_and_releases_slot():
    async def scenario():
        gate, entered, progressed = asyncio.Event(), asyncio.Event(), asyncio.Event()
        actions = []

        async def runner(r, *_):
            if r.prompt == "a":
                actions.append("before")
                entered.set()
                await gate.wait()
                await checkpoint({"total_tokens": 4})
                actions.append("after")
            elif r.prompt == "d":
                progressed.set()
            else:
                await progressed.wait()
            return {"response": "done", "usage": {"total_tokens": 5}}

        m = SubagentManager(runner_cb=runner)
        rows = [await m.spawn(parent_conversation_id="A", subagent_type="research",
                              prompt=c) for c in "abcd"]
        await entered.wait()
        a = rows[0]
        m.control_task(a.subagent_id, "pause")
        gate.set()
        await asyncio.wait_for(progressed.wait(), 1)
        assert a.status == "paused" and actions == ["before"]
        elapsed = a.duration_ms
        await asyncio.sleep(.02)
        assert a.duration_ms == elapsed
        m.control_task(a.subagent_id, "resume")
        await finish(m)
        assert a.tokens == 5 and actions == ["before", "after"]

    asyncio.run(scenario())


def test_time_cost_and_token_guards_fail_closed():
    async def scenario():
        async def runner(r, *_):
            if r.prompt == "timeout":
                await asyncio.sleep(2)
            if r.prompt == "unknown":
                return "no usage"
            return {"response": "done", "usage": {"prompt_tokens": 8, "completion_tokens": 2}}

        m = SubagentManager(runner_cb=runner)
        cases = {"timeout": Budget(seconds=.02), "unknown": Budget(tokens=3),
                 "overspent": Budget(usd=.000009, usd_per_million=1),
                 "too many": Budget(tokens=9), "valid": Budget(tokens=10)}
        rows = {name: await m.spawn(parent_conversation_id="A", subagent_type="research",
                                    prompt=name, budget=budget) for name, budget in cases.items()}
        await finish(m)
        assert rows["valid"].status == "completed"
        assert rows["unknown"].tokens is None
        assert rows["overspent"].to_dict()["usage"]["estimated_usd"] == pytest.approx(.00001)
        assert all(r.status == "failed" for k, r in rows.items() if k != "valid")
        assert "时间" in rows["timeout"].error
        with pytest.raises(ValueError):
            m.control_task(rows["timeout"].subagent_id, "retry")

    asyncio.run(scenario())


def test_declared_and_actual_write_conflicts(tmp_path):
    async def scenario(declared):
        async def runner(r, *_):
            token = project_root.set(r.workspace_root)
            try:
                write_project_file("file.txt", r.spec.key)
                return "Evidence: wrote file.txt"
            finally:
                project_root.reset(token)

        m = SubagentManager(runner_cb=runner)
        root = tmp_path / str(declared)
        root.mkdir()
        submit(m, [task(k, kind="coder", writes=["file.txt"] if declared else []) for k in "ab"], root=str(root))
        await finish(m)
        rows = {r["task"]: r for r in m.list_for("A")}
        assert rows["a"]["status"] == "completed"
        assert rows["b"]["conflicts"] == ["file.txt"]
        assert (root / "file.txt").read_text() == "a"

    asyncio.run(scenario(True))
    asyncio.run(scenario(False))


def test_isolation_failure_does_not_run_on_source(tmp_path):
    class Broken:
        def create(self, source):
            raise ValueError("dirty")

    async def scenario():
        m = SubagentManager(workspaces=Broken(), runner_cb=lambda *_: pytest.fail("unexpected fallback"))
        rec = await m.spawn(parent_conversation_id="A", subagent_type="coder", prompt="edit",
                            parent_folder_path=str(tmp_path), workspace="worktree", wait=True)
        assert rec.status == "failed" and "dirty" in rec.error
    asyncio.run(scenario())


def test_plan_api_and_scoped_controls(monkeypatch):
    from ccode import web

    async def runner(r, *_):
        return {"response": "Evidence: <ok>", "usage": {"total_tokens": 5}}

    monkeypatch.setattr(web, "subagents", SubagentManager(runner_cb=runner))
    with TestClient(web.app) as client:
        body = {"conversation_id": "A", "prompt": "分析文件结构", "model": "fallback",
                "api_key": "do-not-echo", "candidates": ["fast-mini", "review-pro"]}
        preview = client.post("/api/subagents/preview", json=body).json()
        assert preview["tasks"] and not web.subagents.list_for("A")
        assert "do-not-echo" not in str(preview)
        response = client.post("/api/subagents/plans", json={**body, **preview})
        assert response.status_code == 200
        for _ in range(50):
            data = client.get("/api/subagents?conversation_id=A").json()
            if data["plans"][0]["finished"]:
                break
            time.sleep(.01)
        assert data["plans"][0]["finished"] and not data["plans"][0]["outstanding"]
        assert "do-not-echo" not in str(data)
        sid = data["subagents"][0]["subagent_id"]
        url = f"/api/subagents/{sid}/control?action=retry&conversation_id="
        assert client.post(url + "B").status_code == 404
        assert client.post(url + "A").status_code == 409
        assert client.get("/api/subagents?conversation_id=B").json()["plans"] == []


def test_queue_keeps_original_profile_and_omissions_are_not_success():
    from ccode.account_profile import profile
    from ccode.llm import OllamaProvider

    async def scenario():
        slots = {}

        async def runner(r, *_):
            slots[r.spec.key] = profile.get()
            client = OllamaProvider(model="unit", base_url="http://localhost")
            assert client._effective_output_budget("tool") == 11
            await checkpoint({"total_tokens": 6})
            assert client._effective_output_budget("tool") == 5
            return {"response": "Evidence: notes\nMissing: invoice", "usage": {"total_tokens": 8}}

        m = SubagentManager(runner_cb=runner)
        token = profile.set("2")
        try:
            submit(m, [task("a"), task("b"), task("c")], budget=Budget(tokens=11))
        finally:
            profile.reset(token)
        submit(m, [task("d")], budget=Budget(tokens=11))
        await finish(m)
        assert slots == {"a": "2", "b": "2", "c": "2", "d": "1"}
        for row in m.list_for("A"):
            assert row["status"] == "failed" and row["missing"] == ["invoice"], row["error"]
            assert row["usage"]["tokens"] == 8

    asyncio.run(scenario())


def test_explicit_sequence_and_scoped_revocation():
    from types import SimpleNamespace
    plan = decompose("调研代码，然后分析调用关系")
    assert plan[0].key in plan[1].depends_on

    async def scenario():
        current = ["workspace"]

        async def runner(r, *_):
            current[0] = "read_only"
            await checkpoint(before_action=True)
            pytest.fail("revoked task reached action")

        m = SubagentManager(sandbox=SimpleNamespace(get_mode=lambda cid: current[0]), runner_cb=runner)
        r = await m.spawn(parent_conversation_id="A", subagent_type="coder", prompt="edit", wait=True)
        assert r.status == "failed" and "只读" in r.error

    asyncio.run(scenario())
