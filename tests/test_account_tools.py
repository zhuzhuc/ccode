import asyncio
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from ccode import account_tools, web


@pytest.fixture
def request_chat(monkeypatch, tmp_path):
    monkeypatch.setattr(web, 'conversation_store', MagicMock())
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
