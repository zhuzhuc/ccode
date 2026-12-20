import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from ccode import antigravity as agy


@pytest.fixture
def file_login(tmp_path, monkeypatch):
    monkeypatch.setenv("CCODE_DATA_DIR", str(tmp_path))
    path = agy._token_file()
    path.parent.mkdir(parents=True)
    path.write_bytes(b"fixture")
    return path


def test_private_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("CCODE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("GOOGLE_API_KEY", "unused")
    monkeypatch.setenv("CODEX_HOME", "unused")
    env = agy.environment()
    assert env["HOME"] == env["USERPROFILE"] == str(tmp_path.resolve() / "antigravity-account")
    assert "GOOGLE_API_KEY" not in env and "CODEX_HOME" not in env


def test_quota_no_invented_values():
    assert agy.parse_usage({"groups": [{"displayName": "A", "windows": [
        {"period": "Weekly", "remaining_fraction": 0.72},
        {"period": "5h", "remainingPercent": 0}]}]}) == [
        {"label": "A · Weekly", "remaining": 72}, {"label": "A · 5h", "remaining": 0}]
    assert not agy.parse_usage([{"remainingPercent": False}, {"remainingPercent": 140}, {"used": 15}])


def test_models_without_waiting_for_usage(monkeypatch, file_login):
    command = AsyncMock(side_effect=[(1, ""), (0, ""), (0, "gemini-test  Gemini Test")])
    monkeypatch.setattr(agy, "command", command)
    assert not asyncio.run(agy.status())["loggedIn"]
    assert asyncio.run(agy.status())["models"] == [{"name": "gemini-test", "label": "Gemini Test"}]
    assert command.await_count == 3


def test_stream(monkeypatch, file_login):
    async def events():
        yield b'{"step_update":{"step_type":"agent_response","text_delta":"Hello"}}'
        yield b'{"event":"result","result":{"status":"SUCCESS","response":"Hello"}}'

    @asynccontextmanager
    async def process(*args, pipe):
        assert pipe and "--sandbox" in args
        yield SimpleNamespace(stdout=events(), stdin=Mock(drain=AsyncMock()))

    monkeypatch.setattr(agy, "process", process)
    monkeypatch.setattr(agy, "command", AsyncMock(return_value=(0, "")))
    chunks = []
    request = SimpleNamespace(message="hi", model="gemini-test")
    reply, _ = asyncio.run(agy.generate(request, [], chunks.append))
    assert reply == "Hello" == "".join(chunks)


def test_status_precedes_catalog(monkeypatch, file_login):
    command = AsyncMock(side_effect=[(0, ""), (0, "gemini-test  Gemini Test")])
    monkeypatch.setattr(agy, "command", command)
    seen = []
    def observe(stage, data):
        assert command.await_count == 1
        seen.append(stage)
    asyncio.run(agy.inspect_account(observe))
    assert seen == ["identity"]
    assert asyncio.run(agy.signed_in(reuse=True))
    assert command.await_count == 2


def test_effort_forwarded_and_persistent_session(monkeypatch):
    writes = []

    class FakeStdin:
        def __init__(self):
            self.closed = False
        def write(self, data):
            writes.append(data.decode("utf-8"))
        async def drain(self):
            pass
        def is_closing(self):
            return self.closed
        def close(self):
            self.closed = True

    class FakeStdout:
        def __init__(self):
            self.lines = [
                b'{"event":"init"}\n',
                b'{"step_update":{"step_type":"agent_response","text_delta":"round1"}}\n',
                b'{"event":"result","result":{"status":"SUCCESS","response":"round1"}}\n',
                b'{"step_update":{"step_type":"agent_response","text_delta":"round2"}}\n',
                b'{"event":"result","result":{"status":"SUCCESS","response":"round2"}}\n',
            ]
        def __aiter__(self):
            return self
        async def __anext__(self):
            if not self.lines:
                raise StopAsyncIteration
            return self.lines.pop(0)

    captured_args = []
    fake_stdin = FakeStdin()

    @asynccontextmanager
    async def fake_process(*args, pipe):
        captured_args.append(args)
        assert pipe
        yield SimpleNamespace(stdout=FakeStdout(), stdin=fake_stdin, returncode=None)

    monkeypatch.setattr(agy, "process", fake_process)
    monkeypatch.setattr(agy, "signed_in", AsyncMock(return_value=True))

    async def run():
        req = SimpleNamespace(message="hi", model="gemini-test", reasoning_effort="low")
        async with agy.open_session(req) as sess:
            r1 = await sess.send_turn("turn one", lambda _: None)
            assert not fake_stdin.closed
            r2 = await sess.send_turn("turn two", lambda _: None)
            assert r1[0] == "round1" and r2[0] == "round2"
        assert fake_stdin.closed

    asyncio.run(run())
    assert len(captured_args) == 1
    assert "--effort" in captured_args[0] and "low" in captured_args[0]
    assert len(writes) == 2


def test_effort_skipped_for_suffixed_model_and_warm_conversation_pool(monkeypatch):
    # Effort baked into model slug (e.g. gemini-4-hydrogen-high) must NOT receive --effort
    req_suffixed = SimpleNamespace(model="gemini-4-hydrogen-high", reasoning_effort="low")
    assert "--effort" not in agy._cli_args(req_suffixed)
    req_plain = SimpleNamespace(model="gemini-3-pro", reasoning_effort="low")
    assert "--effort" in agy._cli_args(req_plain)

    spawned = []

    class FakeStdin:
        def __init__(self):
            self.closed = False
            self.writes = []
        def write(self, data):
            self.writes.append(data.decode("utf-8"))
        async def drain(self):
            pass
        def is_closing(self):
            return self.closed
        def close(self):
            self.closed = True

    class FakeStdout:
        def __init__(self):
            self.lines = [
                b'{"event":"init"}\n',
                b'{"step_update":{"step_type":"agent_response","text_delta":"one"}}\n',
                b'{"event":"result","result":{"status":"SUCCESS","response":"one"}}\n',
                b'{"step_update":{"step_type":"agent_response","text_delta":"two"}}\n',
                b'{"event":"result","result":{"status":"SUCCESS","response":"two"}}\n',
            ]
        def __aiter__(self):
            return self
        async def __anext__(self):
            if not self.lines:
                raise StopAsyncIteration
            return self.lines.pop(0)

    class FakeChild:
        def __init__(self):
            self.stdin = FakeStdin()
            self.stdout = FakeStdout()
            self.returncode = None
            self.terminated = False
        def terminate(self):
            self.terminated = True
            self.returncode = 0
        async def wait(self):
            self.returncode = 0
            return 0

    async def fake_spawn(model, effort="", signature=None):
        child = FakeChild()
        spawned.append((model, child))
        return agy.StreamSession(child, signature=signature)

    monkeypatch.setattr(agy, "_spawn_persistent", fake_spawn)
    monkeypatch.setattr(agy, "signed_in", AsyncMock(return_value=True))
    monkeypatch.setattr(agy, "prewarm_enabled", True)

    async def run():
        req = SimpleNamespace(model="gemini-4-hydrogen-low", mode="ask", use_tools=False, folder_path=None, reasoning_effort="medium")
        # Pre-spawn standby process
        agy.prepare_next("gemini-4-hydrogen-low")
        for _ in range(10):
            if agy._standby:
                break
            await asyncio.sleep(0)
        assert len(spawned) == 1

        # Turn 1 claims standby process (no extra spawn before replenish)
        sess1, cont1 = await agy.acquire_conversation_session(req, "cid-warm")
        assert cont1 is False
        r1 = await sess1.send_turn("hello", lambda _: None)
        assert r1[0] == "one"
        await agy.finish_conversation_session("cid-warm", sess1, keep=True)

        # Turn 2 reuses the exact same conversation process (is_continuation=True!)
        sess2, cont2 = await agy.acquire_conversation_session(req, "cid-warm")
        assert cont2 is True and sess2 is sess1
        r2 = await sess2.send_turn("follow up", lambda _: None)
        assert r2[0] == "two"
        await agy.finish_conversation_session("cid-warm", sess2, keep=True)

        # Invalidation terminates and removes it cleanly
        await agy.invalidate_conversation("cid-warm")
        assert sess1.child.terminated
        await agy.clear_prepared(all_profiles=True)
        assert not agy._standby and not agy._convo_sessions

    asyncio.run(run())


def test_ineligible_account_reports_notice_instead_of_silent_empty_catalog(monkeypatch, file_login):
    monkeypatch.setattr(agy, "command", AsyncMock(side_effect=[(0, ""), (1, "")]))
    monkeypatch.setattr(agy, "failure_reason", AsyncMock(return_value=agy.describe_failure(
        "Fetching available models...\nError: Eligibility check failed: Your current account is not "
        "eligible for Antigravity, because it is not currently available in your location.")))
    data = asyncio.run(agy.inspect_account())
    assert data["loggedIn"] and data["models"] == []
    assert "地区" in data["notice"] and "不是 ccode 故障" in data["notice"]
    assert agy.describe_failure("Error: boom happened").endswith("boom happened")


def test_windows_executable_discovers_localappdata_agy(tmp_path, monkeypatch):
    agy_bin = tmp_path / "agy" / "bin" / "agy.exe"
    agy_bin.parent.mkdir(parents=True)
    agy_bin.write_bytes(b"MZ")
    monkeypatch.setattr(agy, "Path", type(tmp_path))
    monkeypatch.setattr(agy.os, "name", "nt")
    monkeypatch.setattr(agy.os, "access", lambda p, m: True)
    monkeypatch.setattr(agy.shutil, "which", lambda _: None)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert agy.executable() == str(agy_bin)


def test_account_proxy_modes_and_env_injection(tmp_path, monkeypatch):
    from ccode import codex_provider as codex, configuration as cfg

    monkeypatch.setenv("CCODE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cfg.urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:7897"})

    # Default mode syncs system proxy (Clash Verge)
    status = cfg.account_proxy_status(probe_ports=False)
    assert status["mode"] == "system"
    assert status["effective"] == "http://127.0.0.1:7897"
    assert "Clash" in status["source"]
    assert agy.environment()["HTTPS_PROXY"] == "http://127.0.0.1:7897"
    assert codex.private_environment()["HTTPS_PROXY"] == "http://127.0.0.1:7897"
    assert "127.0.0.1" in agy.environment()["NO_PROXY"]

    # Custom mode normalizes host:port shorthand and overrides system proxy
    custom = cfg.set_account_proxy_config("custom", "127.0.0.1:10809")
    assert custom["mode"] == "custom"
    assert custom["effective"] == "http://127.0.0.1:10809"
    assert agy.environment()["HTTPS_PROXY"] == "http://127.0.0.1:10809"
    assert codex.private_environment()["HTTPS_PROXY"] == "http://127.0.0.1:10809"

    # Direct mode strips all proxy variables
    direct = cfg.set_account_proxy_config("direct")
    assert direct["mode"] == "direct" and direct["effective"] == ""
    assert "HTTPS_PROXY" not in agy.environment()
    assert "HTTPS_PROXY" not in codex.private_environment()

    # HTTP route integration check (prevents 422 body-schema regressions)
    from fastapi.testclient import TestClient
    from ccode import web

    client = TestClient(web.app)
    r_get = client.get("/api/accounts/proxy")
    assert r_get.status_code == 200
    assert r_get.json()["mode"] == "direct"
    r_post = client.post("/api/accounts/proxy", json={"mode": "system", "url": ""})
    assert r_post.status_code == 200
    assert r_post.json()["effective"] == "http://127.0.0.1:7897"
    r_bad = client.post("/api/accounts/proxy", json={"mode": "custom", "url": "not-a-proxy"})
    assert r_bad.status_code == 400


