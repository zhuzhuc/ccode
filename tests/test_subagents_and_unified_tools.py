"""Tests for Phase 1 (Unified Tool Loop), Phase 2 (Subagent System), and Phase 4 (Prompt Cache & Output Archiving)."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from ccode.api_models import ChatRequest
from ccode.chat_agent import _select_host_tools
from ccode.chat_support import _tool_schemas
from ccode.mcp import CCodeMcpServer
from ccode.project_files import project_root
from ccode.scope import Scope
from ccode.subagents import MAX_CONCURRENT_SUBAGENTS, SubagentManager
from ccode.tools import (
    Action,
    ToolRegistry,
    get_runtime_services,
    register_runtime_services,
    validate_project_action,
)


class FakeBrowser:
    def __init__(self, *, text: str = "Hello Built-in Browser") -> None:
        self.running = True
        self._url = "http://127.0.0.1:3000/"
        self._title = "Local Dev App"
        self.ai_status = "idle"
        self.text = text
        self.calls: list[tuple[str, dict]] = []

    async def navigate(self, url: str) -> dict:
        self.calls.append(("navigate", {"url": url}))
        self._url = url
        self._title = f"Loaded {url}"
        return {"url": self._url, "title": self._title}

    async def snapshot(self, *, max_elements: int = 80, max_text: int = 4500) -> dict:
        self.calls.append(("snapshot", {"max_elements": max_elements}))
        return {
            "url": self._url,
            "title": self._title,
            "elements": [
                {"ref": 1, "tag": "button", "role": "button", "text": "Submit"},
                {"ref": 2, "tag": "input", "type": "text", "placeholder": "Search"},
            ],
            "text": self.text,
            "has_password_field": False,
            "looks_like_login_page": False,
            "looks_like_captcha": False,
        }

    async def click(self, **kw) -> dict:
        self.calls.append(("click", kw))
        return {"ok": True, "label": kw.get("label") or "Submit", "url": self._url, "title": self._title, "navigated": False}

    async def type_text(self, text: str, **kw) -> dict:
        self.calls.append(("type_text", {"text": text, **kw}))
        return {"ok": True, "url": self._url, "title": self._title, "submitted": bool(kw.get("submit"))}

    async def scroll(self, direction: str = "down", amount: int = 520) -> dict:
        self.calls.append(("scroll", {"direction": direction, "amount": amount}))
        return {"ok": True, "direction": direction, "amount": amount}

    async def capture_screenshot(self) -> dict:
        self.calls.append(("screenshot", {}))
        return {
            "shot_id": "abcdef01234567",
            "url": "/api/browser/screenshots/abcdef01234567",
            "page_url": self._url,
            "title": self._title,
            "width": 1280,
            "height": 820,
        }


# ─── Phase 2: SubagentManager unit tests ───────────────────────────────────


def test_subagent_roles_worktree_and_message_resume(tmp_path) -> None:
    created_worktrees: list[tuple[str, str]] = []
    progress_events: list[tuple[str, dict]] = []

    class FakeWorkspaces:
        def create(self, sid: str, root: str) -> dict:
            created_worktrees.append((sid, root))
            wt = tmp_path / "wt" / sid
            wt.mkdir(parents=True, exist_ok=True)
            return {"root": str(wt)}

    async def fake_runner(rec, combined_prompt: str, parent_request):
        await asyncio.sleep(0.01)
        return {
            "response": f"[{rec.subagent_type}] handled ({rec.workspace_mode}): {rec.prompt} | msgs={len(rec.messages)}",
            "steps": [{"tool": "project_file_search", "summary": "searched files"}],
            "status": "completed",
        }

    mgr = SubagentManager(
        sandbox=SimpleNamespace(is_fail_closed=False),
        workspaces=FakeWorkspaces(),
        progress_cb=lambda cid, ev: progress_events.append((cid, ev)),
        runner_cb=fake_runner,
    )

    async def scenario():
        r_res = await mgr.spawn(
            parent_conversation_id="conv-1",
            subagent_type="research",
            prompt="Inspect auth module",
            parent_sandbox_mode="workspace",
            parent_folder_path=str(tmp_path),
            wait=True,
        )
        assert r_res.status == "completed"
        assert r_res.sandbox_mode == "read_only"  # read-only role stays monotonically read_only
        assert "[research]" in r_res.output

        r_coder = await mgr.spawn(
            parent_conversation_id="conv-1",
            subagent_type="coder",
            prompt="Add health endpoint",
            workspace="worktree",
            parent_sandbox_mode="workspace",
            parent_folder_path=str(tmp_path),
            wait=True,
        )
        assert r_coder.status == "completed"
        assert r_coder.workspace_mode == "worktree"
        assert created_worktrees and created_worktrees[0][0] == r_coder.subagent_id
        assert r_coder.workspace_root and r_coder.subagent_id in r_coder.workspace_root

        # Follow-up message resumes completed subagent in-place
        resumed = await mgr.send_message(r_res.subagent_id, "Also check JWT expiry", wait=True)
        assert resumed.subagent_id == r_res.subagent_id
        assert "msgs=1" in resumed.output
        assert len(mgr.list_for("conv-1")) == 2
        assert any(ev["type"] == "subagent" and ev["subagent_id"] == r_res.subagent_id for _, ev in progress_events)

    asyncio.run(scenario())


def test_subagent_sandbox_boundaries_concurrency_and_cascade_cancel() -> None:
    gate = asyncio.Event()

    async def slow_runner(rec, combined_prompt: str, parent_request):
        await gate.wait()
        return {"response": "done", "status": "completed"}

    # Fail-closed sandbox blocks everything
    mgr_fc = SubagentManager(sandbox=SimpleNamespace(is_fail_closed=True), runner_cb=slow_runner)
    with pytest.raises(PermissionError, match="失败封闭"):
        asyncio.run(mgr_fc.spawn(parent_conversation_id="c", subagent_type="research", prompt="x"))

    mgr = SubagentManager(sandbox=SimpleNamespace(is_fail_closed=False), runner_cb=slow_runner)

    async def scenario():
        # chat_only blocks all
        with pytest.raises(PermissionError, match="纯对话"):
            await mgr.spawn(parent_conversation_id="c1", subagent_type="research", prompt="x", parent_sandbox_mode="chat_only")
        # read_only blocks coder & browser, allows research & reviewer
        with pytest.raises(PermissionError, match="只读"):
            await mgr.spawn(parent_conversation_id="c1", subagent_type="coder", prompt="x", parent_sandbox_mode="read_only")
        with pytest.raises(PermissionError, match="只读"):
            await mgr.spawn(parent_conversation_id="c1", subagent_type="browser", prompt="x", parent_sandbox_mode="read_only")
        # isolated blocks browser
        with pytest.raises(PermissionError, match="隔离"):
            await mgr.spawn(parent_conversation_id="c1", subagent_type="browser", prompt="x", parent_sandbox_mode="isolated")

        # Concurrency cap = MAX_CONCURRENT_SUBAGENTS (3)
        recs = []
        for idx in range(MAX_CONCURRENT_SUBAGENTS):
            recs.append(await mgr.spawn(
                parent_conversation_id="c-cap",
                subagent_type="research" if idx % 2 == 0 else "reviewer",
                prompt=f"task {idx}",
                parent_sandbox_mode="read_only",
                wait=False,
            ))
        with pytest.raises(RuntimeError, match="上限"):
            await mgr.spawn(
                parent_conversation_id="c-cap",
                subagent_type="research",
                prompt="task overflow",
                parent_sandbox_mode="read_only",
                wait=False,
            )

        # Cascade cancel stops all running children for conversation
        killed = await mgr.cancel_for_conversation("c-cap")
        assert killed == MAX_CONCURRENT_SUBAGENTS
        for r in recs:
            assert r.status == "cancelled"

    asyncio.run(scenario())


# ─── Phase 1 + 2 + 4: ToolRegistry, REST API, MCP bridge & Output Archiving ─


def test_tool_registry_browser_subagent_and_large_output_archive(tmp_path) -> None:
    from contextvars import ContextVar

    saved = dict(get_runtime_services())
    req_var: ContextVar[ChatRequest | None] = ContextVar("test_req_var", default=None)
    big_text = "PAGE_CONTENT_LINE_" * 500  # > 6000 chars to exercise OutputLogs archiving
    fake_browser = FakeBrowser(text=big_text)

    async def quick_runner(rec, combined_prompt: str, parent_request):
        return {"response": f"subagent-ok:{rec.subagent_type}:{rec.prompt}", "status": "completed"}

    mgr = SubagentManager(
        sandbox=SimpleNamespace(is_fail_closed=False),
        browser=fake_browser,
        runner_cb=quick_runner,
    )
    register_runtime_services(
        browser=fake_browser,
        subagents=mgr,
        sandbox=SimpleNamespace(is_fail_closed=False, get_mode=lambda cid, **kw: "workspace"),
        active_request_var=req_var,
    )

    async def scenario():
        req = ChatRequest(
            conversation_id="unified-test",
            message="check app",
            mode="agent",
            sandbox_mode="workspace",
            folder_path=str(tmp_path),
        )
        p_tok = project_root.set(str(tmp_path))
        r_tok = req_var.set(req)
        reg = ToolRegistry(target="http://127.0.0.1/", scope=Scope.from_file(None, allow_private_networks=True), terminal_session_id="unified-test")
        try:
            # 1. Project validator accepts new browser & subagent tools
            validate_project_action({"tool": "browser_open", "reason": "open local app", "url": "http://127.0.0.1:3000"})
            validate_project_action({"tool": "terminal_start", "reason": "start dev server", "command": "python3 -m http.server", "daemon": True})
            validate_project_action({"tool": "invoke_subagent", "reason": "research repo", "subagent_type": "research", "prompt": "find entrypoints"})

            # 2. Browser open + click + type + scroll + screenshot + large snapshot archiving
            res_open = await reg.execute(Action(tool="browser_open", reason="open dev server", url="http://127.0.0.1:3000/dashboard"))
            assert res_open.ok
            assert res_open.metadata.get("open_browser") is True
            assert res_open.metadata.get("log_id")  # > 6000 chars archived automatically!
            assert "tool_output_read" in res_open.output

            # Archived browser snapshot is readable via tool_output_read
            res_log = await reg.execute(Action(tool="tool_output_read", reason="read archived snapshot", log_id=res_open.metadata["log_id"], offset=0))
            assert res_log.ok and "PAGE_CONTENT_LINE_" in res_log.output

            res_click = await reg.execute(Action(tool="browser_click", reason="click submit", ref=1, label="Submit"))
            assert res_click.ok and "Submit" in res_click.output

            res_type = await reg.execute(Action(tool="browser_type", reason="type query", ref=2, text="ccode", submit=True))
            assert res_type.ok and "submit=True" in res_type.output

            res_scroll = await reg.execute(Action(tool="browser_scroll", reason="scroll page", direction="down", amount=600))
            assert res_scroll.ok and "600px" in res_scroll.output

            res_shot = await reg.execute(Action(tool="browser_screenshot", reason="take screenshot"))
            assert res_shot.ok and "/api/browser/screenshots/" in res_shot.output

            # 3. Subagent invoke + status + kill
            res_sub = await reg.execute(Action(
                tool="invoke_subagent",
                reason="inspect codebase",
                subagent_type="research",
                prompt="list API routes",
                wait=True,
            ))
            assert res_sub.ok
            sid = res_sub.metadata["subagent_id"]
            assert "subagent-ok:research" in res_sub.output

            res_st = await reg.execute(Action(tool="subagent_status", reason="check subagent", subagent_id=sid))
            assert res_st.ok and sid in res_st.output

            # 4. Plan mode rejects coder subagent and mutating browser_click
            req_var.set(req.model_copy(update={"mode": "plan"}))
            blocked_coder = await reg.execute(Action(tool="invoke_subagent", reason="try edit", subagent_type="coder", prompt="edit"))
            assert not blocked_coder.ok and "规划模式" in blocked_coder.output
            blocked_click = await reg.execute(Action(tool="browser_click", reason="try click", ref=1))
            assert not blocked_click.ok and "只读" in blocked_click.output
            # Read-only browser_snapshot still works in plan mode
            allowed_snap = await reg.execute(Action(tool="browser_snapshot", reason="read page"))
            assert allowed_snap.ok
        finally:
            await reg.close()
            req_var.reset(r_tok)
            project_root.reset(p_tok)
            register_runtime_services(**saved)

    asyncio.run(scenario())


def test_mcp_server_exposes_browser_and_subagent_tools() -> None:
    saved = dict(get_runtime_services())
    fake_browser = FakeBrowser(text="MCP Visible Text")
    mgr = SubagentManager(sandbox=SimpleNamespace(is_fail_closed=False), browser=fake_browser)
    register_runtime_services(
        browser=fake_browser,
        subagents=mgr,
        sandbox=SimpleNamespace(is_fail_closed=False, get_mode=lambda cid, **kw: "workspace"),
    )
    try:
        server = CCodeMcpServer()
        names = {t["name"] for t in server.tool_list()}
        for expected in ("browser_open", "browser_snapshot", "browser_click", "browser_type",
                         "browser_scroll", "browser_screenshot", "invoke_subagent", "subagent_status", "kill_subagent"):
            assert expected in names

        snap_out = asyncio.run(server.call_tool("browser_snapshot", {}))
        assert "MCP Visible Text" in snap_out and not snap_out.startswith("error:")

        sa_out = asyncio.run(server.call_tool("subagent_status", {}))
        assert "尚未创建任何子代理" in sa_out
    finally:
        register_runtime_services(**saved)


def test_host_tools_expose_bg_terminal_and_deterministic_schema_order() -> None:
    reg = ToolRegistry(target="http://127.0.0.1/", scope=Scope.from_file(None, allow_private_networks=True))
    descs = reg.descriptions()
    asyncio.run(reg.close())

    # Phase 1.2: background terminal tools exposed for ordinary file/dev/server requests (no "后台" keyword needed)
    selected_files = _select_host_tools(ChatRequest(message="列出当前目录的文件并运行服务"), descs, host_machine_query=False)
    names_files = [d["tool"] for d in selected_files]
    assert "terminal_start" in names_files
    assert "terminal_logs" in names_files
    assert "terminal_stop" in names_files
    assert names_files == sorted(names_files)  # deterministic order

    # Phase 4.1: _tool_schemas produces byte-identical JSON regardless of input order
    s1 = json.dumps(_tool_schemas(descs), sort_keys=False)
    s2 = json.dumps(_tool_schemas(list(reversed(descs))), sort_keys=False)
    assert s1 == s2


def test_web_subagent_rest_endpoints_and_mixed_turn_unification(tmp_path, monkeypatch) -> None:
    from ccode import web

    client = TestClient(web.app)

    # REST GET /api/subagents works cleanly
    resp = client.get("/api/subagents")
    assert resp.status_code == 200
    body = resp.json()
    assert "subagents" in body and set(body["roles"]) == {"research", "browser", "coder", "reviewer"}

    # Phase 1.1: Mixed project + browser turn on API provider enters unified _chat_turn, NOT single-track _browser_turn
    browser_turn_called = False
    seen_system_prompts: list[str] = []
    seen_last_users: list[str] = []

    async def fake_browser_turn(*_a, **_kw):
        nonlocal browser_turn_called
        browser_turn_called = True
        return {"response": "wrong track", "steps": []}

    class UnifiedFakeModel:
        async def chat_tools(self, messages, tools, **_kw):
            seen_system_prompts.append(str(messages[0]["content"]))
            seen_last_users.append(str(messages[-1]["content"]))
            tool_names = [t["function"]["name"] for t in tools]
            assert "browser_open" in tool_names
            assert "terminal_start" in tool_names
            assert "invoke_subagent" in tool_names
            assert tool_names == sorted(tool_names)
            return {"content": "已统一规划并验证完成。", "tool_calls": []}

    monkeypatch.setattr(web, "_browser_turn", fake_browser_turn)
    monkeypatch.setattr(web, "create_llm", lambda **kw: UnifiedFakeModel())

    # Simulate active browser URL changing between two turns — system prompt prefix must stay byte-identical!
    fake_br = FakeBrowser()
    saved = dict(get_runtime_services())
    register_runtime_services(browser=fake_br)
    try:
        r1 = asyncio.run(web.chat(ChatRequest(
            message="启动服务并用内建浏览器打开 http://127.0.0.1:3000 检查页面",
            conversation_id="mixed-unified-1",
            folder_path=str(tmp_path),
            provider="openai",
            model="gpt-4o",
            api_key="sk-test",
            use_tools=True,
        )))
        assert not browser_turn_called
        assert "已统一规划" in r1["response"]
        assert "http://127.0.0.1:3000/" in seen_last_users[0]
        assert "http://127.0.0.1:3000/" not in seen_system_prompts[0]

        fake_br._url = "http://127.0.0.1:3000/settings"
        r2 = asyncio.run(web.chat(ChatRequest(
            message="再用内建浏览器检查 http://127.0.0.1:3000/settings",
            conversation_id="mixed-unified-1",
            folder_path=str(tmp_path),
            provider="openai",
            model="gpt-4o",
            api_key="sk-test",
            use_tools=True,
        )))
        assert not browser_turn_called
        assert seen_system_prompts[0] == seen_system_prompts[1]
        assert "http://127.0.0.1:3000/settings" in seen_last_users[1]
    finally:
        register_runtime_services(**saved)


def test_cli_local_mcp_auto_bridge_and_subagent_spawn_endpoint(tmp_path) -> None:
    from ccode import antigravity, codex_provider, web
    from ccode.mcp import active_local_mcp_url, set_local_mcp_url

    prev_url = active_local_mcp_url()
    try:
        # Non-loopback URLs are rejected
        set_local_mcp_url("https://evil.example.com/mcp")
        assert active_local_mcp_url() == prev_url

        # Loopback URL auto-configures Codex CLI flags & Antigravity mcp_config.json
        set_local_mcp_url("http://127.0.0.1:8765/mcp")
        assert active_local_mcp_url() == "http://127.0.0.1:8765/mcp"
        assert codex_provider._local_mcp_cli_args() == ["-c", 'mcp_servers.ccode.url="http://127.0.0.1:8765/mcp"']

        agy_cfg = antigravity._sync_local_mcp_config(tmp_path)
        assert agy_cfg is not None and agy_cfg.is_file()
        parsed = json.loads(agy_cfg.read_text(encoding="utf-8"))
        assert parsed["mcpServers"]["ccode"] == {"disabled": False, "serverUrl": "http://127.0.0.1:8765/mcp"}

        # Subagent panel REST spawn + get + kill roundtrip
        orig_runner = web.subagents._runner_cb

        async def _fast_runner(rec, combined_prompt: str, parent_request):
            await asyncio.sleep(0.05)
            return {"response": f"panel-ok:{rec.subagent_type}", "status": "completed"}

        web.subagents.set_hooks(runner_cb=_fast_runner)
        try:
            client = TestClient(web.app)
            spawn_resp = client.post("/api/subagents/spawn", json={
                "conversation_id": "panel-spawn-test",
                "subagent_type": "research",
                "prompt": "inspect routes",
                "sandbox_mode": "workspace",
            })
            assert spawn_resp.status_code == 200
            sid = spawn_resp.json()["subagent_id"]
            assert sid.startswith("sa-")

            get_resp = client.get(f"/api/subagents/{sid}")
            assert get_resp.status_code == 200 and get_resp.json()["subagent_id"] == sid

            kill_resp = client.post(f"/api/subagents/{sid}/kill")
            assert kill_resp.status_code == 200 and kill_resp.json()["ok"] is True
        finally:
            web.subagents.set_hooks(runner_cb=orig_runner)
    finally:
        set_local_mcp_url(prev_url)

