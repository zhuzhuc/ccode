"""macOS desktop control tools, POSIX PTY, multi-shell terminal, and unified UI parity tests."""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="macOS-only tests")


def _run(coro):
    return asyncio.run(coro)


def test_macos_terminal_shells_and_cwd(tmp_path: Path) -> None:
    from ccode.terminal import TerminalSession

    sub = tmp_path / "子目录"
    sub.mkdir()

    term = TerminalSession(cwd=str(tmp_path), policy="trust", shell="zsh")
    state = term.state()
    assert state["platform"] == "darwin"
    assert state["pty"] is True
    assert "zsh" in state["shells"] and "sh" in state["shells"]

    r1 = _run(term.run("printf '你好macOS控制台'", source="user"))
    assert r1["ok"] is True
    assert "你好macOS控制台" in r1["output"]
    assert r1["exit_code"] == 0

    r2 = _run(term.run("cd '子目录'", source="user"))
    assert r2["ok"] is True
    assert Path(r2["cwd"]).resolve() == sub.resolve()

    assert term.set_shell("sh") == "sh"
    r3 = _run(term.run("echo sh-ok-中文", source="user"))
    assert r3["ok"] is True
    assert "sh-ok-中文" in r3["output"]


def test_macos_control_tools_and_registry() -> None:
    from ccode.macos_tools import (
        format_system_overview,
        get_process_detail,
        get_system_overview,
        kill_process,
        list_processes,
    )
    from ccode.scope import Scope
    from ccode.tools import Action, ToolRegistry

    info = get_system_overview()
    assert info["cpu_cores"] >= 1
    assert info["memory"]["total_gb"] > 0
    assert isinstance(info["drives"], list) and len(info["drives"]) >= 1
    net = info["network"]
    assert {"rx_kbps", "tx_kbps", "rx_mb", "tx_mb"} <= set(net.keys())
    assert net["rx_kbps"] >= 0 and net["tx_kbps"] >= 0
    summary = format_system_overview(info)
    assert "CPU" in summary and "内存" in summary

    procs = list_processes(limit=15)
    assert len(procs) >= 1
    assert "pid" in procs[0] and "name" in procs[0]

    det = get_process_detail(os.getpid())
    assert det["ok"] is True
    assert det["pid"] == os.getpid()
    assert det["working_set_mb"] > 0

    # Protected processes must be refused
    assert kill_process(pid=1)["ok"] is False
    assert kill_process(pid=os.getpid())["ok"] is False
    assert kill_process(name="launchd")["ok"] is False
    assert kill_process(name="WindowServer")["ok"] is False

    # ToolRegistry exposes and executes mac_* tools
    reg = ToolRegistry(target="http://127.0.0.1:8080", scope=Scope("http://127.0.0.1:8080"))
    names = {d["tool"] for d in reg.descriptions()}
    assert {
        "mac_system_info",
        "mac_window_list",
        "mac_window_control",
        "mac_process_list",
        "mac_screenshot",
        "mac_clipboard",
        "mac_network_services",
    } <= names

    res = _run(reg.execute(Action(tool="mac_system_info", reason="check macOS host")))
    assert res.ok is True
    assert "CPU" in res.output and "内存" in res.output


def test_macos_http_api_and_unified_static_assets() -> None:
    from fastapi.testclient import TestClient
    from ccode.web import app

    with TestClient(app) as client:
        r_ov = client.get("/api/windows/overview")
        assert r_ov.status_code == 200
        data = r_ov.json()
        assert data["supported"] is True
        assert data["platform"] == "macos"
        assert data["system"]["cpu_cores"] >= 1

        r_sh = client.post("/api/terminal/shell", json={"shell": "sh", "session_id": "mac-test-sess"})
        assert r_sh.status_code == 200
        assert r_sh.json()["shell"] == "sh"

        r_det = client.get(f"/api/windows/process-detail?pid={os.getpid()}")
        assert r_det.status_code == 200
        det = r_det.json()
        assert det["ok"] is True
        assert det["pid"] == os.getpid()

        r_styles = client.get("/static/styles.css")
        assert r_styles.status_code == 200
        # Unified topbar must remain visible on macOS client (no display: none)
        assert "html.mac-client .topbar { display: none; }" not in r_styles.text

        r_win_css = client.get("/static/win-ui.css")
        assert r_win_css.status_code == 200
        assert "html.mac-client body .app .topbar" in r_win_css.text

        r_js = client.get("/static/win-control.js")
        assert r_js.status_code == 200
        assert "isMacPlatform" in r_js.text
        assert "macOS 桌面与系统集成" in r_js.text

        r_idx = client.get("/")
        assert r_idx.status_code == 200
        assert 'value="zsh"' in r_idx.text
        assert "data-qcmd-mac=" in r_idx.text


