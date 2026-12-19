"""Long-form conversations: rolling memory, context truncation and branching."""
import asyncio

from ccode.conversations import (MEMORY_BATCH, MEMORY_MARKER, ConversationStore, context_window,
                                 extractive_summary, fork_cut, memory_prompt, overflow_count,
                                 refresh_memory)


def _history(turns, secret_turn=0, secret="violet-77"):
    messages = []
    for i in range(turns):
        text = f"第 {i} 轮问题：请帮我看看模块 m{i}"
        if i == secret_turn:
            text = f"请记住暗号 {secret}，以后会问你"
        messages.append({"role": "user", "content": text})
        messages.append({"role": "assistant", "content": f"好的，第 {i} 轮已处理。"})
    return messages


class SummaryModel:
    def __init__(self, reply=None, fail=False):
        self.prompts = []
        self.reply = reply
        self.fail = fail

    async def complete_text(self, prompt):
        self.prompts.append(prompt)
        if self.fail:
            raise RuntimeError("model offline")
        if self.reply is not None:
            return self.reply
        return "- 用户暗号: violet-77" if "violet-77" in prompt else "- 早期讨论了模块"


def test_context_window_drops_old_turns_and_overflow_is_counted():
    messages = _history(120)
    window = context_window(messages)
    assert len(window) == 40
    assert overflow_count(messages) == 200
    assert all("violet-77" not in m["content"] for m in window)


def test_refresh_memory_summarizes_overflow_then_batches(tmp_path):
    store = ConversationStore(tmp_path / "c.sqlite3")
    messages = _history(30)            # 60 messages -> 20 overflow
    model = SummaryModel()
    memory = asyncio.run(refresh_memory(store, "cid", messages, model))
    assert memory["covers"] == 20
    assert "violet-77" in memory["summary"]
    assert "用户要求与约束" in memory["summary"]
    assert model.prompts[0].startswith(MEMORY_MARKER)
    assert "violet-77" in model.prompts[0]
    assert "violet-77" in memory_prompt(memory)

    # Fewer than MEMORY_BATCH new overflow messages: reuse, no extra model call.
    messages += _history(1, secret_turn=-1)
    asyncio.run(refresh_memory(store, "cid", messages, model))
    assert len(model.prompts) == 1

    # Enough new overflow: incremental update carries the previous summary.
    messages += _history(MEMORY_BATCH, secret_turn=-1)
    memory = asyncio.run(refresh_memory(store, "cid", messages, model))
    assert len(model.prompts) == 2
    assert "violet-77" in model.prompts[1]       # previous summary is fed back
    assert memory["covers"] == overflow_count(messages)


def test_short_conversation_has_no_memory_and_no_model_call(tmp_path):
    store = ConversationStore(tmp_path / "c.sqlite3")
    model = SummaryModel()
    assert asyncio.run(refresh_memory(store, "cid", _history(10), model)) is None
    assert model.prompts == []
    assert memory_prompt(None) == ""


def test_memory_falls_back_to_extractive_summary_when_model_fails(tmp_path):
    store = ConversationStore(tmp_path / "c.sqlite3")
    memory = asyncio.run(refresh_memory(store, "cid", _history(30), SummaryModel(fail=True)))
    assert memory["covers"] == 20
    assert "violet-77" in memory["summary"]
    assert store.load_memory("cid")["summary"] == memory["summary"]
    assert len(extractive_summary("x" * 5000, _history(3))) <= 2400


def test_stale_memory_is_reset_after_history_shrinks(tmp_path):
    store = ConversationStore(tmp_path / "c.sqlite3")
    store.save_memory("cid", "old facts", 500)
    assert asyncio.run(refresh_memory(store, "cid", _history(5), SummaryModel())) is None
    assert store.load_memory("cid") is None


