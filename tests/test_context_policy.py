import asyncio
import os

import pytest
from fastapi.testclient import TestClient

from ccode import context_policy as policy, web
from ccode.conversations import (ConversationStore, compact_memory, context_window,
                                 extractive_summary, model_context_budget, refresh_memory)


@pytest.fixture
def store(tmp_path, monkeypatch):
    db = ConversationStore(tmp_path / "context.db")
    monkeypatch.setattr(web, "conversation_store", db)
    monkeypatch.setattr(web, "conversations", {})
    monkeypatch.setattr(policy, "_limits", {})
    return db


def test_window_sources_and_model_endpoint_isolation(store):
    direct = policy.ModelTarget(provider="openai", model="gpt-4o")
    assert policy.limit_for(policy.target_id(direct), {}, direct)["context_tokens"] == 128000
    custom = policy.ModelTarget(provider="custom", model="gpt-4o")
    assert policy.limit_for(policy.target_id(custom), {}, custom)["context_tokens"] is None
    a = policy.owner("ollama", "tiny", "http://localhost:9001")
    b = policy.owner("ollama", "tiny", "http://localhost:9002")
    data = {"model_info": {"general.architecture": "llama", "llama.context_length": 131072}}
    policy.record_limit("ollama", "tiny", data, "ollama/show", "http://localhost:9001/")
    assert policy.limit_for(a, {})["context_tokens"] == 131072
    assert not policy.limit_for(b, {})["context_tokens"]
    policy.record_limit("ollama", "tiny", {"context_length": 4096}, "ollama/ps", "http://localhost:9001")
    assert policy.limit_for(a, {}) == {"context_tokens": 4096, "context_source": "ollama/ps"}
    assert not policy.record_limit("openai", "fake", {"max_output_tokens": 1000}, "models")
    assert not policy.record_limit("openai", "fake", {"context_window": -1}, "models")
    token = policy.active_limit.set(1024)
    try:
        assert model_context_budget("gpt-5")[0] == 1536
        assert len(context_window([{"content": "x"*9000}])[0]["content"]) == 1536
    finally:
        policy.active_limit.reset(token)


def test_legacy_history_needs_explicit_text_permission_and_local_only_never_in_summary(store):
    rows = [{"role": "user", "content": "legacy"}, {"role": "assistant", "content": "secret", "local_only": True}]
    store.save("old", rows)
    for mode in ("private", "text"):
        scoped, _, restricted = policy.scoped_history(store.open_history("old"), "key", mode, None)
        assert restricted
        assert ("legacy" in str(scoped)) == (mode == "text")
        assert "secret" not in extractive_summary("", scoped)


def test_compacted_original_not_resent_and_notes_removed(store, monkeypatch):
    prompts = []
    class Model:
        async def complete_text(self, prompt):
            prompts.append(prompt)
            return "OK"
    monkeypatch.setattr(web, "create_llm", lambda **kw: Model())
    req = web.ChatRequest(message="continue", conversation_id="compacted", use_tools=False)
    key = policy.target_id(req)
    store.save("compacted", [{"role": "user", "content": "raw-only", "_origin": key},
                             {"role": "assistant", "content": "recent", "_origin": key}])
    store.save_memory("compacted", "earlier summary", 1)
    asyncio.run(web.chat(req))
    assert "earlier summary" in prompts[-1] and "recent" in prompts[-1]
    assert "raw-only" not in prompts[-1]
    assert store.load("compacted")[0]["content"] == "raw-only"


def test_preview_is_read_only_exact_and_detects_changes(store):
    stored = [{"role": "user", "content": str(i) + "x"*800,
               "_origin": policy.owner("custom", "same")} for i in range(20)]
    store.save("preview", stored)
    url = "/api/chat/preview/memory/"
    body = {"provider": "custom", "model": "same", "keep_recent": 4}
    client = TestClient(web.app)
    preview = client.post(url + "preview", json=body).json()
    assert not store.load_memory("preview")
    assert preview["plan"]["start"] == 1 and preview["plan"]["end"] == 16
    assert preview["plan"]["keep"] == 4 and preview["plan"]["released_chars"] > 0
    assert client.post(url+"compact", json=dict(body, preview_id="old")).status_code == 409
    confirmed = client.post(url+"compact", json=dict(body, preview_id=preview["preview_id"])).json()
    assert confirmed["covers"] == 16 and confirmed["in_window"] == 4
    assert not confirmed["plan"]["start"] and store.load("preview") == stored
    assert client.post(url+"compact", json=dict(body, preview_id=preview["preview_id"])).status_code == 409
    assert sum(len(m["content"]) for m in stored[:16]) - len(confirmed["summary"]) == preview["plan"]["released_chars"]


