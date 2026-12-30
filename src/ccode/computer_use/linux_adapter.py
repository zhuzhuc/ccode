"""MC-16: Full Linux Native Desktop Adapter (X11 / Wayland / AT-SPI2 / X11 MPX Multi-Pointer).

Provides native Linux window enumeration, multi-monitor parsing, screenshot capture,
AT-SPI2 accessibility control inspection (with sensitive password detection),
focus-free targeted input, and X11 Multi-Pointer X (MPX) master pointer lifecycle management.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from . import native_bridge
from .adapter import (
    AppInfo,
    DisplayInfo,
    OCRBlock,
    UIControl,
    WindowInfo,
    is_sensitive_control,
    window_relative_to_screen,
)

_XRANDR_MODE_RE = re.compile(
    r"^([A-Za-z0-9._-]+)\s+connected\s+(primary\s+)?(\d+)x(\d+)\+(-?\d+)\+(-?\d+)"
)


class LinuxMPXManager:
    """Manages X11 Multi-Pointer X (MPX) master pointers for true parallel multi-cursor Linux control."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._worker_masters: dict[str, dict[str, Any]] = {}

    def supported(self) -> bool:
        return bool(sys.platform.startswith("linux") and os.environ.get("DISPLAY") and shutil.which("xinput"))

    def list_masters(self) -> list[dict[str, Any]]:
        return native_bridge.linux_list_mpx_masters()

    def allocate_master(self, worker_id: str) -> dict[str, Any] | None:
        """Create and register a dedicated X11 MPX master pointer pair for `worker_id`."""
        if not self.supported():
            return None
        clean_id = re.sub(r"[^A-Za-z0-9_-]+", "", str(worker_id or ""))[:24] or "w"
        master_name = f"ccode-{clean_id}"
        with self._lock:
            existing = self._worker_masters.get(worker_id)
            if existing is not None:
                return dict(existing)
        try:
            r = subprocess.run(
                ["xinput", "create-master", master_name],
                capture_output=True, text=True, timeout=4, check=False,
            )
            if r.returncode != 0:
                return None
            masters = self.list_masters()
            created = next((m for m in masters if master_name in m.get("name", "")), None)
            if created is None:
                return None
            record = {"worker_id": worker_id, "name": created["name"], "id": int(created["id"])}
            with self._lock:
                self._worker_masters[worker_id] = record
            return dict(record)
        except Exception:
            return None

    def release_master(self, worker_id: str) -> bool:
        """Remove a worker's X11 MPX master pointer cleanly."""
        with self._lock:
            record = self._worker_masters.pop(worker_id, None)
        if record is None:
            return False
        if not shutil.which("xinput"):
            return False
        try:
            r = subprocess.run(
                ["xinput", "remove-master", str(int(record["id"]))],
                capture_output=True, text=True, timeout=4, check=False,
            )
            return r.returncode == 0
        except Exception:
            return False

    def cleanup_all(self) -> int:
        """Remove all MPX master pointers allocated by ccode."""
        with self._lock:
            ids = list(self._worker_masters.keys())
        removed = 0
        for wid in ids:
            if self.release_master(wid):
                removed += 1
        return removed

    def active_allocations(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(v) for v in self._worker_masters.values()]


def parse_xrandr_displays(output: str) -> list[DisplayInfo]:
    """Parse `xrandr --query` stdout into structured DisplayInfo entries."""
    displays: list[DisplayInfo] = []
    for line in (output or "").splitlines():
        m = _XRANDR_MODE_RE.match(line.strip())
        if not m:
            continue
        name, primary_tok, w_s, h_s, x_s, y_s = m.groups()
        displays.append(
            DisplayInfo(
                display_id=name,
                name=name,
                x=float(x_s),
                y=float(y_s),
                width=float(w_s),
                height=float(h_s),
                scale=1.0,
                is_primary=bool(primary_tok),
            )
        )
    if displays and not any(d.is_primary for d in displays):
        displays[0].is_primary = True
    return displays


def _has_pyatspi() -> bool:
    try:
        import pyatspi  # type: ignore[import-not-found]  # noqa: F401
        return True
    except Exception:
        return False