def test_fork_cut_matches_text_and_disambiguates_duplicates():
    messages = [
        {"role": "user", "content": "继续"}, {"role": "assistant", "content": "a"},
        {"role": "user", "content": "改成递归"}, {"role": "assistant", "content": "b"},
        {"role": "observation", "content": "tool"},
        {"role": "user", "content": "继续"}, {"role": "assistant", "content": "c"},
    ]
    assert fork_cut(messages, "改成递归") == 2
    assert fork_cut(messages, "继续", same_after=0) == 5      # latest occurrence
    assert fork_cut(messages, "继续", same_after=1) == 0
    assert fork_cut(messages, "not present", user_from_end=2) == 2
    assert fork_cut(messages, "not present") == len(messages)


def test_long_conversation_recall_through_chat_endpoint(monkeypatch):
    from ccode import web
    cid = "longform-recall"
    web.conversations[cid] = _history(60)                      # 120 messages
    for row in web.conversations[cid]:
        row["_origin"] = web.policy.target_id(web.ChatRequest(message="fixture"))
    web.conversation_store.save(cid, web.conversations[cid])
    web.conversation_store.clear_memory(cid)
    prompts = []

    class Model:
        async def complete_text(self, prompt):
            prompts.append(prompt)
            if prompt.startswith(MEMORY_MARKER):
                return "- 用户要求记住暗号 violet-77" if "violet-77" in prompt else "- 讨论了很多模块"
            return "你之前告诉我的暗号是 violet-77。" if "violet-77" in prompt else "我不记得了。"

    monkeypatch.setattr(web, "create_llm", lambda **kw: Model())
    result = asyncio.run(web.chat(web.ChatRequest(message="我最开始告诉你的暗号是什么？",
                                                  conversation_id=cid, use_tools=False)))
    assert "violet-77" in result["response"]
    assert any(p.startswith(MEMORY_MARKER) for p in prompts)
    chat_prompt = [p for p in prompts if not p.startswith(MEMORY_MARKER)][-1]
    assert "Earlier conversation memory" in chat_prompt
    assert result["memory"]["covers"] > 0
    assert result["memory"]["total"] == 122
    status = asyncio.run(web.chat_memory(cid))
    assert "violet-77" in status["summary"]


def test_fork_endpoint_copies_prefix_and_memory(monkeypatch):
    from ccode import web
    cid = "longform-fork"
    history = _history(30)
    web.conversations[cid] = history
    web.conversation_store.save(cid, history)
    web.conversation_store.save_memory(cid, "- 早期摘要", 10)
    target = history[40]["content"]                            # 21st user message
    result = asyncio.run(web.fork_chat(cid, web.ForkRequest(new_id="longform-fork-b", user_text=target)))
    assert result["conversation_id"] == "longform-fork-b"
    assert result["kept"] == 40
    assert web.conversation_store.load("longform-fork-b") == history[:40]
    assert web.conversation_store.load_memory("longform-fork-b") == {"summary": "- 早期摘要", "covers": 10}
    assert web.conversation_store.load(cid) == history       # source untouched

    early = asyncio.run(web.fork_chat(cid, web.ForkRequest(new_id="longform-fork-c", user_text=history[4]["content"])))
    assert early["kept"] == 4
    assert web.conversation_store.load_memory("longform-fork-c") is None


def test_fallback_preserves_early_constraints_across_many_updates():
    summary = extractive_summary('', [{'role': 'user', 'content': '必须保留 public API；不要更换数据库'}])
    for i in range(100):
        summary = extractive_summary(summary, [
            {'role': 'user', 'content': f'处理模块 {i}'},
            {'role': 'assistant', 'content': f'已修改模块 {i}；待办：检查边界条件'},
            {'role': 'observation', 'content': f'pytest 模块 {i} 通过'},
        ])
    assert '必须保留 public API' in summary
    assert '不要更换数据库' in summary
    assert '处理模块 99' in summary
    assert '待办与未解决问题' in summary and '验证结果与工具证据' in summary
    assert len(summary) <= 2400


def test_overflow_between_summary_batches_is_visible_without_model_call(tmp_path):
    store = ConversationStore(tmp_path / 'memory.sqlite3')
    model = SummaryModel()
    messages = _history(30)
    asyncio.run(refresh_memory(store, 'gap', messages, model))
    messages[20]['content'] = '新增要求：输出必须采用 CSV'
    messages.extend(_history(1, secret_turn=-1))
    memory = asyncio.run(refresh_memory(store, 'gap', messages, model))
    assert len(model.prompts) == 1
    assert '输出必须采用 CSV' in memory_prompt(memory)
    assert memory['covers'] == overflow_count(messages)
    assert store.load_memory('gap')['covers'] == 20