def test_compaction_bounds_model_view_without_losing_pinned_history(store):
    from ccode.conversations import compression_plan, memory_prompt

    rows = [{"role": "user", "content": f"待办：检查模块{i} " + "x"*160} for i in range(50)]
    token = policy.active_limit.set(1024)
    try:
        plan = compression_plan(store, "big", rows, 2)
        saved = asyncio.run(compact_memory(store, "big", rows, keep_recent=2))
        raw = sum(len(m["content"]) for m in rows[:plan["end"]])
        prompt = memory_prompt(saved)
        assert plan["excerpted"] and plan["summary"] in prompt
        assert plan["net_chars"] == raw - len(prompt) > 0
        assert len(prompt) <= 768 and "Partial memory" in prompt
        assert all(m["content"] in saved["summary"] for m in rows[:plan["end"]])
        prompts = []

        class Model:
            async def complete_text(self, prompt):
                prompts.append(prompt)
                return "new summary"

        auto = asyncio.run(refresh_memory(store, "auto", rows, Model()))
        assert len(prompts) == 1 and len(prompts[0]) <= 1536
        assert len(memory_prompt(auto)) <= 768
        assert all(m["content"] in auto["summary"] for m in rows[:auto["covers"]])
    finally:
        policy.active_limit.reset(token)


def test_non_saving_preview_cannot_overwrite_history(store):
    rows = [{"role": "user", "content": "hi", "_origin": policy.owner("custom", "small")}] * 4
    store.save("small", rows)
    body = {"provider": "custom", "model": "small", "keep_recent": 2}
    client = TestClient(web.app)
    url = "/api/chat/small/memory/"
    data = client.post(url + "preview", json=body).json()
    assert data["plan"]["net_chars"] < 0
    assert client.post(url + "compact", json=dict(body, preview_id=data["preview_id"])).status_code == 409
    assert not store.load_memory("small") and store.load("small") == rows


def test_structured_evidence_survives_repeated_compaction_and_overflow(store):
    history = [{"role": "assistant", "content": f"决定：采用选项 {i}\n- [ ] 检查任务 {i} " + "a"*300}
               for i in range(55)]
    history.insert(5, {"role": "user", "content": "待办：secret-private", "local_only": True})
    asyncio.run(compact_memory(store, "pins", history[:18], keep_recent=3))
    asyncio.run(refresh_memory(store, "pins", history, None))
    result = asyncio.run(compact_memory(store, "pins", history, keep_recent=2))
    assert "secret-private" not in result["summary"]
    for msg in history[:-2]:
        if not msg.get("local_only"):
            assert all(line in result["summary"] for line in msg["content"].splitlines())


def test_file_reads_and_summary_invalidated_on_change_delete_and_root_switch(store, tmp_path):
    from ccode.project_files import read_project_file, project_root
    file = tmp_path / "a.txt"
    file.write_text("before")
    old = file.stat()
    reads = {}
    root_token = project_root.set(tmp_path)
    reads_token = policy.file_reads.set(reads)
    try:
        read_project_file("a.txt")
    finally:
        policy.file_reads.reset(reads_token)
        project_root.reset(root_token)
    entry = {"role": "assistant", "content": "obsolete", "_sources": reads, "_origin": "k"}
    store.save("files", [entry])
    store.save_memory("files", "obsolete", 1)
    assert not policy.scoped_history([entry], "k", "private", tmp_path)[1]
    file.write_text("edited")
    os.utime(file, ns=(old.st_atime_ns, old.st_mtime_ns))
    for root in (tmp_path, tmp_path / "other", None):
        rows, stale, restricted = policy.scoped_history(store.open_history("files"), "k", "private", root)
        assert stale == ["a.txt"] and restricted and not context_window(rows)
        assert "obsolete" not in str(policy.ScopedMemory(store, rows, restricted).load_memory("files"))
    file.unlink()
    assert policy.scoped_history([entry], "k", "private", tmp_path)[1]


