import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from ccode import antigravity as agy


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


def test_models_without_waiting_for_usage(monkeypatch):
    command = AsyncMock(side_effect=[(1, ""), (0, ""), (0, "gemini-test  Gemini Test")])
    monkeypatch.setattr(agy, "command", command)
    assert not asyncio.run(agy.status())["loggedIn"]
    assert asyncio.run(agy.status())["models"] == [{"name": "gemini-test", "label": "Gemini Test"}]
    assert command.await_count == 3


def test_stream(monkeypatch):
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


def test_status_precedes_catalog(monkeypatch):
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
