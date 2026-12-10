"""Pure POSIX interactive pseudo-terminal (PTY) wrapper for macOS & Linux.

Zero external dependencies: uses Python's standard `pty`, `termios`, `fcntl`,
and `subprocess` modules so interactive shells (zsh, bash, sh, Python REPL,
vim/htop/ssh) work seamlessly inside the terminal drawer alongside Windows ConPTY.
"""

from __future__ import annotations

import errno
import os
import select
import shutil
import signal
import struct
import subprocess
import threading
from pathlib import Path
from typing import Optional

try:
    import fcntl
    import pty
    import termios
except ImportError:  # pragma: no cover - non-POSIX platforms
    fcntl = None  # type: ignore[assignment]
    pty = None  # type: ignore[assignment]
    termios = None  # type: ignore[assignment]


def posix_pty_supported() -> bool:
    return os.name == "posix" and pty is not None and fcntl is not None and termios is not None


def _resolve_posix_shell(shell: str) -> list[str]:
    s = (shell or "").strip().lower()
    if s in {"zsh", "/bin/zsh"}:
        exe = shutil.which("zsh") or "/bin/zsh"
        if os.path.exists(exe):
            return [exe, "-i"]
    if s in {"bash", "/bin/bash"}:
        exe = shutil.which("bash") or "/bin/bash"
        if os.path.exists(exe):
            return [exe, "-i"]
    if s in {"sh", "/bin/sh"}:
        exe = shutil.which("sh") or "/bin/sh"
        return [exe, "-i"]
    env_shell = os.environ.get("SHELL", "").strip()
    if env_shell and os.path.exists(env_shell):
        return [env_shell, "-i"]
    for candidate in ("/bin/zsh", "/bin/bash", "/bin/sh"):
        if os.path.exists(candidate):
            return [candidate, "-i"]
    return ["/bin/sh", "-i"]


def _set_winsize(fd: int, cols: int, rows: int) -> None:
    if fcntl is None or termios is None:
        return
    c = max(20, min(400, int(cols)))
    r = max(6, min(120, int(rows)))
    winsize = struct.pack("HHHH", r, c, 0, 0)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)


class PosixPty:
    """Interactive POSIX PTY session backed by a real shell process."""

    def __init__(
        self,
        *,
        cwd: str | Path | None = None,
        shell: str = "zsh",
        cols: int = 100,
        rows: int = 24,
    ) -> None:
        if not posix_pty_supported():
            raise RuntimeError("当前系统不支持 POSIX PTY 交互终端")

        self._lock = threading.Lock()
        self._closed = False
        self._master_fd: int = -1
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self.pid: int = 0

        master_fd, slave_fd = pty.openpty()
        try:
            _set_winsize(slave_fd, cols, rows)
            work_dir = str(cwd) if cwd and os.path.isdir(str(cwd)) else os.path.expanduser("~")
            argv = _resolve_posix_shell(shell)
            env = dict(os.environ)
            env.setdefault("TERM", "xterm-256color")
            env.setdefault("COLORTERM", "truecolor")
            env.setdefault("LANG", "en_US.UTF-8")
            env.setdefault("LC_ALL", "en_US.UTF-8")
            # Prevent zsh's EOL '%' marker noise on partial lines
            env.setdefault("PROMPT_EOL_MARK", "")

            def _preexec() -> None:
                os.setsid()
                try:
                    fcntl.ioctl(slave_fd, termios.TIOCSCTTY, 0)
                except OSError:
                    pass

            self._proc = subprocess.Popen(
                argv,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                cwd=work_dir,
                env=env,
                close_fds=True,
                preexec_fn=_preexec,
            )
            self.pid = int(self._proc.pid)
            self._master_fd = master_fd
        except Exception:
            try:
                os.close(master_fd)
            except OSError:
                pass
            raise
        finally:
            try:
                os.close(slave_fd)
            except OSError:
                pass

    def read_chunk(self, max_bytes: int = 4096) -> bytes:
        """Blocking read of PTY output; returns b'' on EOF or close."""
        while True:
            fd = self._master_fd
            if self._closed or fd < 0:
                return b""
            try:
                ready, _, _ = select.select([fd], [], [], 0.25)
                if not ready:
                    if self._closed:
                        return b""
                    if self._proc is not None and self._proc.poll() is not None:
                        # Drain any remaining buffered bytes once before returning EOF
                        try:
                            data = os.read(fd, max_bytes)
                            if data:
                                return data
                        except OSError:
                            pass
                        return b""
                    continue
                data = os.read(fd, max_bytes)
                return data
            except OSError as exc:
                if exc.errno in (errno.EINTR,):
                    continue
                if exc.errno in (errno.EIO, errno.EBADF):
                    return b""
                return b""

    def write(self, data: bytes) -> bool:
        if self._closed or not data:
            return False
        with self._lock:
            fd = self._master_fd
            if self._closed or fd < 0:
                return False
            view = memoryview(data)
            written = 0
            try:
                while written < len(view):
                    n = os.write(fd, view[written:])
                    if n <= 0:
                        return False
                    written += n
                return True
            except OSError:
                return False

    def resize(self, cols: int, rows: int) -> bool:
        if self._closed:
            return False
        with self._lock:
            fd = self._master_fd
            if self._closed or fd < 0:
                return False
            try:
                _set_winsize(fd, cols, rows)
                if self._proc is not None and self._proc.poll() is None:
                    try:
                        os.killpg(os.getpgid(self._proc.pid), signal.SIGWINCH)
                    except OSError:
                        pass
                return True
            except OSError:
                return False

    def exit_code(self) -> Optional[int]:
        proc = self._proc
        if proc is None:
            return None
        return proc.poll()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            fd = self._master_fd
            self._master_fd = -1
            proc = self._proc

        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGHUP)
            except OSError:
                try:
                    proc.terminate()
                except OSError:
                    pass
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except OSError:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                try:
                    proc.wait(timeout=1.0)
                except Exception:
                    pass
