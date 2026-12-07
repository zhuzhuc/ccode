"""Scoped local terminal for the ccode agent.

One session per conversation that keeps its own working directory, environment
overrides and command history, so the agent (and the UI terminal) can run real
shell commands and have state persist between calls:

    ls -la          → list files
    cd /tmp && pwd  → cwd is remembered for the next command

Design notes
------------
* Foreground runs are plain non-interactive shells (``shell -c``) with a
  trailing marker that reports exit code + final cwd, so a command can never
  desynchronise the session state.
* Long-running work goes through background jobs (``start_job``) with a bounded
  output ring buffer, so ``python -m http.server`` stays alive across steps.
* Three policies gate execution: ``off`` (terminal disabled), ``safe``
  (destructive/high-impact commands need explicit user approval) and ``trust``
  (only the hard denylist applies).
* Everything is audited to ``jsonl`` next to the run databases.
"""

from __future__ import annotations

import asyncio
import codecs
import json
import os
import re
import shutil
import signal
import time
import uuid
import hashlib
import itertools
from collections import deque
from contextvars import ContextVar
from ccode.configuration import config_candidates, data_dir, env, write_json_atomic
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Commands that are refused outright, in every policy.
HARD_DENY: list[str] = [
    r"\brm\s+-(?:rf|fr)\s+/(?:\s|$)",
    r"\brm\s+-[a-z]*r[a-z]*f[a-z]*\s+/(?:\s|$)",
    r"\bmkfs(\.[a-z0-9]+)?\b",
    r"\bdd\s+if=",
    r">\s*/dev/(?:sd|nvme|disk)",
    r":\(\)\s*\{",                       # fork bomb
    r"\b(?:shutdown|halt|poweroff)\b",
    r"\breboot\b",
    r"\bchmod\s+-R\s+(?:777|000)\s+/",
    r"\bchown\s+-R\b.{0,40}\s+/(?:\s|$)",
    r"\bdiskutil\s+(?:erase|partition|unmount)",
    r"\bcsrutil\s+disable",
]

# Commands that need explicit approval in ``safe`` mode: they can destroy data,
# escalate privileges, install software, or launch network scanners that bypass
# the HTTP scope guard.
APPROVAL_PATTERNS: list[str] = [
    r"(^|[|;&]\s*)sudo\b",
    r"(^|[|;&]\s*)su\b",
    r"\brm\s+",
    r"\brmdir\b",
    r"\bmv\s+[^|]*\s/(?:\s|$)",
    r"\b(?:kill|pkill|killall)\b",
    r"\b(?:launchctl|systemctl|service)\b",
    r"\b(?:brew|apt|apt-get|yum|dnf|pacman|port)\s+(?:install|remove|upgrade)",
    r"\b(?:pip|pip3|npm|yarn|pnpm)\s+(?:install|uninstall|add|remove)\b",
    r"\bchmod\b",
    r"\bchown\b",
    r"\bcrontab\b",
    r"\b(?:ssh|scp|sftp|rsync)\s+\S+@",
    r"\bnc\s+-[a-z]*l",
    r"\b(?:nmap|masscan|sqlmap|nuclei|ffuf|gobuster|dirb|nikto|hydra|john|hashcat|metasploit|msfconsole)\b",
    r"\bcurl\b[^|]*\|\s*(?:ba|z|da)?sh\b",
    r"\bwget\b[^|]*\|\s*(?:ba|z|da)?sh\b",
    r"\b(?:eval|exec)\s",
    r"\bgit\s+push\b",
    r"\b(?:docker|kubectl|terraform)\b",
    r"\b(?:defaults\s+write|osascript)\b",
]

