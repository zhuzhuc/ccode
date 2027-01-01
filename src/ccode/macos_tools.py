"""Native macOS desktop & system control capabilities for ccode.

Mirrors `windows_tools.py` with identical API & telemetry schemas so the
unified Control Center, topbar telemetry pill, and AI agent desktop tools
work seamlessly on macOS with zero external dependencies.
"""
from __future__ import annotations

import ctypes
import json
import os
import platform
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

IS_MACOS = sys.platform == "darwin"

_PROTECTED_PROCESSES = {
    "kernel_task", "launchd", "windowserver", "loginwindow", "finder",
    "dock", "systemuiserver", "coreaudiod", "syslogd", "configd",
    "opendirectoryd", "securityd", "mds", "mds_stores",
}

_APP_ALIASES: dict[str, tuple[str, str]] = {
    "textedit": ("app", "TextEdit"),
    "notepad": ("app", "TextEdit"),
    "calc": ("app", "Calculator"),
    "calculator": ("app", "Calculator"),
    "activity": ("app", "Activity Monitor"),
    "taskmgr": ("app", "Activity Monitor"),
    "settings": ("url", "x-apple.systempreferences:"),
    "systemsettings": ("url", "x-apple.systempreferences:"),
    "finder": ("app", "Finder"),
    "explorer": ("app", "Finder"),
    "terminal": ("app", "Terminal"),
}

_CPU_LOCK = threading.Lock()
_LAST_CPU_TICKS: tuple[int, int, int, int, float] | None = None
_LAST_CPU_PERCENT: float = 0.0
_NET_IO_LOCK = threading.Lock()
_NET_IO_PREV: tuple[float, int, int] | None = None
_IPV4_CACHE: tuple[float, str, list[str]] | None = None
_OS_LABEL_CACHE: str | None = None
_NET_SVC_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_WINDOWS_LOCK = threading.Lock()
_WINDOWS_CACHE: tuple[float, list[dict[str, Any]]] | None = None
_MACH_LIBC: ctypes.CDLL | None = None


def _require_macos() -> None:
    if not IS_MACOS:
        raise RuntimeError("该功能仅支持 macOS 平台。")


def _run_cmd(args: list[str], timeout: float = 8.0, stdin_text: str | None = None) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            args,
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "command timed out"
    except Exception as exc:
        return -1, "", str(exc)


def _macos_label() -> str:
    global _OS_LABEL_CACHE
    if _OS_LABEL_CACHE:
        return _OS_LABEL_CACHE
    rc, out, _ = _run_cmd(["/usr/bin/sw_vers", "-productVersion"], timeout=3.0)
    ver = out.strip() if rc == 0 and out.strip() else platform.mac_ver()[0]
    _OS_LABEL_CACHE = f"macOS {ver}".strip()
    return _OS_LABEL_CACHE


# ---- Mach CPU / Memory / Uptime (zero-subprocess, sub-millisecond) ----

def _get_mach_libc() -> ctypes.CDLL | None:
    global _MACH_LIBC
    if _MACH_LIBC is not None:
        return _MACH_LIBC
    if not IS_MACOS:
        return None
    try:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        libc.mach_host_self.restype = ctypes.c_uint32
        libc.host_statistics.argtypes = [
            ctypes.c_uint32,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_uint32),
        ]
        libc.host_statistics.restype = ctypes.c_int
        libc.host_statistics64.argtypes = [
            ctypes.c_uint32,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_uint32),
        ]
        libc.host_statistics64.restype = ctypes.c_int
        _MACH_LIBC = libc
        return libc
    except Exception:
        return None


def _read_mach_cpu_ticks() -> tuple[int, int, int, int] | None:
    """Return (user, system, idle, nice) cumulative CPU ticks via Mach host_statistics."""
    libc = _get_mach_libc()
    if libc is None:
        return None
    try:
        HOST_CPU_LOAD_INFO = 3
        CPU_STATE_MAX = 4
        info = (ctypes.c_uint32 * CPU_STATE_MAX)()
        count = ctypes.c_uint32(CPU_STATE_MAX)
        kr = libc.host_statistics(libc.mach_host_self(), HOST_CPU_LOAD_INFO, info, ctypes.byref(count))
        if kr != 0:
            return None
        return int(info[0]), int(info[1]), int(info[2]), int(info[3])
    except Exception:
        return None


def _sample_cpu_percent(interval: float = 0.06) -> float:
    global _LAST_CPU_TICKS, _LAST_CPU_PERCENT
    if not IS_MACOS:
        return 0.0
    now = time.monotonic()
    with _CPU_LOCK:
        prev = _LAST_CPU_TICKS
        last_pct = _LAST_CPU_PERCENT
    cur = _read_mach_cpu_ticks()
    if cur is None:
        return 0.0
    if prev is not None and (now - prev[4]) < 0.05:
        return last_pct
    if prev is not None and (now - prev[4]) <= 30.0:
        du = cur[0] - prev[0]
        ds = cur[1] - prev[1]
        di = cur[2] - prev[2]
        dn = cur[3] - prev[3]
        with _CPU_LOCK:
            _LAST_CPU_TICKS = (cur[0], cur[1], cur[2], cur[3], now)
    else:
        time.sleep(interval)
        cur2 = _read_mach_cpu_ticks()
        if cur2 is None:
            return 0.0
        du = cur2[0] - cur[0]
        ds = cur2[1] - cur[1]
        di = cur2[2] - cur[2]
        dn = cur2[3] - cur[3]
        with _CPU_LOCK:
            _LAST_CPU_TICKS = (cur2[0], cur2[1], cur2[2], cur2[3], time.monotonic())
    total = du + ds + di + dn
    if total <= 0:
        return last_pct
    busy = max(0, du + ds + dn)
    pct = round((busy / total) * 100.0, 1)
    with _CPU_LOCK:
        _LAST_CPU_PERCENT = pct
    return pct


def _read_mach_used_pages() -> int | None:
    """Read Activity-Monitor-style used pages via Mach host_statistics64 (zero subprocess)."""
    libc = _get_mach_libc()
    if libc is None:
        return None
    try:
        HOST_VM_INFO64 = 4
        HOST_VM_INFO64_COUNT = 38
        vm = (ctypes.c_uint32 * HOST_VM_INFO64_COUNT)()
        count = ctypes.c_uint32(HOST_VM_INFO64_COUNT)
        kr = libc.host_statistics64(libc.mach_host_self(), HOST_VM_INFO64, vm, ctypes.byref(count))
        if kr != 0 or count.value < 33:
            return None
        # struct vm_statistics64 layout: [1]=active_count, [3]=wire_count, [32]=compressor_page_count
        used_pages = int(vm[1]) + int(vm[3]) + int(vm[32])
        return used_pages if used_pages > 0 else None
    except Exception:
        return None


