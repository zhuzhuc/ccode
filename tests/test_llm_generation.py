"""Provider protocol regression with deterministic HTTP, no model or API key."""
import asyncio
import json

import httpx
import pytest

from ccode import llm


@pytest.fixture
def endpoint(monkeypatch):
    requests = []

    def install(reply, content_type='application/json', status=200):
        def handle(request):
            requests.append(json.loads(request.content))
            value = reply(requests[-1]) if callable(reply) else reply
            return httpx.Response(status, json=value) if content_type == 'application/json' else httpx.Response(
                status, content=value.encode(), headers={'content-type': content_type})
        transport = httpx.MockTransport(handle)
        monkeypatch.setattr(llm, 'make_client', lambda *a, **kw: httpx.AsyncClient(transport=transport))
        return requests
    return install


def provider(kind):
    cls = llm.OllamaProvider if kind == 'ollama' else llm.OpenAICompatProvider
    return cls(model='fixture', base_url='http://localhost', provider_id=kind)


def body(kind, content='complete', reason='stop'):
    if kind == 'ollama':
        return {'response': content, 'done': True, 'done_reason': reason}
    return {'choices': [{'message': {'content': content}, 'finish_reason': reason}]}


@pytest.mark.parametrize('kind', ['ollama', 'openai', 'custom'])
def test_purpose_specific_budgets_and_successful_completion(kind, endpoint, monkeypatch):
    monkeypatch.setenv('CCODE_TEXT_MAX_TOKENS', '5000')
    monkeypatch.setenv('CCODE_TOOL_MAX_TOKENS', '10000')
    requests = endpoint(lambda payload: body(kind, '{"tool":"finish","reason":"done"}' if
                                           payload.get('format') or payload.get('response_format') else 'complete'))
    client = provider(kind)
    assert asyncio.run(client.complete_text('answer')) == 'complete'
    with llm.generation_mode('tool'):
        asyncio.run(client.complete_text('write a whole file'))
    key = 'options' if kind == 'ollama' else None
    limits = [r[key]['num_predict'] if key else r['max_completion_tokens' if kind == 'openai' else 'max_tokens'] for r in requests]
    assert limits == [5000, 10000]
    assert llm.output_budget() == 5000  # context restored


@pytest.mark.parametrize('kind', ['ollama', 'openai', 'custom'])
@pytest.mark.parametrize('method', ['complete_text', 'complete_json'])
def test_length_finish_rejects_even_parseable_partial_content(kind, method, endpoint):
    requests = endpoint(body(kind, '{"tool":"terminal_run","reason":"run","command":"echo unsafe"}', 'length'))
    with pytest.raises(llm.LlmTruncatedError, match='截断'):
        asyncio.run(getattr(provider(kind), method)('task'))
    assert len(requests) == 1  # no automatic replay or default action


@pytest.mark.parametrize('value', ['bad', '0', '-1', '32769'])
def test_invalid_budget_is_actionable(monkeypatch, value):
    monkeypatch.setenv('CCODE_TEXT_MAX_TOKENS', value)
    with pytest.raises(llm.LlmError, match='CCODE_TEXT_MAX_TOKENS'):
        llm.output_budget('text')


def test_legacy_budget_and_current_name_precedence(monkeypatch):
    monkeypatch.delenv('CCODE_TOOL_MAX_TOKENS', raising=False)
    monkeypatch.setenv('CYBERFOX_TOOL_MAX_TOKENS', '6000')
    assert llm.output_budget('tool') == 6000
    monkeypatch.setenv('CCODE_TOOL_MAX_TOKENS', '9000')
    assert llm.output_budget('tool') == 9000


@pytest.mark.parametrize('kind', ['ollama', 'custom'])
@pytest.mark.parametrize('reason', ['stop', 'length', 'disconnected'])
def test_text_stream_completion_and_disconnect(kind, reason, endpoint):
    if kind == 'ollama':
        chunks = [{'response': 'prefix', 'done': False}]
        if reason != 'disconnected':
            chunks.append({'response': 'suffix', 'done': True, 'done_reason': reason})
        data = '\n'.join(json.dumps(c) for c in chunks)
        content_type = 'application/x-ndjson'
    else:
        data = 'data: ' + json.dumps({'choices': [{'delta': {'content': 'prefix'}}]}) + '\n\n'
        if reason != 'disconnected':
            data += 'data: ' + json.dumps({'choices': [{'delta': {'content': 'suffix'}, 'finish_reason': reason}]}) + '\n\ndata: [DONE]\n\n'
        content_type = 'text/event-stream'
    endpoint(data, content_type)
    async def run():
        return ''.join([chunk async for chunk in provider(kind).stream_text('task')])
    if reason == 'stop':
        assert asyncio.run(run()) == 'prefixsuffix'
    else:
        with pytest.raises(llm.LlmError):
            asyncio.run(run())