# Tools the agent may want to know about before it plans a command.
INVENTORY_TOOLS: list[str] = [
    "bash", "zsh", "sh", "curl", "wget", "nc", "socat", "nmap", "masscan",
    "sqlmap", "nuclei", "ffuf", "gobuster", "dirb", "nikto", "hydra", "john",
    "hashcat", "tcpdump", "openssl", "ssh", "scp", "rsync", "git", "docker",
    "python3", "pip3", "node", "npm", "go", "gcc", "java", "php", "ruby",
    "jq", "rg", "grep", "awk", "sed", "xxd", "base64", "strings", "file",
    "binwalk", "exiftool", "tar", "unzip", "zip", "7z", "make", "ps", "lsof",
]

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07")
MAX_OUTPUT = 24_000        # bytes kept per command
POLL_OUTPUT = 8_000        # chars returned per poll entry


def _clean(text: str) -> str:
    """Strip ANSI escapes and normalise carriage returns for display."""
    text = ANSI_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text


@dataclass
class TermEntry:
    id: int
    ts: float
    command: str
    source: str = "agent"            # agent | user | agent-approved
    status: str = "running"          # running | ok | error | denied | pending | timeout
    output: str = ""
    exit_code: int | None = None
    cwd: str = ""
    duration_ms: int = 0
    kind: str = "run"                # run | start
    note: str = ""

    def brief(self, limit: int = POLL_OUTPUT) -> dict[str, Any]:
        out = self.output
        if len(out) > limit:
            out = out[:limit] + f"\n… (+{len(self.output) - limit} chars)"
        return {
            "id": self.id,
            "ts": self.ts,
            "command": self.command,
            "source": self.source,
            "status": self.status,
            "output": out,
            "exit_code": self.exit_code,
            "cwd": self.cwd,
            "duration_ms": self.duration_ms,
            "kind": self.kind,
            "note": self.note,
        }


@dataclass
class Job:
    id: str
    command: str
    proc: asyncio.subprocess.Process
    started: float
    lines: deque[str] = field(default_factory=deque)
    char_count: int = 0
    exit_code: int | None = None
    status: str = "running"
    truncated: bool = False

    def brief(self, tail: int = 120) -> dict[str, Any]:
        n = len(self.lines)
        start = max(0, n - tail)
        tail_lines = list(itertools.islice(self.lines, start, None))
        return {
            "id": self.id,
            "command": self.command,
            "pid": self.proc.pid,
            "status": self.status,
            "exit_code": self.exit_code,
            "uptime_s": round(time.time() - self.started, 1),
            "lines": n,
            "output": "\n".join(tail_lines),
        }