def test_model_rewrite_cannot_erase_source_constraints(tmp_path):
    store = ConversationStore(tmp_path / 'rewrite.sqlite3')
    messages = _history(30)
    messages[0]['content'] = '要求：必须兼容 Python 3.10，保留旧 CLI'
    memory = asyncio.run(refresh_memory(store, 'rewrite', messages, SummaryModel(reply='只讨论了新功能，其他内容略。')))
    assert '必须兼容 Python 3.10' in memory['summary']
    assert '保留旧 CLI' in memory['summary']


def test_full_history_search_export_remaining_and_manual_compact(tmp_path):
    from ccode.conversations import compact_memory

    store = ConversationStore(tmp_path / 'full.sqlite3')
    messages = _history(15, secret_turn=2, secret='BLUE-ORBIT-742')
    store.save('cid-long', messages)

    # 1. History pagination reports exact remaining visible message count
    page = store.history('cid-long', limit=10)
    assert page['has_more'] is True
    assert page['remaining'] == 20
    assert page['total'] == 30

    # 2. Full-history search finds early turns outside the latest UI page (CJK + ASCII)
    found = store.search('cid-long', 'blue-orbit-742')
    assert found['total_matches'] == 1
    assert found['matches'][0]['type'] == 'user'
    assert 'BLUE-ORBIT-742' in found['matches'][0]['snippet']

    # 3. Manual compaction works before reaching 48k overflow
    compacted = asyncio.run(compact_memory(store, 'cid-long', messages, keep_recent=6))
    assert compacted is not None
    assert compacted['covers'] == 24
    assert 'BLUE-ORBIT-742' in compacted['summary']

    # 4. Full Markdown export includes all 30 messages + rolling memory summary
    exported = store.export_markdown('cid-long', title='长对话测试', lang='zh')
    assert exported['count'] == 30
    assert '# 长对话测试' in exported['markdown']
    assert '对话记忆摘要' in exported['markdown']
    assert 'BLUE-ORBIT-742' in exported['markdown']
    assert '第 14 轮' in exported['markdown']


def test_model_aware_context_window_tool_trimming_and_global_search(tmp_path):
    from ccode.conversations import model_context_budget

    # 1. Unknown deployment aliases must not imply different windows.
    from ccode.context_policy import active_limit
    baseline = model_context_budget(None)
    for alias in ('claude-sonnet-4', 'qwen2.5:7b', 'gpt-4o', 'tinyllama', 'my-gpt-5'):
        assert model_context_budget(alias, 'custom') == baseline
    token = active_limit.set(128000)
    try:
        assert model_context_budget('tinyllama', 'custom')[0] > baseline[0]
    finally:
        active_limit.reset(token)

    # 2. Old huge tool output is compacted instead of evicting real user requirements
    msgs = [
        {'role': 'user', 'content': '核心约束：必须保留旧版 API 兼容'},
        {'role': 'observation', 'content': 'HEADER-START ' + ('noise ' * 3000) + ' FOOTER-END'},
        {'role': 'assistant', 'content': '收到，已检查。'},
        {'role': 'user', 'content': '继续第二步'},
        {'role': 'assistant', 'content': '正在处理第二步'},
        {'role': 'user', 'content': '继续第三步'},
        {'role': 'assistant', 'content': '已完成第三步'},
    ]
    win = context_window(msgs, budget=6000)
    assert any('核心约束：必须保留旧版 API 兼容' in m['content'] for m in win)
    obs = next(m['content'] for m in win if m['role'] == 'observation')
    assert '已压缩' in obs and 'HEADER-START' in obs and 'FOOTER-END' in obs

    # 3. Cross-conversation global search finds matches across multiple saved threads
    store = ConversationStore(tmp_path / 'global_search.sqlite3')
    store.save('conv-alpha', [
        {'role': 'user', 'content': '排查 Redis 连接池超时'},
        {'role': 'assistant', 'content': '建议检查 max_connections 和 socket_timeout=5'},
    ])
    store.save('conv-beta', [
        {'role': 'user', 'content': '配置 Windows ConPTY 终端'},
        {'role': 'assistant', 'content': '已在 socket_timeout=5 后增加重连逻辑'},
    ])
    res = store.search_all('socket_timeout')
    assert res['total_matches'] == 2
    cids = {m['cid'] for m in res['matches']}
    assert cids == {'conv-alpha', 'conv-beta'}
    assert all(m['title'] for m in res['matches'])


