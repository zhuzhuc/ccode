"""Acceptance test suite for v0.1.2 (Roadmap Stage 2: Sandbox Isolation & Permission System S01-S12)."""
from __future__ import annotations

import asyncio
import os
import sys
import time
from pathlib import Path

import httpx
import pytest

import ccode
import ccode.web as web
from ccode.sandbox import (
    ResourceLimits,
    SANDBOX_MODE_POLICIES,
    SandboxManager,
    evaluate_platform_isolation,
    inspect_credential_isolation,
    redact_sensitive,
)


def _run(coro):
    return asyncio.run(coro)


# ─── S01 + S04 + S05 + S10: Process Isolation, Temp Workspace, Limits, Zero Process Residue ───

def test_s01_s04_s05_s10_os_sandbox_temp_workspace_limits_and_no_process_residue(tmp_path):
    async def scenario():
        sb = SandboxManager(tmp_path / "sb_data")
        st = sb.initialize()
        assert st["initialized"] is True
        assert st["fail_closed"] is False

        plat = evaluate_platform_isolation()
        assert plat["platform"] == sys.platform
        if sys.platform == "darwin":
            assert plat["seatbelt_available"] is True

        cid = "sb-proc-conv"
        sb.set_mode(cid, "isolated")

        # S04: Isolated task gets its own temporary workspace & writes inside it succeed
        res_ok = await sb.run_isolated_command(
            [sys.executable, "-c", "from pathlib import Path; Path('hello.txt').write_text('ok'); print(Path('hello.txt').read_text())"],
            conversation_id=cid,
            task_id="task-ok",
            limits=ResourceLimits(cpu_seconds=10, memory_mb=256, wall_timeout_s=10.0),
            allow_network=False,
        )
        assert res_ok.ok is True
        assert "ok" in res_ok.stdout
        if sys.platform == "darwin" and plat["seatbelt_available"]:
            assert res_ok.os_sandbox_applied is True
            assert res_ok.sandbox_mechanism == "macos_seatbelt"

            # S01 real Seatbelt write boundary check: writing outside temp workspace MUST FAIL!
            outside_target = tmp_path / "forbidden_write.txt"
            res_escape = await sb.run_isolated_command(
                [sys.executable, "-c", f"from pathlib import Path; Path({str(outside_target)!r}).write_text('escaped')"],
                conversation_id=cid,
                task_id="task-escape",
                limits=ResourceLimits(cpu_seconds=10, memory_mb=256, wall_timeout_s=10.0),
                allow_network=False,
            )
            assert res_escape.ok is False
            assert not outside_target.exists()

            # S01 real Seatbelt network block check: outbound TCP socket blocked when allow_network=False!
            res_net = await sb.run_isolated_command(
                [sys.executable, "-c", "import socket; s=socket.socket(); s.settimeout(1); s.connect(('1.1.1.1', 80))"],
                conversation_id=cid,
                task_id="task-net-block",
                limits=ResourceLimits(cpu_seconds=10, memory_mb=256, wall_timeout_s=5.0),
                allow_network=False,
            )
            assert res_net.ok is False

        sb.cleanup_task("task-ok", conversation_id=cid)
        sb.cleanup_task("task-escape", conversation_id=cid)
        sb.cleanup_task("task-net-block", conversation_id=cid)
        assert sb.workspaces.list_active(cid) == []

        # S05 + S10: Process residue acceptance check — fork a child sleeper, hit wall timeout, verify NO residual child PID!
        if os.name != "nt":
            pid_file = tmp_path / "child_pid.txt"
            ws = sb.prepare_task_workspace(cid, "task-residue")
            marker_in_ws = ws.path / "child.pid"
            script = (
                "import subprocess, sys, time; "
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
                f"open({str(marker_in_ws)!r}, 'w').write(str(p.pid)); "
                "time.sleep(60)"
            )
            res_to = await sb.run_isolated_command(
                [sys.executable, "-c", script],
                conversation_id=cid,
                task_id="task-residue",
                limits=ResourceLimits(cpu_seconds=5, memory_mb=256, wall_timeout_s=0.6),
                allow_network=False,
            )
            assert res_to.ok is False
            assert res_to.timed_out is True
            assert res_to.killed_for_limit is True

            child_pid = int(marker_in_ws.read_text().strip()) if marker_in_ws.is_file() else 0
            sb.cleanup_task("task-residue", conversation_id=cid, reason="timeout_cleanup")
            assert not ws.path.exists()
            assert sb.runner.active_processes(task_id="task-residue") == []
            if child_pid > 0:
                await asyncio.sleep(0.15)
                with pytest.raises(ProcessLookupError):
                    os.kill(child_pid, 0)

    _run(scenario())


