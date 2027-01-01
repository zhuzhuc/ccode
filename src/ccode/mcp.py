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
import collections
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ccode.configuration import writable_config_path, write_json_atomic

PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {"name": "ccode", "version": "1.0.0"}
DEFAULT_TIMEOUT = 60.0

VALID_PERMISSIONS: tuple[str, ...] = (
    "read_only",
    "network",
    "filesystem",
    "shell",
    "env",
    "mutating",
)
_VALID_PERMISSION_SET = frozenset(VALID_PERMISSIONS)
_SECRET_ENV_RE = re.compile(r"(?:KEY|TOKEN|SECRET|PASS|AUTH|COOKIE)", re.I)
REDACTED_ENV_VALUE = "***REDACTED***"
MAX_VERSION_HISTORY = 10
DEFAULT_CIRCUIT_THRESHOLD = 5
_SERVER_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}$")
_SANDBOX_BLOCKED_PERMISSIONS: dict[str, frozenset[str]] = {
    "chat_only": frozenset({"filesystem", "shell", "mutating"}),
    "read_only": frozenset({"mutating", "shell"}),
}


def is_secret_env_key(key: str) -> bool:
    """Return True when an environment variable key likely holds a secret."""
    return bool(_SECRET_ENV_RE.search(str(key or "")))


def redact_env(env: dict[str, str] | None) -> dict[str, str]:
    """Return a copy of env with secret-looking keys replaced by REDACTED_ENV_VALUE."""
    out: dict[str, str] = {}
    for k, v in (env or {}).items():
        ks = str(k)
        out[ks] = REDACTED_ENV_VALUE if is_secret_env_key(ks) else str(v)
    return out


def normalize_permissions(raw: Any, *, strict: bool = False) -> list[str]:
    """Normalize and deduplicate declared plugin permission strings."""
    if raw is None:
        return []
    if not isinstance(raw, (list, tuple, set, frozenset)):
        if strict:
            raise ValueError("permissions must be a list of permission strings")
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        val = str(item or "").strip().lower()
        if not val:
            continue
        if val not in _VALID_PERMISSION_SET:
            if strict:
                raise ValueError(
                    f"Invalid permission '{val}'; allowed: {', '.join(VALID_PERMISSIONS)}"
                )
            continue
        if val not in seen:
            seen.add(val)
            out.append(val)
    return out


def normalize_dependencies(raw: Any) -> dict[str, Any]:
    """Normalize optional plugin dependency declarations."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}
    for list_key in ("binaries", "runtimes", "env_vars"):
        val = raw.get(list_key)
        if isinstance(val, (list, tuple)):
            items = [str(x).strip() for x in val if str(x or "").strip()]
            if items:
                out[list_key] = list(dict.fromkeys(items))
    url = str(raw.get("url") or "").strip()
    if url:
        out["url"] = url
    return out


def sanitize_history_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Ensure a version_history entry never exposes raw secret env values."""
    raw_env = entry.get("env") if isinstance(entry.get("env"), dict) else {}
    safe_env = {
        str(k): str(v)
        for k, v in raw_env.items()
        if str(k) and not is_secret_env_key(str(k))
    }
    raw_keys = entry.get("env_keys")
    if isinstance(raw_keys, list):
        env_keys = sorted({str(k) for k in raw_keys if str(k)})
    else:
        env_keys = sorted({str(k) for k in raw_env.keys() if str(k)})
    saved_at = entry.get("saved_at")
    try:
        saved_at_num = float(saved_at) if saved_at is not None else time.time()
    except (TypeError, ValueError):
        saved_at_num = time.time()
    raw_headers = entry.get("headers") if isinstance(entry.get("headers"), dict) else {}
    safe_headers = {
        str(k): str(v)
        for k, v in raw_headers.items()
        if str(k) and not is_secret_env_key(str(k))
    }
    raw_auth = entry.get("auth") if isinstance(entry.get("auth"), dict) else {}
    safe_auth = {
        str(k): v
        for k, v in raw_auth.items()
        if str(k) and not is_secret_env_key(str(k))
    }
    return {
        "version": str(entry.get("version") or "1.0.0").strip() or "1.0.0",
        "command": str(entry.get("command") or ""),
        "args": [str(a) for a in (entry.get("args") or [])] if isinstance(entry.get("args"), list) else [],
        "env_keys": env_keys,
        "env": safe_env,
        "url": str(entry.get("url") or ""),
        "headers": safe_headers,
        "auth": safe_auth,
        "permissions": normalize_permissions(entry.get("permissions")),
        "dependencies": normalize_dependencies(entry.get("dependencies")),
        "saved_at": saved_at_num,
    }


def _make_history_snapshot(cfg: "McpServerConfig") -> dict[str, Any]:
    return sanitize_history_entry({
        "version": cfg.version,
        "command": cfg.command,
        "args": list(cfg.args),
        "env_keys": sorted(cfg.env.keys()),
        "env": {k: v for k, v in cfg.env.items() if not is_secret_env_key(k)},
        "url": cfg.url,
        "headers": {k: v for k, v in (cfg.headers or {}).items() if not is_secret_env_key(k)},
        "auth": {k: v for k, v in (cfg.auth or {}).items() if not is_secret_env_key(k)},
        "permissions": list(cfg.permissions),
        "dependencies": dict(cfg.dependencies),
        "saved_at": time.time(),
    })


def _append_history(
    history: list[dict[str, Any]], snapshot: dict[str, Any]
) -> list[dict[str, Any]]:
    cleaned = [sanitize_history_entry(item) for item in (history or []) if isinstance(item, dict)]
    cleaned.append(sanitize_history_entry(snapshot))
    if len(cleaned) > MAX_VERSION_HISTORY:
        cleaned = cleaned[-MAX_VERSION_HISTORY:]
    return cleaned


