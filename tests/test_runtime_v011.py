"""Acceptance test suite for v0.1.1 (Roadmap Stage 1: Unified Agent Runtime R01-R12)."""
from __future__ import annotations

import asyncio
import time

import httpx
import pytest
from fastapi import HTTPException

import ccode
import ccode.web as web
from ccode.runtime import (
    AdapterRequest,
    AgentRuntime,
    CallableModelAdapter,
    ConnectionPool,
    CORE_PROVIDERS,
    ToolCallRequest,
)


def _run(coro):
    return asyncio.run(coro)


# ─── R01: ModelAdapter ───────────────────────────────────────────────────────

def test_r01_model_adapter_stream_and_cancel():
    async def scenario():
        rt = AgentRuntime()
        cancelled_observed = False

        async def handler(req, emit_delta, emit_reasoning, emit_phase, collect_limits, cancel_ev):
            nonlocal cancelled_observed
            emit_phase("waiting")
            emit_reasoning("规划回复步骤", "plan")
            emit_delta("Hello ")
            if req.message == "slow":
                for _ in range(40):
                    if cancel_ev.is_set():
                        cancelled_observed = True
                        raise asyncio.CancelledError()
                    await asyncio.sleep(0.01)
            emit_delta("world")
            collect_limits([{"name": "Weekly", "remaining": 88.0}])
            return "Hello world", {"prompt_tokens": 12, "completion_tokens": 4}

        adapter = CallableModelAdapter("codex", handler)
        rt.providers.register_adapter(adapter)

        # Normal streaming turn
        rt.streams.begin("c1", "t1", provider="codex", model="gpt-5.3-codex")
        resp = await adapter.generate(
            AdapterRequest(conversation_id="c1", task_id="t1", provider="codex", model="gpt-5.3-codex", message="hi"),
            rt.streams,
        )
        assert resp.text == "Hello world"
        assert resp.usage["prompt_tokens"] == 12
        assert resp.limits == [{"name": "Weekly", "remaining": 88.0}]
        rt.streams.complete("c1", response=resp.text, usage=resp.usage)

        events = rt.event_bus.history("c1")
        kinds = [e["kind"] for e in events]
        assert "first_token" in kinds
        assert "reasoning" in kinds
        assert "delta" in kinds
        assert "done" in kinds

        # Cancellation via unified adapter cancel interface
        rt.streams.begin("c2", "t2", provider="codex", model="gpt-5.3-codex")
        task = asyncio.create_task(
            adapter.generate(
                AdapterRequest(conversation_id="c2", task_id="t2", provider="codex", model="gpt-5.3-codex", message="slow"),
                rt.streams,
            )
        )
        await asyncio.sleep(0.03)
        assert adapter.cancel("c2") is True
        with pytest.raises(asyncio.CancelledError):
            await task
        assert cancelled_observed is True

    _run(scenario())


# ─── R02 & R12: ProviderManager + ConnectionPool (no cross-account reuse) ───

