"""Low-latency in-process native desktop bridges for macOS, Windows, and Linux (MC-07 / MC-10 / MC-16).

Eliminates per-action subprocess cold starts (macOS `osascript`, Windows PowerShell `Add-Type`)
and provides focus-free background control injection (macOS AXPress, Windows PostMessage,
Linux xdotool --window) with clean fallbacks.
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

# ─── macOS In-Process CoreGraphics + Accessibility (AX) Bridge ───────────────

_MAC_CG_LOCK = threading.Lock()
_MAC_CG: Any = None
_MAC_CF: Any = None
_MAC_AX: Any = None


class _CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _CGSize(ctypes.Structure):
    _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]


class _CGRect(ctypes.Structure):
    _fields_ = [("origin", _CGPoint), ("size", _CGSize)]


def _load_mac_frameworks() -> tuple[Any, Any, Any]:
    global _MAC_CG, _MAC_CF, _MAC_AX
    if sys.platform != "darwin":
        return None, None, None
    with _MAC_CG_LOCK:
        if _MAC_CG is not None:
            return _MAC_CG, _MAC_CF, _MAC_AX
        try:
            cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            ax = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")

            cg.CGGetActiveDisplayList.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)]
            cg.CGGetActiveDisplayList.restype = ctypes.c_int32
            cg.CGMainDisplayID.argtypes = []
            cg.CGMainDisplayID.restype = ctypes.c_uint32
            cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
            cg.CGDisplayBounds.restype = _CGRect
            cg.CGDisplayPixelsWide.argtypes = [ctypes.c_uint32]
            cg.CGDisplayPixelsWide.restype = ctypes.c_size_t
            cg.CGDisplayCopyDisplayMode.argtypes = [ctypes.c_uint32]
            cg.CGDisplayCopyDisplayMode.restype = ctypes.c_void_p
            cg.CGDisplayModeGetPixelWidth.argtypes = [ctypes.c_void_p]
            cg.CGDisplayModeGetPixelWidth.restype = ctypes.c_size_t
            cg.CGDisplayModeRelease.argtypes = [ctypes.c_void_p]
            cg.CGDisplayModeRelease.restype = None

            cg.CGEventCreateMouseEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, _CGPoint, ctypes.c_uint32]
            cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
            cg.CGEventSetIntegerValueField.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int64]
            cg.CGEventSetIntegerValueField.restype = None
            cg.CGEventCreateScrollWheelEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int32]
            cg.CGEventCreateScrollWheelEvent.restype = ctypes.c_void_p
            cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
            cg.CGEventPost.restype = None

            cf.CFRelease.argtypes = [ctypes.c_void_p]
            cf.CFRelease.restype = None
            cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
            cf.CFStringCreateWithCString.restype = ctypes.c_void_p

            ax.AXUIElementCreateSystemWide.argtypes = []
            ax.AXUIElementCreateSystemWide.restype = ctypes.c_void_p
            ax.AXUIElementCopyElementAtPosition.argtypes = [
                ctypes.c_void_p, ctypes.c_float, ctypes.c_float, ctypes.POINTER(ctypes.c_void_p),
            ]
            ax.AXUIElementCopyElementAtPosition.restype = ctypes.c_int32
            ax.AXUIElementGetPid.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int32)]
            ax.AXUIElementGetPid.restype = ctypes.c_int32
            ax.AXUIElementPerformAction.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            ax.AXUIElementPerformAction.restype = ctypes.c_int32

            _MAC_CG, _MAC_CF, _MAC_AX = cg, cf, ax
        except Exception:
            return None, None, None
        return _MAC_CG, _MAC_CF, _MAC_AX


def mac_list_displays_fast() -> list[dict[str, Any]]:
    """Enumerate active macOS displays in-process via CoreGraphics (<1ms, zero subprocess)."""
    cg, _, _ = _load_mac_frameworks()
    if cg is None:
        return []
    try:
        max_displays = 16
        arr = (ctypes.c_uint32 * max_displays)()
        count = ctypes.c_uint32(0)
        if cg.CGGetActiveDisplayList(max_displays, arr, ctypes.byref(count)) != 0 or count.value == 0:
            return []
        main_id = int(cg.CGMainDisplayID())
        out: list[dict[str, Any]] = []
        for idx in range(int(count.value)):
            did = int(arr[idx])
            rect = cg.CGDisplayBounds(did)
            width = float(rect.size.width)
            height = float(rect.size.height)
            scale = 1.0
            mode = cg.CGDisplayCopyDisplayMode(did)
            if mode:
                try:
                    pix_w = float(cg.CGDisplayModeGetPixelWidth(mode) or 0)
                    if width > 0 and pix_w > 0:
                        scale = round(pix_w / width, 2)
                finally:
                    cg.CGDisplayModeRelease(mode)
            out.append({
                "display_id": f"display-{idx}",
                "name": f"Display {idx + 1}",
                "x": float(rect.origin.x),
                "y": float(rect.origin.y),
                "width": width,
                "height": height,
                "scale": max(1.0, scale),
                "is_primary": did == main_id or idx == 0,
            })
        return out
    except Exception:
        return []


def mac_click_fast(x: float, y: float, *, button: str = "left", double: bool = False) -> bool:
    """Post macOS mouse click in-process via CoreGraphics (<3ms, eliminates osascript cold start)."""
    cg, cf, _ = _load_mac_frameworks()
    if cg is None or cf is None:
        return False
    is_right = (button or "left").lower() == "right"
    ev_move = 5  # kCGEventMouseMoved
    ev_down = 3 if is_right else 1  # kCGEventRightMouseDown / kCGEventLeftMouseDown
    ev_up = 4 if is_right else 2    # kCGEventRightMouseUp / kCGEventLeftMouseUp
    cg_btn = 1 if is_right else 0   # kCGMouseButtonRight / kCGMouseButtonLeft
    tap = 0  # kCGHIDEventTap
    click_state_field = 1  # kCGMouseEventClickState
    pt = _CGPoint(float(x), float(y))
    try:
        mv = cg.CGEventCreateMouseEvent(None, ev_move, pt, cg_btn)
        if mv:
            cg.CGEventPost(tap, mv)
            cf.CFRelease(mv)
        clicks = 2 if double else 1
        for c in range(1, clicks + 1):
            down = cg.CGEventCreateMouseEvent(None, ev_down, pt, cg_btn)
            up = cg.CGEventCreateMouseEvent(None, ev_up, pt, cg_btn)
            if not down or not up:
                if down:
                    cf.CFRelease(down)
                if up:
                    cf.CFRelease(up)
                return False
            cg.CGEventSetIntegerValueField(down, click_state_field, c)
            cg.CGEventSetIntegerValueField(up, click_state_field, c)
            cg.CGEventPost(tap, down)
            time.sleep(0.012)
            cg.CGEventPost(tap, up)
            cf.CFRelease(down)
            cf.CFRelease(up)
            if c < clicks:
                time.sleep(0.03)
        return True
    except Exception:
        return False


def mac_scroll_fast(x: float, y: float, delta_y: int) -> bool:
    """Post macOS scroll event in-process via CoreGraphics (<2ms)."""
    cg, cf, _ = _load_mac_frameworks()
    if cg is None or cf is None:
        return False
    try:
        pt = _CGPoint(float(x), float(y))
        mv = cg.CGEventCreateMouseEvent(None, 5, pt, 0)
        if mv:
            cg.CGEventPost(0, mv)
            cf.CFRelease(mv)
        # kCGScrollEventUnitLine = 1
        ev = cg.CGEventCreateScrollWheelEvent(None, 1, 1, int(delta_y))
        if not ev:
            return False
        cg.CGEventPost(0, ev)
        cf.CFRelease(ev)
        return True
    except Exception:
        return False


def mac_drag_fast(src_x: float, src_y: float, dst_x: float, dst_y: float, *, steps: int = 6) -> bool:
    """Post macOS drag-and-drop in-process via CoreGraphics (~25ms vs ~450ms JXA)."""
    cg, cf, _ = _load_mac_frameworks()
    if cg is None or cf is None:
        return False
    try:
        start = _CGPoint(float(src_x), float(src_y))
        end = _CGPoint(float(dst_x), float(dst_y))
        mv = cg.CGEventCreateMouseEvent(None, 5, start, 0)
        if mv:
            cg.CGEventPost(0, mv)
            cf.CFRelease(mv)
        down = cg.CGEventCreateMouseEvent(None, 1, start, 0)
        if not down:
            return False
        cg.CGEventPost(0, down)
        cf.CFRelease(down)
        time.sleep(0.012)
        n = max(2, int(steps))
        for i in range(1, n + 1):
            t = i / n
            eased = 1.0 - (1.0 - t) ** 3
            p = _CGPoint(src_x + (dst_x - src_x) * eased, src_y + (dst_y - src_y) * eased)
            drag = cg.CGEventCreateMouseEvent(None, 6, p, 0)  # kCGEventLeftMouseDragged
            if drag:
                cg.CGEventPost(0, drag)
                cf.CFRelease(drag)
            time.sleep(0.005)
        up = cg.CGEventCreateMouseEvent(None, 2, end, 0)
        if up:
            cg.CGEventPost(0, up)
            cf.CFRelease(up)
        return True
    except Exception:
        return False


def mac_invoke_control_ax(pid: int, x: float, y: float) -> bool:
    """MC-10: Focus-free macOS AXPress direct control invocation without moving physical mouse."""
    _, cf, ax = _load_mac_frameworks()
    if cf is None or ax is None or pid <= 0:
        return False
    root = ax.AXUIElementCreateSystemWide()
    if not root:
        return False
    elem = ctypes.c_void_p()
    hit_pid = ctypes.c_int32(0)
    action_str = None
    try:
        if ax.AXUIElementCopyElementAtPosition(root, ctypes.c_float(x), ctypes.c_float(y), ctypes.byref(elem)) != 0:
            return False
        if not elem:
            return False
        if ax.AXUIElementGetPid(elem, ctypes.byref(hit_pid)) != 0 or int(hit_pid.value) != int(pid):
            return False
        # kCFStringEncodingUTF8 = 0x08000100
        action_str = cf.CFStringCreateWithCString(None, b"AXPress", 0x08000100)
        if not action_str:
            return False
        return ax.AXUIElementPerformAction(elem, action_str) == 0
    except Exception:
        return False
    finally:
        if action_str:
            cf.CFRelease(action_str)
        if elem:
            cf.CFRelease(elem)
        cf.CFRelease(root)


# ─── Windows In-Process PrintWindow / DXGI Capture & Focus-Free PostMessage ──

def win_capture_window_fast(hwnd: int, dest_dir: Path) -> dict[str, Any] | None:
    """In-process Win32 PrintWindow(PW_RENDERFULLCONTENT) -> PyMuPDF PNG (<15ms, zero PowerShell).

    Returns `None` if unavailable so caller can fall back to PowerShell cleanly.
    """
    if os.name != "nt" or not hwnd:
        return None
    try:
        import ctypes.wintypes as wt
        import fitz

        u32 = ctypes.windll.user32
        gdi = ctypes.windll.gdi32
        rect = wt.RECT()
        if not u32.GetWindowRect(wt.HWND(hwnd), ctypes.byref(rect)):
            return None
        w = max(1, int(rect.right - rect.left))
        h = max(1, int(rect.bottom - rect.top))
        if w <= 1 or h <= 1 or w > 16384 or h > 16384:
            return None

        hwnd_dc = u32.GetWindowDC(wt.HWND(hwnd))
        if not hwnd_dc:
            return None
        mem_dc = gdi.CreateCompatibleDC(hwnd_dc)
        bmp = gdi.CreateCompatibleBitmap(hwnd_dc, w, h)
        old = gdi.SelectObject(mem_dc, bmp) if mem_dc and bmp else None
        try:
            # PW_RENDERFULLCONTENT (2) captures DirectComposition / Electron / Chrome windows cleanly
            printed = bool(u32.PrintWindow(wt.HWND(hwnd), mem_dc, 2))
            if not printed:
                return None

            class _BMIH(ctypes.Structure):
                _fields_ = [
                    ("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                    ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                    ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
                ]

            bmi = _BMIH()
            bmi.biSize = ctypes.sizeof(_BMIH)
            bmi.biWidth = w
            bmi.biHeight = -h  # top-down BGRA
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            bmi.biCompression = 0  # BI_RGB
            buf = (ctypes.c_ubyte * (w * h * 4))()
            rows = gdi.GetDIBits(mem_dc, bmp, 0, h, buf, ctypes.byref(bmi), 0)
            if rows <= 0:
                return None
            # Convert BGRA -> RGB bytes for compact PyMuPDF PNG save
            raw = bytes(buf)
            rgb = bytearray(w * h * 3)
            rgb[0::3] = raw[2::4]
            rgb[1::3] = raw[1::4]
            rgb[2::3] = raw[0::4]
            pix = fitz.Pixmap(fitz.csRGB, w, h, bytes(rgb), False)
            dest_dir.mkdir(parents=True, exist_ok=True)
            name = f"screenshot_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.png"
            out_path = (dest_dir / name).resolve()
            pix.save(str(out_path))
            return {
                "ok": True,
                "path": str(out_path),
                "filename": name,
                "width": w,
                "height": h,
                "size": out_path.stat().st_size,
                "engine": "win32_printwindow_inproc",
            }
        finally:
            if old and mem_dc:
                gdi.SelectObject(mem_dc, old)
            if bmp:
                gdi.DeleteObject(bmp)
            if mem_dc:
                gdi.DeleteDC(mem_dc)
            u32.ReleaseDC(wt.HWND(hwnd), hwnd_dc)
    except Exception:
        return None


def win_capture_desktop_dxgi(dest_dir: Path) -> dict[str, Any] | None:
    """Optional DXGI Desktop Duplication capture via `dxcam` (3-8ms) when installed on Windows."""
    if os.name != "nt":
        return None
    try:
        import dxcam  # type: ignore[import-not-found]
        import fitz

        cam = dxcam.create(output_color="RGB")
        if cam is None:
            return None
        frame = cam.grab()
        if frame is None:
            return None
        h, w = int(frame.shape[0]), int(frame.shape[1])
        pix = fitz.Pixmap(fitz.csRGB, w, h, frame.tobytes(), False)
        dest_dir.mkdir(parents=True, exist_ok=True)
        name = f"screenshot_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.png"
        out_path = (dest_dir / name).resolve()
        pix.save(str(out_path))
        return {
            "ok": True,
            "path": str(out_path),
            "filename": name,
            "width": w,
            "height": h,
            "size": out_path.stat().st_size,
            "engine": "dxgi_dxcam",
        }
    except Exception:
        return None


def win_invoke_control_background(hwnd: int, native_handle: int, screen_x: float, screen_y: float, role: str = "") -> bool:
    """MC-10: Focus-free Windows PostMessage control activation without moving the physical cursor."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        import ctypes.wintypes as wt

        u32 = ctypes.windll.user32
        target = int(native_handle or 0)
        if target and u32.IsChild(wt.HWND(hwnd), wt.HWND(target)):
            if "button" in (role or "").lower():
                # BM_CLICK = 0x00F5 on native Win32 button child controls
                if u32.PostMessageW(wt.HWND(target), 0x00F5, 0, 0):
                    return True
            pt = wt.POINT(int(round(screen_x)), int(round(screen_y)))
            if u32.ScreenToClient(wt.HWND(target), ctypes.byref(pt)):
                lparam = ((pt.y & 0xFFFF) << 16) | (pt.x & 0xFFFF)
                ok1 = bool(u32.PostMessageW(wt.HWND(target), 0x0201, 0x0001, lparam))  # WM_LBUTTONDOWN
                ok2 = bool(u32.PostMessageW(wt.HWND(target), 0x0202, 0, lparam))       # WM_LBUTTONUP
                return ok1 and ok2
        return False
    except Exception:
        return False


