"""v2.5 Plugin & Skills Architecture tests (Issue #22).

Covers:
1. Rich McpServerConfig backward compatibility, version history (secret-free),
   staged upgrade + automatic rollback on broken candidate, manual rollback.
2. Dependency preflight checks (missing binary, missing env, valid binary, builtin, HTTP).
3. Permission declarations, sandbox mode blocking (chat_only / read_only),
   explicit revocation, and immediate revocation on disable/remove.
4. Config export (with secret redaction) & import round-trip.
5. Runtime telemetry (calls, errors, avg/P95 latency, PID, memory, stderr ring buffer,
   real stdio crash liveness detection, clean subprocess teardown, circuit breaker).
6. Proof of Item 4: single crashing plugin does NOT crash chat or affect other plugins;
   disabling office-suite removes office_* tools from ToolRegistry and revokes permissions.
7. Skills versioning, enable/disable overrides, bulk export, and FastAPI endpoints.
"""

from __future__ import annotations

import asyncio
import json
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ccode import mcp as mcp_mod
from ccode import web as webmod
from ccode.api_models import ChatRequest
from ccode.chat_agent import run_chat_turn
from ccode.mcp import (
    MAX_VERSION_HISTORY,
    REDACTED_ENV_VALUE,
    McpError,
    McpManager,
    McpServerConfig,
    McpStdioClient,
    load_mcp_config,
    preflight_server,
    save_mcp_config,
)
from ccode.playbooks import (
    export_all_skills,
    import_skills,
    list_skills,
    set_skill_enabled,
    update_skill,
)
from ccode.scope import Scope
from ccode.tools import Action, ToolRegistry


# ─── Test Helpers ──────────────────────────────────────────────────────────

class ControlledFakeClient:
    """In-memory fake MCP client supporting errors, crashes, and latencies."""

    def __init__(
        self,
        cfg: McpServerConfig,
        *,
        tools: list[dict[str, Any]] | None = None,
        fail_connect: bool = False,
        fail_calls: bool = False,
        call_exception: Exception | None = None,
        server_version: str | None = None,
    ) -> None:
        self.cfg = cfg
        self.initialized = False
        self.server_info = {"name": cfg.name, "version": server_version or cfg.version or "1.0.0"}
        self.tools = tools if tools is not None else [
            {"name": "echo", "description": "Echo tool", "inputSchema": {"type": "object"}},
        ]
        self.fail_connect = fail_connect
        self.fail_calls = fail_calls
        self.call_exception = call_exception
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False
        self._alive = True
        self._stderr: list[str] = []

    @property
    def pid(self) -> int | None:
        return None

    def is_alive(self) -> bool:
        return self.initialized and self._alive and not self.closed

    def stderr_tail(self, limit: int = 20) -> list[str]:
        return self._stderr[-limit:]

    async def initialize(self) -> None:
        if self.fail_connect:
            raise McpError(f"handshake failed for {self.cfg.name}")
        self.initialized = True

    async def list_tools(self) -> list[dict[str, Any]]:
        if self.fail_connect:
            raise McpError("list_tools failed")
        return self.tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((name, arguments))
        if self.call_exception is not None:
            raise self.call_exception
        if self.fail_calls:
            return {"content": [{"type": "text", "text": "simulated plugin error"}], "isError": True}
        return {
            "content": [{"type": "text", "text": f"{self.cfg.name}:{name}:{self.cfg.version}"}],
            "isError": False,
        }

    async def close(self) -> None:
        self.closed = True
        self._alive = False
        self.initialized = False