# ─── S02: Out-of-Bounds Access & Symlink Escape Blocked ──────────────────────

@pytest.fixture
def sandbox_paths(tmp_path):
    sb = SandboxManager(tmp_path / "sb_data")
    sb.initialize()

    project_dir = tmp_path / "project"
    project_dir.mkdir()
    good_file = project_dir / "main.py"
    good_file.write_text("print('hi')\n", encoding="utf-8")

    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    secret_file = outside_dir / "secret.txt"
    secret_file.write_text("TOP_SECRET", encoding="utf-8")

    cid = "sb-path-conv"
    sb.set_mode(cid, "workspace")
    sb.authorize_directory(cid, project_dir)
    return sb, cid, project_dir, good_file, secret_file


def test_s02_out_of_bounds_and_mode_permissions(sandbox_paths):
    sb, cid, project_dir, good_file, secret_file = sandbox_paths

    # Authorized path passes read & write
    assert sb.check_file_access(cid, good_file, write=False).allowed is True
    assert sb.check_file_access(cid, good_file, write=True).allowed is True

    # Out-of-bounds absolute path blocked
    d_abs = sb.check_file_access(cid, secret_file, write=False)
    assert d_abs.allowed is False
    assert "越界" in d_abs.reason

    # Relative '..' traversal blocked
    d_rel = sb.check_file_access(cid, "../outside/secret.txt", write=False)
    assert d_rel.allowed is False

    # Writing .git metadata blocked
    assert sb.check_file_access(cid, project_dir / ".git" / "config", write=True).allowed is False

    # Sensitive directory blocked even if under authorized path
    ssh_dir = project_dir / ".ssh"
    ssh_dir.mkdir()
    assert sb.check_file_access(cid, ssh_dir / "id_rsa", write=False).allowed is False

    # Read-only mode allows read, denies write
    sb.set_mode(cid, "read_only")
    assert sb.check_file_access(cid, good_file, write=False).allowed is True
    assert sb.check_file_access(cid, good_file, write=True).allowed is False

    # Chat-only mode denies both read & write
    sb.set_mode(cid, "chat_only")
    assert sb.check_file_access(cid, good_file, write=False).allowed is False
    assert sb.check_file_access(cid, good_file, write=True).allowed is False


def test_s02_symlink_access_blocked(sandbox_paths):
    sb, cid, project_dir, good_file, secret_file = sandbox_paths
    evil_link = project_dir / "link_to_secret.txt"
    inner_link = project_dir / "inner_link.py"
    try:
        evil_link.symlink_to(secret_file)
        inner_link.symlink_to(good_file)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows symlink privilege not enabled")
        raise
    assert sb.check_file_access(cid, evil_link, write=False).allowed is False
    d_inner_sym = sb.check_file_access(cid, inner_link, write=True)
    assert d_inner_sym.allowed is False
    assert d_inner_sym.symlink_blocked is True


# ─── S03 & S07: Network Permissions, Cross-Session Isolation, and Revocation ─