def _read_memory_info() -> dict[str, float]:
    # Query physical pages in-process, including when sysctl cannot run.
    total_bytes, page_size = 0, 4096
    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        pages = os.sysconf("SC_PHYS_PAGES")
        if pages > 0 and page_size > 0:
            total_bytes = pages * page_size
    except (AttributeError, ValueError, OSError):
        pass
    if not total_bytes:
        rc, out, _ = _run_cmd(["/usr/sbin/sysctl", "-n", "hw.memsize"], timeout=3.0)
        if rc == 0 and out.strip().isdigit():
            total_bytes = int(out.strip())

    used_bytes = 0
    mach_used_pages = _read_mach_used_pages()
    if mach_used_pages is not None:
        used_bytes = mach_used_pages * page_size
    else:
        rc_vm, vm_out, _ = _run_cmd(["/usr/bin/vm_stat"], timeout=3.0)
        if rc_vm == 0 and vm_out:
            m_ps = re.search(r"page size of (\d+) bytes", vm_out)
            if m_ps:
                page_size = int(m_ps.group(1))
            stats: dict[str, int] = {}
            for line in vm_out.splitlines():
                if ":" not in line:
                    continue
                key, val = line.split(":", 1)
                digits = val.strip().rstrip(".")
                if digits.isdigit():
                    stats[key.strip().lower()] = int(digits)
            active = stats.get("pages active", 0)
            wired = stats.get("pages wired down", 0)
            compressed = stats.get("pages occupied by compressor", 0)
            used_pages = active + wired + compressed
            if used_pages > 0:
                used_bytes = used_pages * page_size

    if total_bytes <= 0:
        return {"total_gb": 0.0, "used_gb": 0.0, "avail_gb": 0.0, "percent": 0.0}
    used_bytes = min(total_bytes, max(0, used_bytes))
    avail_bytes = max(0, total_bytes - used_bytes)
    total_gb = round(total_bytes / (1024 ** 3), 2)
    used_gb = round(used_bytes / (1024 ** 3), 2)
    avail_gb = round(avail_bytes / (1024 ** 3), 2)
    pct = round((used_bytes / total_bytes) * 100.0, 1) if total_bytes else 0.0
    return {"total_gb": total_gb, "used_gb": used_gb, "avail_gb": avail_gb, "percent": pct}


def _read_uptime_seconds() -> int:
    libc = _get_mach_libc()
    if libc is not None:
        try:
            class _Timeval(ctypes.Structure):
                _fields_ = [("tv_sec", ctypes.c_long), ("tv_usec", ctypes.c_int)]
            tv = _Timeval()
            sz = ctypes.c_size_t(ctypes.sizeof(tv))
            if libc.sysctlbyname(b"kern.boottime", ctypes.byref(tv), ctypes.byref(sz), None, 0) == 0 and tv.tv_sec > 0:
                return max(0, int(time.time()) - int(tv.tv_sec))
        except Exception:
            pass
    rc, out, _ = _run_cmd(["/usr/sbin/sysctl", "-n", "kern.boottime"], timeout=3.0)
    if rc == 0:
        m = re.search(r"sec\s*=\s*(\d+)", out)
        if m:
            return max(0, int(time.time()) - int(m.group(1)))
    return 0


def get_telemetry_light() -> dict[str, Any]:
    """Sub-millisecond CPU + memory snapshot for topbar polling (zero subprocesses)."""
    _require_macos()
    return {
        "cpu_percent": _sample_cpu_percent(),
        "memory": _read_memory_info(),
    }


def _cached_host_ipv4() -> tuple[str, list[str]]:
    global _IPV4_CACHE
    now = time.monotonic()
    cached = _IPV4_CACHE
    if cached and (now - cached[0]) < 15.0:
        return cached[1], list(cached[2])
    hostname = socket.gethostname()
    ips: list[str] = []
    rc, out, _ = _run_cmd(["/sbin/ifconfig"], timeout=3.0)
    if rc == 0:
        for m in re.finditer(r"\binet\s+(\d+\.\d+\.\d+\.\d+)\b", out):
            ip = m.group(1)
            if not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    if not ips:
        try:
            for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
                ip = str(info[4][0])
                if not ip.startswith("127.") and ip not in ips:
                    ips.append(ip)
        except Exception:
            pass
    _IPV4_CACHE = (now, hostname, ips[:6])
    return hostname, ips[:6]


def _sample_network_throughput() -> dict[str, float]:
    """Sample live aggregate RX/TX KB/s across active non-loopback interfaces via netstat -ibn."""
    global _NET_IO_PREV
    rx_total = 0
    tx_total = 0
    seen_ifaces: set[str] = set()
    rc, out, _ = _run_cmd(["/usr/sbin/netstat", "-ibn"], timeout=3.0)
    if rc == 0 and out:
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) < 10:
                continue
            name = parts[0]
            if name.startswith("lo") or name in seen_ifaces:
                continue
            if not parts[2].startswith("<Link#"):
                continue
            # Columns for <Link#N>: Name Mtu Network Address Ipkts Ierrs Ibytes Opkts Oerrs Obytes [Coll]
            # Address may be absent on utun/awdl; Ibytes & Obytes sit at (-5, -2) or (-4, -1)
            nums = [p for p in parts[3:] if p.isdigit()]
            if len(nums) >= 6:
                try:
                    # Ipkts, Ierrs, Ibytes, Opkts, Oerrs, Obytes [, Coll]
                    ibytes = int(nums[2])
                    obytes = int(nums[5])
                    rx_total += ibytes
                    tx_total += obytes
                    seen_ifaces.add(name)
                except ValueError:
                    continue
    now = time.monotonic()
    with _NET_IO_LOCK:
        prev = _NET_IO_PREV
        _NET_IO_PREV = (now, rx_total, tx_total)
    rx_kbps = 0.0
    tx_kbps = 0.0
    if prev is not None:
        dt = now - prev[0]
        if 0.05 <= dt <= 30.0:
            drx = max(0, rx_total - prev[1])
            dtx = max(0, tx_total - prev[2])
            rx_kbps = round((drx / dt) / 1024.0, 1)
            tx_kbps = round((dtx / dt) / 1024.0, 1)
    return {
        "rx_kbps": rx_kbps,
        "tx_kbps": tx_kbps,
        "rx_mb": round(rx_total / (1024.0 * 1024.0), 1),
        "tx_mb": round(tx_total / (1024.0 * 1024.0), 1),
    }


def _read_drives() -> list[dict[str, Any]]:
    drives: list[dict[str, Any]] = []
    seen_devs: set[int] = set()
    candidates: list[tuple[str, str]] = [("Macintosh HD (/)", "/")]
    volumes_dir = Path("/Volumes")
    if volumes_dir.is_dir():
        try:
            for child in sorted(volumes_dir.iterdir()):
                if child.is_dir() and not child.name.startswith("."):
                    candidates.append((child.name, str(child)))
        except OSError:
            pass
    for label, path in candidates:
        try:
            st = os.stat(path)
            if st.st_dev in seen_devs:
                continue
            vfs = os.statvfs(path)
            total = vfs.f_frsize * vfs.f_blocks
            if total < 1024 ** 3:  # skip tiny virtual mounts (<1 GB)
                continue
            free = vfs.f_frsize * vfs.f_bavail
            used = max(0, total - free)
            seen_devs.add(st.st_dev)
            drives.append({
                "drive": label,
                "total_gb": round(total / (1024 ** 3), 1),
                "used_gb": round(used / (1024 ** 3), 1),
                "free_gb": round(free / (1024 ** 3), 1),
                "percent": round((used / total) * 100.0, 1) if total else 0.0,
            })
        except OSError:
            continue
    return drives[:8]


_CPU_NAME_CACHE: str | None = None
_GPU_CACHE: list[dict[str, Any]] | None = None


def _read_cpu_name() -> str:
    """Read human-readable macOS CPU/Apple Silicon model name via sysctl (cached)."""
    global _CPU_NAME_CACHE
    if _CPU_NAME_CACHE is not None:
        return _CPU_NAME_CACHE
    rc, out, _ = _run_cmd(["sysctl", "-n", "machdep.cpu.brand_string"], timeout=2.0)
    name = out.strip() if rc == 0 else ""
    if not name:
        name = platform.processor() or platform.machine() or ""
    _CPU_NAME_CACHE = name
    return name