def test_r02_and_r12_connection_pool_strict_account_isolation_and_signout():
    async def scenario():
        rt = AgentRuntime()
        closed_handles: list[str] = []
        created = 0

        async def make_handle(slot_tag: str):
            nonlocal created
            created += 1
            return {"id": created, "slot": slot_tag}

        # Prewarm slot 1 for codex
        pre = await rt.pool.prewarm(
            "codex",
            "1",
            "gpt-5.3-codex",
            lambda: make_handle("slot-1"),
            closer=lambda h: closed_handles.append(f"{h['slot']}#{h['id']}"),
        )
        assert pre.account_slot == "1"

        # Acquiring for slot 2 MUST NEVER reuse slot 1's prewarmed handle!
        conn2, reused2 = await rt.pool.acquire(
            "codex",
            "2",
            "gpt-5.3-codex",
            conversation_id="conv-2",
            factory=lambda: make_handle("slot-2"),
            closer=lambda h: closed_handles.append(f"{h['slot']}#{h['id']}"),
        )
        assert reused2 is False
        assert conn2.account_slot == "2"
        assert conn2.handle["slot"] == "slot-2"
        assert conn2.handle["id"] != pre.handle["id"]

        # Acquiring for slot 1 claims slot 1's standby handle
        conn1, _ = await rt.pool.acquire(
            "codex",
            "1",
            "gpt-5.3-codex",
            conversation_id="conv-1",
            factory=lambda: make_handle("slot-1-new"),
            closer=lambda h: closed_handles.append(f"{h['slot']}#{h['id']}"),
        )
        assert conn1.account_slot == "1"
        assert conn1.handle["id"] == pre.handle["id"]

        await rt.pool.release(conn1, keep=True)
        await rt.pool.release(conn2, keep=True)

        # Reusing same (provider, slot, model, conversation_id) hits cache
        conn1_again, reused1 = await rt.pool.acquire(
            "codex",
            "1",
            "gpt-5.3-codex",
            conversation_id="conv-1",
            factory=lambda: make_handle("unused"),
        )
        assert reused1 is True
        assert conn1_again.handle["id"] == conn1.handle["id"]
        await rt.pool.release(conn1_again, keep=True)

        # R02 sign-out on slot 1 invalidates ONLY slot 1's pool entries and marks auth logged_in=False
        rt.providers.update_auth("codex", "1", logged_in=True, account_label="a@example.com")
        rt.providers.update_auth("codex", "2", logged_in=True, account_label="b@example.com")
        await rt.providers.on_sign_out("codex", "1")
        assert rt.providers.auth_info("codex", "1")["logged_in"] is False
        assert rt.providers.auth_info("codex", "2")["logged_in"] is True
        assert any(tag.startswith("slot-1#") for tag in closed_handles)
        assert not any(tag.startswith("slot-2#") for tag in closed_handles)

        # Idle TTL eviction closes stale handles
        short_pool = ConnectionPool(idle_ttl_s=0.02, max_per_provider=2)
        c_exp, _ = await short_pool.acquire(
            "ollama", "1", "qwen2.5:7b", conversation_id="c-exp",
            factory=lambda: make_handle("ttl"),
            closer=lambda h: closed_handles.append("evicted-ttl"),
        )
        await short_pool.release(c_exp, keep=True)
        await asyncio.sleep(0.04)
        evicted = await short_pool.evict_expired()
        assert evicted == 1
        assert "evicted-ttl" in closed_handles

    _run(scenario())


# ─── R03: CapabilityRegistry — 5-Model Acceptance Matrix ─────────────────────

def test_r03_five_model_capability_matrix_truthful_reporting():
    rt = AgentRuntime()
    matrix = rt.capabilities.matrix({
        "codex": {"model": "gpt-5.3-codex", "authenticated": True, "mode": "agent", "has_workspace": True},
        "claude": {"model": "claude-sonnet-4-6", "authenticated": True, "mode": "agent", "has_workspace": True},
        "antigravity": {"model": "gemini-2.5-pro", "authenticated": False, "mode": "agent"},
        "deepseek": {"model": "deepseek-chat", "authenticated": True, "mode": "agent"},
        "ollama": {"model": "qwen2.5:7b", "authenticated": True, "mode": "agent"},
    })
    by_prov = {row["provider"]: row for row in matrix}
    assert tuple(by_prov.keys()) == CORE_PROVIDERS

    # Unauthenticated Antigravity must NOT claim chat/reasoning/file/office available
    agy = by_prov["antigravity"]["capabilities"]
    assert agy["streaming_chat"]["available"] is False
    assert "尚未登录" in agy["streaming_chat"]["reason"]
    assert agy["reasoning_summary"]["available"] is False
    assert agy["file_read"]["available"] is False

    # Codex & Claude: streaming, reasoning, file_read, office, native vision, sandbox available; desktop/multi-agent honestly gated
    for prov in ("codex", "claude"):
        caps = by_prov[prov]["capabilities"]
        assert caps["streaming_chat"]["available"] is True
        assert caps["reasoning_summary"]["available"] is True
        assert caps["file_read"]["available"] is True
        assert caps["office_analysis"]["available"] is True
        assert caps["sandbox_isolation"]["available"] is True
        assert caps["image_understanding"]["available"] is True
        assert caps["image_understanding"]["reason"]
        assert caps["desktop_control"]["available"] is False
        assert caps["desktop_control"]["reason"]
        assert caps["multi_agent"]["available"] is False
        assert "v0.1.4" in caps["multi_agent"]["reason"]

    # DeepSeek chat vs reasoner (text-only: vision honestly False)
    ds_chat = by_prov["deepseek"]["capabilities"]
    assert ds_chat["streaming_chat"]["available"] is True
    assert ds_chat["reasoning_summary"]["available"] is False
    assert ds_chat["image_understanding"]["available"] is False
    ds_r1 = rt.capabilities.evaluate("deepseek", "deepseek-reasoner", authenticated=True)["capabilities"]
    assert ds_r1["reasoning_summary"]["available"] is True

    # Ollama text vs reasoning vs vision model (VL models now honestly report native multimodal support)
    ol_text = by_prov["ollama"]["capabilities"]
    assert ol_text["streaming_chat"]["available"] is True
    assert ol_text["reasoning_summary"]["available"] is False
    assert ol_text["image_understanding"]["available"] is False
    ol_r1 = rt.capabilities.evaluate("ollama", "deepseek-r1:8b", authenticated=True)["capabilities"]
    assert ol_r1["reasoning_summary"]["available"] is True
    ol_vl = rt.capabilities.evaluate("ollama", "qwen2.5-vl:7b", authenticated=True)["capabilities"]
    assert ol_vl["image_understanding"]["available"] is True
    assert "images" in ol_vl["image_understanding"]["reason"]

    # Ask mode disables file_read honestly
    ask_caps = rt.capabilities.evaluate("ollama", "qwen2.5:7b", authenticated=True, mode="ask")["capabilities"]
    assert ask_caps["file_read"]["available"] is False
    assert "Ask" in ask_caps["file_read"]["reason"]


