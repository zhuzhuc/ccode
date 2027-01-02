"""Native Windows desktop & system control capabilities for ccode.

Uses Win32 APIs via ctypes (User32/Kernel32) for sub-millisecond window,
clipboard, memory, CPU, and input operations, paired with PowerShell helpers
for process inspection, screenshots, and desktop notifications.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import platform
import shutil
import socket
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any

IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

_PROTECTED_PROCESSES = {
    "system", "idle", "registry", "smss.exe", "csrss.exe", "wininit.exe",
    "services.exe", "lsass.exe", "winlogon.exe", "dwm.exe", "svchost.exe",
}


def _require_windows() -> None:
    if not IS_WINDOWS:
        raise RuntimeError("该功能仅支持 Windows 平台。")


def _run_ps_hidden(script: str, timeout: int = 15) -> tuple[int, str, str]:
    _require_windows()
    ps = shutil.which("powershell.exe") or shutil.which("pwsh") or "powershell.exe"
    full = (
        "[Console]::OutputEncoding = $OutputEncoding = [System.Text.UTF8Encoding]::new($false)\n"
        "$ProgressPreference = 'SilentlyContinue'\n"
        + script
    )
    proc = subprocess.run(
        [ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", full],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


# ---- System Telemetry (Pure Win32, zero-dependency) ----

class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wt.DWORD),
        ("dwMemoryLoad", wt.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wt.DWORD), ("dwHighDateTime", wt.DWORD)]


def _ft_to_int(ft: _FILETIME) -> int:
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


_CPU_LOCK = threading.Lock()
_LAST_CPU_SAMPLE: tuple[int, int, int, float] | None = None
_IPV4_CACHE: tuple[float, str, list[str]] | None = None
_HW_SPEC_CACHE: tuple[str, list[dict[str, Any]]] | None = None


def _cached_hardware_specs() -> tuple[str, list[dict[str, Any]]]:
    """Read CPU model and GPU adapters from Windows registry in <1ms (cached once)."""
    global _HW_SPEC_CACHE
    if _HW_SPEC_CACHE is not None:
        return _HW_SPEC_CACHE
    cpu_model = ""
    gpus: list[dict[str, Any]] = []
    if IS_WINDOWS:
        try:
            import winreg
            try:
                with winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
                ) as k:
                    cpu_model = str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
            except OSError:
                pass

            seen_gpu: set[str] = set()
            base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
                    idx = 0
                    while idx < 32:
                        try:
                            sub = winreg.EnumKey(root, idx)
                            idx += 1
                        except OSError:
                            break
                        if not sub.isdigit():
                            continue
                        try:
                            with winreg.OpenKey(root, sub) as k:
                                desc = str(winreg.QueryValueEx(k, "DriverDesc")[0]).strip()
                                if not desc or desc in seen_gpu:
                                    continue
                                seen_gpu.add(desc)
                                vram_bytes = 0
                                for vname in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                                    try:
                                        raw = winreg.QueryValueEx(k, vname)[0]
                                        if isinstance(raw, bytes):
                                            vram_bytes = int.from_bytes(raw, "little")
                                        elif isinstance(raw, int):
                                            vram_bytes = raw if raw >= 0 else (raw & 0xFFFFFFFF)
                                        if vram_bytes > 0:
                                            break
                                    except OSError:
                                        pass
                                gpus.append({
                                    "name": desc,
                                    "vram_gb": round(vram_bytes / (1024 ** 3), 1) if vram_bytes > 0 else None,
                                })
                        except OSError:
                            continue
            except OSError:
                pass
            # Show discrete / larger VRAM GPUs first
            gpus.sort(key=lambda g: float(g.get("vram_gb") or 0.0), reverse=True)
        except Exception:
            pass
    _HW_SPEC_CACHE = (cpu_model, gpus[:4])
    return _HW_SPEC_CACHE
_NET_SVC_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def _read_system_times() -> tuple[int, int, int] | None:
    k32 = ctypes.windll.kernel32
    idle, kern, user = _FILETIME(), _FILETIME(), _FILETIME()
    if not k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
        return None
    return _ft_to_int(idle), _ft_to_int(kern), _ft_to_int(user)


def _sample_cpu_percent(interval: float = 0.06) -> float:
    """Compute host CPU utilization using cached delta when recent, avoiding blocking sleeps."""
    global _LAST_CPU_SAMPLE
    if not IS_WINDOWS:
        return 0.0
    now = time.monotonic()
    with _CPU_LOCK:
        prev = _LAST_CPU_SAMPLE
    cur = _read_system_times()
    if cur is None:
        return 0.0
    if prev is not None and 0.05 <= (now - prev[3]) <= 30.0:
        d_idle = cur[0] - prev[0]
        d_kern = cur[1] - prev[1]
        d_user = cur[2] - prev[2]
        with _CPU_LOCK:
            _LAST_CPU_SAMPLE = (cur[0], cur[1], cur[2], now)
    else:
        time.sleep(interval)
        cur2 = _read_system_times()
        if cur2 is None:
            return 0.0
        d_idle = cur2[0] - cur[0]
        d_kern = cur2[1] - cur[1]
        d_user = cur2[2] - cur[2]
        with _CPU_LOCK:
            _LAST_CPU_SAMPLE = (cur2[0], cur2[1], cur2[2], time.monotonic())
    total = d_kern + d_user
    if total <= 0:
        return 0.0
    busy = max(0, total - d_idle)
    return round((busy / total) * 100.0, 1)


def _cached_host_ipv4() -> tuple[str, list[str]]:
    global _IPV4_CACHE
    now = time.monotonic()
    cached = _IPV4_CACHE
    if cached and (now - cached[0]) < 15.0:
        return cached[1], list(cached[2])
    ips: list[str] = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = str(info[4][0])
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except Exception:
        hostname = os.environ.get("COMPUTERNAME", "Windows")
    _IPV4_CACHE = (now, hostname, ips[:6])
    return hostname, ips[:6]


class _MIB_IFROW(ctypes.Structure):
    _fields_ = [
        ("wszName", wt.WCHAR * 256),
        ("dwIndex", wt.DWORD),
        ("dwType", wt.DWORD),
        ("dwMtu", wt.DWORD),
        ("dwSpeed", wt.DWORD),
        ("dwPhysAddrLen", wt.DWORD),
        ("bPhysAddr", ctypes.c_ubyte * 8),
        ("dwAdminStatus", wt.DWORD),
        ("dwOperStatus", wt.DWORD),
        ("dwLastChange", wt.DWORD),
        ("dwInOctets", wt.DWORD),
        ("dwInUcastPkts", wt.DWORD),
        ("dwInNUcastPkts", wt.DWORD),
        ("dwInDiscards", wt.DWORD),
        ("dwInErrors", wt.DWORD),
        ("dwInUnknownProtos", wt.DWORD),
        ("dwOutOctets", wt.DWORD),
        ("dwOutUcastPkts", wt.DWORD),
        ("dwOutNUcastPkts", wt.DWORD),
        ("dwOutDiscards", wt.DWORD),
        ("dwOutErrors", wt.DWORD),
        ("dwOutQLen", wt.DWORD),
        ("dwDescrLen", wt.DWORD),
        ("bDescr", ctypes.c_ubyte * 256),
    ]


_NET_IO_LOCK = threading.Lock()
_NET_IO_PREV: tuple[float, int, int] | None = None


def _sample_network_throughput() -> dict[str, float]:
    """Sample live aggregate RX/TX KB/s across active non-loopback interfaces via Win32 GetIfTable."""
    global _NET_IO_PREV
    try:
        ip = ctypes.windll.iphlpapi
        ip.GetIfTable.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.DWORD), wt.BOOL]
        ip.GetIfTable.restype = wt.DWORD
        sz = wt.DWORD(0)
        ip.GetIfTable(None, ctypes.byref(sz), False)
        if sz.value < 4:
            return {"rx_kbps": 0.0, "tx_kbps": 0.0, "rx_mb": 0.0, "tx_mb": 0.0}
        buf = ctypes.create_string_buffer(sz.value)
        if ip.GetIfTable(buf, ctypes.byref(sz), False) != 0:
            return {"rx_kbps": 0.0, "tx_kbps": 0.0, "rx_mb": 0.0, "tx_mb": 0.0}
        count = wt.DWORD.from_buffer(buf, 0).value
        row_size = ctypes.sizeof(_MIB_IFROW)
        rx_total = 0
        tx_total = 0
        for i in range(count):
            offset = 4 + i * row_size
            if offset + row_size > sz.value:
                break
            row = _MIB_IFROW.from_buffer(buf, offset)
            if row.dwType != 24 and row.dwOperStatus >= 4:
                rx_total += int(row.dwInOctets)
                tx_total += int(row.dwOutOctets)
        now = time.monotonic()
        with _NET_IO_LOCK:
            prev = _NET_IO_PREV
            _NET_IO_PREV = (now, rx_total, tx_total)
        rx_kbps = 0.0
        tx_kbps = 0.0
        if prev is not None:
            dt = now - prev[0]
            if 0.05 <= dt <= 30.0:
                drx = rx_total - prev[1]
                dtx = tx_total - prev[2]
                if drx < 0:
                    drx = (drx + (1 << 32)) & 0xFFFFFFFF
                if dtx < 0:
                    dtx = (dtx + (1 << 32)) & 0xFFFFFFFF
                rx_kbps = round((drx / dt) / 1024.0, 1)
                tx_kbps = round((dtx / dt) / 1024.0, 1)
        return {
            "rx_kbps": rx_kbps,
            "tx_kbps": tx_kbps,
            "rx_mb": round(rx_total / (1024.0 * 1024.0), 1),
            "tx_mb": round(tx_total / (1024.0 * 1024.0), 1),
        }
    except Exception:
        return {"rx_kbps": 0.0, "tx_kbps": 0.0, "rx_mb": 0.0, "tx_mb": 0.0}


def get_system_overview() -> dict[str, Any]:
    """Return structured Windows host telemetry (OS, CPU, RAM, disks, uptime, IPs)."""
    _require_windows()
    k32 = ctypes.windll.kernel32

    mem = _MEMORYSTATUSEX()
    mem.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    k32.GlobalMemoryStatusEx(ctypes.byref(mem))
    total_gb = round(mem.ullTotalPhys / (1024 ** 3), 2)
    avail_gb = round(mem.ullAvailPhys / (1024 ** 3), 2)
    used_gb = round(max(0.0, total_gb - avail_gb), 2)

    k32.GetTickCount64.restype = ctypes.c_uint64
    uptime_s = int(k32.GetTickCount64() // 1000)

    # Logical drives
    drives: list[dict[str, Any]] = []
    mask = k32.GetLogicalDrives()
    for i in range(26):
        if mask & (1 << i):
            letter = f"{chr(65 + i)}:\\"
            drive_type = k32.GetDriveTypeW(letter)
            if drive_type in (2, 3):  # removable or fixed
                try:
                    u = shutil.disk_usage(letter)
                    t_gb = round(u.total / (1024 ** 3), 1)
                    f_gb = round(u.free / (1024 ** 3), 1)
                    u_gb = round((u.total - u.free) / (1024 ** 3), 1)
                    pct = round(((u.total - u.free) / u.total) * 100.0, 1) if u.total else 0.0
                    drives.append({
                        "drive": letter[:2],
                        "total_gb": t_gb,
                        "used_gb": u_gb,
                        "free_gb": f_gb,
                        "percent": pct,
                    })
                except OSError:
                    continue

    # Local IPv4 addresses (cached 15s to avoid repeated DNS stalls)
    hostname, ips = _cached_host_ipv4()
    cpu_model, gpus = _cached_hardware_specs()

    cpu_pct = _sample_cpu_percent(0.06)
    net_io = _sample_network_throughput()
    return {
        "platform": platform.platform(),
        "os": f"Windows {platform.release()} ({platform.version()})",
        "arch": platform.machine(),
        "hostname": hostname,
        "user": os.environ.get("USERNAME", ""),
        "cpu_model": cpu_model,
        "cpu_cores": os.cpu_count() or 1,
        "cpu_percent": cpu_pct,
        "gpus": gpus,
        "memory": {
            "total_gb": total_gb,
            "used_gb": used_gb,
            "free_gb": avail_gb,
            "percent": int(mem.dwMemoryLoad),
        },
        "uptime_seconds": uptime_s,
        "drives": drives,
        "ipv4": ips[:6],
        "network": net_io,
    }


def format_system_overview(info: dict[str, Any]) -> str:
    m = info["memory"]
    up = int(info["uptime_seconds"])
    h, rem = divmod(up, 3600)
    mins, _ = divmod(rem, 60)
    cpu_model = str(info.get("cpu_model") or "").strip()
    cpu_line = (
        f"{cpu_model} ({info['cpu_cores']} 逻辑核心 · 当前占用 {info['cpu_percent']}%)"
        if cpu_model else
        f"{info['cpu_cores']} 核心 · 当前占用 {info['cpu_percent']}%"
    )
    lines = [
        f"系统   : {info['os']} ({info['arch']})",
        f"主机   : {info['hostname']}  用户: {info['user']}",
        f"运行   : {h} 小时 {mins} 分钟",
        f"CPU    : {cpu_line}",
    ]
    gpus = info.get("gpus") or []
    if gpus:
        gpu_parts = [
            f"{g['name']} ({g['vram_gb']} GiB)" if g.get("vram_gb") else str(g.get("name") or "")
            for g in gpus if g.get("name")
        ]
        if gpu_parts:
            lines.append(f"GPU    : {' | '.join(gpu_parts)}")
    lines.extend([
        f"内存   : {m['used_gb']} / {m['total_gb']} GiB ({m['percent']}%)",
        f"IPv4   : {', '.join(info['ipv4']) or '127.0.0.1'}",
    ])
    if info["drives"]:
        drive_str = " | ".join(
            f"{d['drive']} {d['used_gb']}/{d['total_gb']}G ({d['percent']}%)"
            for d in info["drives"]
        )
        lines.append(f"磁盘   : {drive_str}")
    return "\n".join(lines)


# ---- Desktop Window Enumeration & Control (Pure Win32 User32) ----

def _process_name_for_pid(pid: int) -> str:
    if not IS_WINDOWS or pid <= 4:
        return "System"
    k32 = ctypes.windll.kernel32
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return ""
    try:
        size = wt.DWORD(512)
        buf = ctypes.create_unicode_buffer(512)
        if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return Path(buf.value).name
        return ""
    finally:
        k32.CloseHandle(handle)


def _hosts_calculator(hwnd: int) -> bool:
    """Identify packaged Calculator by its visible child, never by the frame title."""
    user, kernel = ctypes.windll.user32, ctypes.windll.kernel32
    callback = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    kernel.OpenProcess.restype = wt.HANDLE
    found = False

    @callback
    def visit(child, _):
        nonlocal found
        if not user.IsWindowVisible(child):
            return True
        pid = wt.DWORD()
        user.GetWindowThreadProcessId(child, ctypes.byref(pid))
        handle = kernel.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return True
        try:
            buf = ctypes.create_unicode_buffer(256)
            size = wt.DWORD(len(buf))
            if kernel.GetApplicationUserModelId(wt.HANDLE(handle), ctypes.byref(size), buf) == 0:
                found = buf.value.casefold() == "microsoft.windowscalculator_8wekyb3d8bbwe!app"
        finally:
            kernel.CloseHandle(wt.HANDLE(handle))
        return not found

    if hasattr(kernel, "GetApplicationUserModelId"):
        user.EnumChildWindows(wt.HWND(hwnd), visit, 0)
    return found


def _enable_window_dpi(u32):
    """Use physical pixels before the first window sample, not midway through a task."""
    try:
        # Ensure per-monitor DPI awareness v2 where supported (no-op if already set)
        u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            u32.SetProcessDPIAware()
        except Exception:
            pass


def list_windows(query: str = "") -> list[dict[str, Any]]:
    """Enumerate visible top-level Windows desktop windows with 64-bit safe ctypes."""
    _require_windows()
    u32 = ctypes.windll.user32
    _enable_window_dpi(u32)
    dwmapi = getattr(ctypes.windll, "dwmapi", None)

    WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    u32.GetForegroundWindow.restype = wt.HWND
    u32.IsWindowVisible.argtypes = [wt.HWND]
    u32.IsWindowVisible.restype = wt.BOOL
    u32.GetWindowTextLengthW.argtypes = [wt.HWND]
    u32.GetWindowTextLengthW.restype = ctypes.c_int
    u32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
    u32.GetWindowTextW.restype = ctypes.c_int
    u32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    u32.GetWindowThreadProcessId.restype = wt.DWORD
    u32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
    u32.GetWindowRect.restype = wt.BOOL
    u32.IsIconic.argtypes = [wt.HWND]
    u32.IsIconic.restype = wt.BOOL
    u32.IsZoomed.argtypes = [wt.HWND]
    u32.IsZoomed.restype = wt.BOOL
    u32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
    u32.EnumWindows.restype = wt.BOOL

    if dwmapi is not None:
        dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
        dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

    DWMWA_CLOAKED = 14
    fg_hwnd = u32.GetForegroundWindow() or 0
    results: list[dict[str, Any]] = []
    q = (query or "").strip().lower()

    def _is_cloaked(hwnd: int) -> bool:
        if dwmapi is None:
            return False
        cloaked = wt.DWORD(0)
        hr = dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        return hr == 0 and cloaked.value != 0

    def _callback(hwnd: int, _lparam: int) -> bool:
        if not hwnd or not u32.IsWindowVisible(hwnd):
            return True
        if _is_cloaked(hwnd):
            return True
        length = u32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        u32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True
        pid = wt.DWORD(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc_name = _process_name_for_pid(pid.value)
        if proc_name.casefold() == "applicationframehost.exe" and _hosts_calculator(hwnd):
            proc_name = "CalculatorApp.exe"
        if q and q not in title.lower() and q not in proc_name.lower() and q != str(pid.value):
            return True
        rect = wt.RECT()
        u32.GetWindowRect(hwnd, ctypes.byref(rect))
        w = max(0, rect.right - rect.left)
        h = max(0, rect.bottom - rect.top)
        if w == 0 and h == 0 and not u32.IsIconic(hwnd):
            return True
        results.append({
            "hwnd": int(hwnd),
            "pid": int(pid.value),
            "process": proc_name,
            "title": title[:180],
            "x": int(rect.left),
            "y": int(rect.top),
            "width": w,
            "height": h,
            "minimized": bool(u32.IsIconic(hwnd)),
            "maximized": bool(u32.IsZoomed(hwnd)),
            "active": int(hwnd) == int(fg_hwnd),
        })
        return True

    u32.EnumWindows(WNDENUMPROC(_callback), 0)
    results.sort(key=lambda item: (not item["active"], item["minimized"], item["title"].lower()))
    return results


def control_window(
    action: str,
    *,
    hwnd: int | None = None,
    query: str = "",
    x: int | None = None,
    y: int | None = None,
    width: int | None = None,
    height: int | None = None,
) -> dict[str, Any]:
    """Perform focus / minimize / maximize / restore / close / move on a desktop window."""
    _require_windows()
    u32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32

    u32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    u32.ShowWindow.restype = wt.BOOL
    u32.BringWindowToTop.argtypes = [wt.HWND]
    u32.BringWindowToTop.restype = wt.BOOL
    u32.SetForegroundWindow.argtypes = [wt.HWND]
    u32.SetForegroundWindow.restype = wt.BOOL
    u32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    u32.PostMessageW.restype = wt.BOOL
    u32.MoveWindow.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.BOOL]
    u32.MoveWindow.restype = wt.BOOL
    u32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
    u32.AttachThreadInput.restype = wt.BOOL
    k32.GetCurrentThreadId.restype = wt.DWORD

    target: dict[str, Any] | None = None
    windows = list_windows()
    if hwnd is not None:
        target = next((w for w in windows if w["hwnd"] == int(hwnd)), None)
    if target is None and query:
        q = query.strip().lower()
        target = next((w for w in windows if q in w["title"].lower() or q in w["process"].lower()), None)
    if target is None:
        return {"ok": False, "error": f"未找到匹配窗口（hwnd={hwnd}, query={query!r}）"}

    h = int(target["hwnd"])
    act = (action or "focus").strip().lower()
    SW_MINIMIZE = 6
    SW_MAXIMIZE = 3
    SW_RESTORE = 9
    WM_CLOSE = 0x0010

    if act == "focus":
        if u32.IsIconic(h):
            u32.ShowWindow(h, SW_RESTORE)
        fg = u32.GetForegroundWindow()
        cur_tid = k32.GetCurrentThreadId()
        fg_tid = u32.GetWindowThreadProcessId(fg, None) if fg else 0
        if fg_tid and fg_tid != cur_tid:
            u32.AttachThreadInput(fg_tid, cur_tid, True)
        try:
            u32.BringWindowToTop(h)
            u32.SetForegroundWindow(h)
        finally:
            if fg_tid and fg_tid != cur_tid:
                u32.AttachThreadInput(fg_tid, cur_tid, False)
    elif act == "minimize":
        u32.ShowWindow(h, SW_MINIMIZE)
    elif act == "maximize":
        u32.ShowWindow(h, SW_MAXIMIZE)
    elif act == "restore":
        u32.ShowWindow(h, SW_RESTORE)
    elif act == "close":
        u32.PostMessageW(h, WM_CLOSE, 0, 0)
    elif act == "move":
        nx = target["x"] if x is None else int(x)
        ny = target["y"] if y is None else int(y)
        nw = target["width"] if width is None else max(160, int(width))
        nh = target["height"] if height is None else max(120, int(height))
        if u32.IsIconic(h) or u32.IsZoomed(h):
            u32.ShowWindow(h, SW_RESTORE)
        u32.MoveWindow(h, nx, ny, nw, nh, True)
    else:
        return {"ok": False, "error": f"不支持的窗口操作：{act}（支持 focus/minimize/maximize/restore/close/move）"}

    return {"ok": True, "action": act, "window": target}


# ---- Process Inspection & Control ----

class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", wt.LONG),
        ("dwFlags", wt.DWORD),
        ("szExeFile", wt.WCHAR * 260),
    ]


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("PageFaultCount", wt.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def list_processes(query: str = "", limit: int = 35) -> list[dict[str, Any]]:
    """Return top running processes sorted by working-set memory using pure Win32 APIs.

    Avoids spawning powershell.exe (~500ms -> ~10ms, zero child-process overhead).
    """
    _require_windows()
    lim = max(1, min(int(limit or 35), 100))
    q = (query or "").strip().lower()

    k32 = ctypes.windll.kernel32
    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    PROCESS_VM_READ = 0x0010

    k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    k32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    k32.Process32FirstW.restype = wt.BOOL
    k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    k32.Process32NextW.restype = wt.BOOL
    k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.OpenProcess.restype = wt.HANDLE
    k32.CloseHandle.argtypes = [wt.HANDLE]
    k32.CloseHandle.restype = wt.BOOL
    k32.GetProcessTimes.argtypes = [
        wt.HANDLE,
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
    ]
    k32.GetProcessTimes.restype = wt.BOOL

    get_mem_info = getattr(k32, "K32GetProcessMemoryInfo", None)
    if get_mem_info is None:
        get_mem_info = ctypes.windll.psapi.GetProcessMemoryInfo
    get_mem_info.argtypes = [wt.HANDLE, ctypes.POINTER(_PROCESS_MEMORY_COUNTERS), wt.DWORD]
    get_mem_info.restype = wt.BOOL

    # Map PID -> visible window title in sub-millisecond User32 pass.
    titles_by_pid: dict[int, str] = {}
    try:
        for w in list_windows():
            wpid = w["pid"]
            if wpid not in titles_by_pid and w.get("title"):
                titles_by_pid[wpid] = str(w["title"])
    except Exception:
        pass

    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        return []

    procs: list[dict[str, Any]] = []
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        pmc = _PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
        ft_c, ft_e, ft_k, ft_u = _FILETIME(), _FILETIME(), _FILETIME(), _FILETIME()

        while ok:
            pid = int(entry.th32ProcessID)
            exe = entry.szExeFile
            name = exe[:-4] if exe.lower().endswith(".exe") else exe
            title = titles_by_pid.get(pid, "")
            if not q or q in name.lower() or q in title.lower() or q == str(pid):
                mem_mb = 0.0
                cpu_s = 0.0
                if pid > 4:
                    handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid)
                    if not handle:
                        handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                    if handle:
                        try:
                            if get_mem_info(handle, ctypes.byref(pmc), pmc.cb):
                                mem_mb = round(pmc.WorkingSetSize / (1024 * 1024), 1)
                            if k32.GetProcessTimes(
                                handle,
                                ctypes.byref(ft_c),
                                ctypes.byref(ft_e),
                                ctypes.byref(ft_k),
                                ctypes.byref(ft_u),
                            ):
                                cpu_s = round((_ft_to_int(ft_k) + _ft_to_int(ft_u)) / 10_000_000.0, 1)
                        finally:
                            k32.CloseHandle(handle)
                procs.append({
                    "pid": pid,
                    "name": name,
                    "memory_mb": mem_mb,
                    "cpu_s": cpu_s,
                    "title": title,
                })
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)

    procs.sort(key=lambda item: item["memory_mb"], reverse=True)
    return procs[:lim]


def get_process_detail(pid: int) -> dict[str, Any]:
    """Return executable path, memory breakdown, handle count, and bound TCP ports for a PID."""
    _require_windows()
    pid = int(pid)
    if pid <= 0:
        return {"ok": False, "error": "无效的 PID"}

    k32 = ctypes.windll.kernel32
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    PROCESS_VM_READ = 0x0010
    k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k32.OpenProcess.restype = wt.HANDLE
    k32.CloseHandle.argtypes = [wt.HANDLE]
    k32.CloseHandle.restype = wt.BOOL
    k32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    k32.QueryFullProcessImageNameW.restype = wt.BOOL
    k32.GetProcessHandleCount.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
    k32.GetProcessHandleCount.restype = wt.BOOL
    k32.GetProcessTimes.argtypes = [
        wt.HANDLE,
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
        ctypes.POINTER(_FILETIME),
    ]
    k32.GetProcessTimes.restype = wt.BOOL
    get_mem_info = getattr(k32, "K32GetProcessMemoryInfo", None)
    if get_mem_info is None:
        get_mem_info = ctypes.windll.psapi.GetProcessMemoryInfo
    get_mem_info.argtypes = [wt.HANDLE, ctypes.POINTER(_PROCESS_MEMORY_COUNTERS), wt.DWORD]
    get_mem_info.restype = wt.BOOL

    exe_path = ""
    working_set_mb = 0.0
    private_mb = 0.0
    handles = 0
    cpu_s = 0.0

    handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid)
    if not handle:
        handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return {"ok": False, "error": f"无法访问进程 PID {pid}（可能已退出或需要管理员权限）"}

    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            exe_path = buf.value
        pmc = _PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(_PROCESS_MEMORY_COUNTERS)
        if get_mem_info(handle, ctypes.byref(pmc), pmc.cb):
            working_set_mb = round(pmc.WorkingSetSize / (1024 * 1024), 1)
            private_mb = round(pmc.PagefileUsage / (1024 * 1024), 1)
        hc = wt.DWORD(0)
        if k32.GetProcessHandleCount(handle, ctypes.byref(hc)):
            handles = int(hc.value)
        ft_c, ft_e, ft_k, ft_u = _FILETIME(), _FILETIME(), _FILETIME(), _FILETIME()
        if k32.GetProcessTimes(handle, ctypes.byref(ft_c), ctypes.byref(ft_e), ctypes.byref(ft_k), ctypes.byref(ft_u)):
            cpu_s = round((_ft_to_int(ft_k) + _ft_to_int(ft_u)) / 10_000_000.0, 1)
    finally:
        k32.CloseHandle(handle)

    ports: list[dict[str, Any]] = []
    try:
        net = list_network_and_services(query="", include_services=False)
        ports = [pt for pt in (net.get("ports") or []) if int(pt.get("pid") or 0) == pid]
    except Exception:
        pass

    return {
        "ok": True,
        "pid": pid,
        "name": Path(exe_path).name if exe_path else _process_name_for_pid(pid),
        "path": exe_path,
        "working_set_mb": working_set_mb,
        "private_mb": private_mb,
        "handles": handles,
        "cpu_s": cpu_s,
        "ports": ports,
    }


def _decode_win_bytes(raw: bytes) -> str:
    if not raw:
        return ""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    for enc in ("gb18030", "cp936", "mbcs"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def kill_process(pid: int | None = None, name: str = "") -> dict[str, Any]:
    """Terminate a non-critical user process by PID or process name."""
    _require_windows()
    if pid is not None:
        if int(pid) <= 4 or int(pid) == os.getpid():
            return {"ok": False, "error": "拒绝结束系统核心进程或当前后端进程。"}
        pname = _process_name_for_pid(int(pid)).lower()
        if pname in _PROTECTED_PROCESSES:
            return {"ok": False, "error": f"拒绝结束受保护的系统进程：{pname}"}
        proc = subprocess.run(
            ["taskkill.exe", "/F", "/T", "/PID", str(int(pid))],
            capture_output=True,
            creationflags=CREATE_NO_WINDOW, check=False, timeout=8,
        )
        ok = proc.returncode == 0
        out = (_decode_win_bytes(proc.stdout) + _decode_win_bytes(proc.stderr)).strip()
        return {"ok": ok, "output": out or f"已结束进程 PID {pid}"}
    clean = (name or "").strip()
    if not clean:
        return {"ok": False, "error": "请提供 pid 或进程名。"}
    img = clean if clean.lower().endswith(".exe") else f"{clean}.exe"
    if img.lower() in _PROTECTED_PROCESSES:
        return {"ok": False, "error": f"拒绝结束受保护的系统进程：{img}"}
    proc = subprocess.run(
        ["taskkill.exe", "/F", "/IM", img],
        capture_output=True,
        creationflags=CREATE_NO_WINDOW, check=False, timeout=8,
    )
    ok = proc.returncode == 0
    out = (_decode_win_bytes(proc.stdout) + _decode_win_bytes(proc.stderr)).strip()
    return {"ok": ok, "output": out or f"已结束进程 {img}"}


# ---- Clipboard (Pure Win32 Unicode) ----

def _open_clipboard_retry(u32: Any, retries: int = 8, delay: float = 0.03) -> bool:
    u32.OpenClipboard.argtypes = [wt.HWND]
    u32.OpenClipboard.restype = wt.BOOL
    for _ in range(retries):
        if u32.OpenClipboard(None):
            return True
        time.sleep(delay)
    return False


def clipboard_get() -> str:
    _require_windows()
    CF_UNICODETEXT = 13
    u32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32
    u32.GetClipboardData.argtypes = [wt.UINT]
    u32.GetClipboardData.restype = wt.HANDLE
    k32.GlobalLock.argtypes = [wt.HANDLE]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalUnlock.argtypes = [wt.HANDLE]

    if _open_clipboard_retry(u32):
        try:
            handle = u32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = k32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                k32.GlobalUnlock(handle)
        finally:
            u32.CloseClipboard()
    rc, out, err = _run_ps_hidden("Get-Clipboard -Raw -ErrorAction SilentlyContinue", timeout=6)
    if rc == 0:
        return out.rstrip("\r\n") if out.endswith(("\r\n", "\n")) and "\n" not in out.rstrip("\r\n") else out
    raise RuntimeError(f"无法读取 Windows 剪贴板：{err.strip()}")


def clipboard_set(text: str) -> None:
    _require_windows()
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    u32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32
    k32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    k32.GlobalAlloc.restype = wt.HANDLE
    k32.GlobalLock.argtypes = [wt.HANDLE]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalUnlock.argtypes = [wt.HANDLE]
    u32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
    u32.SetClipboardData.restype = wt.HANDLE

    encoded = (text or "").encode("utf-16-le") + b"\x00\x00"
    if _open_clipboard_retry(u32):
        try:
            u32.EmptyClipboard()
            hmem = k32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
            if not hmem:
                raise RuntimeError("剪贴板内存分配失败。")
            ptr = k32.GlobalLock(hmem)
            if not ptr:
                raise RuntimeError("剪贴板内存锁定失败。")
            ctypes.memmove(ptr, encoded, len(encoded))
            k32.GlobalUnlock(hmem)
            if not u32.SetClipboardData(CF_UNICODETEXT, hmem):
                raise RuntimeError("写入 Windows 剪贴板失败。")
            return
        finally:
            u32.CloseClipboard()
    rc, _, err = _run_ps_hidden(f"Set-Clipboard -Value {json.dumps(text or '')}", timeout=6)
    if rc != 0:
        raise RuntimeError(f"写入 Windows 剪贴板失败：{err.strip()}")


# ---- Launch Apps / Files / External Terminal ----

_QUICK_APPS = {
    "notepad": "notepad.exe",
    "calc": "calc.exe",
    "calculator": "calc.exe",
    "explorer": "explorer.exe",
    "taskmgr": "taskmgr.exe",
    "settings": "ms-settings:",
    "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "paint": "mspaint.exe",
    "snippingtool": "ms-screenclip:",
}


def open_target(target: str, reveal: bool = False, app: str = "") -> dict[str, Any]:
    """Open an app, file, folder, URL, or reveal a path in Explorer."""
    _require_windows()
    raw = (target or "").strip()
    if not raw:
        return {"ok": False, "error": "请提供要打开的应用名称、文件路径或 URL。"}
    mapped = _QUICK_APPS.get(raw.lower(), raw)
    if reveal:
        p = Path(os.path.expanduser(mapped)).resolve()
        if p.is_file():
            subprocess.Popen(["explorer.exe", f"/select,{p}"], creationflags=CREATE_NO_WINDOW)
            return {"ok": True, "target": str(p), "mode": "reveal"}
        if p.is_dir():
            subprocess.Popen(["explorer.exe", str(p)], creationflags=CREATE_NO_WINDOW)
            return {"ok": True, "target": str(p), "mode": "reveal"}
        return {"ok": False, "error": f"路径不存在：{p}"}
    app_clean = (app or "").strip()
    if app_clean:
        app_exe = _QUICK_APPS.get(app_clean.lower(), app_clean)
        try:
            subprocess.Popen([app_exe, mapped], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "target": mapped, "app": app_exe, "mode": "open_with_app"}
        except OSError as exc:
            return {"ok": False, "error": f"无法使用 {app_exe} 打开 {mapped}：{exc}"}
    try:
        os.startfile(mapped)  # type: ignore[attr-defined]
        return {"ok": True, "target": mapped, "mode": "open"}
    except OSError as exc:
        return {"ok": False, "error": f"无法打开 {mapped}：{exc}"}


def launch_external_terminal(cwd: str, shell: str = "powershell") -> dict[str, Any]:
    """Open a real interactive external Windows Terminal / PowerShell / CMD window."""
    _require_windows()
    folder = cwd if cwd and os.path.isdir(cwd) else str(Path.home())
    wt_exe = shutil.which("wt.exe")
    sh = (shell or "powershell").lower()
    try:
        if wt_exe:
            cmd = [wt_exe, "-d", folder]
            if sh == "cmd":
                cmd.append("cmd.exe")
            elif sh == "pwsh" and shutil.which("pwsh.exe"):
                cmd.append("pwsh.exe")
            else:
                cmd.append("powershell.exe")
            subprocess.Popen(cmd)
            return {"ok": True, "launcher": "Windows Terminal", "cwd": folder}
        if sh == "cmd":
            subprocess.Popen(
                ["cmd.exe", "/K", f"cd /d \"{folder}\""],
                creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010),
            )
            return {"ok": True, "launcher": "CMD", "cwd": folder}
        ps_exe = shutil.which("pwsh.exe") if sh == "pwsh" else None
        ps_exe = ps_exe or shutil.which("powershell.exe") or "powershell.exe"
        subprocess.Popen(
            [ps_exe, "-NoExit", "-Command", f"Set-Location -LiteralPath '{folder.replace(chr(39), chr(39)*2)}'"],
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010),
        )
        return {"ok": True, "launcher": Path(ps_exe).name, "cwd": folder}
    except OSError as exc:
        return {"ok": False, "error": f"启动外部终端失败：{exc}"}


# ---- Screenshot Capture ----

def capture_screenshot(dest_dir: Path, hwnd: int | None = None) -> dict[str, Any]:
    """Capture the full Windows desktop (or a specific window) to a PNG file.

    MC-07: Uses in-process Win32 PrintWindow(PW_RENDERFULLCONTENT) or DXGI `dxcam`
    first (<15ms, zero PowerShell/csc.exe cold start), falling back to the
    PowerShell helper only if the in-process fast path cannot capture the target.
    """
    _require_windows()
    dest_dir.mkdir(parents=True, exist_ok=True)
    try:
        from ccode.computer_use import native_bridge
        if hwnd is not None:
            fast = native_bridge.win_capture_window_fast(int(hwnd), dest_dir)
            if fast and fast.get("ok"):
                return fast
        else:
            fast_dxgi = native_bridge.win_capture_desktop_dxgi(dest_dir)
            if fast_dxgi and fast_dxgi.get("ok"):
                return fast_dxgi
    except Exception:
        pass

    name = f"screenshot_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.png"
    out_path = (dest_dir / name).resolve()
    safe_out = str(out_path).replace("'", "''")

    helper_type = (
        "Add-Type -TypeDefinition '\n"
        "using System;\n"
        "using System.Runtime.InteropServices;\n"
        "public struct WinRect { public int Left; public int Top; public int Right; public int Bottom; }\n"
        "public class WinCapHelper {\n"
        "  [DllImport(\"user32.dll\")] public static extern bool SetProcessDPIAware();\n"
        "  [DllImport(\"user32.dll\")] public static extern bool GetWindowRect(IntPtr hWnd, out WinRect rect);\n"
        "  [DllImport(\"user32.dll\")] public static extern bool PrintWindow(IntPtr hWnd, IntPtr hdcBlt, uint nFlags);\n"
        "}\n"
        "' -ErrorAction SilentlyContinue\n"
        "try { [WinCapHelper]::SetProcessDPIAware() | Out-Null } catch {}\n"
    )

    if hwnd is not None:
        capture_body = (
            f"$targetHwnd = [IntPtr]::new([Int64]{int(hwnd)})\n"
            "$rect = New-Object WinRect\n"
            "if (-not [WinCapHelper]::GetWindowRect($targetHwnd, [ref]$rect)) { throw '无法读取目标窗口区域' }\n"
            "$x = $rect.Left; $y = $rect.Top\n"
            "$w = [Math]::Max(1, $rect.Right - $rect.Left)\n"
            "$h = [Math]::Max(1, $rect.Bottom - $rect.Top)\n"
            "$bmp = New-Object System.Drawing.Bitmap($w, $h)\n"
            "$g = [System.Drawing.Graphics]::FromImage($bmp)\n"
            "$hdc = $g.GetHdc()\n"
            "$printed = $false\n"
            "try { $printed = [WinCapHelper]::PrintWindow($targetHwnd, $hdc, 2) } finally { $g.ReleaseHdc($hdc) }\n"
            "if (-not $printed) { throw '指定窗口无法截取，未读取桌面区域' }\n"
        )
    else:
        capture_body = (
            "$bounds = [System.Windows.Forms.SystemInformation]::VirtualScreen\n"
            "$x = $bounds.Left; $y = $bounds.Top; $w = $bounds.Width; $h = $bounds.Height\n"
            "$bmp = New-Object System.Drawing.Bitmap($w, $h)\n"
            "$g = [System.Drawing.Graphics]::FromImage($bmp)\n"
            "$g.CopyFromScreen($x, $y, 0, 0, $bmp.Size)\n"
        )

    ps = (
        "Add-Type -AssemblyName System.Drawing\n"
        "Add-Type -AssemblyName System.Windows.Forms\n"
        + helper_type
        + capture_body
        + f"$bmp.Save('{safe_out}', [System.Drawing.Imaging.ImageFormat]::Png)\n"
        + "$g.Dispose(); $bmp.Dispose()\n"
        + "Write-Output \"$w|$h\"\n"
    )
    rc, out, err = _run_ps_hidden(ps, timeout=15)
    if rc != 0 or not out_path.is_file():
        return {"ok": False, "error": f"截屏失败：{(err or out).strip()}"}
    w, h = 0, 0
    for line in out.strip().splitlines():
        if "|" in line:
            parts = line.strip().split("|")
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                w, h = int(parts[0]), int(parts[1])
    return {
        "ok": True,
        "path": str(out_path),
        "filename": name,
        "width": w,
        "height": h,
        "size": out_path.stat().st_size,
    }


# ---- Desktop Notification ----

def send_notification(title: str, message: str) -> dict[str, Any]:
    """Show a non-blocking native Windows desktop notification."""
    _require_windows()
    t = (title or "ccode")[:100].replace("'", "''")
    m = (message or "")[:240].replace("'", "''")
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "Add-Type -AssemblyName System.Drawing; "
        "$n = New-Object System.Windows.Forms.NotifyIcon; "
        "$n.Icon = [System.Drawing.SystemIcons]::Information; "
        f"$n.BalloonTipTitle = '{t}'; "
        f"$n.BalloonTipText = '{m}'; "
        "$n.Visible = $true; "
        "$n.ShowBalloonTip(4000); "
        "Start-Sleep -Milliseconds 4300; "
        "$n.Dispose()"
    )
    ps_exe = shutil.which("powershell.exe") or "powershell.exe"
    subprocess.Popen(
        [ps_exe, "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=CREATE_NO_WINDOW,
    )
    return {"ok": True, "title": title or "ccode", "message": message}


# ---- Network Ports & Windows Services ----

def list_network_and_services(query: str = "") -> dict[str, Any]:
    _require_windows()
    q = (query or "").strip().lower()
    now = time.monotonic()
    cached = _NET_SVC_CACHE.get(q)
    if cached and (now - cached[0]) < 2.5:
        return cached[1]
    ps = (
        "$q = " + json.dumps(q) + "; "
        "$procMap = @{}; Get-Process -ErrorAction SilentlyContinue | ForEach-Object { $procMap[$_.Id] = $_.ProcessName }; "
        "$ports = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | ForEach-Object { "
        "  $pname = if ($procMap.ContainsKey($_.OwningProcess)) { $procMap[$_.OwningProcess] } else { '' }; "
        "  [pscustomobject]@{ addr=$_.LocalAddress; port=$_.LocalPort; pid=$_.OwningProcess; process=$pname } "
        "}; "
        "if ($q) { $ports = $ports | Where-Object { ([string]$_.port).Contains($q) -or $_.process.ToLower().Contains($q) -or $_.addr.ToLower().Contains($q) } }; "
        "$ports = $ports | Sort-Object port | Select-Object -First 40; "
        "$svcs = Get-Service -ErrorAction SilentlyContinue | Where-Object { "
        "  -not $q -or $_.Name.ToLower().Contains($q) -or $_.DisplayName.ToLower().Contains($q) "
        "} | Select-Object -First 30 @{n='name';e={$_.Name}}, @{n='display';e={$_.DisplayName}}, @{n='status';e={[string]$_.Status}}; "
        "@{ ports=@($ports); services=@($svcs) } | ConvertTo-Json -Compress -Depth 4"
    )
    rc, out, err = _run_ps_hidden(ps, timeout=15)
    if rc != 0 or not out.strip():
        return {"ok": False, "error": (err or out).strip(), "ports": [], "services": []}
    try:
        data = json.loads(out)
        result = {"ok": True, "ports": data.get("ports", []), "services": data.get("services", [])}
        if len(_NET_SVC_CACHE) >= 16:
            _NET_SVC_CACHE.clear()
        _NET_SVC_CACHE[q] = (now, result)
        return result
    except ValueError:
        return {"ok": False, "error": "解析网络/服务信息失败", "ports": [], "services": []}


# ---- Mouse & Keyboard Input (Win32 User32) ----

_VK_MAP = {
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}


def is_elevated() -> bool:
    """Return True if the current Windows process is running with Administrator privileges."""
    if not IS_WINDOWS:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


# GetMonitorInfoW is shared by all worker threads. Its ctypes pointer type
# must not change while another worker is inside EnumDisplayMonitors.
class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("rcMonitor", wt.RECT),
        ("rcWork", wt.RECT),
        ("dwFlags", wt.DWORD),
        ("szDevice", wt.WCHAR * 32),
    ]


def list_displays() -> list[dict[str, Any]]:
    """Enumerate Windows monitors with DPI-aware coordinates and per-monitor scale factor."""
    _require_windows()
    u32 = ctypes.windll.user32
    shcore = getattr(ctypes.windll, "shcore", None)
    _enable_window_dpi(u32)

    MONITORENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)
    u32.EnumDisplayMonitors.argtypes = [wt.HDC, ctypes.c_void_p, MONITORENUMPROC, wt.LPARAM]
    u32.EnumDisplayMonitors.restype = wt.BOOL
    u32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(_MONITORINFOEXW)]
    u32.GetMonitorInfoW.restype = wt.BOOL

    if shcore is not None:
        try:
            shcore.GetDpiForMonitor.argtypes = [wt.HMONITOR, ctypes.c_int, ctypes.POINTER(wt.UINT), ctypes.POINTER(wt.UINT)]
            shcore.GetDpiForMonitor.restype = ctypes.c_long
        except Exception:
            shcore = None

    displays: list[dict[str, Any]] = []

    def _cb(hmon: int, _hdc: int, _rect: Any, _lparam: int) -> bool:
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if not u32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            return True
        scale = 1.0
        if shcore is not None:
            dx = wt.UINT(96)
            dy = wt.UINT(96)
            try:
                if shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dx), ctypes.byref(dy)) == 0 and dx.value > 0:
                    scale = round(dx.value / 96.0, 2)
            except Exception:
                pass
        rc = info.rcMonitor
        idx = len(displays)
        name = (info.szDevice or f"Display {idx + 1}").strip()
        displays.append({
            "display_id": f"display-{idx}",
            "name": name,
            "x": float(rc.left),
            "y": float(rc.top),
            "width": float(max(1, rc.right - rc.left)),
            "height": float(max(1, rc.bottom - rc.top)),
            "scale": scale,
            "is_primary": bool(info.dwFlags & 1),
        })
        return True

    u32.EnumDisplayMonitors(0, None, MONITORENUMPROC(_cb), 0)
    displays.sort(key=lambda d: (not d["is_primary"], d["x"], d["y"]))
    return displays


def native_player_controls(hwnd: int, pid: int) -> list[dict[str, Any]]:
    """Read only allowlisted transport controls through the native desktop client."""
    exe = os.environ.get("CCODE_DESKTOP_EXE")
    if not exe or not Path(exe).is_absolute() or Path(exe).name.lower() not in {"ccode.exe", "ccode-preview.exe"}:
        return []
    result = subprocess.run(
        [exe, "--media-controls", str(int(hwnd)), str(int(pid))],
        capture_output=True, timeout=6, creationflags=CREATE_NO_WINDOW,
    )
    if result.returncode or not result.stdout:
        return []
    rows = json.loads(result.stdout)
    return rows[:60] if isinstance(rows, list) else []


def inspect_window_controls(hwnd: int, limit: int = 60, *, media: bool = False) -> list[dict[str, Any]]:
    """Inspect visible UI Automation controls for a Windows HWND without reading password values."""
    _require_windows()
    # Player transport buttons can be hundreds of descendants past the playlist.
    # Ask UIA for them and the focused field first, without raising the public limit.
    priority = "$priority = @()"
    if media:
        priority = """