def test_login_succeeds_with_warning_when_eligibility_fails_after_oauth(monkeypatch, file_login):
    agy._verified_at.clear()
    agy._identities.clear()
    monkeypatch.setattr(
        agy,
        "command_with_stderr",
        AsyncMock(return_value=(1, "", "Error: Eligibility check failed: Your current account is not eligible for Antigravity, because it is not currently available in your location.")),
    )
    monkeypatch.setattr(
        agy,
        "command",
        AsyncMock(return_value=(0, "Signed in as semcius8@gmail.com (Google OAuth).")),
    )
    res = asyncio.run(agy.login())
    assert res["ok"] is True
    assert res["email"] == "semcius8@gmail.com"
    assert "地区" in res["warning"]


def test_parse_status_email_and_usage_meta():
    assert agy.parse_status_email("Signed in as alice.dev@gmail.com (Google OAuth).") == "alice.dev@gmail.com"
    meta = agy.parse_usage_meta({
        "account": {"email": "alice.dev@gmail.com", "planName": "Google AI Ultra"},
        "groups": [{"displayName": "Gemini", "windows": [{"period": "5h", "remaining_fraction": 0.8}]}],
    })
    assert meta == {"email": "alice.dev@gmail.com", "plan": "Google AI Ultra"}


def test_app_startup_does_not_prewarm_antigravity(file_login, monkeypatch):
    from ccode import web

    monkeypatch.setattr(web.mcp_manager, "connect_all", AsyncMock())
    monkeypatch.setattr(agy, "signed_in", AsyncMock(return_value=True))
    monkeypatch.setattr(agy, "command", AsyncMock(return_value=(0, "gemini-test  Test")))
    monkeypatch.setattr(agy, "prepare_next", Mock())

    async def run():
        async with web.lifespan(web.app):
            # Wait through the delayed startup pass, even with a valid ccode profile.
            await asyncio.sleep(2.7)
            agy.signed_in.assert_not_awaited()
            agy.command.assert_not_awaited()
            agy.prepare_next.assert_not_called()

    asyncio.run(run())
    assert file_login.read_bytes() == b"fixture"