def _parse_vram_gb(raw: str) -> float | None:
    m = re.search(r"([\d.]+)\s*(GB|GiB|MB|MiB)", str(raw or ""), re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith("m"):
        return round(val / 1024.0, 2)
    return round(val, 2)


def _read_gpus() -> list[dict[str, Any]]:
    """Read macOS GPU / Apple Silicon graphics adapters via system_profiler (cached once)."""
    global _GPU_CACHE
    if _GPU_CACHE is not None:
        return list(_GPU_CACHE)
    gpus: list[dict[str, Any]] = []
    rc, out, _ = _run_cmd(["system_profiler", "SPDisplaysDataType", "-json"], timeout=4.0)
    if rc == 0 and out.strip():
        try:
            data = json.loads(out)
            for item in data.get("SPDisplaysDataType") or []:
                if not isinstance(item, dict):
                    continue
                model = str(item.get("sppci_model") or item.get("_name") or "").strip()
                if not model:
                    continue
                cores = str(item.get("sppci_cores") or "").strip()
                vram = _parse_vram_gb(item.get("spdisplays_vram") or item.get("spdisplays_vram_shared") or "")
                label = f"{model} ({cores}-core)" if cores and cores not in model else model
                entry: dict[str, Any] = {"name": label}
                if vram is not None:
                    entry["vram_gb"] = vram
                gpus.append(entry)
        except Exception:
            pass
    _GPU_CACHE = gpus
    return list(gpus)


def get_system_overview() -> dict[str, Any]:
    """Return structured macOS host telemetry matching windows_tools schema."""
    _require_macos()
    hostname, ips = _cached_host_ipv4()
    return {
        "os": _macos_label(),
        "hostname": hostname,
        "arch": platform.machine() or "arm64",
        "cpu_name": _read_cpu_name(),
        "cpu_cores": os.cpu_count() or 1,
        "cpu_percent": _sample_cpu_percent(),
        "gpus": _read_gpus(),
        "uptime_seconds": _read_uptime_seconds(),
        "memory": _read_memory_info(),
        "drives": _read_drives(),
        "ipv4": ips,
        "network": _sample_network_throughput(),
    }


def format_system_overview(info: dict[str, Any]) -> str:
    mem = info.get("memory") or {}
    net = info.get("network") or {}
    cpu_name = str(info.get("cpu_name") or "").strip()
    cpu_desc = f"{cpu_name} · " if cpu_name else ""
    lines = [
        f"系统：{info.get('os', 'macOS')} ({info.get('arch', '')})",
        f"主机：{info.get('hostname', '')}  |  运行时间：{int(info.get('uptime_seconds', 0)) // 3600} 小时",
        f"CPU：{cpu_desc}{info.get('cpu_percent', 0)}% ({info.get('cpu_cores', 1)} 逻辑核心)",
    ]
    gpus = info.get("gpus") or []
    if gpus:
        gpu_parts = [
            f"{g['name']} ({g['vram_gb']} GB)" if g.get("vram_gb") else str(g.get("name") or "")
            for g in gpus
            if g.get("name")
        ]
        if gpu_parts:
            lines.append(f"显卡：{' / '.join(gpu_parts)}")
    lines.extend([
        f"内存：{mem.get('used_gb', 0)} / {mem.get('total_gb', 0)} GiB ({mem.get('percent', 0)}%)",
        f"网络：↓ {net.get('rx_kbps', 0)} KB/s  ↑ {net.get('tx_kbps', 0)} KB/s  IPv4: {', '.join(info.get('ipv4') or ['127.0.0.1'])}",
    ])
    for d in info.get("drives") or []:
        lines.append(f"磁盘 {d['drive']}：{d['free_gb']} GB 可用 / {d['total_gb']} GB ({d['percent']}%)")
    return "\n".join(lines)


# ---- Desktop Windows & Running Apps ----

def _mac_window_snapshot() -> list[dict[str, Any]]:
    """Read fresh CG bounds and foreground owner; never reuse an authorization snapshot."""
    import objc
    from AppKit import NSWorkspace, NSRunningApplication
    from Quartz import (CGWindowListCopyWindowInfo, kCGWindowListOptionAll,
                        kCGWindowListExcludeDesktopElements)

    with objc.autorelease_pool():
        workspace = NSWorkspace.sharedWorkspace()
        front = workspace.frontmostApplication()
        front_pid = front.processIdentifier() if front else -1
        windows = CGWindowListCopyWindowInfo(
            kCGWindowListOptionAll | kCGWindowListExcludeDesktopElements, 0)
        if not windows:
            raise RuntimeError("CoreGraphics snapshot unavailable")
        by_pid = {}
        for item in windows:
            if item.get("kCGWindowLayer") != 0 or item.get("kCGWindowAlpha", 0) <= 0:
                continue
            bounds = item.get("kCGWindowBounds", {})
            width, height = bounds.get("Width", 0), bounds.get("Height", 0)
            if width < 120 or height < 60:
                continue
            pid = int(item["kCGWindowOwnerPID"])
            by_pid.setdefault(pid, []).append(dict(
                hwnd=int(item["kCGWindowNumber"]), ax_title=str(item.get("kCGWindowName") or ""),
                x=float(bounds["X"]), y=float(bounds["Y"]), width=float(width), height=float(height),
                other_space=not bool(item.get("kCGWindowIsOnscreen"))))
        result = []
        # NSWorkspace.runningApplications may lag when the backend has no AppKit
        # run loop. Resolve new CG owners directly and confirm focus independently.
        pids = set(by_pid) | {int(app.processIdentifier()) for app in workspace.runningApplications()}
        first_visible = None
        for owner, owned in by_pid.items():
            if any(not row["other_space"] for row in owned):
                first_visible = owner
                break
        if first_visible != front_pid:
            raise RuntimeError("Foreground owner needs a fresh workspace query")
        for app_pid in pids:
            app = NSRunningApplication.runningApplicationWithProcessIdentifier_(app_pid)
            if not app or app.isTerminated() or app.activationPolicy() != 0:
                continue
            pid = int(app.processIdentifier())
            name = str(app.localizedName() or app.bundleIdentifier() or "App")
            rows = by_pid.get(pid, [])
            visible = [r for r in rows if not r["other_space"]]
            selected = sorted(visible or rows, key=lambda r: r["width"] * r["height"], reverse=True)
            if not selected:
                selected = [dict(hwnd=pid*1000, ax_title="", x=0, y=0, width=0, height=0, other_space=False)]
            for index, row in enumerate(selected[:8]):
                result.append(dict(**row, pid=pid, process=name, title=row["ax_title"] or name,
                                   window_id=row["hwnd"] if rows else None,
                                   legacy_hwnd=pid*1000 + (index+1 if rows else 0),
                                   active=pid == front_pid and index == 0 and not row["other_space"],
                                   minimized=bool(app.isHidden()), maximized=False))
        if not result:
            raise RuntimeError("NSWorkspace unavailable")
        return result


def list_windows(query: str = "", *, force_refresh: bool = False) -> list[dict[str, Any]]:
    """Enumerate visible macOS desktop windows quickly via CoreGraphics + NSWorkspace (no slow System Events loop)."""
    global _WINDOWS_CACHE
    _require_macos()
    q = (query or "").strip().lower()
    now = time.monotonic()
    wins: list[dict[str, Any]] | None = None
    if not force_refresh:
        with _WINDOWS_LOCK:
            cached = _WINDOWS_CACHE
            if cached and (now - cached[0]) < 1.2:
                wins = [dict(w) for w in cached[1]]
    if wins is None:
        try:
            wins = _mac_window_snapshot()
        except Exception:
            wins = _mac_windows_jxa()
        wins.sort(key=lambda w: (not w.get("active", False), str(w.get("process", "")).lower()))
        with _WINDOWS_LOCK:
            _WINDOWS_CACHE = (time.monotonic(), [dict(w) for w in wins])
    if q:
        wins = [
            w for w in wins
            if q in str(w.get("title", "")).lower()
            or q in str(w.get("process", "")).lower()
            or q in str(w.get("pid", ""))
        ]
    return wins[:40]


def _mac_windows_jxa() -> list[dict[str, Any]]:
    # Preserve the JXA fallback in older packaged runtimes.
    jxa = r"""
ObjC.import('AppKit');
ObjC.import('CoreGraphics');
var ws = $.NSWorkspace.sharedWorkspace;
var apps = ws.runningApplications;
var frontApp = ws.frontmostApplication;
var frontPid = frontApp ? Number(frontApp.processIdentifier) : -1;
var appMap = {};
var regularApps = [];
for (var i = 0; i < apps.count; i++) {
  var app = apps.objectAtIndex(i);
  if (app.activationPolicy != 0) continue; // NSApplicationActivationPolicyRegular
  var pid = Number(app.processIdentifier);
  var info = {
    pid: pid,
    name: ObjC.unwrap(app.localizedName) || ObjC.unwrap(app.bundleIdentifier) || 'App',
    hidden: Boolean(app.hidden),
    active: pid === frontPid
  };
  appMap[pid] = info;
  regularApps.push(info);
}
var cgOnscreen = [];
var cgAll = [];
try {
  var refs = $.CGWindowListCopyWindowInfo($.kCGWindowListOptionOnScreenOnly | $.kCGWindowListExcludeDesktopElements, 0);
  cgOnscreen = ObjC.deepUnwrap(ObjC.castRefToObject(refs)) || [];
} catch (_) {}
try {
  var refsAll = $.CGWindowListCopyWindowInfo($.kCGWindowListOptionAll | $.kCGWindowListExcludeDesktopElements, 0);
  cgAll = ObjC.deepUnwrap(ObjC.castRefToObject(refsAll)) || [];
} catch (_) {}
var byPid = {};
var byPidAll = {};
function collect(list, bucket, onscreenFlag) {
  for (var j = 0; j < list.length; j++) {
    var w = list[j];
    if (w.kCGWindowLayer !== 0 || !(w.kCGWindowAlpha > 0)) continue;
    var box = w.kCGWindowBounds || {};
    var bw = Number(box.Width || 0), bh = Number(box.Height || 0);
    // Skip macOS fullscreen menubar/notch/tab-bar helper strips (e.g. Chrome 1512x33, 1512x41).
    if (bw < 120 || bh < 60) continue;
    var pid = Number(w.kCGWindowOwnerPID);
    if (!appMap[pid]) continue;
    if (!bucket[pid]) bucket[pid] = [];
    bucket[pid].push({
      id: w.kCGWindowNumber,
      name: w.kCGWindowName ? String(w.kCGWindowName) : '',
      x: Number(box.X || 0),
      y: Number(box.Y || 0),
      w: bw,
      h: bh,
      area: bw * bh,
      onscreen: onscreenFlag
    });
  }
}
collect(cgOnscreen, byPid, true);
collect(cgAll, byPidAll, false);
var out = [];
var seenPid = {};
for (var k = 0; k < regularApps.length; k++) {
  var a = regularApps[k];
  var rows = byPid[a.pid];
  var fromOtherSpace = false;
  if (!rows || !rows.length) {
    rows = byPidAll[a.pid];
    fromOtherSpace = Boolean(rows && rows.length);
  }
  if (rows && rows.length) {
    // Largest real content window first so main browser/editor windows beat toolbar strips.
    rows.sort(function(p, q) { return q.area - p.area; });
    var lim = Math.min(rows.length, 8);
    seenPid[a.pid] = lim;
    for (var idx = 0; idx < lim; idx++) {
      var cw = rows[idx];
      out.push({
    hwnd: cw.id,
    window_id: cw.id,
    legacy_hwnd: a.pid * 1000 + idx + 1,
    ax_title: cw.name,
    pid: a.pid,
    process: a.name,
    title: cw.name || a.name,
    x: cw.x,
    y: cw.y,
    width: cw.w,
    height: cw.h,
    active: a.active && idx === 0 && !fromOtherSpace,
    minimized: a.hidden,
    maximized: false,
    other_space: fromOtherSpace
      });
    }
  } else {
    out.push({
      hwnd: a.pid * 1000,
      window_id: null,
      legacy_hwnd: a.pid * 1000,
      ax_title: '',
      pid: a.pid,
      process: a.name,
      title: a.name,
      x: 0,
      y: 0,
      width: 0,
      height: 0,
      active: a.active,
      minimized: a.hidden,
      maximized: false,
      other_space: false
    });
  }
}
JSON.stringify(out);
"""
    rc, out, _ = _run_cmd(["/usr/bin/osascript", "-l", "JavaScript", "-e", jxa], timeout=4.0)
    wins = []
    if rc == 0 and out.strip():
        try:
            parsed = json.loads(out.strip())
            if isinstance(parsed, list):
                wins = parsed
        except json.JSONDecodeError:
            wins = []
    return wins


def _find_desktop_window(windows: list[dict[str, Any]], hwnd: int) -> dict[str, Any] | None:
    selected = next((window for window in windows if window["hwnd"] == hwnd), None)
    if selected is not None:
        return selected
    return next((window for window in windows if window.get("legacy_hwnd") == hwnd), None)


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
    """Control a macOS desktop app or window by handle or query."""
    _require_macos()
    act = (action or "focus").strip().lower()
    wins = list_windows()
    target = None
    if hwnd is not None:
        target = _find_desktop_window(wins, hwnd)
    if target is None and query:
        ql = query.strip().lower()
        target = next(
            (w for w in wins if ql in str(w.get("title", "")).lower() or ql in str(w.get("process", "")).lower()),
            None,
        )
    if target is None:
        return {"ok": False, "error": "未找到匹配的 macOS 窗口或应用。"}

    if act not in {"focus", "minimize", "maximize", "restore", "close", "move"}:
        return {"ok": False, "error": f"不支持的窗口操作：{act}"}
    if act == "close" and (str(target["process"]).lower() in {"finder", "ccode"} or target["pid"] == os.getpid()):
        return {"ok": False, "error": f"已保护系统/自身应用：{target['process']}"}

    payload = json.dumps({"action": act, "window": target, "move": [x, y, width, height]})
    rc, _, err = _run_cmd(["/usr/bin/osascript", "-l", "JavaScript", "-e", _WINDOW_ACTION_JXA, "--", payload], timeout=5.0)
    global _WINDOWS_CACHE
    with _WINDOWS_LOCK:
        _WINDOWS_CACHE = None
    if rc != 0:
        return {"ok": False, "error": err.strip() or "窗口操作失败，请检查 macOS 辅助功能权限。"}
    return {"ok": True, "action": act, "window": target}


_WINDOW_ACTION_JXA = r"""
ObjC.import('AppKit');

function visibleScreenFrame(window) {
  var screens = $.NSScreen.screens;
  if (screens.count == 0) throw new Error('未找到可用显示器。');
  var screen = screens.objectAtIndex(0);
  var primaryTop = screen.frame.origin.y + screen.frame.size.height;
  var centerX = window.x + window.width / 2;
  var centerY = primaryTop - (window.y + window.height / 2);
  for (var i = 0; i < screens.count; i++) {
    var candidate = screens.objectAtIndex(i);
    var frame = candidate.frame;
    if (centerX >= frame.origin.x && centerX < frame.origin.x + frame.size.width &&
        centerY >= frame.origin.y && centerY < frame.origin.y + frame.size.height) {
      screen = candidate;
      break;
    }
  }
  var visible = screen.visibleFrame;
  return [visible.origin.x, primaryTop - visible.origin.y - visible.size.height,
          visible.size.width, visible.size.height];
}

function run(argv) {
  var request = JSON.parse(argv[0]);
  var target = request.window;
  var action = request.action;
  var app = $.NSRunningApplication.runningApplicationWithProcessIdentifier(target.pid);
  if (!app || app.isNil()) throw new Error('窗口所属应用已退出。');
  if (action === 'focus' || action === 'restore') {
    app.unhide;
    var activated = Boolean(app.activateWithOptions(3)); // ActivateAllWindows | ActivateIgnoringOtherApps
    try {
      var se = Application('System Events');
      var process = se.applicationProcesses.whose({ unixId: target.pid })[0];
      var title = target.ax_title || '';
      var matches = process.windows().filter(function (item) {
        try {
          if (title && item.name() !== title) return false;
          var p = item.position(), s = item.size();
          var exact = Math.abs(p[0] - target.x) <= 2 && Math.abs(p[1] - target.y) <= 2 &&
                      Math.abs(s[0] - target.width) <= 2 && Math.abs(s[1] - target.height) <= 2;
          var contains = target.width >= 150 && target.height >= 120 &&
                         target.x >= p[0] - 2 && target.y >= p[1] - 2 &&
                         (target.x + target.width) <= (p[0] + s[0] + 2) &&
                         (target.y + target.height) <= (p[1] + s[1] + 2);
          return exact || contains;
        } catch (_) { return false; }
      });
      if (matches.length >= 1) {
        var win = matches[0];
        var minAttr = win.attributes.byName('AXMinimized');
        if (minAttr.exists() && minAttr.value()) minAttr.value = false;
        process.frontmost = true;
        win.actions.byName('AXRaise').perform();
      }
    } catch (_) {
      // System Events assistive access may be unavailable; NSRunningApplication activation still focuses the app.
    }
    if (!activated && !app.active) throw new Error('无法聚焦应用。');
    return;
  }
  if (!target.width || !target.height) {
    throw new Error('未找到可操作的独立窗口。');
  }

  var se = Application('System Events');
  var process = se.applicationProcesses.whose({ unixId: target.pid })[0];
  var title = target.ax_title || '';
  var matches = process.windows().filter(function (item) {
    try {
      if (title && item.name() !== title) return false;
      var p = item.position(), s = item.size();
      return Math.abs(p[0] - target.x) <= 1 && Math.abs(p[1] - target.y) <= 1 &&
             Math.abs(s[0] - target.width) <= 1 && Math.abs(s[1] - target.height) <= 1;
    } catch (_) { return false; }
  });
  if (matches.length !== 1) throw new Error('无法唯一定位所选窗口，请刷新列表。');
  var window = matches[0];
  var minimized = window.attributes.byName('AXMinimized');
  if (action === 'minimize') {
    minimized.value = true;
  } else if (action === 'close') {
    se.click(window.buttons.whose({ subrole: 'AXCloseButton' })[0]);
  } else {
    if (minimized.exists() && minimized.value()) minimized.value = false;
    var frame = action === 'maximize' ? visibleScreenFrame(target) : request.move;
    var original = [target.x, target.y, target.width, target.height];
    frame = frame.map(function (component, index) {
      return component == null ? original[index] : component;
    });
    window.size = [Math.max(frame[2], 160), Math.max(frame[3], 120)];
    window.position = [frame[0], frame[1]];
  }
}
"""


# ---- Processes (Native Darwin libproc via ctypes, zero-subprocess) ----

class _ProcTaskInfo(ctypes.Structure):
    _fields_ = [
        ("pti_virtual_size", ctypes.c_uint64),
        ("pti_resident_size", ctypes.c_uint64),
        ("pti_total_user", ctypes.c_uint64),
        ("pti_total_system", ctypes.c_uint64),
        ("pti_threads_user", ctypes.c_uint64),
        ("pti_threads_system", ctypes.c_uint64),
        ("pti_policy", ctypes.c_int32),
        ("pti_faults", ctypes.c_int32),
        ("pti_pageins", ctypes.c_int32),
        ("pti_cow_faults", ctypes.c_int32),
        ("pti_messages_sent", ctypes.c_int32),
        ("pti_messages_received", ctypes.c_int32),
        ("pti_syscalls_mach", ctypes.c_int32),
        ("pti_syscalls_unix", ctypes.c_int32),
        ("pti_csw", ctypes.c_int32),
        ("pti_threadnum", ctypes.c_int32),
        ("pti_numrunning", ctypes.c_int32),
        ("pti_priority", ctypes.c_int32),
    ]


class _MachTimebaseInfo(ctypes.Structure):
    _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]