$ae = [System.Windows.Automation.AutomationElement]
$pc = [System.Windows.Automation.PropertyCondition]
$names = [System.Windows.Automation.Condition[]]@(
    foreach ($n in ('播放','暂停','上一首','下一首','Play','Pause','Previous','Next')) {
        $pc::new($ae::NameProperty, $n)
    }
)
$buttons = [System.Windows.Automation.AndCondition]::new(
    $pc::new($ae::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button),
    [System.Windows.Automation.OrCondition]::new($names))
$filter = [System.Windows.Automation.OrCondition]::new(
    $pc::new($ae::HasKeyboardFocusProperty, $true), $buttons)
$priority = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $filter)
"""

    ps = (
        "Add-Type -AssemblyName WindowsBase\n"
        "Add-Type -AssemblyName UIAutomationClient\n"
        "Add-Type -AssemblyName UIAutomationTypes\n"
        f"$root = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]::new([Int64]{int(hwnd)}))\n"
        "if ($null -eq $root) { Write-Output '[]'; exit 0 }\n"
        "$all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)\n"
        f"{priority}\n"
        "$seen = @{}\n"
        "$out = New-Object System.Collections.ArrayList\n"
        f"$limit = {int(max(1, min(limit, 120)))}\n"
        "$leading = [Math]::Min($priority.Count, $limit)\n"
        "$max = $leading + [Math]::Min($all.Count, $limit)\n"
        "for ($i = 0; $i -lt $max; $i++) {\n"
        "  try {\n"
        "    if ($out.Count -ge $limit) { break }\n"
        "    if ($i -lt $leading) { $el = $priority[$i] } else { $el = $all[$i - $leading] }\n"
        "    $id = 'uia-' + ($i - $leading)\n"
        "    if ($leading) {\n"
        "      $rid = $el.GetRuntimeId() -join '.'\n"
        "      if (!$rid -or $seen.ContainsKey($rid)) { continue }\n"
        "      $seen[$rid] = $true\n"
        "      $id = 'media-' + $rid\n"
        "    }\n"
        "    $c = $el.Current\n"
        "    if ($c.IsOffscreen) { continue }\n"
        "    $r = $c.BoundingRectangle\n"
        "    if ([double]::IsInfinity($r.Width) -or [double]::IsInfinity($r.Height) -or $r.Width -le 0 -or $r.Height -le 0) { continue }\n"
        "    $role = [string]$c.ControlType.ProgrammaticName\n"
        "    if ($c.AutomationId -in @('CalculatorResults','CalculatorExpression')) { $id = 'display-' + $c.AutomationId }\n"
        "    if ($c.AutomationId -match '^(num[0-9]|plus|minus|multiply|divide|equal|clear|decimal)Button$') { $id = 'key-' + $c.AutomationId }\n"
        "    $className = [string]$c.ClassName\n"
        "    $isPw = [bool]$c.IsPassword\n"
        "    $val = ''\n"
        "    if (-not $isPw) {\n"
        "      try {\n"
        "        $vp = $null\n"
        "        if ($el.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {\n"
        "          $val = ([string]$vp.Current.Value)\n"
        "          if ($val.Length -gt 120) { $val = $val.Substring(0, 120) }\n"
        "        }\n"
        "        if ([string]::IsNullOrEmpty($val)) {\n"
        "          $tp = $null\n"
        "          if ($el.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$tp)) {\n"
        "            $val = ([string]$tp.DocumentRange.GetText(120)).TrimEnd(\"`r\", \"`n\")\n"
        "          }\n"
        "        }\n"
        "      } catch {}\n"
        "    }\n"
        "    $offset = -1\n"
        "    $sp = $null\n"
        "    try {\n"
        "      if ($el.TryGetCurrentPattern([System.Windows.Automation.ScrollPattern]::Pattern, [ref]$sp) -and $sp.Current.VerticallyScrollable) {\n"
        "        $offset = $sp.Current.VerticalScrollPercent\n"
        "      }\n"
        "    } catch {}\n"
        "    [void]$out.Add(@{\n"
        "      scrollable = ($offset -ge 0)\n"
        "      scroll_y = [Math]::Max(0.0, [double]$offset)\n"
        "      control_id = $id\n"
        "      role = $role\n"
        "      class_name = $className\n"
        "      native_handle = [int]$c.NativeWindowHandle\n"
        "      name = ([string]$c.Name)\n"
        "      value = $val\n"
        "      x = [double]$r.Left\n"
        "      y = [double]$r.Top\n"
        "      width = [double]$r.Width\n"
        "      height = [double]$r.Height\n"
        "      focused = [bool]$c.HasKeyboardFocus\n"
        "      enabled = [bool]$c.IsEnabled\n"
        "      sensitive = $isPw\n"
        "    })\n"
        "  } catch { if (!$firstIssue) { $firstIssue = $_.Exception.GetType().Name + ':' + $_.InvocationInfo.ScriptLineNumber } }\n"
        "}\n"
        "if (!$out.Count) { [Console]::Error.WriteLine(('UIA:{0}:{1}:{2}' -f $all.Count,$leading,$firstIssue)) }\n"
        "$out | ConvertTo-Json -Compress\n"
    )
    rc, out, _err = _run_ps_hidden(ps, timeout=8)
    if rc != 0 or not out.strip():
        import logging
        import re
        counts = re.search(r"UIA:\d+:\d+:[A-Za-z0-9:]*", _err)
        logging.getLogger(__name__).warning("Control discovery empty (rc=%d, %s)", rc, counts[0] if counts else "no data")
        return []
    try:
        parsed = json.loads(out.strip())
        rows = [parsed] if isinstance(parsed, dict) else parsed
        if not isinstance(rows, list):
            return []
        for row in rows:
            handle = row.pop("native_handle", 0)
            class_name = row.pop("class_name", "").lower()
            # The managed UIA client sometimes reports a native WinForms
            # push button as Pane. Preserve the child HWND for scoped dispatch.
            if handle and row.get("role") in {"ControlType.Button", "ControlType.Pane"}:
                ui = ctypes.windll.user32
                native_class = ctypes.create_unicode_buffer(256)
                ui.GetClassNameW(wt.HWND(handle), native_class, len(native_class))
                cls = native_class.value.lower()
                if ((cls == "button" or cls.startswith("windowsforms10.button."))
                        and ui.IsChild(wt.HWND(hwnd), wt.HWND(handle))
                        and (ui.GetWindowLongW(wt.HWND(handle), -16) & 15) in (0, 1)):
                    row["native_handle"] = handle
                    row["role"] = "ControlType.Button"
            # Legacy Win32 edit fields sometimes expose their content as a Pane's Name.
            if class_name == "edit":
                style = ctypes.windll.user32.GetWindowLongW(wt.HWND(handle), -16) if handle else 0
                if not style or style & 0x20:  # ES_PASSWORD
                    row.update(sensitive=True, name="", value="")
                else:
                    row.update(edit_hwnd=handle, multiline=bool(style & 4))
                    if row["role"] == "ControlType.Pane":
                        row.update(role="ControlType.Edit", value=row["name"][:120], name="")
            elif not row["sensitive"] and (
                row.get("role") == "ControlType.Document"
                or class_name in {"richeditd2dpt", "richedit20w", "richedit50w", "richedit"}
            ):
                # Windows 11 Notepad (RichEditD2DPT) and UIA Document surfaces support multiline input.
                row["multiline"] = True
            if row["sensitive"]:
                row.update(name="", value="")
            elif row["value"] and row["name"].startswith(row["value"]):
                row["name"] = ""
        return rows
    except Exception as exc:
        import logging
        logging.getLogger(__name__).warning("Control mapping failed (%s)", type(exc).__name__)
        return []


def append_edit_text(hwnd, edit, text):
    """Only insert at a collapsed end selection of the focused native EDIT."""
    _require_windows()
    ui = ctypes.windll.user32
    field = wt.HWND(edit)
    ui.GetForegroundWindow.restype = wt.HWND
    style = ui.GetWindowLongW(field, -16)
    name = ctypes.create_unicode_buffer(32)
    if (not ui.GetClassNameW(field, name, 32) or name.value.lower() != "edit"
            or not ui.IsChild(wt.HWND(hwnd), field) or not style or style & (0x20 | 0x800)
            or ("\n" in text and not style & 4) or "\r" in text):
        return False

    class GuiInfo(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("flags", wt.DWORD), ("active", wt.HWND),
                    ("focus", wt.HWND), ("other", wt.HWND * 4), ("caret", wt.RECT)]

    info = GuiInfo()
    info.size = ctypes.sizeof(info)
    start, end = wt.DWORD(), wt.DWORD()
    reply = ctypes.c_size_t()
    # EM_GETSEL / EM_REPLACESEL. Never synthesize Enter or touch the clipboard.
    if not ui.SendMessageTimeoutW(field, 0xB0, ctypes.byref(start), ctypes.byref(end),
                                  2, 300, ctypes.byref(reply)):
        return False
    if not ui.SendMessageTimeoutW(field, 0x0E, 0, 0, 2, 300, ctypes.byref(reply)):
        return False
    if (start.value != end.value or end.value != reply.value or ui.GetForegroundWindow() != hwnd
            or not ui.GetGUIThreadInfo(0, ctypes.byref(info)) or info.focus != edit):
        return False
    literal = wt.LPCWSTR(text.replace("\n", "\r\n"))
    return bool(ui.SendMessageTimeoutW(field, 0xC2, 1, literal, 2, 500, ctypes.byref(reply)))


def ocr_image_winrt(image_path: Path) -> list[dict[str, Any]]:
    """Run local Windows.Media.Ocr (WinRT) on an image file and return line/word bounding boxes."""
    _require_windows()
    path = Path(image_path).resolve()
    if not path.is_file():
        return []
    safe_path = str(path).replace("'", "''")
    ps = (
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime\n"
        "[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime] | Out-Null\n"
        "[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime] | Out-Null\n"
        "[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime] | Out-Null\n"
        "$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]\n"
        "function Await($op, $t) { $m = $asTaskGeneric.MakeGenericMethod($t); $task = $m.Invoke($null, @($op)); $task.Wait(10000) | Out-Null; return $task.Result }\n"
        f"$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{safe_path}')) ([Windows.Storage.StorageFile])\n"
        "$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])\n"
        "$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])\n"
        "$bmp = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])\n"
        "$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()\n"
        "if ($null -eq $engine) { Write-Output '[]'; exit 0 }\n"
        "$res = Await ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])\n"
        "$out = New-Object System.Collections.ArrayList\n"
        "foreach ($line in $res.Lines) {\n"
        "  $minX = 1e9; $minY = 1e9; $maxX = 0.0; $maxY = 0.0\n"
        "  foreach ($w in $line.Words) {\n"
        "    $b = $w.BoundingRect\n"
        "    if ($b.X -lt $minX) { $minX = $b.X }\n"
        "    if ($b.Y -lt $minY) { $minY = $b.Y }\n"
        "    if (($b.X + $b.Width) -gt $maxX) { $maxX = $b.X + $b.Width }\n"
        "    if (($b.Y + $b.Height) -gt $maxY) { $maxY = $b.Y + $b.Height }\n"
        "  }\n"
        "  if ($maxX -gt $minX -and $maxY -gt $minY) {\n"
        "    [void]$out.Add(@{ text = [string]$line.Text; confidence = 0.9; x = [double]$minX; y = [double]$minY; width = [double]($maxX - $minX); height = [double]($maxY - $minY) })\n"
        "  }\n"
        "}\n"
        "$out | ConvertTo-Json -Compress\n"
    )
    rc, out, _err = _run_ps_hidden(ps, timeout=15)
    if rc != 0 or not out.strip():
        return []
    try:
        parsed = json.loads(out.strip())
        if isinstance(parsed, dict):
            return [parsed]
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _smooth_move_cursor(u32: Any, dst_x: int, dst_y: int, *, steps: int = 12, duration_s: float = 0.14) -> None:
    """Move the Windows cursor; instant by default (MC-07 low-latency), smooth glide when CCODE_SMOOTH_CURSOR=1."""
    if os.environ.get("CCODE_SMOOTH_CURSOR") != "1":
        u32.SetCursorPos(int(dst_x), int(dst_y))
        return
    pt = wt.POINT()
    if not u32.GetCursorPos(ctypes.byref(pt)):
        u32.SetCursorPos(int(dst_x), int(dst_y))
        return
    sx, sy = int(pt.x), int(pt.y)
    dx, dy = int(dst_x) - sx, int(dst_y) - sy
    if abs(dx) < 3 and abs(dy) < 3:
        u32.SetCursorPos(int(dst_x), int(dst_y))
        return
    delay = max(0.004, duration_s / max(1, steps))
    for i in range(1, steps + 1):
        t = i / steps
        eased = 1.0 - (1.0 - t) ** 3
        u32.SetCursorPos(int(round(sx + dx * eased)), int(round(sy + dy * eased)))
        time.sleep(delay)


def send_input_action(
    kind: str,
    *,
    text: str = "",
    keys: str = "",
    x: int | None = None,
    y: int | None = None,
    dst_x: int | None = None,
    dst_y: int | None = None,
    delta: int = 0,
    button: str = "left",
) -> dict[str, Any]:
    """Perform mouse move/click/scroll/drag or keyboard hotkey/text input via Win32 User32."""
    _require_windows()
    u32 = ctypes.windll.user32
    act = (kind or "").strip().lower()

    if act in {"move", "click", "double_click", "right_click"}:
        if x is not None and y is not None:
            _smooth_move_cursor(u32, int(x), int(y))
        if act == "move":
            return {"ok": True, "action": "move", "x": x, "y": y}
        if act == "right_click" or button == "right":
            down, up = 0x0008, 0x0010
        elif button == "middle":
            down, up = 0x0020, 0x0040
        else:
            down, up = 0x0002, 0x0004
        clicks = 2 if act == "double_click" else 1
        for _ in range(clicks):
            u32.mouse_event(down, 0, 0, 0, 0)
            u32.mouse_event(up, 0, 0, 0, 0)
            if clicks > 1:
                time.sleep(0.05)
        return {"ok": True, "action": act, "x": x, "y": y, "button": button}

    if act == "scroll":
        if x is not None and y is not None:
            _smooth_move_cursor(u32, int(x), int(y), steps=8, duration_s=0.09)
        MOUSEEVENTF_WHEEL = 0x0800
        wheel_delta = int(delta) * 120
        u32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, ctypes.c_uint32(wheel_delta & 0xFFFFFFFF), 0)
        return {"ok": True, "action": "scroll", "x": x, "y": y, "delta": int(delta)}

    if act == "drag":
        if x is None or y is None or dst_x is None or dst_y is None:
            return {"ok": False, "error": "drag 需要提供起点 (x, y) 与终点 (dst_x, dst_y)。"}
        MOUSEEVENTF_LEFTDOWN = 0x0002
        MOUSEEVENTF_LEFTUP = 0x0004
        _smooth_move_cursor(u32, int(x), int(y), steps=10, duration_s=0.11)
        smooth = os.environ.get("CCODE_SMOOTH_CURSOR") == "1"
        time.sleep(0.02 if smooth else 0.008)
        u32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        steps = 14 if smooth else 5
        step_sleep = 0.012 if smooth else 0.004
        for i in range(1, steps + 1):
            t = i / steps
            eased = 1.0 - (1.0 - t) ** 3
            ix = int(round(x + (dst_x - x) * eased))
            iy = int(round(y + (dst_y - y) * eased))
            u32.SetCursorPos(ix, iy)
            time.sleep(step_sleep)
        u32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        return {"ok": True, "action": "drag", "x": int(x), "y": int(y), "dst_x": int(dst_x), "dst_y": int(dst_y)}

    if act == "hotkey":
        tokens = [tok.strip().lower() for tok in (keys or text).split("+") if tok.strip()]
        if not tokens:
            return {"ok": False, "error": "请提供 keys，例如 'ctrl+c' 或 'win+d'。"}
        vks: list[int] = []
        for tok in tokens:
            if tok in _VK_MAP:
                vks.append(_VK_MAP[tok])
            elif len(tok) == 1 and tok.isalnum():
                vks.append(ord(tok.upper()))
            else:
                return {"ok": False, "error": f"不支持的按键：{tok}"}
        KEYEVENTF_KEYUP = 0x0002
        for vk in vks:
            u32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.03)
        for vk in reversed(vks):
            u32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
        return {"ok": True, "action": "hotkey", "keys": "+".join(tokens)}

    if act == "type":
        if not text:
            return {"ok": False, "error": "请提供要输入的文本 text。"}
        # Use Win32 SendInput with KEYEVENTF_UNICODE so special characters (+, ^, %, ~,
        # parentheses, braces) and CJK/Unicode text are typed literally without SendKeys errors.
        class _KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wt.WORD),
                ("wScan", wt.WORD),
                ("dwFlags", wt.DWORD),
                ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        class _MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", wt.LONG),
                ("dy", wt.LONG),
                ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD),
                ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        class _INPUTUNION(ctypes.Union):
            _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]

        class _INPUT(ctypes.Structure):
            _fields_ = [("type", wt.DWORD), ("union", _INPUTUNION)]

        INPUT_KEYBOARD = 1
        KEYEVENTF_UNICODE = 0x0004
        KEYEVENTF_KEYUP = 0x0002

        utf16 = text.encode("utf-16-le")
        code_units = [int.from_bytes(utf16[i:i + 2], "little") for i in range(0, len(utf16), 2)]
        events = (_INPUT * (len(code_units) * 2))()
        idx = 0
        for unit in code_units:
            events[idx].type = INPUT_KEYBOARD
            events[idx].union.ki = _KEYBDINPUT(0, unit, KEYEVENTF_UNICODE, 0, 0)
            idx += 1
            events[idx].type = INPUT_KEYBOARD
            events[idx].union.ki = _KEYBDINPUT(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0)
            idx += 1
        sent = u32.SendInput(len(events), ctypes.byref(events), ctypes.sizeof(_INPUT))
        if sent == 0:
            return {"ok": False, "error": "Win32 SendInput 输入文本失败（目标窗口可能处于更高权限级别）。"}
        return {"ok": True, "action": "type", "length": len(text)}

    return {"ok": False, "error": f"不支持的输入类型：{act}（支持 move/click/double_click/right_click/scroll/drag/hotkey/type）"}


class WindowsToolsMixin:
    """Agent tool adapters for controlling the local Windows machine."""

    def _win_system_info(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        try:
            info = get_system_overview()
            return ToolResult(ok=True, output=format_system_overview(info), metadata=info)
        except Exception as exc:
            return ToolResult(ok=False, output=f"获取 Windows 系统信息失败：{exc}")

    def _win_window_list(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        try:
            wins = list_windows(action.query or "")
            if not wins:
                return ToolResult(ok=True, output="未找到匹配的可见窗口。", metadata={"windows": []})
            lines = [f"共 {len(wins)} 个可见窗口："]
            for w in wins[:40]:
                flags = []
                if w["active"]:
                    flags.append("当前焦点")
                if w["minimized"]:
                    flags.append("最小化")
                elif w["maximized"]:
                    flags.append("最大化")
                state = f" [{','.join(flags)}]" if flags else ""
                lines.append(
                    f"- hwnd={w['hwnd']} pid={w['pid']} ({w['process']}) "
                    f"{w['width']}x{w['height']}@({w['x']},{w['y']}){state} | {w['title']}"
                )
            return ToolResult(ok=True, output="\n".join(lines), metadata={"windows": wins[:40]})
        except Exception as exc:
            return ToolResult(ok=False, output=f"枚举窗口失败：{exc}")

    def _win_window_control(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        try:
            res = control_window(
                action.action or "focus",
                hwnd=action.hwnd,
                query=action.query or action.message or "",
                x=action.x,
                y=action.y,
                width=action.width,
                height=action.height,
            )
            if not res.get("ok"):
                return ToolResult(ok=False, output=str(res.get("error", "窗口控制失败")), metadata=res)
            w = res["window"]
            return ToolResult(
                ok=True,
                output=f"已对窗口「{w['title']}」(hwnd={w['hwnd']}, {w['process']}) 执行操作：{res['action']}",
                metadata=res,
            )
        except Exception as exc:
            return ToolResult(ok=False, output=f"窗口控制失败：{exc}")

    def _win_process_list(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        try:
            procs = list_processes(action.query or "", limit=35)
            if not procs:
                return ToolResult(ok=True, output="未找到匹配的进程。", metadata={"processes": []})
            lines = [f"进程列表（按内存占用降序，共 {len(procs)} 项）："]
            for p in procs:
                title = f" — {p['title']}" if p.get("title") else ""
                lines.append(f"- PID {p['pid']:<6} {p['name']:<24} {p['memory_mb']:>7.1f} MB  CPU {p['cpu_s']}s{title}")
            return ToolResult(ok=True, output="\n".join(lines), metadata={"processes": procs})
        except Exception as exc:
            return ToolResult(ok=False, output=f"获取进程列表失败：{exc}")

    def _win_process_kill(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        if self.terminal.policy == "off":
            return ToolResult(ok=False, output="终端与主机操控权限已禁用（policy: off）。")
        try:
            res = kill_process(pid=action.pid, name=action.query or action.command or "")
            return ToolResult(
                ok=bool(res.get("ok")),
                output=str(res.get("output") or res.get("error") or ""),
                metadata=res,
            )
        except Exception as exc:
            return ToolResult(ok=False, output=f"结束进程失败：{exc}")

    def _win_open(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        if self.terminal.policy == "off":
            return ToolResult(ok=False, output="终端与主机操控权限已禁用（policy: off）。")
        target = action.path or action.query or action.command or action.message or ""
        app_name = getattr(action, "app", "") or ""
        try:
            res = open_target(target, reveal=bool(action.reveal), app=str(app_name))
            if not res.get("ok"):
                return ToolResult(ok=False, output=str(res.get("error", "打开失败")), metadata=res)
            return ToolResult(ok=True, output=f"已打开：{res['target']}（模式：{res['mode']}）", metadata=res)
        except Exception as exc:
            return ToolResult(ok=False, output=f"打开目标失败：{exc}")

    def _win_clipboard(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        act = (action.action or ("set" if action.content is not None else "get")).strip().lower()
        try:
            if act in {"set", "write"}:
                text = action.content if action.content is not None else (action.message or "")
                clipboard_set(text)
                return ToolResult(ok=True, output=f"已写入剪贴板（{len(text)} 字符）。", metadata={"action": "set", "length": len(text)})
            text = clipboard_get()
            preview = text if len(text) <= 4000 else text[:4000] + f"\n… (+{len(text) - 4000} chars)"
            return ToolResult(ok=True, output=preview or "（剪贴板为空）", metadata={"action": "get", "length": len(text)})
        except Exception as exc:
            return ToolResult(ok=False, output=f"剪贴板操作失败：{exc}")

    def _win_screenshot(self, action: Any) -> Any:
        from ccode.configuration import data_dir
        from ccode.tools import ToolResult
        try:
            dest = data_dir(".") / "cyberfox_uploads"
            res = capture_screenshot(dest, hwnd=action.hwnd)
            if not res.get("ok"):
                return ToolResult(ok=False, output=str(res.get("error", "截屏失败")), metadata=res)
            return ToolResult(
                ok=True,
                output=f"已截取 Windows 屏幕：{res['filename']}（{res['width']}×{res['height']}，{res['size']} 字节）\n路径：{res['path']}",
                metadata=res,
            )
        except Exception as exc:
            return ToolResult(ok=False, output=f"截屏失败：{exc}")

    def _win_notify(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        try:
            res = send_notification(action.title or "ccode", action.message or action.content or "任务已完成")
            return ToolResult(ok=True, output=f"已发送 Windows 桌面通知：{res['title']} — {res['message']}", metadata=res)
        except Exception as exc:
            return ToolResult(ok=False, output=f"发送通知失败：{exc}")

    def _win_input(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        if self.terminal.policy == "off":
            return ToolResult(ok=False, output="终端与主机操控权限已禁用（policy: off）。")
        try:
            res = send_input_action(
                action.action or "",
                text=action.content or action.message or "",
                keys=action.keys or "",
                x=action.x,
                y=action.y,
            )
            if not res.get("ok"):
                return ToolResult(ok=False, output=str(res.get("error", "输入模拟失败")), metadata=res)
            return ToolResult(ok=True, output=f"已执行 Windows 键鼠操作：{json.dumps(res, ensure_ascii=False)}", metadata=res)
        except Exception as exc:
            return ToolResult(ok=False, output=f"键鼠操作失败：{exc}")

    def _win_network_services(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        try:
            res = list_network_and_services(action.query or "")
            if not res.get("ok"):
                return ToolResult(ok=False, output=str(res.get("error", "查询失败")), metadata=res)
            lines = []
            ports = res.get("ports", [])
            svcs = res.get("services", [])
            lines.append(f"监听 TCP 端口（{len(ports)} 项）：")
            for p in ports[:30]:
                lines.append(f"- {p.get('addr')}:{p.get('port')}  PID={p.get('pid')} ({p.get('process')})")
            lines.append("")
            lines.append(f"Windows 服务（{len(svcs)} 项）：")
            for s in svcs[:25]:
                lines.append(f"- [{s.get('status')}] {s.get('name')} — {s.get('display')}")
            return ToolResult(ok=True, output="\n".join(lines), metadata=res)
        except Exception as exc:
            return ToolResult(ok=False, output=f"查询网络与服务失败：{exc}")