def test_posix_pty_interactive_echo(tmp_path: Path) -> None:
    from ccode.posix_pty import PosixPty, posix_pty_supported

    assert posix_pty_supported() is True
    pty = PosixPty(cwd=tmp_path, shell="sh", cols=80, rows=20)
    try:
        assert pty.pid > 0
        assert pty.resize(100, 30) is True
        assert pty.write(b"echo POSIX_PTY_OK_123\nexit\n") is True
        chunks: list[bytes] = []
        for _ in range(40):
            chunk = pty.read_chunk(4096)
            if not chunk:
                break
            chunks.append(chunk)
            if b"POSIX_PTY_OK_123" in b"".join(chunks):
                break
        combined = b"".join(chunks).decode("utf-8", errors="replace")
        assert "POSIX_PTY_OK_123" in combined
    finally:
        pty.close()


def test_ollama_streaming_404_reads_body_without_response_not_read(monkeypatch) -> None:
    """Streaming HTTP 404 from Ollama must call aread() and surface model-not-found cleanly."""
    import httpx
    from ccode import llm

    class _FakeStreamResponse:
        status_code = 404
        headers = {"content-type": "application/json"}
        request = httpx.Request("POST", "http://127.0.0.1:11434/api/chat")

        def __init__(self) -> None:
            self._read = False

        @property
        def text(self) -> str:
            if not self._read:
                raise httpx.ResponseNotRead()
            return '{"error":"model \'missing:latest\' not found"}'

        async def aread(self) -> bytes:
            self._read = True
            return b'{"error":"model \'missing:latest\' not found"}'

        def raise_for_status(self) -> None:
            raise httpx.HTTPStatusError("404 Not Found", request=self.request, response=self)  # type: ignore[arg-type]

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    class _FakeClient:
        def stream(self, *args, **kwargs):
            return _FakeStreamResponse()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(llm, "make_client", lambda *a, **kw: _FakeClient())
    provider = llm.OllamaProvider(model="missing:latest", base_url="http://127.0.0.1:11434", provider_id="ollama")

    async def _run_chat_stream():
        async for _ in provider.stream_chat_tools([{"role": "user", "content": "hi"}], []):
            pass

    async def _run_text_stream():
        async for _ in provider.stream_text("hi"):
            pass

    with pytest.raises(llm.LlmError) as exc1:
        _run(_run_chat_stream())
    assert "未找到该模型" in str(exc1.value)
    assert "missing:latest" in str(exc1.value)

    with pytest.raises(llm.LlmError) as exc2:
        _run(_run_text_stream())
    assert "未找到该模型" in str(exc2.value)


def test_task_studio_excludes_internal_sqlite_and_runtime_noise(tmp_path):
    from ccode import task_studio

    assert task_studio.excluded_name("cyberfox_runs/_studio.sqlite3-wal")
    assert task_studio.excluded_name("cyberfox_runs/_studio.sqlite3-shm")
    assert task_studio.excluded_name("app.db-wal")
    assert task_studio.excluded_name(".DS_Store")
    assert task_studio.excluded_name("server-port.json")
    assert not task_studio.excluded_name("src/main.py")

    (tmp_path / "cyberfox_runs").mkdir()
    (tmp_path / "cyberfox_runs" / "_studio.sqlite3-wal").write_bytes(b"wal")
    (tmp_path / ".DS_Store").write_bytes(b"ds")
    (tmp_path / "app.py").write_text("print('hi')\n", encoding="utf-8")

    snap, _skipped = task_studio.snapshot(tmp_path)
    assert "app.py" in snap
    assert not any("sqlite" in k or ".DS_Store" in k or "cyberfox_runs" in k for k in snap)


