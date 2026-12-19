import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ccode import codex_provider as codex


class FakeServer:
    def __init__(self):
        self.calls = []
        self.closed = False
        self.events = asyncio.Queue()
        self.responses = {
            "account/read": {"account": {"type": "chatgpt", "email": "private@example.org", "planType": "plus"}},
            "account/rateLimits/read": {"rateLimits": {"primary": {"usedPercent": 24, "windowDurationMins": 300}}},
            "model/list": {"data": [{"model": "hidden", "hidden": True}, {"model": "visible", "isDefault": True,
                            "supportedReasoningEfforts": [{"reasoningEffort": "medium"}]}]},
            "thread/start": {"thread": {"id": "thread"}},
            "turn/start": {"turn": {"id": "turn"}},
            "account/login/start": {"authUrl": "https://auth.openai.com/test", "loginId": "current"},
            "account/logout": {},
            "account/login/cancel": {"status": "canceled"},
        }

    async def call(self, method, params=None):
        self.calls.append((method, params))
        return self.responses[method]

    async def event(self):
        return await self.events.get()

    @asynccontextmanager
    async def open(self):
        try:
            yield self
        finally:
            self.closed = True


@pytest.fixture
def rpc(monkeypatch):
    server = FakeServer()
    monkeypatch.setattr(codex, "session", server.open)
    return server


def test_status_filters_private_fields_and_hidden_models(rpc):
    result = asyncio.run(codex.status())
    assert result == {"loggedIn": True, "plan": "plus", "limits": [{"used": 24, "minutes": 300, "resetsAt": None}],
                      "models": [{"name": "visible", "label": "visible", "defaultEffort": None, "default": True, "efforts": ["medium"]}]}
    assert rpc.closed


def test_api_key_login_is_not_a_chatgpt_session(rpc):
    rpc.responses["account/read"] = {"account": {"type": "apiKey"}}
    assert not asyncio.run(codex.status())["loggedIn"]
    asyncio.run(codex.logout())
    assert all(method == "account/read" for method, _ in rpc.calls)


def test_login_checks_callback_and_logout(rpc, monkeypatch):
    opened = []
    monkeypatch.setattr(codex.webbrowser, "open", lambda url: opened.append(url) or True)
    for key in ["other", "current"]:
        rpc.events.put_nowait({"method": "account/login/completed", "params": {"loginId": key, "success": key == "current"}})
    assert asyncio.run(codex.login())["ok"]
    assert opened == ["https://auth.openai.com/test"]
    assert asyncio.run(codex.logout())["ok"]
    assert rpc.calls[-1][0] == "account/logout"
    rpc.responses["account/login/start"]["authUrl"] = "https://other.example.org/"
    with pytest.raises(HTTPException):
        asyncio.run(codex.login())
    assert len(opened) == 1


def test_cancel_releases_login_process(rpc, monkeypatch):
    monkeypatch.setattr(codex.webbrowser, "open", lambda url: True)

    async def run():
        task = asyncio.create_task(codex.login())
        while not rpc.calls:
            await asyncio.sleep(0)
        await codex.cancel_login()
        with pytest.raises(HTTPException):
            await task
        assert codex._login is None and rpc.closed
        assert rpc.calls[-1] == ("account/login/cancel", {"loginId": "current"})
    asyncio.run(run())


def test_stream_filters_unrelated_events_and_uses_read_only_session(rpc):
    request = SimpleNamespace(model="visible", reasoning_effort="medium", message="hello")
    for tid in ["other", "thread"]:
        rpc.events.put_nowait({"method": "item/agentMessage/delta", "params": {"threadId": tid, "delta": "Hi"}})
    rpc.events.put_nowait({"method": "turn/completed", "params": {"threadId": "thread",
                           "turn": {"id": "turn", "status": "completed"}}})
    chunks = []
    answer, _ = asyncio.run(codex.generate(request, [], chunks.append))
    assert chunks == ["Hi"] and answer == "Hi"
    settings = dict(rpc.calls)["thread/start"]
    assert settings["ephemeral"] and settings["sandbox"] == "read-only"
    assert dict(rpc.calls)["turn/start"]["effort"] == "medium"
    assert rpc.closed


