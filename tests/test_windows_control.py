"""Windows terminal multi-shell, desktop control tools, and API integration tests."""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows-only tests")


def _run(coro):
    return asyncio.run(coro)


def test_windows_terminal_powershell_and_cmd_utf8_and_cwd(tmp_path: Path) -> None:
    from ccode.terminal import TerminalSession

    sub = tmp_path / "子目录"
    sub.mkdir()

    # PowerShell UTF-8 & cwd persistence
    t_ps = TerminalSession(cwd=str(tmp_path), policy="trust", shell="powershell")
    r1 = _run(t_ps.run("Write-Output '你好Windows控制台'", source="user"))
    assert r1["ok"] is True
    assert "你好Windows控制台" in r1["output"]
    assert r1["exit_code"] == 0

    r2 = _run(t_ps.run("Set-Location '子目录'", source="user"))
    assert r2["ok"] is True
    assert Path(r2["cwd"]).resolve() == sub.resolve()

    # Switch to CMD and verify UTF-8, cwd persistence, `!` literal, and non-zero exit code
    assert t_ps.set_shell("cmd") == "cmd"
    r3 = _run(t_ps.run("echo cmd-ok-中文!", source="user"))
    assert r3["ok"] is True
    assert "cmd-ok-中文!" in r3["output"]

    r_cd = _run(t_ps.run("cd /d ..", source="user"))
    assert r_cd["ok"] is True
    assert Path(r_cd["cwd"]).resolve() == tmp_path.resolve()

    r_fail = _run(t_ps.run("dir nonexistent_ccode_file_987654321 2>nul", source="user"))
    assert r_fail["ok"] is False
    assert r_fail["exit_code"] != 0

    r4 = _run(t_ps.run("exit /b 5", source="user"))
    assert r4["ok"] is False
    assert r4["exit_code"] == 5


def test_windows_validation_commands_and_folder_paths(tmp_path: Path) -> None:
    from ccode.folders import read_folder
    from ccode.project_validation import validation_commands

    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "hello.py").write_text("print('hi')\n", encoding="utf-8")
    (tmp_path / "package.json").write_text('{"scripts": {"test": "vitest run"}}', encoding="utf-8")

    cmds = validation_commands(tmp_path)
    assert cmds and "Set-Location -LiteralPath" in cmds[0]
    assert "&&" not in cmds[0]
    assert "$env:CI='1'" in cmds[0]

    folder_res = read_folder(str(tmp_path))
    entry_paths = {e["path"] for e in folder_res["entries"]}
    assert "sub/" in entry_paths
    assert "sub/hello.py" in entry_paths
    assert all("\\" not in p for p in entry_paths)


def test_windows_terminal_policy_guardrails() -> None:
    from ccode.terminal import TerminalSession

    t = TerminalSession(policy="safe")
    verdict, _ = t.classify("format C: /fs:NTFS")
    assert verdict == "blocked"
    verdict, _ = t.classify("Stop-Computer -Force")
    assert verdict == "blocked"
    verdict, _ = t.classify("taskkill /F /PID 99999")
    assert verdict == "approval"
    verdict, _ = t.classify("winget install Git.Git")
    assert verdict == "approval"