def test_conversation_flow_ungrounded_host_query_and_stream_reset(tmp_path, monkeypatch):
    from ccode import chat_agent, chat_support, web

    # 1. Normal bulleted explanations without tool calls must NOT be falsely rejected.
    bulleted = "1. 检查改动：\n- 确认修改\n- 运行测试\n- 提交变更"
    assert chat_support._looks_ungrounded(bulleted, []) is False
    assert chat_support._looks_ungrounded(bulleted, [{"tool": "mac_system_info", "output": "macOS 15 arm64 16GB RAM " * 10}]) is False
    # Only obvious fabricated placeholder lists after a data-less call trigger it.
    assert chat_support._looks_ungrounded("- 文件1\n- 文件2\n- 文件3", [{"tool": "terminal_list", "output": "cwd /tmp"}]) is True

    # 2. Pure greeting with an attached folder must NOT auto-run host_folder_read.
    (tmp_path / "hello.py").write_text("print(1)\n", encoding="utf-8")

    class GreetLlm:
        async def complete_text(self, prompt):
            return "你好！有什么我可以帮你的？"

    monkeypatch.setattr(web, "create_llm", lambda **kw: GreetLlm())
    greet_res = _run(web.chat(web.ChatRequest(message="你好", folder_path=str(tmp_path), model="fake")))
    assert greet_res["tool_calls"] == 0
    assert greet_res["steps"] == []

    # 3. Asking for machine specs even with an attached folder calls mac_system_info/host_info,
    #    NOT host_folder_read or ls ~/Desktop.
    class SpecStreamLlm:
        def __init__(self):
            self.calls = 0

        async def chat_tools(self, messages, schemas):
            return {"content": "本机系统信息已整理。", "tool_calls": []}

        async def stream_chat_tools(self, messages, schemas):
            self.calls += 1
            if self.calls == 1:
                # First round streams prose first, then raw JSON tool call;
                # backend must emit {"reset": True} so neither prose nor JSON leaks.
                yield {"delta": "好的，我先检查：\n"}
                yield {"delta": '```json\n{"tool": "host_info", "reason": "extra"}\n```'}
            else:
                yield {"delta": "你的本机配置如下：macOS arm64 (Darwin)，处理器 Apple Silicon，已完成本机信息采集。"}

    monkeypatch.setattr(web, "create_llm", lambda **kw: SpecStreamLlm())
    cid = "host-spec-flow-test"
    spec_res = _run(web.chat(web.ChatRequest(
        conversation_id=cid,
        message="读取我本机的配置",
        folder_path=str(tmp_path),
        model="fake",
        stream=True,
    )))
    tool_names = [s.get("tool") for s in spec_res["steps"] if s.get("type") != "think"]
    assert "host_folder_read" not in tool_names
    assert any(t in {"mac_system_info", "win_system_info", "host_info"} for t in tool_names)
    assert "Apple Silicon" in spec_res["response"]
    deltas = chat_support._chat_progress[cid].get("deltas", [])
    assert {"reset": True} in deltas
    assert deltas[-1] == "你的本机配置如下：macOS arm64 (Darwin)，处理器 Apple Silicon，已完成本机信息采集。"


def test_mentioned_project_file_line_range_extracts_exact_slice(tmp_path):
    from ccode.chat_agent import _load_mentioned_project_files

    target = tmp_path / "src" / "demo.py"
    target.parent.mkdir(parents=True)
    target.write_text("\n".join(f"line_{i} = {i}" for i in range(1, 51)) + "\n", encoding="utf-8")

    loaded = _load_mentioned_project_files(str(tmp_path), "请帮我优化 @src/demo.py#L12-L15 这几行")
    assert len(loaded) == 1
    tag, body = loaded[0]
    assert tag == "src/demo.py#L12-L15"
    assert ">12: line_12 = 12" in body
    assert ">15: line_15 = 15" in body
    assert "line_1 = 1" not in body
    assert "line_40 = 40" not in body