def test_switch_default_private_explicit_text_never_tools_or_local(store, monkeypatch):
    seen = []
    async def generate(request, context, *args, **kwargs):
        seen.append(str(context))
        return "ok", {}
    monkeypatch.setattr(web.codex_provider, "generate", generate)
    cid = "scope-chat"
    origin = policy.owner("custom", "a", "http://localhost")
    store.save(cid, [{"_origin": origin, "role": "user", "content": "first-user"},
                     {"_origin": origin, "role": "assistant", "content": "private-event", "local_only": True},
                     {"_origin": origin, "role": "tool", "content": "private-tool"},
                     {"_origin": origin, "role": "assistant", "content": "older-answer"}])
    store.save_memory(cid, "secret from old summary", 3)
    req = web.ChatRequest(message="new question", mode="ask", provider="codex", model="b", conversation_id=cid)
    for sharing in ["private", "text", "private"]:
        asyncio.run(web.chat(req.model_copy(update={"context_share": sharing})))
        web.conversations.pop(cid)
    assert all("secret from old" not in s and "private-tool" not in s and "private-event" not in s for s in seen)
    assert ["first-user" in s for s in seen] == [False, True, False]
    assert ["older-answer" in s for s in seen] == [False, True, False]


def test_notes_default_off_manage_scope_delete_and_injection(store, monkeypatch):
    seen = []
    async def generate(request, context, *args, **kwargs):
        seen.append(str(context))
        return "ok", {}
    monkeypatch.setattr(web.codex_provider, "generate", generate)
    client = TestClient(web.app)
    target = {"provider": "codex", "model": "demo"}
    url = "/api/context/preferences"
    assert not client.post("/api/chat/notes/memory/preview", json=target).json()["preferences"]["enabled"]
    for enabled in (False, True):
        assert client.post(url, json=dict(target, enabled=enabled, notes=["pref-123"], window_tokens=65536)).is_success
        req = web.ChatRequest(**target, message="test", mode="ask", conversation_id=f"notes-{enabled}")
        asyncio.run(web.chat(req))
    assert "pref-123" not in seen[0] and "pref-123" in seen[1]
    assert "pref-123" not in str(store.load("notes-True"))
    other = client.post("/api/chat/notes/memory/preview", json=target, headers={"x-ccode-profile":"2"}).json()
    assert not other["preferences"]["notes"] and not other["context_tokens"]
    assert client.post(url, json=dict(target, notes=[])).json()["notes"] == []
    assert client.post(url, json=dict(target, notes=["a"*4001])).status_code == 400


def test_child_model_cannot_inherit_parent_memory_or_grant(monkeypatch):
    from types import SimpleNamespace
    parent = web.ChatRequest(message="parent", conversation_id="p", context_share="text", media_ids=["pic"])
    parent._memory_extra = "private"
    parent._media_bundle = object()
    parent._resume_context = "old checkpoint"
    record = SimpleNamespace(subagent_type="coder", subagent_id="child", sandbox_mode="workspace",
                             workspace_root=None)
    async def turn(request, **kwargs):
        assert request.context_share == "private" and not request._memory_extra
        assert not request._resume_context and not request._media_bundle and not request.media_ids
        assert policy.file_reads.get() is None and policy.active_limit.get() is None
        return {"response": "ok"}
    monkeypatch.setattr(web, "run_chat_turn", turn)
    async def scenario():
        policy.file_reads.set({})
        policy.active_limit.set(4096)
        assert (await web._run_subagent_turn(record, "child goal", parent))["response"] == "ok"
        assert parent._memory_extra == "private" and parent.media_ids == ["pic"]
        assert policy.active_limit.get() == 4096 and policy.file_reads.get() == {}
    asyncio.run(scenario())


