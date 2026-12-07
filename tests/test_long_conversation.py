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