def test_windows_control_tools_and_registry(tmp_path: Path) -> None:
    from ccode.scope import Scope
    from ccode.tools import Action, ToolRegistry
    from ccode.windows_tools import (
        capture_screenshot,
        clipboard_get,
        clipboard_set,
        get_system_overview,
        kill_process,
        list_processes,
        list_windows,
    )

    info = get_system_overview()
    assert info["cpu_cores"] >= 1
    assert info["memory"]["total_gb"] > 0
    assert isinstance(info["drives"], list) and len(info["drives"]) >= 1
    net = info["network"]
    assert isinstance(net, dict)
    assert {"rx_kbps", "tx_kbps", "rx_mb", "tx_mb"} <= set(net.keys())
    assert net["rx_kbps"] >= 0 and net["tx_kbps"] >= 0

    wins = list_windows()
    assert isinstance(wins, list)

    procs = list_processes(limit=10)
    assert len(procs) >= 1
    assert "pid" in procs[0] and "name" in procs[0]

    # Protected system process must be refused
    denied = kill_process(pid=4)
    assert denied["ok"] is False
    denied_name = kill_process(name="lsass.exe")
    assert denied_name["ok"] is False

    # Screenshot creates a real PNG file
    shot = capture_screenshot(tmp_path)
    assert shot["ok"] is True
    shot_path = Path(shot["path"])
    assert shot_path.is_file()
    assert shot_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    # Clipboard round-trip preserving original content (skip gracefully if desktop clipboard is locked)
    original_clip = None
    try:
        original_clip = clipboard_get()
        clipboard_set("ccode-windows-测试-123")
        assert clipboard_get() == "ccode-windows-测试-123"
    except RuntimeError:
        pass
    finally:
        if original_clip is not None:
            try:
                clipboard_set(original_clip)
            except Exception:
                pass

    # ToolRegistry exposes and executes win_* tools
    reg = ToolRegistry(target="http://127.0.0.1:8080", scope=Scope("http://127.0.0.1:8080"))
    names = {d["tool"] for d in reg.descriptions()}
    assert {"win_system_info", "win_window_list", "win_window_control", "win_process_list", "win_screenshot", "win_clipboard"} <= names

    res = _run(reg.execute(Action(tool="win_system_info", reason="check windows host")))
    assert res.ok is True
    assert "CPU" in res.output and "内存" in res.output
    ov = get_system_overview()
    assert "cpu_model" in ov and isinstance(ov["gpus"], list)
    if ov["cpu_model"]:
        assert ov["cpu_model"] in res.output
    if ov["gpus"]:
        assert "GPU" in res.output


def test_windows_control_http_api_and_static_assets() -> None:
    from fastapi.testclient import TestClient
    from ccode.web import app

    with TestClient(app) as client:
        r_ov = client.get("/api/windows/overview")
        assert r_ov.status_code == 200
        data = r_ov.json()
        assert data["supported"] is True
        assert data["system"]["cpu_cores"] >= 1

        r_sh = client.post("/api/terminal/shell", json={"shell": "cmd", "session_id": "win-test-sess"})
        assert r_sh.status_code == 200
        assert r_sh.json()["shell"] == "cmd"

        r_css = client.get("/static/win-ui.css")
        assert r_css.status_code == 200
        assert "wcc-modal" in r_css.text
        assert ".harness-pending[hidden]" in r_css.text

        r_js = client.get("/static/win-control.js")
        assert r_js.status_code == 200
        assert "ccodeWinControl" in r_js.text

        r_vt = client.get("/static/vt-screen.js")
        assert r_vt.status_code == 200
        assert "CcodeVtScreen" in r_vt.text

        r_idx = client.get("/")
        assert r_idx.status_code == 200
        assert "/static/win-ui.css?v=" in r_idx.text
        assert "/static/vt-screen.js?v=" in r_idx.text
        assert "/static/win-control.js?v=" in r_idx.text

        # Process detail endpoint for current Python process
        r_det = client.get(f"/api/windows/process-detail?pid={os.getpid()}")
        assert r_det.status_code == 200
        det = r_det.json()
        assert det["ok"] is True
        assert det["pid"] == os.getpid()
        assert det["path"].lower().endswith(".exe")
        assert det["working_set_mb"] > 0


def test_windows_conpty_interactive_echo(tmp_path: Path) -> None:
    from ccode.win_pty import WindowsConPty, conpty_supported

    assert conpty_supported() is True
    pty = WindowsConPty(cwd=tmp_path, shell="cmd", cols=80, rows=20)
    try:
        assert pty.pid > 0
        assert pty.resize(100, 30) is True
        assert pty.write(b"echo CONPTY_OK_123\r\nexit\r\n") is True
        chunks: list[bytes] = []
        for _ in range(30):
            chunk = pty.read_chunk(4096)
            if not chunk:
                break
            chunks.append(chunk)
            if b"CONPTY_OK_123" in b"".join(chunks):
                break
        combined = b"".join(chunks).decode("utf-8", errors="replace")
        assert "CONPTY_OK_123" in combined
    finally:
        pty.close()