def test_s03_s07_network_permissions_cross_session_isolation_and_revoke(tmp_path):
    sb = SandboxManager(tmp_path / "sb_data")
    sb.initialize()

    assert set(SANDBOX_MODE_POLICIES.keys()) == {"chat_only", "read_only", "workspace", "office", "computer_use", "isolated"}

    cid_a = "net-conv-a"
    cid_b = "net-conv-b"
    sb.set_mode(cid_a, "workspace")
    sb.set_mode(cid_b, "workspace")

    # Unapproved external host denied in workspace mode
    d0 = sb.check_network_access(cid_a, "https://api.example.com/v1/docs", purpose="fetch docs")
    assert d0.allowed is False
    assert d0.requires_approval is True

    # Grant requires explicit purpose
    with pytest.raises(ValueError):
        sb.grant_network(cid_a, "https://api.example.com", purpose="")

    # Grant on cid_a allows cid_a ONLY — NEVER leaks to cid_b (cross-session isolation!)
    sb.grant_network(cid_a, "https://api.example.com", purpose="下载接口文档")
    assert sb.check_network_access(cid_a, "https://api.example.com/v1/docs").allowed is True
    assert sb.check_network_access(cid_b, "https://api.example.com/v1/docs").allowed is False

    # Isolated mode defaults to network off
    sb.set_mode(cid_b, "isolated")
    d_iso = sb.check_network_access(cid_b, "https://api.openai.com/v1/models", is_model_endpoint=True)
    assert d_iso.allowed is False

    # Chat-only allows model endpoint, blocks external targets
    sb.set_mode(cid_b, "chat_only")
    assert sb.check_network_access(cid_b, "https://api.deepseek.com/v1", is_model_endpoint=True).allowed is True
    assert sb.check_network_access(cid_b, "https://evil.example.org/exfil", is_model_endpoint=False).allowed is False

    # S07 Revocation immediately revokes temporary network & directory grants
    sb.authorize_directory(cid_a, tmp_path)
    revoked = sb.revoke_all_grants(cid_a, reason="user_revoke")
    assert revoked["network_grants_removed"] == 1
    assert revoked["directory_grants_removed"] == 1
    assert sb.check_network_access(cid_a, "https://api.example.com/v1/docs").allowed is False
    assert sb.authorized_roots(cid_a) == []


# ─── S06 & S08: Credential Isolation & SQLite Audit Redaction (No Log Leak) ──

def test_s06_and_s08_credentials_and_zero_secret_leakage_in_audit_sqlite(tmp_path):
    cred_info = inspect_credential_isolation()
    assert cred_info["per_slot_account_isolation"] is True
    assert cred_info["backend"] in {"macos_keychain", "windows_dpapi", "restricted_local_file"}

    sb = SandboxManager(tmp_path / "sb_data")
    sb.initialize()

    raw_secrets = [
        "sk-ant-api03-SECRETANTHROPIC9988776655",
        "sk-proj-SECRETOPENAI112233445566",
        "ghp_1234567890abcdefghijklmnopQRST",
        "AKIAIOSFODNN7EXAMPLE",
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.signature12345",
        "SuperSecretPassword99!",
    ]
    sb.audit.record(
        conversation_id="audit-conv",
        task_id="t1",
        event_type="approval",
        category="network",
        action="curl -H 'Authorization: Bearer " + raw_secrets[4] + "'",
        decision="denied",
        target=f"https://api.example.com?api_key={raw_secrets[0]}&password={raw_secrets[5]}",
        reason=f"blocked leak {raw_secrets[1]} {raw_secrets[2]} {raw_secrets[3]}",
        details={
            "api_key": raw_secrets[0],
            "nested": {"authorization": "Bearer " + raw_secrets[4], "note": f"key={raw_secrets[1]}"},
        },
    )

    entries = sb.audit.query(conversation_id="audit-conv", limit=10)
    assert len(entries) == 1
    serialized = str(entries)
    db_raw = sb.audit.db_path.read_bytes().decode("utf-8", errors="ignore")
    for secret in raw_secrets:
        assert secret not in serialized
        assert secret not in db_raw
    assert "[REDACTED" in serialized
    assert redact_sensitive("-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----") == "[REDACTED_PRIVATE_KEY]"


