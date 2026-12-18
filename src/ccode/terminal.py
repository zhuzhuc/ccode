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
import locale
import os
import platform
import re
import shutil
import signal
import subprocess
import tempfile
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
    # Windows destructive commands
    r"\bformat\s+[a-z]:",
    r"\bdiskpart\b",
    r"\b(?:rd|rmdir)\s+/(?:s|q)\s+/(?:s|q)\s+[a-z]:\\(?:\s|$|\"|\*)",
    r"\bRemove-Item\b.{0,80}-Recurse.{0,40}[a-z]:\\(?:\s|$|\"|')",
    r"\b(?:Stop-Computer|Restart-Computer)\b",
    r"\bbcdedit\b.{0,40}/delete",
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
    r"\b(?:brew|apt|apt-get|yum|dnf|pacman|port|winget|choco|scoop)\s+(?:install|remove|uninstall|upgrade)",
    r"\b(?:pip|pip3|npm|yarn|pnpm)\s+(?:install|uninstall|add|remove)\b",
    r"\bchmod\b",
    r"\bchown\b",
    r"\bcrontab\b",
    r"\b(?:ssh|scp|sftp|rsync)\s+\S+@",
    r"\bnc\s+-[a-z]*l",
    r"\b(?:nmap|masscan|sqlmap|nuclei|ffuf|gobuster|dirb|nikto|hydra|john|hashcat|metasploit|msfconsole)\b",
    r"\bcurl\b[^|]*\|\s*(?:ba|z|da)?sh\b",
    r"\bwget\b[^|]*\|\s*(?:ba|z|da)?sh\b",
    r"(^|[|;&]\s*)(?:eval|exec)\s",
    r"\bgit\s+push\b",
    r"\b(?:docker\s+(?!ps\b|images\b|info\b|version\b|logs\b|inspect\b|stats\b)|kubectl\s+(?!get\b|describe\b|logs\b|version\b|cluster-info\b)|terraform\s+(?!version\b|show\b|plan\b|validate\b))",
    r"\b(?:defaults\s+write|osascript)\b",
    # Windows high-impact commands
    r"\b(?:Remove-Item|ri|del|erase)\b",
    r"\btaskkill\b",
    r"\bStop-Process\b",
    r"\b(?:reg\s+(?:add|delete|import)|Set-ItemProperty\s+HK(?:LM|CU):)\b",
    r"\b(?:sc\s+(?:delete|stop|config)|Stop-Service|Set-Service)\b",
    r"\bnetsh\b.{0,40}\b(?:advfirewall|interface|wlan)\b",
    r"\b(?:iex|Invoke-Expression)\b",
]

# Tools the agent may want to know about before it plans a command.
INVENTORY_TOOLS: list[str] = [
    "powershell", "pwsh", "cmd", "bash", "zsh", "sh", "curl", "wget", "nc", "socat",
    "nmap", "masscan", "sqlmap", "nuclei", "ffuf", "gobuster", "dirb", "nikto",
    "hydra", "john", "hashcat", "tcpdump", "openssl", "ssh", "scp", "rsync", "git",
    "docker", "python", "python3", "pip", "pip3", "node", "npm", "go", "cargo", "rustc",
    "gcc", "java", "php", "ruby", "winget", "choco", "scoop",
    "tasklist", "taskkill", "netstat", "ipconfig", "sc", "reg", "where", "findstr",
    "jq", "rg", "grep", "awk", "sed", "xxd", "base64", "strings", "file",
    "binwalk", "exiftool", "tar", "unzip", "zip", "7z", "make", "ps", "lsof",
]

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07")
MAX_OUTPUT = 24_000        # bytes kept per command
POLL_OUTPUT = 8_000        # chars returned per poll entry