def test_fts5_trigram_syncs_append_fork_delete_and_cjk_queries(tmp_path):
    store = ConversationStore(tmp_path / 'fts.sqlite3')
    store.append('c1', [
        {'role': 'user', 'content': '请排查 Windows 连接池泄漏问题'},
        {'role': 'assistant', 'content': '已发现 ConnectionPool 未释放句柄'},
    ])
    assert store._fts_ready is True
    # CJK 3-char substring hits FTS5 trigram index
    cjk_hits = store.search_all('连接池')
    assert cjk_hits['total_matches'] == 1
    assert cjk_hits['matches'][0]['cid'] == 'c1'

    # Fork inherits FTS entries cleanly
    store.fork('c1', 'c2', 2)
    fork_hits = store.search_all('ConnectionPool')
    assert {m['cid'] for m in fork_hits['matches']} == {'c1', 'c2'}

    # Delete removes FTS entries cleanly (no stale ghost hits)
    store.delete('c1')
    after_del = store.search_all('ConnectionPool')
    assert [m['cid'] for m in after_del['matches']] == ['c2']

    # Re-opening store triggers zero-loss persistence on existing FTS5 DB
    reopened = ConversationStore(tmp_path / 'fts.sqlite3')
    assert reopened.search('c2', '连接池')['total_matches'] == 1


def test_chat_modes_plan_readonly_and_reasoning_events(monkeypatch):
    import pytest
    from pydantic import ValidationError
    from ccode import web
    from ccode.api_models import ChatRequest

    # 1. ChatRequest mode validation
    assert ChatRequest(message="hi").mode == "agent"
    assert ChatRequest(message="plan", mode="plan").mode == "plan"
    assert ChatRequest(message="explain", mode="ask").mode == "ask"
    with pytest.raises(ValidationError):
        ChatRequest(message="bad", mode="invalid")

    # 2. Plan mode strips mutating tools, preserves read-only inspection, and emits reasoning step
    seen_tools = []
    seen_systems = []

    class PlanModel:
        async def chat_tools(self, messages, tools, **_kw):
            seen_tools.append([t["function"]["name"] for t in tools])
            seen_systems.append(messages[0]["content"])
            return {
                "content": "1. 读取配置\n2. 补充单元测试",
                "reasoning_content": "先确认只读规划模式不改文件，再整理实施步骤。",
                "tool_calls": [],
            }

    monkeypatch.setattr(web, "create_llm", lambda **kw: PlanModel())
    result = asyncio.run(web.chat(ChatRequest(
        message="帮我规划重构方案",
        conversation_id="plan-mode-test",
        use_tools=True,
        mode="plan",
    )))
    assert result["mode"] == "plan"
    assert seen_tools, "expected native chat_tools invocation in plan mode"
    assert "terminal_run" not in seen_tools[0]
    assert "project_file_write" not in seen_tools[0]
    assert "project_file_patch" not in seen_tools[0]
    assert "Plan Mode" in seen_systems[0]
    assert any(s.get("type") == "reasoning" for s in result["steps"])

    # 2b. Mid-turn steering emits a visible steer event in timeline steps
    from ccode import chat_agent

    class SteerModel:
        def __init__(self):
            self.calls = 0

        async def complete_text(self, prompt):
            self.calls += 1
            if self.calls == 1:
                chat_agent._chat_steering.setdefault("steer-mode-test", []).append("改用浅色主题验证")
                return "旧草稿"
            return "已按中途引导补充浅色主题验证。"

    monkeypatch.setattr(web, "create_llm", lambda **kw: SteerModel())
    steer_res = asyncio.run(web.chat(ChatRequest(
        message="写一份测试清单",
        conversation_id="steer-mode-test",
        use_tools=False,
        mode="ask",
    )))
    assert any(s.get("type") == "steer" and "浅色主题" in s.get("summary", "") for s in steer_res["steps"])
    assert "浅色主题验证" in steer_res["response"]

    # 3. Ask mode runs direct conversation without invoking tools
    ask_calls = []

    class AskModel:
        async def complete_text(self, prompt):
            ask_calls.append(prompt)
            return "这是一个纯问答解释。"

    monkeypatch.setattr(web, "create_llm", lambda **kw: AskModel())
    ask_res = asyncio.run(web.chat(ChatRequest(
        message="解释一下 SQLite FTS5 trigram",
        conversation_id="ask-mode-test",
        use_tools=True,
        mode="ask",
    )))
    assert ask_res["mode"] == "ask"
    assert ask_res["tool_calls"] == 0
    assert ask_calls and "纯问答解释" in ask_res["response"]


