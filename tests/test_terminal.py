"""Terminal subsystem: policy gates, cwd persistence, jobs, tool wiring.

The terminal is the one tool that can touch the host shell, so the tests here
are mostly about guardrails: a denied command must never start a process, an
approval-gated command must sit in the queue until the user allows it, and the
policy switch must actually stop execution.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ccode.scope import Scope              # noqa: E402
from ccode.terminal import TerminalSession  # noqa: E402
from ccode.tools import Action, ToolRegistry  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


def test_run_returns_output_cwd_and_exit_code() -> None:
    t = TerminalSession(policy="trust")
    res = _run(t.run("echo hello-terminal", source="user"))
    assert res["ok"] is True
    assert res["status"] == "ok"
    assert "hello-terminal" in res["output"]
    assert res["exit_code"] == 0
    assert res["cwd"] == t.cwd


def test_working_directory_persists_between_commands(tmp_path: Path) -> None:
    t = TerminalSession(policy="trust")
    target = tmp_path / "persist_dir"
    target.mkdir()
    _run(t.run(f'cd "{target}"', source="user"))
    res = _run(t.run("pwd", source="user"))
    assert Path(res["cwd"]).resolve() == target.resolve()
    assert target.name in res["output"]


def test_failing_command_reports_exit_code() -> None:
    t = TerminalSession(policy="trust")
    res = _run(t.run("exit 3", source="user"))
    assert res["status"] == "error"
    assert res["exit_code"] == 3
    assert res["ok"] is False


def test_destructive_command_is_refused_without_running() -> None:
    t = TerminalSession(policy="trust")                 # even in trust mode
    res = _run(t.run("rm -rf /", source="agent"))
    assert res["status"] == "denied"
    assert "denylist" in res["reason"]
    assert t.history[-1].status == "denied"


def test_high_impact_command_waits_for_approval() -> None:
    t = TerminalSession(policy="safe")
    res = _run(t.run("sudo -n true", source="agent"))
    assert res["status"] == "pending"
    assert res["approval_id"] in t.pending
    # Nothing ran yet: no output, no exit code.
    assert t.history[-1].exit_code is None

    allowed = t.approve(res["approval_id"], allow=True)
    assert allowed.get("approved") is True
    assert allowed["command"] == "sudo -n true"
    assert res["approval_id"] not in t.pending


def test_denied_approval_leaves_command_unexecuted() -> None:
    t = TerminalSession(policy="safe")
    res = _run(t.run("rm -rf ./nonexistent-dir", source="agent"))
    assert res["status"] == "pending"
    out = t.approve(res["approval_id"], allow=False)
    assert out["ok"] is True
    assert t.history[-1].status == "denied"
    assert t.pending == {}


def test_policy_off_blocks_everything() -> None:
    t = TerminalSession(policy="off")
    res = _run(t.run("echo should-not-run", source="user"))
    assert res["status"] == "denied"
    assert t.history[-1].exit_code is None


def test_trust_policy_runs_scan_tools_without_approval() -> None:
    t = TerminalSession(policy="trust")
    verdict, _ = t.classify("nmap -p 80 127.0.0.1")
    assert verdict == "allow"


def test_timeout_kills_the_process() -> None:
    t = TerminalSession(policy="trust")
    started = time.time()
    res = _run(t.run("sleep 30", timeout=1, source="user"))
    assert res["status"] == "timeout"
    assert time.time() - started < 10
    assert "timeout" in res["output"]


def test_background_job_captures_output_and_stops() -> None:
    t = TerminalSession(policy="trust")

    async def scenario():
        started = await t.start_job("echo job-ready; sleep 5", source="agent")
        assert started["ok"] is True
        job_id = started["job_id"]
        # The reader task needs the same loop to still be alive — that is how it
        # runs inside the server, so the test mirrors it instead of using
        # separate asyncio.run() calls.
        await asyncio.sleep(0.6)
        logs = t.job_logs(job_id)
        stopped = await t.stop_job(job_id)
        return logs, stopped, job_id

    logs, stopped, job_id = _run(scenario())
    assert logs["ok"] is True
    assert "job-ready" in logs["output"]
    assert stopped["ok"] is True
    assert t.jobs[job_id].status in ("stopped", "exited")


def test_inventory_reports_cwd_and_shell() -> None:
    t = TerminalSession(policy="safe")
    inv = t.inventory()
    assert inv["ok"] is True
    assert "cwd" in inv["output"]
    assert inv["metadata"]["available"]


def test_registry_advertises_terminal_tools() -> None:
    reg = ToolRegistry(target="http://127.0.0.1:8080/", scope=Scope.from_file(None))
    names = {d["tool"] for d in reg.descriptions()}
    for expected in ("terminal_run", "terminal_start", "terminal_logs",
                     "terminal_stop", "terminal_list", "terminal_tools"):
        assert expected in names


def test_registry_executes_terminal_run() -> None:
    reg = ToolRegistry(target="http://127.0.0.1:8080/", scope=Scope.from_file(None))
    from ccode.terminal import get_terminal
    term = get_terminal()
    previous = term.policy
    term.policy = "trust"          # in-memory only: no persistence side effect
    try:
        res = _run(reg.execute(Action(tool="terminal_run", reason="test",
                                      command="echo registry-ok", timeout=30)))
    finally:
        term.policy = previous
    assert res.ok is True
    assert "registry-ok" in res.output
    assert "exit 0" in res.output


def test_registry_terminal_list_and_tools() -> None:
    reg = ToolRegistry(target="http://127.0.0.1:8080/", scope=Scope.from_file(None))
    listing = _run(reg.execute(Action(tool="terminal_list", reason="test")))
    assert listing.ok is True
    assert "cwd" in listing.output
    inv = _run(reg.execute(Action(tool="terminal_tools", reason="test")))
    assert inv.ok is True
    assert "available" in inv.output
