"""Official GitHub MCP Server connector with native OAuth 2.1 + PKCE, Device Code Flow,
remote hosted endpoint (https://api.githubcopilot.com/mcp), and local binary support.

Security invariants:
- OAuth access tokens are NEVER written to mcp.json, NEVER exported via /api/mcp/export,
  and NEVER returned in API responses.
- Tokens live in memory and (optionally, when persist_token=True) inside an isolated
  0o600 file under <data_dir>/connectors/github_oauth_token.json.
- Local loopback OAuth callbacks bind strictly to 127.0.0.1 on an ephemeral port and
  validate cryptographic CSRF state + S256 PKCE code_verifier.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import time
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from ccode.configuration import data_dir, write_json_atomic
from ccode.mcp import McpManager, McpServerConfig, McpServerStatus

GITHUB_MCP_REPO = "https://github.com/github/github-mcp-server"
GITHUB_MCP_SERVER_NAME = "github"
GITHUB_REMOTE_MCP_URL = "https://api.githubcopilot.com/mcp"
GITHUB_REMOTE_MCP_READONLY_URL = "https://api.githubcopilot.com/mcp/readonly"
GITHUB_DEFAULT_HOST = "https://github.com"
GITHUB_DEFAULT_API_BASE = "https://api.github.com"

VALID_GITHUB_TOOLSETS: tuple[str, ...] = (
    "context",
    "repos",
    "issues",
    "pull_requests",
    "actions",
    "releases",
    "code_security",
)
DEFAULT_GITHUB_TOOLSETS: tuple[str, ...] = (
    "context",
    "repos",
    "issues",
    "pull_requests",
    "actions",
)
DEFAULT_OAUTH_SCOPES: tuple[str, ...] = (
    "repo",
    "read:org",
    "workflow",
    "read:user",
)

_LOOPBACK_TIMEOUT_S = 300.0
_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9._-]{4,128}$")


def normalize_toolsets(raw: Any) -> list[str]:
    """Validate and deduplicate GitHub MCP toolset names."""
    if raw is None:
        return list(DEFAULT_GITHUB_TOOLSETS)
    if isinstance(raw, str):
        items = [part.strip().lower() for part in raw.split(",") if part.strip()]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(part or "").strip().lower() for part in raw if str(part or "").strip()]
    else:
        return list(DEFAULT_GITHUB_TOOLSETS)
    valid = set(VALID_GITHUB_TOOLSETS)
    out = [item for item in dict.fromkeys(items) if item in valid]
    return out or list(DEFAULT_GITHUB_TOOLSETS)


def normalize_gh_host(raw: str | None) -> str:
    """Normalize a GitHub host URL (default https://github.com)."""
    text = str(raw or "").strip().rstrip("/")
    if not text:
        return GITHUB_DEFAULT_HOST
    parsed = urlsplit(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("GitHub host must be a valid http(s) URL without embedded credentials")
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme}://{parsed.hostname}{port}"


def normalize_remote_endpoint(raw: str | None, *, readonly: bool = False) -> str:
    """Normalize the remote GitHub MCP endpoint URL."""
    text = str(raw or "").strip()
    if not text:
        return GITHUB_REMOTE_MCP_READONLY_URL if readonly else GITHUB_REMOTE_MCP_URL
    parsed = urlsplit(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("MCP endpoint must be a valid http(s) URL without embedded credentials")
    return text


def github_api_base(gh_host: str) -> str:
    """Map a GitHub web host to its REST API base URL."""
    host = normalize_gh_host(gh_host)
    parsed = urlsplit(host)
    if (parsed.hostname or "").lower() == "github.com":
        return GITHUB_DEFAULT_API_BASE
    return f"{host}/api/v3"


def generate_pkce_pair() -> tuple[str, str]:
    """Generate an RFC 7636 PKCE (code_verifier, S256 code_challenge) pair."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorize_url(
    authorization_endpoint: str,
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    scopes: list[str] | tuple[str, ...] = DEFAULT_OAUTH_SCOPES,
    resource: str = "",
) -> str:
    """Build an OAuth 2.1 Authorization Code + PKCE URL."""
    params: dict[str, str] = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": " ".join(scopes),
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    if resource:
        params["resource"] = resource
    sep = "&" if "?" in authorization_endpoint else "?"
    return f"{authorization_endpoint}{sep}{urlencode(params)}"


def detect_local_github_mcp_binary() -> str | None:
    """Locate an installed official github-mcp-server binary if available."""
    names = ("github-mcp-server.exe", "github-mcp-server") if os.name == "nt" else ("github-mcp-server",)
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    home = Path.home()
    candidates = [
        home / ".local" / "bin",
        home / "go" / "bin",
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
    ]
    for directory in candidates:
        for name in names:
            path = directory / name
            if path.is_file() and os.access(path, os.X_OK):
                return str(path)
    return None


def detect_gh_cli() -> str | None:
    """Return path to official GitHub CLI (`gh`) if installed."""
    return shutil.which("gh.exe") if os.name == "nt" else shutil.which("gh")


def detect_docker_cli() -> str | None:
    """Return path to Docker CLI if installed (for ghcr.io/github/github-mcp-server)."""
    return shutil.which("docker.exe") if os.name == "nt" else shutil.which("docker")


async def discover_oauth_metadata(
    endpoint_url: str,
    *,
    gh_host: str = GITHUB_DEFAULT_HOST,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Discover RFC 9728 Protected Resource + RFC 8414 Authorization Server metadata."""
    host = normalize_gh_host(gh_host)
    parsed = urlsplit(endpoint_url)
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
    path = (parsed.path or "").rstrip("/")

    result: dict[str, Any] = {
        "resource": endpoint_url,
        "protected_resource_discovered": False,
        "authorization_server_discovered": False,
        "authorization_server": f"{host}/login/oauth",
        "authorization_endpoint": f"{host}/login/oauth/authorize",
        "token_endpoint": f"{host}/login/oauth/access_token",
        "device_authorization_endpoint": f"{host}/login/device/code",
        "registration_endpoint": "",
        "scopes_supported": list(DEFAULT_OAUTH_SCOPES),
        "code_challenge_methods_supported": ["S256"],
    }

    if not origin:
        return result

    from ccode.llm import make_client

    prm_urls = []
    if path:
        prm_urls.append(f"{origin}/.well-known/oauth-protected-resource{path}")
    prm_urls.append(f"{origin}/.well-known/oauth-protected-resource")

    try:
        async with make_client(origin, timeout=timeout) as client:
            for prm_url in prm_urls:
                try:
                    resp = await client.get(prm_url, headers={"Accept": "application/json"})
                    if resp.status_code == 200:
                        body = resp.json()
                        if isinstance(body, dict):
                            result["protected_resource_discovered"] = True
                            servers = body.get("authorization_servers")
                            if isinstance(servers, list) and servers and isinstance(servers[0], str):
                                result["authorization_server"] = servers[0].rstrip("/")
                            scopes = body.get("scopes_supported")
                            if isinstance(scopes, list) and scopes:
                                result["scopes_supported"] = [str(s) for s in scopes if str(s).strip()]
                            break
                except Exception:
                    continue

            auth_srv = str(result["authorization_server"]).rstrip("/")
            auth_parsed = urlsplit(auth_srv)
            auth_origin = f"{auth_parsed.scheme}://{auth_parsed.netloc}" if auth_parsed.scheme and auth_parsed.netloc else ""
            auth_path = (auth_parsed.path or "").rstrip("/")
            as_urls = []
            if auth_origin:
                if auth_path:
                    as_urls.append(f"{auth_origin}/.well-known/oauth-authorization-server{auth_path}")
                as_urls.append(f"{auth_origin}/.well-known/oauth-authorization-server")
            as_urls.append(f"{auth_srv}/.well-known/oauth-authorization-server")

            for as_url in dict.fromkeys(as_urls):
                try:
                    resp = await client.get(as_url, headers={"Accept": "application/json"})
                    if resp.status_code == 200:
                        body = resp.json()
                        if isinstance(body, dict):
                            result["authorization_server_discovered"] = True
                            for key in (
                                "authorization_endpoint",
                                "token_endpoint",
                                "device_authorization_endpoint",
                                "registration_endpoint",
                            ):
                                val = body.get(key)
                                if isinstance(val, str) and val.strip():
                                    result[key] = val.strip()
                            methods = body.get("code_challenge_methods_supported")
                            if isinstance(methods, list) and methods:
                                result["code_challenge_methods_supported"] = [str(m) for m in methods]
                            break
                except Exception:
                    continue
    except Exception:
        pass

    return result


async def _register_dynamic_client(
    registration_endpoint: str,
    *,
    redirect_uri: str,
    timeout: float = 10.0,
) -> dict[str, Any] | None:
    """Attempt RFC 7591 OAuth 2.1 Dynamic Client Registration when advertised."""
    if not registration_endpoint:
        return None
    from ccode.llm import make_client

    payload = {
        "client_name": "Ccode Desktop Agent",
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }
    try:
        async with make_client(registration_endpoint, timeout=timeout) as client:
            resp = await client.post(
                registration_endpoint,
                json=payload,
                headers={"Accept": "application/json", "Content-Type": "application/json"},
            )
            if resp.status_code in {200, 201}:
                data = resp.json()
                if isinstance(data, dict) and isinstance(data.get("client_id"), str) and data["client_id"].strip():
                    return {
                        "client_id": data["client_id"].strip(),
                        "client_secret": str(data.get("client_secret") or "").strip(),
                    }
    except Exception:
        return None
    return None


def _callback_html(*, ok: bool, title: str, detail: str) -> bytes:
    """Render a minimal monochrome loopback completion page."""
    safe_title = html.escape(title)
    safe_detail = html.escape(detail)
    badge = "✓" if ok else "✕"
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>{safe_title} · Ccode</title>
<style>
  body {{ margin:0; min-height:100vh; display:grid; place-items:center; background:#0d0d0f; color:#f4f4f6;
          font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; }}
  .card {{ width:min(420px,calc(100vw - 32px)); padding:28px 26px; border-radius:14px;
           border:1px solid rgba(255,255,255,.12); background:#141417; text-align:center; }}
  .mark {{ width:40px; height:40px; margin:0 auto 14px; border-radius:10px; display:grid; place-items:center;
           font-size:18px; font-weight:600; background:{"rgba(34,197,94,.14)" if ok else "rgba(239,68,68,.14)"};
           color:{"#4ade80" if ok else "#f87171"}; border:1px solid {"rgba(34,197,94,.28)" if ok else "rgba(239,68,68,.28)"}; }}
  h1 {{ margin:0 0 8px; font-size:17px; font-weight:600; letter-spacing:-.01em; }}
  p {{ margin:0; color:#a1a1aa; font-size:13px; }}
</style>
</head>
<body>
  <main class="card">
    <div class="mark">{badge}</div>
    <h1>{safe_title}</h1>
    <p>{safe_detail}</p>
  </main>
</body>
</html>"""
    return doc.encode("utf-8")


@dataclass
class GitHubConnectorConfig:
    mode: str = "remote"  # "remote" | "local"
    endpoint: str = GITHUB_REMOTE_MCP_URL
    gh_host: str = GITHUB_DEFAULT_HOST
    oauth_client_id: str = ""
    toolsets: list[str] = field(default_factory=lambda: list(DEFAULT_GITHUB_TOOLSETS))
    readonly: bool = False
    local_command: str = ""
    persist_token: bool = True
    auth_method: str = "none"  # "none" | "oauth_pkce" | "device_flow" | "gh_cli" | "local_native"
    user: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": "local" if self.mode == "local" else "remote",
            "endpoint": self.endpoint or GITHUB_REMOTE_MCP_URL,
            "gh_host": self.gh_host or GITHUB_DEFAULT_HOST,
            "oauth_client_id": self.oauth_client_id or "",
            "toolsets": normalize_toolsets(self.toolsets),
            "readonly": bool(self.readonly),
            "local_command": self.local_command or "",
            "persist_token": bool(self.persist_token),
            "auth_method": self.auth_method or "none",
            "user": dict(self.user) if isinstance(self.user, dict) else {},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "GitHubConnectorConfig":
        if not isinstance(data, dict):
            return cls()
        mode = "local" if str(data.get("mode") or "").lower() == "local" else "remote"
        readonly = bool(data.get("readonly", False))
        try:
            gh_host = normalize_gh_host(data.get("gh_host"))
        except ValueError:
            gh_host = GITHUB_DEFAULT_HOST
        try:
            endpoint = normalize_remote_endpoint(data.get("endpoint"), readonly=readonly)
        except ValueError:
            endpoint = GITHUB_REMOTE_MCP_READONLY_URL if readonly else GITHUB_REMOTE_MCP_URL
        user = data.get("user") if isinstance(data.get("user"), dict) else {}
        safe_user = {
            k: str(user[k])
            for k in ("login", "name", "avatar_url", "html_url")
            if k in user and user[k] is not None
        }
        return cls(
            mode=mode,
            endpoint=endpoint,
            gh_host=gh_host,
            oauth_client_id=str(data.get("oauth_client_id") or "").strip(),
            toolsets=normalize_toolsets(data.get("toolsets")),
            readonly=readonly,
            local_command=str(data.get("local_command") or "").strip(),
            persist_token=bool(data.get("persist_token", True)),
            auth_method=str(data.get("auth_method") or "none").strip() or "none",
            user=safe_user,
        )


class GitHubMcpManager:
    """Owns GitHub Official MCP OAuth 2.1 PKCE, Device Code Flow, and MCP server wiring."""

    def __init__(self, *, store_dir: Path | None = None) -> None:
        self._store_dir_override = store_dir
        self._config: GitHubConnectorConfig = GitHubConnectorConfig()
        self._access_token: str = ""
        self._refresh_token: str = ""
        self._token_expires_at: float | None = None
        self._loaded = False

        # Active login session tracking (PKCE loopback or Device Code Flow)
        self._session: dict[str, Any] | None = None
        self._loopback_server: asyncio.AbstractServer | None = None
        self._flow_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    def _connectors_dir(self) -> Path:
        if self._store_dir_override is not None:
            return self._store_dir_override
        base = data_dir(str(Path.home() / ".ccode")).expanduser().resolve()
        return base / "connectors"

    def _config_path(self) -> Path:
        return self._connectors_dir() / "github_mcp.json"

    def _token_path(self) -> Path:
        return self._connectors_dir() / "github_oauth_token.json"

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        cfg_path = self._config_path()
        try:
            if cfg_path.is_file():
                raw = json.loads(cfg_path.read_text(encoding="utf-8"))
                self._config = GitHubConnectorConfig.from_dict(raw)
        except (OSError, ValueError):
            self._config = GitHubConnectorConfig()

        tok_path = self._token_path()
        try:
            if self._config.persist_token and tok_path.is_file() and not tok_path.is_symlink():
                raw_tok = json.loads(tok_path.read_text(encoding="utf-8"))
                if isinstance(raw_tok, dict):
                    self._access_token = str(raw_tok.get("access_token") or "").strip()
                    self._refresh_token = str(raw_tok.get("refresh_token") or "").strip()
                    exp = raw_tok.get("expires_at")
                    self._token_expires_at = float(exp) if isinstance(exp, (int, float)) else None
        except (OSError, ValueError):
            self._access_token = ""

    def _save_config(self) -> None:
        cdir = self._connectors_dir()
        cdir.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_json_atomic(self._config_path(), self._config.to_dict())

    def _save_token(self) -> None:
        tok_path = self._token_path()
        if not self._config.persist_token or not self._access_token:
            with contextlib.suppress(OSError):
                tok_path.unlink(missing_ok=True)
            return
        cdir = self._connectors_dir()
        cdir.mkdir(mode=0o700, parents=True, exist_ok=True)
        payload = {
            "access_token": self._access_token,
            "refresh_token": self._refresh_token,
            "expires_at": self._token_expires_at,
            "saved_at": time.time(),
        }
        write_json_atomic(tok_path, payload)
        if os.name != "nt":
            with contextlib.suppress(OSError):
                tok_path.chmod(0o600)

    def get_access_token(self) -> str:
        """Return active GitHub OAuth access token (strictly for in-process client headers/env)."""
        self._ensure_loaded()
        return self._access_token

    def has_token(self) -> bool:
        self._ensure_loaded()
        return bool(self._access_token)

    def build_mcp_server_config(self) -> McpServerConfig:
        """Build the McpServerConfig for either official remote HTTP or local github-mcp-server."""
        self._ensure_loaded()
        cfg = self._config
        toolsets_csv = ",".join(normalize_toolsets(cfg.toolsets))
        perms = ["network"] if cfg.readonly else ["network", "mutating"]

        if cfg.mode == "local":
            cmd = cfg.local_command or detect_local_github_mcp_binary() or "github-mcp-server"
            args = ["stdio", "--toolsets", toolsets_csv]
            if cfg.readonly:
                args.append("--read-only")
            if cfg.gh_host and cfg.gh_host != GITHUB_DEFAULT_HOST:
                args.extend(["--gh-host", cfg.gh_host])
            if cfg.oauth_client_id:
                args.extend(["--oauth-client-id", cfg.oauth_client_id])
            return McpServerConfig(
                name=GITHUB_MCP_SERVER_NAME,
                command=cmd,
                args=args,
                env={},
                url="",
                headers={},
                auth={
                    "type": "github_oauth",
                    "mode": "local",
                    "gh_host": cfg.gh_host,
                    "oauth_client_id": cfg.oauth_client_id,
                    "readonly": cfg.readonly,
                    "toolsets": normalize_toolsets(cfg.toolsets),
                },
                enabled=True,
                version="1.0.0",
                permissions=perms,
                granted_permissions=perms,
                dependencies={"binaries": [cmd]},
            )

        endpoint = normalize_remote_endpoint(cfg.endpoint, readonly=cfg.readonly)
        headers: dict[str, str] = {"X-MCP-Toolsets": toolsets_csv}
        if cfg.readonly:
            headers["X-MCP-Readonly"] = "true"
        return McpServerConfig(
            name=GITHUB_MCP_SERVER_NAME,
            command="",
            args=[],
            env={},
            url=endpoint,
            headers=headers,
            auth={
                "type": "github_oauth",
                "mode": "remote",
                "endpoint": endpoint,
                "gh_host": cfg.gh_host,
                "oauth_client_id": cfg.oauth_client_id,
                "readonly": cfg.readonly,
                "toolsets": normalize_toolsets(cfg.toolsets),
            },
            enabled=True,
            version="1.0.0",
            permissions=perms,
            granted_permissions=perms,
            dependencies={"url": endpoint},
        )

    async def fetch_user_profile(self, token: str, *, gh_host: str | None = None) -> dict[str, str]:
        """Verify an access token against GitHub REST API and return non-secret profile metadata."""
        if not token:
            raise ValueError("Missing access token")
        api_url = f"{github_api_base(gh_host or self._config.gh_host)}/user"
        from ccode.llm import make_client

        async with make_client(api_url, timeout=12.0) as client:
            resp = await client.get(
                api_url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                    "User-Agent": "ccode-github-mcp",
                },
            )
            if resp.status_code == 401:
                raise ValueError("GitHub OAuth 凭据无效或已过期，请重新登录。")
            if resp.status_code >= 400:
                raise ValueError(f"GitHub API 返回 HTTP {resp.status_code}")
            data = resp.json()
            if not isinstance(data, dict) or not data.get("login"):
                raise ValueError("无法读取 GitHub 用户资料")
            return {
                "login": str(data.get("login") or ""),
                "name": str(data.get("name") or data.get("login") or ""),
                "avatar_url": str(data.get("avatar_url") or ""),
                "html_url": str(data.get("html_url") or f"https://github.com/{data.get('login')}"),
            }

    async def _apply_authenticated_token(
        self,
        mcp_manager: McpManager,
        *,
        access_token: str,
        auth_method: str,
        refresh_token: str = "",
        expires_in: int | None = None,
    ) -> dict[str, Any]:
        """Store verified token, fetch profile, and wire/connect the GitHub MCP server."""
        profile = await self.fetch_user_profile(access_token, gh_host=self._config.gh_host)
        self._access_token = access_token
        self._refresh_token = refresh_token
        self._token_expires_at = (time.time() + int(expires_in)) if expires_in else None
        self._config.auth_method = auth_method
        self._config.user = profile
        self._save_config()
        self._save_token()

        server_cfg = self.build_mcp_server_config()
        try:
            mcp_status = await mcp_manager.add_server(server_cfg, grant_permissions=True)
            mcp_dict = mcp_status.to_dict()
        except Exception as exc:
            # Keep authenticated token and save server config even if remote endpoint is temporarily unreachable.
            mcp_dict = McpServerStatus(
                name=GITHUB_MCP_SERVER_NAME,
                transport=server_cfg.transport,
                connected=False,
                error=str(exc),
            ).to_dict()
        return {"user": profile, "mcp_status": mcp_dict}

    async def cancel_active_flow(self) -> None:
        """Stop any pending PKCE loopback server or Device Code polling task."""
        task = self._flow_task
        self._flow_task = None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(task, timeout=1.5)
        server = self._loopback_server
        self._loopback_server = None
        if server is not None:
            server.close()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(server.wait_closed(), timeout=1.5)
        if self._session and self._session.get("status") == "pending":
            self._session = {**self._session, "status": "cancelled"}

    def status(self, mcp_manager: McpManager | None = None) -> dict[str, Any]:
        """Return safe, redacted connector & active login session status."""
        self._ensure_loaded()
        mcp_status_dict: dict[str, Any] = {}
        configured_server = None
        if mcp_manager is not None:
            configured_server = mcp_manager.get_config(GITHUB_MCP_SERVER_NAME)
            for item in mcp_manager.status():
                if item.name == GITHUB_MCP_SERVER_NAME:
                    mcp_status_dict = item.to_dict()
                    break

        local_bin = detect_local_github_mcp_binary()
        gh_bin = detect_gh_cli()
        docker_bin = detect_docker_cli()
        connected = bool(mcp_status_dict.get("connected"))
        authenticated = bool(self._access_token) or (
            self._config.mode == "local" and self._config.auth_method == "local_native" and connected
        )

        safe_session = None
        if isinstance(self._session, dict):
            safe_session = {
                k: v
                for k, v in self._session.items()
                if k in {
                    "session_id",
                    "flow",
                    "status",
                    "authorize_url",
                    "redirect_uri",
                    "user_code",
                    "verification_uri",
                    "expires_at",
                    "interval",
                    "error",
                    "discovery",
                }
            }

        return {
            "repo_url": GITHUB_MCP_REPO,
            "server_name": GITHUB_MCP_SERVER_NAME,
            "authenticated": authenticated,
            "has_token": bool(self._access_token),
            "auth_method": self._config.auth_method if authenticated else "none",
            "user": dict(self._config.user) if authenticated else {},
            "mode": self._config.mode,
            "endpoint": self._config.endpoint,
            "default_remote_endpoint": GITHUB_REMOTE_MCP_URL,
            "gh_host": self._config.gh_host,
            "oauth_client_id": self._config.oauth_client_id,
            "toolsets": normalize_toolsets(self._config.toolsets),
            "available_toolsets": list(VALID_GITHUB_TOOLSETS),
            "readonly": bool(self._config.readonly),
            "local_command": self._config.local_command,
            "persist_token": bool(self._config.persist_token),
            "local_binary": local_bin or "",
            "local_binary_available": bool(local_bin),
            "gh_cli_available": bool(gh_bin),
            "docker_available": bool(docker_bin),
            "mcp_configured": configured_server is not None,
            "mcp_connected": connected,
            "mcp_tool_count": int(mcp_status_dict.get("tool_count") or 0),
            "mcp_error": str(mcp_status_dict.get("error") or ""),
            "mcp_status": mcp_status_dict,
            "session": safe_session,
        }

    async def configure(
        self,
        mcp_manager: McpManager,
        *,
        mode: str | None = None,
        endpoint: str | None = None,
        gh_host: str | None = None,
        oauth_client_id: str | None = None,
        toolsets: list[str] | None = None,
        readonly: bool | None = None,
        local_command: str | None = None,
        persist_token: bool | None = None,
        reconnect: bool = True,
    ) -> dict[str, Any]:
        """Update GitHub MCP connector settings and optionally reconnect."""
        async with self._lock:
            self._ensure_loaded()
            if mode is not None:
                clean_mode = str(mode).strip().lower()
                if clean_mode not in {"remote", "local"}:
                    raise ValueError("mode must be 'remote' or 'local'")
                self._config.mode = clean_mode
            if readonly is not None:
                self._config.readonly = bool(readonly)
            if gh_host is not None:
                self._config.gh_host = normalize_gh_host(gh_host)
            if endpoint is not None:
                self._config.endpoint = normalize_remote_endpoint(endpoint, readonly=self._config.readonly)
            elif readonly is not None and self._config.endpoint in {
                GITHUB_REMOTE_MCP_URL,
                GITHUB_REMOTE_MCP_READONLY_URL,
            }:
                self._config.endpoint = (
                    GITHUB_REMOTE_MCP_READONLY_URL if self._config.readonly else GITHUB_REMOTE_MCP_URL
                )
            if oauth_client_id is not None:
                clean_cid = str(oauth_client_id).strip()
                if clean_cid and not _CLIENT_ID_RE.fullmatch(clean_cid):
                    raise ValueError("Invalid GitHub OAuth Client ID format")
                self._config.oauth_client_id = clean_cid
            if toolsets is not None:
                self._config.toolsets = normalize_toolsets(toolsets)
            if local_command is not None:
                self._config.local_command = str(local_command).strip()
            if persist_token is not None:
                self._config.persist_token = bool(persist_token)
                self._save_token()
            self._save_config()

            if reconnect and (self._access_token or self._config.mode == "local"):
                server_cfg = self.build_mcp_server_config()
                if self._config.mode == "local" and not self._access_token:
                    self._config.auth_method = "local_native"
                    self._save_config()
                with contextlib.suppress(Exception):
                    await mcp_manager.add_server(server_cfg, grant_permissions=True)
            return self.status(mcp_manager)

    async def start_pkce_login(
        self,
        mcp_manager: McpManager,
        *,
        oauth_client_id: str | None = None,
        client_secret: str = "",
        scopes: list[str] | None = None,
        open_browser: bool = True,
    ) -> dict[str, Any]:
        """Start OAuth 2.1 + PKCE + local 127.0.0.1 loopback callback authentication."""
        async with self._lock:
            self._ensure_loaded()
            await self.cancel_active_flow()

            if oauth_client_id is not None and oauth_client_id.strip():
                clean_cid = oauth_client_id.strip()
                if not _CLIENT_ID_RE.fullmatch(clean_cid):
                    raise ValueError("Invalid GitHub OAuth Client ID format")
                self._config.oauth_client_id = clean_cid
                self._save_config()

            endpoint = normalize_remote_endpoint(self._config.endpoint, readonly=self._config.readonly)
            discovery = await discover_oauth_metadata(endpoint, gh_host=self._config.gh_host)

            code_verifier, code_challenge = generate_pkce_pair()
            state = secrets.token_urlsafe(24)
            session_id = secrets.token_hex(12)
            callback_future: asyncio.Future[tuple[str, str]] = asyncio.get_running_loop().create_future()

            async def _handle_callback(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
                try:
                    raw = await asyncio.wait_for(reader.read(8192), timeout=5.0)
                    req_line = raw.decode("utf-8", errors="replace").splitlines()[0] if raw else ""
                    parts = req_line.split(" ")
                    target = parts[1] if len(parts) >= 2 else "/"
                    parsed_req = urlsplit(target)
                    if parsed_req.path != "/oauth/callback":
                        body = _callback_html(ok=False, title="无效回调路径", detail="请返回 Ccode 重新发起登录。")
                        resp = (
                            b"HTTP/1.1 404 Not Found\r\nContent-Type: text/html; charset=utf-8\r\n"
                            + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                            + body
                        )
                        writer.write(resp)
                        await writer.drain()
                        return

                    query = parse_qs(parsed_req.query)
                    err = (query.get("error") or [""])[0]
                    err_desc = (query.get("error_description") or [""])[0]
                    got_state = (query.get("state") or [""])[0]
                    code = (query.get("code") or [""])[0]

                    if err:
                        msg = err_desc or err
                        body = _callback_html(ok=False, title="GitHub 授权未完成", detail=msg)
                        if not callback_future.done():
                            callback_future.set_exception(ValueError(f"GitHub 授权被拒绝或失败：{msg}"))
                    elif not code or not secrets.compare_digest(got_state, state):
                        body = _callback_html(ok=False, title="状态校验失败", detail="OAuth state 无效或缺失授权码，请重新登录。")
                        if not callback_future.done():
                            callback_future.set_exception(ValueError("OAuth state 校验失败"))
                    else:
                        body = _callback_html(
                            ok=True,
                            title="GitHub 授权成功",
                            detail="Ccode 正在完成令牌交换并连接 GitHub MCP，你可以关闭此标签页返回应用。",
                        )
                        if not callback_future.done():
                            callback_future.set_result((code, got_state))

                    resp = (
                        b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                        + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                        + body
                    )
                    writer.write(resp)
                    await writer.drain()
                except Exception:
                    pass
                finally:
                    with contextlib.suppress(Exception):
                        writer.close()
                        await writer.wait_closed()

            server = await asyncio.start_server(_handle_callback, host="127.0.0.1", port=0)
            sock = server.sockets[0]
            port = int(sock.getsockname()[1])
            redirect_uri = f"http://127.0.0.1:{port}/oauth/callback"

            effective_client_id = self._config.oauth_client_id
            effective_client_secret = str(client_secret or "").strip()
            if not effective_client_id and discovery.get("registration_endpoint"):
                dcr = await _register_dynamic_client(
                    str(discovery["registration_endpoint"]),
                    redirect_uri=redirect_uri,
                )
                if dcr:
                    effective_client_id = dcr["client_id"]
                    if dcr.get("client_secret") and not effective_client_secret:
                        effective_client_secret = dcr["client_secret"]

            if not effective_client_id:
                server.close()
                with contextlib.suppress(Exception):
                    await server.wait_closed()
                self._session = {
                    "session_id": session_id,
                    "flow": "pkce",
                    "status": "needs_client_id",
                    "error": (
                        "远程端点未开启匿名动态客户端注册（DCR）。请填写你的 GitHub App / OAuth App Client ID（--oauth-client-id），"
                        "或直接使用「本机 gh 登录态」/「本地官方 github-mcp-server 二进制」一键连接。"
                    ),
                    "discovery": discovery,
                }
                return {
                    **self._session,
                    "connector": self.status(mcp_manager),
                }

            chosen_scopes = list(scopes) if scopes else list(DEFAULT_OAUTH_SCOPES)
            authorize_url = build_authorize_url(
                str(discovery["authorization_endpoint"]),
                client_id=effective_client_id,
                redirect_uri=redirect_uri,
                state=state,
                code_challenge=code_challenge,
                scopes=chosen_scopes,
                resource=endpoint if self._config.mode == "remote" else "",
            )

            expires_at = time.time() + _LOOPBACK_TIMEOUT_S
            self._loopback_server = server
            self._session = {
                "session_id": session_id,
                "flow": "pkce",
                "status": "pending",
                "authorize_url": authorize_url,
                "redirect_uri": redirect_uri,
                "expires_at": expires_at,
                "discovery": discovery,
                "error": "",
            }

            async def _wait_and_exchange() -> None:
                try:
                    code, _ = await asyncio.wait_for(callback_future, timeout=_LOOPBACK_TIMEOUT_S)
                    token_url = str(discovery["token_endpoint"])
                    form_data: dict[str, str] = {
                        "grant_type": "authorization_code",
                        "client_id": effective_client_id,
                        "code": code,
                        "redirect_uri": redirect_uri,
                        "code_verifier": code_verifier,
                    }
                    if effective_client_secret:
                        form_data["client_secret"] = effective_client_secret
                    from ccode.llm import make_client

                    async with make_client(token_url, timeout=15.0) as client:
                        resp = await client.post(
                            token_url,
                            data=form_data,
                            headers={"Accept": "application/json"},
                        )
                        if resp.status_code >= 400:
                            raise ValueError(f"令牌交换失败（HTTP {resp.status_code}）")
                        tok_body = resp.json()
                    if not isinstance(tok_body, dict) or not tok_body.get("access_token"):
                        err_msg = str(tok_body.get("error_description") or tok_body.get("error") or "未返回 access_token") if isinstance(tok_body, dict) else "令牌响应无效"
                        raise ValueError(err_msg)

                    await self._apply_authenticated_token(
                        mcp_manager,
                        access_token=str(tok_body["access_token"]),
                        refresh_token=str(tok_body.get("refresh_token") or ""),
                        expires_in=tok_body.get("expires_in"),
                        auth_method="oauth_pkce",
                    )
                    if self._session and self._session.get("session_id") == session_id:
                        self._session["status"] = "completed"
                        self._session["error"] = ""
                except asyncio.CancelledError:
                    if self._session and self._session.get("session_id") == session_id and self._session.get("status") == "pending":
                        self._session["status"] = "cancelled"
                except asyncio.TimeoutError:
                    if self._session and self._session.get("session_id") == session_id:
                        self._session["status"] = "failed"
                        self._session["error"] = "等待浏览器回调超时（5 分钟），请重试或切换 Device Code 登录。"
                except Exception as exc:
                    if self._session and self._session.get("session_id") == session_id:
                        self._session["status"] = "failed"
                        self._session["error"] = str(exc)
                finally:
                    srv = self._loopback_server
                    if srv is server:
                        self._loopback_server = None
                    server.close()
                    with contextlib.suppress(Exception):
                        await asyncio.wait_for(server.wait_closed(), timeout=1.5)

            self._flow_task = asyncio.create_task(_wait_and_exchange())
            if open_browser:
                with contextlib.suppress(Exception):
                    webbrowser.open(authorize_url)

            return {
                **self._session,
                "connector": self.status(mcp_manager),
            }

    async def start_device_login(
        self,
        mcp_manager: McpManager,
        *,
        oauth_client_id: str | None = None,
        scopes: list[str] | None = None,
        open_browser: bool = True,
    ) -> dict[str, Any]:
        """Start RFC 8628 GitHub Device Code Flow (fallback for headless/restricted callbacks)."""
        async with self._lock:
            self._ensure_loaded()
            await self.cancel_active_flow()

            if oauth_client_id is not None and oauth_client_id.strip():
                clean_cid = oauth_client_id.strip()
                if not _CLIENT_ID_RE.fullmatch(clean_cid):
                    raise ValueError("Invalid GitHub OAuth Client ID format")
                self._config.oauth_client_id = clean_cid
                self._save_config()

            client_id = self._config.oauth_client_id
            if not client_id:
                raise ValueError(
                    "Device Code Flow 需要配置 GitHub OAuth App / GitHub App 的 Client ID（已开启 Device Flow），"
                    "或者直接使用「本机 gh 登录态」一键连接。"
                )

            gh_host = normalize_gh_host(self._config.gh_host)
            device_url = f"{gh_host}/login/device/code"
            token_url = f"{gh_host}/login/oauth/access_token"
            chosen_scopes = " ".join(scopes or DEFAULT_OAUTH_SCOPES)

            from ccode.llm import make_client

            async with make_client(device_url, timeout=12.0) as client:
                resp = await client.post(
                    device_url,
                    data={"client_id": client_id, "scope": chosen_scopes},
                    headers={"Accept": "application/json"},
                )
                if resp.status_code >= 400:
                    raise ValueError(f"GitHub Device Code 请求失败（HTTP {resp.status_code}）")
                data = resp.json()

            if not isinstance(data, dict) or not data.get("device_code") or not data.get("user_code"):
                err_msg = str(data.get("error_description") or data.get("error") or "GitHub 未返回设备码") if isinstance(data, dict) else "响应格式无效"
                raise ValueError(err_msg)

            device_code = str(data["device_code"])
            user_code = str(data["user_code"])
            verification_uri = str(data.get("verification_uri") or f"{gh_host}/login/device")
            expires_in = max(60, int(data.get("expires_in") or 900))
            interval = max(2, int(data.get("interval") or 5))
            expires_at = time.time() + expires_in
            session_id = secrets.token_hex(12)

            self._session = {
                "session_id": session_id,
                "flow": "device",
                "status": "pending",
                "user_code": user_code,
                "verification_uri": verification_uri,
                "expires_at": expires_at,
                "interval": interval,
                "error": "",
            }

            async def _poll_device_token() -> None:
                poll_interval = float(interval)
                try:
                    async with make_client(token_url, timeout=15.0) as client:
                        while time.time() < expires_at:
                            await asyncio.sleep(poll_interval)
                            resp = await client.post(
                                token_url,
                                data={
                                    "client_id": client_id,
                                    "device_code": device_code,
                                    "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                                },
                                headers={"Accept": "application/json"},
                            )
                            body = resp.json() if resp.content else {}
                            if isinstance(body, dict) and body.get("access_token"):
                                await self._apply_authenticated_token(
                                    mcp_manager,
                                    access_token=str(body["access_token"]),
                                    refresh_token=str(body.get("refresh_token") or ""),
                                    expires_in=body.get("expires_in"),
                                    auth_method="device_flow",
                                )
                                if self._session and self._session.get("session_id") == session_id:
                                    self._session["status"] = "completed"
                                    self._session["error"] = ""
                                return
                            err = str(body.get("error") or "") if isinstance(body, dict) else ""
                            if err == "authorization_pending":
                                continue
                            if err == "slow_down":
                                poll_interval += 5.0
                                if self._session and self._session.get("session_id") == session_id:
                                    self._session["interval"] = int(poll_interval)
                                continue
                            if err in {"expired_token", "access_denied"}:
                                msg = "设备码已过期，请重新发起登录。" if err == "expired_token" else "用户取消了 GitHub 授权。"
                                if self._session and self._session.get("session_id") == session_id:
                                    self._session["status"] = "failed"
                                    self._session["error"] = msg
                                return
                            if err:
                                msg = str(body.get("error_description") or err)
                                if self._session and self._session.get("session_id") == session_id:
                                    self._session["status"] = "failed"
                                    self._session["error"] = msg
                                return
                    if self._session and self._session.get("session_id") == session_id:
                        self._session["status"] = "failed"
                        self._session["error"] = "设备码已过期，请重新发起登录。"
                except asyncio.CancelledError:
                    if self._session and self._session.get("session_id") == session_id and self._session.get("status") == "pending":
                        self._session["status"] = "cancelled"
                except Exception as exc:
                    if self._session and self._session.get("session_id") == session_id:
                        self._session["status"] = "failed"
                        self._session["error"] = str(exc)

            self._flow_task = asyncio.create_task(_poll_device_token())
            if open_browser:
                with contextlib.suppress(Exception):
                    webbrowser.open(verification_uri)

            return {
                **self._session,
                "connector": self.status(mcp_manager),
            }

    async def login_with_gh_cli(self, mcp_manager: McpManager) -> dict[str, Any]:
        """Explicit user opt-in: reuse existing official `gh` CLI login session (zero PAT copy-paste)."""
        async with self._lock:
            self._ensure_loaded()
            await self.cancel_active_flow()

            gh_bin = detect_gh_cli()
            if not gh_bin:
                raise ValueError("未检测到本机 GitHub CLI（gh）。请先安装并运行 gh auth login，或使用 OAuth / Device Code 登录。")

            host_name = urlsplit(self._config.gh_host).hostname or "github.com"
            cmd = [gh_bin, "auth", "token", "--hostname", host_name]
            extra: dict[str, Any] = {}
            if os.name == "nt":
                extra["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                **extra,
            )
            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=8.0)
            except asyncio.TimeoutError:
                proc.kill()
                raise ValueError("读取 gh auth token 超时")
            if proc.returncode != 0:
                err_txt = (stderr or b"").decode("utf-8", errors="replace").strip()
                raise ValueError(err_txt or "本机 gh CLI 尚未登录 GitHub，请先运行 gh auth login。")

            token = (stdout or b"").decode("utf-8", errors="replace").strip()
            if not token:
                raise ValueError("本机 gh CLI 未返回有效令牌。")

            applied = await self._apply_authenticated_token(
                mcp_manager,
                access_token=token,
                auth_method="gh_cli",
            )
            self._session = {
                "session_id": secrets.token_hex(8),
                "flow": "gh_cli",
                "status": "completed",
                "error": "",
            }
            return {
                "ok": True,
                **applied,
                "connector": self.status(mcp_manager),
            }

    async def logout(self, mcp_manager: McpManager) -> dict[str, Any]:
        """Clear GitHub OAuth credentials from memory and disk, and disconnect the MCP server."""
        async with self._lock:
            self._ensure_loaded()
            await self.cancel_active_flow()
            self._access_token = ""
            self._refresh_token = ""
            self._token_expires_at = None
            self._config.auth_method = "none"
            self._config.user = {}
            self._session = None
            self._save_config()
            self._save_token()
            if mcp_manager.get_config(GITHUB_MCP_SERVER_NAME) is not None:
                with contextlib.suppress(Exception):
                    await mcp_manager.set_enabled(GITHUB_MCP_SERVER_NAME, False)
            return self.status(mcp_manager)


_default_github_mcp_manager: GitHubMcpManager | None = None


def get_github_mcp_manager() -> GitHubMcpManager:
    global _default_github_mcp_manager
    if _default_github_mcp_manager is None:
        _default_github_mcp_manager = GitHubMcpManager()
    return _default_github_mcp_manager