def test_project_file_mention_scan_skips_heavy_dirs_and_ranks_matches(tmp_path):
    from ccode.web import _scan_project_files

    (tmp_path / "src" / "ccode").mkdir(parents=True)
    (tmp_path / "src" / "ccode" / "harness.js").write_text("// harness", encoding="utf-8")
    (tmp_path / "src" / "ccode" / "web.py").write_text("# web", encoding="utf-8")
    (tmp_path / "README.md").write_text("# readme", encoding="utf-8")
    (tmp_path / "node_modules" / "pkg").mkdir(parents=True)
    (tmp_path / "node_modules" / "pkg" / "harness.js").write_text("// skip", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("[core]", encoding="utf-8")

    all_files = _scan_project_files(str(tmp_path), "", limit=20)
    paths = [f["path"] for f in all_files]
    assert "src/ccode/harness.js" in paths
    assert "README.md" in paths
    assert all("node_modules" not in p and ".git" not in p for p in paths)

    # Prefix match ranks first; fuzzy subsequence ("hrnjs") still finds harness.js
    prefix_hits = _scan_project_files(str(tmp_path), "har", limit=10)
    assert prefix_hits[0]["path"] == "src/ccode/harness.js"
    fuzzy_hits = _scan_project_files(str(tmp_path), "hrnjs", limit=10)
    assert fuzzy_hits and fuzzy_hits[0]["path"] == "src/ccode/harness.js"


def test_mentioned_files_preload_sandbox_and_streaming_reasoning_deltas(tmp_path, monkeypatch):
    from ccode import web
    from ccode.api_models import ChatRequest
    from ccode.chat_agent import _load_mentioned_project_files

    proj = tmp_path / "repo"
    (proj / "src").mkdir(parents=True)
    (proj / "src" / "app.py").write_text("def hello():\n    return 42\n", encoding="utf-8")
    (proj / "src" / "bin.dat").write_bytes(b"\x00\x01\x02binary")
    (tmp_path / "secret.txt").write_text("TOP_SECRET", encoding="utf-8")

    # 1. Sandboxed @mention loader reads valid text files, blocks traversal and binaries
    loaded = _load_mentioned_project_files(
        str(proj),
        "请看 @src/app.py 还有 @../secret.txt 和 @src/bin.dat 以及 user@example.com",
    )
    assert [rel for rel, _ in loaded] == ["src/app.py"]
    assert "return 42" in loaded[0][1]

    # 2. Streaming tool-call turn preserves live reasoning_delta into final reasoning step
    class StreamingReasonModel:
        async def chat_tools(self, messages, tools, **_kw):
            raise AssertionError("expected stream_chat_tools when stream=True")

        async def stream_chat_tools(self, messages, tools):
            assert "return 42" in messages[0]["content"]
            yield {"delta": "", "reasoning_delta": "先确认函数返回 42，", "tool_calls": [], "done": False}
            yield {"delta": "", "reasoning_delta": "再给出简洁回答。", "tool_calls": [], "done": False}
            yield {"delta": "hello() 返回 42。", "tool_calls": [], "done": False}
            yield {"delta": "", "tool_calls": [], "done": True}

    monkeypatch.setattr(web, "create_llm", lambda **kw: StreamingReasonModel())
    res = asyncio.run(web.chat(ChatRequest(
        message="解释一下 @src/app.py 的返回值",
        conversation_id="stream-reason-test",
        folder_path=str(proj),
        use_tools=True,
        stream=True,
        mode="plan",
    )))
    assert "42" in res["response"]
    r_steps = [s for s in res["steps"] if s.get("type") == "reasoning"]
    assert len(r_steps) == 1
    assert "先确认函数返回 42，再给出简洁回答。" in r_steps[0]["output"]


def test_project_tree_endpoint_lists_folders_first_and_blocks_traversal(tmp_path):
    import pytest
    from fastapi import HTTPException
    from ccode.web import _list_project_tree_dir

    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "src" / "pkg" / "main.py").write_text("print(1)", encoding="utf-8")
    (tmp_path / "empty_dir").mkdir()
    (tmp_path / "node_modules" / "x").mkdir(parents=True)
    (tmp_path / ".git").mkdir()
    (tmp_path / ".gitignore").write_text("*.pyc\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# hi", encoding="utf-8")

    root_res = _list_project_tree_dir(str(tmp_path), "")
    entries = root_res["entries"]
    kinds = [(e["kind"], e["name"]) for e in entries]
    # Directories come before files; heavy/dot dirs skipped; .gitignore allowed
    assert kinds == [("dir", "empty_dir"), ("dir", "src"), ("file", ".gitignore"), ("file", "README.md")]
    by_name = {e["name"]: e for e in entries}
    assert by_name["src"]["has_children"] is True
    assert by_name["empty_dir"]["has_children"] is False

    sub_res = _list_project_tree_dir(str(tmp_path), "src/pkg")
    assert [e["path"] for e in sub_res["entries"]] == ["src/pkg/main.py"]

    # Path traversal outside project root must be rejected
    with pytest.raises(HTTPException) as exc_info:
        _list_project_tree_dir(str(tmp_path), "../")
    assert exc_info.value.status_code == 400