def test_perf_scoped_telemetry_implicit_home_snapshot_and_code_first_token_streaming(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from ccode import chat_support, macos_tools, task_studio, web
    from ccode.api_models import ChatRequest

    # 1. Scoped telemetry endpoint must never invoke slow list_windows / list_processes.
    monkeypatch.setattr(macos_tools, "list_windows", lambda *a, **k: pytest.fail("telemetry scope must not list windows"))
    monkeypatch.setattr(macos_tools, "list_processes", lambda *a, **k: pytest.fail("telemetry scope must not list processes"))
    with TestClient(web.app) as client:
        r = client.get("/api/windows/overview?scope=telemetry")
        assert r.status_code == 200
        body = r.json()
        assert body["supported"] is True and body["scope"] == "telemetry"
        assert body["system"]["memory"]["total_gb"] > 0
        assert "windows" not in body and "processes" not in body

    # 2. TaskStudio must skip snapshotting implicit Home directory and skip persisting streaming 'reasoning' events.
    monkeypatch.setattr(task_studio, "snapshot", lambda *_: pytest.fail("implicit home dir must not be snapshotted"))
    st = task_studio.TaskStudio(tmp_path / "perf.db")
    tid = st.start(ChatRequest(message="解释快排", use_tools=True, model="fake"), Path.home())
    assert st.get_meta(tid)["snapshot_enabled"] is False
    st.event(tid, {"type": "reasoning", "output": "thinking..."})
    with st.db() as db:
        rows = db.execute("SELECT body FROM events WHERE task_id=?", (tid,)).fetchall()
    assert len(rows) == 1  # only task_start, never reasoning

    # 3. Code-block answers (```python ...) must stream incrementally from the first tokens instead of buffering whole reply.
    class CodeStreamLlm:
        async def stream_text(self, prompt):
            yield "```python\n"
            yield "print(1)\n"
            yield "```"

    monkeypatch.setattr(web, "create_llm", lambda **kw: CodeStreamLlm())
    cid = "ttft-code-stream"
    res = _run(web.chat(ChatRequest(
        conversation_id=cid, message="写一段 python 打印 1", use_tools=False, model="fake", stream=True,
    )))
    deltas = chat_support._chat_progress[cid].get("deltas", [])
    assert len(deltas) >= 2, f"Expected incremental streaming deltas, got: {deltas!r}"
    assert "```python" in deltas[0]
    assert "print(1)" in res["response"]


def test_session_permission_grants_terminal_prefix_memory_and_macos_tcc(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from ccode import chat_support, macos_tools, web
    from ccode.api_models import ChatRequest
    from ccode.terminal import TerminalSession

    # 1. Read permission: remember=True auto-approves subsequent reads in SAME conversation only, revocable cleanly.
    web._read_session_grants.clear()
    cid_a = "perm-grant-a"
    cid_b = "perm-grant-b"
    req_a = ChatRequest(conversation_id=cid_a, message="看看桌面", provider="codex", model="gpt-5.4", stream=True)
    req_b = ChatRequest(conversation_id=cid_b, message="看看桌面", provider="codex", model="gpt-5.4", stream=True)

    async def flow():
        seen_events = []
        orig_delta = web._progress_delta

        def spy_delta(cid, payload):
            seen_events.append((cid, payload))
            orig_delta(cid, payload)
            if isinstance(payload, dict) and payload.get("readApproval"):
                asyncio.create_task(web.read_decision(web.ReadDecision(
                    token=payload["readApproval"], allow=True, remember=(cid == cid_a),
                )))

        monkeypatch.setattr(web, "_progress_delta", spy_delta)
        # First call prompts and remembers for cid_a
        assert await web.approve_read(req_a, "Desktop") is True
        assert any(isinstance(p, dict) and p.get("readApproval") for c, p in seen_events if c == cid_a)
        seen_events.clear()
        # Second call in cid_a auto-approves without prompting
        assert await web.approve_read(req_a, "Desktop") is True
        assert any(isinstance(p, dict) and p.get("readAutoApproved") for c, p in seen_events if c == cid_a)
        assert not any(isinstance(p, dict) and p.get("readApproval") for c, p in seen_events if c == cid_a)
        # Different conversation cid_b MUST still prompt (zero cross-chat leak)
        seen_events.clear()
        assert await web.approve_read(req_b, "Desktop") is True
        assert any(isinstance(p, dict) and p.get("readApproval") for c, p in seen_events if c == cid_b)
        # Revoking clears cid_a's grant
        await web.revoke_read_grants(cid_a, web.RevokeReadGrantRequest())
        assert cid_a not in web._read_session_grants

        # session_all scope auto-approves different tools (Desktop -> Documents) in same conversation
        cid_all = "perm-grant-all"
        req_all = ChatRequest(conversation_id=cid_all, message="看看", provider="codex", model="gpt-5.4", stream=True)
        seen_events.clear()

        def spy_delta_all(cid, payload):
            seen_events.append((cid, payload))
            orig_delta(cid, payload)
            if isinstance(payload, dict) and payload.get("readApproval"):
                asyncio.create_task(web.read_decision(web.ReadDecision(
                    token=payload["readApproval"], allow=True, remember=True, scope="session_all",
                )))

        monkeypatch.setattr(web, "_progress_delta", spy_delta_all)
        assert await web.approve_read(req_all, "Desktop") is True
        seen_events.clear()
        assert await web.approve_read(req_all, "Documents") is True
        assert any(isinstance(p, dict) and p.get("readAutoApproved") for c, p in seen_events if c == cid_all)
        perms_resp = await web.chat_permissions(cid_all)
        assert perms_resp["read_all"] is True
        await web.revoke_read_grants(cid_all, web.RevokeReadGrantRequest())

    _run(flow())

    # 2. Terminal prefix memory & refined read-only inspection patterns:
    term = TerminalSession(cwd=str(tmp_path), policy="safe", shell="sh")
    assert term.classify("docker ps")[0] == "allow"
    assert term.classify("kubectl get pods")[0] == "allow"
    assert term.classify("terraform plan")[0] == "allow"
    assert term.classify("docker rm -f c1")[0] == "approval"
    assert term.classify("kubectl delete pod foo")[0] == "approval"
    assert term.classify("terraform apply")[0] == "approval"
    assert term.classify("pip install pytest")[0] == "approval"
    pending = _run(term.run("pip install pytest"))
    assert pending["status"] == "pending"
    approved = term.approve(pending["approval_id"], True, remember=True)
    assert approved["remembered_prefix"] == "pip install"
    assert term.classify("pip install httpx")[0] == "allow"
    assert term.classify("pip install httpx && rm -rf /tmp/foo")[0] == "approval"
    assert term.classify("sudo pip install httpx")[0] == "approval"
    assert term.classify("rm -rf /")[0] == "blocked"
    assert term.revoke_session_grant("pip install") == []
    assert term.classify("pip install httpx")[0] == "approval"

    # 3. macOS TCC permission status & whitelisted open-privacy route.
    perms = macos_tools.get_permissions_status()
    assert perms["supported"] is True
    assert "signing" in perms and isinstance(perms["signing"], dict)
    assert {i["id"] for i in perms["items"]} == {"accessibility", "screen_recording"}
    opened = []
    monkeypatch.setattr(macos_tools, "_run_cmd", lambda args, **kw: (opened.append(args) or (0, "", "")))
    with TestClient(web.app) as client:
        rp = client.get("/api/windows/permissions")
        assert rp.status_code == 200 and rp.json()["supported"] is True
        ro = client.post("/api/windows/open-privacy", json={"pane": "accessibility"})
        assert ro.status_code == 200 and ro.json()["ok"] is True
        assert any("Privacy_Accessibility" in str(cmd) for cmd in opened)
        rbad = client.post("/api/windows/open-privacy", json={"pane": "invalid"})
        assert rbad.status_code == 422




