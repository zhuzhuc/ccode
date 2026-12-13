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
