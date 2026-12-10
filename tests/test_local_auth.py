"""Security tests for loopback Host/Origin checks and local session token auth."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def test_host_and_origin_guards_block_dns_rebinding_and_csrf(monkeypatch) -> None:
    from ccode.web import app

    monkeypatch.delenv("CCODE_AUTH_TOKEN", raising=False)
    with TestClient(app) as client:
        # Normal loopback request succeeds
        assert client.get("/api/version").status_code == 200

        # DNS rebinding Host header is rejected
        r_host = client.get("/api/version", headers={"Host": "evil.attacker.com:8765"})
        assert r_host.status_code == 403

        # Cross-origin website request is rejected
        r_origin = client.post(
            "/api/terminal/run",
            json={"command": "echo hi"},
            headers={"Origin": "https://evil.example.com"},
        )
        assert r_origin.status_code == 403

        # Sandboxed iframe `Origin: null` is rejected
        r_null = client.get("/api/version", headers={"Origin": "null"})
        assert r_null.status_code == 403

        # Same-origin loopback Origin is allowed
        r_ok = client.get("/api/version", headers={"Origin": "http://127.0.0.1:8765"})
        assert r_ok.status_code == 200


def test_session_token_gate_protects_http_cookie_bootstrap_and_api(monkeypatch) -> None:
    from ccode.web import app

    secret = "a" * 64
    monkeypatch.setenv("CCODE_AUTH_TOKEN", secret)

    with TestClient(app) as client:
        # Unauthenticated root & API requests are rejected with 401
        assert client.get("/").status_code == 401
        assert client.get("/api/version").status_code == 401
        assert client.post("/api/terminal/run", json={"command": "echo hi"}).status_code == 401

        # Wrong token is rejected
        assert client.get("/api/version", headers={"X-CCode-Token": "wrong"}).status_code == 401
        assert client.get("/api/version", headers={"Authorization": "Bearer wrong"}).status_code == 401

        # Static assets remain readable on loopback
        assert client.get("/static/win-ui.css").status_code == 200

        # Valid X-CCode-Token and Authorization Bearer pass
        assert client.get("/api/version", headers={"X-CCode-Token": secret}).status_code == 200
        assert client.get("/api/version", headers={"Authorization": f"Bearer {secret}"}).status_code == 200

        # Query token is NOT accepted on /api/* endpoints (only GET / bootstrap & WS)
        assert client.get(f"/api/version?token={secret}").status_code == 401

        # Bootstrap GET /?client=windows&token=<secret> sets HttpOnly SameSite=Strict cookie
        boot = client.get(f"/?client=windows&token={secret}")
        assert boot.status_code == 200
        set_cookie = boot.headers.get("set-cookie", "")
        assert f"ccode_auth={secret}" in set_cookie
        assert "HttpOnly" in set_cookie
        assert "SameSite=Strict" in set_cookie

        # Subsequent API requests using the session cookie succeed automatically
        assert client.get("/api/version").status_code == 200
        assert client.get("/").status_code == 200


@pytest.mark.skipif(os.name != "nt", reason="ConPTY WebSocket test runs on Windows")
def test_websocket_enforces_origin_and_session_token(monkeypatch) -> None:
    from ccode.web import app

    secret = "b" * 64
    monkeypatch.setenv("CCODE_AUTH_TOKEN", secret)

    with TestClient(app) as client:
        # Cross-origin WebSocket must be closed with 4403
        with pytest.raises(WebSocketDisconnect) as exc_origin:
            with client.websocket_connect(
                f"/ws/terminal/pty?token={secret}",
                headers={"Origin": "https://evil.example.com"},
            ):
                pass
        assert exc_origin.value.code == 4403

        # Missing token WebSocket must be closed with 4401
        with pytest.raises(WebSocketDisconnect) as exc_unauth:
            with client.websocket_connect("/ws/terminal/pty"):
                pass
        assert exc_unauth.value.code == 4401

        # Bootstrap cookie allows same-origin WebSocket connection
        assert client.get(f"/?token={secret}").status_code == 200
        with client.websocket_connect("/ws/terminal/pty") as ws:
            ws.send_json({"type": "resize", "cols": 80, "rows": 24})