def test_private_turns_do_not_evict_or_summarize_visible_history(store):
    from ccode.conversations import compression_plan, overflow_count

    key = policy.owner("custom", "a")
    mine = [{"role": "user", "content": "goal", "_origin": key},
            {"role": "assistant", "content": "noted", "_origin": key}]
    other = [{"role": "user", "content": "private-B", "_origin": policy.owner("custom", "b")}] * 40
    store.save("mixed", mine + other)
    raw = store.open_history("mixed")
    rows, _, restricted = policy.scoped_history(raw, key, "private", None)
    scoped = policy.ScopedMemory(store, rows, restricted, raw)
    assert [m["content"] for m in context_window(rows)] == ["goal", "noted"]
    for history in (rows, rows[2:], rows[2:] + mine):
        assert overflow_count(history) == 0
        assert asyncio.run(refresh_memory(scoped, "mixed", history, None)) is None
        plan = compression_plan(scoped, "mixed", history, keep_recent=2)
        assert not plan["start"] and plan["end"] == 0
    assert not store.load_memory("mixed")


def test_hidden_rows_do_not_age_tools_or_spend_window_budget(store):
    from ccode.conversations import overflow_count

    tool = {"role": "tool", "content": "T" * 3000}
    hidden = {"role": "assistant", "content": "local", "local_only": True}
    visible = {"role": "user", "content": "OK"}
    store.save("paged", [visible, tool] + [hidden] * 135 + [visible])
    rows = store.open_history("paged")
    assert context_window(rows, max_messages=2) == [tool, visible]
    assert context_window(rows, max_messages=0) == []
    assert context_window(rows, budget=3002) == [tool, visible]
    assert overflow_count(rows, budget=3002) == 1
    assert overflow_count(rows, budget=2) == 2
    assert context_window([tool] + [visible] * 4)[0]["content"] != tool["content"]


def test_private_compaction_keeps_visible_tail_at_original_offsets(store):
    target = {"provider": "custom", "model": "a", "keep_recent": 2}
    key = policy.owner("custom", "a")
    visible = [{"role": "user", "content": str(i) + "x" * 900, "_origin": key} for i in range(3)]
    hidden = {"role": "assistant", "content": "private-B", "_origin": policy.owner("custom", "b")}
    stored = [hidden, visible[0], hidden, visible[1], hidden, visible[2], hidden]
    store.save("offsets", stored)
    client = TestClient(web.app)
    url = "/api/chat/offsets/memory/"
    preview = client.post(url + "preview", json=target).json()
    assert preview["plan"]["end"] == 2 and preview["plan"]["keep"] == 2
    result = client.post(url + "compact", json=dict(target, preview_id=preview["preview_id"]))
    assert result.status_code == 200
    status = result.json()
    assert status["covers"] == 2 and status["in_window"] == 2
    assert "private-B" not in status["summary"] and not status["plan"]["start"]
    assert store.load("offsets") == stored


@pytest.mark.parametrize("limit", [None, 65536])
def test_account_context_matches_visible_preview_after_long_model_switch(store, limit):
    from ccode.conversations import compression_plan

    key = policy.owner("codex", "A")
    mine = [{"_origin": key, "role": "user", "content": "keep original"},
            {"_origin": key, "role": "assistant", "content": "keep answer"}]
    hidden = [{"_origin": policy.owner("codex", "B"), "role": "user", "content": "B only"}] * 180
    store.save("switched", mine + hidden)
    history = store.open_history("switched")
    rows, _, restricted = policy.scoped_history(history, key, "private", None)
    scoped = policy.ScopedMemory(store, rows, restricted, history)
    token = policy.active_limit.set(limit)
    try:
        plan = compression_plan(scoped, "switched", rows)
        assert not plan["start"] and plan["keep"] == 2
        assert web.account_context(rows) == context_window(rows) == rows[:2]
    finally:
        policy.active_limit.reset(token)


