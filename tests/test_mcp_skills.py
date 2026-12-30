"""MCP client/server + Skills + tool-restriction tests.

Covers the three guarantees the macOS client relies on:
  1. Plugin (MCP) selection truly restricts tool calls — removing/disabling a
     server removes its tools everywhere (manager, descriptions, execute).
  2. Configuration restores — mcp.json / skills.json round-trip through disk.
  3. Skills merge and override correctly, and the agent loop can call MCP
     tools through ToolRegistry with the target injected.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from ccode import mcp as mcp_mod
from ccode.mcp import (McpManager, McpServerConfig, McpServerStatus,
                          _jsonrpc_error,
                          load_mcp_config, save_mcp_config)
from ccode.playbooks import (PLAYBOOKS, get_playbook, list_skills,
                                load_user_skills)
from ccode.scope import Scope
from ccode.tools import Action, ToolRegistry, ToolResult, _action_to_mcp_args


# ─── Fake MCP server plumbing (no subprocesses) ────────────────────────────

class FakeClient:
    """Stands in for a connected MCP server with a fixed tool list."""

    def __init__(self, cfg: McpServerConfig, tools: list[dict] | None = None,
                 fail: bool = False) -> None:
        self.cfg = cfg
        self.initialized = False
        self.server_info = {"name": cfg.name, "version": "test"}
        self.tools = tools if tools is not None else [
            {"name": "probe", "description": "Fake probe tool", "inputSchema": {"type": "object"}},
            {"name": "scan", "description": "Fake scan tool", "inputSchema": {"type": "object"}},
        ]
        self.fail = fail
        self.calls: list[tuple[str, dict]] = []
        self.closed = False

    async def initialize(self) -> None:
        if self.fail:
            raise RuntimeError("fake server refused handshake")
        self.initialized = True

    async def list_tools(self) -> list[dict]:
        if self.fail:
            raise RuntimeError("fake server refused list")
        return self.tools

    async def call_tool(self, name: str, arguments: dict) -> dict:
        self.calls.append((name, arguments))
        return {"content": [{"type": "text", "text": f"{name} ran with {json.dumps(arguments, sort_keys=True)}"}], "isError": False}

    async def close(self) -> None:
        self.closed = True


def _stdio_cfg(name: str = "srv") -> McpServerConfig:
    return McpServerConfig(name=name, command="/bin/echo", args=["hi"])


def _patch_client(monkeypatch, clients: dict[str, FakeClient]) -> None:
    """Route McpManager._connect_one to pre-built fake clients."""
    async def fake_connect(self, cfg: McpServerConfig) -> McpServerStatus:
        status = McpServerStatus(name=cfg.name, transport=cfg.transport)
        if not cfg.enabled:  # mirrors the real short-circuit
            status.error = "disabled"
            return status
        client = clients.get(cfg.name) or FakeClient(cfg)
        clients[cfg.name] = client
        try:
            await client.initialize()
            tools = await client.list_tools()
        except Exception as exc:  # mirrors the real failure path
            status.error = str(exc)
            await client.close()
            return status
        self._clients[cfg.name] = client
        for tool in tools:
            prefixed = f"mcp__{cfg.name}__{tool['name']}"
            self._tools[prefixed] = (cfg.name, tool["name"], tool)
        status.connected = True
        status.tool_count = len(tools)
        status.server_info = client.server_info
        return status

    monkeypatch.setattr(McpManager, "_connect_one", fake_connect)


# ─── 1. Plugin selection restricts tool calls ──────────────────────────────

def test_manager_merges_tools_with_prefixes(monkeypatch) -> None:
    clients = {"srv": FakeClient(_stdio_cfg())}
    _patch_client(monkeypatch, clients)
    manager = McpManager([_stdio_cfg()])
    statuses = asyncio.run(manager.connect_all())

    assert statuses[0].connected is True
    assert statuses[0].tool_count == 2
    assert manager.has_tool("mcp__srv__probe") is True
    assert manager.has_tool("mcp__srv__scan") is True
    # Built-in names can never be shadowed by an MCP tool of the same name.
    assert manager.has_tool("fingerprint") is False

    descriptions = manager.tool_descriptions()
    assert {d["tool"] for d in descriptions} == {"mcp__srv__probe", "mcp__srv__scan"}
    assert descriptions[0]["description"].startswith("[MCP]")


def test_removed_server_tools_are_restricted_everywhere(monkeypatch) -> None:
    clients = {"srv": FakeClient(_stdio_cfg())}
    _patch_client(monkeypatch, clients)
    manager = McpManager([_stdio_cfg()])
    asyncio.run(manager.connect_all())
    assert manager.has_tool("mcp__srv__probe") is True

    asyncio.run(manager.remove_server("srv"))

    # The tool is gone from the manager, from the advertised set, and calls
    # fail loudly instead of silently running something else.
    assert manager.has_tool("mcp__srv__probe") is False
    assert manager.tool_descriptions() == []
    result = asyncio.run(manager.call_tool("mcp__srv__probe", {"target": "http://x"}))
    assert result["ok"] is False
    assert "unknown MCP tool" in result["output"]
    assert clients["srv"].closed is True
    # A removed server never receives calls either.
    assert clients["srv"].calls == []


def test_disabled_server_advertises_nothing(monkeypatch) -> None:
    clients = {"off": FakeClient(McpServerConfig(name="off", command="/bin/false"))}
    _patch_client(monkeypatch, clients)
    cfg = McpServerConfig(name="off", command="/bin/false", enabled=False)
    manager = McpManager([cfg])
    statuses = asyncio.run(manager.connect_all())

    assert statuses[0].connected is False
    assert statuses[0].error == "disabled"
    assert manager.tool_descriptions() == []
    assert "off" not in manager._clients


def test_failing_server_does_not_block_others(monkeypatch) -> None:
    clients = {
        "good": FakeClient(McpServerConfig(name="good", command="/bin/echo")),
        "bad": FakeClient(McpServerConfig(name="bad", command="/bin/false"), fail=True),
    }
    _patch_client(monkeypatch, clients)
    manager = McpManager([
        McpServerConfig(name="bad", command="/bin/false"),
        McpServerConfig(name="good", command="/bin/echo"),
    ])
    statuses = asyncio.run(manager.connect_all())

    by_name = {s.name: s for s in statuses}
    assert by_name["bad"].connected is False
    assert "handshake" in by_name["bad"].error
    assert by_name["good"].connected is True
    assert manager.has_tool("mcp__good__probe") is True
    assert manager.has_tool("mcp__bad__probe") is False


def test_execute_falls_back_to_mcp_then_finished(monkeypatch) -> None:
    clients = {"srv": FakeClient(_stdio_cfg())}
    _patch_client(monkeypatch, clients)
    manager = McpManager([_stdio_cfg()])
    asyncio.run(manager.connect_all())

    registry = ToolRegistry(target="http://127.0.0.1:8080", scope=Scope.from_file(None), mcp=manager)
    action = Action(tool="mcp__srv__probe", reason="call MCP tool", path="/x")
    result = asyncio.run(registry.execute(action))

    assert isinstance(result, ToolResult)
    assert result.ok is True
    assert "probe ran with" in result.output
    # The target is injected for the MCP server's arguments.
    sent_args = clients["srv"].calls[0][1]
    assert sent_args["target"] == "http://127.0.0.1:8080/"
    assert sent_args["path"] == "/x"
    # The Action model accepts MCP-prefixed names (not a Literal enum).
    assert action.tool == "mcp__srv__probe"


def test_execute_without_mcp_manager_rejects_unknown() -> None:
    """Unknown tools fail loudly — they must never masquerade as 'finished'."""
    registry = ToolRegistry(target="http://127.0.0.1:8080", scope=Scope.from_file(None))
    result = asyncio.run(registry.execute(Action(tool="mcp__ghost__probe", reason="no manager")))
    assert result.ok is False
    assert "Unknown or unavailable tool" in result.output
    # 'finish' still completes normally.
    done = asyncio.run(registry.execute(Action(tool="finish", reason="done", message="ok")))
    assert done.ok is True and done.output == "ok"


def test_execute_rejects_removed_server_tool_end_to_end(monkeypatch) -> None:
    """Removal restriction holds through the registry, not just the manager."""
    clients = {"srv": FakeClient(_stdio_cfg())}
    _patch_client(monkeypatch, clients)
    manager = McpManager([_stdio_cfg()])
    asyncio.run(manager.connect_all())
    registry = ToolRegistry(target="http://127.0.0.1:8080", scope=Scope.from_file(None), mcp=manager)

    ok = asyncio.run(registry.execute(Action(tool="mcp__srv__probe", reason="call")))
    assert ok.ok is True

    asyncio.run(manager.remove_server("srv"))
    rejected = asyncio.run(registry.execute(Action(tool="mcp__srv__probe", reason="call again")))
    assert rejected.ok is False
    assert "Unknown or unavailable tool" in rejected.output
    # The removed server saw exactly one call — the second never reached it.
    assert len(clients["srv"].calls) == 1


def test_mcp_tools_join_descriptions(monkeypatch) -> None:
    clients = {"srv": FakeClient(_stdio_cfg())}
    _patch_client(monkeypatch, clients)
    manager = McpManager([_stdio_cfg()])
    asyncio.run(manager.connect_all())
    registry = ToolRegistry(target="http://127.0.0.1:8080", scope=Scope.from_file(None), mcp=manager)
    names = {d["tool"] for d in registry.descriptions()}
    assert "fingerprint" in names            # built-in still present
    assert "mcp__srv__probe" in names        # MCP tools advertised


def test_action_to_mcp_args_drops_empty_fields() -> None:
    action = Action(tool="mcp__srv__probe", reason="x", path="/a", method="GET")
    args = _action_to_mcp_args(action)
    # Only set / non-default fields survive; unset optionals are dropped.
    assert args["path"] == "/a" and args["method"] == "GET"
    assert "message" not in args and "ports" not in args
    assert "wordlist" not in args and "file_id" not in args


def test_normalize_call_result_shapes() -> None:
    from ccode.mcp import _normalize_call_result

    ok = _normalize_call_result({"content": [{"type": "text", "text": "hello"}], "isError": False}, "s", "t")
    assert ok == {"ok": True, "output": "hello", "metadata": {"mcp_server": "s", "mcp_tool": "t"}}
    err = _normalize_call_result({"content": [{"type": "text", "text": "boom"}], "isError": True}, "s", "t")
    assert err["ok"] is False and err["output"] == "boom"
    empty = _normalize_call_result({}, "s", "t")
    assert empty["ok"] is True and "empty MCP result" in empty["output"]


# ─── 2. Configuration restore ──────────────────────────────────────────────

def test_mcp_config_round_trip(tmp_path: Path, monkeypatch) -> None:
    cfg_file = tmp_path / "mcp.json"
    monkeypatch.setenv("CYBERFOX_MCP", str(cfg_file))

    servers = [
        McpServerConfig(name="stdio_srv", command="/usr/bin/python3", args=["-m", "x"], env={"A": "1"}),
        McpServerConfig(name="http_srv", url="http://127.0.0.1:9000/mcp"),
        McpServerConfig(name="off_srv", command="/bin/true", enabled=False),
    ]
    save_mcp_config(servers)
    assert cfg_file.is_file()

    restored = load_mcp_config()
    assert [s.name for s in restored] == ["stdio_srv", "http_srv", "off_srv"]
    assert restored[0].command == "/usr/bin/python3"
    assert restored[0].args == ["-m", "x"]
    assert restored[0].env == {"A": "1"}
    assert restored[1].transport == "http"
    assert restored[2].enabled is False


def test_mcp_config_rejects_invalid_entries(tmp_path: Path, monkeypatch) -> None:
    cfg_file = tmp_path / "mcp.json"
    cfg_file.write_text(json.dumps({"servers": [
        {"name": "no_transport"},                       # neither command nor url
        {"command": "/bin/echo"},                       # no name
        {"name": "ok", "url": "http://x/mcp"},
        "not-a-dict",
    ]}), encoding="utf-8")
    monkeypatch.setenv("CYBERFOX_MCP", str(cfg_file))
    restored = load_mcp_config()
    assert [s.name for s in restored] == ["ok"]


def test_mcp_config_missing_file_returns_empty(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CYBERFOX_MCP", str(tmp_path / "nope.json"))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "fake-home")
    assert load_mcp_config() == []


def test_manager_add_and_remove_persists_config(tmp_path: Path, monkeypatch) -> None:
    cfg_file = tmp_path / "mcp.json"
    monkeypatch.setenv("CYBERFOX_MCP", str(cfg_file))
    _patch_client(monkeypatch, {"new": FakeClient(McpServerConfig(name="new", command="/bin/echo"))})

    manager = McpManager([])
    asyncio.run(manager.add_server(McpServerConfig(name="new", command="/bin/echo")))
    assert [s.name for s in load_mcp_config()] == ["new"]
    assert manager.has_tool("mcp__new__probe") is True

    asyncio.run(manager.remove_server("new"))
    assert load_mcp_config() == []
    assert manager.has_tool("mcp__new__probe") is False


# ─── 3. Skills: merge, override, restore ───────────────────────────────────

def test_user_skills_merge_and_override(tmp_path: Path, monkeypatch) -> None:
    skills_file = tmp_path / "skills.json"
    skills_file.write_text(json.dumps({"skills": [
        {   # brand-new user skill
            "id": "login_audit", "name": "Login Audit", "description": "login flow",
            "icon": "🔑", "category": "audit", "tags": ["login"],
            "estimated_minutes": 6, "prompt": "focus", "max_steps": 12,
            "steps": [{"tool": "fingerprint"}, {"tool": "note", "message": "done"}],
        },
        {   # overrides a built-in id
            "id": "quick_recon", "name": "My Recon", "description": "custom",
            "steps": [{"tool": "waf_detect"}],
        },
        {"id": "broken", "description": "no name/steps", "steps": []},   # rejected
    ]}), encoding="utf-8")
    monkeypatch.setenv("CYBERFOX_SKILLS", str(skills_file))

    user = load_user_skills()
    assert set(user) == {"login_audit", "quick_recon"}          # broken dropped

    merged = list_skills()
    ids = [s["id"] for s in merged]
    assert "login_audit" in ids and "quick_recon" in ids
    recon = next(s for s in merged if s["id"] == "quick_recon")
    assert recon["name"] == "My Recon" and recon["source"] == "user"
    login = next(s for s in merged if s["id"] == "login_audit")
    assert login["source"] == "user" and login["step_count"] == 2
    assert login["estimated_minutes"] == 6

    skill = get_playbook("login_audit")
    assert skill.name == "Login Audit" and skill.prompt == "focus"
    assert [s.tool for s in skill.steps] == ["fingerprint", "note"]


def test_get_playbook_falls_back_to_quick_recon() -> None:
    assert get_playbook("does-not-exist") is PLAYBOOKS["quick_recon"]
    assert get_playbook("") is PLAYBOOKS["quick_recon"]


def test_builtin_skills_have_full_metadata() -> None:
    for skill in list_skills():
        assert skill["name"] and skill["description"] and skill["icon"]
        assert skill["step_count"] > 0
        assert skill["source"] == "builtin"
        assert skill["max_steps"] >= 1


def test_orchestrator_runs_user_skill(monkeypatch, tmp_path: Path) -> None:
    """A user-defined skill drives the deterministic playbook loop end to end."""
    from ccode.orchestrator import Orchestrator

    skills_file = tmp_path / "skills.json"
    skills_file.write_text(json.dumps({"skills": [{
        "id": "one_step", "name": "One Step", "description": "d",
        "steps": [{"tool": "waf_detect", "path": "/"}],
    }]}), encoding="utf-8")
    monkeypatch.setenv("CYBERFOX_SKILLS", str(skills_file))

    orch = Orchestrator(
        target="http://127.0.0.1:8080",
        model="unused-in-playbook-mode",
        memory_path=str(tmp_path / "mem.sqlite3"),
        scope_file=None,
        max_steps=5,
        ollama_url="http://127.0.0.1:11434",
        playbook_id="one_step",
    )
    assert orch.playbook is not None
    assert orch.playbook.name == "One Step"
    result = asyncio.run(orch.run())
    assert result.completed is True
    assert "One Step" in result.message


# ─── 4. MCP server side (protocol surface) ─────────────────────────────────

def test_mcp_server_protocol_surface() -> None:
    from ccode.mcp import CCodeMcpServer, MCP_EXPOSED_TOOLS

    server = CCodeMcpServer()
    # initialize
    resp = asyncio.run(server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                      "params": {"protocolVersion": "2025-03-26"}}))
    assert resp["result"]["serverInfo"]["name"] == "ccode"
    assert resp["result"]["capabilities"]["tools"] == {"listChanged": False}
    # notifications get no response
    assert asyncio.run(server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})) is None
    # ping
    assert asyncio.run(server.handle({"jsonrpc": "2.0", "id": 2, "method": "ping"}))["result"] == {}
    # tools/list
    resp = asyncio.run(server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}))
    names = {t["name"] for t in resp["result"]["tools"]}
    assert names == set(MCP_EXPOSED_TOOLS)
    # host-control tools are deliberately NOT exposed
    assert "host_control" not in names and "host_file_read" not in names
    # unknown method
    resp = asyncio.run(server.handle({"jsonrpc": "2.0", "id": 4, "method": "bogus"}))
    assert resp["error"]["code"] == -32601


def test_mcp_server_requires_target_and_rejects_unknown() -> None:
    from ccode.mcp import CCodeMcpServer

    server = CCodeMcpServer()
    assert "target' is required" in asyncio.run(server.call_tool("fingerprint", {}))
    assert "unknown tool" in asyncio.run(server.call_tool("host_control", {"target": "http://x"}))


def test_jsonrpc_error_shape() -> None:
    err = _jsonrpc_error(7, -32601, "nope")
    assert err == {"jsonrpc": "2.0", "id": 7, "error": {"code": -32601, "message": "nope"}}


def test_reconnecting_does_not_restore_a_run_grant(monkeypatch):
    from ccode import mcp
    cfg = _stdio_cfg()
    clients = [FakeClient(cfg, tools=[{"name":"probe"}]) for _ in range(2)]
    monkeypatch.setattr(mcp, "make_client", lambda config: clients.pop())
    manager = McpManager([cfg])
    asyncio.run(manager.connect_all())
    selection = manager.select(["srv"])
    assert selection.has_tool("mcp__srv__probe")
    asyncio.run(manager.reconnect("srv"))
    assert not selection.has_tool("mcp__srv__probe")
    assert selection.tool_descriptions() == []
    assert not asyncio.run(selection.call_tool("mcp__srv__probe", {}))["ok"]
    assert manager.select(["srv"]).has_tool("mcp__srv__probe")


def test_factory_failure_is_isolated(monkeypatch):
    from ccode import mcp
    a, b = _stdio_cfg("bad"), _stdio_cfg("good")

    def build(config):
        if config is a:
            raise OSError("missing dependency")
        return FakeClient(config, tools=[{"name":"probe"}])

    monkeypatch.setattr(mcp, "make_client", build)
    manager = McpManager([a, b])
    bad, good = asyncio.run(manager.connect_all())
    assert not bad.connected and good.connected
    assert manager.has_tool("mcp__good__probe")


def test_staged_plugin_update_preserves_working_config_on_failure(tmp_path, monkeypatch):
    from ccode import mcp
    monkeypatch.setenv("CYBERFOX_MCP", str(tmp_path / "mcp.json"))
    manager = McpManager()
    monkeypatch.setattr(mcp, "make_client", lambda cfg: FakeClient(cfg, fail=cfg.command == "broken"))
    asyncio.run(manager.add_server(McpServerConfig(name="fixture", command="old")))
    previous = manager.select(["fixture"])
    with pytest.raises(ValueError, match="保留原配置"):
        asyncio.run(manager.add_server(McpServerConfig(name="fixture", command="broken")))
    assert previous.has_tool("mcp__fixture__probe")
    assert load_mcp_config()[0].command == "old"
    asyncio.run(manager.add_server(McpServerConfig(name="fixture", command="new")))
    assert not previous.has_tool("mcp__fixture__probe")
    assert load_mcp_config()[0].command == "new"