def _process_memory_bytes(pid: int | None) -> int | None:
    """Best-effort RSS / Working Set memory lookup for a local process PID."""
    if pid is None or pid <= 0:
        return None
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            PROCESS_VM_READ = 0x0010
            kernel32 = ctypes.windll.kernel32
            psapi = ctypes.windll.psapi
            handle = kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, int(pid)
            )
            if not handle:
                handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return None
            try:
                counters = _PROCESS_MEMORY_COUNTERS()
                counters.cb = ctypes.sizeof(counters)
                if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                    return int(counters.WorkingSetSize)
            finally:
                kernel32.CloseHandle(handle)
            return None

        proc_status = Path(f"/proc/{int(pid)}/status")
        if proc_status.is_file():
            for line in proc_status.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("VmRSS:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        return int(parts[1]) * 1024
        try:
            import psutil  # type: ignore[import-not-found]
            return int(psutil.Process(int(pid)).memory_info().rss)
        except Exception:
            return None
    except Exception:
        return None


# ─── Config ────────────────────────────────────────────────────────────────

@dataclass
class McpServerConfig:
    """One configured MCP server. Either stdio (command+args), HTTP (url), or builtin."""
    name: str
    command: str = ""
    args: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    auth: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True
    version: str = "1.0.0"
    pinned_version: str = ""
    permissions: list[str] = field(default_factory=list)
    dependencies: dict[str, Any] = field(default_factory=dict)
    version_history: list[dict[str, Any]] = field(default_factory=list)
    granted_permissions: list[str] = field(default_factory=list)

    def to_dict(self, *, redact_secrets: bool = False) -> dict[str, Any]:
        env_out = redact_env(self.env) if redact_secrets else dict(self.env)
        headers_out = redact_env(self.headers) if redact_secrets else dict(self.headers)
        auth_out = (
            {str(k): v for k, v in (self.auth or {}).items() if not is_secret_env_key(str(k))}
            if isinstance(self.auth, dict)
            else {}
        )
        history_out = [
            sanitize_history_entry(item)
            for item in (self.version_history or [])[-MAX_VERSION_HISTORY:]
            if isinstance(item, dict)
        ]
        return {
            "name": self.name,
            "command": self.command,
            "args": list(self.args),
            "env": env_out,
            "url": self.url,
            "headers": headers_out,
            "auth": auth_out,
            "enabled": self.enabled,
            "version": self.version or "1.0.0",
            "pinned_version": self.pinned_version or "",
            "permissions": normalize_permissions(self.permissions),
            "dependencies": normalize_dependencies(self.dependencies),
            "version_history": history_out,
            "granted_permissions": normalize_permissions(self.granted_permissions),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "McpServerConfig":
        raw_history = data.get("version_history") or []
        history = [
            sanitize_history_entry(item)
            for item in raw_history
            if isinstance(item, dict)
        ][-MAX_VERSION_HISTORY:]
        raw_auth = data.get("auth") if isinstance(data.get("auth"), dict) else {}
        safe_auth = {
            str(k): v
            for k, v in raw_auth.items()
            if str(k) and not is_secret_env_key(str(k))
        }
        return cls(
            name=str(data.get("name") or "").strip(),
            command=str(data.get("command") or ""),
            args=[str(a) for a in (data.get("args") or [])],
            env={str(k): str(v) for k, v in (data.get("env") or {}).items()},
            url=str(data.get("url") or ""),
            headers={str(k): str(v) for k, v in (data.get("headers") or {}).items() if str(k).strip()},
            auth=safe_auth,
            enabled=bool(data.get("enabled", True)),
            version=str(data.get("version") or "1.0.0").strip() or "1.0.0",
            pinned_version=str(data.get("pinned_version") or "").strip(),
            permissions=normalize_permissions(data.get("permissions")),
            dependencies=normalize_dependencies(data.get("dependencies")),
            version_history=history,
            granted_permissions=normalize_permissions(data.get("granted_permissions")),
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
            version="1.0.0",
            permissions=["filesystem"],
            granted_permissions=["filesystem"],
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


# ─── Dependency Preflight ──────────────────────────────────────────────────

def _resolve_executable(binary: str) -> str | None:
    raw = str(binary or "").strip()
    if not raw:
        return None
    p = Path(raw).expanduser()
    if p.is_file():
        return str(p)
    found = shutil.which(raw)
    if found:
        return found
    if raw in {"python", "python3"}:
        return shutil.which("python3") or shutil.which("python") or (sys.executable if Path(sys.executable).is_file() else None)
    return None


async def preflight_server(
    cfg: McpServerConfig,
    *,
    check_http: bool = True,
    timeout: float = 2.0,
) -> dict[str, Any]:
    """Validate dependencies, executables, env vars, and optional HTTP reachability."""
    checks: list[dict[str, Any]] = []
    missing: list[str] = []
    warnings: list[str] = []
    transport = cfg.transport

    if transport == "builtin":
        checks.append({
            "kind": "builtin",
            "name": cfg.name or "builtin",
            "ok": True,
            "detail": "Built-in in-process MCP server ready",
        })
        return {
            "ok": True,
            "name": cfg.name,
            "transport": transport,
            "checks": checks,
            "missing": missing,
            "warnings": warnings,
        }

    deps = normalize_dependencies(cfg.dependencies)
    merged_env = {**os.environ, **(cfg.env or {})}

    if transport == "stdio":
        cmd = str(cfg.command or "").strip()
        if not cmd:
            checks.append({
                "kind": "binary",
                "name": "(command)",
                "ok": False,
                "detail": "stdio server requires a command",
            })
            missing.append("command")
        else:
            resolved = _resolve_executable(cmd)
            checks.append({
                "kind": "binary",
                "name": cmd,
                "ok": bool(resolved),
                "detail": resolved or f"Executable '{cmd}' not found in PATH",
            })
            if not resolved:
                missing.append(cmd)

        seen_bins = {cmd} if cmd else set()
        for bin_name in deps.get("binaries") or []:
            if bin_name in seen_bins:
                continue
            seen_bins.add(bin_name)
            resolved = _resolve_executable(bin_name)
            checks.append({
                "kind": "binary",
                "name": bin_name,
                "ok": bool(resolved),
                "detail": resolved or f"Binary '{bin_name}' not found in PATH",
            })
            if not resolved:
                missing.append(bin_name)

        for rt_name in deps.get("runtimes") or []:
            resolved = _resolve_executable(rt_name)
            checks.append({
                "kind": "runtime",
                "name": rt_name,
                "ok": bool(resolved),
                "detail": resolved or f"Runtime '{rt_name}' not found in PATH",
            })
            if not resolved:
                missing.append(rt_name)

        cmd_base = Path(cmd).stem.lower() if cmd else ""
        if cmd_base in {"npx", "uvx"} and "network" not in (cfg.permissions or []):
            warnings.append(
                f"Command '{cmd}' may fetch packages over the network; consider declaring 'network' permission."
            )
    elif transport == "http":
        target_url = str(cfg.url or deps.get("url") or "").strip()
        parsed = urlsplit(target_url) if target_url else None
        url_valid = bool(
            parsed
            and parsed.scheme in {"http", "https"}
            and parsed.hostname
            and not parsed.username
            and not parsed.password
        )
        checks.append({
            "kind": "url",
            "name": target_url or "(url)",
            "ok": url_valid,
            "detail": (
                f"Valid {parsed.scheme}://{parsed.hostname}"
                if url_valid and parsed
                else "URL must be http(s) with a valid hostname and no embedded credentials"
            ),
        })
        if not url_valid:
            missing.append(target_url or "url")
        elif check_http:
            try:
                from ccode.llm import make_client
                async with make_client(target_url, timeout=max(0.2, float(timeout))) as http_client:
                    try:
                        resp = await http_client.request("HEAD", target_url)
                    except Exception:
                        resp = await http_client.request("OPTIONS", target_url)
                checks.append({
                    "kind": "http_reachability",
                    "name": target_url,
                    "ok": True,
                    "detail": f"Reachable (HTTP {resp.status_code})",
                })
            except Exception as exc:
                checks.append({
                    "kind": "http_reachability",
                    "name": target_url,
                    "ok": False,
                    "detail": f"Unreachable: {exc}",
                })
                missing.append(f"http:{target_url}")

    for var_name in deps.get("env_vars") or []:
        raw_val = merged_env.get(var_name)
        present = bool(raw_val is not None and str(raw_val).strip() != "" and str(raw_val) != REDACTED_ENV_VALUE)
        checks.append({
            "kind": "env",
            "name": var_name,
            "ok": present,
            "detail": "Configured" if present else f"Environment variable '{var_name}' is not set",
        })
        if not present:
            missing.append(f"env:{var_name}")

    high_risk = sorted(set(cfg.permissions or []) & {"shell", "mutating"})
    if high_risk:
        warnings.append(f"Plugin declares elevated permissions: {', '.join(high_risk)}")

    ok = all(bool(c.get("ok")) for c in checks) and not missing
    return {
        "ok": ok,
        "name": cfg.name,
        "transport": transport,
        "checks": checks,
        "missing": missing,
        "warnings": warnings,
    }


# ─── Clients ───────────────────────────────────────────────────────────────

class _BaseClient:
    def __init__(self, cfg: McpServerConfig) -> None:
        self.cfg = cfg
        self.initialized = False
        self.server_info: dict[str, Any] = {}
        self.tools: list[dict[str, Any]] = []
        self.error: str = ""

    @property
    def pid(self) -> int | None:
        return None

    def is_alive(self) -> bool:
        return self.initialized

    def stderr_tail(self, limit: int = 20) -> list[str]:
        return []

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
        self.initialized = False


class McpStdioClient(_BaseClient):
    """Newline-delimited JSON-RPC over a subprocess's stdin/stdout."""

    def __init__(self, cfg: McpServerConfig) -> None:
        super().__init__(cfg)
        self._proc: asyncio.subprocess.Process | None = None
        self._pending: dict[int, asyncio.Future[Any]] = {}
        self._next_id = 0
        self._reader: asyncio.Task[None] | None = None
        self._stderr: asyncio.Task[None] | None = None
        self._stderr_buf: collections.deque[str] = collections.deque(maxlen=64)

    @property
    def pid(self) -> int | None:
        return self._proc.pid if self._proc is not None else None

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    def stderr_tail(self, limit: int = 20) -> list[str]:
        if limit <= 0:
            return []
        items = list(self._stderr_buf)
        return items[-min(limit, 64):]

    async def _ensure_process(self) -> asyncio.subprocess.Process:
        if self._proc and self._proc.returncode is None:
            return self._proc
        env = dict(os.environ)
        env.update(self.cfg.env or {})
        if (
            isinstance(self.cfg.auth, dict)
            and self.cfg.auth.get("type") == "github_oauth"
            and not env.get("GITHUB_PERSONAL_ACCESS_TOKEN")
        ):
            try:
                from ccode.github_mcp import get_github_mcp_manager
                gh_token = get_github_mcp_manager().get_access_token()
                if gh_token:
                    env["GITHUB_PERSONAL_ACCESS_TOKEN"] = gh_token
            except Exception:
                pass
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
        partial = ""
        try:
            while True:
                chunk = await self._proc.stderr.read(4096)
                if not chunk:
                    break
                decoded = partial + chunk.decode("utf-8", errors="replace")
                lines = decoded.splitlines(keepends=True)
                partial = ""
                for raw_line in lines:
                    if raw_line.endswith(("\n", "\r")):
                        cleaned = raw_line.strip()
                        if cleaned:
                            self._stderr_buf.append(cleaned[:512])
                    else:
                        partial = raw_line[:1024]
        except asyncio.CancelledError:
            pass
        finally:
            if partial.strip():
                self._stderr_buf.append(partial.strip()[:512])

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

    @staticmethod
    def _taskkill_tree(pid: int) -> None:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        with contextlib.suppress(Exception):
            subprocess.run(
                ["taskkill", "/PID", str(int(pid)), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                creationflags=flags,
            )

    async def close(self) -> None:
        self.initialized = False
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(McpError("MCP client closed"))
        self._pending.clear()
        tasks = [t for t in (self._reader, self._stderr) if t and not t.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=1.5)
        self._reader = None
        self._stderr = None
        proc = self._proc
        self._proc = None
        if proc is not None:
            if proc.stdin is not None:
                with contextlib.suppress(Exception):
                    proc.stdin.close()
            if proc.returncode is None:
                if os.name == "nt" and proc.pid:
                    # Kill the whole process tree on Windows so npx/cmd grandchildren never leak.
                    try:
                        proc.terminate()
                        await asyncio.wait_for(proc.wait(), timeout=1.5)
                    except (asyncio.TimeoutError, ProcessLookupError):
                        await asyncio.to_thread(self._taskkill_tree, proc.pid)
                        with contextlib.suppress(ProcessLookupError, asyncio.TimeoutError):
                            if proc.returncode is None:
                                proc.kill()
                            await asyncio.wait_for(proc.wait(), timeout=2.0)
                    else:
                        # Best-effort sweep for any detached child left behind by cmd/npx wrappers.
                        await asyncio.to_thread(self._taskkill_tree, proc.pid)
                else:
                    try:
                        proc.terminate()
                        await asyncio.wait_for(proc.wait(), timeout=3.0)
                    except (asyncio.TimeoutError, ProcessLookupError):
                        with contextlib.suppress(ProcessLookupError, asyncio.TimeoutError):
                            proc.kill()
                            await asyncio.wait_for(proc.wait(), timeout=2.0)


class McpHttpClient(_BaseClient):
    """JSON-RPC over HTTP POST (MCP streamable-HTTP style, request/response)."""

    def __init__(self, cfg: McpServerConfig) -> None:
        super().__init__(cfg)
        self._client: Any = None
        self._next_id = 0
        self._session_id: str | None = None
        self._inflight: set[asyncio.Task[Any]] = set()
        self._closed = False

    def is_alive(self) -> bool:
        return self.initialized and not self._closed

    async def _ensure_client(self) -> Any:
        if self._closed:
            raise McpError("MCP HTTP client is closed")
        if self._client is not None:
            return self._client
        from ccode.llm import make_client
        self._client = make_client(self.cfg.url, timeout=DEFAULT_TIMEOUT)
        return self._client

    def _build_headers(self, *, include_accept: bool = True) -> dict[str, str]:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if include_accept:
            headers["Accept"] = "application/json, text/event-stream"
        for k, v in (self.cfg.headers or {}).items():
            if str(k).strip() and str(v) != REDACTED_ENV_VALUE:
                headers[str(k).strip()] = str(v)
        has_auth = any(k.lower() == "authorization" for k in headers)
        if not has_auth and isinstance(self.cfg.auth, dict) and self.cfg.auth.get("type") == "github_oauth":
            try:
                from ccode.github_mcp import get_github_mcp_manager
                token = get_github_mcp_manager().get_access_token()
                if token:
                    headers["Authorization"] = f"Bearer {token}"
                    has_auth = True
            except Exception:
                pass
        if not has_auth:
            env_token = str(
                (self.cfg.env or {}).get("MCP_BEARER_TOKEN")
                or (self.cfg.env or {}).get("GITHUB_PERSONAL_ACCESS_TOKEN")
                or ""
            ).strip()
            if env_token and env_token != REDACTED_ENV_VALUE:
                headers["Authorization"] = f"Bearer {env_token}"
        if self._session_id:
            headers["mcp-session-id"] = self._session_id
        return headers

    @staticmethod
    def _parse_sse_jsonrpc(body: str, expected_id: int | None = None) -> dict[str, Any] | None:
        parsed_msgs: list[dict[str, Any]] = []
        buf: list[str] = []
        for raw_line in (body or "").splitlines():
            line = raw_line.strip()
            if line.startswith("data:"):
                buf.append(line[5:].strip())
            elif not line and buf:
                candidate = "\n".join(buf).strip()
                buf.clear()
                if candidate and candidate != "[DONE]":
                    with contextlib.suppress(json.JSONDecodeError):
                        obj = json.loads(candidate)
                        if isinstance(obj, dict):
                            parsed_msgs.append(obj)
        if buf:
            candidate = "\n".join(buf).strip()
            if candidate and candidate != "[DONE]":
                with contextlib.suppress(json.JSONDecodeError):
                    obj = json.loads(candidate)
                    if isinstance(obj, dict):
                        parsed_msgs.append(obj)
        if not parsed_msgs:
            return None
        if expected_id is not None:
            for item in reversed(parsed_msgs):
                if item.get("id") == expected_id:
                    return item
        for item in reversed(parsed_msgs):
            if "result" in item or "error" in item:
                return item
        return parsed_msgs[-1]

    async def _request(self, method: str, params: dict[str, Any] | None, timeout: float = DEFAULT_TIMEOUT) -> Any:
        client = await self._ensure_client()
        self._next_id += 1
        req_id = self._next_id
        payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        headers = self._build_headers(include_accept=True)
        task = asyncio.create_task(client.post(self.cfg.url, json=payload, headers=headers, timeout=timeout))
        self._inflight.add(task)
        try:
            response = await task
        except asyncio.CancelledError as e:
            raise McpError("HTTP request cancelled") from e
        except Exception as e:
            raise McpError(f"HTTP request failed: {e}") from e
        finally:
            self._inflight.discard(task)
        sid = response.headers.get("mcp-session-id")
        if sid:
            self._session_id = sid
        if response.status_code in {401, 403} and isinstance(self.cfg.auth, dict) and self.cfg.auth.get("type") == "github_oauth":
            raise McpError(
                f"GitHub OAuth 未授权或令牌已失效（HTTP {response.status_code}），请在插件页重新登录 GitHub。"
            )
        if response.status_code >= 400:
            raise McpError(f"HTTP {response.status_code}: {response.text[:200]}")
        try:
            msg = response.json()
        except ValueError:
            msg = self._parse_sse_jsonrpc(response.text, expected_id=req_id)
            if msg is None:
                raise McpError(f"non-JSON response: {response.text[:160]}")
        if not isinstance(msg, dict):
            raise McpError("malformed JSON-RPC response")
        if "error" in msg:
            err = msg["error"] or {}
            raise McpError(str(err.get("message") or "MCP error"))
        return msg.get("result")

    async def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        if self._closed:
            return
        client = await self._ensure_client()
        payload = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        task = asyncio.create_task(
            client.post(self.cfg.url, json=payload, headers=self._build_headers(include_accept=True))
        )
        self._inflight.add(task)
        try:
            await task
        except Exception:
            pass  # notifications are best-effort
        finally:
            self._inflight.discard(task)

    async def close(self) -> None:
        self._closed = True
        self.initialized = False
        inflight = list(self._inflight)
        for task in inflight:
            if not task.done():
                task.cancel()
        if inflight:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.gather(*inflight, return_exceptions=True), timeout=2.0)
        self._inflight.clear()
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

    async def close(self) -> None:
        self.initialized = False


def make_client(cfg: McpServerConfig) -> _BaseClient:
    if cfg.transport == "builtin":
        return McpBuiltinOfficeClient(cfg)
    return McpHttpClient(cfg) if cfg.transport == "http" else McpStdioClient(cfg)


# ─── Telemetry & Manager (client side) ─────────────────────────────────────

@dataclass
class PluginStats:
    """Per-server runtime telemetry & circuit-breaker state."""
    connected_at: float | None = None
    call_count: int = 0
    error_count: int = 0
    consecutive_errors: int = 0
    latencies_ms: collections.deque[float] = field(default_factory=lambda: collections.deque(maxlen=100))
    last_called_at: float | None = None
    last_error: str = ""
    circuit_open: bool = False
    circuit_opened_at: float | None = None

    def avg_latency_ms(self) -> float:
        if not self.latencies_ms:
            return 0.0
        return round(sum(self.latencies_ms) / len(self.latencies_ms), 2)

    def p95_latency_ms(self) -> float:
        if not self.latencies_ms:
            return 0.0
        ordered = sorted(self.latencies_ms)
        idx = min(len(ordered) - 1, max(0, int(round(0.95 * (len(ordered) - 1)))))
        return round(ordered[idx], 2)

    def record_success(self, latency_ms: float) -> None:
        self.call_count += 1
        self.consecutive_errors = 0
        self.latencies_ms.append(max(0.0, float(latency_ms)))
        self.last_called_at = time.time()

    def record_error(
        self,
        message: str,
        latency_ms: float | None = None,
        *,
        threshold: int = DEFAULT_CIRCUIT_THRESHOLD,
    ) -> None:
        self.call_count += 1
        self.error_count += 1
        self.consecutive_errors += 1
        if latency_ms is not None:
            self.latencies_ms.append(max(0.0, float(latency_ms)))
        self.last_called_at = time.time()
        self.last_error = str(message or "")[:500]
        if self.consecutive_errors >= max(1, int(threshold)):
            if not self.circuit_open:
                self.circuit_opened_at = time.time()
            self.circuit_open = True

    def reset_circuit(self) -> None:
        self.consecutive_errors = 0
        self.circuit_open = False
        self.circuit_opened_at = None


@dataclass
class McpServerStatus:
    name: str
    transport: str
    connected: bool = False
    tool_count: int = 0
    error: str = ""
    server_info: dict[str, Any] = field(default_factory=dict)
    alive: bool = False
    circuit_open: bool = False
    version: str = "1.0.0"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "transport": self.transport,
            "connected": self.connected,
            "tool_count": self.tool_count,
            "error": self.error,
            "server_info": self.server_info,
            "alive": self.alive,
            "circuit_open": self.circuit_open,
            "version": self.version,
        }


class McpManager:
    """Owns the configured MCP server connections and their merged tool list."""

    def __init__(
        self,
        configs: list[McpServerConfig] | None = None,
        *,
        circuit_threshold: int = DEFAULT_CIRCUIT_THRESHOLD,
    ) -> None:
        self._configs: dict[str, McpServerConfig] = {c.name: c for c in (configs or [])}
        self._clients: dict[str, _BaseClient] = {}
        self._tools: dict[str, tuple[str, str, dict[str, Any]]] = {}  # prefixed -> (server, tool, schema)
        self._lock = asyncio.Lock()
        self._statuses: dict[str, McpServerStatus] = {}
        self._stats: dict[str, PluginStats] = {c.name: PluginStats() for c in (configs or [])}
        self._selections: weakref.WeakSet[McpToolSelection] = weakref.WeakSet()
        self._circuit_threshold = max(1, int(circuit_threshold))

    def _ensure_stats(self, name: str) -> PluginStats:
        stats = self._stats.get(name)
        if stats is None:
            stats = PluginStats()
            self._stats[name] = stats
        return stats

    @staticmethod
    def _client_alive(client: Any) -> bool:
        if client is None:
            return False
        if hasattr(client, "is_alive"):
            try:
                return bool(client.is_alive())
            except Exception:
                return False
        return True

    def _revoke_selections(self, name: str) -> None:
        for selection in list(self._selections):
            selection._grants.pop(name, None)

    @staticmethod
    def _default_grants(cfg: McpServerConfig) -> list[str]:
        if not cfg.enabled:
            return []
        if cfg.permissions:
            return list(cfg.permissions)
        return ["read_only"]

    @staticmethod
    def _apply_safe_default_grants(cfg: McpServerConfig) -> None:
        """Default-grant read-only / builtin safe permissions if not already set."""
        if not cfg.enabled:
            cfg.granted_permissions = []
            return
        if cfg.granted_permissions:
            return
        if cfg.transport == "builtin":
            cfg.granted_permissions = list(cfg.permissions or ["read_only"])
        elif not cfg.permissions or set(cfg.permissions) == {"read_only"}:
            cfg.granted_permissions = ["read_only"]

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
        stats = self._ensure_stats(cfg.name)
        status = McpServerStatus(
            name=cfg.name,
            transport=cfg.transport,
            version=cfg.version or "1.0.0",
            circuit_open=stats.circuit_open,
        )
        self._statuses[cfg.name] = status
        if not cfg.enabled:
            cfg.granted_permissions = []
            stats.connected_at = None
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
            stats.last_error = status.error
            stats.connected_at = None
            if client is not None:
                await self._close_client(client)
            if isinstance(exc, asyncio.CancelledError):
                raise
            return status
        self._apply_safe_default_grants(cfg)
        self._clients[cfg.name] = client
        self._tools.update(staged)
        stats.connected_at = time.time()
        stats.last_error = ""
        stats.reset_circuit()
        status.connected = True
        status.alive = self._client_alive(client)
        status.circuit_open = False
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
        self._revoke_selections(name)
        client = self._clients.pop(name, None)
        for prefixed, (server, _tool, _schema) in list(self._tools.items()):
            if server == name:
                del self._tools[prefixed]
        if name in self._stats:
            self._stats[name].connected_at = None
        if client:
            await self._close_client(client)

    def configs(self) -> list[McpServerConfig]:
        return list(self._configs.values())

    def get_config(self, name: str) -> McpServerConfig | None:
        return self._configs.get(name)

    def _validate_server_cfg(self, cfg: McpServerConfig) -> None:
        if not cfg.name or not _SERVER_NAME_RE.fullmatch(cfg.name):
            raise ValueError(f"Invalid server name: '{cfg.name}'")
        if cfg.transport == "builtin":
            return
        if bool(cfg.command) == bool(cfg.url):
            raise ValueError("Provide either a stdio command or an HTTP URL, not both")
        if cfg.url:
            parsed = urlsplit(cfg.url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("Use an http(s) URL without embedded credentials")

    async def _commit_staged_server(
        self,
        new_cfg: McpServerConfig,
        *,
        fail_prefix: str = "插件更新失败，已保留原配置和连接：",
    ) -> McpServerStatus:
        """Stage a replacement server config, connect candidate first, and commit atomically."""
        updated = {**self._configs, new_cfg.name: new_cfg}
        if new_cfg.enabled:
            candidate = McpManager([new_cfg], circuit_threshold=self._circuit_threshold)
            status = await candidate._connect_one(new_cfg)
            if not status.connected:
                raise ValueError(fail_prefix + status.error)
            try:
                if any(self._tools[key][0] != new_cfg.name for key in candidate._tools if key in self._tools):
                    raise ValueError("Duplicate MCP tool name")
                save_mcp_config(list(updated.values()))
            except Exception:
                await candidate.close_all()
                raise
            self._revoke_selections(new_cfg.name)
            old = self._clients.get(new_cfg.name)
            self._tools = {key: value for key, value in self._tools.items() if value[0] != new_cfg.name}
            self._tools.update(candidate._tools)
            self._clients.update(candidate._clients)
            self._configs = updated
            self._statuses[new_cfg.name] = status
            stats = self._ensure_stats(new_cfg.name)
            stats.connected_at = time.time()
            stats.last_error = ""
            stats.reset_circuit()
            if old:
                await self._close_client(old)
            return status

        save_mcp_config(list(updated.values()))
        self._configs = updated
        return await self._connect_one(new_cfg)

    async def add_server(
        self,
        cfg: McpServerConfig,
        *,
        grant_permissions: bool = True,
    ) -> McpServerStatus:
        async with self._lock:
            # Names must not collide after tool-name normalization.
            for name in self._configs:
                if name != cfg.name and _sanitize(name) == _sanitize(cfg.name):
                    raise ValueError(f"Server name conflicts with '{name}'")
            existing = self._configs.get(cfg.name)
            next_data = cfg.to_dict()
            if existing is not None:
                next_data["version_history"] = _append_history(
                    existing.version_history,
                    _make_history_snapshot(existing),
                )
            if not cfg.enabled:
                next_data["granted_permissions"] = []
            elif grant_permissions and not next_data["granted_permissions"]:
                next_data["granted_permissions"] = self._default_grants(cfg)
            prepared = McpServerConfig.from_dict(next_data)
            if prepared.enabled and existing is not None:
                return await self._commit_staged_server(
                    prepared,
                    fail_prefix="插件更新失败，已保留原配置和连接：",
                )
            updated = {**self._configs, prepared.name: prepared}
            save_mcp_config(list(updated.values()))
            self._configs = updated
            return await self._connect_one(prepared)

    async def upgrade_server(
        self,
        name: str,
        *,
        version: str | None = None,
        pinned_version: str | None = None,
        command: str | None = None,
        args: list[str] | None = None,
        url: str | None = None,
        env: dict[str, str] | None = None,
        permissions: list[str] | None = None,
        dependencies: dict[str, Any] | None = None,
    ) -> McpServerStatus:
        """Snapshot current config to version_history, verify replacement, and rollback on failure."""
        async with self._lock:
            if name not in self._configs:
                raise KeyError(name)
            old = self._configs[name]
            next_data = old.to_dict()
            if version is not None:
                clean_ver = str(version).strip()
                if not clean_ver:
                    raise ValueError("version must not be empty")
                next_data["version"] = clean_ver
            if pinned_version is not None:
                next_data["pinned_version"] = str(pinned_version).strip()
            if command is not None:
                next_data["command"] = str(command)
                if command and url is None:
                    next_data["url"] = ""
            if args is not None:
                next_data["args"] = [str(a) for a in args]
            if url is not None:
                next_data["url"] = str(url)
                if url and command is None:
                    next_data["command"] = ""
                    next_data["args"] = []
            if env is not None:
                merged_env = dict(old.env)
                for k, v in env.items():
                    if str(v) == REDACTED_ENV_VALUE and k in old.env:
                        continue
                    merged_env[str(k)] = str(v)
                next_data["env"] = merged_env
            if permissions is not None:
                norm_perms = normalize_permissions(permissions, strict=True)
                next_data["permissions"] = norm_perms
                if old.enabled:
                    next_data["granted_permissions"] = list(norm_perms or ["read_only"])
            if dependencies is not None:
                next_data["dependencies"] = normalize_dependencies(dependencies)
            next_data["version_history"] = _append_history(
                old.version_history,
                _make_history_snapshot(old),
            )
            candidate_cfg = McpServerConfig.from_dict(next_data)
            self._validate_server_cfg(candidate_cfg)
            return await self._commit_staged_server(
                candidate_cfg,
                fail_prefix="插件升级失败，已自动回滚并保留原配置：",
            )

    async def rollback_server(
        self,
        name: str,
        target_version: str | None = None,
    ) -> McpServerStatus:
        """Restore a previous (or named) config snapshot from version_history."""
        async with self._lock:
            if name not in self._configs:
                raise KeyError(name)
            current = self._configs[name]
            history = list(current.version_history or [])
            if not history:
                raise ValueError(f"Plugin '{name}' has no version history to roll back to")
            if target_version:
                target_clean = str(target_version).strip()
                match_idx = None
                for idx in range(len(history) - 1, -1, -1):
                    if str(history[idx].get("version") or "") == target_clean:
                        match_idx = idx
                        break
                if match_idx is None:
                    raise ValueError(f"Version '{target_clean}' not found in history for '{name}'")
                snap = sanitize_history_entry(history[match_idx])
                remaining_history = history[:match_idx]
            else:
                snap = sanitize_history_entry(history[-1])
                remaining_history = history[:-1]

            # Reconstruct env cleanly: restore non-secret env from snapshot and
            # preserve matching secret values still present in current local env.
            restored_env: dict[str, str] = dict(snap.get("env") or {})
            for key in snap.get("env_keys") or []:
                if key not in restored_env and key in current.env:
                    restored_env[key] = current.env[key]

            restored_perms = list(snap.get("permissions") or [])
            restored_cfg = McpServerConfig(
                name=current.name,
                command=snap["command"],
                args=list(snap["args"]),
                env=restored_env,
                url=snap["url"],
                enabled=current.enabled,
                version=snap["version"],
                pinned_version=current.pinned_version,
                permissions=restored_perms,
                dependencies=dict(snap.get("dependencies") or {}),
                version_history=remaining_history,
                granted_permissions=(
                    list(restored_perms or ["read_only"]) if current.enabled else []
                ),
            )
            self._validate_server_cfg(restored_cfg)
            return await self._commit_staged_server(
                restored_cfg,
                fail_prefix="插件回滚失败，已保留当前配置：",
            )

    async def set_enabled(self, name: str, enabled: bool) -> McpServerStatus:
        async with self._lock:
            if name not in self._configs:
                raise KeyError(name)
            cur = self._configs[name]
            next_data = {**cur.to_dict(), "enabled": bool(enabled)}
            if enabled:
                next_data["granted_permissions"] = list(cur.permissions or ["read_only"])
            else:
                next_data["granted_permissions"] = []
                self._revoke_selections(name)
            cfg = McpServerConfig.from_dict(next_data)
            updated = {**self._configs, name: cfg}
            save_mcp_config(list(updated.values()))
            self._configs = updated
            return await self._connect_one(cfg)

    async def set_permissions(
        self,
        name: str,
        *,
        permissions: list[str] | None = None,
        granted_permissions: list[str] | None = None,
        revoke: list[str] | None = None,
    ) -> McpServerConfig:
        """Update declared and/or granted permissions for a plugin and persist."""
        async with self._lock:
            if name not in self._configs:
                raise KeyError(name)
            cur = self._configs[name]
            next_perms = (
                normalize_permissions(permissions, strict=True)
                if permissions is not None
                else list(cur.permissions)
            )
            if granted_permissions is not None:
                norm_granted = normalize_permissions(granted_permissions, strict=True)
                allowed_pool = set(next_perms) | {"read_only"}
                next_granted = [p for p in norm_granted if p in allowed_pool]
            else:
                next_granted = list(cur.granted_permissions)
                if permissions is not None:
                    allowed_pool = set(next_perms) | {"read_only"}
                    next_granted = [p for p in next_granted if p in allowed_pool]
            if revoke:
                revoke_set = set(normalize_permissions(revoke, strict=True))
                next_granted = [p for p in next_granted if p not in revoke_set]
            if not cur.enabled:
                next_granted = []
            updated_cfg = McpServerConfig.from_dict({
                **cur.to_dict(),
                "permissions": next_perms,
                "granted_permissions": next_granted,
            })
            self._configs = {**self._configs, name: updated_cfg}
            save_mcp_config(list(self._configs.values()))
            return updated_cfg

    async def reconnect(self, name: str) -> McpServerStatus:
        async with self._lock:
            if name not in self._configs:
                raise KeyError(name)
            self._ensure_stats(name).reset_circuit()
            return await self._connect_one(self._configs[name])

    async def remove_server(self, name: str) -> bool:
        async with self._lock:
            if name not in self._configs:
                return False
            self._configs[name].granted_permissions = []
            self._revoke_selections(name)
            updated = {key: cfg for key, cfg in self._configs.items() if key != name}
            save_mcp_config(list(updated.values()))
            await self._disconnect(name)
            self._configs = updated
            self._statuses.pop(name, None)
            self._stats.pop(name, None)
            return True

    async def close_all(self) -> None:
        async with self._lock:
            for name in list(self._clients):
                await self._disconnect(name)
            self._statuses.clear()

    def export_config(
        self,
        *,
        redact_secrets: bool = True,
        include_builtins: bool = False,
    ) -> dict[str, Any]:
        """Export configured MCP servers with optional secret env redaction."""
        servers: list[dict[str, Any]] = []
        for cfg in self._configs.values():
            if not include_builtins and cfg.transport == "builtin":
                continue
            servers.append(cfg.to_dict(redact_secrets=redact_secrets))
        return {
            "schema_version": 2,
            "exported_at": time.time(),
            "redacted": bool(redact_secrets),
            "count": len(servers),
            "servers": servers,
        }

    async def import_config(
        self,
        payload: dict[str, Any] | list[dict[str, Any]],
        *,
        merge: bool = True,
        connect: bool = True,
    ) -> dict[str, Any]:
        """Validate and import an MCP server bundle (merge or replace non-builtin configs)."""
        entries = payload.get("servers") if isinstance(payload, dict) else payload
        if not isinstance(entries, list):
            raise ValueError("Import payload must contain a 'servers' list")
        if len(entries) > 100:
            raise ValueError("Import at most 100 MCP servers at a time")

        validated: list[McpServerConfig] = []
        skipped: list[str] = []
        seen_names: set[str] = set()
        seen_sanitized: dict[str, str] = {}

        for idx, raw in enumerate(entries):
            if not isinstance(raw, dict):
                raise ValueError(f"Server entry #{idx + 1} must be an object")
            if "permissions" in raw and raw["permissions"] is not None:
                normalize_permissions(raw["permissions"], strict=True)
            cfg = McpServerConfig.from_dict(raw)
            if not cfg.name or not _SERVER_NAME_RE.fullmatch(cfg.name):
                raise ValueError(f"Server entry #{idx + 1} has an invalid name: '{cfg.name}'")
            if cfg.transport == "builtin":
                skipped.append(cfg.name)
                continue
            if cfg.name in seen_names:
                raise ValueError(f"Duplicate server name in import: '{cfg.name}'")
            san = _sanitize(cfg.name)
            if san in seen_sanitized and seen_sanitized[san] != cfg.name:
                raise ValueError(f"Server name '{cfg.name}' conflicts with '{seen_sanitized[san]}'")
            self._validate_server_cfg(cfg)
            seen_names.add(cfg.name)
            seen_sanitized[san] = cfg.name
            validated.append(cfg)

        async with self._lock:
            if merge:
                for cfg in validated:
                    for existing_name in self._configs:
                        if existing_name != cfg.name and _sanitize(existing_name) == _sanitize(cfg.name):
                            raise ValueError(f"Server name '{cfg.name}' conflicts with existing '{existing_name}'")

            next_configs: dict[str, McpServerConfig] = {}
            removed_names: list[str] = []
            if merge:
                next_configs = dict(self._configs)
            else:
                for existing_name, existing_cfg in self._configs.items():
                    if existing_cfg.transport == "builtin":
                        next_configs[existing_name] = existing_cfg
                    elif existing_name not in seen_names:
                        removed_names.append(existing_name)

            added: list[str] = []
            updated_names: list[str] = []
            for cfg in validated:
                existing = self._configs.get(cfg.name)
                merged_env: dict[str, str] = {}
                for k, v in cfg.env.items():
                    if v == REDACTED_ENV_VALUE:
                        if existing is not None and k in existing.env:
                            merged_env[k] = existing.env[k]
                        continue
                    merged_env[k] = v
                next_data = cfg.to_dict()
                next_data["env"] = merged_env
                if existing is not None:
                    next_data["version_history"] = _append_history(
                        existing.version_history,
                        _make_history_snapshot(existing),
                    )
                    updated_names.append(cfg.name)
                else:
                    added.append(cfg.name)
                if cfg.enabled and not next_data["granted_permissions"]:
                    next_data["granted_permissions"] = self._default_grants(cfg)
                elif not cfg.enabled:
                    next_data["granted_permissions"] = []
                next_configs[cfg.name] = McpServerConfig.from_dict(next_data)

            save_mcp_config(list(next_configs.values()))
            for rname in removed_names:
                await self._disconnect(rname)
                self._statuses.pop(rname, None)
                self._stats.pop(rname, None)
            self._configs = next_configs

            statuses: list[dict[str, Any]] = []
            errors: dict[str, str] = {}
            if connect:
                for cfg in validated:
                    st = await self._connect_one(self._configs[cfg.name])
                    statuses.append(st.to_dict())
                    if st.error and st.error != "disabled":
                        errors[cfg.name] = st.error
            return {
                "added": added,
                "updated": updated_names,
                "removed": removed_names,
                "skipped": skipped,
                "errors": errors,
                "statuses": statuses,
            }

    # ---- permissions & telemetry ----

    def check_permission(
        self,
        server_name: str,
        tool_name: str = "",
        *,
        sandbox_mode: str | None = None,
    ) -> None:
        """Enforce enabled/connected/circuit/sandbox/permission grants; raises McpError on denial."""
        cfg = self._configs.get(server_name)
        if cfg is None or not cfg.enabled:
            raise McpError(f"Plugin '{server_name}' is disabled or not configured")

        stats = self._ensure_stats(server_name)
        if stats.circuit_open:
            raise McpError(
                f"Plugin '{server_name}' is isolated by circuit breaker after "
                f"{stats.consecutive_errors} consecutive failures; reconnect it to reset"
            )

        client = self._clients.get(server_name)
        if client is None or not self._client_alive(client):
            raise McpError(f"Plugin '{server_name}' is not connected or its process exited")

        mode = str(sandbox_mode or "").strip().lower()
        if mode in _SANDBOX_BLOCKED_PERMISSIONS:
            declared = set(cfg.permissions or [])
            blocked = sorted(declared & _SANDBOX_BLOCKED_PERMISSIONS[mode])
            if blocked:
                raise McpError(
                    f"Plugin '{server_name}' blocked in sandbox mode '{mode}': "
                    f"disallowed permissions {', '.join(blocked)}"
                )

        required = set(cfg.permissions or []) - {"read_only"}
        if required:
            granted = set(cfg.granted_permissions or [])
            missing = sorted(required - granted)
            if missing:
                raise McpError(
                    f"Plugin '{server_name}' lacks granted permissions: {', '.join(missing)}"
                )

    def server_stats(self, name: str) -> dict[str, Any]:
        """Return detailed runtime stats, PID, memory, latency P95, circuit state, and stderr tail."""
        if name not in self._configs:
            raise KeyError(name)
        cfg = self._configs[name]
        stats = self._ensure_stats(name)
        client = self._clients.get(name)
        alive = self._client_alive(client) if client is not None else False
        pid = getattr(client, "pid", None) if client is not None else None
        stderr_tail = client.stderr_tail(32) if (client is not None and hasattr(client, "stderr_tail")) else []
        tool_count = sum(1 for s, _t, _x in self._tools.values() if s == name) if alive else 0
        uptime_s = round(max(0.0, time.time() - stats.connected_at), 2) if (alive and stats.connected_at) else 0.0
        return {
            "name": name,
            "transport": cfg.transport,
            "version": cfg.version or "1.0.0",
            "enabled": cfg.enabled,
            "connected": alive,
            "alive": alive,
            "pid": pid,
            "memory_bytes": _process_memory_bytes(pid) if alive else None,
            "uptime_s": uptime_s,
            "connected_at": stats.connected_at,
            "call_count": stats.call_count,
            "error_count": stats.error_count,
            "consecutive_errors": stats.consecutive_errors,
            "avg_latency_ms": stats.avg_latency_ms(),
            "p95_latency_ms": stats.p95_latency_ms(),
            "last_called_at": stats.last_called_at,
            "last_error": stats.last_error,
            "circuit_open": stats.circuit_open,
            "circuit_opened_at": stats.circuit_opened_at,
            "stderr_tail": stderr_tail,
            "tool_count": tool_count,
        }

    def select(self, names: list[str] | None = None) -> "McpToolSelection":
        selected = set(names) if names is not None else {cfg.name for cfg in self._configs.values() if cfg.enabled}
        for name in selected:
            cfg = self._configs.get(name)
            if cfg is None or not cfg.enabled:
                raise ValueError(f"Plugin '{name}' is missing or disabled")
            if names is not None and (name not in self._clients or not self._client_alive(self._clients.get(name))):
                raise ValueError(f"Plugin '{name}' is not connected; reconnect it first")
        selection = McpToolSelection(self, frozenset(selected))
        self._selections.add(selection)
        return selection

    # ---- tool surface ----

    def has_tool(self, prefixed_name: str) -> bool:
        entry = self._tools.get(prefixed_name)
        if not entry:
            return False
        server_name = entry[0]
        client = self._clients.get(server_name)
        return self._client_alive(client)

    def tool_descriptions(self) -> list[dict[str, Any]]:
        """Merged tool descriptions for the agent prompt / tool panel."""
        out: list[dict[str, Any]] = []
        for prefixed, (server, tool_name, tool) in self._tools.items():
            client = self._clients.get(server)
            stats = self._stats.get(server)
            if not self._client_alive(client):
                continue
            if stats and stats.circuit_open:
                continue
            out.append({
                "tool": prefixed,
                "server": server,
                "description": f"[MCP] {tool.get('description') or tool_name}",
                "args": tool.get("inputSchema") or {},
            })
        return out

    def status(self) -> list[McpServerStatus]:
        out: list[McpServerStatus] = []
        for cfg in self._configs.values():
            client = self._clients.get(cfg.name)
            stats = self._ensure_stats(cfg.name)
            if client is not None:
                alive = self._client_alive(client)
                if alive:
                    out.append(McpServerStatus(
                        name=cfg.name,
                        transport=cfg.transport,
                        connected=True,
                        alive=True,
                        circuit_open=stats.circuit_open,
                        version=cfg.version or "1.0.0",
                        tool_count=sum(1 for s, _t, _x in self._tools.values() if s == cfg.name),
                        error=stats.last_error if stats.circuit_open else "",
                        server_info=client.server_info,
                    ))
                else:
                    rc = getattr(getattr(client, "_proc", None), "returncode", None)
                    tail = client.stderr_tail(3) if hasattr(client, "stderr_tail") else []
                    reason = f"Process exited unexpectedly (code={rc})" if rc is not None else "Connection lost"
                    if tail:
                        reason = f"{reason}: {tail[-1]}"
                    stats.last_error = reason
                    out.append(McpServerStatus(
                        name=cfg.name,
                        transport=cfg.transport,
                        connected=False,
                        alive=False,
                        circuit_open=stats.circuit_open,
                        version=cfg.version or "1.0.0",
                        tool_count=0,
                        error=reason,
                        server_info=client.server_info,
                    ))
            else:
                prev = self._statuses.get(cfg.name)
                err = prev.error if prev else ("disabled" if not cfg.enabled else "")
                out.append(McpServerStatus(
                    name=cfg.name,
                    transport=cfg.transport,
                    connected=False,
                    alive=False,
                    circuit_open=stats.circuit_open,
                    version=cfg.version or "1.0.0",
                    tool_count=0,
                    error=err,
                    server_info=prev.server_info if prev else {},
                ))
        return out

    async def call_tool(
        self,
        prefixed_name: str,
        arguments: dict[str, Any],
        *,
        sandbox_mode: str | None = None,
    ) -> dict[str, Any]:
        """Call an MCP tool with permission enforcement, stats, and circuit-breaker isolation."""
        entry = self._tools.get(prefixed_name)
        if not entry:
            return {"ok": False, "output": f"unknown MCP tool: {prefixed_name}", "metadata": {}}
        server_name, tool_name, _schema = entry
        try:
            self.check_permission(server_name, tool_name, sandbox_mode=sandbox_mode)
        except McpError as exc:
            return {
                "ok": False,
                "output": str(exc),
                "metadata": {"mcp_server": server_name, "mcp_tool": tool_name, "blocked": True},
            }

        client = self._clients.get(server_name)
        if not client:
            return {"ok": False, "output": f"MCP server '{server_name}' is not connected", "metadata": {}}

        stats = self._ensure_stats(server_name)
        started = time.monotonic()
        try:
            result = await client.call_tool(tool_name, arguments or {})
        except Exception as e:
            elapsed_ms = (time.monotonic() - started) * 1000.0
            detail = str(e) or type(e).__name__
            if not self._client_alive(client) and hasattr(client, "stderr_tail"):
                tail = client.stderr_tail(2)
                if tail:
                    detail = f"{detail} (stderr: {tail[-1]})"
            stats.record_error(detail, elapsed_ms, threshold=self._circuit_threshold)
            return {
                "ok": False,
                "output": f"MCP call failed: {detail}",
                "metadata": {
                    "mcp_server": server_name,
                    "mcp_tool": tool_name,
                    "circuit_open": stats.circuit_open,
                },
            }
        elapsed_ms = (time.monotonic() - started) * 1000.0
        if self._clients.get(server_name) is not client:
            return {"ok": False, "output": "Plugin connection was revoked", "metadata": {}}
        normalized = _normalize_call_result(result, server_name, tool_name)
        if normalized.get("ok"):
            stats.record_success(elapsed_ms)
        else:
            stats.record_error(
                str(normalized.get("output") or "MCP tool error"),
                elapsed_ms,
                threshold=self._circuit_threshold,
            )
            normalized["metadata"]["circuit_open"] = stats.circuit_open
        return normalized


class McpToolSelection:
    """Per-run allowlist enforced for both tool discovery and execution."""

    def __init__(self, manager: McpManager, names: frozenset[str]) -> None:
        self.manager = manager
        self.names = names
        # A server name can be reused after disable, upgrade, or reconnect.
        self._grants = {name: manager._clients.get(name) for name in names}

    def _granted(self, server: str) -> bool:
        current = self.manager._clients.get(server)
        if current is None or current is not self._grants.get(server):
            return False
        cfg = self.manager._configs.get(server)
        if cfg is None or not cfg.enabled:
            return False
        if not self.manager._client_alive(current):
            return False
        stats = self.manager._stats.get(server)
        if stats and stats.circuit_open:
            return False
        return True

    def has_tool(self, name: str) -> bool:
        entry = self.manager._tools.get(name)
        return bool(entry and self._granted(entry[0]))

    def known_elsewhere(self, name: str) -> bool:
        """True when the tool exists on a connected plugin that was not selected."""
        entry = self.manager._tools.get(name)
        return bool(entry and not self._granted(entry[0]))

    def tool_descriptions(self) -> list[dict[str, Any]]:
        return [tool for tool in self.manager.tool_descriptions() if self._granted(tool["server"])]

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        sandbox_mode: str | None = None,
    ) -> dict[str, Any]:
        if not self.has_tool(name):
            return {"ok": False, "output": "Plugin is not selected or unavailable", "metadata": {}}
        return await self.manager.call_tool(name, arguments, sandbox_mode=sandbox_mode)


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
