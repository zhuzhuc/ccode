"""Tests for official GitHub MCP Server OAuth 2.1 + PKCE, Device Code Flow,
remote endpoint (https://api.githubcopilot.com/mcp), local binary config, and HTTP/SSE auth injection.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ccode import github_mcp, plugin_api
from ccode.github_mcp import (
    GITHUB_REMOTE_MCP_READONLY_URL,
    GITHUB_REMOTE_MCP_URL,
    GitHubMcpManager,
    build_authorize_url,
    generate_pkce_pair,
    normalize_toolsets,
)
from ccode.mcp import McpHttpClient, McpManager, McpServerConfig


class _FakeResp:
    def __init__(self, status_code: int = 200, payload: dict | None = None, text: str = "", headers: dict | None = None):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text else (json.dumps(payload) if payload is not None else "")
        self.content = self.text.encode("utf-8")
        self.headers = headers or {}

    def json(self):
        if self._payload is not None:
            return self._payload
        return json.loads(self.text)


def test_pkce_pair_and_authorize_url_rfc7636() -> None:
    verifier, challenge = generate_pkce_pair()
    assert len(verifier) >= 43
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    assert challenge == expected

    url = build_authorize_url(
        "https://github.com/login/oauth/authorize",
        client_id="Ov23liExample123",
        redirect_uri="http://127.0.0.1:43210/oauth/callback",
        state="state-xyz",
        code_challenge=challenge,
        resource=GITHUB_REMOTE_MCP_URL,
    )
    qs = parse_qs(urlsplit(url).query)
    assert qs["response_type"] == ["code"]
    assert qs["client_id"] == ["Ov23liExample123"]
    assert qs["code_challenge_method"] == ["S256"]
    assert qs["code_challenge"] == [challenge]
    assert qs["state"] == ["state-xyz"]
    assert qs["resource"] == [GITHUB_REMOTE_MCP_URL]


def test_remote_and_local_config_generation_never_persists_token(tmp_path: Path) -> None:
    mgr = GitHubMcpManager(store_dir=tmp_path / "connectors")
    mgr._access_token = "test-oauth-bearer-never-leak"

    remote_cfg = mgr.build_mcp_server_config()
    assert remote_cfg.name == "github"
    assert remote_cfg.transport == "http"
    assert remote_cfg.url == GITHUB_REMOTE_MCP_URL
    assert "X-MCP-Toolsets" in remote_cfg.headers
    assert "Authorization" not in remote_cfg.headers
    assert remote_cfg.auth.get("type") == "github_oauth"
    serialized = json.dumps(remote_cfg.to_dict(redact_secrets=True))
    assert "test-oauth-bearer-never-leak" not in serialized

    mgr._config.readonly = True
    mgr._config.endpoint = GITHUB_REMOTE_MCP_READONLY_URL
    mgr._config.toolsets = normalize_toolsets(["repos", "issues", "invalid_one"])
    ro_cfg = mgr.build_mcp_server_config()
    assert ro_cfg.url == GITHUB_REMOTE_MCP_READONLY_URL
    assert ro_cfg.headers["X-MCP-Readonly"] == "true"
    assert ro_cfg.headers["X-MCP-Toolsets"] == "repos,issues"
    assert "mutating" not in ro_cfg.permissions

    mgr._config.mode = "local"
    mgr._config.local_command = "github-mcp-server"
    mgr._config.oauth_client_id = "Ov23liCustomApp"
    mgr._config.gh_host = "https://ghe.example.com"
    local_cfg = mgr.build_mcp_server_config()
    assert local_cfg.transport == "stdio"
    assert local_cfg.command == "github-mcp-server"
    assert "--read-only" in local_cfg.args
    assert "--oauth-client-id" in local_cfg.args
    assert "Ov23liCustomApp" in local_cfg.args
    assert "--gh-host" in local_cfg.args
    assert "https://ghe.example.com" in local_cfg.args
    assert "GITHUB_PERSONAL_ACCESS_TOKEN" not in local_cfg.env


def test_http_client_injects_github_oauth_header_and_parses_sse(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    mgr = GitHubMcpManager(store_dir=tmp_path / "connectors")
    mgr._access_token = "test-runtime-bearer-token"
    monkeypatch.setattr(github_mcp, "get_github_mcp_manager", lambda: mgr)

    cfg = mgr.build_mcp_server_config()
    client = McpHttpClient(cfg)
    headers = client._build_headers()
    assert headers["Authorization"] == "Bearer test-runtime-bearer-token"
    assert "X-MCP-Toolsets" in headers
    assert "text/event-stream" in headers["Accept"]

    sse_body = (
        "event: message\n"
        'data: {"jsonrpc":"2.0","method":"notifications/progress","params":{"p":1}}\n\n'
        "event: message\n"
        'data: {"jsonrpc":"2.0","id":2,"result":{"tools":[{"name":"list_issues"}]}}\n\n'
    )
    msg = McpHttpClient._parse_sse_jsonrpc(sse_body, expected_id=2)
    assert msg is not None
    assert msg["id"] == 2
    assert msg["result"]["tools"][0]["name"] == "list_issues"


def test_pkce_loopback_flow_end_to_end(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    async def _run() -> None:
        mgr = GitHubMcpManager(store_dir=tmp_path / "connectors")
        mcp_mgr = McpManager([])

        async def fake_discover(endpoint_url: str, *, gh_host: str = "https://github.com", timeout: float = 8.0):
            return {
                "resource": endpoint_url,
                "protected_resource_discovered": True,
                "authorization_server_discovered": True,
                "authorization_server": "https://github.com/login/oauth",
                "authorization_endpoint": "https://github.com/login/oauth/authorize",
                "token_endpoint": "https://github.com/login/oauth/access_token",
                "device_authorization_endpoint": "https://github.com/login/device/code",
                "registration_endpoint": "",
                "scopes_supported": ["repo", "read:user"],
                "code_challenge_methods_supported": ["S256"],
            }

        captured_token_form: dict[str, str] = {}

        class _FakeHttp:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def post(self, url, data=None, json=None, headers=None, timeout=None):
                if "access_token" in url:
                    captured_token_form.update(data or {})
                    return _FakeResp(200, {"access_token": "test-pkce-verified-123", "token_type": "bearer"})
                return _FakeResp(404, {})

            async def get(self, url, headers=None):
                if url.endswith("/user"):
                    assert headers["Authorization"] == "Bearer test-pkce-verified-123"
                    return _FakeResp(200, {"login": "octocat", "name": "The Octocat", "avatar_url": "https://avatars/octo", "html_url": "https://github.com/octocat"})
                return _FakeResp(404, {})

        async def fake_add_server(cfg: McpServerConfig, *, grant_permissions: bool = True):
            mcp_mgr._configs[cfg.name] = cfg
            from ccode.mcp import McpServerStatus
            st = McpServerStatus(name=cfg.name, transport=cfg.transport, connected=True, alive=True, tool_count=12)
            mcp_mgr._statuses[cfg.name] = st
            return st

        monkeypatch.setattr(github_mcp, "discover_oauth_metadata", fake_discover)
        monkeypatch.setattr("ccode.llm.make_client", lambda *a, **kw: _FakeHttp())
        monkeypatch.setattr(mcp_mgr, "add_server", fake_add_server)

        res = await mgr.start_pkce_login(mcp_mgr, oauth_client_id="Ov23liPkceApp", open_browser=False)
        assert res["status"] == "pending"
        assert res["flow"] == "pkce"
        parsed_auth = urlsplit(res["authorize_url"])
        qs = parse_qs(parsed_auth.query)
        state = qs["state"][0]
        redirect_uri = qs["redirect_uri"][0]
        cb = urlsplit(redirect_uri)
        assert cb.hostname == "127.0.0.1"

        # Send real HTTP request to the local loopback callback server
        reader, writer = await asyncio.open_connection("127.0.0.1", cb.port)
        req = f"GET /oauth/callback?code=auth_code_999&state={state} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
        writer.write(req.encode("ascii"))
        await writer.drain()
        raw_resp = await asyncio.wait_for(reader.read(8192), timeout=3.0)
        writer.close()
        await writer.wait_closed()
        assert b"200 OK" in raw_resp

        if mgr._flow_task is not None:
            await asyncio.wait_for(mgr._flow_task, timeout=3.0)

        assert captured_token_form["code"] == "auth_code_999"
        assert captured_token_form["code_verifier"]
        st = mgr.status(mcp_mgr)
        assert st["authenticated"] is True
        assert st["auth_method"] == "oauth_pkce"
        assert st["user"]["login"] == "octocat"
        assert "test-pkce-verified-123" not in json.dumps(st)

        # Logout must wipe token from memory & disk
        after_logout = await mgr.logout(mcp_mgr)
        assert after_logout["authenticated"] is False
        assert mgr.get_access_token() == ""
        assert not (tmp_path / "connectors" / "github_oauth_token.json").exists()

    asyncio.run(_run())


def test_device_code_flow_polling_rfc8628(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    async def _run() -> None:
        mgr = GitHubMcpManager(store_dir=tmp_path / "connectors")
        mcp_mgr = McpManager([])
        poll_calls = 0

        class _FakeHttp:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def post(self, url, data=None, json=None, headers=None, timeout=None):
                nonlocal poll_calls
                if url.endswith("/login/device/code"):
                    return _FakeResp(
                        200,
                        {
                            "device_code": "dev_code_abc",
                            "user_code": "WDJB-MJHT",
                            "verification_uri": "https://github.com/login/device",
                            "expires_in": 900,
                            "interval": 1,
                        },
                    )
                if url.endswith("/login/oauth/access_token"):
                    poll_calls += 1
                    if poll_calls == 1:
                        return _FakeResp(200, {"error": "authorization_pending"})
                    return _FakeResp(200, {"access_token": "test-device-verified-456", "token_type": "bearer"})
                return _FakeResp(404, {})

            async def get(self, url, headers=None):
                if url.endswith("/user"):
                    return _FakeResp(200, {"login": "hubot", "name": "Hubot", "avatar_url": "", "html_url": "https://github.com/hubot"})
                return _FakeResp(404, {})

        async def fake_add_server(cfg: McpServerConfig, *, grant_permissions: bool = True):
            mcp_mgr._configs[cfg.name] = cfg
            from ccode.mcp import McpServerStatus
            st = McpServerStatus(name=cfg.name, transport=cfg.transport, connected=True, alive=True, tool_count=8)
            mcp_mgr._statuses[cfg.name] = st
            return st

        monkeypatch.setattr("ccode.llm.make_client", lambda *a, **kw: _FakeHttp())
        monkeypatch.setattr(mcp_mgr, "add_server", fake_add_server)
        orig_sleep = asyncio.sleep
        monkeypatch.setattr(asyncio, "sleep", lambda _s: orig_sleep(0.01))

        res = await mgr.start_device_login(mcp_mgr, oauth_client_id="Ov23liDeviceApp", open_browser=False)
        assert res["status"] == "pending"
        assert res["flow"] == "device"
        assert res["user_code"] == "WDJB-MJHT"
        assert res["verification_uri"] == "https://github.com/login/device"

        if mgr._flow_task is not None:
            await asyncio.wait_for(mgr._flow_task, timeout=3.0)

        assert poll_calls == 2
        st = mgr.status(mcp_mgr)
        assert st["authenticated"] is True
        assert st["auth_method"] == "device_flow"
        assert st["user"]["login"] == "hubot"

    asyncio.run(_run())


def test_plugin_api_github_routes_and_redacted_export(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    gh_mgr = GitHubMcpManager(store_dir=tmp_path / "connectors")
    gh_mgr._access_token = "test-never-export-token"
    mcp_mgr = McpManager([
        McpServerConfig(
            name="github",
            url=GITHUB_REMOTE_MCP_URL,
            headers={"X-MCP-Toolsets": "repos,issues", "Authorization": "Bearer raw_header_secret"},
            auth={"type": "github_oauth", "mode": "remote"},
            enabled=False,
        )
    ])
    monkeypatch.setattr(github_mcp, "get_github_mcp_manager", lambda: gh_mgr)

    app = FastAPI()
    app.include_router(plugin_api.router(lambda: mcp_mgr))
    client = TestClient(app)

    r_status = client.get("/api/mcp/github/status")
    assert r_status.status_code == 200
    body = r_status.json()
    assert body["default_remote_endpoint"] == GITHUB_REMOTE_MCP_URL
    assert "test-never-export-token" not in r_status.text

    r_cfg = client.post(
        "/api/mcp/github/configure",
        json={
            "mode": "remote",
            "readonly": True,
            "toolsets": ["repos", "pull_requests", "actions"],
            "oauth_client_id": "Ov23liRouteTest",
            "reconnect": False,
        },
    )
    assert r_cfg.status_code == 200
    cfg_body = r_cfg.json()
    assert cfg_body["readonly"] is True
    assert cfg_body["endpoint"] == GITHUB_REMOTE_MCP_READONLY_URL
    assert cfg_body["toolsets"] == ["repos", "pull_requests", "actions"]
    assert cfg_body["oauth_client_id"] == "Ov23liRouteTest"

    r_export = client.get("/api/mcp/export?redact_secrets=true")
    assert r_export.status_code == 200
    assert "raw_header_secret" not in r_export.text
    assert "test-never-export-token" not in r_export.text
    assert r_export.json()["servers"][0]["headers"]["Authorization"] == "***REDACTED***"
