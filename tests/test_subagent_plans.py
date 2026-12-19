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


@pytest.mark.parametrize("reply", [
    "Evidence: 未验证", "Evidence: not tested", "验收证据：**尚未执行**。",
    "Evidence: README.md\nEvidence: tests not yet run", "Evidence: N/A.",
    "验收证据：未进行测试，缺少工具", "Evidence: unverified",
])
def test_negative_evidence_blocks_dependents(reply):
    async def scenario():
        called = []

        async def runner(record, *_):
            called.append(record.spec.key)
            return reply

        manager = SubagentManager(runner_cb=runner)
        submit(manager, [task("check"), task("dependent", ["check"])])
        await finish(manager)
        report = manager.reports("A")[0]
        assert called == ["check"] and not report["results"]
        rows = {r["task"]: r for r in report["outstanding"]}
        assert rows["check"]["status"] == "failed" and rows["check"]["missing"]
        assert rows["dependent"]["status"] == "blocked"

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


def test_group_control_at_safe_points_without_cross_plan_side_effects():
    async def scenario():
        started = asyncio.Event()
        wake = asyncio.Event()
        calls = Counter()

        async def run(r, *_):
            calls[r.spec.key] += 1
            if r.spec.key == "first":
                started.set()
                await wake.wait()
                await checkpoint(before_action=True)
            return "Evidence: " + r.spec.key

        m = SubagentManager(runner_cb=run)
        pid = submit(m, [task("first"), task("dependent", ["first"])])
        submit(m, [task("other")])
        await started.wait()
        with pytest.raises(KeyError):
            await m.control_group("B", "cancel", pid)
        assert await m.control_group("A", "pause", pid) == 2
        wake.set()
        await asyncio.sleep(.01)
        rows = {r["task"]: r for r in m.list_for("A")}
        assert rows["first"]["status"] == rows["dependent"]["status"] == "paused"
        assert rows["other"]["status"] == "completed" and not calls["dependent"]
        assert await m.control_group("A", "pause") == 0
        assert await m.control_group("A", "resume") == 2
        await finish(m)
        assert calls == {"first": 1, "other": 1, "dependent": 1}
        hist = m.get(rows["first"]["subagent_id"]).to_dict()["timeline"]
        assert [e["status"] for e in hist] == ["running", "pausing", "paused", "queued", "running", "completed"]
        assert all(e["attempt"] == 1 for e in hist)

    asyncio.run(scenario())


def test_scoped_group_api_and_cancel_queue(monkeypatch):
    from ccode import web

    async def run(*_):
        await asyncio.Event().wait()

    monkeypatch.setattr(web, "subagents", SubagentManager(runner_cb=run))
    with TestClient(web.app) as c:
        body = {"conversation_id": "alpha", "prompt": "分析甲；分析乙；分析丙；分析丁"}
        response = c.post("/api/subagents/plans", json=body)
        pid = response.json()["plan_id"]
        url = "/api/subagents/batch?plan_id=" + pid + "&conversation_id="
        assert c.post(url + "beta&action=pause").status_code == 404
        assert c.post(url + "alpha&action=retry").status_code == 422
        assert c.post(url + "alpha&action=pause").json()["changed"] == 5
        data = c.get("/api/subagents?conversation_id=alpha").json()
        sid = data["subagents"][0]["subagent_id"]
        assert c.get("/api/subagents/" + sid + "?conversation_id=beta").status_code == 404
        assert c.post(url + "alpha&action=cancel").json()["changed"] == 5
        data = c.get("/api/subagents?conversation_id=alpha").json()
        assert {r["status"] for r in data["subagents"]} == {"cancelled"}
        assert sum(r["attempts"] for r in data["subagents"]) == 3


def test_office_plan_two_docx_to_verified_workbook(tmp_path):
    from docx import Document
    from openpyxl import load_workbook
    from ccode.office_suite import execute_office_tool
    from ccode.subagents.planning import gaps

    goal = "读取 A.docx；读取 B.docx；然后汇总为 Excel，最后复核"
    specs = decompose(goal)
    assert [s.role for s in specs] == ["research", "research", "coder", "reviewer"]
    assert all(t.role != "coder" for t in decompose(goal, read_only=True))
    assert gaps(specs[0], "Evidence:\nMissing: none") == ["缺少验收证据"]
    specs[2].writes = ["report/totals.xlsx"]
    for name, amount in [("A", 18), ("B", 24)]:
        doc = Document()
        doc.add_paragraph(f"{name}={amount}")
        doc.save(tmp_path / f"{name}.docx")
    events = []

    async def scenario():
        async def run(rec, prompt, req):
            token = project_root.set(str(tmp_path))
            try:
                def office(name, **args):
                    return execute_office_tool("office_" + name, args)["metadata"]

                if rec.subagent_type == "research":
                    with pytest.raises(PermissionError):
                        office("excel_create", path="denied.xlsx")
                    with pytest.raises(ValueError):
                        office("read", path="../outside.docx")
                    src = rec.prompt.split()[-1]
                    content = execute_office_tool("office_read", {"path": src})["output"].split("\n\n", 1)[1]
                    return "Evidence: " + src + " " + content.strip()
                if rec.subagent_type == "coder":
                    import re
                    pairs = re.findall(r"([AB])=(\d+)", prompt)
                    assert pairs == [("A", "18"), ("B", "24")]
                    with pytest.raises(PermissionError):
                        office("excel_create", path="wrong.xlsx")
                    result = office("excel_create", path="report/totals.xlsx",
                                    headers=["来源", "数量"], rows=[[k, int(v)] for k, v in pairs])
                    assert result["path"] == str(tmp_path / "report/totals.xlsx")
                    with pytest.raises(FileExistsError):
                        office("excel_create", path="report/totals.xlsx")
                    return "验收证据：report/totals.xlsx"
                assert "report/totals.xlsx" in prompt
                assert "42" not in rec.prompt
                book = load_workbook(tmp_path / "report/totals.xlsx", read_only=True)
                try:
                    rows = list(book.active.values)
                    assert rows[-2:] == [("A", 18), ("B", 24)]
                    total = sum(v for _, v in rows[-2:])
                finally:
                    book.close()
                return f"Evidence: total={total}"
            finally:
                project_root.reset(token)

        m = SubagentManager(runner_cb=run, progress_cb=lambda cid, event: events.append(event))
        pid = submit(m, specs, root=str(tmp_path))
        await finish(m)
        report, = m.reports("A")
        assert not report["outstanding"], report
        assert report["results"][-1]["evidence"] == ["total=42"]
        assert report["results"][2]["files"] == ["report/totals.xlsx"]
        assert all(e["plan_id"] == pid and e["task"] and e["timeline"] for e in events)
        assert not (tmp_path / "denied.xlsx").exists() and not (tmp_path / "wrong.xlsx").exists()

    asyncio.run(scenario())


