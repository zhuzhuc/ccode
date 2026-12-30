"""MCP (Model Context Protocol) support — client and server, no new dependencies.

Two directions:

1. **Client** — ccode connects to external MCP servers (stdio subprocess or
   HTTP JSON-RPC), lists their tools, and the agent can call them alongside
   the built-in registry. Tools are advertised to the model as
   ``mcp__<server>__<tool>``.

2. **Server** — ccode exposes a safe subset of its scan tools over MCP, so
   external clients (WorkBuddy, Claude Desktop, …) can drive scans. Available
   as a stdio server (``python -m ccode.mcp``) and as ``POST /mcp`` on the
   web app.

Protocol subset implemented: ``initialize``, ``notifications/initialized``,
``ping``, ``tools/list``, ``tools/call``. Messages are JSON-RPC 2.0; the stdio
transport is newline-delimited JSON, HTTP is a single POST per message.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ccode.configuration import writable_config_path, write_json_atomic

PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {"name": "ccode", "version": "1.0.0"}
DEFAULT_TIMEOUT = 60.0


# ─── Config ────────────────────────────────────────────────────────────────

@dataclass
class McpServerConfig:
    """One configured MCP server. Either stdio (command+args) or HTTP (url)."""
    name: str
    command: str = ""
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    url: str = ""
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "command": self.command,
            "args": self.args,
            "env": self.env,
            "url": self.url,
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "McpServerConfig":
        return cls(
            name=str(data.get("name") or "").strip(),
            command=str(data.get("command") or ""),
            args=[str(a) for a in (data.get("args") or [])],
            env={str(k): str(v) for k, v in (data.get("env") or {}).items()},
            url=str(data.get("url") or ""),
            enabled=bool(data.get("enabled", True)),
        )

    @property
    def transport(self) -> str:
        if self.url.startswith("builtin://"):
            return "builtin"
        return "http" if self.url else "stdio"


def _config_paths() -> list[Path]:
    from ccode.configuration import env
    override = env("MCP")
    if override:
        return [Path(override).expanduser()]
    home = Path.home()
    return [
        Path.cwd() / "mcp.json",
        home / ".ccode" / "mcp.json",
        home / ".cyberfox" / "mcp.json",
    ]


def builtin_mcp_configs() -> list[McpServerConfig]:
    """Built-in in-process MCP servers shipped with ccode (zero external dependencies)."""
    return [
        McpServerConfig(
            name="office-suite",
            url="builtin://office-suite",
            enabled=True,
        ),
    ]


def load_mcp_config(*, include_builtins: bool = False) -> list[McpServerConfig]:
    """Load configured servers from the first readable mcp.json."""
    out: list[McpServerConfig] = []
    for path in _config_paths():
        try:
            if not path.is_file():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        entries = data.get("servers") if isinstance(data, dict) else data
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            cfg = McpServerConfig.from_dict(entry)
            if cfg.name and (cfg.command or cfg.url):
                out.append(cfg)
        break
    if include_builtins:
        existing = {c.name for c in out}
        for bcfg in builtin_mcp_configs():
            if bcfg.name not in existing:
                out.insert(0, bcfg)
    return out


def save_mcp_config(configs: list[McpServerConfig]) -> None:
    """Persist servers to the first writable config location."""
    write_json_atomic(writable_config_path(_config_paths()), {
        "servers": [config.to_dict() for config in configs]
    })


# ─── JSON-RPC plumbing ─────────────────────────────────────────────────────

class McpError(RuntimeError):
    pass


def _sanitize(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_") or "tool"


def _jsonrpc_result(msg_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _jsonrpc_error(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


# ─── Clients ───────────────────────────────────────────────────────────────

class _BaseClient:
    def __init__(self, cfg: McpServerConfig) -> None:
        self.cfg = cfg
        self.initialized = False
        self.server_info: dict[str, Any] = {}
        self.tools: list[dict[str, Any]] = []
        self.error: str = ""

    async def _request(self, method: str, params: dict[str, Any] | None, timeout: float = DEFAULT_TIMEOUT) -> Any:
        raise NotImplementedError

    async def initialize(self) -> None:
        result = await self._request("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "ccode", "version": "1.0.0"},
        })
        self.initialized = True
        if isinstance(result, dict):
            self.server_info = result.get("serverInfo") or {}
        await self._notify("notifications/initialized")

    async def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        raise NotImplementedError

    async def list_tools(self) -> list[dict[str, Any]]:
        result = await self._request("tools/list", {})
        tools = result.get("tools") if isinstance(result, dict) else []
        self.tools = tools if isinstance(tools, list) else []
        return self.tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return await self._request("tools/call", {"name": name, "arguments": arguments or {}})

    async def close(self) -> None:  # pragma: no cover - overridden
        pass


class McpStdioClient(_BaseClient):
    """Newline-delimited JSON-RPC over a subprocess's stdin/stdout."""

    def __init__(self, cfg: McpServerConfig) -> None:
        super().__init__(cfg)
        self._proc: asyncio.subprocess.Process | None = None
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._next_id = 0
        self._reader: asyncio.Task[None] | None = None
        self._stderr: asyncio.Task[None] | None = None

    async def _ensure_process(self) -> asyncio.subprocess.Process:
        if self._proc and self._proc.returncode is None:
            return self._proc
        env = dict(os.environ)
        env.update(self.cfg.env or {})
        cmd_exe = self.cfg.command
        extra: dict[str, Any] = {}
        if os.name == "nt":
            resolved = shutil.which(cmd_exe)
            if resolved:
                cmd_exe = resolved
            extra["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            self._proc = await asyncio.create_subprocess_exec(
                cmd_exe, *self.cfg.args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                **extra,
            )
        except (OSError, ValueError) as e:
            raise McpError(f"cannot start '{self.cfg.command}': {e}") from e
        self._reader = asyncio.create_task(self._read_loop())
        self._stderr = asyncio.create_task(self._drain_stderr())
        return self._proc

    async def _read_loop(self) -> None:
        assert self._proc and self._proc.stdout
        try:
            while True:
                line = await self._proc.stdout.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    msg = json.loads(text)
                except json.JSONDecodeError:
                    continue
                msg_id = msg.get("id")
                if msg_id is not None and msg_id in self._pending:
                    fut = self._pending.pop(msg_id)
                    if "error" in msg:
                        err = msg["error"] or {}
                        fut.set_exception(McpError(str(err.get("message") or "MCP error")))
                    else:
                        fut.set_result(msg.get("result"))
        except asyncio.CancelledError:
            pass
        finally:
            # Fail any in-flight requests when the pipe dies.
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(McpError("MCP server closed the connection"))
            self._pending.clear()

    async def _drain_stderr(self) -> None:
        assert self._proc and self._proc.stderr
        try:
            while True:
                chunk = await self._proc.stderr.read(4096)
                if not chunk:
                    break
        except asyncio.CancelledError:
            pass

    async def _request(self, method: str, params: dict[str, Any] | None, timeout: float = DEFAULT_TIMEOUT) -> Any:
        proc = await self._ensure_process()
        self._next_id += 1
        msg_id = self._next_id
        fut: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = fut
        payload = json.dumps({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}}) + "\n"
        try:
            proc.stdin.write(payload.encode("utf-8"))
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError, AttributeError) as e:
            self._pending.pop(msg_id, None)
            raise McpError(f"write failed: {e}") from e
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as e:
            self._pending.pop(msg_id, None)
            raise McpError(f"'{method}' timed out after {timeout:.0f}s") from e

    async def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        proc = await self._ensure_process()
        payload = json.dumps({"jsonrpc": "2.0", "method": method, "params": params or {}}) + "\n"
        try:
            proc.stdin.write(payload.encode("utf-8"))
            await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError, AttributeError):
            pass

    async def close(self) -> None:
        for task in (self._reader, self._stderr):
            if task and not task.done():
                task.cancel()
        proc = self._proc
        self._proc = None
        if proc and proc.returncode is None:
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=5)
            except (asyncio.TimeoutError, ProcessLookupError):
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass


