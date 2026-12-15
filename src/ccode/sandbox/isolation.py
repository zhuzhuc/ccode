"""S01 Process Isolation, S04 Task Workspaces, S05 Resource Limits, S06 Credential Inspection, S10 Cleanup, S12 Fail-Closed."""
from __future__ import annotations

import asyncio
import atexit
import ctypes
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

if os.name != "nt":
    import resource


class SandboxInitError(RuntimeError):
    """S12: Raised when sandbox/isolation initialization fails; callers must never silently downgrade."""


# ─── S01: Platform Sandbox Evaluator ─────────────────────────────────────────

def evaluate_platform_isolation() -> dict[str, Any]:
    """S01: Evaluate actual OS-level isolation primitives available on macOS, Windows, or Linux."""
    sys_name = sys.platform
    seatbelt_path = Path("/usr/bin/sandbox-exec")
    seatbelt_available = sys_name == "darwin" and seatbelt_path.is_file() and os.access(seatbelt_path, os.X_OK)

    appcontainer_available = False
    job_objects_available = False
    if os.name == "nt":
        try:
            userenv = ctypes.windll.userenv
            appcontainer_available = hasattr(userenv, "CreateAppContainerProfile")
        except Exception:
            appcontainer_available = False
        try:
            k32 = ctypes.windll.kernel32
            job_objects_available = hasattr(k32, "CreateJobObjectW") and hasattr(k32, "AssignProcessToJobObject")
        except Exception:
            job_objects_available = False

    rlimit_available = os.name != "nt"

    if sys_name == "darwin":
        mechanism = "macos_seatbelt_and_rlimit" if seatbelt_available else "posix_pgid_rlimit"
        effective_level = "os_sandbox" if seatbelt_available else "process_limits"
        notes = (
            "macOS Seatbelt (/usr/bin/sandbox-exec) 可用，可对子进程施加目录写边界与网络阻断，配合 POSIX rlimit 与进程组回收。"
            if seatbelt_available
            else "未检测到 /usr/bin/sandbox-exec，仅可使用进程组与 rlimit 边界。"
        )
    elif os.name == "nt":
        mechanism = "windows_job_object" if job_objects_available else "windows_process_tree"
        effective_level = "os_job_object" if job_objects_available else "process_limits"
        notes = (
            "Windows Job Objects 可用（进程树终止与内存限额）；"
            + ("AppContainer API（userenv.dll）已检测到，适合后续受限子进程隔离。" if appcontainer_available else "未检测到 AppContainer API。")
        )
    else:
        mechanism = "posix_pgid_rlimit"
        effective_level = "process_limits"
        notes = "POSIX 进程组（setsid）+ rlimit（CPU/内存/文件大小限额）。"

    return {
        "platform": sys_name,
        "arch": platform.machine(),
        "os_sandbox_mechanism": mechanism,
        "effective_level": effective_level,
        "seatbelt_available": seatbelt_available,
        "appcontainer_available": appcontainer_available,
        "job_objects_available": job_objects_available,
        "rlimit_available": rlimit_available,
        "notes": notes,
    }


# ─── S06: Credential Isolation Inspector ─────────────────────────────────────

def inspect_credential_isolation() -> dict[str, Any]:
    """S06: Inspect active OS credential isolation (macOS Keychain / Windows DPAPI & Credential Manager)."""
    from ccode.configuration import credentials_path, env as cfg_env, list_saved_credentials

    sys_name = sys.platform
    keychain_bin = Path("/usr/bin/security")
    keychain_available = sys_name == "darwin" and keychain_bin.is_file() and os.access(keychain_bin, os.X_OK)
    dpapi_available = False
    credman_available = False
    if os.name == "nt":
        try:
            dpapi_available = hasattr(ctypes.windll.crypt32, "CryptProtectData")
        except Exception:
            dpapi_available = False
        try:
            credman_available = hasattr(ctypes.windll.advapi32, "CredWriteW")
        except Exception:
            credman_available = False

    vault_path = credentials_path()
    file_mode_ok = True
    if os.name != "nt" and vault_path.is_file():
        try:
            file_mode_ok = (vault_path.stat().st_mode & 0o077) == 0
        except OSError:
            file_mode_ok = False

    try:
        saved = list_saved_credentials()
    except Exception:
        saved = {}
    encrypted_providers = [p for p, meta in saved.items() if isinstance(meta, dict) and meta.get("encrypted")]
    configured_providers = [p for p, meta in saved.items() if isinstance(meta, dict) and meta.get("configured")]

    if sys_name == "darwin" and keychain_available and not cfg_env("CREDENTIALS_PATH"):
        backend = "macos_keychain"
    elif os.name == "nt" and dpapi_available:
        backend = "windows_dpapi"
    else:
        backend = "restricted_local_file"

    return {
        "backend": backend,
        "keychain_available": keychain_available,
        "dpapi_available": dpapi_available,
        "credential_manager_available": credman_available,
        "vault_permissions_strict": file_mode_ok,
        "per_slot_account_isolation": True,
        "configured_providers": configured_providers,
        "encrypted_providers": encrypted_providers,
    }