def test_task_diff_bound_to_conversation_project_and_finished_task(tmp_path, monkeypatch):
    import subprocess
    from ccode import web
    from ccode.workspaces import Workspaces

    source = tmp_path / "source"
    isolated = tmp_path / "isolated"
    source.mkdir()
    isolated.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(isolated), *args], text=True).strip()

    git("init", "-q")
    git("-c", "user.email=fixture@example.invalid", "-c", "user.name=Test",
        "commit", "-qm", "empty", "--allow-empty")
    ws = Workspaces(tmp_path / "tasks.db", tmp_path / "children")
    ws._save({"root": str(isolated), "source": str(source), "base": git("rev-parse", "HEAD"),
              "status": "isolated"})
    monkeypatch.setattr(ws, "create", lambda root: ws.get(isolated))
    selected = {"root": str(source)}
    monkeypatch.setattr(web.project_store, "get", lambda cid: selected)
    monkeypatch.setattr(web, "workspaces", ws)

    async def runner(r, *_):
        assert r.workspace_root == str(isolated)
        (isolated / "result.txt").write_text("verified result\n")
        return "Evidence: result.txt"

    async def scenario():
        m = SubagentManager(workspaces=ws, runner_cb=runner)
        monkeypatch.setattr(web, "subagents", m)
        submit(m, [task("code", kind="coder")], root=str(source), workspace="worktree")
        sid = m.list_for("A")[0]["subagent_id"]
        with pytest.raises(web.HTTPException) as exc:
            await web.api_subagent_preview(sid, "A")
        assert exc.value.status_code == 409
        await finish(m)
        with pytest.raises(web.HTTPException) as exc:
            await web.api_subagent_preview(sid, "B")
        assert exc.value.status_code == 404
        page = await web.api_subagent_preview(sid, "A")
        assert "+verified result" in page["diff"] and len(page["sha256"]) == 64
        assert not list(source.iterdir()) and not git("diff", "--cached")
        selected["root"] = str(tmp_path)
        with pytest.raises(web.HTTPException) as exc:
            await web.api_subagent_preview(sid, "A")
        assert exc.value.status_code == 409

    asyncio.run(scenario())


def test_explicit_office_list_and_readonly_boundaries():
    goal = "读取 一.docx、二.docx 和 三.pdf，汇总为 Excel，复核结果"
    plan = decompose(goal)
    assert [s.role for s in plan] == ["research"] * 3 + ["coder", "reviewer"]
    assert plan[3].depends_on == [s.key for s in plan[:3]]
    assert all(not s.depends_on for s in plan[:3])
    for tasks in (decompose(goal, read_only=True), decompose("不要生成 Excel")):
        assert all(t.role != "coder" for t in tasks)


def test_failed_task_with_existing_output_cannot_repeat_write(tmp_path):
    async def scenario():
        async def run(rec, *_):
            token = project_root.set(str(tmp_path))
            try:
                write_project_file("result.txt", "already saved")
                return "Missing: did not verify"
            finally:
                project_root.reset(token)
        m = SubagentManager(runner_cb=run)
        submit(m, [task("write", kind="coder")], root=str(tmp_path))
        await finish(m)
        row, = m.list_for("A")
        assert row["retry_blocked"] and row["files"] == ["result.txt"]
        with pytest.raises(ValueError, match="核对产物"):
            m.control_task(row["subagent_id"], "retry")
        assert m.get(row["subagent_id"]).attempts == 1
        assert (tmp_path / "result.txt").read_text() == "already saved"
    asyncio.run(scenario())


def test_model_routing_prefers_reported_vision_in_current_catalog_only():
    from ccode.web import CollaborationBody
    body = CollaborationBody(conversation_id="test", prompt="浏览器查看页面", model="base",
                             provider="ollama", candidates=["vision-old", "local-42"],
                             vision={"foreign": True, "vision-old": False, "local-42": True})
    assert body.routed_models()["browser"] == "local-42"
    body.candidates = ["vision-old"]
    assert body.routed_models()["browser"] == "base"
    body.provider = "codex"
    assert body.routed_models()["browser"] == "vision-old"