# ─── R04 & R06: StreamManager & EventBus ─────────────────────────────────────

def test_r04_and_r06_stream_timing_and_event_bus_isolation():
    rt = AgentRuntime()
    rt.streams.begin("conv-a", "task-a", provider="ollama", model="qwen2.5:7b")
    rt.streams.begin("conv-b", "task-b", provider="deepseek", model="deepseek-chat")

    rt.streams.mark_phase("conv-a", "waiting")
    rt.streams.begin_approval_wait("conv-a", label="桌面目录")
    time.sleep(0.015)
    rt.streams.end_approval_wait("conv-a")
    rt.streams.emit_reasoning("conv-a", "分析目录结构", key="plan")
    rt.streams.emit_delta("conv-a", "结果如下")
    timing_a = rt.streams.complete("conv-a", response="结果如下", usage={"prompt_tokens": 10, "completion_tokens": 4})

    rt.streams.emit_delta("conv-b", "B reply")
    rt.streams.interrupt("conv-b", reason="cancelled")

    assert timing_a["total_ms"] >= 10
    assert timing_a["approval_wait_ms"] >= 10
    assert timing_a["first_token_ms"] is not None

    ev_a = rt.event_bus.history("conv-a")
    ev_b = rt.event_bus.history("conv-b")
    assert all(e["conversation_id"] == "conv-a" and e["task_id"] == "task-a" for e in ev_a)
    assert all(e["conversation_id"] == "conv-b" and e["task_id"] == "task-b" for e in ev_b)
    # Monotonic sequence numbers per conversation
    assert [e["seq"] for e in ev_a] == list(range(1, len(ev_a) + 1))
    assert [e["seq"] for e in ev_b] == list(range(1, len(ev_b) + 1))
    assert any(e["kind"] == "interrupted" for e in ev_b)


# ─── R05: ToolRouter ─────────────────────────────────────────────────────────