@pytest.mark.parametrize("provider", ["codex", "antigravity", "claude"])
def test_account_usage_is_private_read_only_and_respects_model_budget(store, provider):
    target = {"provider": provider, "model": "A"}
    key = policy.owner(provider, "A")
    policy.record_limit(provider, "A", {"context_window": 4096}, "test")
    rows = [{"role": "user", "content": "goal", "_origin": key},
            {"role": "assistant", "content": "noted", "_origin": key},
            {"role": "assistant", "content": "local", "local_only": True, "_origin": key},
            {"role": "user", "content": "old", "_origin": key, "_sources": {"missing": None}},
            {"role": "user", "content": "legacy"}]
    rows += [{"role": "user", "content": "x"*1200, "_origin": policy.owner(provider, "B")}] * 40
    store.save("mixed", rows)
    url = "/api/chat/mixed/history-usage"
    client = TestClient(web.app)
    usage = client.get(url, params=target).json()
    assert (usage["context_messages"], usage["context_chars"], usage["context_budget"]) == (2, 9, 6144)
    assert not usage["context_compacted"] and usage["context_tokens"] == 4096
    other = client.get(url, params=target, headers={"X-Ccode-Profile": "2"}).json()
    assert other["context_messages"] == other["context_chars"] == 0
    assert not other["context_compacted"] and other["context_tokens"] is None
    assert store.load("mixed") == rows and not store.load_memory("mixed")


def test_account_usage_counts_saved_memory_once(store):
    from ccode.conversations import memory_prompt

    target = {"provider": "codex", "model": "demo"}
    key = policy.owner("codex", "demo")
    rows = [{"role": "user", "content": "x"*4000, "_origin": key},
            {"role": "assistant", "content": "recent", "_origin": key}]
    store.save("condensed", rows)
    store.save_memory("condensed", "short summary", 1)
    saved = store.load_memory("condensed")
    usage = TestClient(web.app).get("/api/chat/condensed/history-usage", params=target).json()
    assert usage["context_chars"] == len(memory_prompt(saved)) + len("recent")
    assert usage["context_compacted"] and store.load_memory("condensed") == saved


@pytest.mark.parametrize("sharing", ["private", "text"])
def test_account_usage_live_matches_restore_after_turn(store, monkeypatch, sharing):
    async def generate(request, context, *args, **kwargs):
        assert ("foreign" in str(context)) == (sharing == "text")
        return "ok", {}

    monkeypatch.setattr(web.codex_provider, "generate", generate)
    store.save("grant", [{"role": "user", "content": "foreign", "_origin": policy.owner("codex", "B")}])
    target = {"provider": "codex", "model": "A"}
    req = web.ChatRequest(**target, conversation_id="grant", mode="ask", message="hi", context_share=sharing)
    live = asyncio.run(web.chat(req))["telemetry"]
    restored = TestClient(web.app).get("/api/chat/grant/history-usage", params=target).json()
    for data in (live, restored):
        assert (data["context_chars"], data["context_messages"]) == (4, 2)
        assert not data["context_compacted"]


def test_compaction_notification_precedes_write_and_excludes_text(store):
    messages = [{"role": "user", "content": "private text " * 70} for _ in range(60)]
    notices = []

    def notify(event):
        assert not store.load_memory("notify")
        assert "private" not in str(event)
        notices.append(event)

    result = asyncio.run(refresh_memory(store, "notify", messages, None, on_compact=notify))
    assert len(notices) == 1
    assert notices[0]["start"] == 1 and notices[0]["end"] == result["covers"]
    assert notices[0]["estimated_release_chars"] > 0
    assert len(messages) == 60


def test_catalog_routing_is_scoped_and_expires(monkeypatch):
    monkeypatch.setattr(policy, "_capabilities", {})
    body = web.CollaborationBody(conversation_id="c", prompt="plan", provider="codex",
                                candidates=["vision-mini", "coder", "verified"], model="base")
    policy.record_limit("codex", "verified", {"capabilities": {
        "tools": True, "search": True, "thinking": True, "vision": True}}, "codex/catalog")
    assert set(body.routed_models().values()) == {"verified"}
    body.provider = "claude"
    assert body.routed_models()["browser"] == "vision-mini"
    body.provider = "codex"
    key = policy.owner("codex", "verified")
    policy._capabilities[key] = (0, policy._capabilities[key][1])
    assert body.routed_models()["coder"] == "coder"