class LinuxDesktopAdapter:
    """Full DesktopAdapter implementation for Linux (X11 / Wayland / AT-SPI2 / MPX)."""

    def __init__(self) -> None:
        self.mpx = LinuxMPXManager()

    def platform_capabilities(self) -> dict[str, Any]:
        caps = native_bridge.linux_detect_capabilities()
        atspi = _has_pyatspi()
        return {
            "platform": "linux",
            "session_type": caps["session_type"],
            "c01_apps": "Linux /proc + wmctrl" if caps["wmctrl"] else "unavailable",
            "c02_windows": "wmctrl -lpG" if caps["wmctrl"] else "unavailable",
            "c03_capture": "import / grim" if (caps["import"] or caps["grim"]) else "unavailable",
            "c04_controls": "AT-SPI2 (pyatspi)" if atspi else ("xdotool --window" if caps["xdotool"] else "unavailable"),
            "c05_ocr": "unavailable",
            "c06_displays": "xrandr" if shutil.which("xrandr") else caps["session_type"],
            "mc10_background_control": "AT-SPI2 doAction / xdotool --window",
            "mpx_supported": bool(caps["mpx_supported"]),
            "atspi_available": atspi,
        }

    def system_permissions(self) -> dict[str, Any]:
        caps = native_bridge.linux_detect_capabilities()
        atspi = _has_pyatspi()
        ready = bool(caps["display_available"] and (caps["xdotool"] or caps["wmctrl"]))
        return {
            "platform": "linux",
            "supported": bool(caps["display_available"]),
            "accessibility": bool(atspi or caps["xdotool"] or caps["wmctrl"]),
            "screen_recording": bool(caps["import"] or caps["grim"]),
            "all_granted": ready,
            "mpx_supported": bool(caps["mpx_supported"]),
            "atspi_available": atspi,
            "capabilities": caps,
        }

    def list_displays(self) -> list[DisplayInfo]:
        if shutil.which("xrandr"):
            try:
                r = subprocess.run(["xrandr", "--query"], capture_output=True, text=True, timeout=3, check=False)
                if r.returncode == 0 and r.stdout:
                    parsed = parse_xrandr_displays(r.stdout)
                    if parsed:
                        return parsed
            except Exception:
                pass
        return [DisplayInfo("primary", "Primary Display", 0.0, 0.0, 1920.0, 1080.0, 1.0, True)]

    def list_apps(self) -> list[AppInfo]:
        seen: dict[int, AppInfo] = {}
        for w in self.list_windows():
            if w.pid not in seen:
                seen[w.pid] = AppInfo(name=w.app, pid=w.pid, active=w.active)
        return list(seen.values())

    def list_windows(self, query: str = "") -> list[WindowInfo]:
        rows = native_bridge.linux_list_windows(query)
        return [
            WindowInfo(
                hwnd=int(r.get("hwnd") or 0),
                pid=int(r.get("pid") or 0),
                app=str(r.get("process") or ""),
                title=str(r.get("title") or ""),
                x=float(r.get("x") or 0.0),
                y=float(r.get("y") or 0.0),
                width=float(r.get("width") or 0.0),
                height=float(r.get("height") or 0.0),
                active=bool(r.get("active")),
                minimized=bool(r.get("minimized")),
            )
            for r in rows
        ]

    def focus_window(self, hwnd: int) -> bool:
        return native_bridge.linux_focus_window(hwnd)

    def capture_window(self, hwnd: int, dest_dir: Path) -> Path:
        captured = native_bridge.linux_capture_window(hwnd, dest_dir)
        if captured is None:
            raise RuntimeError("Linux 窗口截图失败（请安装 ImageMagick `import` 或 Wayland `grim`）。")
        return captured

    def inspect_controls(self, hwnd: int) -> list[UIControl]:
        """Inspect accessibility controls via AT-SPI2 (`pyatspi`) when available on Linux."""
        if not _has_pyatspi():
            return []
        wins = self.list_windows()
        target = next((w for w in wins if w.hwnd == hwnd), None)
        if target is None:
            return []
        try:
            import pyatspi  # type: ignore[import-not-found]

            desktop = pyatspi.Registry.getDesktop(0)
            controls: list[UIControl] = []
            for app in desktop:
                try:
                    if int(app.get_process_id()) != int(target.pid):
                        continue
                except Exception:
                    continue
                self._walk_atspi(app, controls, max_items=60)
                if controls:
                    break
            return controls
        except Exception:
            return []

    def _walk_atspi(self, node: Any, out: list[UIControl], *, max_items: int = 60, depth: int = 0) -> None:
        if len(out) >= max_items or depth > 8:
            return
        try:
            role = str(node.getRoleName() or "")
            name = str(node.name or "")
            state_set = node.getState()
            visible = bool(state_set.contains(getattr(state_set, "STATE_VISIBLE", 0))) if hasattr(state_set, "contains") else True
            enabled = bool(state_set.contains(getattr(state_set, "STATE_ENABLED", 0))) if hasattr(state_set, "contains") else True
            focused = bool(state_set.contains(getattr(state_set, "STATE_FOCUSED", 0))) if hasattr(state_set, "contains") else False
            sens = "password" in role.lower() or is_sensitive_control(role, name)
            x = y = w = h = 0.0
            try:
                comp = node.queryComponent()
                ext = comp.getExtents(0)
                x, y, w, h = float(ext.x), float(ext.y), float(ext.width), float(ext.height)
            except Exception:
                pass
            val = ""
            if not sens:
                try:
                    txt = node.queryText()
                    val = str(txt.getText(0, min(120, int(txt.characterCount))))
                except Exception:
                    pass
            if w > 1 and h > 1 and role:
                out.append(
                    UIControl(
                        control_id=f"atspi-{len(out)}",
                        role=role,
                        name=name,
                        value="" if sens else val,
                        x=x, y=y, width=w, height=h,
                        focused=focused,
                        enabled=enabled,
                        visible=visible,
                        sensitive=sens,
                        scrollable="scroll" in role.lower(),
                    )
                )
            for child in node:
                if len(out) >= max_items:
                    break
                self._walk_atspi(child, out, max_items=max_items, depth=depth + 1)
        except Exception:
            return

    def point_in_window(self, hwnd: int, x: float, y: float) -> bool:
        win = next((w for w in self.list_windows() if w.hwnd == hwnd), None)
        if win is None or win.minimized:
            return False
        return win.x <= x <= win.x + win.width and win.y <= y <= win.y + win.height

    def ocr_image(self, image_path: Path) -> list[OCRBlock]:
        return []

    def invoke_control(self, win: WindowInfo, ctrl: UIControl) -> bool:
        if ctrl.sensitive or not ctrl.enabled or not ctrl.visible:
            return False
        cx, cy = ctrl.center()
        return native_bridge.linux_click_window(win.hwnd, cx, cy)

    def scroll_control(self, win: WindowInfo, ctrl: UIControl | None, delta_y: int) -> bool:
        sx, sy = ctrl.center() if ctrl is not None else window_relative_to_screen(win.width / 2.0, win.height / 2.0, win)
        return native_bridge.linux_scroll_window(win.hwnd, sx, sy, delta_y)

    def click(self, x: float, y: float, *, button: str = "left", double: bool = False) -> bool:
        return native_bridge.linux_click_window(0, x, y, button=button, double=double)

    def type_text(self, text: str) -> bool:
        if not shutil.which("xdotool"):
            return False
        try:
            r = subprocess.run(["xdotool", "type", "--clearmodifiers", "--delay", "8", "--", text], capture_output=True, timeout=5, check=False)
            return r.returncode == 0
        except Exception:
            return False

    def scroll(self, x: float, y: float, delta_y: int) -> bool:
        return native_bridge.linux_scroll_window(0, x, y, delta_y)

    def drag_drop(self, src_x: float, src_y: float, dst_x: float, dst_y: float) -> bool:
        if not shutil.which("xdotool"):
            return False
        try:
            cmd = [
                "xdotool",
                "mousemove", "--sync", str(int(round(src_x))), str(int(round(src_y))),
                "mousedown", "1",
                "mousemove", "--sync", str(int(round(dst_x))), str(int(round(dst_y))),
                "mouseup", "1",
            ]
            return subprocess.run(cmd, capture_output=True, timeout=5, check=False).returncode == 0
        except Exception:
            return False

    def send_hotkey(self, window: WindowInfo | None, keys: list[str]) -> bool:
        if not shutil.which("xdotool"):
            return False
        from .safety import normalize_hotkey_keys
        tokens = normalize_hotkey_keys(keys)
        if not tokens:
            return False
        xdo_map = {
            "cmd": "super", "command": "super", "win": "super", "meta": "super",
            "control": "ctrl", "option": "alt", "enter": "Return", "return": "Return",
            "tab": "Tab", "esc": "Escape", "escape": "Escape", "space": "space",
            "backspace": "BackSpace", "delete": "Delete", "del": "Delete",
            "up": "Up", "down": "Down", "left": "Left", "right": "Right",
            "home": "Home", "end": "End", "pageup": "Prior", "pagedown": "Next",
        }
        combo = "+".join(xdo_map.get(tok, tok) for tok in tokens)
        cmd = ["xdotool", "key"]
        if window is not None and window.hwnd:
            cmd.extend(["--window", str(int(window.hwnd))])
        cmd.append(combo)
        try:
            return subprocess.run(cmd, capture_output=True, timeout=4, check=False).returncode == 0
        except Exception:
            return False