def test_r05_tool_router_validation_mode_and_permission():
    async def scenario():
        rt = AgentRuntime()
        called = []
        rt.tools.register(
            "read_file",
            lambda req: (called.append(req.arguments["path"]) or f"content:{req.arguments['path']}"),
            required_args=("path",),
            allowed_modes=("agent", "plan"),
            requires_permission=True,
        )

        # Missing required arg -> tool error
        r_missing = await rt.tools.execute(ToolCallRequest(tool="read_file", arguments={}, conversation_id="c1", task_id="t1"))
        assert r_missing.ok is False
        assert r_missing.error["category"] == "tool"

        # Mode violation (ask mode) -> permission error
        r_ask = await rt.tools.execute(
            ToolCallRequest(tool="read_file", arguments={"path": "a.py"}, conversation_id="c1", task_id="t1", mode="ask")
        )
        assert r_ask.ok is False
        assert r_ask.permission_decision == "denied_by_mode"
        assert r_ask.error["category"] == "permission"

        # Permission gate denies
        rt.tools.set_permission_gate(lambda req: False)
        r_denied = await rt.tools.execute(
            ToolCallRequest(tool="read_file", arguments={"path": "a.py"}, conversation_id="c1", task_id="t1", mode="agent")
        )
        assert r_denied.ok is False
        assert r_denied.permission_decision == "denied"
        assert not called

        # Permission gate allows
        rt.tools.set_permission_gate(lambda req: True)
        r_ok = await rt.tools.execute(
            ToolCallRequest(tool="read_file", arguments={"path": "a.py"}, conversation_id="c1", task_id="t1", mode="agent")
        )
        assert r_ok.ok is True
        assert r_ok.output == "content:a.py"
        assert called == ["a.py"]
        assert any(e["kind"] == "step" and e["payload"].get("status") == "done" for e in rt.event_bus.history("c1"))

    _run(scenario())


# ─── R08: TaskManager (pause, resume, cancel no-resend, expire) ──────────────

def test_r08_task_manager_pause_resume_cancel_and_expire():
    async def scenario():
        rt = AgentRuntime()
        t1 = rt.tasks.create("c-pause", task_id="t-pause", provider="ollama", model="qwen2.5:7b")
        assert rt.tasks.pause("t-pause").state == "paused"

        resumed_after = False

        async def worker():
            nonlocal resumed_after
            await rt.tasks.checkpoint("t-pause")
            resumed_after = True

        w = asyncio.create_task(worker())
        await asyncio.sleep(0.03)
        assert resumed_after is False
        assert rt.tasks.resume("t-pause").state == "running"
        await asyncio.wait_for(w, timeout=1.0)
        assert resumed_after is True
        rt.tasks.finish("t-pause", state="completed")

        # Cancel marks auto_resend_blocked=True and is idempotent
        t2 = rt.tasks.create("c-cancel", task_id="t-cancel", provider="codex", model="gpt-5.3-codex")
        cancelled = rt.tasks.cancel(t2.task_id)
        assert cancelled.state == "cancelled"
        assert cancelled.auto_resend_blocked is True
        assert rt.tasks.active_for("c-cancel") is None
        # Finishing a cancelled task as completed cannot overwrite cancelled state
        rt.tasks.finish(t2.task_id, state="completed")
        assert rt.tasks.get(t2.task_id).state == "cancelled"

        # Stale expiration
        t3 = rt.tasks.create("c-exp", task_id="t-exp", ttl_s=0.01)
        await asyncio.sleep(0.03)
        expired_ids = rt.tasks.expire_stale()
        assert t3.task_id in expired_ids
        assert rt.tasks.get(t3.task_id).state == "expired"
        assert rt.tasks.get(t3.task_id).auto_resend_blocked is True
        assert rt.tasks.active_for("c-exp") is None

    _run(scenario())


# ─── R09, R10, R11: ErrorManager, UsageManager, ModelHealth ──────────────────

