"""Comprehensive v2.3 A13 + v2.4 M01–M12 verification tests for Issue #21."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from ccode import antigravity, claude_provider, codex_provider, context_policy as policy, llm, multimodal, web
from ccode.api_models import ChatRequest
from ccode.conversations import (
    MEMORY_BATCH,
    ConversationStore,
    _memory_excerpt,
    compact_memory,
    extractive_summary,
    refresh_memory,
)
from ccode.scope import Scope
from ccode.subagents import SubagentManager
from ccode.subagents.planning import route_models
from ccode.tools import Action, ToolRegistry
from ccode.usage_tracker import UsageTracker


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    db = ConversationStore(tmp_path / "v24.sqlite3")
    tracker = UsageTracker(tmp_path / "usage.sqlite3")
    monkeypatch.setattr(web, "conversation_store", db)
    monkeypatch.setattr(web, "conversations", {})
    monkeypatch.setattr(web, "usage_tracker", tracker)
    monkeypatch.setattr(web.runtime.usage, "_tracker", tracker)
    monkeypatch.setattr(policy, "_limits", {})
    monkeypatch.setattr(policy, "_capabilities", {})
    monkeypatch.setattr(policy, "_provider_models", {})
    monkeypatch.setattr(multimodal, "_OLLAMA_PROBED_VISION", {})
    monkeypatch.setattr(multimodal, "_CUSTOM_VISION_PREFS", {})
    monkeypatch.setattr(multimodal, "_CUSTOM_VISION_PREFS_PATH", None)
    monkeypatch.setattr(llm, "_OLLAMA_MODELS_CACHE", {})
    return tmp_path, db, tracker


# ─── Part 1: A13 Capability Recording & Model Routing ─────────────────────────

def test_a13_record_capabilities_across_all_providers(isolated_env, monkeypatch):
    tmp_path, _, _ = isolated_env

    # 1. Gemini supportedGenerationMethods + thinking + inputTokenLimit
    gem_item = {
        "name": "models/gemini-2.5-pro",
        "inputTokenLimit": 1048576,
        "supportedGenerationMethods": ["generateContent", "countTokens"],
        "thinking": True,
    }
    lim = policy.record_limit("gemini", "gemini-2.5-pro", gem_item, "gemini/inputTokenLimit")
    assert lim == {"context_tokens": 1048576, "context_source": "gemini/inputTokenLimit"}
    gem_caps = policy.routing_capabilities("gemini", ["gemini-2.5-pro"])
    assert gem_caps["gemini-2.5-pro"]["tools"] is True
    assert gem_caps["gemini-2.5-pro"]["vision"] is True
    assert gem_caps["gemini-2.5-pro"]["thinking"] is True
    assert gem_caps["gemini-2.5-pro"]["reasoning"] is True

    # 2. Claude parse_models_payload records thinking/reasoning/tools and reported vision only
    claude_models = claude_provider.parse_models_payload({
        "data": [
            {
                "id": "claude-opus-4-6",
                "display_name": "Claude Opus 4.6",
                "capabilities": {"image_input": {"supported": True}},
            },
            {
                "id": "claude-3-5-haiku-20241022",
                "display_name": "Claude 3.5 Haiku",
            },
        ]
    })
    assert [m["name"] for m in claude_models] == ["claude-opus-4-6", "claude-3-5-haiku-20241022"]
    cl_caps = policy.routing_capabilities("claude", ["claude-opus-4-6", "claude-3-5-haiku-20241022"])
    assert cl_caps["claude-opus-4-6"]["thinking"] is True
    assert cl_caps["claude-opus-4-6"]["reasoning"] is True
    assert cl_caps["claude-opus-4-6"]["tools"] is True
    assert cl_caps["claude-opus-4-6"]["vision"] is True
    assert cl_caps["claude-3-5-haiku-20241022"]["thinking"] is False
    assert cl_caps["claude-3-5-haiku-20241022"]["tools"] is True
    assert "vision" not in cl_caps["claude-3-5-haiku-20241022"]

    # 3. Codex catalog records tools & coding alongside vision & reasoning
    class FakeRpc:
        async def call(self, method, params=None):
            assert method == "model/list"
            return {
                "data": [
                    {
                        "model": "gpt-5-codex",
                        "displayName": "GPT-5 Codex",
                        "contextWindow": 400000,
                        "inputModalities": ["text", "image"],
                        "supportedReasoningEfforts": [{"reasoningEffort": "high"}],
                        "supportsTools": True,
                        "supportsCoding": True,
                    },
                    {
                        "model": "gpt-5-text",
                        "inputModalities": ["text"],
                        "capabilities": {"tools": True, "coding": False},
                    },
                ]
            }

    codex_list = asyncio.run(codex_provider.catalog(FakeRpc()))
    assert codex_list[0]["context_tokens"] == 400000
    cx_caps = policy.routing_capabilities("codex", ["gpt-5-codex", "gpt-5-text"])
    assert cx_caps["gpt-5-codex"] == {
        "vision": True, "reasoning": True, "tools": True, "coding": True
    }
    assert cx_caps["gpt-5-text"]["vision"] is False
    assert cx_caps["gpt-5-text"]["tools"] is True
    assert cx_caps["gpt-5-text"]["coding"] is False

    # 4. Antigravity inspect_account records window + capability signals via policy.record_limit
    monkeypatch.setenv("CCODE_DATA_DIR", str(tmp_path))
    tok = antigravity._token_file()
    tok.parent.mkdir(parents=True, exist_ok=True)
    tok.write_bytes(b"token")
    json_models = json.dumps([
        {
            "id": "gemini-4-hydrogen-high",
            "displayName": "Gemini 4 Hydrogen High",
            "context_window": 1000000,
            "capabilities": {"vision": True, "tools": True, "reasoning": True},
        }
    ])
    monkeypatch.setattr(antigravity, "command", AsyncMock(side_effect=[(0, "Signed in as u@example.com"), (0, json_models)]))
    agy_info = asyncio.run(antigravity.inspect_account())
    assert agy_info["loggedIn"] is True
    assert agy_info["models"][0]["context_tokens"] == 1000000
    assert agy_info["models"][0]["context_source"] == "antigravity/models"
    agy_caps = policy.routing_capabilities("antigravity", ["gemini-4-hydrogen-high"])
    assert agy_caps["gemini-4-hydrogen-high"]["vision"] is True
    assert agy_caps["gemini-4-hydrogen-high"]["reasoning"] is True


def test_a13_ollama_show_not_skipped_after_ps_and_gemini_list_models(isolated_env, monkeypatch):
    # Ollama: /api/ps populates context_length first; /api/show MUST still probe and cache capabilities
    show_calls = []

    class FakeResp:
        def __init__(self, payload: dict):
            self.status_code = 200
            self._payload = payload
        def raise_for_status(self): pass
        def json(self): return self._payload

    class FakeOllamaClient:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, **_kw):
            if url.endswith("/api/tags"):
                return FakeResp({"models": [{"name": "loaded-model:latest"}, {"name": "vl-model:latest"}]})
            if url.endswith("/api/ps"):
                return FakeResp({"models": [{"name": "loaded-model:latest", "context_length": 8192}]})
            return FakeResp({})
        async def post(self, url, json=None, **_kw):
            name = (json or {}).get("name")
            show_calls.append(name)
            if name == "loaded-model:latest":
                return FakeResp({
                    "capabilities": ["completion", "tools", "thinking"],
                    "model_info": {"general.architecture": "qwen2", "qwen2.context_length": 131072},
                })
            return FakeResp({
                "capabilities": ["completion", "vision", "tools"],
                "model_info": {"general.architecture": "qwen2vl", "qwen2vl.context_length": 65536},
            })

    monkeypatch.setattr(llm, "client_session", lambda *a, **kw: FakeOllamaClient())
    ol = llm.OllamaProvider(model="loaded-model:latest", base_url="http://127.0.0.1:11434")
    listed = asyncio.run(ol.list_models())
    assert "loaded-model:latest" in show_calls
    by_name = {m["name"]: m for m in listed}
    # Runtime /api/ps context_length (8192) is preserved while /api/show capabilities are cached!
    assert by_name["loaded-model:latest"]["context_tokens"] == 8192
    assert by_name["loaded-model:latest"]["context_source"] == "ollama/ps"
    caps = policy.routing_capabilities("ollama", ["loaded-model:latest", "vl-model:latest"], "http://127.0.0.1:11434")
    assert caps["loaded-model:latest"]["tools"] is True
    assert caps["loaded-model:latest"]["thinking"] is True
    assert caps["loaded-model:latest"]["vision"] is False
    assert caps["vl-model:latest"]["vision"] is True

    # GeminiProvider.list_models records both inputTokenLimit and supportedGenerationMethods capabilities
    class FakeGemClient:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, **_kw):
            return FakeResp({
                "models": [
                    {
                        "name": "models/gemini-2.5-flash",
                        "inputTokenLimit": 1048576,
                        "supportedGenerationMethods": ["generateContent"],
                        "thinking": True,
                    },
                    {
                        "name": "models/text-embedding-004",
                        "inputTokenLimit": 2048,
                        "supportedGenerationMethods": ["embedContent"],
                    },
                ]
            })

    monkeypatch.setattr(llm, "client_session", lambda *a, **kw: FakeGemClient())
    gem = llm.GeminiProvider(model="gemini-2.5-flash", api_key="fake-key")
    gmodels = asyncio.run(gem.list_models())
    assert gmodels[0]["name"] == "gemini-2.5-flash"
    assert gmodels[0]["context_tokens"] == 1048576
    gcaps = policy.routing_capabilities("gemini", ["gemini-2.5-flash"])
    assert gcaps["gemini-2.5-flash"]["tools"] is True
    assert gcaps["gemini-2.5-flash"]["vision"] is True
    assert gcaps["gemini-2.5-flash"]["thinking"] is True


def test_a13_effective_routing_capabilities_isolation_and_no_fabrication(isolated_env):
    # Ollama probed vision merges only for ollama, never crosses to custom/codex
    multimodal.set_ollama_vision_capability("local-eye:7b", True)
    multimodal.set_ollama_vision_capability("local-txt:7b", False)
    ol_caps = policy.effective_routing_capabilities("ollama", ["local-eye:7b", "local-txt:7b", "unprobed:7b"])
    assert ol_caps["local-eye:7b"]["vision"] is True
    assert ol_caps["local-txt:7b"]["vision"] is False
    assert "unprobed:7b" not in ol_caps

    # Must not cross into codex or custom
    assert policy.effective_routing_capabilities("codex", ["local-eye:7b"]) == {}

    # Custom unknown model in auto mode with learned=None must NOT fabricate vision=True
    url = "https://custom.example/v1"
    assert policy.effective_routing_capabilities("custom", ["mystery-alias"], url) == {}
    # After explicit observation (learned=False) or user force_on, it IS surfaced
    multimodal.record_custom_vision_outcome(url, "mystery-alias", False)
    multimodal.set_custom_vision_pref(url, "forced-eye", "force_on")
    cu_caps = policy.effective_routing_capabilities("custom", ["mystery-alias", "forced-eye", "untouched"], url)
    assert cu_caps["mystery-alias"]["vision"] is False
    assert cu_caps["forced-eye"]["vision"] is True
    assert "untouched" not in cu_caps


def test_a13_route_models_negative_fallback_health_window_and_reasons():
    # 1. Negative-capability fallback bug fix: NEVER return fallback with score == -1 when a >=0 candidate exists
    routed, reasons = route_models(
        ["base", "neutral-m"],
        "base",
        capabilities={"base": {"vision": False}},
        return_reasons=True,
    )
    assert routed["browser"] == "neutral-m"
    assert reasons["browser"]["unsupported"] is False
    assert reasons["browser"]["source"] == "neutral_avoiding_unsupported"

    # 2. Name heuristic must NEVER override explicit False capability
    routed2 = route_models(
        ["vision-fake", "plain-ok"],
        "vision-fake",
        capabilities={"vision-fake": {"vision": False}},
    )
    assert routed2["browser"] == "plain-ok"

    # 3. When ALL candidates have score == -1, mark unsupported clearly in reasons and prefer healthy/larger window
    routed_all_neg, reasons_all_neg = route_models(
        ["bad-a", "bad-b"],
        "bad-a",
        capabilities={"bad-a": {"vision": False}, "bad-b": {"vision": False}},
        health={"bad-a": {"status": "degraded"}, "bad-b": {"status": "healthy"}},
        return_reasons=True,
    )
    assert routed_all_neg["browser"] == "bad-b"
    assert reasons_all_neg["browser"]["unsupported"] is True
    assert reasons_all_neg["browser"]["source"] == "unsupported_fallback"

    # 4. Health & context window tie-breaking on equal capability scores
    routed_tie = route_models(
        ["m-degraded", "m-small", "m-big"],
        "m-degraded",
        capabilities={
            "m-degraded": {"coding": True},
            "m-small": {"coding": True},
            "m-big": {"coding": True},
        },
        health={
            "m-degraded": {"status": "degraded"},
            "m-small": {"status": "healthy"},
            "m-big": {"status": "healthy"},
        },
        windows={"m-degraded": 1000000, "m-small": 32000, "m-big": 200000},
    )
    assert routed_tie["coder"] == "m-big"

    # 5. Structured capabilities beat name heuristics strictly
    routed_cap = route_models(
        ["super-coder", "alpha-1"],
        "super-coder",
        capabilities={"alpha-1": {"coding": True}},
    )
    assert routed_cap["coder"] == "alpha-1"


def test_a13_single_subagent_spawn_and_invoke_subagent_routing(isolated_env, monkeypatch):
    seen_models = []

    async def runner(rec, prompt, req):
        seen_models.append((rec.subagent_type, rec.model, req.model if req else ""))
        return {"response": "Evidence: ok", "usage": {"total_tokens": 5}}

    # Record capabilities on active provider "codex"
    policy.record_limit("codex", "m-vision", {"inputModalities": ["text", "image"], "contextWindow": 128000}, "codex/catalog")
    policy.record_limit("codex", "m-reason", {"supportedReasoningEfforts": [{"reasoningEffort": "high"}], "contextWindow": 200000}, "codex/catalog")
    policy.record_limit("codex", "m-coder", {"supportsCoding": True, "supportsTools": True, "contextWindow": 200000}, "codex/catalog")

    mgr = SubagentManager(runner_cb=runner, model_resolver=web._resolve_subagent_model)
    monkeypatch.setattr(web, "subagents", mgr)

    client = TestClient(web.app)
    # 1. POST /api/subagents/spawn with auto_model=True routes reviewer -> m-reason
    resp = client.post("/api/subagents/spawn", json={
        "conversation_id": "route-c1",
        "subagent_type": "reviewer",
        "prompt": "审查安全边界",
        "provider": "codex",
        "model": "m-vision",
        "auto_model": True,
        "candidates": ["m-vision", "m-reason", "m-coder"],
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["model"] == "m-reason"
    assert data["routing_reason"]["source"] == "capability"

    # 2. POST /api/subagents/spawn with explicitly pinned model & auto_model=False keeps pinned model
    resp_pin = client.post("/api/subagents/spawn", json={
        "conversation_id": "route-c1",
        "subagent_type": "reviewer",
        "prompt": "固定模型审查",
        "provider": "codex",
        "model": "m-vision",
        "auto_model": False,
        "candidates": ["m-vision", "m-reason"],
    })
    assert resp_pin.status_code == 200
    assert resp_pin.json()["model"] == "m-vision"

    # 3. ToolRegistry._invoke_subagent routes automatically via mgr.spawn + model_resolver
    reg = ToolRegistry("http://127.0.0.1", Scope(allowed_hosts={"127.0.0.1"}), terminal_session_id="route-c2")
    parent_req = ChatRequest(conversation_id="route-c2", message="run", provider="codex", model="m-vision")
    tok = web.active_chat_request.set(parent_req)
    monkeypatch.setitem(web.tools._RUNTIME_SERVICES if hasattr(web, "tools") else __import__("ccode.tools", fromlist=["_RUNTIME_SERVICES"])._RUNTIME_SERVICES, "subagents", mgr)
    try:
        res = asyncio.run(reg._invoke_subagent(Action(
            tool="invoke_subagent", reason="code task", subagent_type="coder", prompt="实现模块", wait=True
        )))
    finally:
        web.active_chat_request.reset(tok)
    assert res.ok is True
    assert res.metadata["model"] == "m-coder"


# ─── Part 2: M01–M12 Context & Memory Closure ────────────────────────────────

def test_m01_published_specs_and_all_provider_history_usage(isolated_env):
    _, store, _ = isolated_env
    # Exact published specs across providers, never wildcard/custom
    for prov, mid, expected, src_prefix in [
        ("openai", "gpt-4o", 128000, "OpenAI · published"),
        ("claude", "claude-sonnet-4-6", 200000, "Anthropic · published"),
        ("gemini", "gemini-2.5-flash", 1048576, "Google · published"),
        ("deepseek", "deepseek-chat", 131072, "DeepSeek · published"),
        ("groq", "llama-3.3-70b-versatile", 131072, "Groq · published"),
    ]:
        t = policy.ModelTarget(provider=prov, model=mid)
        lim = policy.limit_for(policy.target_id(t), {}, t)
        assert lim == {"context_tokens": expected, "context_source": src_prefix}

    # Unknown custom alias must remain unknown
    custom_t = policy.ModelTarget(provider="custom", model="claude-sonnet-4-6")
    assert policy.limit_for(policy.target_id(custom_t), {}, custom_t) == {
        "context_tokens": None, "context_source": "unknown"
    }

    # GET /api/chat/{cid}/history-usage works for ALL 9 providers
    client = TestClient(web.app)
    for prov, mid in [
        ("codex", "gpt-5-codex"),
        ("antigravity", "gemini-4"),
        ("claude", "claude-sonnet-4-6"),
        ("ollama", "qwen2.5:7b"),
        ("openai", "gpt-4o"),
        ("deepseek", "deepseek-chat"),
        ("gemini", "gemini-2.5-flash"),
        ("groq", "llama-3.3-70b-versatile"),
        ("custom", "my-model"),
    ]:
        key = policy.owner(prov, mid)
        cid = f"hu-{prov}"
        store.save(cid, [
            {"role": "user", "content": "hello world 123456", "_origin": key},
            {"role": "assistant", "content": "reply text here", "_origin": key},
        ])
        r = client.get(f"/api/chat/{cid}/history-usage", params={"provider": prov, "model": mid})
        assert r.status_code == 200, (prov, r.text)
        body = r.json()
        assert body["visible_messages"] == 2
        assert body["context_chars"] == len("hello world 123456") + len("reply text here")
        assert body["estimated_tokens"] > 0
        if prov in {"openai", "claude", "gemini", "deepseek", "groq"}:
            assert body["context_tokens"] is not None
            assert body["estimated_token_ratio"] is not None
            assert "published" in body["context_source"]


def test_m02_usage_tracker_migration_estimated_flag_and_no_fake_cache(isolated_env, monkeypatch):
    tmp_path, _, tracker = isolated_env
    # 1. Existing DB without `estimated` column migrates safely
    legacy_path = tmp_path / "legacy_usage.db"
    con = sqlite3.connect(legacy_path)
    con.execute(
        "CREATE TABLE usage_events ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, provider TEXT NOT NULL, "
        "model TEXT NOT NULL, prompt_tokens INTEGER NOT NULL, completion_tokens INTEGER NOT NULL, "
        "cached_tokens INTEGER NOT NULL, duration_ms INTEGER NOT NULL, conversation_id TEXT NOT NULL)"
    )
    now = datetime(2026, 12, 20, 12, 0).timestamp()
    con.execute(
        "INSERT INTO usage_events(ts, provider, model, prompt_tokens, completion_tokens, cached_tokens, duration_ms, conversation_id) "
        "VALUES (?, 'openai', 'gpt-4o', 100, 50, 20, 500, 'c0')", (now - 10,)
    )
    con.commit()
    con.close()

    migrated = UsageTracker(legacy_path)
    migrated.record(provider="custom", model="alias", prompt_tokens=80, completion_tokens=40, estimated=True, ts=now)
    s = migrated.summary(now)
    assert s["today"]["turns"] == 2
    assert s["today"]["estimated_turns"] == 1
    assert s["today"]["provider_reported_turns"] == 1
    assert s["today"]["has_estimated"] is True
    assert s["has_estimated"] is True

    # 2. web.chat marks tokens_estimated=True / usage_source="estimated" and NEVER fabricates cached_tokens
    class NoUsageModel:
        async def complete_text(self, prompt):
            return "这是没有上报 token 的回复内容"

    monkeypatch.setattr(web, "create_llm", lambda **kw: NoUsageModel())
    req1 = ChatRequest(message="第一轮问题", conversation_id="m02-est", use_tools=False, mode="ask", provider="custom", model="alias")
    res1 = asyncio.run(web.chat(req1))
    assert res1["telemetry"]["tokens_estimated"] is True
    assert res1["telemetry"]["usage_source"] == "estimated"
    assert res1["telemetry"]["cached_tokens"] == 0
    assert res1["telemetry"]["cache_hit_rate"] is None

    # Turn 2 still must NOT fabricate cached_tokens from prev_chars!
    req2 = ChatRequest(message="第二轮追问", conversation_id="m02-est", use_tools=False, mode="ask", provider="custom", model="alias")
    res2 = asyncio.run(web.chat(req2))
    assert res2["telemetry"]["tokens_estimated"] is True
    assert res2["telemetry"]["cached_tokens"] == 0
    assert res2["telemetry"]["cache_hit_rate"] is None
    assert tracker.summary()["today"]["estimated_turns"] == 2

    # 3. Provider-reported usage marks tokens_estimated=False / usage_source="provider"
    class RealUsageModel:
        def __init__(self):
            self.usage = {"prompt_tokens": 200, "completion_tokens": 60, "cached_tokens": 0}
        async def complete_text(self, prompt):
            return "provider reported reply"

    monkeypatch.setattr(web, "create_llm", lambda **kw: RealUsageModel())
    req3 = ChatRequest(message="第三轮实测", conversation_id="m02-real", use_tools=False, mode="ask", provider="openai", model="gpt-4o")
    res3 = asyncio.run(web.chat(req3))
    assert res3["telemetry"]["tokens_estimated"] is False
    assert res3["telemetry"]["usage_source"] == "provider"
    assert res3["telemetry"]["cached_tokens"] == 0
    assert tracker.summary()["today"]["provider_reported_turns"] == 1


def test_m03_m04_m05_proactive_compaction_eventbus_and_scoped_memory_endpoints(isolated_env):
    _, store, _ = isolated_env

    # M03a: Proactive 80% threshold triggers BEFORE 100% overflow when >= MEMORY_BATCH messages can compact
    # Default budget = 48,000 chars, max_messages = 40. 10 messages * 4,200 chars = 42,000 chars (87.5% < 100%, 10 < 40)
    messages = [{"role": "user", "content": f"消息 {i}：" + "A" * 4190} for i in range(10)]
    notices = []

    def on_compact(ev):
        # Must fire BEFORE write to store
        assert store.load_memory("proactive-cid") is None
        notices.append(ev)

    res = asyncio.run(refresh_memory(store, "proactive-cid", messages, None, on_compact=on_compact, threshold_ratio=0.80))
    assert res is not None and res["covers"] >= MEMORY_BATCH
    assert len(notices) == 1
    assert notices[0]["proactive"] is True
    assert notices[0]["originals_preserved"] is True
    assert notices[0]["start"] == 1 and notices[0]["end"] == res["covers"]
    assert notices[0]["keep"] == 10 - res["covers"]
    assert notices[0]["estimated_release_chars"] > 0

    # M03b: compact_memory with client != None respects explicit `end` parameter
    class DummySummaryClient:
        async def complete_text(self, prompt):
            return "## 用户要求与约束\n- 保留核心约束"

    msgs2 = [{"role": "user", "content": f"turn {i} content"} for i in range(12)]
    compacted = asyncio.run(compact_memory(store, "explicit-end", msgs2, client=DummySummaryClient(), keep_recent=8, end=5))
    assert compacted is not None
    assert compacted["covers"] == 5

    # M04: _emit_context_notice & account_context fallback truncation publish to BOTH _chat_progress and runtime.event_bus
    cid = "bus-notice-cid"
    web.runtime.event_bus.clear(cid)
    web._chat_progress.pop(cid, None)
    long_msgs = [{"role": "user", "content": f"turn {i} " + "x" * 2000} for i in range(20)]
    web.account_context(long_msgs, on_compact=lambda ev: web._emit_context_notice(cid, ev))
    sse_steps = web._chat_progress.get(cid, {}).get("steps", [])
    bus_events = web.runtime.event_bus.history(cid)
    assert any(s.get("type") == "context" and s.get("originals_preserved") is True and s.get("keep") for s in sse_steps)
    assert any(e["kind"] == "context" and e["payload"].get("originals_preserved") is True for e in bus_events)

    # M05: GET /api/chat/{cid}/memory enforces ScopedMemory when provider/model supplied & DELETE clears summary only
    key_a = policy.owner("codex", "model-a")
    key_b = policy.owner("codex", "model-b")
    mixed_rows = [
        {"role": "user", "content": "A secret note", "_origin": key_a},
        {"role": "assistant", "content": "A reply", "_origin": key_a},
        {"role": "user", "content": "B private prompt", "_origin": key_b},
    ]
    store.save("scoped-mem", mixed_rows)
    store.save_memory("scoped-mem", "## 用户要求与约束\n- A secret note\n- B private prompt", 3)
    client = TestClient(web.app)
    scoped_a = client.get("/api/chat/scoped-mem/memory", params={"provider": "codex", "model": "model-a"}).json()
    assert scoped_a["restricted"] is True
    assert "A secret note" in scoped_a["summary"]
    assert "B private prompt" not in scoped_a["summary"]

    del_resp = client.delete("/api/chat/scoped-mem/memory")
    assert del_resp.status_code == 200
    assert del_resp.json()["ok"] is True
    assert del_resp.json()["originals_preserved"] is True
    assert del_resp.json()["covers"] == 0
    assert store.load_memory("scoped-mem") is None
    # Original messages must remain intact
    assert len(store.load("scoped-mem")) == 3


def test_m06_constraints_pinned_and_preserved_in_memory_excerpt():
    msgs = [
        {"role": "user", "content": "必须保持 Python 3.10 兼容；禁止修改数据库表名"},
        {"role": "assistant", "content": "决定：采用渐进式迁移\n待办：补充集成测试"},
    ] + [{"role": "user", "content": f"普通讨论内容填充 {i} " + "z" * 120} for i in range(15)]

    summary = extractive_summary("", msgs)
    assert "- [source] User: 必须保持 Python 3.10 兼容" in summary
    assert "- [source] User: 禁止修改数据库表名" in summary
    assert "- [source] Assistant: 决定：采用渐进式迁移" in summary
    assert "- [source] Assistant: 待办：补充集成测试" in summary

    # Under tight truncation, _memory_excerpt prioritizes pinned `- [source]` lines over generic filler
    excerpt = _memory_excerpt(summary, 520)
    assert len(excerpt) <= 520
    assert "必须保持 Python 3.10 兼容" in excerpt
    assert "禁止修改数据库表名" in excerpt
    assert "采用渐进式迁移" in excerpt
    assert "补充集成测试" in excerpt


def test_m07_complete_file_stale_detection_and_user_prompt_preserved(isolated_env, monkeypatch):
    tmp_path, store, _ = isolated_env
    from ccode.office_suite import read_office_file

    # 1. host_file_read, host_folder_read, and office_read all call remember_file
    f_txt = tmp_path / "notes.txt"
    f_txt.write_text("v1 content", encoding="utf-8")
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "mod.py").write_text("x = 1\n", encoding="utf-8")
    f_csv = tmp_path / "table.csv"
    f_csv.write_text("a,b\n1,2\n", encoding="utf-8")

    reads = {}
    tok = policy.file_reads.set(reads)
    try:
        reg = ToolRegistry("http://127.0.0.1", Scope(allowed_hosts={"127.0.0.1"}), terminal_session_id="m07-test")
        r1 = reg._host_file_read(Action(tool="host_file_read", reason="read", path=str(f_txt)))
        assert r1.ok is True
        r2 = reg._host_folder_read(Action(tool="host_folder_read", reason="read dir", path=str(folder)))
        assert r2.ok is True
        read_office_file(str(f_csv))
    finally:
        policy.file_reads.reset(tok)

    assert str(f_txt.resolve()) in reads
    assert str((folder / "mod.py").resolve()) in reads
    assert str(f_csv.resolve()) in reads

    # 2. unchanged(..., root=None) verifies existence/non-symlink/size/sha256 instead of blindly returning False
    stamp = reads[str(f_txt.resolve())]
    assert policy.unchanged(str(f_txt.resolve()), stamp, None) is True
    assert policy.unchanged(str(f_txt.resolve()), stamp, str(tmp_path)) is True
    # Boundary check still enforced when root IS provided!
    other_root = tmp_path / "other_root"
    other_root.mkdir()
    assert policy.unchanged(str(f_txt.resolve()), stamp, str(other_root)) is False
    # Mutating file invalidates even when root=None
    f_txt.write_text("v2 edited!", encoding="utf-8")
    assert policy.unchanged(str(f_txt.resolve()), stamp, None) is False

    # 3. web.chat attaches _sources ONLY to assistant/tool/observation rows, NOT user prompt rows
    up_file = tmp_path / "uploaded.csv"
    up_file.write_text("col\n10\n", encoding="utf-8")
    fake_info = SimpleNamespace(id="fid-1", filename="uploaded.csv", file_path=up_file, size=up_file.stat().st_size, file_type="text/csv")
    monkeypatch.setitem(web.files, "fid-1", fake_info)

    class SimpleModel:
        async def complete_text(self, prompt):
            return "表格里的值是 10"

    monkeypatch.setattr(web, "create_llm", lambda **kw: SimpleModel())
    req = ChatRequest(
        message="请看上传表格里的数值",
        conversation_id="m07-chat",
        file_id="fid-1",
        use_tools=False,
        mode="ask",
        provider="custom",
        model="m1",
    )
    asyncio.run(web.chat(req))
    saved = store.load("m07-chat")
    assert saved[0]["role"] == "user"
    assert "_sources" not in saved[0]
    assert saved[1]["role"] == "assistant"
    assert str(up_file) in saved[1].get("_sources", {}) or str(up_file.resolve()) in saved[1].get("_sources", {})

    # Modify the uploaded file -> assistant row becomes stale/hidden, user's own prompt remains visible!
    up_file.write_text("col\n99\n", encoding="utf-8")
    key = policy.target_id(req)
    scoped, stale, restricted = policy.scoped_history(saved, key, "private", None)
    assert stale == ["uploaded.csv"] and restricted is True
    assert scoped[0]["role"] == "user" and "请看上传表格里的数值" in scoped[0]["content"]
    assert scoped[1].get("local_only") is True


def test_m09_m10_m11_memory_notes_crud_cjk_search_and_share_scope(isolated_env, monkeypatch):
    _, store, _ = isolated_env
    client = TestClient(web.app)

    # M09: GET /api/context/preferences + POST/PATCH/DELETE /api/context/memory/notes
    params = {"provider": "deepseek", "model": "deepseek-chat"}
    g0 = client.get("/api/context/preferences", params=params)
    assert g0.status_code == 200
    assert g0.json()["enabled"] is False
    assert g0.json()["notes"] == [] and g0.json()["note_items"] == []

    c1 = client.post("/api/context/memory/notes", json={**params, "text": "总是使用中文回答"})
    assert c1.status_code == 200
    note1 = c1.json()["note"]
    assert c1.json()["enabled"] is False  # Adding a note never flips default enabled=False
    assert c1.json()["notes"] == ["总是使用中文回答"]

    c2 = client.post("/api/context/memory/notes", json={**params, "text": "优先 pytest"})
    assert c2.status_code == 200
    assert len(c2.json()["note_items"]) == 2

    u1 = client.patch(f"/api/context/memory/notes/{note1['id']}", json={**params, "text": "回复简洁并用中文"})
    assert u1.status_code == 200
    assert u1.json()["notes"] == ["回复简洁并用中文", "优先 pytest"]

    d1 = client.delete(f"/api/context/memory/notes/{note1['id']}", params=params)
    assert d1.status_code == 200
    assert d1.json()["deleted"] == note1["id"]
    assert d1.json()["notes"] == ["优先 pytest"]

    # Deleting non-existent ID returns 404
    assert client.delete("/api/context/memory/notes/nonexistent", params=params).status_code == 404

    # M10: 1-2 char CJK search & saved memory summary search
    store.save("cjk-1", [
        {"role": "user", "content": "请检查接口权限校验"},
        {"role": "assistant", "content": "已完成核对"},
    ])
    store.save_memory("cjk-1", "## 已做修改与决定\n- 决定采用双写回滚方案", 1)

    # 2-char CJK query in both single-chat and global search
    r_local = store.search("cjk-1", "权限")
    assert r_local["total_matches"] == 1
    r_global = store.search_all("权限")
    assert r_global["total_matches"] == 1 and r_global["matches"][0]["cid"] == "cjk-1"

    # Saved summary hit when include_memories=True, omitted when include_memories=False
    r_mem_on = client.get("/api/chats/search", params={"q": "双写回滚", "include_memories": True}).json()
    assert r_mem_on["total_matches"] == 1
    assert r_mem_on["matches"][0]["type"] == "memory"
    r_mem_off = client.get("/api/chats/search", params={"q": "双写回滚", "include_memories": False}).json()
    assert r_mem_off["total_matches"] == 0

    r_single_mem = client.get("/api/chat/cjk-1/search", params={"q": "双写", "include_memories": True}).json()
    assert r_single_mem["total_matches"] == 1 and r_single_mem["matches"][0]["type"] == "memory"

    # M11: context_share="text" records shared_foreign_count and NEVER leaks tool, local_only, or attachment rows
    seen_ctx = []

    async def fake_codex(request, context, *args, **kwargs):
        seen_ctx.append(str(context))
        return "ok", {"prompt_tokens": 30, "completion_tokens": 10}

    monkeypatch.setattr(web.codex_provider, "generate", fake_codex)
    origin_other = policy.owner("custom", "other-model", "http://localhost")
    store.save("m11-share", [
        {"_origin": origin_other, "role": "user", "content": "plain-foreign-user"},
        {"_origin": origin_other, "role": "assistant", "content": "plain-foreign-assistant"},
        {"_origin": origin_other, "role": "tool", "content": "secret-tool-output"},
        {"_origin": origin_other, "role": "assistant", "content": "secret-local-only", "local_only": True},
        {"_origin": origin_other, "role": "user", "content": "secret-office-att", "_office_ids": ["f1"]},
        {"_origin": origin_other, "role": "user", "content": "secret-media-att", "_media_ids": ["m1"]},
    ])
    req = ChatRequest(
        message="继续分析",
        mode="ask",
        provider="codex",
        model="gpt-5-codex",
        conversation_id="m11-share",
        context_share="text",
    )
    res = asyncio.run(web.chat(req))
    assert res["context_share"] == "text"
    assert res["shared_foreign_count"] == 2
    assert res["telemetry"]["context_share"] == "text"
    assert res["telemetry"]["shared_foreign_count"] == 2
    ctx_str = seen_ctx[-1]
    assert "plain-foreign-user" in ctx_str and "plain-foreign-assistant" in ctx_str
    assert "secret-tool-output" not in ctx_str
    assert "secret-local-only" not in ctx_str
    assert "secret-office-att" not in ctx_str
    assert "secret-media-att" not in ctx_str


def test_ollama_loaded_window_replaces_cold_catalog_for_this_model_only(isolated_env, monkeypatch):
    url = "http://127.0.0.1:11434"
    model = "small-vl"
    key = policy.owner("ollama", model, url)
    policy.record_limit("ollama", model, {"context_length": 262144}, "ollama/show", url)
    llm._OLLAMA_MODELS_CACHE[url] = (0, [])
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.get.return_value = SimpleNamespace(status_code=200, json=lambda: {"models": [
        {"name": "other", "context_length": 8192},
        {"name": model + ":latest", "context_length": 4096},
    ]})
    monkeypatch.setattr(llm, "client_session", lambda *_: client)
    assert asyncio.run(llm.OllamaProvider.loaded_window(url + "/", model)) == 4096
    assert policy.limit_for(key, {}) == {"context_tokens": 4096, "context_source": "ollama/ps"}
    assert policy.limit_for(policy.owner("ollama", "other", url), {})["context_tokens"] is None
    assert url not in llm._OLLAMA_MODELS_CACHE


def test_ollama_loaded_window_unavailable_preserves_fallback(isolated_env, monkeypatch):
    url = "http://127.0.0.1:11434"
    model = "small-vl:4b"
    original = policy.record_limit("ollama", model, {"context_length": 65536}, "ollama/show", url)
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.get.side_effect = [
        asyncio.TimeoutError(),
        SimpleNamespace(status_code=404),
        SimpleNamespace(status_code=200, json=lambda: {"models": [{"name": "small-vl:2b", "context_length": 4096}]}),
        SimpleNamespace(status_code=200, json=lambda: {"models": [None, {"name": model, "context_length": 0}]}),
    ]
    monkeypatch.setattr(llm, "client_session", lambda *_: client)
    for _ in range(4):
        assert asyncio.run(llm.OllamaProvider.loaded_window(url, model)) is None
    assert policy.limit_for(policy.owner("ollama", model, url), {}) == original