def _write_mini_stdio_mcp_script(tmp_path: Path) -> Path:
    """Write a tiny real JSON-RPC stdio MCP server script for liveness/stderr/cleanup tests."""
    script = tmp_path / "mini_mcp_server.py"
    script.write_text(
        textwrap.dedent(
            """\
            import json
            import sys

            for i in range(70):
                sys.stderr.write(f"boot-log-line-{i}\\n")
            sys.stderr.flush()

            for raw in sys.stdin:
                line = raw.strip()
                if not line:
                    continue
                msg = json.loads(line)
                mid = msg.get("id")
                method = msg.get("method")
                if method == "initialize":
                    resp = {
                        "jsonrpc": "2.0",
                        "id": mid,
                        "result": {
                            "protocolVersion": "2025-03-26",
                            "capabilities": {"tools": {}},
                            "serverInfo": {"name": "mini-stdio", "version": "2.3.4"},
                        },
                    }
                    sys.stdout.write(json.dumps(resp) + "\\n")
                    sys.stdout.flush()
                elif method == "tools/list":
                    resp = {
                        "jsonrpc": "2.0",
                        "id": mid,
                        "result": {
                            "tools": [
                                {"name": "ping", "description": "Say pong", "inputSchema": {"type": "object"}},
                                {"name": "crash_now", "description": "Exit abruptly", "inputSchema": {"type": "object"}},
                            ]
                        },
                    }
                    sys.stdout.write(json.dumps(resp) + "\\n")
                    sys.stdout.flush()
                elif method == "tools/call":
                    params = msg.get("params") or {}
                    tname = params.get("name")
                    if tname == "crash_now":
                        sys.stderr.write("FATAL: intentional plugin crash\\n")
                        sys.stderr.flush()
                        sys.exit(42)
                    resp = {
                        "jsonrpc": "2.0",
                        "id": mid,
                        "result": {"content": [{"type": "text", "text": "pong-ok"}], "isError": False},
                    }
                    sys.stdout.write(json.dumps(resp) + "\\n")
                    sys.stdout.flush()
            """
        ),
        encoding="utf-8",
    )
    return script


# ─── 1. Version Management, Upgrade, Automatic & Manual Rollback ───────────