def test_r09_r10_r11_errors_usage_and_health(tmp_path):
    async def scenario():
        from ccode.usage_tracker import UsageTracker

        tracker = UsageTracker(tmp_path / "usage.sqlite3")
        rt = AgentRuntime(usage_tracker=tracker)

        # R09: 6 distinct categories + cancelled
        assert rt.errors.classify(httpx.ReadTimeout("timeout"), provider="ollama").category == "network"
        assert rt.errors.classify(HTTPException(401, "未登录账号"), provider="codex").category == "auth"
        assert rt.errors.classify(HTTPException(429, "rate limit quota reached"), provider="claude").category == "quota"
        assert rt.errors.classify(HTTPException(404, "model not found"), provider="ollama").category == "model"
        assert rt.errors.classify(PermissionError("outside workspace"), provider="codex").category == "permission"
        assert rt.errors.classify(ValueError("参数校验失败"), tool="read_file").category == "tool"
        assert rt.errors.classify(asyncio.CancelledError()).category == "cancelled"

        # R10: UsageManager unifies token ledger + quota windows + segmented timings
        rt.usage.update_quota("codex", "1", windows=[{"name": "Weekly", "remaining": 72.5, "resetsAt": "2026-12-20T00:00:00Z"}], plan="Pro")
        rt.usage.record_turn(
            provider="codex",
            model="gpt-5.3-codex",
            account_slot="1",
            conversation_id="c-u",
            prompt_tokens=100,
            completion_tokens=40,
            cached_tokens=50,
            timing={"total_ms": 800, "first_token_ms": 210, "approval_wait_ms": 0},
        )
        summary = rt.usage.summary()
        assert summary["ledger"]["lifetime"]["total_tokens"] >= 140
        assert summary["quotas"][0]["windows"][0]["remaining"] == 72.5
        assert summary["recent_timings"][-1]["timing"]["first_token_ms"] == 210

        # R11: ModelHealth retains last_success_at even after later failures
        ok_rec = await rt.health.probe("ollama", "1", lambda: asyncio.sleep(0, result=True))
        assert ok_rec["status"] == "healthy"
        assert ok_rec["last_success_at"] is not None
        saved_success_at = ok_rec["last_success_at"]

        fail1 = rt.health.record_failure("ollama", "1", error=httpx.ConnectError("down"))
        assert fail1["status"] == "degraded"
        assert fail1["last_success_at"] == saved_success_at
        fail2 = rt.health.record_failure("ollama", "1", error=httpx.ConnectError("still down"))
        assert fail2["status"] == "offline"
        assert fail2["last_success_at"] == saved_success_at

    _run(scenario())


# ─── End-to-End Acceptance: Parallel Dual Conversations, Account/Model Switch, Cancel No-Resend ───

