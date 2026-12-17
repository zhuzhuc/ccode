import asyncio
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from ccode import account_tools, web


@pytest.fixture
def request_chat(monkeypatch, tmp_path):
    monkeypatch.setattr(web, 'conversation_store', web.ConversationStore(tmp_path / "chat.sqlite3"))
    monkeypatch.setattr(web, 'studio', MagicMock(start=lambda *args: 'test', get_meta=lambda *_: {}))
    monkeypatch.setattr(web, 'project_store', MagicMock(get=lambda cid: None))
    monkeypatch.setattr(web, '_terminal', lambda cid: MagicMock(cwd=str(tmp_path)))
    monkeypatch.setattr(web, '_chat_progress', {})
    monkeypatch.setattr(web, 'conversations', {'test-account': []})
    monkeypatch.setattr(web, '_desktop_tools_module', lambda: (object(), 'macos'))
    return web.ChatRequest(conversation_id='test-account', provider='codex', stream=True,
                           message='把我桌面上的东西按类别整理成清单，不要改动文件')


@pytest.mark.parametrize('provider', ['codex', 'antigravity'])
@pytest.mark.parametrize('allow', [False, True])
def test_approved_roundtrip(monkeypatch, request_chat, provider, allow):
    req = request_chat.model_copy(update={'provider': provider})
    reads, output = [], []
    monkeypatch.setattr(web, 'list_user_folder', lambda name: reads.append(name) or 'example.txt')

    async def generate(request, context, delta, **kwargs):
        assert request.mode == 'agent' and request.use_tools
        if context:
            assert 'example.txt' in context[-1]['content']
            delta('文档')
            return '文档', {'completion_tokens': 2}
        delta('CCO')
        delta('DE_READ {"tool":"Desktop"}')
        return 'CCODE_READ {"tool":"Desktop"}', {'completion_tokens': 7}

    monkeypatch.setattr(getattr(web, 'antigravity' if provider == 'antigravity' else 'codex_provider'), 'generate', generate)

    def emit(cid, event):
        output.append(event)
        if isinstance(event, dict) and 'readApproval' in event:
            assert not reads
            asyncio.create_task(web.read_decision(web.ReadDecision(token=event['readApproval'], allow=allow)))

    monkeypatch.setattr(web, '_progress_delta', emit)
    result = asyncio.run(web.chat(req))
    assert not web._read_prompts
    assert reads == (['Desktop'] if allow else [])
    assert result['tool_calls'] == int(allow)
    assert result['mode'] == 'agent'
    assert 'CCODE_READ' not in str(output)
    if allow:
        assert result['response'] == '文档' and result['usage']['completion_tokens'] == 9
        assert not web.account_context(web.conversations[req.conversation_id])
    else:
        assert '未获得' in result['response']


@pytest.mark.parametrize('mode', ['ask', 'plan'])
def test_text_modes(monkeypatch, request_chat, mode):
    async def generate(request, context, delta, **kwargs):
        assert not request.use_tools
        assert account_tools.PREFIX not in account_tools.instructions(request)
        return 'ok', {}
    monkeypatch.setattr(web.codex_provider, 'generate', generate)
    req = request_chat.model_copy(update={'mode': mode, 'message': '桌面有哪些东西？'})
    assert asyncio.run(web.chat(req))['mode'] == mode


def test_unknown_read():
    with pytest.raises(HTTPException):
        account_tools.parse_read('CCODE_READ {"tool":"Desktop","path":"/"}')


def test_expiry(monkeypatch, request_chat):
    async def timeout(future, seconds):
        raise asyncio.TimeoutError()
    monkeypatch.setattr(asyncio, 'wait_for', timeout)
    monkeypatch.setattr(web, '_progress_delta', lambda *_: None)
    assert not asyncio.run(web.approve_read(request_chat, 'Desktop'))
    assert not web._read_prompts


def test_repeated_read(monkeypatch, request_chat):
    async def generate(*args, **kwargs):
        return 'CCODE_READ {"tool":"Desktop"}', {}
    async def approve(*args):
        return True
    monkeypatch.setattr(web.codex_provider, 'generate', generate)
    monkeypatch.setattr(web, 'approve_read', approve)
    monkeypatch.setattr(web, 'list_user_folder', lambda *_: 'abc')
    result = asyncio.run(web.chat(request_chat))
    assert result['tool_calls'] == 1 and '停止重复' in result['response']


@pytest.mark.parametrize('provider', ['codex', 'antigravity'])
def test_new_conversation_never_receives_other_answers(monkeypatch, request_chat, provider):
    contexts = []
    async def generate(request, context, delta, **kwargs):
        contexts.append(context)
        return 'answer-' + request.conversation_id, {}

    monkeypatch.setattr(web.antigravity if provider == 'antigravity' else web.codex_provider, 'generate', generate)
    web.conversations['second'] = []
    for cid in ('test-account', 'second', 'test-account'):
        req = request_chat.model_copy(update={'provider': provider, 'conversation_id': cid})
        asyncio.run(web.chat(req))
    assert contexts[:2] == [[], []]
    assert contexts[2] == [{'role': 'user', 'content': request_chat.message},
                           {'role': 'assistant', 'content': 'answer-test-account'}]


@pytest.mark.parametrize("provider", ["codex", "antigravity"])
def test_deny_local_read_before_access(request_chat, provider, monkeypatch):
    req = request_chat.model_copy(update={"provider": provider, "message": "桌面有哪些东西？"})
    def deny(cid, event):
        assert event["localOnly"] and cid == req.conversation_id
        asyncio.create_task(web.read_decision(web.ReadDecision(token=event["readApproval"], allow=False)))
    monkeypatch.setattr(web, "_progress_delta", deny)
    monkeypatch.setattr(web, "list_user_folder", lambda *args: pytest.fail("read without approval"))
    result = asyncio.run(web.chat(req))
    assert result["local_only"] and not result["steps"] and "未获授权" in result["response"]
    assert not web._read_prompts