# ─── S04: TaskWorkspaceManager ───────────────────────────────────────────────

@dataclass(slots=True)
class TaskWorkspace:
    task_id: str
    conversation_id: str
    path: Path
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "conversation_id": self.conversation_id,
            "path": str(self.path),
            "exists": self.path.is_dir(),
            "created_at": self.created_at,
        }


class TaskWorkspaceManager:
    """S04: Allocates an isolated temporary workspace directory per task and cleans it up on finish/abort."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = Path(base_dir)
        self._workspaces: dict[str, TaskWorkspace] = {}

    def initialize(self) -> None:
        try:
            self.base_dir.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                os.chmod(self.base_dir, 0o700)
        except OSError as exc:
            raise SandboxInitError(f"无法初始化隔离临时工作区目录 {self.base_dir}：{exc}") from exc

    def create(self, conversation_id: str, task_id: str) -> TaskWorkspace:
        if task_id in self._workspaces and self._workspaces[task_id].path.is_dir():
            return self._workspaces[task_id]
        self.initialize()
        safe_cid = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in (conversation_id or "conv"))[:48]
        safe_tid = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in (task_id or "task"))[:48]
        ws_dir = (self.base_dir / f"{safe_cid}_{safe_tid}").resolve(strict=False)
        try:
            ws_dir.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                os.chmod(ws_dir, 0o700)
        except OSError as exc:
            raise SandboxInitError(f"创建任务临时工作区失败：{exc}") from exc
        ws = TaskWorkspace(task_id=task_id, conversation_id=conversation_id, path=ws_dir)
        self._workspaces[task_id] = ws
        return ws

    def get(self, task_id: str) -> TaskWorkspace | None:
        return self._workspaces.get(task_id)

    def cleanup_task(self, task_id: str) -> bool:
        ws = self._workspaces.pop(task_id, None)
        if ws is None:
            return False
        shutil.rmtree(ws.path, ignore_errors=True)
        return not ws.path.exists()

    def cleanup_conversation(self, conversation_id: str) -> int:
        removed = 0
        for tid in [tid for tid, ws in list(self._workspaces.items()) if ws.conversation_id == conversation_id]:
            if self.cleanup_task(tid):
                removed += 1
        return removed

    def cleanup_all(self) -> int:
        removed = 0
        for tid in list(self._workspaces):
            if self.cleanup_task(tid):
                removed += 1
        return removed

    def list_active(self, conversation_id: str | None = None) -> list[dict[str, Any]]:
        items = list(self._workspaces.values())
        if conversation_id:
            items = [ws for ws in items if ws.conversation_id == conversation_id]
        return [ws.to_dict() for ws in items]


# ─── S05 & S10: ResourceLimits, Process Tracker & SandboxedProcessRunner ─────

@dataclass(slots=True)
class ResourceLimits:
    cpu_seconds: int = 30
    memory_mb: int = 512
    wall_timeout_s: float = 30.0
    max_file_mb: int = 64
    max_output_bytes: int = 65536

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TrackedProcess:
    pid: int
    task_id: str
    conversation_id: str
    pgid: int | None = None
    job_handle: int | None = None
    temp_files: list[Path] = field(default_factory=list)
    started_at: float = field(default_factory=time.time)


@dataclass(slots=True)
class IsolatedRunResult:
    ok: bool
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    killed_for_limit: bool = False
    os_sandbox_applied: bool = False
    sandbox_mechanism: str = ""
    duration_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _sbpl_quote(path: Path) -> str:
    return str(path.resolve(strict=False)).replace("\\", "\\\\").replace('"', '\\"')


def build_macos_seatbelt_profile(
    writable_dirs: list[Path],
    *,
    allow_network: bool = False,
) -> str:
    """Build a minimal macOS Seatbelt SBPL profile restricting writes and optionally blocking network."""
    lines = [
        "(version 1)",
        "(allow default)",
        "(deny file-write*)",
        '(allow file-write* (literal "/dev/null") (literal "/dev/zero") (literal "/dev/tty") (literal "/dev/dtracehelper"))',
    ]
    seen: set[str] = set()
    for d in writable_dirs:
        q = _sbpl_quote(d)
        if q not in seen:
            seen.add(q)
            lines.append(f'(allow file-write* (subpath "{q}"))')
    if not allow_network:
        lines.append("(deny network-outbound)")
        lines.append("(deny network-inbound)")
    return "\n".join(lines) + "\n"


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            try:
                code = ctypes.c_ulong(0)
                if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return False
                return code.value == 259
            finally:
                k32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _terminate_tracked_process(tp: TrackedProcess) -> None:
    """S10: Reliably kill process tree / group and remove temporary sandbox artifacts."""
    try:
        if os.name == "nt":
            if tp.job_handle:
                try:
                    ctypes.windll.kernel32.TerminateJobObject(tp.job_handle, 1)
                    ctypes.windll.kernel32.CloseHandle(tp.job_handle)
                except Exception:
                    pass
                tp.job_handle = None
            elif _pid_alive(tp.pid):
                subprocess.run(
                    ["taskkill", "/PID", str(tp.pid), "/T", "/F"],
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
        else:
            target_pgid = tp.pgid or tp.pid
            if target_pgid > 0:
                try:
                    os.killpg(target_pgid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    try:
                        os.kill(tp.pid, signal.SIGTERM)
                    except OSError:
                        pass
                deadline = time.monotonic() + 0.35
                while time.monotonic() < deadline and _pid_alive(tp.pid):
                    time.sleep(0.02)
                if _pid_alive(tp.pid):
                    try:
                        os.killpg(target_pgid, signal.SIGKILL)
                    except OSError:
                        try:
                            os.kill(tp.pid, signal.SIGKILL)
                        except OSError:
                            pass
    finally:
        for f in tp.temp_files:
            try:
                if f.is_dir():
                    shutil.rmtree(f, ignore_errors=True)
                elif f.exists():
                    f.unlink(missing_ok=True)
            except OSError:
                pass
        tp.temp_files.clear()


class SandboxedProcessRunner:
    """S01 + S05 + S10: Executes commands under OS sandbox + resource limits with guaranteed cleanup."""

    def __init__(self) -> None:
        self._tracked: dict[int, TrackedProcess] = {}
        self._platform_info = evaluate_platform_isolation()
        atexit.register(self.cleanup_all)

    @property
    def platform_info(self) -> dict[str, Any]:
        return dict(self._platform_info)

    def active_processes(self, *, task_id: str | None = None, conversation_id: str | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for pid, tp in list(self._tracked.items()):
            if not _pid_alive(pid):
                _terminate_tracked_process(tp)
                self._tracked.pop(pid, None)
                continue
            if task_id and tp.task_id != task_id:
                continue
            if conversation_id and tp.conversation_id != conversation_id:
                continue
            out.append({
                "pid": tp.pid,
                "pgid": tp.pgid,
                "task_id": tp.task_id,
                "conversation_id": tp.conversation_id,
                "started_at": tp.started_at,
            })
        return out

    def cleanup_task(self, task_id: str) -> int:
        cleaned = 0
        for pid, tp in list(self._tracked.items()):
            if tp.task_id == task_id:
                self._tracked.pop(pid, None)
                _terminate_tracked_process(tp)
                cleaned += 1
        return cleaned

    def cleanup_conversation(self, conversation_id: str) -> int:
        cleaned = 0
        for pid, tp in list(self._tracked.items()):
            if tp.conversation_id == conversation_id:
                self._tracked.pop(pid, None)
                _terminate_tracked_process(tp)
                cleaned += 1
        return cleaned

    def cleanup_all(self) -> int:
        cleaned = 0
        for pid, tp in list(self._tracked.items()):
            self._tracked.pop(pid, None)
            _terminate_tracked_process(tp)
            cleaned += 1
        return cleaned

    async def run(
        self,
        argv: list[str],
        *,
        cwd: Path,
        writable_dirs: list[Path],
        conversation_id: str,
        task_id: str,
        allow_network: bool = False,
        limits: ResourceLimits | None = None,
        use_os_sandbox: bool = True,
        strict_os_sandbox: bool = False,
        env_overrides: dict[str, str] | None = None,
    ) -> IsolatedRunResult:
        lim = limits or ResourceLimits()
        started = time.monotonic()
        temp_files: list[Path] = []
        os_sandbox_applied = False
        mechanism = self._platform_info["os_sandbox_mechanism"]
        exec_argv = list(argv)

        # S01: Apply macOS Seatbelt profile when available
        if use_os_sandbox and sys.platform == "darwin":
            if self._platform_info["seatbelt_available"]:
                try:
                    profile_text = build_macos_seatbelt_profile(writable_dirs, allow_network=allow_network)
                    fd, sb_name = tempfile.mkstemp(prefix="ccode-sb-", suffix=".sb")
                    sb_path = Path(sb_name)
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        fh.write(profile_text)
                    temp_files.append(sb_path)
                    exec_argv = ["/usr/bin/sandbox-exec", "-f", str(sb_path), *argv]
                    os_sandbox_applied = True
                    mechanism = "macos_seatbelt"
                except OSError as exc:
                    if strict_os_sandbox:
                        raise SandboxInitError(f"macOS Seatbelt 初始化失败：{exc}") from exc
            elif strict_os_sandbox:
                raise SandboxInitError("当前 macOS 环境缺少 /usr/bin/sandbox-exec，禁止静默降级。")

        # Build clean subprocess environment (never leak parent auth tokens unnecessarily)
        child_env = {k: v for k, v in os.environ.items() if not k.startswith("CCODE_AUTH_TOKEN")}
        child_env["TMPDIR"] = str(cwd)
        if env_overrides:
            child_env.update(env_overrides)

        preexec = None
        if os.name != "nt":
            cpu_s = max(1, int(lim.cpu_seconds))
            fsize_b = max(1024 * 1024, int(lim.max_file_mb) * 1024 * 1024)
            mem_b = max(64 * 1024 * 1024, int(lim.memory_mb) * 1024 * 1024)

            def _apply_posix_limits() -> None:
                os.setsid()
                try:
                    resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 1))
                except (OSError, ValueError):
                    pass
                try:
                    resource.setrlimit(resource.RLIMIT_FSIZE, (fsize_b, fsize_b))
                except (OSError, ValueError):
                    pass
                # Linux supports RLIMIT_AS cleanly; allow headroom for glibc/Python virtual mappings.
                if sys.platform.startswith("linux"):
                    try:
                        as_limit = max(512 * 1024 * 1024, mem_b * 2)
                        resource.setrlimit(resource.RLIMIT_AS, (as_limit, as_limit))
                    except (OSError, ValueError):
                        pass

            preexec = _apply_posix_limits

        kwargs: dict[str, Any] = {
            "cwd": str(cwd),
            "env": child_env,
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
        }
        if os.name != "nt":
            kwargs["preexec_fn"] = preexec
        else:
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)

        proc = await asyncio.create_subprocess_exec(*exec_argv, **kwargs)
        pgid: int | None = None
        if os.name != "nt":
            try:
                pgid = os.getpgid(proc.pid)
            except OSError:
                pgid = proc.pid

        tracked = TrackedProcess(
            pid=proc.pid,
            task_id=task_id,
            conversation_id=conversation_id,
            pgid=pgid,
            temp_files=temp_files,
        )
        self._tracked[proc.pid] = tracked

        timed_out = False
        killed_for_limit = False
        stdout_b = b""
        stderr_b = b""
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=max(0.1, float(lim.wall_timeout_s)))
        except asyncio.TimeoutError:
            timed_out = True
            killed_for_limit = True
            _terminate_tracked_process(tracked)
            try:
                stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=1.0)
            except Exception:
                pass
        except asyncio.CancelledError:
            _terminate_tracked_process(tracked)
            try:
                await asyncio.wait_for(proc.wait(), timeout=1.0)
            except Exception:
                pass
            raise
        finally:
            self._tracked.pop(proc.pid, None)
            _terminate_tracked_process(tracked)

        rc = proc.returncode if proc.returncode is not None else -9
        if rc in (-signal.SIGXCPU if os.name != "nt" else -1, -signal.SIGXFSZ if os.name != "nt" else -1):
            killed_for_limit = True
        dur_ms = int(round((time.monotonic() - started) * 1000))
        max_b = max(1024, int(lim.max_output_bytes))
        return IsolatedRunResult(
            ok=(rc == 0 and not timed_out),
            exit_code=int(rc),
            stdout=stdout_b[:max_b].decode("utf-8", errors="replace"),
            stderr=stderr_b[:max_b].decode("utf-8", errors="replace"),
            timed_out=timed_out,
            killed_for_limit=killed_for_limit,
            os_sandbox_applied=os_sandbox_applied,
            sandbox_mechanism=mechanism,
            duration_ms=dur_ms,
        )
