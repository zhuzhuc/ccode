"""FastAPI router for v2.5 Plugin & Skills architecture endpoints.

Covers dependency preflight, config export/import, versioned upgrade & rollback,
runtime telemetry/stats, permission management, and skill toggling/bulk export.
"""

from __future__ import annotations

import os
import shlex
from typing import Any, Callable
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, StrictBool

from ccode.mcp import (
    McpManager,
    McpServerConfig,
    McpServerStatus,
    normalize_dependencies,
    normalize_permissions,
    preflight_server,
    sanitize_history_entry,
)
from ccode.playbooks import export_all_skills, list_skills, update_skill


def _parse_command_line(command_line: str) -> tuple[str, list[str]]:
    try:
        parts = [
            tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in {"'", '"'} else tok
            for tok in shlex.split(command_line, posix=(os.name != "nt"))
        ]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid command: {exc}") from exc
    if not parts:
        raise HTTPException(status_code=400, detail="A command is required")
    return parts[0], parts[1:]


def serialize_server(
    manager: McpManager,
    cfg: McpServerConfig,
    status: McpServerStatus | None = None,
) -> dict[str, Any]:
    """Build the enriched GET /api/mcp/servers payload for a single plugin."""
    try:
        stats = manager.server_stats(cfg.name)
    except KeyError:
        stats = {}
    base = cfg.to_dict(redact_secrets=False)
    base["version_history"] = [
        sanitize_history_entry(item)
        for item in (cfg.version_history or [])
        if isinstance(item, dict)
    ]
    connected = bool(status.connected) if status is not None else bool(stats.get("connected"))
    alive = bool(status.alive) if status is not None else bool(stats.get("alive"))
    circuit_open = bool(status.circuit_open) if status is not None else bool(stats.get("circuit_open"))
    return {
        **base,
        "transport": cfg.transport,
        "builtin": cfg.transport == "builtin",
        "connected": connected,
        "alive": alive,
        "circuit_open": circuit_open,
        "tool_count": status.tool_count if status is not None else int(stats.get("tool_count") or 0),
        "error": status.error if status is not None else str(stats.get("last_error") or ""),
        "server_info": dict(status.server_info) if status is not None else {},
        "stats": stats,
    }


class McpPreflightRequest(BaseModel):
    name: str = Field(default="", max_length=64)
    command: str = Field(default="", max_length=2048)
    command_line: str = Field(default="", max_length=4096)
    args: list[str] = Field(default_factory=list, max_length=100)
    env: dict[str, str] = Field(default_factory=dict)
    url: str = Field(default="", max_length=2048)
    headers: dict[str, str] = Field(default_factory=dict)
    auth: dict[str, Any] = Field(default_factory=dict)
    permissions: list[str] = Field(default_factory=list, max_length=16)
    dependencies: dict[str, Any] = Field(default_factory=dict)
    check_http: StrictBool = True


class GitHubMcpConfigureRequest(BaseModel):
    mode: str | None = Field(default=None, max_length=16)
    endpoint: str | None = Field(default=None, max_length=2048)
    gh_host: str | None = Field(default=None, max_length=256)
    oauth_client_id: str | None = Field(default=None, max_length=128)
    toolsets: list[str] | None = Field(default=None, max_length=16)
    readonly: StrictBool | None = None
    local_command: str | None = Field(default=None, max_length=1024)
    persist_token: StrictBool | None = None
    reconnect: StrictBool = True


class GitHubMcpPkceRequest(BaseModel):
    oauth_client_id: str | None = Field(default=None, max_length=128)
    client_secret: str = Field(default="", max_length=256)
    scopes: list[str] | None = Field(default=None, max_length=16)
    open_browser: StrictBool = True


class GitHubMcpDeviceRequest(BaseModel):
    oauth_client_id: str | None = Field(default=None, max_length=128)
    scopes: list[str] | None = Field(default=None, max_length=16)
    open_browser: StrictBool = True


class McpImportRequest(BaseModel):
    servers: list[dict[str, Any]] = Field(min_length=1, max_length=100)
    merge: StrictBool = True
    connect: StrictBool = True


class McpUpgradeRequest(BaseModel):
    version: str | None = Field(default=None, max_length=64)
    pinned_version: str | None = Field(default=None, max_length=64)
    command: str | None = Field(default=None, max_length=2048)
    command_line: str | None = Field(default=None, max_length=4096)
    args: list[str] | None = Field(default=None, max_length=100)
    url: str | None = Field(default=None, max_length=2048)
    env: dict[str, str] | None = None
    permissions: list[str] | None = Field(default=None, max_length=16)
    dependencies: dict[str, Any] | None = None