def test_desktop_rpc_supplies_only_registered_image_and_prompt(rpc, tmp_path):
    image = tmp_path / "masked.png"
    request = SimpleNamespace(model="visible", reasoning_effort="medium", message="observation")
    rpc.events.put_nowait({"method": "turn/completed", "params": {"threadId": "thread",
                           "turn": {"id": "turn", "status": "completed",
                                    "items": [{"type": "agentMessage", "text": "ok"}]}}})
    asyncio.run(codex.generate(request, [], lambda _: None, desktop_prompt="planner", desktop_image=image))
    assert dict(rpc.calls)["thread/start"]["developerInstructions"] == "planner"
    assert dict(rpc.calls)["turn/start"]["input"] == [
        {"type": "text", "text": "observation"}, {"type": "localImage", "path": str(image.resolve())}]


def test_logout_rpc_uses_parameterless_protocol():
    class Pipe:
        def __init__(self):
            self.data = None

        def write(self, data):
            self.data = data

        async def drain(self):
            pass

        async def readline(self):
            return b'{"id":1,"result":{}}'

    pipe = Pipe()
    session = codex.Session(SimpleNamespace(stdin=pipe, stdout=pipe))
    asyncio.run(session.call("account/logout"))
    assert b'"params"' not in pipe.data


def test_desktop_rejects_text_only_model_before_sending_image(rpc, tmp_path, monkeypatch):
    monkeypatch.setattr(codex, "_catalogs", {})
    rpc.responses["model/list"]["data"][-1]["inputModalities"] = ["text"]
    request = SimpleNamespace(model="visible", reasoning_effort="medium", message="observation")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(codex.generate(request, [], lambda _: None, desktop_prompt="planner", desktop_image=tmp_path/"test.png"))
    assert exc.value.status_code == 415 and "thread/start" not in dict(rpc.calls)


@pytest.mark.parametrize("phase", ["commentary", "partial_answer"])
def test_planner_cannot_execute_intermediate_messages(rpc, phase):
    request = SimpleNamespace(model="visible", reasoning_effort="medium", message="observation")
    unsafe = {"type": "agentMessage", "text": '{"action":"click","target":1}', "phase": phase}
    for method, data in [
        ("item/agentMessage/delta", {"delta": unsafe["text"]}),
        ("item/completed", {"item": unsafe}),
        ("turn/completed", {"turn": {"id": "turn", "status": "completed", "items": [unsafe]}}),
    ]:
        rpc.events.put_nowait({"method": method, "params": {"threadId": "thread", **data}})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(codex.generate(request, [], lambda _: None, desktop_prompt="planner"))
    assert exc.value.status_code == 502


def test_ccode_ignores_external_credentials(tmp_path, monkeypatch):
    external = tmp_path / "external"
    external.mkdir()
    (external / "auth.json").write_text("external")
    monkeypatch.setenv("CCODE_DATA_DIR", str(tmp_path / "ccode"))
    monkeypatch.setenv("CODEX_HOME", str(external))
    for key in ("CODEX_API_KEY", "OPENAI_API_KEY", "CHATGPT_AUTH_TOKEN", "CODEX_THREAD_ID"):
        monkeypatch.setenv(key, "private")
    env = codex.private_environment()
    private = tmp_path / "ccode" / "codex-account"
    assert env["CODEX_HOME"] == str(private.resolve())
    assert private.is_dir() and not (private / "auth.json").exists()
    assert not any(k in env for k in ("CODEX_API_KEY", "OPENAI_API_KEY", "CHATGPT_AUTH_TOKEN", "CODEX_THREAD_ID"))
    (private / "auth.json").write_text("independent")
    assert codex.private_environment()["CODEX_HOME"] == env["CODEX_HOME"]
    assert (external / "auth.json").read_text() == "external"
    assert codex.os.environ["CODEX_HOME"] == str(external)