def test_read_only_chat_skips_snapshots(request_chat, tmp_path, monkeypatch):
    from ccode import task_studio
    monkeypatch.setattr(task_studio, "snapshot", lambda *_: pytest.fail("unexpected directory scan"))
    studio = task_studio.TaskStudio(tmp_path / "chat.db")
    for provider in ("codex", "antigravity"):
        req = request_chat.model_copy(update={"provider": provider, "use_tools": True})
        task = studio.start(req, tmp_path)
        studio.finish(task, "completed", "done")
        assert not studio.get_meta(task)["changes"]


@pytest.mark.parametrize("provider", ["codex", "antigravity"])
def test_account_provider_can_read_project_file_with_approval_and_blocks_traversal(monkeypatch, request_chat, tmp_path, provider):
    # Path traversal and absolute paths must be rejected at parse_read
    for bad in [
        'CCODE_READ {"tool":"project_file","path":"../secret.txt"}',
        'CCODE_READ {"tool":"project_file","path":"/etc/passwd"}',
        'CCODE_READ {"tool":"project_file"}',
    ]:
        with pytest.raises(HTTPException):
            account_tools.parse_read(bad)

    (tmp_path / "需求.md").write_text("# 净迹 MetaTrace\n\n五种文件格式的元数据清理。\n", encoding="utf-8")
    monkeypatch.setattr(web, "_select_project", lambda cid, folder: {"root": str(tmp_path.resolve())})
    req = request_chat.model_copy(update={
        "provider": provider,
        "folder_path": str(tmp_path),
        "message": "读取需求md文件",
    })
    web._read_session_grants.clear()

    async def generate(request, context, delta, **kwargs):
        assert "project_file" in account_tools.instructions(request)
        if not context:
            return 'CCODE_READ {"tool":"project"}', {"completion_tokens": 5}
        if len(context) == 1:
            assert "需求.md" in context[-1]["content"]
            return 'CCODE_READ {"tool":"project_file","path":"需求.md"}', {"completion_tokens": 8}
        assert "净迹 MetaTrace" in context[-1]["content"]
        return "已读取 需求.md：核心目标是五种文件格式的元数据清理。", {"completion_tokens": 12}

    monkeypatch.setattr(getattr(web, "antigravity" if provider == "antigravity" else "codex_provider"), "generate", generate)

    def emit(cid, event):
        if isinstance(event, dict) and "readApproval" in event:
            asyncio.create_task(web.read_decision(web.ReadDecision(token=event["readApproval"], allow=True)))

    monkeypatch.setattr(web, "_progress_delta", emit)
    result = asyncio.run(web.chat(req))
    assert result["tool_calls"] == 2
    assert "五种文件格式的元数据清理" in result["response"]
    step_by_tool = {s["tool"]: s for s in result["steps"] if s.get("type") == "tool_result"}
    assert "需求.md" in step_by_tool["project_file_search"].get("output", "")
    assert "净迹 MetaTrace" in step_by_tool["project_file_read"].get("output", "")


def test_switch_model_preserves_project_file_discussion_and_ignores_failed_turns(monkeypatch, request_chat, tmp_path):
    (tmp_path / "需求.md").write_text("# 净迹 MetaTrace\n权限隔离优先。", encoding="utf-8")
    monkeypatch.setattr(web, "_select_project", lambda cid, folder: {"root": str(tmp_path)})
    monkeypatch.setattr(web, "_progress_delta", lambda cid, ev: (
        asyncio.create_task(web.read_decision(web.ReadDecision(token=ev["readApproval"], allow=True)))
        if isinstance(ev, dict) and "readApproval" in ev else None
    ))

    # Turn 1 on Antigravity reads project_file 需求.md
    async def agy_gen(request, context, delta, **kwargs):
        if not context:
            return 'CCODE_READ {"tool":"project_file","path":"需求.md"}', {}
        return "我会先从权限隔离体系开始实现 MetaTrace。", {}

    monkeypatch.setattr(web.antigravity, "generate", agy_gen)
    req1 = request_chat.model_copy(update={
        "provider": "antigravity",
        "model": "gemini-4-hydrogen-high",
        "folder_path": str(tmp_path),
        "message": "读取需求md并说说从哪开始",
    })
    res1 = asyncio.run(web.chat(req1))
    assert "MetaTrace" in res1["response"]

    # Turn 2 fails on Antigravity — must NOT pollute history with orphaned user turn
    async def agy_fail(request, context, delta, **kwargs):
        raise HTTPException(502, "transient error")

    monkeypatch.setattr(web.antigravity, "generate", agy_fail)
    req_fail = req1.model_copy(update={"message": "还有其他方面的呢？"})
    with pytest.raises(HTTPException):
        asyncio.run(web.chat(req_fail))

    # Turn 3 switches to Codex with explicit permission for previous chat text.
    codex_seen_context = []
    async def codex_gen(request, context, delta, **kwargs):
        codex_seen_context.extend(context)
        return "除了权限隔离，还可以同步推进文档解析核心。", {}

    monkeypatch.setattr(web.codex_provider, "generate", codex_gen)
    req3 = req1.model_copy(update={
        "provider": "codex",
        "model": "gpt-5.4",
        "context_share": "text",
        "message": "还有其他方面的呢？",
    })
    res3 = asyncio.run(web.chat(req3))
    assert "文档解析核心" in res3["response"]
    assert len(codex_seen_context) == 2
    assert codex_seen_context[0]["content"] == "读取需求md并说说从哪开始"
    assert "MetaTrace" in codex_seen_context[1]["content"]