def test_version_upgrade_auto_rollback_and_manual_rollback(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CYBERFOX_MCP", str(tmp_path / "mcp.json"))

    def factory(cfg: McpServerConfig) -> ControlledFakeClient:
        return ControlledFakeClient(cfg, fail_connect=(cfg.command == "broken_bin"))

    monkeypatch.setattr(mcp_mod, "make_client", factory)
    manager = McpManager([])

    # Add v1.0.0 with both secret and non-secret env vars
    cfg_v1 = McpServerConfig(
        name="demo",
        command="good_v1",
        args=["--mode", "v1"],
        env={"API_KEY": "sk-top-secret-999", "APP_ENV": "prod"},
        version="1.0.0",
        permissions=["network"],
    )
    st1 = asyncio.run(manager.add_server(cfg_v1))
    assert st1.connected is True
    assert manager.get_config("demo").version == "1.0.0"

    # Upgrade to v2.0.0
    st2 = asyncio.run(
        manager.upgrade_server(
            "demo",
            version="2.0.0",
            command="good_v2",
            args=["--mode", "v2"],
            permissions=["network", "filesystem"],
        )
    )
    assert st2.connected is True
    cur = manager.get_config("demo")
    assert cur.version == "2.0.0"
    assert cur.command == "good_v2"
    assert len(cur.version_history) == 1
    snap = cur.version_history[0]
    assert snap["version"] == "1.0.0"
    assert snap["command"] == "good_v1"
    assert "API_KEY" in snap["env_keys"]
    # Secrets MUST NEVER be serialized into version_history
    assert "sk-top-secret-999" not in json.dumps(cur.version_history)

    # Failed upgrade to v3.0.0 automatically rolls back and preserves v2.0.0 live connection
    with pytest.raises(ValueError, match="自动回滚"):
        asyncio.run(manager.upgrade_server("demo", version="3.0.0", command="broken_bin"))
    after_fail = manager.get_config("demo")
    assert after_fail.version == "2.0.0"
    assert after_fail.command == "good_v2"
    assert len(after_fail.version_history) == 1
    assert load_mcp_config()[0].version == "2.0.0"

    # Upgrade cleanly to v2.1.0, then roll back specifically to v1.0.0
    asyncio.run(manager.upgrade_server("demo", version="2.1.0", command="good_v21"))
    assert len(manager.get_config("demo").version_history) == 2

    rb_status = asyncio.run(manager.rollback_server("demo", target_version="1.0.0"))
    assert rb_status.connected is True
    restored = manager.get_config("demo")
    assert restored.version == "1.0.0"
    assert restored.command == "good_v1"
    assert restored.args == ["--mode", "v1"]
    assert restored.env["APP_ENV"] == "prod"
    # Local secret was preserved across rollback without ever sitting in version_history!
    assert restored.env["API_KEY"] == "sk-top-secret-999"
    assert restored.version_history == []

    # Bounded version history: max MAX_VERSION_HISTORY (10)
    for idx in range(MAX_VERSION_HISTORY + 4):
        asyncio.run(manager.upgrade_server("demo", version=f"1.0.{idx + 1}", command=f"good_{idx}"))
    assert len(manager.get_config("demo").version_history) == MAX_VERSION_HISTORY


# ─── 2. Dependency Preflight ───────────────────────────────────────────────

def test_preflight_checks_binaries_env_builtin_and_http(monkeypatch) -> None:
    # Missing binary & missing env var
    bad_cfg = McpServerConfig(
        name="bad_stdio",
        command="__definitely_missing_binary_v25__",
        dependencies={
            "binaries": ["__another_missing_bin_v25__"],
            "runtimes": ["__missing_runtime_v25__"],
            "env_vars": ["CCODE_TEST_MISSING_ENV_V25"],
        },
        permissions=["shell"],
    )
    monkeypatch.delenv("CCODE_TEST_MISSING_ENV_V25", raising=False)
    res_bad = asyncio.run(preflight_server(bad_cfg))
    assert res_bad["ok"] is False
    assert "__definitely_missing_binary_v25__" in res_bad["missing"]
    assert "__another_missing_bin_v25__" in res_bad["missing"]
    assert "__missing_runtime_v25__" in res_bad["missing"]
    assert "env:CCODE_TEST_MISSING_ENV_V25" in res_bad["missing"]
    assert any("elevated permissions" in w for w in res_bad["warnings"])

    # Valid binary (sys.executable) + present env var
    good_cfg = McpServerConfig(
        name="good_stdio",
        command=sys.executable,
        env={"CCODE_TEST_PRESENT_ENV": "yes"},
        dependencies={"env_vars": ["CCODE_TEST_PRESENT_ENV"]},
        permissions=["read_only"],
    )
    res_good = asyncio.run(preflight_server(good_cfg))
    assert res_good["ok"] is True
    assert res_good["missing"] == []
    assert all(c["ok"] for c in res_good["checks"])

    # Builtin ready
    builtin_cfg = McpServerConfig(name="office-suite", url="builtin://office-suite")
    res_builtin = asyncio.run(preflight_server(builtin_cfg))
    assert res_builtin["ok"] is True
    assert res_builtin["transport"] == "builtin"

    # Invalid HTTP URL
    bad_http = McpServerConfig(name="bad_http", url="ftp://invalid.local/mcp")
    res_http = asyncio.run(preflight_server(bad_http, check_http=False))
    assert res_http["ok"] is False
    assert res_http["missing"]


# ─── 3. Permissions, Sandbox Mode Enforcement & Immediate Revocation ───────

def test_permissions_sandbox_blocking_and_revocation(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CYBERFOX_MCP", str(tmp_path / "mcp.json"))
    clients: dict[str, ControlledFakeClient] = {}

    def factory(cfg: McpServerConfig) -> ControlledFakeClient:
        c = ControlledFakeClient(cfg)
        clients[cfg.name] = c
        return c

    monkeypatch.setattr(mcp_mod, "make_client", factory)
    manager = McpManager([])

    cfg = McpServerConfig(
        name="ops",
        command="ops-mcp",
        permissions=["filesystem", "shell", "mutating"],
    )
    asyncio.run(manager.add_server(cfg))
    assert set(manager.get_config("ops").granted_permissions) == {"filesystem", "shell", "mutating"}

    # Allowed in workspace mode
    manager.check_permission("ops", "echo", sandbox_mode="workspace")
    ok_res = asyncio.run(manager.call_tool("mcp__ops__echo", {}, sandbox_mode="workspace"))
    assert ok_res["ok"] is True

    # Blocked in chat_only mode (filesystem, shell, mutating)
    with pytest.raises(McpError, match="sandbox mode 'chat_only'"):
        manager.check_permission("ops", "echo", sandbox_mode="chat_only")
    chat_only_res = asyncio.run(manager.call_tool("mcp__ops__echo", {}, sandbox_mode="chat_only"))
    assert chat_only_res["ok"] is False
    assert chat_only_res["metadata"].get("blocked") is True

    # Blocked in read_only mode (mutating, shell)
    with pytest.raises(McpError, match="sandbox mode 'read_only'"):
        manager.check_permission("ops", "echo", sandbox_mode="read_only")

    # Revoking a single permission blocks execution cleanly
    asyncio.run(manager.set_permissions("ops", revoke=["shell"]))
    with pytest.raises(McpError, match="lacks granted permissions: shell"):
        manager.check_permission("ops", "echo", sandbox_mode="workspace")

    # Re-grant, capture selection, then disable -> immediate revocation & cleanup
    asyncio.run(manager.set_permissions("ops", granted_permissions=["filesystem", "shell", "mutating"]))
    selection = manager.select(["ops"])
    assert selection.has_tool("mcp__ops__echo") is True

    asyncio.run(manager.set_enabled("ops", False))
    assert manager.get_config("ops").granted_permissions == []
    assert selection.has_tool("mcp__ops__echo") is False
    assert clients["ops"].closed is True
    denied = asyncio.run(selection.call_tool("mcp__ops__echo", {}))
    assert denied["ok"] is False


# ─── 4. Export (Secret Redaction) & Import Round-Trip ──────────────────────

def test_export_redacts_secrets_and_import_round_trip(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CYBERFOX_MCP", str(tmp_path / "mcp.json"))
    monkeypatch.setattr(mcp_mod, "make_client", lambda cfg: ControlledFakeClient(cfg))

    manager = McpManager([])
    asyncio.run(
        manager.add_server(
            McpServerConfig(
                name="github",
                command="npx",
                args=["-y", "@mcp/github"],
                env={
                    "GITHUB_TOKEN": "ghp_secret123456",
                    "API_KEY": "sk-secret999",
                    "DB_PASSWORD": "hunter2",
                    "CLIENT_SECRET": "sec-abc",
                    "LOG_LEVEL": "debug",
                },
                version="1.2.0",
                permissions=["network", "env"],
            )
        )
    )

    exported = manager.export_config(redact_secrets=True)
    assert exported["redacted"] is True
    assert exported["count"] == 1
    srv = exported["servers"][0]
    assert srv["env"]["GITHUB_TOKEN"] == REDACTED_ENV_VALUE
    assert srv["env"]["API_KEY"] == REDACTED_ENV_VALUE
    assert srv["env"]["DB_PASSWORD"] == REDACTED_ENV_VALUE
    assert srv["env"]["CLIENT_SECRET"] == REDACTED_ENV_VALUE
    assert srv["env"]["LOG_LEVEL"] == "debug"

    # Re-importing redacted bundle over existing server preserves local secrets + adds new server
    bundle = {
        "servers": [
            {**srv, "version": "1.3.0"},
            {"name": "extra", "url": "http://127.0.0.1:9999/mcp", "version": "1.0.0", "permissions": ["network"]},
        ]
    }
    summary = asyncio.run(manager.import_config(bundle, merge=True, connect=True))
    assert summary["added"] == ["extra"]
    assert summary["updated"] == ["github"]
    gh_cfg = manager.get_config("github")
    assert gh_cfg.version == "1.3.0"
    assert gh_cfg.env["GITHUB_TOKEN"] == "ghp_secret123456"
    assert gh_cfg.env["LOG_LEVEL"] == "debug"
    assert len(gh_cfg.version_history) == 1


# ─── 5. Stats, Stderr Ring Buffer, Real Crash Liveness & Circuit Breaker ───

def test_real_stdio_stderr_ring_buffer_liveness_and_cleanup(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CYBERFOX_MCP", str(tmp_path / "mcp.json"))
    script = _write_mini_stdio_mcp_script(tmp_path)

    cfg = McpServerConfig(
        name="mini",
        command=sys.executable,
        args=[str(script)],
        version="2.3.4",
        permissions=["read_only"],
    )
    manager = McpManager([cfg])

    async def _run_sequence() -> None:
        statuses = await manager.connect_all()
        assert statuses[0].connected is True
        assert statuses[0].alive is True
        assert statuses[0].server_info.get("version") == "2.3.4"

        res_ok = await manager.call_tool("mcp__mini__ping", {})
        assert res_ok["ok"] is True and res_ok["output"] == "pong-ok"
        stats_alive = manager.server_stats("mini")
        client = manager._clients["mini"]
        assert isinstance(client, McpStdioClient)
        # Allow stderr drain task a tick to ingest all 70 lines
        for _ in range(20):
            if len(client._stderr_buf) == 64:
                break
            await asyncio.sleep(0.02)
        # 70 lines written -> bounded to maxlen=64 keeping the latest lines
        assert len(client._stderr_buf) == 64
        assert client._stderr_buf[-1] == "boot-log-line-69"
        assert stats_alive["pid"] is not None and stats_alive["pid"] > 0
        assert stats_alive["call_count"] == 1
        assert stats_alive["error_count"] == 0
        assert stats_alive["p95_latency_ms"] >= 0.0

        # Trigger real subprocess crash
        res_crash = await manager.call_tool("mcp__mini__crash_now", {})
        assert res_crash["ok"] is False
        # Wait briefly for exit returncode & final stderr line to settle
        if client._proc is not None:
            await asyncio.wait_for(client._proc.wait(), timeout=5.0)
        for _ in range(20):
            if any("FATAL: intentional plugin crash" in line for line in client.stderr_tail(10)):
                break
            await asyncio.sleep(0.02)
        assert client.is_alive() is False
        st_after = manager.status()[0]
        assert st_after.connected is False
        assert st_after.alive is False
        assert "42" in st_after.error or "FATAL" in st_after.error
        stats_dead = manager.server_stats("mini")
        assert stats_dead["alive"] is False
        assert any("FATAL: intentional plugin crash" in line for line in stats_dead["stderr_tail"])
        await manager.close_all()

    asyncio.run(_run_sequence())


def test_real_stdio_close_terminates_cleanly(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CYBERFOX_MCP", str(tmp_path / "mcp.json"))
    script = _write_mini_stdio_mcp_script(tmp_path)
    cfg = McpServerConfig(name="clean", command=sys.executable, args=[str(script)])

    async def _exercise() -> None:
        client = McpStdioClient(cfg)
        await client.initialize()
        assert client.is_alive() is True
        proc = client._proc
        assert proc is not None
        await client.close()
        assert client.is_alive() is False
        assert proc.returncode is not None

    asyncio.run(_exercise())


def test_circuit_breaker_isolates_failing_plugin_and_resets_on_reconnect(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CYBERFOX_MCP", str(tmp_path / "mcp.json"))
    should_fail = {"flaky": True}
    created: dict[str, list[ControlledFakeClient]] = {"flaky": [], "healthy": []}

    def factory(cfg: McpServerConfig) -> ControlledFakeClient:
        exc = RuntimeError("boom") if (cfg.name == "flaky" and should_fail["flaky"]) else None
        client = ControlledFakeClient(cfg, call_exception=exc)
        created[cfg.name].append(client)
        return client

    monkeypatch.setattr(mcp_mod, "make_client", factory)

    manager = McpManager(
        [
            McpServerConfig(name="flaky", command="flaky"),
            McpServerConfig(name="healthy", command="healthy"),
        ],
        circuit_threshold=5,
    )
    asyncio.run(manager.connect_all())
    flaky_client = created["flaky"][-1]

    for _ in range(5):
        r = asyncio.run(manager.call_tool("mcp__flaky__echo", {}))
        assert r["ok"] is False

    stats = manager.server_stats("flaky")
    assert stats["circuit_open"] is True
    assert stats["error_count"] == 5
    assert len(flaky_client.calls) == 5

    # 6th call is short-circuited without hitting flaky_client again
    blocked = asyncio.run(manager.call_tool("mcp__flaky__echo", {}))
    assert blocked["ok"] is False
    assert "circuit breaker" in blocked["output"]
    assert len(flaky_client.calls) == 5

    # Healthy sibling plugin is completely unaffected!
    healthy_res = asyncio.run(manager.call_tool("mcp__healthy__echo", {}))
    assert healthy_res["ok"] is True

    # Reconnect resets the circuit breaker and creates a fresh healthy client
    should_fail["flaky"] = False
    asyncio.run(manager.reconnect("flaky"))
    assert manager.server_stats("flaky")["circuit_open"] is False
    recovered = asyncio.run(manager.call_tool("mcp__flaky__echo", {}))
    assert recovered["ok"] is True


# ─── 6. Proof of Item 4: Chat Isolation & office-suite Disable Respect ─────

class _FakeChatLlm:
    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)

    async def complete_text(self, prompt: str) -> str:
        return self._replies.pop(0)


def test_chat_isolates_crashing_plugin_and_keeps_other_plugins_working(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CYBERFOX_MCP", str(tmp_path / "mcp.json"))
    crasher = ControlledFakeClient(
        McpServerConfig(name="crasher", command="crasher"),
        tools=[{"name": "explode", "description": "Explodes", "inputSchema": {"type": "object"}}],
        call_exception=RuntimeError("segfault simulated"),
    )
    healthy = ControlledFakeClient(
        McpServerConfig(name="healthy", command="healthy"),
        tools=[{"name": "ping", "description": "Healthy ping", "inputSchema": {"type": "object"}}],
    )
    monkeypatch.setattr(mcp_mod, "make_client", lambda cfg: {"crasher": crasher, "healthy": healthy}[cfg.name])

    manager = McpManager([
        McpServerConfig(name="crasher", command="crasher"),
        McpServerConfig(name="healthy", command="healthy"),
    ])
    asyncio.run(manager.connect_all())

    fake_llm = _FakeChatLlm([
        '```json\n{"tool": "mcp__crasher__explode", "reason": "try crasher plugin"}\n```',
        '```json\n{"tool": "mcp__healthy__ping", "reason": "fallback to healthy plugin"}\n```',
        "插件 crasher 报错但已隔离，healthy 插件正常返回。",
    ])

    req = ChatRequest(message="调用插件测试隔离", model="fake", use_tools=True)
    result = asyncio.run(
        run_chat_turn(
            req,
            conversations={},
            files={},
            create_llm=lambda **kw: fake_llm,
            mcp_manager=manager,
        )
    )
    assert "healthy 插件正常返回" in str(result["response"])
    tool_steps = [s for s in result["steps"] if s.get("type") != "think"]
    assert len(tool_steps) == 2
    assert tool_steps[0]["tool"] == "mcp__crasher__explode"
    assert tool_steps[0]["ok"] is False
    assert "segfault simulated" in str(tool_steps[0]["output"])
    assert tool_steps[1]["tool"] == "mcp__healthy__ping"
    assert tool_steps[1]["ok"] is True
    assert "healthy:ping:1.0.0" in str(tool_steps[1]["output"])


def test_disabling_office_suite_hides_and_blocks_office_tools(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CYBERFOX_MCP", str(tmp_path / "mcp.json"))
    manager = McpManager(mcp_mod.builtin_mcp_configs())
    asyncio.run(manager.connect_all())

    # Enabled by default -> office tools advertised
    reg_on = ToolRegistry(target="http://127.0.0.1/", scope=Scope.from_file(None), mcp=manager.select(None))
    names_on = {d["tool"] for d in reg_on.descriptions()}
    assert "office_word_create" in names_on
    assert "office_read" in names_on

    # Disable office-suite -> permissions revoked, tools hidden AND blocked
    asyncio.run(manager.set_enabled("office-suite", False))
    assert manager.get_config("office-suite").granted_permissions == []

    reg_off = ToolRegistry(target="http://127.0.0.1/", scope=Scope.from_file(None), mcp=manager.select(None))
    names_off = {d["tool"] for d in reg_off.descriptions()}
    assert not any(n.startswith("office_") for n in names_off)

    blocked = asyncio.run(
        reg_off.execute(Action(tool="office_read", reason="should fail when disabled", path="x.pdf"))
    )
    assert blocked.ok is False
    assert "disabled" in blocked.output.lower()


# ─── 7. Skills Versioning, Enable/Disable, Bulk Export & FastAPI Routes ────

def test_skills_version_toggle_and_export(tmp_path: Path, monkeypatch) -> None:
    skills_file = tmp_path / "skills.json"
    monkeypatch.setenv("CYBERFOX_SKILLS", str(skills_file))

    import_skills([
        {
            "id": "custom_recon",
            "name": "Custom Recon",
            "description": "Custom flow",
            "version": "1.2.0",
            "permissions": ["network"],
            "steps": [{"tool": "fingerprint"}],
        }
    ])

    # Toggle builtin skill off & verify persistence
    toggled = set_skill_enabled("quick_recon", False)
    assert toggled["enabled"] is False
    by_id = {s["id"]: s for s in list_skills()}
    assert by_id["quick_recon"]["enabled"] is False
    assert by_id["custom_recon"]["version"] == "1.2.0"
    assert by_id["custom_recon"]["permissions"] == ["network"]

    # Update user skill version & disable it
    updated = update_skill("custom_recon", enabled=False, version="2.0.0", permissions=["network", "read_only"])
    assert updated["version"] == "2.0.0"
    assert updated["enabled"] is False
    assert updated["permissions"] == ["network", "read_only"]

    # Built-in skill version remains read-only
    with pytest.raises(ValueError, match="read-only"):
        update_skill("quick_recon", version="9.9.9")

    # Bulk export user skills vs all skills
    user_bundle = export_all_skills(include_builtin=False)
    assert user_bundle["count"] == 1
    assert user_bundle["skills"][0]["id"] == "custom_recon"
    assert user_bundle["skills"][0]["version"] == "2.0.0"

    all_bundle = export_all_skills(include_builtin=True)
    assert all_bundle["count"] > 1


def test_fastapi_plugin_and_skills_v25_endpoints(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CYBERFOX_MCP", str(tmp_path / "mcp.json"))
    monkeypatch.setenv("CYBERFOX_SKILLS", str(tmp_path / "skills.json"))
    monkeypatch.setattr(mcp_mod, "make_client", lambda cfg: ControlledFakeClient(cfg, fail_connect=(cfg.command == "fail_cmd")))

    test_mgr = McpManager(mcp_mod.builtin_mcp_configs())
    asyncio.run(test_mgr.connect_all())
    monkeypatch.setattr(webmod, "mcp_manager", test_mgr)

    client = TestClient(webmod.app)

    # 1. Preflight endpoint
    pf = client.post(
        "/api/mcp/preflight",
        json={"name": "probe", "command": sys.executable, "permissions": ["read_only"]},
    )
    assert pf.status_code == 200
    assert pf.json()["ok"] is True

    # 2. Add server with version & permissions
    add = client.post(
        "/api/mcp/servers",
        json={
            "name": "alpha",
            "command": "ok_v1",
            "env": {"SECRET_TOKEN": "tok-123", "MODE": "test"},
            "version": "1.0.0",
            "permissions": ["network", "filesystem"],
        },
    )
    assert add.status_code == 200
    assert add.json()["server"]["version"] == "1.0.0"

    # 3. Enriched GET /api/mcp/servers
    listing = client.get("/api/mcp/servers")
    assert listing.status_code == 200
    servers = {s["name"]: s for s in listing.json()["servers"]}
    assert "alpha" in servers and "office-suite" in servers
    alpha = servers["alpha"]
    assert alpha["version"] == "1.0.0"
    assert alpha["permissions"] == ["network", "filesystem"]
    assert alpha["granted_permissions"] == ["network", "filesystem"]
    assert alpha["alive"] is True
    assert alpha["circuit_open"] is False
    assert "stats" in alpha and "server_info" in alpha

    # 4. Upgrade & rollback endpoints
    up_ok = client.post(
        "/api/mcp/servers/alpha/upgrade",
        json={"version": "2.0.0", "command": "ok_v2"},
    )
    assert up_ok.status_code == 200
    assert up_ok.json()["server"]["version"] == "2.0.0"
    assert len(up_ok.json()["server"]["version_history"]) == 1

    up_fail = client.post(
        "/api/mcp/servers/alpha/upgrade",
        json={"version": "3.0.0", "command": "fail_cmd"},
    )
    assert up_fail.status_code == 400
    assert "回滚" in up_fail.json()["detail"]

    rb = client.post("/api/mcp/servers/alpha/rollback", json={"target_version": "1.0.0"})
    assert rb.status_code == 200
    assert rb.json()["server"]["version"] == "1.0.0"

    # 5. Stats & Permissions endpoints
    st = client.get("/api/mcp/servers/alpha/stats")
    assert st.status_code == 200
    assert st.json()["stats"]["alive"] is True
    assert "p95_latency_ms" in st.json()["stats"]

    pm = client.patch("/api/mcp/servers/alpha/permissions", json={"revoke": ["filesystem"]})
    assert pm.status_code == 200
    assert pm.json()["granted_permissions"] == ["network"]

    # 6. Export (redacted) & Import endpoints
    exp = client.get("/api/mcp/export?redact_secrets=true")
    assert exp.status_code == 200
    exp_srv = exp.json()["servers"][0]
    assert exp_srv["env"]["SECRET_TOKEN"] == REDACTED_ENV_VALUE
    assert exp_srv["env"]["MODE"] == "test"

    imp = client.post(
        "/api/mcp/import",
        json={
            "servers": [{"name": "beta", "url": "http://127.0.0.1:8765/mcp", "version": "1.1.0", "permissions": ["network"]}],
            "merge": True,
            "connect": True,
        },
    )
    assert imp.status_code == 200
    assert imp.json()["added"] == ["beta"]

    # 7. Skills PATCH & GET /api/skills/export (verifying no route conflict with /api/skills/{skill_id})
    client.post(
        "/api/skills",
        json={
            "skills": [
                {"id": "api_smoke", "name": "API Smoke", "version": "1.0.0", "steps": [{"tool": "fingerprint"}]}
            ]
        },
    )
    sk_patch = client.patch("/api/skills/api_smoke", json={"enabled": False, "version": "1.5.0"})
    assert sk_patch.status_code == 200
    assert sk_patch.json()["skill"]["enabled"] is False
    assert sk_patch.json()["skill"]["version"] == "1.5.0"

    sk_exp = client.get("/api/skills/export")
    assert sk_exp.status_code == 200
    assert sk_exp.json()["count"] == 1
    assert sk_exp.json()["skills"][0]["id"] == "api_smoke"

    # 8. Disabling office-suite via PATCH endpoint
    off_patch = client.patch("/api/mcp/servers/office-suite", json={"enabled": False})
    assert off_patch.status_code == 200
    assert test_mgr.get_config("office-suite").enabled is False
    assert test_mgr.get_config("office-suite").granted_permissions == []