class McpRollbackRequest(BaseModel):
    target_version: str | None = Field(default=None, max_length=64)


class McpPermissionsRequest(BaseModel):
    permissions: list[str] | None = Field(default=None, max_length=16)
    granted_permissions: list[str] | None = Field(default=None, max_length=16)
    revoke: list[str] | None = Field(default=None, max_length=16)


class SkillUpdateRequest(BaseModel):
    enabled: StrictBool | None = None
    version: str | None = Field(default=None, max_length=64)
    permissions: list[str] | None = Field(default=None, max_length=16)


def router(get_manager: Callable[[], McpManager]) -> APIRouter:
    api = APIRouter()

    # ── MCP Preflight, Export / Import, Upgrade / Rollback, Stats, Permissions ──

    @api.post("/api/mcp/preflight")
    async def mcp_preflight(request: McpPreflightRequest) -> dict[str, Any]:
        manager = get_manager()
        data = request.model_dump(exclude={"command_line", "check_http"})
        if request.command_line:
            cmd, args = _parse_command_line(request.command_line)
            data["command"] = cmd
            data["args"] = args
        if not data.get("command") and not data.get("url") and request.name:
            existing = manager.get_config(request.name)
            if existing is None:
                raise HTTPException(status_code=404, detail="Plugin not found")
            cfg = existing
        else:
            try:
                if data.get("permissions"):
                    data["permissions"] = normalize_permissions(data["permissions"], strict=True)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            data["dependencies"] = normalize_dependencies(data.get("dependencies"))
            cfg = McpServerConfig.from_dict(data)
        return await preflight_server(cfg, check_http=bool(request.check_http))

    @api.get("/api/mcp/export")
    async def mcp_export(
        redact_secrets: bool = Query(default=True),
        include_builtins: bool = Query(default=False),
    ) -> dict[str, Any]:
        manager = get_manager()
        return manager.export_config(
            redact_secrets=bool(redact_secrets),
            include_builtins=bool(include_builtins),
        )

    @api.post("/api/mcp/import")
    async def mcp_import(request: McpImportRequest) -> dict[str, Any]:
        manager = get_manager()
        try:
            result = await manager.import_config(
                {"servers": request.servers},
                merge=bool(request.merge),
                connect=bool(request.connect),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Could not save plugin config: {exc.strerror}") from exc
        return result

    @api.post("/api/mcp/servers/{name}/upgrade")
    async def mcp_upgrade(name: str, request: McpUpgradeRequest) -> dict[str, Any]:
        manager = get_manager()
        command = request.command
        args = request.args
        if request.command_line:
            command, args = _parse_command_line(request.command_line)
        if request.url:
            parsed = urlsplit(request.url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
                raise HTTPException(status_code=400, detail="Use an http(s) URL without embedded credentials")
        try:
            status = await manager.upgrade_server(
                name,
                version=request.version,
                pinned_version=request.pinned_version,
                command=command,
                args=args,
                url=request.url,
                env=request.env,
                permissions=request.permissions,
                dependencies=request.dependencies,
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="Plugin not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Could not save plugin: {exc.strerror}") from exc
        cfg = manager.get_config(name)
        return {
            "server": serialize_server(manager, cfg, status) if cfg else {},
            "status": status.to_dict(),
        }

    @api.post("/api/mcp/servers/{name}/rollback")
    async def mcp_rollback(
        name: str,
        request: McpRollbackRequest | None = None,
    ) -> dict[str, Any]:
        manager = get_manager()
        target_version = request.target_version if request is not None else None
        try:
            status = await manager.rollback_server(name, target_version=target_version)
        except KeyError:
            raise HTTPException(status_code=404, detail="Plugin not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Could not save plugin: {exc.strerror}") from exc
        cfg = manager.get_config(name)
        return {
            "server": serialize_server(manager, cfg, status) if cfg else {},
            "status": status.to_dict(),
        }

    @api.get("/api/mcp/servers/{name}/stats")
    async def mcp_server_stats(name: str) -> dict[str, Any]:
        manager = get_manager()
        try:
            stats = manager.server_stats(name)
        except KeyError:
            raise HTTPException(status_code=404, detail="Plugin not found")
        return {**stats, "stats": stats}

    @api.patch("/api/mcp/servers/{name}/permissions")
    async def mcp_update_permissions(name: str, request: McpPermissionsRequest) -> dict[str, Any]:
        manager = get_manager()
        try:
            cfg = await manager.set_permissions(
                name,
                permissions=request.permissions,
                granted_permissions=request.granted_permissions,
                revoke=request.revoke,
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="Plugin not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Could not save plugin: {exc.strerror}") from exc
        statuses = {s.name: s for s in manager.status()}
        return {
            "server": serialize_server(manager, cfg, statuses.get(name)),
            "permissions": list(cfg.permissions),
            "granted_permissions": list(cfg.granted_permissions),
        }

    # ── Official GitHub MCP Connector (OAuth 2.1 + PKCE, Device Code Flow, Remote/Local) ──

    @api.get("/api/mcp/github/status")
    async def mcp_github_status() -> dict[str, Any]:
        from ccode.github_mcp import get_github_mcp_manager
        return get_github_mcp_manager().status(get_manager())

    @api.post("/api/mcp/github/configure")
    async def mcp_github_configure(request: GitHubMcpConfigureRequest) -> dict[str, Any]:
        from ccode.github_mcp import get_github_mcp_manager
        try:
            return await get_github_mcp_manager().configure(
                get_manager(),
                mode=request.mode,
                endpoint=request.endpoint,
                gh_host=request.gh_host,
                oauth_client_id=request.oauth_client_id,
                toolsets=request.toolsets,
                readonly=request.readonly,
                local_command=request.local_command,
                persist_token=request.persist_token,
                reconnect=bool(request.reconnect),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Could not save GitHub MCP config: {exc.strerror}") from exc

    @api.post("/api/mcp/github/auth/pkce")
    async def mcp_github_auth_pkce(request: GitHubMcpPkceRequest | None = None) -> dict[str, Any]:
        from ccode.github_mcp import get_github_mcp_manager
        req = request or GitHubMcpPkceRequest()
        try:
            return await get_github_mcp_manager().start_pkce_login(
                get_manager(),
                oauth_client_id=req.oauth_client_id,
                client_secret=req.client_secret,
                scopes=req.scopes,
                open_browser=bool(req.open_browser),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"GitHub OAuth 2.1 启动失败：{exc}") from exc

    @api.post("/api/mcp/github/auth/device")
    async def mcp_github_auth_device(request: GitHubMcpDeviceRequest | None = None) -> dict[str, Any]:
        from ccode.github_mcp import get_github_mcp_manager
        req = request or GitHubMcpDeviceRequest()
        try:
            return await get_github_mcp_manager().start_device_login(
                get_manager(),
                oauth_client_id=req.oauth_client_id,
                scopes=req.scopes,
                open_browser=bool(req.open_browser),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"GitHub Device Code 请求失败：{exc}") from exc

    @api.post("/api/mcp/github/auth/gh-cli")
    async def mcp_github_auth_gh_cli() -> dict[str, Any]:
        from ccode.github_mcp import get_github_mcp_manager
        try:
            return await get_github_mcp_manager().login_with_gh_cli(get_manager())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"GitHub CLI 登录导入失败：{exc}") from exc

    @api.post("/api/mcp/github/auth/cancel")
    async def mcp_github_auth_cancel() -> dict[str, Any]:
        from ccode.github_mcp import get_github_mcp_manager
        mgr = get_github_mcp_manager()
        await mgr.cancel_active_flow()
        return mgr.status(get_manager())

    @api.post("/api/mcp/github/logout")
    async def mcp_github_logout() -> dict[str, Any]:
        from ccode.github_mcp import get_github_mcp_manager
        return await get_github_mcp_manager().logout(get_manager())

    # ── Skills v2.5: Bulk Export (registered BEFORE /api/skills/{skill_id}) & Update ──

    @api.get("/api/skills/export")
    async def export_skills_endpoint(
        include_builtin: bool = Query(default=False),
        ids: str = Query(default=""),
    ) -> dict[str, Any]:
        selected_ids = [item.strip() for item in ids.split(",") if item.strip()] if ids else None
        try:
            return export_all_skills(include_builtin=bool(include_builtin), ids=selected_ids)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"Skill not found: {exc.args[0]}") from exc

    @api.patch("/api/skills/{skill_id}")
    async def update_skill_endpoint(skill_id: str, request: SkillUpdateRequest) -> dict[str, Any]:
        try:
            updated = update_skill(
                skill_id,
                enabled=request.enabled,
                version=request.version,
                permissions=request.permissions,
            )
        except KeyError:
            raise HTTPException(status_code=404, detail="Skill not found")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Could not save Skills: {exc.strerror}") from exc
        return {"skill": updated, "skills": list_skills()}

    return api