_LIBC: ctypes.CDLL | None = None
_TIMEBASE_NS_FACTOR: float | None = None


def _get_libc() -> ctypes.CDLL | None:
    global _LIBC, _TIMEBASE_NS_FACTOR
    if _LIBC is None:
        try:
            lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
            lib.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.proc_listallpids.restype = ctypes.c_int
            lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
            lib.proc_pidinfo.restype = ctypes.c_int
            lib.proc_name.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
            lib.proc_name.restype = ctypes.c_int
            lib.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
            lib.proc_pidpath.restype = ctypes.c_int
            tb = _MachTimebaseInfo(1, 1)
            if lib.mach_timebase_info(ctypes.byref(tb)) == 0 and tb.denom:
                _TIMEBASE_NS_FACTOR = (tb.numer / tb.denom) / 1e9
            else:
                _TIMEBASE_NS_FACTOR = 1e-9
            _LIBC = lib
        except Exception:
            return None
    return _LIBC


def _libproc_name_and_path(pid: int) -> tuple[str, str]:
    lib = _get_libc()
    if lib is None:
        return "", ""
    pbuf = ctypes.create_string_buffer(4096)
    path = ""
    if lib.proc_pidpath(pid, pbuf, 4096) > 0:
        path = pbuf.value.decode("utf-8", errors="replace")
    nbuf = ctypes.create_string_buffer(256)
    name = ""
    if lib.proc_name(pid, nbuf, 256) > 0:
        name = nbuf.value.decode("utf-8", errors="replace")
    if not name and path:
        name = Path(path).name
    return name, path