@pytest.mark.parametrize('stream', [False, 'json', 'ndjson'])
def test_native_tools_reject_truncated_calls(stream, endpoint):
    data = {'message': {'tool_calls': [{'function': {'name': 'terminal_run', 'arguments': {'command': 'echo partial'}}}]},
            'done': True, 'done_reason': 'length'}
    if stream == 'ndjson':
        endpoint(json.dumps(data) + '\n', 'application/x-ndjson')
    else:
        endpoint(data)
    client = provider('ollama')
    async def run():
        if stream:
            return [c async for c in client.stream_chat_tools([], [{'type': 'function'}])]
        return await client.chat_tools([], [{'type': 'function'}])
    with pytest.raises(llm.LlmTruncatedError):
        asyncio.run(run())


def test_native_tools_disconnect_cannot_execute_collected_calls(endpoint, monkeypatch):
    from ccode import web
    from ccode.tools import ToolRegistry
    from fastapi import HTTPException
    endpoint(json.dumps({'message': {'tool_calls': [{'function': {'name': 'terminal_run', 'arguments': {'command': 'printf partial', 'reason': 'run'}}}]}, 'done': False}) + '\n', 'application/x-ndjson')
    monkeypatch.setattr(web, 'create_llm', lambda **kw: provider('ollama'))
    executed = []
    async def execute(self, action):
        executed.append(action)
        raise AssertionError('Incomplete stream reached tool execution')
    monkeypatch.setattr(ToolRegistry, 'execute', execute)
    with pytest.raises(HTTPException, match='提前结束'):
        asyncio.run(web.chat(web.ChatRequest(message='运行命令 printf partial', conversation_id='stream-disconnect-generation', use_tools=True, stream=True)))
    assert executed == []


def test_json_format_fallback_does_not_repeat_auth_failure(endpoint):
    requests = endpoint({'error': {'message': 'unauthorized'}}, status=401)
    with pytest.raises(llm.LlmError, match='API Key'):
        asyncio.run(provider('openai').complete_json('task'))
    assert len(requests) == 1


@pytest.mark.parametrize('with_tools', [False, True])
def test_native_success_uses_answer_budget_for_final_round(with_tools, endpoint):
    requests = endpoint({'message': {'content': 'done'}, 'done': True, 'done_reason': 'stop'})
    result = asyncio.run(provider('ollama').chat_tools([], [{'type': 'function'}] if with_tools else []))
    assert result == {'content': 'done', 'tool_calls': []}
    assert requests[0]['options']['num_predict'] == llm.output_budget('tool' if with_tools else 'text')


def test_summary_budget_is_independent_and_restored(endpoint):
    requests = endpoint(body('ollama'))
    client = provider('ollama')
    async def run():
        with llm.generation_mode('summary'):
            await client.complete_text('memory update')
        await client.complete_text('normal answer')
    asyncio.run(run())
    assert [r['options']['num_predict'] for r in requests] == [1024, 4096]


