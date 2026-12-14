"""Tests for isolated Claude account provider (OAuth, model discovery, quota tracking, streaming chat)."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx
from fastapi.testclient import TestClient

from ccode import claude_provider, web
from ccode.account_profile import profile


def _reset_claude_caches():
    claude_provider._catalogs.clear()
    claude_provider._profiles.clear()
    claude_provider._usage_cache.clear()
    claude_provider._usage_backoff.clear()
    web._ACCOUNTS_QUOTA_CACHE["at"] = 0.0
    web._ACCOUNTS_QUOTA_CACHE["data"] = None


def test_parse_models_payload_sorts_and_marks_thinking_models():
    payload = {
        "data": [
            {"id": "claude-3-5-haiku-20241022", "display_name": "Claude 3.5 Haiku"},
            {"id": "claude-sonnet-4-6", "display_name": "Claude Sonnet 4.6"},
            {"id": "claude-opus-4-6", "display_name": "Claude Opus 4.6"},
            {"id": "claude-haiku-4-5-20251001", "display_name": "Claude Haiku 4.5"},
            {"id": "non-claude-model", "display_name": "Ignored"},
        ]
    }
    models = claude_provider.parse_models_payload(payload)
    names = [m["name"] for m in models]
    assert "non-claude-model" not in names
    assert names[0] == "claude-sonnet-4-6"
    assert names[1] == "claude-opus-4-6"
    assert models[0]["default"] is True
    assert models[0]["efforts"] == ["low", "medium", "high", "max"]
    assert models[-1]["name"] == "claude-3-5-haiku-20241022"
    assert models[-1]["efforts"] == []


def test_parse_usage_payload_and_blocked_detection():
    payload = {
        "five_hour": {"utilization": 33.5, "resets_at": "2026-12-15T07:00:00+00:00"},
        "seven_day": {"utilization": 100.0, "resets_at": "2026-12-20T00:00:00Z"},
        "seven_day_sonnet": {"utilization": 12.0, "resets_at": "2026-12-20T00:00:00Z"},
        "seven_day_opus": None,
        "extra_usage": {"is_enabled": False},
    }
    windows, blocked, extra = claude_provider.parse_usage_payload(payload)
    assert len(windows) == 3
    assert windows[0]["key"] == "five_hour"
    assert windows[0]["used"] == 33.5
    assert windows[0]["remaining"] == 66.5
    assert isinstance(windows[0]["resetsAt"], float)
    assert windows[1]["key"] == "seven_day"
    assert windows[1]["remaining"] == 0.0
    assert windows[2]["key"] == "seven_day_sonnet"
    assert blocked is True
    assert extra is None

    # Extra usage enabled clears hard block
    payload["extra_usage"] = {"is_enabled": True, "monthly_limit": 5000, "used_credits": 120, "utilization": 2.4}
    _, blocked2, extra2 = claude_provider.parse_usage_payload(payload)
    assert blocked2 is False
    assert extra2 and extra2["enabled"] is True


def test_parse_ratelimit_headers():
    headers = {
        "anthropic-ratelimit-unified-5h-utilization": "0.42",
        "anthropic-ratelimit-unified-5h-reset": "1797240000",
        "anthropic-ratelimit-unified-7d-utilization": "0.15",
        "anthropic-ratelimit-unified-7d-reset": "1797600000",
    }
    windows = claude_provider.parse_ratelimit_headers(headers)
    assert len(windows) == 2
    assert windows[0]["used"] == 42.0
    assert windows[0]["remaining"] == 58.0
    assert windows[1]["used"] == 15.0
    assert windows[1]["remaining"] == 85.0


def test_slot_isolation_and_endpoints(tmp_path, monkeypatch):
    _reset_claude_caches()
    monkeypatch.setenv("CCODE_DATA_DIR", str(tmp_path))

    def fake_transport(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={
                "data": [
                    {"id": "claude-sonnet-4-6", "display_name": "Claude Sonnet 4.6"},
                    {"id": "claude-opus-4-6", "display_name": "Claude Opus 4.6"},
                ]
            })
        if request.url.path == "/api/oauth/profile":
            return httpx.Response(200, json={
                "account": {"email": "alice@example.com", "display_name": "Alice"},
                "organization": {"organization_type": "claude_max", "rate_limit_tier": "default_claude_max_5x"},
            })
        if request.url.path == "/api/oauth/usage":
            return httpx.Response(200, json={
                "five_hour": {"utilization": 24.0, "resets_at": "2026-12-15T12:00:00Z"},
                "seven_day": {"utilization": 10.0, "resets_at": "2026-12-21T00:00:00Z"},
            })
        return httpx.Response(404)

    monkeypatch.setattr(
        claude_provider,
        "_http_client",
        lambda *, timeout=20.0: httpx.AsyncClient(transport=httpx.MockTransport(fake_transport)),
    )
    monkeypatch.setattr(claude_provider, "_discover_cli_credentials", lambda: None)

    client = TestClient(web.app)

    # Signed out by default on slot 1 and slot 2
    r0 = client.get("/api/claude/status", headers={"X-Ccode-Profile": "1"})
    assert r0.status_code == 200
    assert r0.json()["loggedIn"] is False

    # Reject invalid token prefix
    r_bad = client.post("/api/claude/import", json={"token": "not-a-claude-token"}, headers={"X-Ccode-Profile": "1"})
    assert r_bad.status_code == 400

    # Import valid Setup Token into slot 1 only
    r_imp = client.post(
        "/api/claude/import",
        json={"token": "sk-ant-oat01-test-token-123456"},
        headers={"X-Ccode-Profile": "1"},
    )
    assert r_imp.status_code == 200
    assert r_imp.json()["ok"] is True

    # Slot 1 sees models, plan, email, and quota windows
    r1 = client.get("/api/claude/status", headers={"X-Ccode-Profile": "1"})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["loggedIn"] is True
    assert d1["plan"] == "Claude Max"
    assert d1["email"] == "alice@example.com"
    assert [m["name"] for m in d1["models"]] == ["claude-sonnet-4-6", "claude-opus-4-6"]
    assert len(d1["limits"]) == 2
    assert d1["limits"][0]["remaining"] == 76.0

    # Slot 2 remains completely isolated & logged out
    r2 = client.get("/api/claude/status", headers={"X-Ccode-Profile": "2"})
    assert r2.status_code == 200
    assert r2.json()["loggedIn"] is False

    # Bootstrap NDJSON stream works for claude provider
    r_boot = client.get("/api/accounts/claude/bootstrap", headers={"X-Ccode-Profile": "1"})
    assert r_boot.status_code == 200
    stages = [json.loads(line)["stage"] for line in r_boot.text.splitlines() if line.strip()]
    assert "identity" in stages
    assert "models" in stages
    assert stages[-1] == "done"

    # /api/accounts/quotas includes connected Claude account card
    r_q = client.get("/api/accounts/quotas?refresh=1")
    assert r_q.status_code == 200
    claude_cards = [a for a in r_q.json()["accounts"] if a["provider"] == "claude"]
    assert len(claude_cards) == 1
    assert claude_cards[0]["plan"] == "Claude Max"
    assert claude_cards[0]["label"] == "Claude · #1"
    assert claude_cards[0]["email"] == "alice@example.com"
    assert len(claude_cards[0]["windows"]) == 2

    # Logout clears slot 1
    r_out = client.post("/api/claude/logout", headers={"X-Ccode-Profile": "1"})
    assert r_out.status_code == 200
    r1_after = client.get("/api/claude/status", headers={"X-Ccode-Profile": "1"})
    assert r1_after.json()["loggedIn"] is False


def test_claude_generate_streams_thinking_text_and_ratelimits(tmp_path, monkeypatch):
    _reset_claude_caches()
    monkeypatch.setenv("CCODE_DATA_DIR", str(tmp_path))

    async def _run():
        tok = profile.set("1")
        try:
            claude_provider._write_credentials({
                "accessToken": "sk-ant-oat01-live-token",
                "authMode": "setup_token",
            })

            sse_body = "\n".join([
                'event: message_start',
                'data: {"type":"message_start","message":{"usage":{"input_tokens":120,"cache_read_input_tokens":40}}}',
                '',
                'event: content_block_delta',
                'data: {"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":"Inspecting request..."}}',
                '',
                'event: content_block_delta',
                'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Hello "}}',
                '',
                'event: content_block_delta',
                'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Claude!"}}',
                '',
                'event: message_delta',
                'data: {"type":"message_delta","usage":{"output_tokens":18}}',
                '',
            ]).encode("utf-8")

            def fake_stream(request: httpx.Request) -> httpx.Response:
                assert request.url.path == "/v1/messages"
                assert request.headers["authorization"] == "Bearer sk-ant-oat01-live-token"
                return httpx.Response(
                    200,
                    content=sse_body,
                    headers={
                        "content-type": "text/event-stream",
                        "anthropic-ratelimit-unified-5h-utilization": "0.25",
                        "anthropic-ratelimit-unified-5h-reset": "1797250000",
                    },
                )

            monkeypatch.setattr(
                claude_provider,
                "_http_client",
                lambda *, timeout=20.0: httpx.AsyncClient(transport=httpx.MockTransport(fake_stream)),
            )

            deltas: list[str] = []
            thoughts: list[str] = []
            seen_limits: list[dict[str, object]] = []
            req = SimpleNamespace(
                model="claude-sonnet-4-6",
                message="Say hi",
                mode="ask",
                use_tools=False,
                folder_path=None,
                reasoning_effort="high",
                max_output_tokens=8192,
            )
            reply, usage = await claude_provider.generate(
                req, [], deltas.append,
                on_limits=seen_limits.extend,
                activity=lambda text, key="activity": thoughts.append(f"{key}:{text}"),
            )
            assert reply == "Hello Claude!"
            assert "".join(deltas) == "Hello Claude!"
            assert usage == {"prompt_tokens": 120, "cached_tokens": 40, "completion_tokens": 18}
            assert any("claude-thought:Inspecting request..." in t for t in thoughts)
            assert len(seen_limits) == 1
            assert seen_limits[0]["remaining"] == 75.0
        finally:
            profile.reset(tok)

    asyncio.run(_run())


def test_claude_token_refresh_and_fallback_models(tmp_path, monkeypatch):
    _reset_claude_caches()
    monkeypatch.setenv("CCODE_DATA_DIR", str(tmp_path))

    async def _run():
        tok = profile.set("1")
        try:
            claude_provider._write_credentials({
                "accessToken": "expired-token",
                "refreshToken": "refresh-xyz",
                "expiresAt": 1000,  # already expired
                "authMode": "oauth",
            })

            def fake_transport(request: httpx.Request) -> httpx.Response:
                if request.url.path == "/v1/oauth/token":
                    body = json.loads(request.content.decode("utf-8"))
                    assert body["grant_type"] == "refresh_token"
                    assert body["refresh_token"] == "refresh-xyz"
                    return httpx.Response(200, json={
                        "access_token": "fresh-access-token",
                        "refresh_token": "fresh-refresh-token",
                        "expires_in": 7200,
                    })
                if request.url.path == "/v1/models":
                    assert request.headers["authorization"] == "Bearer fresh-access-token"
                    return httpx.Response(403, json={"error": {"message": "restricted"}})
                return httpx.Response(404)

            monkeypatch.setattr(
                claude_provider,
                "_http_client",
                lambda *, timeout=20.0: httpx.AsyncClient(transport=httpx.MockTransport(fake_transport)),
            )

            creds = await claude_provider.ensure_credentials()
            assert creds and creds["accessToken"] == "fresh-access-token"
            assert claude_provider.read_credentials()["refreshToken"] == "fresh-refresh-token"

            models, notice, auth_failed = await claude_provider.fetch_models(creds, reuse=False)
            assert auth_failed is False
            assert len(models) >= 3
            assert any(m["name"] == "claude-sonnet-4-6" for m in models)
        finally:
            profile.reset(tok)

    asyncio.run(_run())