def test_old_profile_does_not_activate_local_account(tmp_path, monkeypatch):
    from ccode import web

    monkeypatch.setenv("CCODE_DATA_DIR", str(tmp_path))
    root = tmp_path / "antigravity-account"
    (root / ".gemini").mkdir(parents=True)
    legacy = root / ".ccode-keyring-vault.bin"
    legacy.write_bytes(b"legacy")
    (root / ".gemini" / "antigravity-unified-session").write_text("legacy")
    monkeypatch.setattr(agy, "_verified_at", {"1": agy.time.monotonic()})
    monkeypatch.setattr(agy, "_identities", {"1": {"email": "old@example.invalid"}})
    monkeypatch.setattr(agy, "prewarm_enabled", True)
    spawn = AsyncMock(side_effect=AssertionError("unexpected CLI launch"))
    monkeypatch.setattr(agy.asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(agy, "prepare_next", Mock(side_effect=AssertionError("unexpected prewarm")))
    monkeypatch.setattr(web, "_ACCOUNTS_QUOTA_CACHE", {"data": None, "at": 0.0})

    async def run():
        assert not web._detect_provider_auth_state("antigravity")
        assert not await agy.signed_in(reuse=True)
        assert not (await agy.status())["loggedIn"]
        assert not (await agy.limits())["email"]
        await agy.prewarm_endpoint({"model": "gemini-test"})
        assert not (await web.get_accounts_quotas(refresh=True))["accounts"]
        assert (await agy.logout())["ok"]
        spawn.assert_not_awaited()

    asyncio.run(run())
    assert legacy.read_bytes() == b"legacy"


def test_file_login_isolated_across_commands_and_persistent_sessions(tmp_path, monkeypatch):
    from ccode.account_profile import profile

    monkeypatch.setenv("CCODE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AGY_CLI_FORCE_FILE_TOKEN_STORAGE", "false")
    monkeypatch.setenv("AGY_UNIFIED_LOGIN", "true")
    binary = tmp_path / "agy.exe"
    binary.write_bytes(b"fixture AGY_CLI_FORCE_FILE_TOKEN_STORAGE")
    monkeypatch.setattr(agy, "executable", lambda: str(binary))
    calls = []

    async def spawn(exe, *args, env, **kwargs):
        assert exe == str(binary)
        assert env["AGY_CLI_FORCE_FILE_TOKEN_STORAGE"] == "true"
        assert env["AGY_UNIFIED_LOGIN"] == "false"
        slot = profile.get()
        home = tmp_path.resolve() / ("antigravity-account" if slot == "1" else "antigravity-account-" + slot)
        assert env["HOME"] == env["USERPROFILE"] == str(home)
        path = home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"
        calls.append((slot, args[0]))
        if args == ("login",):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(slot)
        else:
            assert path.read_text() == slot
        return SimpleNamespace(returncode=0, stdin=None, communicate=AsyncMock(return_value=(b"", b"")))

    monkeypatch.setattr(agy.asyncio, "create_subprocess_exec", spawn)

    async def run():
        for slot in ("1", "2", "3"):
            token = profile.set(slot)
            try:
                assert not await agy.signed_in(reuse=True)
                assert (await agy.login())["ok"]
                await agy.command("models")
                await agy.usage_details()
                session = await agy._spawn_persistent("gemini-test")
                await session.close()
                assert [op for s, op in calls if s == slot] == ["login", "login", "models", "usage", "--input-format"]
            finally:
                profile.reset(token)
        token = profile.set("2")
        try:
            assert (await agy.logout())["ok"]
            assert not agy.has_file_login()
        finally:
            profile.reset(token)
        assert agy.has_file_login()
        assert (tmp_path / "antigravity-account-3" / ".gemini" / "antigravity-cli" / "antigravity-oauth-token").read_text() == "3"
        assert all(op != "logout" for _, op in calls)

    asyncio.run(run())


def test_unsupported_cli_fails_before_process_start(file_login, monkeypatch):
    binary = file_login.parent / "old-agy.exe"
    binary.write_bytes(b"fixture without isolated storage")
    monkeypatch.setattr(agy, "executable", lambda: str(binary))
    spawn = AsyncMock()
    monkeypatch.setattr(agy.asyncio, "create_subprocess_exec", spawn)

    async def run():
        for operation in (agy.login(), agy.status(), agy._spawn_persistent("gemini-test")):
            with pytest.raises(agy.HTTPException, match="独立登录"):
                await operation
        spawn.assert_not_awaited()

    asyncio.run(run())