def test_refuses_shared_codex_home(tmp_path, monkeypatch):
    monkeypatch.setenv("CCODE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-account"))
    with pytest.raises(HTTPException) as exc:
        codex.private_environment()
    assert exc.value.status_code == 503


def test_real_codex_bucket_overrides_generic_limits(rpc):
    rpc.responses["account/rateLimits/read"]["rateLimitsByLimitId"] = {"codex": {
        "primary": {"usedPercent": 100, "windowDurationMins": 43200, "resetsAt": 1798461502},
        "rateLimitReachedType": "rate_limit_reached", "credits": {"hasCredits": False}}}
    rpc.responses["model/list"]["data"][1].update(displayName="Display name", defaultReasoningEffort="medium")
    result = asyncio.run(codex.status())
    assert result["blocked"]
    assert result["limits"] == [{"minutes": 43200, "used": 100, "resetsAt": 1798461502}]
    assert result["models"][0]["label"] == "Display name"
    assert result["models"][0]["name"] == "visible"
    assert result["models"][0]["defaultEffort"] == "medium"
    rpc.responses["account/rateLimits/read"]["rateLimitsByLimitId"]["codex"]["credits"]["hasCredits"] = True
    assert not asyncio.run(codex.status()).get("blocked")


def test_response_in_completed_turn_without_deltas(rpc):
    req = SimpleNamespace(model="visible", reasoning_effort="low", codex_effort="medium", message="hello")
    rpc.events.put_nowait({"method": "turn/completed", "params": {"threadId": "thread",
        "turn": {"id": "turn", "status": "completed", "items": [{"type": "agentMessage", "text": "result"}]}}})
    assert asyncio.run(codex.generate(req, [], lambda _: None))[0] == "result"
    assert dict(rpc.calls)["turn/start"]["effort"] == "medium"


def test_failed_turn_reports_usage_limit(rpc):
    req = SimpleNamespace(model="visible", reasoning_effort="medium", message="hello")
    rpc.events.put_nowait({"method": "turn/completed", "params": {"threadId": "thread",
        "turn": {"id": "turn", "status": "failed", "error": {"codexErrorInfo": "usageLimitExceeded"}}}})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(codex.generate(req, [], lambda _: None))
    assert exc.value.status_code == 429


def test_codex_http_transport_and_retry_are_distinct_from_text(rpc):
    req = SimpleNamespace(model="visible", reasoning_effort="medium", message="hello")
    for method, event in [
        ("error", {"willRetry": True}),
        ("item/agentMessage/delta", {"delta": "hello"}),
        ("turn/completed", {"turn": {"id": "turn", "status": "completed"}}),
    ]:
        rpc.events.put_nowait({"method": method, "params": {"threadId": "thread", **event}})
    chunks, phases = [], []
    reply, _ = asyncio.run(codex.generate(req, [], chunks.append, progress=phases.append))
    assert dict(rpc.calls)["thread/start"]["modelProvider"] == "ccode_http"
    assert "supports_websockets=false" in codex._HTTP_CONFIG
    assert "requires_openai_auth=true" in codex._HTTP_CONFIG
    assert "base_url" not in codex._HTTP_CONFIG
    assert phases == ["connecting", "waiting", "retrying"]
    assert chunks == [reply] == ["hello"]


def test_turn_updates_only_codex_limits_without_extra_request(rpc):
    req = SimpleNamespace(model="visible", reasoning_effort="medium", message="hello")
    for bucket in ["other", "codex"]:
        rpc.events.put_nowait({"method": "account/rateLimits/updated", "params": {
            "rateLimits": {"limitId": bucket, "primary": {"usedPercent": 1, "windowDurationMins": 43200}}}})
    rpc.events.put_nowait({"method": "turn/completed", "params": {"threadId": "thread",
        "turn": {"id": "turn", "status": "completed", "items": [{"type": "agentMessage", "text": "hi"}]}}})
    windows = []
    reply, _ = asyncio.run(codex.generate(req, [], lambda _: None, on_limits=windows.extend))
    assert reply == "hi"
    assert windows == [{"minutes": 43200, "used": 1, "resetsAt": None}]
    assert "account/rateLimits/read" not in dict(rpc.calls)