# ─── S09: Pre-Write Backup & File Restore (with Cross-Session Protection) ────

def test_s09_pre_write_backup_and_restore(tmp_path):
    sb = SandboxManager(tmp_path / "sb_data")
    sb.initialize()

    target = tmp_path / "doc.txt"
    target.write_text("original-v1\n", encoding="utf-8")

    # Backup before modifying existing file
    bak = sb.backup_before_write(target, conversation_id="conv-1", task_id="t1")
    target.write_text("mutated-v2\n", encoding="utf-8")
    assert target.read_text(encoding="utf-8") == "mutated-v2\n"

    # Cross-session restore MUST BE DENIED!
    with pytest.raises(PermissionError):
        sb.restore_backup(bak.backup_id, conversation_id="conv-2")

    # Same-session restore recovers exact original bytes
    res = sb.restore_backup(bak.backup_id, conversation_id="conv-1")
    assert res["ok"] is True
    assert res["action"] == "restored_content"
    assert target.read_text(encoding="utf-8") == "original-v1\n"

    # Backup before creating a brand-new file -> restore removes it cleanly
    new_file = tmp_path / "brand_new.txt"
    bak_new = sb.backup_before_write(new_file, conversation_id="conv-1", task_id="t2")
    new_file.write_text("temp created", encoding="utf-8")
    assert new_file.is_file()
    res_new = sb.restore_backup(bak_new.backup_id, conversation_id="conv-1")
    assert res_new["action"] == "removed_newly_created_file"
    assert not new_file.exists()


# ─── S11 + S12 + Deny-After-Reject E2E HTTP Acceptance Tests ─────────────────