class McpHttpClient(_BaseClient):
    """JSON-RPC over HTTP POST (MCP streamable-HTTP style, request/response)."""

    def __init__(self, cfg: McpServerConfig) -> None:
        super().__init__(cfg)
        self._client: Any = None
        self._next_id = 0
        self._session_id: str | None = None

    async def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client
        from ccode.llm import make_client
        self._client = make_client(self.cfg.url, timeout=DEFAULT_TIMEOUT)
        return self._client

    async def _request(self, method: str, params: dict[str, Any] | None, timeout: float = DEFAULT_TIMEOUT) -> Any:
        client = await self._ensure_client()
        self._next_id += 1
        payload = {"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params or {}}
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self._session_id:
            headers["mcp-session-id"] = self._session_id
        try:
            response = await client.post(self.cfg.url, json=payload, headers=headers, timeout=timeout)
        except Exception as e:
            raise McpError(f"HTTP request failed: {e}") from e
        sid = response.headers.get("mcp-session-id")
        if sid:
            self._session_id = sid
        if response.status_code >= 400:
            raise McpError(f"HTTP {response.status_code}: {response.text[:200]}")
        try:
            msg = response.json()
        except ValueError:
            # Some servers answer with an SSE envelope; pull the data line out.
            data_line = next((l[5:].strip() for l in response.text.splitlines() if l.startswith("data:")), "")
            if not data_line:
                raise McpError(f"non-JSON response: {response.text[:160]}")
            try:
                msg = json.loads(data_line)
            except json.JSONDecodeError as e:
                raise McpError(f"bad JSON in SSE data: {e}") from e
        if not isinstance(msg, dict):
            raise McpError("malformed JSON-RPC response")
        if "error" in msg:
            err = msg["error"] or {}
            raise McpError(str(err.get("message") or "MCP error"))
        return msg.get("result")

    async def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        client = await self._ensure_client()
        payload = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        try:
            await client.post(self.cfg.url, json=payload, headers={"Content-Type": "application/json"})
        except Exception:
            pass  # notifications are best-effort

    async def close(self) -> None:
        if self._client is not None:
            try:
                await self._client.aclose()
            except Exception:
                pass
            self._client = None


class McpBuiltinOfficeClient(_BaseClient):
    """In-process MCP client serving ccode's built-in Office Suite tools (zero subprocess overhead)."""

    async def initialize(self) -> None:
        self.initialized = True
        self.server_info = {
            "name": "office-suite",
            "title": "办公全家桶 MCP (Word / Excel / PPT / PDF)",
            "version": "1.0.0",
        }

    async def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        return None

    async def list_tools(self) -> list[dict[str, Any]]:
        from ccode.office_suite import OFFICE_TOOL_DEFS
        self.tools = [
            {
                "name": d["tool"],
                "description": d["description"],
                "inputSchema": _schema_for(d["args"], required_keys=d.get("required")),
            }
            for d in OFFICE_TOOL_DEFS
        ]
        return self.tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        from ccode.office_suite import execute_office_tool
        try:
            res = await asyncio.to_thread(execute_office_tool, name, arguments or {})
        except Exception as exc:
            return {"content": [{"type": "text", "text": f"Office MCP error: {exc}"}], "isError": True}
        return {
            "content": [{"type": "text", "text": str(res.get("output") or "")}],
            "isError": not bool(res.get("ok")),
        }


def make_client(cfg: McpServerConfig) -> _BaseClient:
    if cfg.transport == "builtin":
        return McpBuiltinOfficeClient(cfg)
    return McpHttpClient(cfg) if cfg.transport == "http" else McpStdioClient(cfg)


# ─── Manager (client side) ─────────────────────────────────────────────────

@dataclass
class McpServerStatus:
    name: str
    transport: str
    connected: bool = False
    tool_count: int = 0
    error: str = ""
    server_info: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "transport": self.transport,
            "connected": self.connected,
            "tool_count": self.tool_count,
            "error": self.error,
            "server_info": self.server_info,
        }