def test_public_activity_summary_only(rpc):
    req = SimpleNamespace(model="visible", reasoning_effort="medium", message="hello")
    for item in [{"type": "reasoning", "id": "r", "summary": ["Public summary"], "content": ["private"]},
                 {"type": "agentMessage", "text": "hello"}]:
        rpc.events.put_nowait({"method":"item/completed", "params":{"threadId":"thread", "item":item}})
    rpc.events.put_nowait({"method":"turn/completed", "params":{"threadId":"thread","turn":{"id":"turn","status":"completed"}}})
    events = []
    asyncio.run(codex.generate(req, [], lambda _: None, activity=lambda *args: events.append(args)))
    assert ("Public summary", "summary-r") in events
    assert "private" not in repr(events)


def test_catalog_published_before_quota(rpc):
    stages = []
    def observe(stage, data):
        assert 'account/rateLimits/read' not in dict(rpc.calls)
        assert 'limits' not in data
        stages.append(stage)
    data = asyncio.run(codex.inspect_account(observe))
    assert stages == ['identity','models']
    assert data['limits']


def test_catalog_cache_is_short_lived_and_scoped(rpc, monkeypatch):
    monkeypatch.setattr(codex, "_catalogs", {})
    async def check():
        info = await codex.account(rpc)
        await codex.verified_models(rpc, info)
        await codex.verified_models(rpc, info, "visible")
        assert len([m for m, _ in rpc.calls if m == "model/list"]) == 1
        await codex.verified_models(rpc, info, "missing")
        await codex.verified_models(rpc, dict(info, email="other@example.org"), "visible")
        token = codex.profile.set("2")
        try:
            await codex.verified_models(rpc, info, "visible")
            key, stamp, models = codex._catalogs["2"]
            codex._catalogs["2"] = (key, stamp-61, models)
            await codex.verified_models(rpc, info, "visible")
        finally:
            codex.profile.reset(token)
        assert len([m for m, _ in rpc.calls if m == "model/list"]) == 5
    asyncio.run(check())


def test_prepared_session_is_single_use(monkeypatch):
    created = []
    @asynccontextmanager
    async def fresh():
        server = FakeServer()
        server.process = SimpleNamespace(returncode=None)
        created.append(server)
        async with server.open():
            yield server
    monkeypatch.setattr(codex, "session", fresh)
    monkeypatch.setattr(codex, "prewarm_enabled", True)
    async def check():
        codex.prepare_next()
        codex.prepare_next()
        for _ in range(10):
            if codex._ready:
                break
            await asyncio.sleep(0)
        assert len(created) == 1 and not created[0].calls
        token = codex.profile.set("2")
        async with codex.chat_session() as other:
            assert other is not created[0]
        codex.profile.reset(token)
        async with codex.chat_session() as first:
            assert first is created[0]
        assert first.closed
        async with codex.chat_session() as second:
            assert second is not first
        codex.prepare_next()
        for _ in range(10):
            await asyncio.sleep(0)
        await codex.clear_prepared(all_profiles=True)
        assert all(s.closed for s in created) and not codex._ready
    asyncio.run(check())


def test_windows_executable_discovers_codex_desktop_bin(tmp_path, monkeypatch):
    older = tmp_path / "OpenAI" / "Codex" / "bin" / "oldhash" / "codex.exe"
    newer = tmp_path / "OpenAI" / "Codex" / "bin" / "newhash" / "codex.exe"
    older.parent.mkdir(parents=True)
    newer.parent.mkdir(parents=True)
    older.write_bytes(b"MZ")
    newer.write_bytes(b"MZ")
    codex.os.utime(older.parent, (1000, 1000))
    codex.os.utime(newer.parent, (2000, 2000))
    monkeypatch.setattr(codex, "Path", type(tmp_path))
    monkeypatch.setattr(codex.os, "name", "nt")
    monkeypatch.setattr(codex.os, "access", lambda p, m: True)
    monkeypatch.setattr(codex.shutil, "which", lambda _: None)
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert codex.executable() == str(newer)