def test_format_fallback_only_for_explicit_unsupported_format(monkeypatch):
    requests = []
    def handle(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if 'response_format' in payload:
            return httpx.Response(400, json={'error': {'message': 'response_format is unsupported'}})
        return httpx.Response(200, json=body('openai', '{"tool":"finish","reason":"done"}'))
    monkeypatch.setattr(llm, 'make_client', lambda *a, **kw: httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    assert asyncio.run(provider('openai').complete_json('task'))['tool'] == 'finish'
    assert len(requests) == 2 and 'response_format' not in requests[-1]


def test_ollama_reasoning_effort_sets_think_flag_records_eval_duration_and_falls_back(monkeypatch):
    requests = []

    def handle(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if request.url.path.endswith('/api/chat') and payload.get('think') is False and len(requests) == 1:
            return httpx.Response(400, json={'error': 'model does not support thinking'})
        if request.url.path.endswith('/api/chat'):
            return httpx.Response(200, json={
                'message': {'content': 'fast answer', 'thinking': 'brief'},
                'done': True,
                'done_reason': 'stop',
                'prompt_eval_count': 80,
                'eval_count': 40,
                'eval_duration': 1_000_000_000,
            })
        lines = [
            json.dumps({'thinking': 'step 1 ', 'response': '', 'done': False}),
            json.dumps({'thinking': '', 'response': 'hello', 'done': True, 'done_reason': 'stop', 'eval_count': 12, 'eval_duration': 500_000_000}),
        ]
        return httpx.Response(200, text='\n'.join(lines), headers={'content-type': 'application/x-ndjson'})

    monkeypatch.setattr(llm, 'make_client', lambda *a, **kw: httpx.AsyncClient(transport=httpx.MockTransport(handle)))

    # 1. Low effort sends think=False, retries cleanly without think on 400, and records eval_duration_ns.
    client_low = llm.OllamaProvider('qwen3:30b', 'http://127.0.0.1:11434', provider_id='ollama', reasoning_effort='low')
    res = asyncio.run(client_low.chat_tools([{'role': 'user', 'content': 'hi'}], []))
    assert res['content'] == 'fast answer'
    assert requests[0].get('think') is False
    assert 'think' not in requests[1]
    assert client_low.usage['eval_duration_ns'] == 1_000_000_000

    # 2. High effort sends think=True on stream_text and forwards thinking chunks to sink.
    client_high = llm.OllamaProvider('qwen3:30b', 'http://127.0.0.1:11434', provider_id='ollama', reasoning_effort='high')
    seen_r = []
    client_high.set_reasoning_sink(seen_r.append)
    async def collect():
        return ''.join([c async for c in client_high.stream_text('explain')])
    assert asyncio.run(collect()) == 'hello'
    assert requests[-1].get('think') is True
    assert seen_r == ['step 1 ']
    assert client_high.usage['eval_duration_ns'] == 500_000_000


def test_post_api_models_discovers_live_deepseek_models_with_api_key(monkeypatch):
    from fastapi.testclient import TestClient
    from ccode import web

    seen_auth = []

    def handle(request):
        seen_auth.append((str(request.url), request.headers.get('authorization')))
        return httpx.Response(200, json={
            'data': [
                {'id': 'deepseek-flash'},
                {'id': 'deepseek-v4-pro'},
                {'id': 'deepseek-chat'},
                {'id': 'deepseek-reasoner'},
            ]
        })

    monkeypatch.setattr(llm, 'make_client', lambda *a, **kw: httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    with TestClient(web.app) as client:
        r = client.post('/api/models', json={'provider': 'deepseek', 'api_key': 'sk-test-123'})
        assert r.status_code == 200
        body_json = r.json()
        assert body_json['live'] is True
        names = [m['name'] for m in body_json['models']]
        assert 'deepseek-flash' in names and 'deepseek-v4-pro' in names
    assert seen_auth and seen_auth[0][0].endswith('/v1/models')
    assert seen_auth[0][1] == 'Bearer sk-test-123'


def test_encrypted_credential_vault_persists_per_provider_and_never_leaks_plaintext(tmp_path, monkeypatch):
    import os
    from fastapi.testclient import TestClient
    from ccode import web

    vault_file = tmp_path / 'provider_keys.json'
    monkeypatch.setenv('CCODE_CREDENTIALS_PATH', str(vault_file))
    secret = 'sk-deepseek-supersecret-9876'

    with TestClient(web.app) as client:
        r_save = client.post('/api/credentials', json={'provider': 'deepseek', 'api_key': secret})
        assert r_save.status_code == 200
        info = r_save.json()['credentials']['deepseek']
        assert info['saved'] is True
        assert secret not in json.dumps(r_save.json())
        assert info['masked'].endswith('9876')

        r_get = client.get('/api/credentials')
        assert r_get.status_code == 200
        assert r_get.json()['credentials']['deepseek']['saved'] is True
        assert secret not in r_get.text

        raw_disk = vault_file.read_text(encoding='utf-8')
        if os.name == 'nt':
            assert secret not in raw_disk
            assert '"dpapi"' in raw_disk

        # create_llm resolves the saved key automatically when api_key is omitted.
        resolved = llm.create_llm(provider='deepseek', model='deepseek-v4-pro', api_key='')
        assert resolved.api_key == secret

        r_del = client.delete('/api/credentials/deepseek')
        assert r_del.status_code == 200
        assert r_del.json()['credentials']['deepseek']['saved'] is False
        assert llm.create_llm(provider='deepseek', model='deepseek-v4-pro', api_key='').api_key == ''


def test_reasoning_models_automatically_raise_output_token_budget():
    pro_high = llm.OpenAICompatProvider('deepseek-v4-pro', 'https://api.deepseek.com/v1', provider_id='deepseek', reasoning_effort='high')
    assert pro_high._completion_limit('text')['max_tokens'] == 32768
    flash_med = llm.OpenAICompatProvider('deepseek-flash', 'https://api.deepseek.com/v1', provider_id='deepseek', reasoning_effort='medium')
    assert flash_med._completion_limit('text')['max_tokens'] == 16384
    glm_custom = llm.OpenAICompatProvider('glm-5.3', 'https://token.sensenova.cn/v1', provider_id='custom', reasoning_effort='medium')
    assert glm_custom._completion_limit('text')['max_tokens'] == 16384
    cloud_plain = llm.OpenAICompatProvider('gpt-4o-mini', 'https://api.openai.com/v1', provider_id='openai', reasoning_effort='medium')
    assert cloud_plain._completion_limit('text')['max_completion_tokens'] == 16384
    ollama_plain = llm.OllamaProvider('fixture', 'http://127.0.0.1:11434', provider_id='ollama', reasoning_effort='medium')
    assert ollama_plain._effective_output_budget('text') == 4096
    explicit = llm.OpenAICompatProvider('glm-5.3', 'https://token.sensenova.cn/v1', provider_id='custom', max_tokens=65536)
    assert explicit._completion_limit('text')['max_tokens'] == 65536


def test_stream_chat_tools_clamps_max_tokens_when_upstream_rejects_high_limit(monkeypatch):
    seen = []

    def handler(request):
        payload = json.loads(request.content)
        seen.append(payload.get('max_tokens'))
        if payload.get('max_tokens', 0) > 8192:
            return httpx.Response(400, json={'error': {'message': 'max_tokens exceeds maximum allowed value of 8192'}}, request=request)
        sse = 'data: ' + json.dumps({'choices': [{'delta': {'content': 'ok'}, 'finish_reason': 'stop'}]}) + '\n\ndata: [DONE]\n\n'
        return httpx.Response(200, content=sse.encode(), headers={'content-type': 'text/event-stream'}, request=request)

    monkeypatch.setattr(llm, 'make_client', lambda *a, **kw: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    client = llm.OpenAICompatProvider('glm-5.3', 'https://token.sensenova.cn/v1', provider_id='custom', max_tokens=65536)

    async def run():
        return ''.join([c.get('delta', '') async for c in client.stream_chat_tools([{'role': 'user', 'content': 'hi'}], [])])

    assert asyncio.run(run()) == 'ok'
    assert seen == [65536, 8192]


def test_custom_provider_normalizes_url_parses_flexible_models_and_reports_http_errors(monkeypatch):
    # Normalizes accidental /chat/completions suffix
    p = llm.OpenAICompatProvider('m', 'https://token.sensenova.cn/v1/chat/completions/', api_key='sk-test', provider_id='custom')
    assert p.base_url == 'https://token.sensenova.cn/v1'

    # Flexible response shapes (standard OpenAI, nested models, bare strings)
    assert llm.OpenAICompatProvider._extract_model_names({'data': [{'id': 'sensenova-6.8-flash-lite'}, {'model': 'glm-4.5'}]}) == ['glm-4.5', 'sensenova-6.8-flash-lite']
    assert llm.OpenAICompatProvider._extract_model_names({'data': {'models': [{'name': 'deepseek-r1'}, 'qwen-3']}}) == ['deepseek-r1', 'qwen-3']
    assert llm.OpenAICompatProvider._extract_model_names(['model-b', 'model-a']) == ['model-a', 'model-b']

    # Surfaces real 401/404 reasons instead of swallowing them
    def fake_transport(status, body):
        def handler(request):
            return httpx.Response(status, json=body, request=request)
        return httpx.MockTransport(handler)

    monkeypatch.setattr(llm, 'make_client', lambda url=None, timeout=8.0, **kw: httpx.AsyncClient(transport=fake_transport(401, {'error': {'message': 'invalid api key'}})))
    with pytest.raises(llm.LlmError, match='HTTP 401.*invalid api key'):
        asyncio.run(p.list_models())

    monkeypatch.setattr(llm, 'make_client', lambda url=None, timeout=8.0, **kw: httpx.AsyncClient(transport=fake_transport(404, {'message': 'not found'})))
    with pytest.raises(llm.LlmError, match='HTTP 404.*手动输入'):
        asyncio.run(p.list_models())


def test_output_truncation_not_classified_as_account_quota():
    from fastapi import HTTPException
    from ccode.runtime.errors import ErrorManager

    manager = ErrorManager()
    with pytest.raises(llm.LlmTruncatedError) as truncated:
        llm.check_generation({"done_reason": "length"}, budget=256)
    direct = truncated.value
    wrapped = HTTPException(400, detail=str(direct))
    wrapped.__cause__ = direct
    for error in (direct, wrapped):
        info = manager.classify(error, provider="ollama")
        assert (info.category, info.code, info.status_code) == ("model", "output_truncated", 400)
        assert not info.retryable and "额度" not in info.recovery_hint
    quota = manager.classify(HTTPException(429, detail="账号已达到上限"), provider="ollama")
    assert (quota.category, quota.code, quota.status_code) == ("quota", "quota_exceeded", 429)
