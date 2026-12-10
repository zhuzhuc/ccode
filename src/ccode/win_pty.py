"""Pure Win32 ctypes Windows Pseudo Console (ConPTY) wrapper (Windows 10 1809+ / 11).

Zero external dependencies: uses `CreatePseudoConsole`, `ResizePseudoConsole`,
and `ClosePseudoConsole` from `kernel32.dll` directly so interactive shells
(PowerShell, pwsh, cmd, Python REPL, SSH) work seamlessly inside the terminal drawer.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import shutil
import threading
from pathlib import Path
from typing import Optional

_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_STARTF_USESTDHANDLES = 0x00000100


def _pack_coord(cols: int, rows: int) -> int:
    c = max(20, min(400, int(cols)))
    r = max(6, min(120, int(rows)))
    return (c & 0xFFFF) | ((r & 0xFFFF) << 16)


class _SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("nLength", wt.DWORD),
        ("lpSecurityDescriptor", wt.LPVOID),
        ("bInheritHandle", wt.BOOL),
    ]


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("lpReserved", wt.LPWSTR),
        ("lpDesktop", wt.LPWSTR),
        ("lpTitle", wt.LPWSTR),
        ("dwX", wt.DWORD),
        ("dwY", wt.DWORD),
        ("dwXSize", wt.DWORD),
        ("dwYSize", wt.DWORD),
        ("dwXCountChars", wt.DWORD),
        ("dwYCountChars", wt.DWORD),
        ("dwFillAttribute", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("wShowWindow", wt.WORD),
        ("cbReserved2", wt.WORD),
        ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
        ("hStdInput", wt.HANDLE),
        ("hStdOutput", wt.HANDLE),
        ("hStdError", wt.HANDLE),
    ]


class _STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [
        ("StartupInfo", _STARTUPINFOW),
        ("lpAttributeList", wt.LPVOID),
    ]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wt.HANDLE),
        ("hThread", wt.HANDLE),
        ("dwProcessId", wt.DWORD),
        ("dwThreadId", wt.DWORD),
    ]


def conpty_supported() -> bool:
    if os.name != "nt":
        return False
    return hasattr(ctypes.windll.kernel32, "CreatePseudoConsole")


def _resolve_shell_cmdline(shell: str) -> str:
    s = (shell or "powershell").strip().lower()
    if s == "cmd":
        return "cmd.exe"
    if s == "pwsh":
        pwsh = shutil.which("pwsh")
        if pwsh:
            return f'"{pwsh}" -NoLogo'
    ps = shutil.which("powershell.exe") or "powershell.exe"
    return f'"{ps}" -NoLogo'


class WindowsConPty:
    """Interactive Windows ConPTY session backed by a real shell process."""

    def __init__(self, *, cwd: str | Path | None = None, shell: str = "powershell", cols: int = 100, rows: int = 24) -> None:
        if not conpty_supported():
            raise RuntimeError("当前系统不支持 Windows ConPTY（需要 Windows 10 1809+ 或 Windows 11）")

        self._lock = threading.Lock()
        self._closed = False
        self._hpc: int = 0
        self._in_write: int = 0
        self._out_read: int = 0
        self._proc_handle: int = 0
        self._thread_handle: int = 0
        self._attr_buf = None
        self.pid: int = 0

        k32 = ctypes.windll.kernel32
        k32.CreatePipe.argtypes = [
            ctypes.POINTER(wt.HANDLE),
            ctypes.POINTER(wt.HANDLE),
            ctypes.POINTER(_SECURITY_ATTRIBUTES),
            wt.DWORD,
        ]
        k32.CreatePipe.restype = wt.BOOL
        k32.CreatePseudoConsole.argtypes = [wt.DWORD, wt.HANDLE, wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
        k32.CreatePseudoConsole.restype = ctypes.c_long
        k32.ResizePseudoConsole.argtypes = [wt.HANDLE, wt.DWORD]
        k32.ResizePseudoConsole.restype = ctypes.c_long
        k32.ClosePseudoConsole.argtypes = [wt.HANDLE]
        k32.ClosePseudoConsole.restype = None
        k32.InitializeProcThreadAttributeList.argtypes = [wt.LPVOID, wt.DWORD, wt.DWORD, ctypes.POINTER(ctypes.c_size_t)]
        k32.InitializeProcThreadAttributeList.restype = wt.BOOL
        k32.UpdateProcThreadAttribute.argtypes = [
            wt.LPVOID, wt.DWORD, ctypes.c_size_t, wt.LPVOID, ctypes.c_size_t, wt.LPVOID, wt.LPVOID
        ]
        k32.UpdateProcThreadAttribute.restype = wt.BOOL
        k32.DeleteProcThreadAttributeList.argtypes = [wt.LPVOID]
        k32.DeleteProcThreadAttributeList.restype = None
        k32.CreateProcessW.argtypes = [
            wt.LPCWSTR, wt.LPWSTR, wt.LPVOID, wt.LPVOID, wt.BOOL, wt.DWORD,
            wt.LPVOID, wt.LPCWSTR, ctypes.POINTER(_STARTUPINFOEXW), ctypes.POINTER(_PROCESS_INFORMATION)
        ]
        k32.CreateProcessW.restype = wt.BOOL
        k32.ReadFile.argtypes = [wt.HANDLE, wt.LPVOID, wt.DWORD, ctypes.POINTER(wt.DWORD), wt.LPVOID]
        k32.ReadFile.restype = wt.BOOL
        k32.WriteFile.argtypes = [wt.HANDLE, wt.LPCVOID, wt.DWORD, ctypes.POINTER(wt.DWORD), wt.LPVOID]
        k32.WriteFile.restype = wt.BOOL
        k32.CloseHandle.argtypes = [wt.HANDLE]
        k32.CloseHandle.restype = wt.BOOL
        k32.TerminateProcess.argtypes = [wt.HANDLE, wt.UINT]
        k32.TerminateProcess.restype = wt.BOOL
        k32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
        k32.GetExitCodeProcess.restype = wt.BOOL

        self._k32 = k32

        sa = _SECURITY_ATTRIBUTES()
        sa.nLength = ctypes.sizeof(_SECURITY_ATTRIBUTES)
        sa.bInheritHandle = False
        sa.lpSecurityDescriptor = None

        in_read = wt.HANDLE(0)
        in_write = wt.HANDLE(0)
        out_read = wt.HANDLE(0)
        out_write = wt.HANDLE(0)
        if not k32.CreatePipe(ctypes.byref(in_read), ctypes.byref(in_write), ctypes.byref(sa), 0):
            raise OSError("CreatePipe (stdin) 失败")
        if not k32.CreatePipe(ctypes.byref(out_read), ctypes.byref(out_write), ctypes.byref(sa), 0):
            k32.CloseHandle(in_read)
            k32.CloseHandle(in_write)
            raise OSError("CreatePipe (stdout) 失败")

        size = _pack_coord(cols, rows)
        hpc = wt.HANDLE(0)
        hr = k32.CreatePseudoConsole(size, in_read, out_write, 0, ctypes.byref(hpc))
        k32.CloseHandle(in_read)
        k32.CloseHandle(out_write)
        if hr != 0:
            k32.CloseHandle(in_write)
            k32.CloseHandle(out_read)
            raise OSError(f"CreatePseudoConsole 失败 (HRESULT=0x{hr & 0xFFFFFFFF:08X})")

        self._hpc = int(hpc.value or 0)
        self._in_write = int(in_write.value or 0)
        self._out_read = int(out_read.value or 0)

        attr_size = ctypes.c_size_t(0)
        k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(attr_size))
        attr_buf = ctypes.create_string_buffer(attr_size.value)
        if not k32.InitializeProcThreadAttributeList(attr_buf, 1, 0, ctypes.byref(attr_size)):
            self.close()
            raise OSError("InitializeProcThreadAttributeList 失败")
        self._attr_buf = attr_buf

        if not k32.UpdateProcThreadAttribute(
            attr_buf,
            0,
            _PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
            self._hpc,
            ctypes.sizeof(wt.HANDLE),
            None,
            None,
        ):
            self.close()
            raise OSError("UpdateProcThreadAttribute 失败")

        si = _STARTUPINFOEXW()
        si.StartupInfo.cb = ctypes.sizeof(_STARTUPINFOEXW)
        si.StartupInfo.dwFlags = _STARTF_USESTDHANDLES
        si.lpAttributeList = ctypes.cast(attr_buf, wt.LPVOID)

        pi = _PROCESS_INFORMATION()
        cmdline = ctypes.create_unicode_buffer(_resolve_shell_cmdline(shell))
        work_dir = str(Path(cwd).resolve()) if cwd and Path(cwd).exists() else str(Path.cwd())
        ok = k32.CreateProcessW(
            None,
            cmdline,
            None,
            None,
            False,
            _EXTENDED_STARTUPINFO_PRESENT | _CREATE_UNICODE_ENVIRONMENT,
            None,
            work_dir,
            ctypes.byref(si),
            ctypes.byref(pi),
        )
        if not ok:
            err = ctypes.GetLastError()
            self.close()
            raise OSError(f"启动 ConPTY Shell 失败 (WinError {err})")

        self._proc_handle = int(pi.hProcess or 0)
        self._thread_handle = int(pi.hThread or 0)
        self.pid = int(pi.dwProcessId)

    def read_chunk(self, max_bytes: int = 4096) -> bytes:
        handle = self._out_read
        if self._closed or not handle:
            return b""
        buf = ctypes.create_string_buffer(max_bytes)
        read_len = wt.DWORD(0)
        ok = self._k32.ReadFile(handle, buf, max_bytes, ctypes.byref(read_len), None)
        if not ok or read_len.value == 0:
            return b""
        return buf.raw[: read_len.value]

    def write(self, data: bytes) -> bool:
        if not data:
            return True
        with self._lock:
            if self._closed or not self._in_write:
                return False
            written = wt.DWORD(0)
            ok = self._k32.WriteFile(self._in_write, data, len(data), ctypes.byref(written), None)
            return bool(ok)

    def resize(self, cols: int, rows: int) -> bool:
        with self._lock:
            if self._closed or not self._hpc:
                return False
            return self._k32.ResizePseudoConsole(self._hpc, _pack_coord(cols, rows)) == 0

    def exit_code(self) -> Optional[int]:
        if not self._proc_handle:
            return None
        code = wt.DWORD(0)
        if self._k32.GetExitCodeProcess(self._proc_handle, ctypes.byref(code)):
            return None if code.value == 259 else int(code.value)
        return None

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            k32 = self._k32
            if self._hpc:
                k32.ClosePseudoConsole(self._hpc)
                self._hpc = 0
            if self._in_write:
                k32.CloseHandle(self._in_write)
                self._in_write = 0
            if self._out_read:
                k32.CloseHandle(self._out_read)
                self._out_read = 0
            if self._proc_handle:
                code = wt.DWORD(0)
                if k32.GetExitCodeProcess(self._proc_handle, ctypes.byref(code)) and code.value == 259:
                    k32.TerminateProcess(self._proc_handle, 0)
                k32.CloseHandle(self._proc_handle)
                self._proc_handle = 0
            if self._thread_handle:
                k32.CloseHandle(self._thread_handle)
                self._thread_handle = 0
            if self._attr_buf is not None:
                k32.DeleteProcThreadAttributeList(self._attr_buf)
                self._attr_buf = None