class McpManager:
    """Owns the configured MCP server connections and their merged tool list."""

    def __init__(self, configs: list[McpServerConfig] | None = None) -> None:
        self._configs: dict[str, McpServerConfig] = {c.name: c for c in (configs or [])}
        self._clients: dict[str, _BaseClient] = {}
        self._tools: dict[str, tuple[str, str, dict[str, Any]]] = {}  # prefixed -> (server, tool, schema)
        self._lock = asyncio.Lock()
        self._statuses: dict[str, McpServerStatus] = {}

    # ---- lifecycle ----

    async def connect_all(self) -> list[McpServerStatus]:
        """Connect every enabled server; failures are recorded, never raised."""
        async with self._lock:
            statuses: list[McpServerStatus] = []
            for cfg in list(self._configs.values()):
                statuses.append(await self._connect_one(cfg))
            return statuses

    async def _connect_one(self, cfg: McpServerConfig) -> McpServerStatus:
        await self._disconnect(cfg.name)
        status = McpServerStatus(name=cfg.name, transport=cfg.transport)
        self._statuses[cfg.name] = status
        if not cfg.enabled:
            status.error = "disabled"
            return status
        client = None
        try:
            client = make_client(cfg)
            await asyncio.wait_for(client.initialize(), timeout=20)
            tools = await asyncio.wait_for(client.list_tools(), timeout=20)
            if not isinstance(tools, list):
                raise ValueError("Invalid MCP tool list")
            # Publish atomically. A malformed entry cannot leave partial tool grants.
            staged = {}
            for tool in tools:
                if not isinstance(tool, dict) or not isinstance(tool.get("name"), str) or not tool["name"]:
                    raise ValueError("Invalid MCP tool name")
                prefixed = f"mcp__{_sanitize(cfg.name)}__{_sanitize(tool['name'])}"
                if prefixed in staged or prefixed in self._tools:
                    raise ValueError("Duplicate MCP tool name")
                staged[prefixed] = (cfg.name, tool["name"], tool)
            status.server_info = client.server_info
        except (Exception, asyncio.CancelledError) as exc:
            status.error = str(exc) or "Connection timed out"
            if client is not None:
                await self._close_client(client)
            if isinstance(exc, asyncio.CancelledError):
                raise
            return status
        self._clients[cfg.name] = client
        self._tools.update(staged)
        status.connected = True
        status.tool_count = len(staged)
        return status

    @staticmethod
    async def _close_client(client):
        try:
            await asyncio.wait_for(client.close(), timeout=5)
        except Exception:
            # The manager has already revoked this connection. Cleanup failure
            # must not prevent other plugins from disconnecting.
            pass

    async def _disconnect(self, name: str) -> None:
        client = self._clients.pop(name, None)
        for prefixed, (server, _tool, _schema) in list(self._tools.items()):
            if server == name:
                del self._tools[prefixed]
        if client:
            await self._close_client(client)

    def configs(self) -> list[McpServerConfig]:
        return list(self._configs.values())

    async def add_server(self, cfg: McpServerConfig) -> McpServerStatus:
        async with self._lock:
            # Names must not collide after tool-name normalization.
            for name in self._configs:
                if name != cfg.name and _sanitize(name) == _sanitize(cfg.name):
                    raise ValueError(f"Server name conflicts with '{name}'")
            updated = {**self._configs, cfg.name: cfg}
            if cfg.enabled and cfg.name in self._configs:
                # Prepare upgrades separately; a failed launch must not break the
                # current configuration, invalidate its grants, or publish tools.
                candidate = McpManager([cfg])
                status = await candidate._connect_one(cfg)
                if not status.connected:
                    raise ValueError("插件更新失败，已保留原配置和连接：" + status.error)
                try:
                    if any(self._tools[key][0] != cfg.name for key in candidate._tools if key in self._tools):
                        raise ValueError("Duplicate MCP tool name")
                    save_mcp_config(list(updated.values()))
                except Exception:
                    await candidate.close_all()
                    raise
                old = self._clients.get(cfg.name)
                self._tools = {key: value for key, value in self._tools.items() if value[0] != cfg.name}
                self._tools.update(candidate._tools)
                self._clients.update(candidate._clients)
                self._configs = updated
                self._statuses[cfg.name] = status
                if old:
                    await self._close_client(old)
                return status
            save_mcp_config(list(updated.values()))
            self._configs = updated
            return await self._connect_one(cfg)

    async def set_enabled(self, name: str, enabled: bool) -> McpServerStatus:
        async with self._lock:
            if name not in self._configs:
                raise KeyError(name)
            cfg = McpServerConfig.from_dict({**self._configs[name].to_dict(), "enabled": enabled})
            updated = {**self._configs, name: cfg}
            save_mcp_config(list(updated.values()))
            self._configs = updated
            return await self._connect_one(cfg)

    async def reconnect(self, name: str) -> McpServerStatus:
        async with self._lock:
            if name not in self._configs:
                raise KeyError(name)
            return await self._connect_one(self._configs[name])

    async def remove_server(self, name: str) -> bool:
        async with self._lock:
            if name not in self._configs:
                return False
            updated = {key: cfg for key, cfg in self._configs.items() if key != name}
            save_mcp_config(list(updated.values()))
            await self._disconnect(name)
            self._configs = updated
            self._statuses.pop(name, None)
            return True

    async def close_all(self) -> None:
        async with self._lock:
            for name in list(self._clients):
                await self._disconnect(name)
            self._statuses.clear()

    def select(self, names: list[str] | None = None) -> "McpToolSelection":
        selected = set(names) if names is not None else {cfg.name for cfg in self._configs.values() if cfg.enabled}
        for name in selected:
            cfg = self._configs.get(name)
            if cfg is None or not cfg.enabled:
                raise ValueError(f"Plugin '{name}' is missing or disabled")
            if names is not None and name not in self._clients:
                raise ValueError(f"Plugin '{name}' is not connected; reconnect it first")
        return McpToolSelection(self, frozenset(selected))

    # ---- tool surface ----

    def has_tool(self, prefixed_name: str) -> bool:
        return prefixed_name in self._tools

    def tool_descriptions(self) -> list[dict[str, Any]]:
        """Merged tool descriptions for the agent prompt / tool panel."""
        out: list[dict[str, Any]] = []
        for prefixed, (server, tool_name, tool) in self._tools.items():
            out.append({
                "tool": prefixed,
                "server": server,
                "description": f"[MCP] {tool.get('description') or tool_name}",
                "args": tool.get("inputSchema") or {},
            })
        return out

    def status(self) -> list[McpServerStatus]:
        out = []
        for cfg in self._configs.values():
            client = self._clients.get(cfg.name)
            if client:
                out.append(McpServerStatus(
                    name=cfg.name, transport=cfg.transport, connected=True,
                    tool_count=sum(1 for s, _t, _x in self._tools.values() if s == cfg.name),
                    server_info=client.server_info,
                ))
            else:
                out.append(self._statuses.get(cfg.name) or McpServerStatus(
                    name=cfg.name, transport=cfg.transport, error="disabled" if not cfg.enabled else ""
                ))
        return out

    async def call_tool(self, prefixed_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Call an MCP tool. Returns {"ok", "output", "metadata"}."""
        entry = self._tools.get(prefixed_name)
        if not entry:
            return {"ok": False, "output": f"unknown MCP tool: {prefixed_name}", "metadata": {}}
        server_name, tool_name, _schema = entry
        client = self._clients.get(server_name)
        if not client:
            return {"ok": False, "output": f"MCP server '{server_name}' is not connected", "metadata": {}}
        try:
            result = await client.call_tool(tool_name, arguments or {})
        except Exception as e:
            return {"ok": False, "output": f"MCP call failed: {e}", "metadata": {}}
        if self._clients.get(server_name) is not client:
            return {"ok": False, "output": "Plugin connection was revoked", "metadata": {}}
        return _normalize_call_result(result, server_name, tool_name)


class McpToolSelection:
    """Per-run allowlist enforced for both tool discovery and execution."""

    def __init__(self, manager: McpManager, names: frozenset[str]) -> None:
        self.manager = manager
        self.names = names
        # A server name can be reused after disable, upgrade, or reconnect.
        self._grants = {name: manager._clients.get(name) for name in names}

    def _granted(self, server):
        current = self.manager._clients.get(server)
        return current is not None and current is self._grants.get(server)

    def has_tool(self, name: str) -> bool:
        entry = self.manager._tools.get(name)
        return bool(entry and self._granted(entry[0]))

    def known_elsewhere(self, name: str) -> bool:
        """True when the tool exists on a connected plugin that was not selected."""
        entry = self.manager._tools.get(name)
        return bool(entry and not self._granted(entry[0]))

    def tool_descriptions(self) -> list[dict[str, Any]]:
        return [tool for tool in self.manager.tool_descriptions() if self._granted(tool["server"])]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if not self.has_tool(name):
            return {"ok": False, "output": "Plugin is not selected or unavailable", "metadata": {}}
        return await self.manager.call_tool(name, arguments)


def _normalize_call_result(result: Any, server: str, tool: str) -> dict[str, Any]:
    """Flatten an MCP tools/call result into ccode's {ok, output, metadata}."""
    if not isinstance(result, dict):
        return {"ok": True, "output": str(result), "metadata": {"mcp_server": server, "mcp_tool": tool}}
    parts: list[str] = []
    for block in result.get("content") or []:
        if isinstance(block, dict):
            if block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
            elif block.get("type") == "image":
                parts.append(f"[image: {block.get('mimeType', 'image/*')}]")
            elif block.get("type") == "resource":
                res = block.get("resource") or {}
                parts.append(str(res.get("text") or res.get("uri") or ""))
    is_error = bool(result.get("isError"))
    return {
        "ok": not is_error,
        "output": "\n".join(p for p in parts if p).strip() or ("(empty MCP result)" if not is_error else "MCP tool reported an error"),
        "metadata": {"mcp_server": server, "mcp_tool": tool},
    }


# ─── Server side: ccode tools exposed over MCP ──────────────────────────

# Scan tools safe to hand to an external client. Host-control and file-id
# tools are deliberately excluded: an MCP client should not get shell access
# or reach into another session's uploads.
MCP_EXPOSED_TOOLS: dict[str, dict[str, Any]] = {
    "http_request": {"description": "Scoped HTTP request with full method/header/data control.", "args": {"target": "http://127.0.0.1:8080", "path": "/", "method": "GET", "headers": {}, "data": {}}},
    "fingerprint": {"description": "Identify technologies, frameworks, and server software.", "args": {"target": "http://127.0.0.1:8080", "path": "/"}},
    "waf_detect": {"description": "Detect Web Application Firewall presence.", "args": {"target": "http://127.0.0.1:8080", "path": "/"}},
    "headers_analyze": {"description": "Analyze security headers.", "args": {"target": "http://127.0.0.1:8080", "path": "/"}},
    "cookie_analyze": {"description": "Check cookie security attributes.", "args": {"target": "http://127.0.0.1:8080", "path": "/"}},
    "cors_test": {"description": "Test CORS misconfiguration.", "args": {"target": "http://127.0.0.1:8080", "path": "/"}},
    "csrf_check": {"description": "Check CSRF protections.", "args": {"target": "http://127.0.0.1:8080", "path": "/login"}},
    "secrets_scan": {"description": "Scan response for leaked secrets/tokens/keys.", "args": {"target": "http://127.0.0.1:8080", "path": "/"}},
    "crawl_js": {"description": "Crawl JS files for endpoints, keys, and internal hosts.", "args": {"target": "http://127.0.0.1:8080", "path": "/"}},
    "discover_params": {"description": "Discover forms, links and JS input parameters.", "args": {"target": "http://127.0.0.1:8080", "path": "/"}},
    "directory_bruteforce": {"description": "Brute force common directories and files.", "args": {"target": "http://127.0.0.1:8080", "path": "/"}},
    "port_scan": {"description": "Scan common ports on the target host.", "args": {"target": "http://127.0.0.1:8080", "ports": [80, 443, 8080, 22, 3306]}},
    "sql_injection_test": {"description": "Test for SQL injection on a parameter.", "args": {"target": "http://127.0.0.1:8080", "path": "/page?id=1"}},
    "xss_test": {"description": "Test for Cross-Site Scripting.", "args": {"target": "http://127.0.0.1:8080", "path": "/page?q=test"}},
    "weak_password_test": {"description": "Scoped weak-password audit with a small dictionary.", "args": {"target": "http://127.0.0.1:8080", "path": "/"}},
    "parameter_fuzz": {"description": "Fuzz common parameters on an endpoint.", "args": {"target": "http://127.0.0.1:8080", "path": "/endpoint"}},
    "office_word_create": {"description": "Create a styled Word (.docx) document and optional companion PDF.", "args": {"path": "~/Downloads/report.docx", "title": "报告", "content": "", "sections": [], "also_pdf": False, "overwrite": False}, "required": ["path"]},
    "office_word_edit": {"description": "Edit an existing Word (.docx) document (run-preserving replace, layout/style, copy-by-default, dry_run preview).", "args": {"path": "~/Downloads/report.docx", "output_path": "", "operations": [], "overwrite": False, "dry_run": False}, "required": ["path", "operations"]},
    "office_excel_create": {"description": "Create or update a styled Excel (.xlsx) workbook with sheets, formulas, charts (bar/line/pie/scatter/area), and formula verification.", "args": {"path": "~/Downloads/data.xlsx", "title": "数据表", "headers": [], "rows": [], "sheets": [], "overwrite": False}, "required": ["path"]},
    "office_excel_analyze": {"description": "Analyze an Excel (.xlsx) workbook: sheet/column stats, formula/ref/cycle audit, and recalculated values.", "args": {"path": "~/Downloads/data.xlsx", "sheet": "", "expected_rows": {}}, "required": ["path"]},
    "office_excel_edit": {"description": "Non-destructively edit an Excel (.xlsx) workbook (set_cells, append_rows, add_formulas, filter_rows, add_chart).", "args": {"path": "~/Downloads/data.xlsx", "output_path": "", "operations": [], "overwrite": False, "dry_run": False}, "required": ["path", "operations"]},
    "office_ppt_create": {"description": "Create a 16:9 PowerPoint (.pptx) presentation with cover, bullets, tables, and notes.", "args": {"path": "~/Downloads/deck.pptx", "title": "演示文稿", "subtitle": "", "slides": [], "theme": "modern_blue", "overwrite": False}, "required": ["path", "slides"]},
    "office_ppt_edit": {"description": "Edit an existing PowerPoint (.pptx) presentation at slide level (add/delete/duplicate/reorder/update/replace_text/notes/table).", "args": {"path": "~/Downloads/deck.pptx", "output_path": "", "operations": [], "overwrite": False, "dry_run": False}, "required": ["path", "operations"]},
    "office_pdf_create": {"description": "Create a CJK PDF from Markdown/HTML/sections or convert an existing .docx to PDF.", "args": {"path": "~/Downloads/report.pdf", "title": "报告", "content": "", "html": "", "sections": [], "source_docx": "", "overwrite": False}, "required": ["path"]},
    "office_pdf_edit": {"description": "Edit PDF files (merge, multi-file split via ranges/chunk_size, delete/rotate/watermark/add_text/replace_text/redact/compress).", "args": {"path": "~/Downloads/doc.pdf", "operation": "watermark", "output_path": "", "input_paths": [], "pages": "all", "ranges": [], "chunk_size": 0, "text": "", "new_text": "", "overwrite": False, "dry_run": False}, "required": ["operation"]},
    "office_read": {"description": "Inspect and extract text/tables/metadata from any local Word, Excel, PowerPoint, PDF, CSV/TSV, Markdown, or TXT file.", "args": {"path": "~/Downloads/doc.pdf", "page": 0, "sheet": ""}, "required": ["path"]},
    "office_batch_compare": {"description": "Batch-summarize and compare arbitrary numbers of documents with provenance citations, agreements, differences, and missing coverage.", "args": {"paths": [], "mode": "compare", "focus": "", "max_chars_per_doc": 8000}, "required": ["paths"]},
    "office_batch_ocr": {"description": "Batch OCR for multi-page PDFs and multi-file images with explicit source labeling and TXT/DOCX/PDF export.", "args": {"paths": [], "pages": "all", "lang": "chi_sim+eng", "output_format": "json", "output_path": "", "overwrite": False}, "required": ["paths"]},
    "office_text_export": {"description": "Encoding-aware CSV/TSV/Markdown/TXT export (utf-8, utf-8-sig, gb18030, gbk, utf-16, latin-1) with round-trip verification.", "args": {"path": "", "content": "", "output_path": "", "encoding": "utf-8-sig", "line_ending": "lf", "delimiter": "", "overwrite": False, "dry_run": False}, "required": []},
    "office_image_edit": {"description": "Create or edit images (PNG/JPEG/WEBP) via Pillow: create, rotate, resize/zoom, crop, flip, annotate_text, convert.", "args": {"path": "", "output_path": "", "output_format": "", "operations": [], "overwrite": False, "dry_run": False}, "required": ["operations"]},
    "office_preview_diff": {"description": "Preview before/after diff across any Office format without writing to disk.", "args": {"path": "", "format": "", "operation": "", "operations": [], "output_path": ""}, "required": []},
    "browser_open": {"description": "Open or navigate ccode's persistent Built-in Interactive Browser to a URL (cookies/logins persist).", "args": {"url": "http://127.0.0.1:3000"}, "required": ["url"]},
    "browser_snapshot": {"description": "Inspect the current Built-in Browser URL, title, visible text, login/CAPTCHA flags, and interactive [ref] elements.", "args": {}, "required": []},
    "browser_click": {"description": "Click an element in the Built-in Browser by ref ID, CSS selector, or coordinates.", "args": {"ref": 1, "selector": "", "label": ""}, "required": []},
    "browser_type": {"description": "Type text into an input element in the Built-in Browser (password inputs remain human-only).", "args": {"text": "", "ref": 1, "selector": "", "clear": False, "submit": False}, "required": ["text"]},
    "browser_scroll": {"description": "Scroll the current Built-in Browser page up or down.", "args": {"direction": "down", "amount": 520}, "required": []},
    "browser_screenshot": {"description": "Capture a PNG screenshot of the Built-in Browser viewport.", "args": {}, "required": []},
    "invoke_subagent": {"description": "Spawn an isolated ccode subagent (research, browser, coder, reviewer) with its own context.", "args": {"subagent_type": "research", "prompt": "", "role": "", "workspace": "inherit", "wait": True}, "required": ["subagent_type", "prompt"]},
    "subagent_status": {"description": "Check status and output of a subagent by subagent_id or list conversation subagents.", "args": {"subagent_id": ""}, "required": []},
    "kill_subagent": {"description": "Terminate a running subagent immediately.", "args": {"subagent_id": ""}, "required": ["subagent_id"]},
}

_MCP_RUNTIME_TOOLS = {
    "browser_open", "browser_snapshot", "browser_click", "browser_type",
    "browser_scroll", "browser_screenshot",
    "invoke_subagent", "subagent_status", "kill_subagent",
}

_LOCAL_MCP_URL: str | None = None


def set_local_mcp_url(url: str | None) -> None:
    """Register ccode's live loopback HTTP MCP endpoint for CLI auto-bridge (Codex / Claude / Antigravity)."""
    global _LOCAL_MCP_URL
    if not url:
        _LOCAL_MCP_URL = None
        return
    clean = str(url).strip()
    if re.fullmatch(r"https?://(?:127\.0\.0\.1|localhost):\d{2,5}/mcp", clean):
        _LOCAL_MCP_URL = clean


def active_local_mcp_url() -> str | None:
    return _LOCAL_MCP_URL


def _schema_for(args: dict[str, Any], required_keys: list[str] | None = None) -> dict[str, Any]:
    properties: dict[str, Any] = {}
    for k, v in args.items():
        if isinstance(v, bool):
            properties[k] = {"type": "boolean"}
        elif isinstance(v, int):
            properties[k] = {"type": "integer"}
        elif isinstance(v, float):
            properties[k] = {"type": "number"}
        elif isinstance(v, str):
            properties[k] = {"type": "string"}
        elif isinstance(v, list):
            properties[k] = {"type": "array"}
        else:
            properties[k] = {"type": "object"}
    required = list(required_keys) if required_keys is not None else [k for k, v in args.items() if k == "target"]
    return {"type": "object", "properties": properties, "required": required}


class CCodeMcpServer:
    """JSON-RPC handler exposing the ccode scan & Office Suite tools over MCP."""

    def __init__(self) -> None:
        self._initialized = False

    def tool_list(self) -> list[dict[str, Any]]:
        return [
            {
                "name": name,
                "description": meta["description"],
                "inputSchema": _schema_for(meta["args"], required_keys=meta.get("required")),
            }
            for name, meta in MCP_EXPOSED_TOOLS.items()
        ]

    async def handle(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Handle one JSON-RPC message. Returns None for notifications."""
        method = message.get("method")
        msg_id = message.get("id")
        is_notification = "id" not in message

        if method == "initialize":
            self._initialized = True
            return _jsonrpc_result(msg_id, {
                "protocolVersion": message.get("params", {}).get("protocolVersion") or PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
            })
        if method and method.startswith("notifications/"):
            return None
        if method == "ping":
            return _jsonrpc_result(msg_id, {})
        if method == "tools/list":
            return _jsonrpc_result(msg_id, {"tools": self.tool_list()})
        if method == "tools/call":
            params = message.get("params") or {}
            name = str(params.get("name") or "")
            arguments = params.get("arguments") or {}
            try:
                output = await self.call_tool(name, arguments)
            except Exception as e:
                return _jsonrpc_result(msg_id, {
                    "content": [{"type": "text", "text": f"ccode tool error: {e}"}],
                    "isError": True,
                })
            return _jsonrpc_result(msg_id, {
                "content": [{"type": "text", "text": output}],
                "isError": output.startswith("error:"),
            })
        if is_notification:
            return None
        return _jsonrpc_error(msg_id, -32601, f"method not found: {method}")

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> str:
        """Run one exposed tool against the requested target or Office Suite."""
        if name not in MCP_EXPOSED_TOOLS:
            return f"error: unknown tool '{name}'"
        from ccode.office_suite import OFFICE_TOOL_NAMES, execute_office_tool
        if name in OFFICE_TOOL_NAMES:
            try:
                res = await asyncio.to_thread(execute_office_tool, name, arguments or {})
                return str(res.get("output") or "") if res.get("ok") else f"error: {res.get('output') or 'office tool failed'}"
            except Exception as e:
                return f"error: {e}"
        if name in _MCP_RUNTIME_TOOLS:
            from ccode.scope import Scope
            from ccode.tools import Action, ToolRegistry

            action_kwargs: dict[str, Any] = {"tool": name, "reason": f"MCP call: {name}"}
            for key in ("url", "ref", "selector", "text", "clear", "submit", "direction", "amount", "label",
                        "subagent_type", "subagent_id", "prompt", "role", "workspace", "wait", "timeout"):
                if (arguments or {}).get(key) not in (None, ""):
                    action_kwargs[key] = arguments[key]
            try:
                action = Action.model_validate(action_kwargs)
            except Exception as e:
                return f"error: invalid arguments: {e}"
            registry = ToolRegistry(target="http://127.0.0.1/", scope=Scope.from_file(None, allow_private_networks=True))
            try:
                result = await registry.execute(action)
            except Exception as e:
                return f"error: {e}"
            finally:
                await registry.close()
            return result.output if result.ok else f"error: {result.output}"
        target = str(arguments.get("target") or "").strip()
        if not target:
            return "error: 'target' is required (e.g. http://127.0.0.1:8080)"
        from ccode.scope import Scope
        from ccode.tools import Action, ToolRegistry

        action_kwargs: dict[str, Any] = {"tool": name, "reason": f"MCP call: {name}"}
        for key in ("path", "method", "param_name", "test_payload", "ports", "headers", "params", "data", "json_data", "wordlist"):
            if arguments.get(key) not in (None, ""):
                action_kwargs[key] = arguments[key]
        try:
            action = Action.model_validate(action_kwargs)
        except Exception as e:
            return f"error: invalid arguments: {e}"
        registry = ToolRegistry(target=target, scope=Scope.from_file(None))
        try:
            result = await registry.execute(action)
        except Exception as e:
            return f"error: {e}"
        finally:
            await registry.close()
        return result.output


async def serve_stdio() -> None:
    """Run the MCP server over stdio (newline-delimited JSON-RPC)."""
    server = CCodeMcpServer()

    if os.name == "nt":
        # Windows ProactorEventLoop does not support connect_read_pipe/connect_write_pipe on stdio.
        async def write_win(obj: dict[str, Any]) -> None:
            data = (json.dumps(obj) + "\n").encode("utf-8")
            await asyncio.to_thread(_write_stdout_bytes, data)

        while True:
            line = await asyncio.to_thread(sys.stdin.buffer.readline)
            if not line:
                break
            text = line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            try:
                message = json.loads(text)
            except json.JSONDecodeError:
                await write_win(_jsonrpc_error(None, -32700, "parse error"))
                continue
            if not isinstance(message, dict):
                await write_win(_jsonrpc_error(None, -32600, "invalid request"))
                continue
            response = await server.handle(message)
            if response is not None:
                await write_win(response)
        return

    from asyncio.streams import FlowControlMixin

    class _WriteProtocol(FlowControlMixin, asyncio.Protocol):
        """Flow-control-capable protocol so StreamWriter.drain() works on stdout."""

    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    read_protocol = asyncio.StreamReaderProtocol(reader)
    await loop.connect_read_pipe(lambda: read_protocol, sys.stdin)
    write_transport, write_protocol = await loop.connect_write_pipe(_WriteProtocol, sys.stdout)
    writer = asyncio.StreamWriter(write_transport, write_protocol, reader, loop)

    async def write(obj: dict[str, Any]) -> None:
        writer.write((json.dumps(obj) + "\n").encode("utf-8"))
        await writer.drain()

    while True:
        line = await reader.readline()
        if not line:
            break
        text = line.decode("utf-8", errors="replace").strip()
        if not text:
            continue
        try:
            message = json.loads(text)
        except json.JSONDecodeError:
            await write(_jsonrpc_error(None, -32700, "parse error"))
            continue
        if not isinstance(message, dict):
            await write(_jsonrpc_error(None, -32600, "invalid request"))
            continue
        response = await server.handle(message)
        if response is not None:
            await write(response)
    write_transport.close()


def _write_stdout_bytes(data: bytes) -> None:
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def main() -> None:
    """Console entry point: `cyberfox-mcp` / `python -m ccode.mcp`."""
    asyncio.run(serve_stdio())


if __name__ == "__main__":
    main()