def test_e2e_parallel_dual_conversations_account_model_switch_never_writes_back(monkeypatch):
    async def scenario():
        entered_a = asyncio.Event()
        release_a = asyncio.Event()

        async def slow_codex_generate(req, context, emit, **kw):
            entered_a.set()
            emit("old-slot-chunk")
            await release_a.wait()
            return "STALE RESPONSE FROM OLD ACCOUNT", {"prompt_tokens": 5, "completion_tokens": 5}

        class FastOllama:
            async def complete_text(self, prompt):
                return "CLEAN RESPONSE FOR CONVERSATION B"

        monkeypatch.setattr(web.codex_provider, "generate", slow_codex_generate)
        monkeypatch.setattr(web, "create_llm", lambda **kw: FastOllama())

        cid_a = f"rt-iso-a-{int(time.time() * 1000)}"
        cid_b = f"rt-iso-b-{int(time.time() * 1000)}"

        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="http://test") as client:
                # Grant a temporary read scope on conversation A under slot 1
                web._read_session_grants[cid_a] = {"share:project:demo": "Demo"}
                web.runtime.sessions.grant_temporary(cid_a, "share:project:demo")

                # Launch Conversation A (codex slot 1) and Conversation B (ollama) in parallel
                req_a = asyncio.create_task(
                    client.post(
                        "/api/chat",
                        headers={"X-Ccode-Profile": "1"},
                        json={
                            "message": "hello from A",
                            "provider": "codex",
                            "model": "gpt-5.3-codex",
                            "conversation_id": cid_a,
                            "use_tools": False,
                            "mode": "ask",
                        },
                    )
                )
                await asyncio.wait_for(entered_a.wait(), timeout=2.0)

                # Run Conversation B concurrently while A is in flight
                res_b = await client.post(
                    "/api/chat",
                    json={
                        "message": "hello from B",
                        "provider": "ollama",
                        "model": "qwen2.5:7b",
                        "conversation_id": cid_b,
                        "use_tools": False,
                        "mode": "ask",
                    },
                )
                assert res_b.status_code == 200
                body_b = res_b.json()
                assert "CLEAN RESPONSE FOR CONVERSATION B" in body_b["response"]
                assert body_b["runtime"]["event_seq"] >= 1

                # Switch Conversation A's account slot (1 -> 2) and model mid-flight!
                sw = await client.post(
                    f"/api/runtime/sessions/{cid_a}/switch",
                    json={"provider": "claude", "account_slot": "2", "model": "claude-sonnet-4-6"},
                )
                assert sw.status_code == 200
                assert sw.json()["session"]["temp_grants"] == []
                assert cid_a not in web._read_session_grants

                # Release the old in-flight codex request
                release_a.set()
                res_a = await asyncio.wait_for(req_a, timeout=2.0)
                assert res_a.status_code == 200
                body_a = res_a.json()
                assert body_a.get("stale_discarded") is True
                assert body_a.get("status") == "discarded"
                assert body_a.get("auto_resend_blocked") is True

                # CRITICAL ACCEPTANCE CHECK: old request NEVER wrote back into cid_a or cid_b!
                hist_a = web.conversation_store.load(cid_a)
                hist_b = web.conversation_store.load(cid_b)
                assert all("STALE RESPONSE" not in str(m.get("content", "")) for m in hist_a)
                assert all("STALE RESPONSE" not in str(m.get("content", "")) for m in hist_b)
                assert any("CLEAN RESPONSE FOR CONVERSATION B" in str(m.get("content", "")) for m in hist_b)

                # Verify runtime endpoints & version
                ver = (await client.get("/api/version")).json()
                assert ver["version"] == ccode.__version__
                assert "unified_runtime" in ver["features"]

                status = (await client.get("/api/runtime/status")).json()
                assert status["version"] == ccode.__version__
                assert len(status["providers"]) >= 5
                assert len(status["tools"]) >= 4

                mat = (await client.get("/api/runtime/capabilities/matrix")).json()
                assert [row["provider"] for row in mat["matrix"]] == list(CORE_PROVIDERS)

                ev_b = (await client.get(f"/api/runtime/events/{cid_b}")).json()
                assert ev_b["last_seq"] >= 1
                assert all(e["conversation_id"] == cid_b for e in ev_b["events"])
        finally:
            web.conversation_store.delete(cid_a)
            web.conversation_store.delete(cid_b)
            web.conversations.pop(cid_a, None)
            web.conversations.pop(cid_b, None)
            web.runtime.sessions.close(cid_a)
            web.runtime.sessions.close(cid_b)
            web.runtime.event_bus.clear(cid_a)
            web.runtime.event_bus.clear(cid_b)

    _run(scenario())


def test_e2e_cancel_blocks_auto_resend_and_releases_runtime_task(monkeypatch):
    async def scenario():
        entered = asyncio.Event()

        class SlowLlm:
            async def complete_text(self, prompt):
                entered.set()
                await asyncio.sleep(30)

        monkeypatch.setattr(web, "create_llm", lambda **kw: SlowLlm())
        cid = f"rt-cancel-{int(time.time() * 1000)}"
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="http://test") as client:
                first = asyncio.create_task(
                    client.post(
                        "/api/chat",
                        json={"message": "cancel me", "provider": "ollama", "model": "qwen2.5:7b", "conversation_id": cid, "use_tools": False},
                    )
                )
                await asyncio.wait_for(entered.wait(), timeout=2.0)
                cancel_res = await client.post(f"/api/chat/{cid}/cancel")
                assert cancel_res.status_code == 200
                assert cancel_res.json()["auto_resend_blocked"] is True

                done = await asyncio.wait_for(first, timeout=2.0)
                body = done.json()
                assert body["status"] == "cancelled"
                assert body["auto_resend_blocked"] is True

                tasks = (await client.get(f"/api/runtime/tasks?conversation_id={cid}")).json()["tasks"]
                assert tasks and tasks[0]["state"] == "cancelled"
                assert tasks[0]["auto_resend_blocked"] is True
                assert web.runtime.tasks.active_for(cid) is None
        finally:
            web.conversation_store.delete(cid)
            web.conversations.pop(cid, None)
            web.runtime.sessions.close(cid)
            web.runtime.event_bus.clear(cid)

    _run(scenario())