def _parse_ps_cputime(raw: str) -> float:
    s = raw.strip()
    days = 0
    if "-" in s:
        dpart, s = s.split("-", 1)
        if dpart.isdigit():
            days = int(dpart)
    parts = s.split(":")
    try:
        if len(parts) == 2:
            return round(days * 86400 + int(parts[0]) * 60 + float(parts[1]), 1)
        if len(parts) == 3:
            return round(days * 86400 + int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2]), 1)
    except ValueError:
        pass
    return 0.0


def list_processes(query: str = "", limit: int = 30) -> list[dict[str, Any]]:
    """List running macOS processes sorted by RSS memory descending (via native libproc)."""
    _require_macos()
    q = (query or "").strip().lower()
    procs: list[dict[str, Any]] = []

    lib = _get_libc()
    if lib is not None:
        nbytes = lib.proc_listallpids(None, 0)
        if nbytes > 0:
            cap = (nbytes // 4) + 64
            pid_buf = (ctypes.c_int * cap)()
            count = lib.proc_listallpids(pid_buf, ctypes.sizeof(pid_buf))
            ti = _ProcTaskInfo()
            ti_size = ctypes.sizeof(ti)
            factor = _TIMEBASE_NS_FACTOR or 1e-9
            PROC_PIDTASKINFO = 4
            for i in range(max(0, count)):
                pid = int(pid_buf[i])
                if pid <= 0:
                    continue
                name, path = _libproc_name_and_path(pid)
                if not name:
                    continue
                if q and q not in name.lower() and q not in str(pid) and q not in path.lower():
                    continue
                mem_mb = 0.0
                cpu_s = 0.0
                if lib.proc_pidinfo(pid, PROC_PIDTASKINFO, 0, ctypes.byref(ti), ti_size) == ti_size:
                    mem_mb = round(ti.pti_resident_size / (1024.0 * 1024.0), 1)
                    cpu_s = round((ti.pti_total_user + ti.pti_total_system) * factor, 1)
                procs.append({
                    "pid": pid,
                    "name": name,
                    "memory_mb": mem_mb,
                    "cpu_s": cpu_s,
                    "title": "",
                })

    if not procs:
        rc, out, _ = _run_cmd(["/bin/ps", "-axo", "pid=,rss=,time=,comm="], timeout=4.0)
        if rc == 0 and out:
            for line in out.splitlines():
                parts = line.strip().split(None, 3)
                if len(parts) < 4:
                    continue
                try:
                    pid = int(parts[0])
                    rss_kb = int(parts[1])
                except ValueError:
                    continue
                cpu_s = _parse_ps_cputime(parts[2])
                comm = parts[3].strip()
                name = Path(comm).name or comm
                if q and q not in name.lower() and q not in str(pid) and q not in comm.lower():
                    continue
                procs.append({
                    "pid": pid,
                    "name": name,
                    "memory_mb": round(rss_kb / 1024.0, 1),
                    "cpu_s": cpu_s,
                    "title": "",
                })

    procs.sort(key=lambda p: p["memory_mb"], reverse=True)
    return procs[: max(1, min(int(limit), 100))]


def get_process_detail(pid: int) -> dict[str, Any]:
    _require_macos()
    pid = int(pid)
    if pid <= 0:
        return {"ok": False, "error": "无效 PID"}

    name = ""
    path = ""
    rss_mb = 0.0
    vsz_mb = 0.0
    cpu_s = 0.0
    handles = 0
    found = False

    lib = _get_libc()
    if lib is not None:
        name, path = _libproc_name_and_path(pid)
        ti = _ProcTaskInfo()
        ti_size = ctypes.sizeof(ti)
        if lib.proc_pidinfo(pid, 4, 0, ctypes.byref(ti), ti_size) == ti_size:
            found = True
            factor = _TIMEBASE_NS_FACTOR or 1e-9
            rss_mb = round(ti.pti_resident_size / (1024.0 * 1024.0), 1)
            vsz_mb = round(ti.pti_virtual_size / (1024.0 * 1024.0), 1)
            cpu_s = round((ti.pti_total_user + ti.pti_total_system) * factor, 1)
            handles = int(ti.pti_threadnum)
        elif name or path:
            found = True

    if not found:
        rc, out, _ = _run_cmd(["/bin/ps", "-p", str(pid), "-o", "pid=,rss=,vsz=,time=,comm="], timeout=4.0)
        if rc != 0 or not out.strip():
            return {"ok": False, "error": f"进程 PID {pid} 不存在或已退出"}
        parts = out.strip().splitlines()[0].strip().split(None, 4)
        if len(parts) < 5:
            return {"ok": False, "error": "无法解析进程详情"}
        rss_mb = round(int(parts[1]) / 1024.0, 1)
        vsz_mb = round(int(parts[2]) / 1024.0, 1)
        cpu_s = _parse_ps_cputime(parts[3])
        path = parts[4].strip()
        name = Path(path).name or path

    ports: list[dict[str, Any]] = []
    rc_l, lout, _ = _run_cmd(["/usr/sbin/lsof", "-nP", "-a", "-p", str(pid), "-iTCP", "-sTCP:LISTEN"], timeout=3.0)
    if rc_l == 0 and lout:
        for line in lout.splitlines()[1:]:
            cols = line.split()
            if len(cols) >= 9:
                ep = cols[-2] if cols[-1] == "(LISTEN)" else cols[-1]
                if ":" in ep:
                    addr, port_s = ep.rsplit(":", 1)
                    if port_s.isdigit():
                        ports.append({"addr": addr, "port": int(port_s)})

    return {
        "ok": True,
        "pid": pid,
        "name": name or f"pid-{pid}",
        "working_set_mb": rss_mb,
        "private_mb": vsz_mb,
        "handles": handles,
        "cpu_s": cpu_s,
        "path": path,
        "ports": ports[:12],
    }


def kill_process(*, pid: int | None = None, name: str = "") -> dict[str, Any]:
    _require_macos()
    target_pid: int | None = None
    target_name = (name or "").strip()

    if pid is not None:
        target_pid = int(pid)
        if target_pid <= 1 or target_pid == os.getpid():
            return {"ok": False, "error": f"拒绝终止受保护进程 PID {target_pid}"}
        proc_name, _ = _libproc_name_and_path(target_pid)
        if proc_name and proc_name.lower() in _PROTECTED_PROCESSES:
            return {"ok": False, "error": f"拒绝终止系统关键进程：{proc_name}"}
    elif target_name:
        if target_name.lower() in _PROTECTED_PROCESSES:
            return {"ok": False, "error": f"拒绝终止系统关键进程：{target_name}"}
        matches = list_processes(target_name, limit=5)
        exact = next((p for p in matches if p["name"].lower() == target_name.lower()), None)
        chosen = exact or (matches[0] if matches else None)
        if not chosen:
            return {"ok": False, "error": f"未找到匹配进程：{target_name}"}
        target_pid = int(chosen["pid"])
        if target_pid <= 1 or target_pid == os.getpid() or chosen["name"].lower() in _PROTECTED_PROCESSES:
            return {"ok": False, "error": f"拒绝终止受保护进程：{chosen['name']}"}
    else:
        return {"ok": False, "error": "请提供 pid 或进程名"}

    try:
        os.kill(target_pid, signal.SIGTERM)
        return {"ok": True, "pid": target_pid, "output": f"已向进程 PID {target_pid} 发送终止信号 (SIGTERM)"}
    except ProcessLookupError:
        return {"ok": False, "error": f"进程 PID {target_pid} 不存在"}
    except PermissionError:
        return {"ok": False, "error": f"无权限终止进程 PID {target_pid}"}
    except OSError as exc:
        return {"ok": False, "error": str(exc)}


# ---- Clipboard, Open, Terminal, Notification, Screenshot, Network/Services ----

def clipboard_get() -> str:
    _require_macos()
    rc, out, err = _run_cmd(["/usr/bin/pbpaste"], timeout=3.0)
    if rc != 0:
        raise RuntimeError(err.strip() or "读取 macOS 剪贴板失败")
    return out


def clipboard_set(text: str) -> None:
    _require_macos()
    rc, _, err = _run_cmd(["/usr/bin/pbcopy"], timeout=3.0, stdin_text=text)
    if rc != 0:
        raise RuntimeError(err.strip() or "写入 macOS 剪贴板失败")


def open_target(target: str, reveal: bool = False) -> dict[str, Any]:
    _require_macos()
    raw = (target or "").strip()
    if not raw:
        return {"ok": False, "error": "目标路径不能为空"}

    low = raw.lower()
    if not reveal and low in _APP_ALIASES:
        kind, val = _APP_ALIASES[low]
        cmd = ["/usr/bin/open", "-a", val] if kind == "app" else ["/usr/bin/open", val]
        rc, _, err = _run_cmd(cmd, timeout=5.0)
        if rc != 0:
            return {"ok": False, "error": err.strip() or f"无法打开 {val}"}
        return {"ok": True, "target": val, "mode": kind}

    if raw.startswith(("http://", "https://", "x-apple.systempreferences:")):
        rc, _, err = _run_cmd(["/usr/bin/open", raw], timeout=5.0)
        if rc != 0:
            return {"ok": False, "error": err.strip() or "打开 URL 失败"}
        return {"ok": True, "target": raw, "mode": "url"}

    p = Path(os.path.expanduser(raw)).resolve()
    if not p.exists():
        return {"ok": False, "error": f"找不到路径：{p}"}
    cmd = ["/usr/bin/open", "-R", str(p)] if reveal else ["/usr/bin/open", str(p)]
    rc, _, err = _run_cmd(cmd, timeout=5.0)
    if rc != 0:
        return {"ok": False, "error": err.strip() or "Finder 打开失败"}
    return {"ok": True, "target": str(p), "mode": "reveal" if reveal else "open"}


def launch_external_terminal(cwd: str | Path | None = None, shell: str | None = None) -> dict[str, Any]:
    _require_macos()
    work_dir = Path(cwd) if cwd else Path.home()
    if not work_dir.is_dir():
        work_dir = Path.home()
    # Prefer iTerm if explicitly requested and installed, else macOS Terminal.app
    app_name = "iTerm" if (shell or "").lower() == "iterm" and Path("/Applications/iTerm.app").exists() else "Terminal"
    rc, _, err = _run_cmd(["/usr/bin/open", "-a", app_name, str(work_dir)], timeout=5.0)
    if rc != 0:
        return {"ok": False, "error": err.strip() or f"启动 {app_name} 失败"}
    return {"ok": True, "launcher": f"macOS {app_name}", "cwd": str(work_dir)}


def send_notification(title: str, message: str) -> dict[str, Any]:
    _require_macos()
    t = (title or "ccode").replace("\\", "\\\\").replace('"', '\\"')
    m = (message or "任务已完成").replace("\\", "\\\\").replace('"', '\\"')
    rc, _, err = _run_cmd(
        ["/usr/bin/osascript", "-e", f'display notification "{m}" with title "{t}"'],
        timeout=4.0,
    )
    if rc != 0:
        return {"ok": False, "error": err.strip() or "发送通知失败"}
    return {"ok": True, "title": title or "ccode", "message": message or "任务已完成"}


def list_network_and_services(query: str = "") -> dict[str, Any]:
    _require_macos()
    q = (query or "").strip().lower()
    now = time.monotonic()
    cached = _NET_SVC_CACHE.get(q)
    if cached and (now - cached[0]) < 2.0:
        return cached[1]

    ports: list[dict[str, Any]] = []
    seen_ports: set[tuple[str, int, int]] = set()
    rc_p, out_p, _ = _run_cmd(["/usr/sbin/lsof", "-nP", "-iTCP", "-sTCP:LISTEN"], timeout=4.0)
    if rc_p == 0 and out_p:
        for line in out_p.splitlines()[1:]:
            cols = line.split()
            if len(cols) < 9:
                continue
            proc_name = cols[0]
            try:
                pid = int(cols[1])
            except ValueError:
                continue
            ep = cols[-2] if cols[-1] == "(LISTEN)" else cols[-1]
            if ":" not in ep:
                continue
            addr, port_s = ep.rsplit(":", 1)
            if not port_s.isdigit():
                continue
            port = int(port_s)
            key = (addr, port, pid)
            if key in seen_ports:
                continue
            seen_ports.add(key)
            if q and q not in str(port) and q not in proc_name.lower() and q not in addr.lower():
                continue
            ports.append({"addr": addr, "port": port, "pid": pid, "process": proc_name})
    ports.sort(key=lambda x: x["port"])

    services: list[dict[str, Any]] = []
    rc_s, out_s, _ = _run_cmd(["/bin/launchctl", "list"], timeout=4.0)
    if rc_s == 0 and out_s:
        for line in out_s.splitlines()[1:]:
            parts = line.split("\t")
            if len(parts) < 3:
                parts = line.split(None, 2)
            if len(parts) < 3:
                continue
            pid_s, _status_code, label = parts[0].strip(), parts[1].strip(), parts[2].strip()
            status = "Running" if pid_s.isdigit() else "Stopped"
            if q and q not in label.lower():
                continue
            services.append({
                "name": label,
                "display": label.split(".")[-1] if "." in label else label,
                "status": status,
            })
    services.sort(key=lambda s: (s["status"] != "Running", s["name"].lower()))

    res = {"ok": True, "ports": ports[:40], "services": services[:40]}
    _NET_SVC_CACHE[q] = (now, res)
    return res


def _read_png_dimensions(path: Path) -> tuple[int, int]:
    try:
        with path.open("rb") as fh:
            hdr = fh.read(24)
        if len(hdr) == 24 and hdr[:8] == b"\x89PNG\r\n\x1a\n" and hdr[12:16] == b"IHDR":
            w, h = struct.unpack(">II", hdr[16:24])
            return int(w), int(h)
    except OSError:
        pass
    return 0, 0


def capture_screenshot(dest_dir: Path, hwnd: int | None = None) -> dict[str, Any]:
    _require_macos()
    command = ["/usr/sbin/screencapture", "-x", "-t", "png"]
    if hwnd is not None:
        window = _find_desktop_window(list_windows(), hwnd)
        if not window:
            try:
                window = _find_desktop_window(list_windows(force_refresh=True), hwnd)
            except TypeError:
                window = None
        window_id = window.get("window_id") if window else None
        if not window_id:
            return {"ok": False, "error": "所选窗口不可截取，请确认窗口可见后刷新列表。"}
        command.extend(["-o", "-l", str(window_id)])
    else:
        command.append("-m")
    dest_dir.mkdir(parents=True, exist_ok=True)
    filename = f"macos_screen_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.png"
    out_path = dest_dir / filename
    rc, _, err = _run_cmd([*command, str(out_path)], timeout=10.0)
    if rc != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
        try:
            out_path.unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": False, "error": err.strip() or "截屏失败，请检查系统的「屏幕录制」权限。"}
    width, height = _read_png_dimensions(out_path)
    return {
        "ok": True,
        "filename": filename,
        "path": str(out_path),
        "size": out_path.stat().st_size,
        "width": width,
        "height": height,
    }


class MacOSToolsMixin:
    """Agent tool adapters for controlling the local macOS machine."""

    def _mac_system_info(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        try:
            info = get_system_overview()
            return ToolResult(ok=True, output=format_system_overview(info), metadata=info)
        except Exception as exc:
            return ToolResult(ok=False, output=f"获取 macOS 系统信息失败：{exc}")

    def _mac_window_list(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        try:
            wins = list_windows(action.query or "")
            if not wins:
                return ToolResult(ok=True, output="未找到匹配的可见窗口。", metadata={"windows": []})
            lines = [f"共 {len(wins)} 个可见窗口/应用："]
            for w in wins[:40]:
                flags = []
                if w.get("active"):
                    flags.append("当前焦点")
                if w.get("minimized"):
                    flags.append("已隐藏")
                state = f" [{','.join(flags)}]" if flags else ""
                lines.append(
                    f"- hwnd={w['hwnd']} pid={w['pid']} ({w['process']}) "
                    f"{w['width']}x{w['height']}@({w['x']},{w['y']}){state} | {w['title']}"
                )
            return ToolResult(ok=True, output="\n".join(lines), metadata={"windows": wins[:40]})
        except Exception as exc:
            return ToolResult(ok=False, output=f"枚举窗口失败：{exc}")

    def _mac_window_control(self, action: Any) -> Any:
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
                output=f"已对窗口「{w['title']}」(pid={w['pid']}, {w['process']}) 执行操作：{res['action']}",
                metadata=res,
            )
        except Exception as exc:
            return ToolResult(ok=False, output=f"窗口控制失败：{exc}")

    def _mac_process_list(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        try:
            procs = list_processes(action.query or "", limit=35)
            if not procs:
                return ToolResult(ok=True, output="未找到匹配的进程。", metadata={"processes": []})
            lines = [f"进程列表（按内存占用降序，共 {len(procs)} 项）："]
            for p in procs:
                lines.append(f"- PID {p['pid']:<6} {p['name']:<24} {p['memory_mb']:>7.1f} MB  CPU {p['cpu_s']}s")
            return ToolResult(ok=True, output="\n".join(lines), metadata={"processes": procs})
        except Exception as exc:
            return ToolResult(ok=False, output=f"获取进程列表失败：{exc}")

    def _mac_process_kill(self, action: Any) -> Any:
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

    def _mac_open(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        if self.terminal.policy == "off":
            return ToolResult(ok=False, output="终端与主机操控权限已禁用（policy: off）。")
        target = action.path or action.query or action.command or action.message or ""
        try:
            res = open_target(target, reveal=bool(action.reveal))
            if not res.get("ok"):
                return ToolResult(ok=False, output=str(res.get("error", "打开失败")), metadata=res)
            return ToolResult(ok=True, output=f"已打开：{res['target']}（模式：{res['mode']}）", metadata=res)
        except Exception as exc:
            return ToolResult(ok=False, output=f"打开目标失败：{exc}")

    def _mac_clipboard(self, action: Any) -> Any:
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

    def _mac_screenshot(self, action: Any) -> Any:
        from ccode.configuration import data_dir
        from ccode.tools import ToolResult
        try:
            dest = data_dir(".") / "cyberfox_uploads"
            res = capture_screenshot(dest, hwnd=action.hwnd)
            if not res.get("ok"):
                return ToolResult(ok=False, output=str(res.get("error", "截屏失败")), metadata=res)
            return ToolResult(
                ok=True,
                output=f"已截取 macOS 屏幕：{res['filename']}（{res['width']}×{res['height']}，{res['size']} 字节）\n路径：{res['path']}",
                metadata=res,
            )
        except Exception as exc:
            return ToolResult(ok=False, output=f"截屏失败：{exc}")

    def _mac_notify(self, action: Any) -> Any:
        from ccode.tools import ToolResult
        try:
            res = send_notification(action.title or "ccode", action.message or action.content or "任务已完成")
            if not res.get("ok"):
                return ToolResult(ok=False, output=str(res.get("error", "发送通知失败")), metadata=res)
            return ToolResult(ok=True, output=f"已发送 macOS 桌面通知：{res['title']} — {res['message']}", metadata=res)
        except Exception as exc:
            return ToolResult(ok=False, output=f"发送通知失败：{exc}")

    def _mac_network_services(self, action: Any) -> Any:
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
            lines.append(f"macOS 服务（{len(svcs)} 项）：")
            for s in svcs[:25]:
                lines.append(f"- [{s.get('status')}] {s.get('name')}")
            return ToolResult(ok=True, output="\n".join(lines), metadata=res)
        except Exception as exc:
            return ToolResult(ok=False, output=f"查询网络与服务失败：{exc}")


# ---- macOS TCC Permissions Status & System Settings Deep Links ----

_PRIVACY_PANES: dict[str, str] = {
    "accessibility": "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility",
    "screen_recording": "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture",
    "files": "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders",
    "full_disk": "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles",
}

_TCC_AS_LIB: ctypes.CDLL | None = None
_TCC_CG_LIB: ctypes.CDLL | None = None
_SIGNING_STATUS_CACHE: dict[str, Any] | None = None


def _read_bundle_signing_status() -> dict[str, Any]:
    """Inspect whether the running macOS app bundle uses a stable certificate or ad-hoc signature (cached once)."""
    global _SIGNING_STATUS_CACHE
    if _SIGNING_STATUS_CACHE is not None:
        return dict(_SIGNING_STATUS_CACHE)
    info: dict[str, Any] = {"bundled": False, "adhoc": False, "authority": ""}
    if not IS_MACOS:
        _SIGNING_STATUS_CACHE = info
        return dict(info)
    # Locate enclosing .app bundle if running inside ccode.app
    probe = Path(__file__).resolve()
    app_bundle = next((p for p in probe.parents if p.suffix == ".app"), None)
    if app_bundle is not None:
        info["bundled"] = True
        rc, _, err = _run_cmd(["/usr/bin/codesign", "-dv", "--verbose=2", str(app_bundle)], timeout=3.0)
        if rc == 0 and err:
            if "Signature=adhoc" in err:
                info["adhoc"] = True
            for line in err.splitlines():
                if line.startswith("Authority="):
                    info["authority"] = line.split("=", 1)[1].strip()
                    break
    _SIGNING_STATUS_CACHE = info
    return dict(info)


def get_permissions_status() -> dict[str, Any]:
    """Check macOS Accessibility & Screen Recording TCC trust in-process (<0.2ms, zero popups)."""
    global _TCC_AS_LIB, _TCC_CG_LIB
    if not IS_MACOS:
        return {"supported": False, "items": []}
    probe_errors: list[str] = []
    try:
        if _TCC_AS_LIB is None:
            _TCC_AS_LIB = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            _TCC_AS_LIB.AXIsProcessTrusted.restype = ctypes.c_bool
        ax_trusted = bool(_TCC_AS_LIB.AXIsProcessTrusted())
    except Exception:
        probe_errors.append("accessibility")
        ax_trusted = False
    try:
        if _TCC_CG_LIB is None:
            _TCC_CG_LIB = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            _TCC_CG_LIB.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        screen_trusted = bool(_TCC_CG_LIB.CGPreflightScreenCaptureAccess())
    except Exception:
        probe_errors.append("screen_recording")
        screen_trusted = False
    items = [
        {
            "id": "accessibility",
            "title": "辅助功能",
            "title_en": "Accessibility",
            "desc": "用于聚焦、最小化、最大化与关闭桌面窗口",
            "desc_en": "Required to focus, resize, minimize or close desktop windows",
            "granted": ax_trusted,
            "pane": "accessibility",
        },
        {
            "id": "screen_recording",
            "title": "屏幕录制",
            "title_en": "Screen Recording",
            "desc": "用于截取窗口画面及读取其他应用的窗口标题",
            "desc_en": "Required to capture app windows and read window titles",
            "granted": screen_trusted,
            "pane": "screen_recording",
        },
    ]
    return {
        "supported": True,
        "all_granted": ax_trusted and screen_trusted,
        "probe_errors": probe_errors,
        "items": items,
        "signing": _read_bundle_signing_status(),
    }


def open_privacy_settings(pane: str = "accessibility") -> dict[str, Any]:
    """Open the requested macOS Privacy & Security System Settings pane (strict whitelist)."""
    _require_macos()
    key = (pane or "accessibility").strip().lower()
    url = _PRIVACY_PANES.get(key)
    if not url:
        return {"ok": False, "error": f"不支持的权限设置页：{pane}"}
    rc, _, err = _run_cmd(["/usr/bin/open", url], timeout=4.0)
    if rc != 0:
        return {"ok": False, "error": err.strip() or "无法打开 macOS 系统设置。"}
    return {"ok": True, "pane": key, "url": url}