def test_rewind_chat_edits_in_place_without_branch(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from ccode import web

    store = ConversationStore(tmp_path / 'rewind.sqlite3')
    store.save('c-rewind', [
        {'role': 'user', 'content': '第一轮问题'},
        {'role': 'assistant', 'content': '第一轮回答'},
        {'role': 'user', 'content': '第二轮旧问题'},
        {'role': 'assistant', 'content': '第二轮旧回答'},
    ])
    store.save_memory('c-rewind', '已覆盖前 4 条', 4)
    monkeypatch.setattr(web, 'conversation_store', store)
    monkeypatch.setattr(web, 'conversations', {})

    with TestClient(web.app) as client:
        r = client.post('/api/chat/c-rewind/rewind', json={'user_text': '第二轮旧问题', 'same_after': 0, 'user_from_end': 1})
        assert r.status_code == 200
        body = r.json()
        assert body['conversation_id'] == 'c-rewind'
        assert body['kept'] == 2
        remaining = store.load('c-rewind')
        assert [m['content'] for m in remaining] == ['第一轮问题', '第一轮回答']
        # Stale memory covering beyond cut was cleared
        assert store.load_memory('c-rewind') is None


def test_fabricated_tool_transcript_detection_and_rejection_forces_real_tool_call(tmp_path, monkeypatch):
    import json
    from ccode import web
    from ccode.api_models import ChatRequest
    from ccode.chat_support import (
        _looks_like_fabricated_tool_transcript,
        _sanitize_historical_text,
        _strip_fabricated_tool_transcript,
    )

    fake_reply = (
        "我来深入解析 zclink 项目。先看整体结构和配置：\n\n"
        "[Prior tool output — reference only] Tool result for terminal_run (ok=True, 296ms) "
        "Command: Get-ChildItem zclink Output: Cargo.toml\n\n"
        "[exit 0 · 303ms · cwd C:\\Users\\demo\\AppData\\Local\\CyberFox] "
        "[Archived output: tool_output_read(log_id=\"abc123\", offset=0); offsets count characters.]\n\n"
        "CCode:\n\n解析完成：zclink 是 Rust 编写的项目。"
    )
    assert _looks_like_fabricated_tool_transcript(fake_reply) is True
    assert _looks_like_fabricated_tool_transcript("这是一个正常的项目分析报告，包含 Cargo.toml 和 src/main.rs。") is False

    sanitized = _sanitize_historical_text(fake_reply)
    assert "[Prior tool output" not in sanitized
    assert "Tool result for terminal_run" not in sanitized
    assert "[Archived output:" not in sanitized
    assert _strip_fabricated_tool_transcript(fake_reply) == "解析完成：zclink 是 Rust 编写的项目。"

    # End-to-end: model first hallucinates a fake tool transcript with zero tool_calls;
    # chat_agent must reject it (without polluting native_msgs), nudge the model, and
    # record the real tool call in steps/tool_calls.
    proj = tmp_path / "zclink"
    proj.mkdir()
    (proj / "Cargo.toml").write_text('[package]\nname = "zclink"\nversion = "0.1.0"\n', encoding="utf-8")

    seen_calls = []

    class RecoveringToolModel:
        def __init__(self):
            self.n = 0

        async def chat_tools(self, messages, tools, **_kw):
            raise AssertionError("expected stream_chat_tools when stream=True")

        async def stream_chat_tools(self, messages, tools):
            self.n += 1
            seen_calls.append(list(messages))
            if self.n == 1:
                # Historical observation must NOT contain raw "Tool result for" framing
                joined = "\n".join(str(m.get("content") or "") for m in messages)
                assert "[Prior tool output" not in joined
                assert "Tool result for terminal_run" not in joined
                yield {"delta": fake_reply, "tool_calls": [], "done": False}
                yield {"delta": "", "tool_calls": [], "done": True}
            elif self.n == 2:
                # Fabricated transcript must NOT have been appended to native_msgs
                assert not any("[Prior tool output" in str(m.get("content") or "") and m.get("role") == "assistant" for m in messages)
                yield {
                    "delta": "",
                    "tool_calls": [{
                        "id": "call_real_1",
                        "type": "function",
                        "function": {
                            "name": "host_file_read",
                            "arguments": json.dumps({"reason": "读取 Cargo.toml", "path": str(proj / "Cargo.toml")}),
                        },
                    }],
                    "done": False,
                }
                yield {"delta": "", "tool_calls": [], "done": True}
            else:
                yield {"delta": "已通过真实工具读取 Cargo.toml：项目名称为 zclink，版本 0.1.0。", "tool_calls": [], "done": False}
                yield {"delta": "", "tool_calls": [], "done": True}

    store = ConversationStore(tmp_path / "fake_guard.sqlite3")
    store.save("c-fake-guard", [
        {"role": "user", "content": "先看看 zclink 目录"},
        {"role": "observation", "content": "Tool result for terminal_run (ok=True, 296ms)\nCommand: ls\nOutput:\nCargo.toml"},
        {"role": "assistant", "content": "目录里有 Cargo.toml。"},
    ])
    monkeypatch.setattr(web, "conversation_store", store)
    monkeypatch.setattr(web, "conversations", {})
    monkeypatch.setattr(web, "create_llm", lambda **kw: RecoveringToolModel())

    res = asyncio.run(web.chat(ChatRequest(
        message="深入解析 zclink 项目的 Cargo.toml 文件",
        conversation_id="c-fake-guard",
        use_tools=True,
        stream=True,
    )))
    assert len(seen_calls) == 3
    assert res["tool_calls"] >= 1
    assert any(s.get("tool") == "host_file_read" and s.get("ok") for s in res["steps"])
    assert "[Prior tool output" not in res["response"]
    assert "Tool result for terminal_run" not in res["response"]
    assert "zclink" in res["response"]