class TerminalSession:
    """Persistent, policy-gated shell for one ccode server process."""

    def __init__(self, cwd: str | None = None, policy: str = "safe",
                 session_id: str = "default", state_path: Path | None = None) -> None:
        self.session_id = session_id
        self.state_path = state_path
        if state_path and state_path.exists():
            try:
                saved = json.loads(state_path.read_text())
                if os.path.isdir(saved.get("cwd", "")):
                    cwd = saved["cwd"]
                policy = saved.get("policy", policy)
            except (OSError, ValueError, TypeError):
                pass
        self.cwd = str(Path(cwd or os.getcwd()).expanduser())
        self.policy = policy if policy in ("off", "safe", "trust") else "safe"
        self.history: list[TermEntry] = []
        self.pending: dict[int, TermEntry] = {}
        self._approval_results: dict[int, dict] = {}
        self._approval_waiters: dict[int, asyncio.Future] = {}
        self.jobs: dict[str, Job] = {}
        self._seq = 0
        self._foreground_proc: asyncio.subprocess.Process | None = None
        self._cancel_requested = False
        self._lock = asyncio.Lock()
        self._env_extra: dict[str, str] = {}
        self._pump_tasks: set[asyncio.Task] = set()
        runs_dir = data_dir() / "cyberfox_runs"
        self.audit_path = runs_dir / "terminal_audit.jsonl"
        self.max_output = MAX_OUTPUT

    # ---- policy ----

    def set_policy(self, policy: str) -> str:
        if policy in ("off", "safe", "trust"):
            previous = self.policy
            self.policy = policy
            try:
                self._persist_policy()
            except OSError:
                self.policy = previous
                raise
        return self.policy

    def _persist_policy(self) -> None:
        # Policy belongs to this session, just like cwd.
        if self.state_path:
            write_json_atomic(self.state_path, {"cwd": self.cwd, "policy": self.policy})

    @classmethod
    def load_policy(cls, default: str = "safe") -> str:
        override = env("TERMINAL_POLICY")
        if override in {"off", "safe", "trust"}:
            return override
        for path in config_candidates("terminal.json"):
            if not path.is_file():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                policy = data.get("policy")
                if policy in ("off", "safe", "trust"):
                    return policy
            except Exception:
                continue
        return default

    def classify(self, command: str) -> tuple[str, str]:
        """Return (verdict, reason): blocked | approval | allow."""
        cmd = command.strip()
        if not cmd:
            return "blocked", "empty command"
        for pattern in HARD_DENY:
            if re.search(pattern, cmd, re.IGNORECASE):
                return "blocked", "matches the destructive-command denylist"
        if self.policy == "off":
            return "blocked", "terminal is disabled (policy: off)"
        if self.policy == "trust":
            return "allow", ""
        for pattern in APPROVAL_PATTERNS:
            if re.search(pattern, cmd, re.IGNORECASE):
                return "approval", "high-impact command — needs user approval"
        return "allow", ""

    # ---- audit ----

    def _audit(self, entry: TermEntry) -> None:
        try:
            self.audit_path.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "ts": entry.ts, "id": entry.id, "source": entry.source,
                    "session_id": self.session_id,
                    "status": entry.status, "command": entry.command,
                    "exit_code": entry.exit_code, "cwd": entry.cwd,
                    "duration_ms": entry.duration_ms,
                }, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def _new_entry(self, command: str, source: str, kind: str = "run") -> TermEntry:
        self._seq += 1
        entry = TermEntry(id=self._seq, ts=time.time(), command=command,
                          source=source, kind=kind, cwd=self.cwd)
        self.history.append(entry)
        if len(self.history) > 300:
            drop = len(self.history) - 300
            self.history = self.history[drop:]
        return entry

    # ---- foreground execution ----

    async def run(self, command: str, timeout: int = 120, source: str = "agent",
                  approved: bool = False, entry: "TermEntry | None" = None) -> dict[str, Any]:
        command = (command or "").strip()
        verdict, reason = self.classify(command)
        if verdict == "blocked":
            entry = entry or self._new_entry(command, source)
            entry.status = "denied"
            entry.note = reason
            entry.output = f"refused: {reason}"
            entry.cwd = self.cwd
            self._audit(entry)
            return {"ok": False, "status": "denied", "output": entry.output,
                    "reason": reason, "cwd": self.cwd, "id": entry.id}
        if verdict == "approval" and not approved:
            entry = entry or self._new_entry(command, source)
            entry.status = "pending"
            entry.note = reason
            entry.cwd = self.cwd
            self.pending[entry.id] = entry
            self._audit(entry)
            return {"ok": False, "status": "pending", "approval_id": entry.id,
                    "reason": reason, "output":
                    f"approval required: {reason}. Ask the user to approve command #{entry.id} "
                    f"in the terminal panel, then re-check terminal_list.",
                    "cwd": self.cwd, "id": entry.id}

        async with self._lock:
            # An approved command keeps its original row so the panel shows one
            # entry per command instead of a pending row plus a duplicate.
            entry = entry or self._new_entry(command, source)
            entry.command = command
            entry.source = source
            entry.status = "running"
            entry.cwd = self.cwd
            entry.output = ""
            started = time.time()
            env = self._build_env()
            marker = f"__CF_DONE_{uuid.uuid4().hex[:10]}__"
            script = (
                f"{command}\n"
                f"__cf_rc=$?\n"
                f"printf '\\n{marker}%s|%s\\n' \"$__cf_rc\" \"$PWD\"\n"
            )
            try:
                proc = await asyncio.create_subprocess_shell(
                    script,
                    cwd=self.cwd if os.path.isdir(self.cwd) else str(Path.home()),
                    env=env,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    stdin=asyncio.subprocess.DEVNULL,
                    start_new_session=True,
                )
            except Exception as exc:
                entry.status = "error"
                entry.output = f"failed to start shell: {exc}"
                entry.duration_ms = int((time.time() - started) * 1000)
                self._audit(entry)
                return {"ok": False, "status": "error", "output": entry.output,
                        "cwd": self.cwd}

            self._foreground_proc = proc
            self._cancel_requested = False
            try:
                from ccode.output_logs import OutputLogs
                logs = OutputLogs(self.audit_path.parent, self.session_id)
                log_id, log_path = logs.create()
                with logs.writer(log_id, log_path) as output_archive:
                    raw, truncated, timed_out = await self._drain(proc, timeout, marker, output_archive)
                # The shell bookkeeping marker is not command output.
                with log_path.open('r+b') as archive:
                    archive.seek(0, 2)
                    end = archive.tell()
                    start = max(0, end - 8192)
                    archive.seek(start)
                    suffix = archive.read()
                    position = suffix.rfind(b'\n' + marker.encode())
                    if position >= 0:
                        archive.truncate(start + position)
            except asyncio.CancelledError:
                entry.status = "cancelled"
                entry.output = "cancelled by user"
                self._audit(entry)
                raise
            except Exception:
                self._kill(proc)
                await proc.wait()
                raise
            finally:
                self._foreground_proc = None
            entry.duration_ms = int((time.time() - started) * 1000)
            text, exit_code, new_cwd = self._parse(raw, marker)
            # `exit N` / `exec` never reach the marker line — fall back to the
            # process status so the agent still sees a truthful exit code.
            if exit_code is None and not timed_out:
                exit_code = proc.returncode
            if new_cwd and os.path.isdir(new_cwd):
                self.cwd = new_cwd
                self._persist_policy()
            entry.cwd = self.cwd
            entry.exit_code = exit_code
            if self._cancel_requested:
                entry.status = "cancelled"
                text += "\n[cancelled by user]"
            elif timed_out:
                entry.status = "timeout"
                text += f"\n[timeout after {timeout}s — process killed]"
            else:
                entry.status = "ok" if exit_code == 0 else "error"
            if truncated:
                text += "\n[output truncated]"
            entry.output = text.strip() or "(no output)"
            self.pending.pop(entry.id, None)
            self._audit(entry)
            return {
                "ok": entry.status == "ok",
                "status": entry.status,
                "output": entry.output,
                "exit_code": exit_code,
                "cwd": self.cwd,
                "duration_ms": entry.duration_ms,
                "log_id": log_id,
                "archive_limited": output_archive.limited,
            }

    async def _drain(self, proc: asyncio.subprocess.Process, timeout: int,
                     marker: str = "", archive=None) -> tuple[bytes, bool, bool]:
        # Keep the output head for display and an independent tail for shell
        # metadata. A large command must not discard its final cwd/exit marker.
        buf = bytearray()
        tail = bytearray()
        total = 0
        timed_out = False
        assert proc.stdout is not None

        async def _read() -> None:
            nonlocal total
            decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
            while chunk := await proc.stdout.read(65536):
                total += len(chunk)
                if archive is not None:
                    archive.write(decoder.decode(chunk))
                remaining = max(0, self.max_output - len(buf))
                buf.extend(chunk[:remaining])
                tail.extend(chunk)
                del tail[:-8192]
            if archive is not None:
                archive.write(decoder.decode(b'', final=True))

        try:
            await asyncio.wait_for(_read(), timeout=max(1, timeout))
            await asyncio.wait_for(proc.wait(), timeout=5)
        except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
            self._kill(proc)
            await proc.wait()
            if isinstance(exc, asyncio.CancelledError):
                raise
            timed_out = True
        raw = bytes(buf)
        truncated = total > self.max_output
        if truncated:
            raw += b"\n... [middle omitted] ...\n" + bytes(tail)
        if marker and truncated:
            match = re.search(re.escape(marker.encode()) + rb"\d+\|[^\n]*", bytes(tail))
            if match:
                # Remove any partial marker from the retained head first.
                raw = raw.split(marker.encode(), 1)[0] + b"\n" + match.group(0)
        return raw, truncated, timed_out

    @staticmethod
    def _kill(proc: asyncio.subprocess.Process) -> None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _parse(self, raw: bytes, marker: str) -> tuple[str, int | None, str]:
        text = _clean(raw.decode("utf-8", "replace"))
        exit_code: int | None = None
        new_cwd = ""
        m = re.search(rf"{re.escape(marker)}(\d+)\|(.*)", text)
        if m:
            try:
                exit_code = int(m.group(1))
            except ValueError:
                exit_code = None
            new_cwd = m.group(2).strip()
            text = text[: m.start()]
        return text, exit_code, new_cwd

    # ---- background jobs ----

    async def start_job(self, command: str, source: str = "agent",
                        approved: bool = False, entry: TermEntry | None = None) -> dict[str, Any]:
        command = (command or "").strip()
        verdict, reason = self.classify(command)
        if verdict == "blocked" or (verdict == "approval" and not approved):
            entry = entry or self._new_entry(command, source, kind="start")
            entry.status = "denied" if verdict == "blocked" else "pending"
            entry.note = reason
            entry.output = reason
            if verdict == "approval":
                self.pending[entry.id] = entry
            self._audit(entry)
            return {"ok": False, "status": entry.status, "reason": reason,
                    "approval_id": entry.id if verdict == "approval" else None,
                    "output": entry.output, "cwd": self.cwd}
        try:
            proc = await asyncio.create_subprocess_shell(
                command,
                cwd=self.cwd if os.path.isdir(self.cwd) else str(Path.home()),
                env=self._build_env(),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                stdin=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
        except Exception as exc:
            return {"ok": False, "status": "error", "output": f"failed to start: {exc}"}
        job = Job(id=uuid.uuid4().hex[:8], command=command, proc=proc, started=time.time())
        self.jobs[job.id] = job
        # Keep a strong reference: a bare create_task() can be garbage-collected
        # before the reader ever runs.
        entry = entry or self._new_entry(command, source, kind="start")
        entry.source = source
        task = asyncio.create_task(self._pump(job, entry))
        self._pump_tasks.add(task)
        task.add_done_callback(self._pump_tasks.discard)
        entry.status = "running"
        entry.output = f"background job {job.id} (pid {proc.pid})"
        self._audit(entry)
        return {"ok": True, "status": "running", "job_id": job.id, "pid": proc.pid,
                "output": f"started background job {job.id} (pid {proc.pid}) in {self.cwd}"}

    async def _pump(self, job: Job, entry: TermEntry) -> None:
        assert job.proc.stdout is not None
        try:
            # read() tolerates long lines/binary producers; readline() raises
            # on lines larger than the asyncio stream limit.
            while chunk := await job.proc.stdout.read(4096):
                new_lines = _clean(chunk.decode("utf-8", "replace")).splitlines()
                for ln in new_lines:
                    job.lines.append(ln)
                    job.char_count += len(ln)
                while len(job.lines) > 400 or job.char_count > MAX_OUTPUT:
                    job.truncated = True
                    removed = job.lines.popleft()
                    job.char_count -= len(removed)
            job.exit_code = await job.proc.wait()
            if job.status != "stopped":
                job.status = "exited"
            entry.exit_code = job.exit_code
            entry.status = "ok" if job.exit_code == 0 else "error"
            entry.output = job.brief()["output"] or "(no output)"
            self._audit(entry)
        except asyncio.CancelledError:
            self._kill(job.proc)
            await job.proc.wait()
            job.status = "stopped"
            raise

    def job_logs(self, job_id: str, tail: int = 120) -> dict[str, Any]:
        job = self.jobs.get(job_id)
        if not job:
            return {"ok": False, "output": f"unknown job: {job_id}"}
        data = job.brief(tail)
        return {"ok": True, "output": data["output"] or "(no output yet)", "job": data}

    async def stop_job(self, job_id: str, sig: str = "TERM") -> dict[str, Any]:
        job = self.jobs.get(job_id)
        if not job:
            return {"ok": False, "output": f"unknown job: {job_id}"}
        signum = {"TERM": signal.SIGTERM, "KILL": signal.SIGKILL, "INT": signal.SIGINT}.get(sig.upper(), signal.SIGTERM)
        try:
            os.killpg(os.getpgid(job.proc.pid), signum)
        except Exception:
            try:
                job.proc.kill()
            except Exception:
                pass
        try:
            await asyncio.wait_for(job.proc.wait(), timeout=5)
        except asyncio.TimeoutError:
            try:
                os.killpg(os.getpgid(job.proc.pid), signal.SIGKILL)
            except Exception:
                pass
        job.status = "stopped"
        return {"ok": True, "output": f"stopped job {job_id}", "job": job.brief()}

    # ---- introspection ----

    _INVENTORY_CACHE: tuple[float, list[str], list[str]] | None = None

    def inventory(self) -> dict[str, Any]:
        now = time.monotonic()
        cached = TerminalSession._INVENTORY_CACHE
        if cached and (now - cached[0]) < 60.0:
            available, missing = cached[1], cached[2]
        else:
            found = {name: shutil.which(name) for name in INVENTORY_TOOLS}
            available = [n for n, p in found.items() if p]
            missing = [n for n, p in found.items() if not p]
            TerminalSession._INVENTORY_CACHE = (now, available, missing)
        lines = [
            f"cwd     : {self.cwd}",
            f"shell   : {os.environ.get('SHELL', '/bin/sh')}",
            f"policy  : {self.policy}",
            f"platform: {os.uname().sysname} {os.uname().machine}",
            "",
            f"available ({len(available)}): " + " ".join(available),
            f"missing   ({len(missing)}): " + " ".join(missing),
        ]
        return {"ok": True, "output": "\n".join(lines),
                "metadata": {"available": available, "missing": missing, "cwd": self.cwd}}

    def state(self, since_id: int = 0) -> dict[str, Any]:
        entries = [e.brief() for e in self.history if e.id > since_id][-120:]
        # `recent` lets the panel re-render rows whose status changed after they
        # were first polled (pending → denied/approved) without re-fetching the
        # whole history. Kept small: pending rows + the last few entries.
        recent_map: dict[int, TermEntry] = {e.id: e for e in list(self.pending.values())}
        for e in self.history[-4:]:
            recent_map[e.id] = e
        return {
            "policy": self.policy,
            "running": bool(self._foreground_proc and self._foreground_proc.returncode is None),
            "cwd": self.cwd,
            "last_id": self._seq,
            "entries": entries,
            "recent": [e.brief(1200) for e in recent_map.values()],
            "pending": [e.brief() for e in self.pending.values()],
            "jobs": [j.brief(40) for j in self.jobs.values()]
                    if len(self.jobs) < 20 else [j.brief(40) for j in list(self.jobs.values())[-20:]],
        }

    async def wait_for_approval(self, entry_id: int) -> dict[str, Any]:
        if entry_id in self._approval_results:
            return self._approval_results[entry_id]
        future = asyncio.get_running_loop().create_future()
        self._approval_waiters[entry_id] = future
        try:
            return await future
        finally:
            self._approval_waiters.pop(entry_id, None)

    def resolve_approval(self, entry_id: int, result: dict[str, Any]) -> None:
        self._approval_results[entry_id] = result
        if len(self._approval_results) > 300:
            self._approval_results.pop(next(iter(self._approval_results)))
        future = self._approval_waiters.pop(entry_id, None)
        if future and not future.done():
            future.set_result(result)

    def approve(self, entry_id: int, allow: bool, source: str = "user") -> dict[str, Any]:
        """Resolve a pending approval. Execution happens on the next tick."""
        entry = self.pending.pop(entry_id, None)
        if not entry:
            return {"ok": False, "output": f"no pending command #{entry_id}"}
        if not allow:
            entry.status = "denied"
            entry.note = "denied by user"
            entry.output = "denied by user"
            self.resolve_approval(entry_id, {"ok": False, "status": "denied", "output": entry.output})
            self._audit(entry)
            return {"ok": True, "output": f"command #{entry_id} denied", "entry": entry.brief(),
                    "id": entry_id}
        return {"ok": True, "approved": True, "command": entry.command,
                "entry_id": entry_id, "entry": entry}

    def cancel_current(self) -> dict[str, Any]:
        proc = self._foreground_proc
        if proc and proc.returncode is None:
            self._cancel_requested = True
            self._kill(proc)
            return {"ok": True, "status": "cancelling"}
        return {"ok": True, "status": "idle"}

    def reset(self) -> dict[str, Any]:
        self.cwd = str(Path(os.getcwd()))
        self.history.clear()
        self.pending.clear()
        self._persist_policy()
        return {"ok": True, "cwd": self.cwd}

    def _build_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.update(self._env_extra)
        env.setdefault("TERM", "dumb")
        env["NO_COLOR"] = "1"
        env["CLICOLOR"] = "0"
        env["PYTHONUNBUFFERED"] = "1"
        env["CYBERFOX_TERMINAL"] = "1"
        return env


_SESSION: TerminalSession | None = None
_SESSIONS: dict[str, TerminalSession] = {}
terminal_context: ContextVar[str] = ContextVar("terminal_session", default="default")


def _session_is_idle(sess: TerminalSession) -> bool:
    if sess._foreground_proc and sess._foreground_proc.returncode is None:
        return False
    if sess.pending or sess._approval_waiters:
        return False
    return not any(j.status == "running" for j in sess.jobs.values())


def get_terminal(session_id: str | None = None) -> TerminalSession:
    """UI and agent share a terminal only within the same conversation."""
    global _SESSION
    key = session_id or terminal_context.get()
    if key == "default" and _SESSION is not None:
        return _SESSION
    if key not in _SESSIONS:
        if len(_SESSIONS) >= 128:
            for old_key in list(_SESSIONS):
                if old_key != "default" and _session_is_idle(_SESSIONS[old_key]):
                    _SESSIONS.pop(old_key, None)
                    if len(_SESSIONS) < 96:
                        break
        root = data_dir() / "cyberfox_runs" / "terminals"
        path = root / (hashlib.sha256(key.encode()).hexdigest() + ".json")
        _SESSIONS[key] = TerminalSession(session_id=key, state_path=path,
                                       policy=TerminalSession.load_policy())
    if key == "default":
        _SESSION = _SESSIONS[key]
    return _SESSIONS[key]


async def close_terminals(session_id: str | None = None) -> None:
    global _SESSION
    keys = [session_id] if session_id else list(_SESSIONS)
    for key in keys:
        terminal = _SESSIONS.pop(key, None)
        if terminal:
            terminal.cancel_current()
            if terminal.state_path and session_id:
                terminal.state_path.unlink(missing_ok=True)
            for job in terminal.jobs.values():
                if job.status == "running":
                    await terminal.stop_job(job.id)
            if terminal._pump_tasks:
                await asyncio.gather(*terminal._pump_tasks, return_exceptions=True)
        if key == "default":
            _SESSION = None
