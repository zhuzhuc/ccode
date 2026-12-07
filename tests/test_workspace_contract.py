"""Workspace contract tests: plugin selection restriction, command_line
parsing, enable/reconnect endpoints, and Skills CRUD.

These cover the guarantees the workspace UI (static/workspace.js) relies on:
  * selecting plugins truly restricts which MCP tools the agent can discover
    and call (McpToolSelection, enforced in ToolRegistry.execute);
  * the editor's single quoted command_line becomes command + args;
  * PATCH / reconnect keep config and connection state in sync;
  * Skills import / delete round-trip through the user skills file.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ccode import mcp as mcp_mod
from ccode import web as web_mod
from ccode.mcp import (McpManager, McpServerConfig, McpServerStatus,
                          make_client)
from ccode.playbooks import (delete_user_skill, get_playbook, import_skills,
                                list_skills, load_user_skills, skill_document)
from ccode.scope import Scope
from ccode.tools import Action, ToolRegistry


# ─── Fakes ─────────────────────────────────────────────────────────────────

class FakeClient:
    def __init__(self, cfg: McpServerConfig, tools: list[dict] | None = None,
                 fail: bool = False) -> None:
        self.cfg = cfg
        self.initialized = False
        self.server_info = {"name": cfg.name, "version": "test"}
        self.tools = tools if tools is not None else [
            {"name": "probe", "description": "Fake probe tool", "inputSchema": {"type": "object"}},
        ]
        self.fail = fail
        self.calls: list[tuple[str, dict]] = []
        self.closed = False

    async def initialize(self) -> None:
        if self.fail:
            raise RuntimeError("handshake refused")
        self.initialized = True

    async def list_tools(self) -> list[dict]:
        if self.fail:
            raise RuntimeError("list refused")
        return self.tools

    async def call_tool(self, name: str, arguments: dict) -> dict:
        self.calls.append((name, arguments))
        return {"content": [{"type": "text", "text": f"{name} ran"}], "isError": False}

    async def close(self) -> None:
        self.closed = True


def _fake_clients(monkeypatch, mapping: dict[str, FakeClient]) -> None:
    def fake_make_client(cfg: McpServerConfig) -> FakeClient:
        return mapping.setdefault(cfg.name, FakeClient(cfg))
    monkeypatch.setattr(mcp_mod, "make_client", fake_make_client)


def _manager_with(names: list[str], monkeypatch) -> tuple[McpManager, dict[str, FakeClient]]:
    clients: dict[str, FakeClient] = {}
    _fake_clients(monkeypatch, clients)
    manager = McpManager([McpServerConfig(name=n, command="/bin/echo") for n in names])
    asyncio.run(manager.connect_all())
    return manager, clients


# ─── 1. Plugin selection restricts tool calls ──────────────────────────────

def test_selection_restricts_discovery_and_execution(monkeypatch) -> None:
    manager, clients = _manager_with(["alpha", "beta"], monkeypatch)
    assert manager.has_tool("mcp__alpha__probe") and manager.has_tool("mcp__beta__probe")

    only_alpha = manager.select(["alpha"])
    assert only_alpha.has_tool("mcp__alpha__probe") is True
    assert only_alpha.has_tool("mcp__beta__probe") is False
    assert {t["tool"] for t in only_alpha.tool_descriptions()} == {"mcp__alpha__probe"}

    # Calling an unselected plugin's tool is refused, not silently executed.
    refused = asyncio.run(only_alpha.call_tool("mcp__beta__probe", {}))
    assert refused["ok"] is False
    assert "not selected" in refused["output"]
    assert clients["beta"].calls == []

    allowed = asyncio.run(only_alpha.call_tool("mcp__alpha__probe", {"x": 1}))
    assert allowed["ok"] is True and "probe ran" in allowed["output"]


def test_selection_empty_means_no_external_tools(monkeypatch) -> None:
    manager, _clients = _manager_with(["alpha"], monkeypatch)
    none_selected = manager.select([])
    assert none_selected.tool_descriptions() == []
    assert none_selected.has_tool("mcp__alpha__probe") is False
    # The unfiltered manager still sees everything (backwards compatibility).
    assert manager.has_tool("mcp__alpha__probe") is True


def test_selection_rejects_missing_or_disabled(monkeypatch) -> None:
    manager, _clients = _manager_with(["alpha", "beta"], monkeypatch)
    asyncio.run(manager.set_enabled("beta", False))
    with pytest.raises(ValueError, match="missing or disabled"):
        manager.select(["ghost"])
    with pytest.raises(ValueError, match="missing or disabled"):
        manager.select(["beta"])            # configured but disabled


def test_selection_enforced_through_registry_execute(monkeypatch) -> None:
    manager, clients = _manager_with(["alpha", "beta"], monkeypatch)
    registry = ToolRegistry(target="http://127.0.0.1:8080", scope=Scope.from_file(None),
                            mcp=manager.select(["alpha"]))
    # Selected plugin's tool runs, target injected.
    ok = asyncio.run(registry.execute(Action(tool="mcp__alpha__probe", reason="x")))
    assert ok.ok is True
    assert clients["alpha"].calls[0][1]["target"] == "http://127.0.0.1:8080/"
    # Unselected plugin's tool is refused by the selection, not the manager.
    blocked = asyncio.run(registry.execute(Action(tool="mcp__beta__probe", reason="x")))
    assert blocked.ok is False
    assert "not selected" in blocked.output
    assert clients["beta"].calls == []    # And it is not advertised to the model.
    advertised = {d["tool"] for d in registry.descriptions()}
    assert "mcp__alpha__probe" in advertised and "mcp__beta__probe" not in advertised


# ─── 2. command_line parsing ───────────────────────────────────────────────

def test_command_line_split_like_a_shell() -> None:
    from ccode.web import McpConfigRequest

    request = McpConfigRequest(name="tools", command_line='python "/path/with space/server.py" --flag "a b"')
    data = request.model_dump(exclude={"command_line"})
    import shlex
    parts = shlex.split(request.command_line)
    assert parts[0] == "python"
    assert parts[1] == "/path/with space/server.py"
    assert parts[2:] == ["--flag", "a b"]
    cfg = McpServerConfig.from_dict({**data, "command": parts[0], "args": parts[1:]})
    assert cfg.command == "python"
    assert cfg.args == ["/path/with space/server.py", "--flag", "a b"]


def test_config_request_rejects_bad_name() -> None:
    from pydantic import ValidationError

    from ccode.web import McpConfigRequest
    with pytest.raises(ValidationError):
        McpConfigRequest(name="bad name!", command_line="echo hi")
    with pytest.raises(ValidationError):
        McpConfigRequest(name="-leading-hyphen", command_line="echo hi")


# ─── 3. Endpoints: PATCH / reconnect / config round-trip ───────────────────

@pytest.fixture()
def client(tmp_path: Path, monkeypatch) -> TestClient:
    config_file = tmp_path / "mcp.json"
    monkeypatch.setenv("CYBERFOX_MCP", str(config_file))
    monkeypatch.setattr(web_mod, "mcp_manager", McpManager([]))
    clients: dict[str, FakeClient] = {}
    _fake_clients(monkeypatch, clients)
    with TestClient(web_mod.app) as test_client:
        yield test_client


def _add(test_client: TestClient, name: str, command_line: str = "/bin/echo hi") -> dict:
    response = test_client.post("/api/mcp/servers", json={"name": name, "command_line": command_line})
    assert response.status_code == 200, response.text
    return response.json()


def test_add_patch_reconnect_delete_flow(client: TestClient) -> None:
    added = _add(client, "tools")
    assert added["status"]["connected"] is True
    assert added["server"]["command"] == "/bin/echo"
    assert added["server"]["args"] == ["hi"]

    # PATCH disables: tools disappear, config persists as disabled.
    response = client.patch("/api/mcp/servers/tools", json={"enabled": False})
    assert response.status_code == 200
    assert response.json()["status"]["connected"] is False
    listed = client.get("/api/mcp/servers").json()["servers"]
    assert listed[0]["enabled"] is False and listed[0]["connected"] is False

    # Reconnect re-enables the connection for an enabled server.
    response = client.post("/api/mcp/servers/tools/reconnect")
    assert response.status_code == 200
    assert response.json()["status"]["connected"] is False  # still disabled → stays offline

    # Re-enable, then reconnect connects.
    client.patch("/api/mcp/servers/tools", json={"enabled": True})
    response = client.post("/api/mcp/servers/tools/reconnect")
    assert response.json()["status"]["connected"] is True

    # Tools are merged only while connected+enabled.
    tools = client.get("/api/mcp/tools").json()["tools"]
    assert [t["tool"] for t in tools] == ["mcp__tools__probe"]

    client.delete("/api/mcp/servers/tools")
    assert client.get("/api/mcp/servers").json()["servers"] == []
    assert client.get("/api/mcp/tools").json()["tools"] == []


def test_add_requires_exactly_one_transport(client: TestClient) -> None:
    both = client.post("/api/mcp/servers", json={"name": "x", "command_line": "echo hi", "url": "http://127.0.0.1:9/mcp"})
    assert both.status_code == 400
    neither = client.post("/api/mcp/servers", json={"name": "x"})
    assert neither.status_code == 400


def test_add_rejects_credentials_in_url(client: TestClient) -> None:
    response = client.post("/api/mcp/servers", json={"name": "x", "url": "http://user:pass@127.0.0.1:8000/mcp"})
    assert response.status_code == 400
    assert "credentials" in response.json()["detail"]


def test_quick_scan_honours_plugin_names(client: TestClient) -> None:
    _add(client, "alpha")
    _add(client, "beta")
    # Only alpha selected: its tool runs, beta's is refused before any call.
    response = client.post("/api/scan", json={
        "target": "http://127.0.0.1:8080",
        "tool": "mcp__alpha__probe",
        "plugin_names": ["alpha"],
        "provider": "ollama", "model": "x", "ollama_url": "http://127.0.0.1:11434",
    })
    assert response.status_code == 200
    assert response.json()["ok"] is True

    blocked = client.post("/api/scan", json={
        "target": "http://127.0.0.1:8080",
        "tool": "mcp__beta__probe",
        "plugin_names": ["alpha"],
        "provider": "ollama", "model": "x", "ollama_url": "http://127.0.0.1:11434",
    })
    assert blocked.status_code == 200
    assert blocked.json()["ok"] is False
    assert "not selected" in blocked.json()["output"]

    # An empty selection blocks every external tool.
    none_selected = client.post("/api/scan", json={
        "target": "http://127.0.0.1:8080",
        "tool": "mcp__alpha__probe",
        "plugin_names": [],
        "provider": "ollama", "model": "x", "ollama_url": "http://127.0.0.1:11434",
    })
    assert none_selected.json()["ok"] is False

    # Selecting a plugin that is not connected is a client error.
    unknown = client.post("/api/scan", json={
        "target": "http://127.0.0.1:8080",
        "tool": "mcp__alpha__probe",
        "plugin_names": ["ghost"],
        "provider": "ollama", "model": "x", "ollama_url": "http://127.0.0.1:11434",
    })
    assert unknown.status_code == 400


# ─── 4. Skills CRUD through the API ────────────────────────────────────────

@pytest.fixture()
def skills_client(tmp_path: Path, monkeypatch) -> TestClient:
    skills_file = tmp_path / "skills.json"
    monkeypatch.setenv("CYBERFOX_SKILLS", str(skills_file))
    monkeypatch.setenv("CYBERFOX_MCP", str(tmp_path / "mcp.json"))
    monkeypatch.setattr(web_mod, "mcp_manager", McpManager([]))
    with TestClient(web_mod.app) as test_client:
        yield test_client


def test_skills_import_detail_delete(skills_client: TestClient) -> None:
    entry = {
        "id": "login_audit", "name": "Login Audit", "description": "login flow",
        "icon": "🔑", "category": "audit", "tags": ["login"], "estimated_minutes": 6,
        "steps": [{"tool": "fingerprint", "reason": "stack"}, {"tool": "note", "message": "done"}],
    }
    response = skills_client.post("/api/skills", json={"skills": [entry]})
    assert response.status_code == 200, response.text
    assert response.json()["imported"] == ["login_audit"]

    listed = {s["id"]: s for s in skills_client.get("/api/skills").json()["skills"]}
    assert listed["login_audit"]["source"] == "user"
    assert listed["login_audit"]["step_count"] == 2

    detail = skills_client.get("/api/skills/login_audit").json()["skill"]
    assert detail["name"] == "Login Audit"
    assert [s["tool"] for s in detail["steps"]] == ["fingerprint", "note"]

    # Overriding with a new definition replaces the steps.
    skills_client.post("/api/skills", json={"skills": [{**entry, "steps": [{"tool": "waf_detect"}]}]})
    detail = skills_client.get("/api/skills/login_audit").json()["skill"]
    assert [s["tool"] for s in detail["steps"]] == ["waf_detect"]

    skills_client.delete("/api/skills/login_audit")
    assert skills_client.get("/api/skills/login_audit").status_code == 404
    assert "login_audit" not in {s["id"] for s in skills_client.get("/api/skills").json()["skills"]}


def test_skills_import_rejects_invalid(skills_client: TestClient) -> None:
    bad = skills_client.post("/api/skills", json={"skills": [{"id": "x", "description": "no name"}]})
    assert bad.status_code == 400
    no_steps = skills_client.post("/api/skills", json={"skills": [{"id": "x", "name": "X", "steps": []}]})
    assert no_steps.status_code == 400


def test_playbooks_import_and_delete_round_trip(tmp_path: Path, monkeypatch) -> None:
    skills_file = tmp_path / "skills.json"
    monkeypatch.setenv("CYBERFOX_SKILLS", str(skills_file))

    imported = import_skills([{
        "id": "one", "name": "One", "description": "d",
        "steps": [{"tool": "fingerprint"}],
    }])
    assert imported == ["one"]
    assert skills_file.is_file()
    assert get_playbook("one").name == "One"
    assert len(skill_document("one")["steps"]) == 1

    delete_user_skill("one")
    assert "one" not in load_user_skills()
    assert get_playbook("one") is get_playbook("quick_recon")

    with pytest.raises(KeyError):
        delete_user_skill("one")


def test_builtin_skill_document_is_read_only_shape() -> None:
    document = skill_document("quick_recon")
    assert document["source"] == "builtin"
    assert document["steps"] and all("tool" in step for step in document["steps"])
    assert document["max_steps"] >= 1