def _windows_fallback_encodings() -> list[str]:
    encs: list[str] = []
    try:
        import ctypes
        for getter in ("GetOEMCP", "GetACP"):
            cp = getattr(ctypes.windll.kernel32, getter)()
            if cp and cp != 65001:
                name = f"cp{cp}"
                if name not in encs:
                    encs.append(name)
    except Exception:
        pass
    pref = locale.getpreferredencoding(False)
    if pref and pref.lower().replace("-", "") != "utf8" and pref not in encs:
        encs.append(pref)
    if "gb18030" not in encs:
        encs.append("gb18030")
    return encs


def _decode_bytes(raw: bytes) -> str:
    """Decode terminal output cleanly: UTF-8 first, then Windows OEM/ANSI codepage fallback."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        if os.name == "nt":
            for enc in _windows_fallback_encodings():
                try:
                    return raw.decode(enc)
                except (UnicodeDecodeError, LookupError):
                    continue
            return raw.decode(_windows_fallback_encodings()[0], "replace")
        return raw.decode("utf-8", "replace")


def _clean(text: str) -> str:
    """Strip ANSI escapes and normalise carriage returns for display."""
    text = ANSI_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text


def _subprocess_group_kwargs() -> dict[str, Any]:
    """Return platform-appropriate process-group isolation kwargs."""
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return {"creationflags": flags}
    return {"start_new_session": True}


def _kill_process_tree(proc: asyncio.subprocess.Process, signum: int | None = None) -> None:
    """Terminate a child process and its descendants cross-platform."""
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
                timeout=5,
                check=False,
            )
            return
        except Exception:
            pass
        try:
            proc.kill()
        except Exception:
            pass
        return
    sig = signum if signum is not None else getattr(signal, "SIGKILL", signal.SIGTERM)
    try:
        os.killpg(os.getpgid(proc.pid), sig)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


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


def _available_windows_shells() -> list[str]:
    shells: list[str] = []
    if shutil.which("pwsh") or shutil.which("pwsh.exe"):
        shells.append("pwsh")
    if shutil.which("powershell.exe") or shutil.which("powershell"):
        shells.append("powershell")
    if os.environ.get("COMSPEC") or shutil.which("cmd.exe"):
        shells.append("cmd")
    return shells or ["powershell", "cmd"]


def _available_posix_shells() -> list[str]:
    shells: list[str] = []
    for name in ("zsh", "bash", "sh"):
        if shutil.which(name) or os.path.exists(f"/bin/{name}"):
            shells.append(name)
    return shells or ["sh"]


def _posix_shell_executable(shell: str) -> str | None:
    s = (shell or "").strip().lower()
    if s in {"zsh", "bash", "sh"}:
        found = shutil.which(s)
        if found:
            return found
        candidate = f"/bin/{s}"
        if os.path.exists(candidate):
            return candidate
    return None


def _default_shell_name() -> str:
    if os.name == "nt":
        avail = _available_windows_shells()
        return "powershell" if "powershell" in avail else avail[0]
    env_name = Path(os.environ.get("SHELL", "/bin/sh")).name.lower()
    avail = _available_posix_shells()
    return env_name if env_name in avail else avail[0]


def _default_terminal_dir():
    cwd = Path.cwd().resolve()
    if (env("DATA_DIR") and cwd.is_relative_to(data_dir().resolve())) or any(
            x.casefold() in {"cyberfox", ".ccode", ".cyberfox"} for x in cwd.parts):
        return Path.home()
    return cwd


class TerminalSession:
    """Persistent, policy-gated shell for one ccode server process."""

    def __init__(self, cwd: str | None = None, policy: str = "safe",
                 session_id: str = "default", state_path: Path | None = None,
                 shell: str | None = None) -> None:
        self.session_id = session_id
        self.state_path = state_path
        saved_shell: str | None = None
        if state_path and state_path.exists():
            try:
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                if os.path.isdir(saved.get("cwd", "")):
                    cwd = saved["cwd"]
                policy = saved.get("policy", policy)
                saved_shell = saved.get("shell")
            except (OSError, ValueError, TypeError):
                pass
        self.cwd = str(Path(cwd or _default_terminal_dir()).expanduser())
        self.policy = policy if policy in ("off", "safe", "trust") else "safe"
        default_shell = _default_shell_name()
        chosen_shell = shell or saved_shell or default_shell
        if os.name == "nt":
            valid = set(_available_windows_shells())
            self.shell = chosen_shell if chosen_shell in valid else default_shell
        else:
            valid = set(_available_posix_shells())
            self.shell = chosen_shell if chosen_shell in valid else default_shell
        self.history: list[TermEntry] = []
        self.pending: dict[int, TermEntry] = {}
        self._approval_results: dict[int, dict] = {}
        self._approval_waiters: dict[int, asyncio.Future] = {}
        self.session_allowed_prefixes: set[str] = set()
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

    def set_shell(self, shell: str) -> str:
        valid = _available_windows_shells() if os.name == "nt" else _available_posix_shells()
        candidate = (shell or "").strip().lower()
        if candidate in valid:
            previous = self.shell
            self.shell = candidate
            try:
                self._persist_policy()
            except OSError:
                self.shell = previous
                raise
        return self.shell

    def _persist_policy(self) -> None:
        # Policy and active shell belong to this session, just like cwd.
        if self.state_path:
            write_json_atomic(self.state_path, {"cwd": self.cwd, "policy": self.policy, "shell": self.shell})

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

    @staticmethod
    def command_prefix_key(command: str) -> str | None:
        """Extract a safe, single-command prefix for session-scoped approval memory.

        Never remembers shell-chained commands (;, &&, ||, |, $(), ``) or privilege
        escalation commands (sudo, su, eval, exec, iex).
        """
        cmd = (command or "").strip()
        if not cmd or re.search(r"[;|&`\n]|\$\(", cmd):
            return None
        parts = cmd.split()
        if not parts:
            return None
        first = parts[0].lower()
        if first in {"sudo", "su", "eval", "exec", "iex", "invoke-expression"}:
            return None
        two_word = {
            "git", "brew", "apt", "apt-get", "yum", "dnf", "pacman", "winget",
            "choco", "scoop", "pip", "pip3", "npm", "yarn", "pnpm", "docker",
            "kubectl", "terraform", "launchctl", "systemctl", "service", "defaults",
            "reg", "sc", "netsh",
        }
        if first in two_word and len(parts) >= 2 and not parts[1].startswith("-"):
            return f"{first} {parts[1].lower()}"
        return first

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
        prefix = self.command_prefix_key(cmd)
        if prefix and prefix in self.session_allowed_prefixes:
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
            run_cwd = self.cwd if os.path.isdir(self.cwd) else str(Path.home())
            temp_cmd_script: str | None = None
            try:
                if os.name == "nt":
                    if self.shell == "cmd":
                        cmd_exe = os.environ.get("COMSPEC") or shutil.which("cmd.exe") or "cmd.exe"
                        # Execute via a temporary .cmd file so each line is parsed separately:
                        # %ERRORLEVEL% and %CD% reflect post-command state, `!` is untouched,
                        # and multi-line commands/pipes work without cmd /C caret-escaping bugs.
                        fd, temp_cmd_script = tempfile.mkstemp(prefix="ccode_cmd_", suffix=".cmd")
                        with os.fdopen(fd, "w", encoding="utf-8", newline="\r\n") as fh:
                            fh.write(
                                "@echo off\n"
                                "chcp 65001 >nul\n"
                                f"{command}\n"
                                "set __cf_rc=%ERRORLEVEL%\n"
                                "echo.\n"
                                f"echo {marker}%__cf_rc%^|%CD%\n"
                                "exit /b %__cf_rc%\n"
                            )
                        proc = await asyncio.create_subprocess_exec(
                            cmd_exe, "/D", "/Q", "/C", temp_cmd_script,
                            cwd=run_cwd,
                            env=env,
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.STDOUT,
                            stdin=asyncio.subprocess.DEVNULL,
                            **_subprocess_group_kwargs(),
                        )
                    else:
                        ps_exe = (
                            (shutil.which("pwsh") or shutil.which("pwsh.exe"))
                            if self.shell == "pwsh"
                            else (shutil.which("powershell.exe") or shutil.which("powershell"))
                        ) or "powershell.exe"
                        ps_script = (
                            "[Console]::InputEncoding = [Console]::OutputEncoding = $OutputEncoding = [System.Text.UTF8Encoding]::new($false)\n"
                            "$ProgressPreference = 'SilentlyContinue'\n"
                            "$global:LASTEXITCODE = 0\n"
                            f"{command}\n"
                            "$__cf_ok = $?\n"
                            "$__cf_rc = if ($null -ne $LASTEXITCODE -and $LASTEXITCODE -ne 0) { [int]$LASTEXITCODE } "
                            "elseif ($__cf_ok) { 0 } else { 1 }\n"
                            f"Write-Output \"`n{marker}$__cf_rc|$((Get-Location).ProviderPath)\"\n"
                        )
                        proc = await asyncio.create_subprocess_exec(
                            ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                            "-Command", ps_script,
                            cwd=run_cwd,
                            env=env,
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.STDOUT,
                            stdin=asyncio.subprocess.DEVNULL,
                            **_subprocess_group_kwargs(),
                        )
                else:
                    script = (
                        f"{command}\n"
                        f"__cf_rc=$?\n"
                        f"printf '\\n{marker}%s|%s\\n' \"$__cf_rc\" \"$PWD\"\n"
                    )
                    proc = await asyncio.create_subprocess_shell(
                        script,
                        cwd=run_cwd,
                        env=env,
                        executable=_posix_shell_executable(self.shell),
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.STDOUT,
                        stdin=asyncio.subprocess.DEVNULL,
                        **_subprocess_group_kwargs(),
                    )
            except Exception as exc:
                if temp_cmd_script:
                    try:
                        os.unlink(temp_cmd_script)
                    except OSError:
                        pass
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
                        if position > 0 and suffix[position - 1:position] == b'\r':
                            position -= 1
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
                if temp_cmd_script:
                    try:
                        os.unlink(temp_cmd_script)
                    except OSError:
                        pass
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
            win_utf8 = codecs.getincrementaldecoder('utf-8')(errors='strict')
            win_use_utf8 = True
            while chunk := await proc.stdout.read(65536):
                total += len(chunk)
                if archive is not None:
                    if os.name == "nt":
                        if win_use_utf8:
                            try:
                                archive.write(win_utf8.decode(chunk))
                            except UnicodeDecodeError:
                                leftover = win_utf8.getstate()[0]
                                win_use_utf8 = False
                                archive.write(_decode_bytes(leftover + chunk))
                        else:
                            archive.write(_decode_bytes(chunk))
                    else:
                        archive.write(decoder.decode(chunk))
                remaining = max(0, self.max_output - len(buf))
                buf.extend(chunk[:remaining])
                tail.extend(chunk)
                del tail[:-8192]
            if archive is not None:
                if os.name == "nt":
                    if win_use_utf8:
                        try:
                            archive.write(win_utf8.decode(b'', final=True))
                        except UnicodeDecodeError:
                            archive.write(_decode_bytes(win_utf8.getstate()[0]))
                else:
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
        _kill_process_tree(proc)

    def _parse(self, raw: bytes, marker: str) -> tuple[str, int | None, str]:
        text = _clean(_decode_bytes(raw))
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
            run_cwd = self.cwd if os.path.isdir(self.cwd) else str(Path.home())
            if os.name == "nt":
                if self.shell == "cmd":
                    cmd_exe = os.environ.get("COMSPEC") or shutil.which("cmd.exe") or "cmd.exe"
                    proc = await asyncio.create_subprocess_exec(
                        cmd_exe, "/D", "/C", f"chcp 65001 >nul & {command}",
                        cwd=run_cwd,
                        env=self._build_env(),
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.STDOUT,
                        stdin=asyncio.subprocess.PIPE,
                        **_subprocess_group_kwargs(),
                    )
                else:
                    ps_exe = (
                        (shutil.which("pwsh") or shutil.which("pwsh.exe"))
                        if self.shell == "pwsh"
                        else (shutil.which("powershell.exe") or shutil.which("powershell"))
                    ) or "powershell.exe"
                    proc = await asyncio.create_subprocess_exec(
                        ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-Command",
                        "[Console]::OutputEncoding = $OutputEncoding = [System.Text.UTF8Encoding]::new($false)\n" + command,
                        cwd=run_cwd,
                        env=self._build_env(),
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.STDOUT,
                        stdin=asyncio.subprocess.PIPE,
                        **_subprocess_group_kwargs(),
                    )
            else:
                proc = await asyncio.create_subprocess_shell(
                    command,
                    cwd=run_cwd,
                    env=self._build_env(),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    stdin=asyncio.subprocess.PIPE,
                    **_subprocess_group_kwargs(),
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
                new_lines = _clean(_decode_bytes(chunk)).splitlines()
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
        sigkill = getattr(signal, "SIGKILL", signal.SIGTERM)
        signum = {"TERM": signal.SIGTERM, "KILL": sigkill, "INT": signal.SIGINT}.get(sig.upper(), signal.SIGTERM)
        _kill_process_tree(job.proc, signum)
        try:
            await asyncio.wait_for(job.proc.wait(), timeout=5)
        except asyncio.TimeoutError:
            _kill_process_tree(job.proc, sigkill)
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
        shell_label = (
            self.shell
            if os.name == "nt"
            else os.environ.get("SHELL", "/bin/sh")
        )
        lines = [
            f"cwd     : {self.cwd}",
            f"shell   : {shell_label}",
            f"policy  : {self.policy}",
            f"platform: {platform.system()} {platform.machine()}",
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
            "shell": self.shell,
            "shells": _available_windows_shells() if os.name == "nt" else _available_posix_shells(),
            "platform": "windows" if os.name == "nt" else platform.system().lower(),
            "pty": True,
            "running": bool(self._foreground_proc and self._foreground_proc.returncode is None),
            "cwd": self.cwd,
            "last_id": self._seq,
            "entries": entries,
            "recent": [e.brief(1200) for e in recent_map.values()],
            "pending": [e.brief() for e in self.pending.values()],
            "session_allowed": sorted(self.session_allowed_prefixes),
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

    def approve(self, entry_id: int, allow: bool, source: str = "user", remember: bool = False) -> dict[str, Any]:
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
        remembered_prefix = None
        if remember:
            prefix = self.command_prefix_key(entry.command)
            if prefix:
                self.session_allowed_prefixes.add(prefix)
                remembered_prefix = prefix
        return {"ok": True, "approved": True, "command": entry.command,
                "entry_id": entry_id, "entry": entry, "remembered_prefix": remembered_prefix}

    def revoke_session_grant(self, prefix: str | None = None) -> list[str]:
        if prefix:
            self.session_allowed_prefixes.discard(prefix.strip().lower())
        else:
            self.session_allowed_prefixes.clear()
        return sorted(self.session_allowed_prefixes)

    def cancel_current(self) -> dict[str, Any]:
        proc = self._foreground_proc
        if proc and proc.returncode is None:
            self._cancel_requested = True
            self._kill(proc)
            return {"ok": True, "status": "cancelling"}
        return {"ok": True, "status": "idle"}

    def reset(self) -> dict[str, Any]:
        self.cwd = str(_default_terminal_dir())
        self.history.clear()
        self.pending.clear()
        self.session_allowed_prefixes.clear()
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