def test_e2e_deny_prevents_execution_and_fail_closed_preserves_pure_chat(monkeypatch, tmp_path):
    async def scenario():
        class EchoLlm:
            async def complete_text(self, prompt):
                return "PURE CHAT STILL WORKS"

        monkeypatch.setattr(web, "create_llm", lambda **kw: EchoLlm())
        cid = f"sb-e2e-{int(time.time() * 1000)}"
        proj = tmp_path / "ws_e2e"
        proj.mkdir()
        sample = proj / "app.py"
        sample.write_text("x = 1\n", encoding="utf-8")

        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url="http://test") as client:
                # Version reflects current package version + sandbox_isolation feature
                ver = (await client.get("/api/version")).json()
                assert ver["version"] == ccode.__version__
                assert "sandbox_isolation" in ver["features"]

                # S11 runtime status reports real isolation state & 6 modes
                st = (await client.get(f"/api/sandbox/status?conversation_id={cid}")).json()
                assert st["initialized"] is True
                assert st["fail_closed"] is False
                assert len(st["available_modes"]) == 6

                # Authorize workspace & test /api/file-save creates automatic S09 backup and restores cleanly
                web._select_project(cid, str(proj))
                web.sandbox.authorize_directory(cid, proj)
                save_res = await client.post(
                    "/api/file-save",
                    json={"path": str(sample), "content": "x = 2\n", "conversation_id": cid},
                )
                assert save_res.status_code == 200
                bid = save_res.json()["backup_id"]
                assert bid
                assert sample.read_text(encoding="utf-8") == "x = 2\n"

                rest = await client.post(f"/api/sandbox/backups/{bid}/restore", json={"conversation_id": cid})
                assert rest.status_code == 200
                assert sample.read_text(encoding="utf-8") == "x = 1\n"

                # Deny-after-reject acceptance check: deny a pending terminal command -> NEVER executes!
                term = web._terminal(cid)
                term.policy = "safe"
                marker = proj / "must_survive.txt"
                marker.write_text("keep", encoding="utf-8")
                pend = await term.run(f"rm -f {marker}", source="agent")
                assert pend.get("status") == "pending"
                entry_id = pend["id"]
                deny_res = await client.post(
                    "/api/terminal/approve",
                    json={"session_id": cid, "id": entry_id, "allow": False},
                )
                assert deny_res.status_code == 200
                deny_body = deny_res.json()
                assert not deny_body.get("approved")
                assert deny_body.get("entry", {}).get("status") == "denied"
                assert marker.is_file() and marker.read_text(encoding="utf-8") == "keep"
                # Audit log recorded the denial
                aud = (await client.get(f"/api/sandbox/audit?conversation_id={cid}&event_type=approval")).json()
                assert any(e["decision"] == "denied" and e["action"] == "terminal_approve" for e in aud["entries"])

                # S07 account switch clears temporary network + read + terminal grants
                await client.post(
                    "/api/sandbox/network/grant",
                    json={"conversation_id": cid, "target": "https://docs.python.org", "purpose": "查阅文档"},
                )
                assert len((await client.get(f"/api/sandbox/network?conversation_id={cid}")).json()["grants"]) == 1
                await client.post(
                    f"/api/runtime/sessions/{cid}/switch",
                    json={"provider": "claude", "account_slot": "2", "model": "claude-sonnet-4-6"},
                )
                assert (await client.get(f"/api/sandbox/network?conversation_id={cid}")).json()["grants"] == []

                # S12 Fail-Closed Acceptance Check: init failure stops restricted ops, NEVER silently downgrades, preserves pure chat!
                web.sandbox.initialize(fail_probe=True)
                assert web.sandbox.is_fail_closed is True

                fc_status = (await client.get(f"/api/sandbox/status?conversation_id={cid}")).json()
                assert fc_status["fail_closed"] is True
                assert fc_status["pure_chat_available"] is True
                assert "file_write" in fc_status["disabled_capabilities"]

                # Capabilities truthfully report sandbox_isolation & file_read unavailable
                cap = (await client.get(f"/api/runtime/capabilities?provider=ollama&model=qwen2.5:7b&authenticated=true&conversation_id={cid}")).json()
                assert cap["capabilities"]["streaming_chat"]["available"] is True
                assert cap["capabilities"]["file_read"]["available"] is False
                assert cap["capabilities"]["sandbox_isolation"]["available"] is False

                # Restricted ops ALL blocked with HTTP 403
                assert (await client.post("/api/sandbox/mode", json={"conversation_id": cid, "mode": "workspace"})).status_code == 403
                assert (await client.post("/api/terminal/run", json={"session_id": cid, "command": "echo hi"})).status_code == 403
                assert (await client.post("/api/file-save", json={"path": str(sample), "content": "x = 3\n", "conversation_id": cid})).status_code == 403
                assert (await client.post("/api/sandbox/exec", json={"conversation_id": cid, "argv": [sys.executable, "-c", "print(1)"]})).status_code == 403
                assert (await client.post("/api/sandbox/network/grant", json={"conversation_id": cid, "target": "https://example.com", "purpose": "test"})).status_code == 403

                # Pure chat STILL works even when sandbox is fail-closed!
                chat_res = await client.post(
                    "/api/chat",
                    json={
                        "message": "纯聊天测试",
                        "provider": "ollama",
                        "model": "qwen2.5:7b",
                        "conversation_id": cid,
                        "mode": "agent",
                        "use_tools": True,
                    },
                )
                assert chat_res.status_code == 200
                assert "PURE CHAT STILL WORKS" in chat_res.json()["response"]
        finally:
            web.sandbox.initialize()
            web.sandbox.cleanup_conversation(cid)
            web.conversation_store.delete(cid)
            web.conversations.pop(cid, None)
            web.project_store.clear(cid)
            web.runtime.sessions.close(cid)
            web.runtime.event_bus.clear(cid)

    _run(scenario())