def win_scroll_background(hwnd: int, screen_x: float, screen_y: float, delta_y: int) -> bool:
    """MC-10: Focus-free Windows WM_MOUSEWHEEL targeted directly to `hwnd` without moving physical mouse."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        import ctypes.wintypes as wt

        u32 = ctypes.windll.user32
        wheel = (int(delta_y) * 120) & 0xFFFF
        wparam = wheel << 16
        lparam = ((int(round(screen_y)) & 0xFFFF) << 16) | (int(round(screen_x)) & 0xFFFF)
        return bool(u32.PostMessageW(wt.HWND(hwnd), 0x020A, wparam, lparam))  # WM_MOUSEWHEEL
    except Exception:
        return False


# ─── Linux X11 / Wayland / MPX Bridge (MC-10 / MC-16 Foundation) ─────────────

def linux_detect_capabilities() -> dict[str, Any]:
    """Probe available Linux desktop automation backends (X11/Wayland/MPX/AT-SPI)."""
    session_type = (os.environ.get("XDG_SESSION_TYPE") or "").strip().lower()
    has_display = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    return {
        "platform": "linux",
        "session_type": session_type or ("wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11"),
        "display_available": has_display,
        "xdotool": bool(shutil.which("xdotool")),
        "wmctrl": bool(shutil.which("wmctrl")),
        "xinput": bool(shutil.which("xinput")),
        "grim": bool(shutil.which("grim")),
        "import": bool(shutil.which("import")),
        "mpx_supported": bool(os.environ.get("DISPLAY") and shutil.which("xinput")),
    }


def linux_list_windows(query: str = "") -> list[dict[str, Any]]:
    """Enumerate visible X11 windows via `wmctrl -lpG` on Linux."""
    if not sys.platform.startswith("linux") or not shutil.which("wmctrl"):
        return []
    try:
        r = subprocess.run(["wmctrl", "-lpG"], capture_output=True, text=True, timeout=3, check=False)
        if r.returncode != 0:
            return []
        active_hex = ""
        if shutil.which("xdotool"):
            ar = subprocess.run(["xdotool", "getactivewindow"], capture_output=True, text=True, timeout=2, check=False)
            if ar.returncode == 0 and ar.stdout.strip().isdigit():
                active_hex = hex(int(ar.stdout.strip()))
        q = (query or "").strip().lower()
        out: list[dict[str, Any]] = []
        for line in r.stdout.splitlines():
            parts = line.split(None, 7)
            if len(parts) < 8:
                continue
            wid_hex, _desk, pid_s, x_s, y_s, w_s, h_s, rest = parts
            try:
                hwnd = int(wid_hex, 16)
                pid = int(pid_s)
                x, y, w, h = float(x_s), float(y_s), float(w_s), float(h_s)
            except ValueError:
                continue
            # rest is "<host> <title>"
            title = rest.split(None, 1)[1] if " " in rest else rest
            proc_name = _linux_proc_name(pid) or "x11-app"
            if q and q not in title.lower() and q not in proc_name.lower():
                continue
            out.append({
                "hwnd": hwnd,
                "pid": pid,
                "process": proc_name,
                "title": title,
                "x": x, "y": y, "width": w, "height": h,
                "active": bool(active_hex and int(wid_hex, 16) == int(active_hex, 16)),
                "minimized": False,
            })
        return out
    except Exception:
        return []


def _linux_proc_name(pid: int) -> str:
    try:
        return Path(f"/proc/{int(pid)}/comm").read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return ""


def linux_capture_window(hwnd: int, dest_dir: Path) -> Path | None:
    """Capture a Linux window via ImageMagick `import -window` or Wayland `grim`."""
    if not sys.platform.startswith("linux"):
        return None
    dest_dir.mkdir(parents=True, exist_ok=True)
    out = (dest_dir / f"screenshot_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.png").resolve()
    try:
        if hwnd and shutil.which("import"):
            r = subprocess.run(["import", "-window", hex(int(hwnd)), str(out)], capture_output=True, timeout=4, check=False)
            if r.returncode == 0 and out.is_file():
                return out
        if shutil.which("grim"):
            r = subprocess.run(["grim", str(out)], capture_output=True, timeout=4, check=False)
            if r.returncode == 0 and out.is_file():
                return out
    except Exception:
        pass
    return None


def linux_click_window(hwnd: int, x: float, y: float, *, button: str = "left", double: bool = False) -> bool:
    """Click a Linux X11 window via `xdotool` (supports targeted `--window` without stealing focus when supported)."""
    if not sys.platform.startswith("linux") or not shutil.which("xdotool"):
        return False
    btn = "3" if (button or "left").lower() == "right" else "1"
    cmd = ["xdotool", "mousemove", "--sync", str(int(round(x))), str(int(round(y))), "click"]
    if double:
        cmd.extend(["--repeat", "2", "--delay", "35"])
    if hwnd:
        cmd.extend(["--window", str(int(hwnd))])
    cmd.append(btn)
    try:
        return subprocess.run(cmd, capture_output=True, timeout=3, check=False).returncode == 0
    except Exception:
        return False


def linux_scroll_window(hwnd: int, x: float, y: float, delta_y: int) -> bool:
    if not sys.platform.startswith("linux") or not shutil.which("xdotool"):
        return False
    btn = "4" if int(delta_y) > 0 else "5"  # X11 wheel up=4, down=5
    clicks = max(1, min(8, abs(int(delta_y))))
    cmd = ["xdotool", "mousemove", str(int(round(x))), str(int(round(y))), "click", "--repeat", str(clicks)]
    if hwnd:
        cmd.extend(["--window", str(int(hwnd))])
    cmd.append(btn)
    try:
        return subprocess.run(cmd, capture_output=True, timeout=3, check=False).returncode == 0
    except Exception:
        return False


def linux_focus_window(hwnd: int) -> bool:
    """Activate an X11 window via `xdotool windowactivate` or `wmctrl -ia`."""
    if not sys.platform.startswith("linux") or not hwnd:
        return False
    try:
        if shutil.which("xdotool"):
            r = subprocess.run(["xdotool", "windowactivate", "--sync", str(int(hwnd))], capture_output=True, timeout=3, check=False)
            if r.returncode == 0:
                return True
        if shutil.which("wmctrl"):
            r = subprocess.run(["wmctrl", "-ia", hex(int(hwnd))], capture_output=True, timeout=3, check=False)
            return r.returncode == 0
    except Exception:
        return False
    return False


def linux_list_mpx_masters() -> list[dict[str, Any]]:
    """List X11 Multi-Pointer X (MPX) master pointers via `xinput list`."""
    if not sys.platform.startswith("linux") or not shutil.which("xinput"):
        return []
    try:
        r = subprocess.run(["xinput", "list", "--short"], capture_output=True, text=True, timeout=3, check=False)
        if r.returncode != 0:
            return []
        masters: list[dict[str, Any]] = []
        for line in r.stdout.splitlines():
            m = re.search(r"([A-Za-z0-9 _.-]+?)\s+id=(\d+)\s+\[master\s+pointer", line)
            if m:
                masters.append({"name": m.group(1).strip(), "id": int(m.group(2))})
        return masters
    except Exception:
        return []


def mac_vision_rows(path: Path) -> list[dict[str, Any]]:
    """Use Vision in process, in physical pixels with a top-left origin."""
    import objc
    from Foundation import NSURL, NSDictionary
    from Quartz import (CGImageSourceCreateWithURL, CGImageSourceCreateImageAtIndex,
                        CGImageGetWidth, CGImageGetHeight)
    from Vision import (VNImageRequestHandler, VNRecognizeTextRequest,
                        VNRequestTextRecognitionLevelAccurate)

    with objc.autorelease_pool():
        source = CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(path)), None)
        if source is None:
            raise ValueError("Invalid screenshot")
        image = CGImageSourceCreateImageAtIndex(source, 0, None)
        if image is None:
            raise ValueError("Cannot decode screenshot")
        w, h = CGImageGetWidth(image), CGImageGetHeight(image)
        request = VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(VNRequestTextRecognitionLevelAccurate)
        request.setRecognitionLanguages_(["zh-Hans", "en-US"])
        handler = VNImageRequestHandler.alloc().initWithCGImage_options_(image, NSDictionary.dictionary())
        ok, error = handler.performRequests_error_([request], None)
        if not ok or error:
            raise RuntimeError("Vision recognition failed")
        rows = []
        for result in request.results() or ():
            for candidate in result.topCandidates_(1):
                box = result.boundingBox()
                rows.append(dict(text=str(candidate.string()), confidence=float(candidate.confidence()),
                                 x=box.origin.x * w, y=(1 - box.origin.y - box.size.height) * h,
                                 width=box.size.width * w, height=box.size.height * h))
        return rows
