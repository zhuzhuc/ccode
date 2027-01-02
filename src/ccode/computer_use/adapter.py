"""C01-C06 System Desktop Adapter (Apps, Windows, Screenshots, Accessibility/UIA Controls, OCR, Multi-Display Coords) & C19 Privacy Redaction."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol


# ─── Data Structures ─────────────────────────────────────────────────────────

@dataclass(slots=True)
class DisplayInfo:
    display_id: str
    name: str
    x: float
    y: float
    width: float
    height: float
    scale: float = 1.0
    is_primary: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class AppInfo:
    name: str
    pid: int
    bundle_id: str = ""
    active: bool = False
    hidden: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class WindowInfo:
    hwnd: int
    pid: int
    app: str
    title: str
    x: float = 0.0
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    active: bool = False
    minimized: bool = False
    display_id: str = "primary"

    def identity_fingerprint(self) -> str:
        return f"{self.pid}:{self.hwnd}:{(self.app or '').strip().lower()}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class UIControl:
    control_id: str
    role: str
    name: str
    value: str = ""
    x: float = 0.0
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    focused: bool = False
    enabled: bool = True
    visible: bool = True
    sensitive: bool = False
    scrollable: bool = False
    scroll_y: float = 0.0
    scroll_max_y: float = 0.0
    native_handle: int = 0
    multiline: bool = False

    def center(self) -> tuple[float, float]:
        return (self.x + self.width / 2.0, self.y + self.height / 2.0)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if self.sensitive:
            d["value"] = "[PROTECTED]"
        return d


@dataclass(slots=True)
class OCRBlock:
    text: str
    confidence: float
    x: float
    y: float
    width: float
    height: float
    sensitive: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if self.sensitive:
            d["text"] = "[REDACTED]"
        return d


# ─── C06: Multi-Display Scaling & Coordinate Conversion ──────────────────────

def logical_to_physical(x: float, y: float, display: DisplayInfo) -> tuple[int, int]:
    """Convert logical screen coordinates to physical pixels relative to a display's scale factor."""
    scale = max(0.5, float(display.scale or 1.0))
    px = int(round((x - display.x) * scale))
    py = int(round((y - display.y) * scale))
    return px, py


def physical_to_logical(px: float, py: float, display: DisplayInfo) -> tuple[float, float]:
    """Convert display-local physical pixels back to global logical screen coordinates."""
    scale = max(0.5, float(display.scale or 1.0))
    return (round(display.x + px / scale, 2), round(display.y + py / scale, 2))


def window_relative_to_screen(rx: float, ry: float, win: WindowInfo, display: DisplayInfo | None = None) -> tuple[float, float]:
    """Convert window-local logical coordinates into global screen logical coordinates, clamped inside the window."""
    cx = max(0.0, min(float(win.width), float(rx))) if win.width > 0 else float(rx)
    cy = max(0.0, min(float(win.height), float(ry))) if win.height > 0 else float(ry)
    sx = win.x + cx
    sy = win.y + cy
    if display is not None:
        sx = max(display.x, min(display.x + display.width, sx))
        sy = max(display.y, min(display.y + display.height, sy))
    return (round(sx, 2), round(sy, 2))


def screen_to_window_relative(sx: float, sy: float, win: WindowInfo) -> tuple[float, float]:
    return (round(sx - win.x, 2), round(sy - win.y, 2))


def find_display_for_point(x: float, y: float, displays: list[DisplayInfo]) -> DisplayInfo:
    for d in displays:
        if d.x <= x < d.x + d.width and d.y <= y < d.y + d.height:
            return d
    for d in displays:
        if d.is_primary:
            return d
    return displays[0] if displays else DisplayInfo("primary", "Primary", 0, 0, 1440, 900, 1.0, True)


# ─── Sensitive Field Detection (Shared by C04, C05, C09, C19) ────────────────

_SENSITIVE_CONTROL_RE = re.compile(
    r"(?:securetextfield|password|passcode|passwd|pin\b|otp|verification\s*code|captcha|"
    r"cvv|cvc|credit\s*card|bank\s*card|secret|api[_\s-]?key|access[_\s-]?token|"
    r"密码|口令|验证码|动态码|安全码|银行卡|私钥|令牌|身份验证|人脸|指纹)",
    re.IGNORECASE,
)

_SENSITIVE_TEXT_RE = re.compile(
    r"(?:sk-[A-Za-z0-9_\-]{10,}|sk-ant-[A-Za-z0-9_\-]{8,}|ghp_[A-Za-z0-9]{16,}|"
    r"AKIA[0-9A-Z]{16}|Bearer\s+\S+|\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b|"
    r"(?:密码|口令|验证码|OTP|PIN|Password|Passcode)\s*[:：]\s*\S+)",
    re.IGNORECASE,
)


def is_sensitive_control(role: str, name: str) -> bool:
    return bool(_SENSITIVE_CONTROL_RE.search(f"{role} {name}"))


def is_sensitive_ocr_text(text: str) -> bool:
    return bool(_SENSITIVE_TEXT_RE.search(text or ""))


# ─── C19: Privacy Screenshot Masking & Bounded Retention ─────────────────────

@dataclass(slots=True)
class ScreenshotRecord:
    shot_id: str
    conversation_id: str
    hwnd: int
    app: str
    path: Path
    width: int
    height: int
    redacted_regions: int
    created_at: float
    expires_at: float
    masks: tuple[tuple[float, float, float, float], ...] = ()
    redaction_mode: str = "controls_and_ocr"
    ocr_redaction_warning: bool = False
    shared_with_model: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "shot_id": self.shot_id,
            "conversation_id": self.conversation_id,
            "hwnd": self.hwnd,
            "app": self.app,
            "width": self.width,
            "height": self.height,
            "redacted_regions": self.redacted_regions,
            "redaction_mode": self.redaction_mode,
            "ocr_redaction_warning": self.ocr_redaction_warning,
            "shared_with_model": self.shared_with_model,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "url": f"/api/computer/screenshots/{self.shot_id}",
        }


class PrivacyScreenshotManager:
    """C19: Masks sensitive regions directly on PNG screenshots and enforces strict retention limits."""

    def __init__(self, store_dir: Path, *, max_retained: int = 10, retention_seconds: float = 300.0) -> None:
        self.store_dir = Path(store_dir)
        self.max_retained = max(1, int(max_retained))
        self.retention_seconds = max(5.0, float(retention_seconds))
        self._records: dict[str, ScreenshotRecord] = {}
        self._lock = threading.Lock()

    def _ensure_dir(self) -> None:
        self.store_dir.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            try:
                os.chmod(self.store_dir, 0o700)
            except OSError:
                pass

    @staticmethod
    def mask_png_bytes(
        png_bytes: bytes,
        boxes: list[tuple[float, float, float, float]],
    ) -> tuple[bytes, int, int, int]:
        """Paint solid privacy masks over sensitive (x, y, w, h) pixel regions in-memory before any disk write."""
        import fitz  # pymupdf

        pix = fitz.Pixmap(png_bytes)
        width, height = int(pix.width), int(pix.height)
        if not boxes:
            return png_bytes, width, height, 0

        doc = fitz.open()
        try:
            page = doc.new_page(width=width, height=height)
            page.insert_image(fitz.Rect(0, 0, width, height), stream=png_bytes)
            applied = 0
            for x, y, w, h in boxes:
                rx0 = max(0.0, min(float(width), float(x)))
                ry0 = max(0.0, min(float(height), float(y)))
                rx1 = max(rx0 + 2.0, min(float(width), float(x) + max(4.0, float(w))))
                ry1 = max(ry0 + 2.0, min(float(height), float(y) + max(4.0, float(h))))
                rect = fitz.Rect(rx0, ry0, rx1, ry1)
                page.draw_rect(rect, color=(0.08, 0.1, 0.14), fill=(0.08, 0.1, 0.14))
                applied += 1
            out_pix = page.get_pixmap(dpi=72)
            out_bytes = out_pix.tobytes("png")
            return out_bytes, width, height, applied
        finally:
            doc.close()

    @staticmethod
    def mask_png_regions(png_path: Path, boxes: list[tuple[float, float, float, float]]) -> tuple[int, int, int]:
        """Paint solid privacy masks over sensitive (x, y, w, h) pixel regions in a PNG using PyMuPDF."""
        raw_bytes = Path(png_path).read_bytes()
        masked_bytes, width, height, applied = PrivacyScreenshotManager.mask_png_bytes(raw_bytes, boxes)
        if applied > 0:
            Path(png_path).write_bytes(masked_bytes)
        return width, height, applied

    def register(
        self,
        *,
        conversation_id: str,
        hwnd: int,
        app: str,
        png_path: Path | None = None,
        png_bytes: bytes | None = None,
        privacy_boxes: list[tuple[float, float, float, float]] | None = None,
        redaction_mode: str = "controls_and_ocr",
        ocr_redaction_warning: bool = False,
        shared_with_model: bool = False,
    ) -> ScreenshotRecord:
        self._ensure_dir()
        self.prune()
        if png_bytes is None:
            if png_path is None:
                raise ValueError("register requires either png_path or png_bytes")
            raw_bytes = Path(png_path).read_bytes()
        else:
            raw_bytes = bytes(png_bytes)

        # CU-07: Redact sensitive regions strictly in-memory BEFORE writing any file to disk.
        masked_bytes, width, height, masked = self.mask_png_bytes(raw_bytes, list(privacy_boxes or []))

        shot_id = uuid.uuid4().hex[:14]
        dst = self.store_dir / f"{shot_id}.png"
        try:
            dst.write_bytes(masked_bytes)
            if os.name != "nt":
                try:
                    os.chmod(dst, 0o600)
                except OSError:
                    pass
        except Exception:
            dst.unlink(missing_ok=True)
            raise
        now = time.time()
        rec = ScreenshotRecord(
            shot_id=shot_id,
            conversation_id=conversation_id,
            hwnd=hwnd,
            app=app,
            path=dst,
            width=width,
            height=height,
            redacted_regions=masked,
            masks=tuple(privacy_boxes or ()),
            redaction_mode=redaction_mode,
            ocr_redaction_warning=bool(ocr_redaction_warning),
            shared_with_model=bool(shared_with_model),
            created_at=now,
            expires_at=now + self.retention_seconds,
        )
        with self._lock:
            self._records[shot_id] = rec
            if len(self._records) > self.max_retained:
                oldest = min(self._records.values(), key=lambda r: r.created_at)
                self._remove_locked(oldest)
        return rec

    def _remove_locked(self, rec: ScreenshotRecord) -> None:
        rec.path.unlink(missing_ok=True)
        del self._records[rec.shot_id]

    def get(self, shot_id: str) -> ScreenshotRecord | None:
        self.prune()
        with self._lock:
            return self._records.get(shot_id)

    def discard(self, shot_id: str) -> None:
        with self._lock:
            record = self._records.get(shot_id)
            if record:
                self._remove_locked(record)

    def latest(self, conversation_id: str, *, skip_prune: bool = False) -> ScreenshotRecord | None:
        if not skip_prune:
            self.prune()
        with self._lock:
            return max((r for r in self._records.values() if r.conversation_id == conversation_id),
                       key=lambda r: r.created_at, default=None)

    def prune(self, *, now: float | None = None) -> int:
        ts = now if now is not None else time.time()
        # File checks release the GIL. Polling must not block a new frame or a wipe.
        with self._lock:
            snapshot = tuple(self._records.values())
        expired = [r for r in snapshot if ts > r.expires_at or not r.path.is_file()]
        removed = 0
        with self._lock:
            for rec in expired:
                if self._records.get(rec.shot_id) is rec:
                    self._remove_locked(rec)
                    removed += 1
        return removed

    def wipe_conversation(self, conversation_id: str) -> int:
        with self._lock:
            matches = [r for r in self._records.values() if r.conversation_id == conversation_id]
            for rec in matches:
                self._remove_locked(rec)
            return len(matches)

    def wipe_all(self) -> int:
        with self._lock:
            records = tuple(self._records.values())
            for rec in records:
                self._remove_locked(rec)
            return len(records)

    def count(self, conversation_id: str | None = None, *, skip_prune: bool = False) -> int:
        if not skip_prune:
            self.prune()
        with self._lock:
            if conversation_id is not None:
                return sum(1 for r in self._records.values() if r.conversation_id == conversation_id)
            return len(self._records)


# ─── Desktop Adapter Protocol & System Implementation ────────────────────────

class DesktopAdapter(Protocol):
    def platform_capabilities(self) -> dict[str, Any]: ...
    def system_permissions(self) -> dict[str, Any]: ...
    def list_displays(self) -> list[DisplayInfo]: ...
    def list_apps(self) -> list[AppInfo]: ...
    def list_windows(self, query: str = "") -> list[WindowInfo]: ...
    def focus_window(self, hwnd: int) -> bool: ...
    def capture_window(self, hwnd: int, dest_dir: Path) -> Path: ...
    def inspect_controls(self, hwnd: int) -> list[UIControl]: ...
    def point_in_window(self, hwnd: int, x: float, y: float) -> bool: ...
    def ocr_image(self, image_path: Path) -> list[OCRBlock]: ...
    def click(self, x: float, y: float, *, button: str = "left", double: bool = False) -> bool: ...
    def type_text(self, text: str) -> bool: ...
    def scroll(self, x: float, y: float, delta_y: int) -> bool: ...
    def drag_drop(self, src_x: float, src_y: float, dst_x: float, dst_y: float) -> bool: ...
    def send_hotkey(self, window: WindowInfo | None, keys: list[str]) -> bool: ...


class SystemDesktopAdapter:
    """Real cross-platform adapter bridging macOS (NSWorkspace/CGWindow/ScreenCaptureKit/AX/Vision) and Windows (Win32/UIA/OCR)."""

    def platform_capabilities(self) -> dict[str, Any]:
        if sys.platform == "darwin":
            return {
                "platform": "macos",
                "c01_apps": "NSWorkspace (AppKit JXA)",
                "c02_windows": "CoreGraphics CGWindowList / System Events",
                "c03_capture": "ScreenCaptureKit / screencapture -l",
                "c04_controls": "macOS Accessibility (AXUIElement / AXPress focus-free)",
                "c05_ocr": "Apple Vision (VNRecognizeTextRequest)",
                "c06_displays": "CoreGraphics In-Process DisplayBounds / NSScreen",
                "mc07_fast_input": "CoreGraphics In-Process CGEvent (ctypes)",
                "mc10_background_control": "AXUIElementPerformAction(AXPress)",
            }
        if os.name == "nt":
            return {
                "platform": "windows",
                "c01_apps": "Win32 Process & Window Enumeration",
                "c02_windows": "Win32 EnumWindows / GetWindowRect",
                "c03_capture": "In-Process Win32 PrintWindow / DXGI dxcam",
                "c04_controls": "Windows UI Automation (System.Windows.Automation)",
                "c05_ocr": "Windows.Media.Ocr",
                "c06_displays": "Win32 EnumDisplayMonitors / GetDpiForMonitor",
                "mc07_fast_input": "Win32 User32 Instant SetCursorPos / SendInput",
                "mc10_background_control": "Win32 PostMessageW (BM_CLICK / WM_MOUSEWHEEL)",
            }
        if sys.platform.startswith("linux"):
            from . import native_bridge
            caps = native_bridge.linux_detect_capabilities()
            return {
                "platform": "linux",
                "session_type": caps["session_type"],
                "c01_apps": "Linux /proc + wmctrl" if caps["wmctrl"] else "unavailable",
                "c02_windows": "wmctrl -lpG" if caps["wmctrl"] else "unavailable",
                "c03_capture": "import / grim" if (caps["import"] or caps["grim"]) else "unavailable",
                "c04_controls": "xdotool --window" if caps["xdotool"] else "unavailable",
                "c05_ocr": "unavailable",
                "c06_displays": caps["session_type"],
                "mc10_background_control": "xdotool --window" if caps["xdotool"] else "unavailable",
                "mpx_supported": caps["mpx_supported"],
            }
        return {
            "platform": sys.platform,
            "c01_apps": "unavailable",
            "c02_windows": "unavailable",
            "c03_capture": "unavailable",
            "c04_controls": "unavailable",
            "c05_ocr": "unavailable",
            "c06_displays": "unavailable",
        }

    def system_permissions(self) -> dict[str, Any]:
        if sys.platform == "darwin":
            try:
                from ccode import macos_tools
                raw = dict(macos_tools.get_permissions_status() or {})
                items = raw.get("items") if isinstance(raw.get("items"), list) else []
                item_map = {
                    str(it.get("id") or ""): bool(it.get("granted"))
                    for it in items
                    if isinstance(it, dict)
                }
                ax = bool(raw["accessibility"]) if "accessibility" in raw else item_map.get("accessibility", False)
                sc = bool(raw["screen_recording"]) if "screen_recording" in raw else item_map.get("screen_recording", False)
                raw["platform"] = "macos"
                raw["accessibility"] = ax
                raw["screen_recording"] = sc
                raw["all_granted"] = bool(ax and sc)
                return raw
            except Exception as exc:
                return {"platform": "macos", "accessibility": False, "screen_recording": False, "all_granted": False, "error": str(exc)}
        if os.name == "nt":
            elevated = False
            try:
                from ccode import windows_tools
                elevated = bool(windows_tools.is_elevated())
            except Exception:
                elevated = False
            return {
                "platform": "windows",
                "supported": True,
                "accessibility": True,
                "screen_recording": True,
                "all_granted": True,
                "elevated": elevated,
                "uac_note": (
                    "当前以管理员权限运行（支持控制常规与提权窗口，请谨慎审批）"
                    if elevated
                    else "受 Windows UAC/UIPI 权限边界保护（普通权限下无法向管理员窗口注入输入）"
                ),
            }
        if sys.platform.startswith("linux"):
            from . import native_bridge
            caps = native_bridge.linux_detect_capabilities()
            ready = bool(caps["display_available"] and (caps["xdotool"] or caps["wmctrl"]))
            return {
                "platform": "linux",
                "supported": bool(caps["display_available"]),
                "accessibility": bool(caps["xdotool"] or caps["wmctrl"]),
                "screen_recording": bool(caps["import"] or caps["grim"]),
                "all_granted": ready,
                "mpx_supported": bool(caps["mpx_supported"]),
                "capabilities": caps,
            }
        return {"platform": sys.platform, "accessibility": False, "screen_recording": False, "all_granted": False}

    def list_displays(self) -> list[DisplayInfo]:
        if sys.platform == "darwin":
            try:
                from . import native_bridge
                fast_rows = native_bridge.mac_list_displays_fast()
                if fast_rows:
                    return [DisplayInfo(**row) for row in fast_rows]
            except Exception:
                pass
            jxa = (
                'ObjC.import("AppKit");'
                'const screens = $.NSScreen.screens;'
                'const out = [];'
                'for (let i = 0; i < screens.count; i++) {'
                '  const s = screens.objectAtIndex(i);'
                '  const f = s.frame;'
                '  out.push({display_id: "display-" + i, name: ObjC.unwrap(s.localizedName || $("Display " + (i+1))), '
                '    x: f.origin.x, y: screens.objectAtIndex(0).frame.size.height - f.origin.y - f.size.height, width: f.size.width, height: f.size.height, '
                '    scale: s.backingScaleFactor, is_primary: i === 0});'
                '}'
                'JSON.stringify(out);'
            )
            try:
                r = subprocess.run(["osascript", "-l", "JavaScript", "-e", jxa], capture_output=True, text=True, timeout=4, check=False)
                if r.returncode == 0 and r.stdout.strip():
                    rows = json.loads(r.stdout.strip())
                    return [DisplayInfo(**row) for row in rows]
            except Exception:
                pass
        if os.name == "nt":
            try:
                from ccode import windows_tools
                rows = windows_tools.list_displays()
                if rows:
                    return [DisplayInfo(**row) for row in rows]
            except Exception:
                pass
        if sys.platform.startswith("linux"):
            try:
                from .linux_adapter import LinuxDesktopAdapter
                return LinuxDesktopAdapter().list_displays()
            except Exception:
                pass
        return [DisplayInfo("primary", "Primary Display", 0.0, 0.0, 1440.0, 900.0, 2.0 if sys.platform == "darwin" else 1.0, True)]

    def list_apps(self) -> list[AppInfo]:
        if sys.platform == "darwin":
            jxa = (
                'ObjC.import("AppKit");'
                'const apps = $.NSWorkspace.sharedWorkspace.runningApplications;'
                'const out = [];'
                'for (let i = 0; i < apps.count; i++) {'
                '  const a = apps.objectAtIndex(i);'
                '  if (a.activationPolicy !== 0) continue;'
                '  out.push({name: ObjC.unwrap(a.localizedName || $("")), pid: a.processIdentifier, '
                '    bundle_id: ObjC.unwrap(a.bundleIdentifier || $("")), active: Boolean(a.active), hidden: Boolean(a.hidden)});'
                '}'
                'JSON.stringify(out);'
            )
            try:
                r = subprocess.run(["osascript", "-l", "JavaScript", "-e", jxa], capture_output=True, text=True, timeout=5, check=False)
                if r.returncode == 0 and r.stdout.strip():
                    rows = json.loads(r.stdout.strip())
                    return [AppInfo(**row) for row in rows if row.get("name")]
            except Exception:
                pass
        # Fallback: derive unique GUI apps from window list
        seen: dict[int, AppInfo] = {}
        for w in self.list_windows():
            if w.pid not in seen:
                seen[w.pid] = AppInfo(name=w.app, pid=w.pid, active=w.active)
        return list(seen.values())

    def list_windows(self, query: str = "") -> list[WindowInfo]:
        raw: list[dict[str, Any]] = []
        try:
            if sys.platform == "darwin":
                from ccode import macos_tools
                raw = macos_tools.list_windows(query, force_refresh=True)
                # NSWorkspace also reports running apps with no CG window.
                raw = [w for w in raw if w.get("window_id", w.get("hwnd")) and w.get("pid")]
                self._resolve_mac_focus(raw)
            elif os.name == "nt":
                from ccode import windows_tools
                raw = windows_tools.list_windows(query)
            elif sys.platform.startswith("linux"):
                from . import native_bridge
                raw = native_bridge.linux_list_windows(query)
        except Exception:
            raw = []
        out: list[WindowInfo] = []
        for item in raw:
            bounds = item.get("bounds") or {}
            out.append(
                WindowInfo(
                    hwnd=int(item.get("hwnd") or 0),
                    pid=int(item.get("pid") or 0),
                    app=str(item.get("process") or item.get("app") or ""),
                    title=str(item.get("title") or ""),
                    x=float(bounds.get("x") or item.get("x") or 0.0),
                    y=float(bounds.get("y") or item.get("y") or 0.0),
                    width=float(bounds.get("width") or item.get("width") or 0.0),
                    height=float(bounds.get("height") or item.get("height") or 0.0),
                    active=bool(item.get("active") or item.get("is_foreground")),
                    minimized=bool(item.get("minimized")),
                )
            )
        return out

    @staticmethod
    def _resolve_mac_focus(rows: list[dict[str, Any]]) -> None:
        """CG z-order also includes completion popovers and fullscreen split bars. AX knows the key window."""
        front = next((row for row in rows if row.get("active")), None)
        if not front:
            return
        pid = int(front["pid"])
        siblings = [w for w in rows if w["pid"] == pid]
        if len(siblings) < 2:
            return
        for row in siblings:
            row["active"] = False
        script = (
            'const se = Application("System Events");'
            f'const proc = se.processes.whose({{unixId: {{_equals: {pid}}}}})()[0];'
            'if (!proc.frontmost()) throw Error("focus changed");'
            'const win = proc.attributes.byName("AXFocusedWindow").value();'
            'JSON.stringify(win.position().concat(win.size()));'
        )
        def _fallback_main_window() -> None:
            main_wins = [
                w for w in siblings
                if float(w.get("width", 0)) >= 200 and float(w.get("height", 0)) >= 160
            ]
            if main_wins:
                main_wins.sort(key=lambda w: -(float(w.get("width", 0)) * float(w.get("height", 0))))
                main_wins[0]["active"] = True

        try:
            result = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", script],
                                    capture_output=True, text=True, timeout=2, check=True)
            stderr_text = str(getattr(result, "stderr", "") or "")
            if (not (result.stdout or "").strip()) and ("-25211" in stderr_text or "assistive" in stderr_text.lower()):
                _fallback_main_window()
                return
            rect = json.loads(result.stdout)
            keys = ("x", "y", "width", "height")
            if not isinstance(rect, list) or len(rect) != 4:
                return
            matches = [w for w in siblings if all(abs(w[k] - v) < 2 for k, v in zip(keys, rect))]
            if len(matches) == 1:
                matches[0]["active"] = True
                return
            # Fullscreen apps (e.g. Chrome/Electron) split one AXFocusedWindow into toolbar + content CGWindows.
            ax_x, ax_y, ax_w, ax_h = (float(v) for v in rect)
            contained = [
                w for w in siblings
                if float(w.get("width", 0)) >= 150 and float(w.get("height", 0)) >= 120
                and float(w.get("x", 0)) >= ax_x - 2
                and float(w.get("y", 0)) >= ax_y - 2
                and float(w.get("x", 0)) + float(w.get("width", 0)) <= ax_x + ax_w + 2
                and float(w.get("y", 0)) + float(w.get("height", 0)) <= ax_y + ax_h + 2
            ]
            if contained:
                contained.sort(key=lambda w: -(float(w.get("width", 0)) * float(w.get("height", 0))))
                contained[0]["active"] = True
        except subprocess.CalledProcessError as exc:
            # When macOS denies System Events assistive access (-25211), keep the dominant
            # full-size content window active rather than stranding multi-window apps like Chrome.
            err_text = (exc.stderr or "") + (exc.stdout or "")
            if "-25211" in err_text or "assistive" in err_text.lower():
                _fallback_main_window()
            return
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
            return

    def window_present(self, hwnd: int, pid: int) -> bool | None:
        """Diagnostic only: a hidden window is not a valid input or capture target."""
        try:
            if sys.platform == "darwin":
                script = (
                    'ObjC.import("CoreGraphics");'
                    f'const wid = {int(hwnd)}, pid = {int(pid)};'
                    'const refs = $.CGWindowListCopyWindowInfo($.kCGWindowListOptionIncludingWindow, wid);'
                    'const wins = ObjC.deepUnwrap(ObjC.castRefToObject(refs));'
                    'String(wins.some(w => w.kCGWindowNumber === wid && w.kCGWindowOwnerPID === pid));'
                )
                r = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", script],
                                   capture_output=True, text=True, timeout=2, check=False)
                if r.returncode == 0:
                    return {"true": True, "false": False}.get(r.stdout.strip())
            elif os.name == "nt":
                import ctypes
                import ctypes.wintypes as wt
                owner = wt.DWORD()
                thread = ctypes.windll.user32.GetWindowThreadProcessId(wt.HWND(hwnd), ctypes.byref(owner))
                return bool(thread and owner.value == pid)
        except (OSError, subprocess.SubprocessError):
            pass
        return None

    def focus_window(self, hwnd: int) -> bool:
        try:
            if sys.platform == "darwin":
                from ccode import macos_tools
                res = macos_tools.control_window(hwnd=hwnd, action="focus")
                return bool(res.get("ok"))
            if os.name == "nt":
                from ccode import windows_tools
                res = windows_tools.control_window(hwnd=hwnd, action="focus")
                return bool(res.get("ok"))
            if sys.platform.startswith("linux"):
                from . import native_bridge
                return native_bridge.linux_focus_window(hwnd)
        except Exception:
            return False
        return False

    def capture_window(self, hwnd: int, dest_dir: Path) -> Path:
        dest_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform == "darwin":
            from ccode import macos_tools
            res = macos_tools.capture_screenshot(dest_dir, hwnd=hwnd)
            if not res.get("ok") or not res.get("path"):
                raise RuntimeError(res.get("error") or "macOS 窗口截图失败（请检查屏幕录制权限）。")
            return Path(res["path"])
        if os.name == "nt":
            from ccode import windows_tools
            res = windows_tools.capture_screenshot(dest_dir, hwnd=hwnd)
            if not res.get("ok") or not res.get("path"):
                raise RuntimeError(res.get("error") or "Windows 窗口截图失败。")
            return Path(res["path"])
        if sys.platform.startswith("linux"):
            from . import native_bridge
            captured = native_bridge.linux_capture_window(hwnd, dest_dir)
            if captured is not None:
                return captured
            raise RuntimeError("Linux 窗口截图失败（请安装 ImageMagick `import` 或 Wayland `grim`）。")
        raise RuntimeError("当前平台不支持原生窗口截图。")

    def inspect_controls(self, hwnd: int) -> list[UIControl]:
        wins = self.list_windows()
        target = next((w for w in wins if w.hwnd == hwnd), None)
        if target is None:
            return []
        if sys.platform == "darwin":
            script = (
                f'const targetPid = {target.pid};'
                'const se = Application("System Events");'
                'const out = [];'
                'try {'
                '  const proc = se.processes.whose({unixId: { _equals: targetPid }})()[0];'
                f'  if (Number(proc.unixId()) !== {target.pid}) throw Error("process changed");'
                f'  const bounds = {json.dumps([target.x, target.y, target.width, target.height])};'
                '  const matches = proc.windows().filter(w => {'
                '    const rect = w.position().concat(w.size());'
                '    return bounds.every((v, i) => Math.abs(rect[i] - v) < 2);'
                '  });'
                '  if (matches.length !== 1) throw Error("ambiguous window");'
                '  const win = matches[0];'
                '  const elems = win.entireContents().slice(0, 60);'
                '  for (let i = 0; i < elems.length; i++) {'
                '    try {'
                '      const e = elems[i];'
                '      const role = String(e.role() || "");'
                '      const name = String(e.title() || e.description() || e.name() || "");'
                '      const pos = e.position(); const sz = e.size();'
                '      const focused = Boolean(e.focused());'
                '      let subrole = "";'
                '      try { subrole = String(e.subrole() || ""); } catch (_) {}'
                '      const isSecure = /secure/i.test(role + " " + subrole);'
                '      const windowChrome = /^AX(Close|Minimize|Zoom|FullScreen)Button$/.test(subrole);'
                '      const rawEnabled = e.enabled();'
                '      let enabled = rawEnabled === true;'
                # TextEdit omits AXEnabled. Never override an explicit false.
                '      if (rawEnabled == null && focused && !isSecure && /^(AXTextArea|AXTextField)$/.test(role)) {'
                '        try { enabled = e.attributes.byName("AXValue").settable() === true; } catch (_) {}'
                '      }'
                '      let val = "";'
                '      if (!isSecure) { try { val = String(e.value() || "").slice(0, 120); } catch (_) {} }'
                '      const multiline = role === "AXTextArea";'
                '      let scrollable = role === "AXScrollArea";'
                '      let scroll_y = 0;'
                '      let scroll_max_y = 0;'
                '      try {'
                '        let sb = null;'
                '        if (role === "AXScrollBar") {'
                '          const orient = String(e.attributes.byName("AXOrientation").value() || "");'
                '          if (/vertical/i.test(orient)) sb = e;'
                '        } else if (scrollable) {'
                '          sb = e.attributes.byName("AXVerticalScrollBar").value();'
                '        }'
                '        if (sb) {'
                '          const sv = Number(sb.value());'
                '          if (!Number.isNaN(sv) && Number.isFinite(sv)) {'
                '            scrollable = true;'
                '            scroll_y = Math.max(0, Math.min(100, sv * 100));'
                '            scroll_max_y = 100;'
                '          }'
                '        }'
                '      } catch (_) {}'
                '      out.push({control_id: (windowChrome ? "ax-chrome-" : "ax-") + i, role, name, value: val, x: pos[0], y: pos[1], width: sz[0], height: sz[1], focused, enabled, sensitive: isSecure, multiline, scrollable, scroll_y, scroll_max_y});'
                '    } catch (_) {}'
                '  }'
                '} catch (_) {}'
                'JSON.stringify(out);'
            )
            try:
                r = subprocess.run(["osascript", "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=6, check=False)
                if r.returncode == 0 and r.stdout.strip():
                    rows = json.loads(r.stdout.strip())
                    controls: list[UIControl] = []
                    for row in rows:
                        role_str = str(row.get("role") or "")
                        sens = bool(row.get("sensitive")) or is_sensitive_control(role_str, row.get("name", ""))
                        is_scrollable = bool(row.get("scrollable")) or ("scroll" in role_str.lower())
                        raw_scroll_y = row.get("scroll_y")
                        scroll_y = float(raw_scroll_y or 0.0)
                        raw_max = row.get("scroll_max_y")
                        if raw_max is not None and float(raw_max) > 0:
                            scroll_max_y = float(raw_max)
                        else:
                            scroll_max_y = 100.0 if (is_scrollable or raw_scroll_y is not None) else 0.0
                        controls.append(
                            UIControl(
                                control_id=str(row["control_id"]),
                                role=role_str,
                                name=str(row.get("name") or ""),
                                value="" if sens else str(row.get("value") or ""),
                                x=float(row.get("x") or 0),
                                y=float(row.get("y") or 0),
                                width=float(row.get("width") or 0),
                                height=float(row.get("height") or 0),
                                focused=bool(row.get("focused")),
                                enabled=bool(row.get("enabled", True)),
                                sensitive=sens,
                                native_handle=int(row.get("native_handle") or 0),
                                multiline=bool(row.get("multiline")) or role_str == "AXTextArea",
                                scrollable=is_scrollable,
                                scroll_y=scroll_y,
                                scroll_max_y=scroll_max_y,
                            )
                        )
                    return controls
            except Exception:
                pass
        if os.name == "nt":
            try:
                from ccode import windows_tools
                spec = resolve_app_spec(target.app.casefold().removesuffix(".exe"))
                if spec.get("dynamic_title") and window_matches_app(target, spec):
                    # Keep the transport identity stable across Play/Pause even
                    # when the managed provider appears midway through startup.
                    rows = windows_tools.native_player_controls(hwnd, target.pid)
                    if rows:
                        # Reject virtualized coordinates or a changed frame before targeting input.
                        expected = (target.x, target.y, target.width, target.height)
                        if any(len(row.get("frame", ())) != 4 or
                               any(abs(a - b) > 2 for a, b in zip(row["frame"], expected))
                               for row in rows):
                            return []
                    else:
                        rows = windows_tools.inspect_window_controls(hwnd, media=True)
                else:
                    rows = windows_tools.inspect_window_controls(hwnd)
                controls = []
                for row in rows:
                    role_str = str(row.get("role") or "")
                    sens = bool(row.get("sensitive")) or is_sensitive_control(role_str, row.get("name", ""))
                    is_scrollable = bool(row.get("scrollable")) or ("scroll" in role_str.lower())
                    raw_scroll_y = row.get("scroll_y")
                    scroll_y = float(raw_scroll_y or 0.0)
                    raw_max = row.get("scroll_max_y")
                    if raw_max is not None:
                        scroll_max_y = float(raw_max or 0.0)
                    else:
                        scroll_max_y = 100.0 if raw_scroll_y is not None else (100.0 if is_scrollable else 0.0)
                    controls.append(
                        UIControl(
                            control_id=str(row.get("control_id") or ""),
                            role=role_str,
                            name=str(row.get("name") or ""),
                            value="" if sens else str(row.get("value") or ""),
                            x=float(row.get("x") or 0),
                            y=float(row.get("y") or 0),
                            width=float(row.get("width") or 0),
                            height=float(row.get("height") or 0),
                            focused=bool(row.get("focused")),
                            enabled=bool(row.get("enabled", True)),
                            sensitive=sens,
                            native_handle=int(row.get("edit_hwnd") or row.get("native_handle") or 0),
                            multiline=bool(row.get("multiline")),
                            scrollable=is_scrollable,
                            scroll_y=scroll_y,
                            scroll_max_y=scroll_max_y,
                        )
                    )
                return controls
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning("Windows controls unavailable (%s)", type(exc).__name__)
        if sys.platform.startswith("linux"):
            try:
                from .linux_adapter import LinuxDesktopAdapter
                return LinuxDesktopAdapter().inspect_controls(hwnd)
            except Exception:
                pass
        return []

    def ocr_image(self, image_path: Path) -> list[OCRBlock]:
        p = image_path if isinstance(image_path, Path) else Path(image_path)
        if not p.is_file():
            return []
        if sys.platform == "darwin":
            swift_src = (
                "import Foundation\nimport Vision\nimport AppKit\n"
                "let url = URL(fileURLWithPath: CommandLine.arguments[1])\n"
                "guard let img = NSImage(contentsOf: url), let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { print(\"[]\"); exit(0) }\n"
                "let w = Double(cg.width), h = Double(cg.height)\n"
                "let req = VNRecognizeTextRequest()\n"
                "req.recognitionLevel = .accurate\n"
                "req.recognitionLanguages = [\"zh-Hans\", \"en-US\"]\n"
                "let handler = VNImageRequestHandler(cgImage: cg, options: [:])\n"
                "try handler.perform([req])\n"
                "var out: [[String: Any]] = []\n"
                "for obs in (req.results ?? []) {\n"
                "  if let top = obs.topCandidates(1).first {\n"
                "    let b = obs.boundingBox\n"
                "    out.append([\"text\": top.string, \"confidence\": Double(top.confidence), \"x\": b.origin.x * w, \"y\": (1.0 - b.origin.y - b.size.height) * h, \"width\": b.size.width * w, \"height\": b.size.height * h])\n"
                "  }\n"
                "}\n"
                "if let data = try? JSONSerialization.data(withJSONObject: out), let s = String(data: data, encoding: .utf8) { print(s) } else { print(\"[]\") }\n"
            )
            from .native_bridge import mac_vision_rows
            try:
                rows = mac_vision_rows(p)
            except Exception:
                # Older bundles may only have the Swift runtime. Signal failures
                # to capture_preview instead of claiming OCR redaction succeeded.
                r = subprocess.run(["swift", "-", str(p)], input=swift_src, capture_output=True,
                                   text=True, timeout=15, check=True)
                rows = json.loads(r.stdout)
            return [OCRBlock(**row, sensitive=is_sensitive_ocr_text(row["text"])) for row in rows]
        if os.name == "nt":
            try:
                from ccode import windows_tools
                rows = windows_tools.ocr_image_winrt(p)
                return [
                    OCRBlock(
                        text=str(row.get("text") or ""),
                        confidence=float(row.get("confidence") or 0.0),
                        x=float(row.get("x") or 0.0),
                        y=float(row.get("y") or 0.0),
                        width=float(row.get("width") or 0.0),
                        height=float(row.get("height") or 0.0),
                        sensitive=is_sensitive_ocr_text(str(row.get("text") or "")),
                    )
                    for row in rows
                ]
            except Exception:
                pass
        return []

    def point_in_window(self, hwnd: int, x: float, y: float) -> bool:
        if sys.platform == "darwin":
            # The Dock can own a transparent display-sized layer above all apps.
            # Require both an AX hit on the foreground PID and the exact CG window.
            import ctypes as ct
            lib = ct.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            lib.AXUIElementCreateSystemWide.restype = ct.c_void_p
            root = ct.c_void_p(lib.AXUIElementCreateSystemWide())
            if not root:
                return False
            element, pid = ct.c_void_p(), ct.c_int()
            try:
                if lib.AXUIElementCopyElementAtPosition(root, ct.c_float(x), ct.c_float(y), ct.byref(element)):
                    return False
                if not element or lib.AXUIElementGetPid(element, ct.byref(pid)) or pid.value <= 0:
                    return False
            finally:
                if element:
                    lib.CFRelease(element)
                lib.CFRelease(root)
            script = (
                'ObjC.import("AppKit"); ObjC.import("CoreGraphics");'
                'const refs = $.CGWindowListCopyWindowInfo($.kCGWindowListOptionOnScreenOnly'
                ' | $.kCGWindowListExcludeDesktopElements, 0);'
                'const wins = ObjC.deepUnwrap(ObjC.castRefToObject(refs));'
                f'const x={float(x)}, y={float(y)}, pid={pid.value};'
                'const front = Number($.NSWorkspace.sharedWorkspace.frontmostApplication.processIdentifier);'
                'const hit = wins.find(w => {'
                '  const r=w.kCGWindowBounds;'
                '  if (!(w.kCGWindowAlpha > 0 && x>=r.X && y>=r.Y && x<r.X+r.Width && y<r.Y+r.Height)) return false;'
                '  if (w.kCGWindowLayer === 20 && w.kCGWindowOwnerName === "Dock") {'
                '    const app = $.NSRunningApplication.runningApplicationWithProcessIdentifier(w.kCGWindowOwnerPID);'
                '    if (ObjC.unwrap(app.bundleIdentifier) === "com.apple.dock") return false;'
                '  }'
                '  return true;'
                '});'
                'String(hit && front === pid && hit.kCGWindowOwnerPID === pid ? hit.kCGWindowNumber : 0);'
            )
            result = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", script],
                                    capture_output=True, text=True, timeout=4, check=False)
            return result.returncode == 0 and result.stdout.strip() == str(hwnd)
        if os.name != "nt":
            return False
        import ctypes
        import ctypes.wintypes as wt
        ui = ctypes.WinDLL("user32")
        ui.WindowFromPoint.restype = wt.HWND
        ui.GetAncestor.restype = wt.HWND
        ui.GetForegroundWindow.restype = wt.HWND
        hit = ui.WindowFromPoint(wt.POINT(round(x), round(y)))
        return bool(hit and ui.GetAncestor(wt.HWND(hit), 2) == hwnd and ui.GetForegroundWindow() == hwnd)

    @staticmethod
    def _mac_smooth_glide_jxa(dst_x: float, dst_y: float, steps: int = 12) -> str:
        """JXA snippet that visibly glides the macOS mouse pointer with cubic ease-out."""
        return (
            'ObjC.import("CoreGraphics");ObjC.import("Foundation");'
            'const __curEv = $.CGEventCreate(null);'
            'const __cur = $.CGEventGetLocation(__curEv);'
            f'const __tx = {float(dst_x)}, __ty = {float(dst_y)};'
            'const __dx = __tx - __cur.x, __dy = __ty - __cur.y;'
            f'const __steps = (Math.abs(__dx) + Math.abs(__dy) < 4) ? 1 : {int(max(1, steps))};'
            'for (let __i = 1; __i <= __steps; __i++) {'
            '  const __t = __i / __steps; const __e = 1 - Math.pow(1 - __t, 3);'
            '  const __p = $.CGPointMake(__cur.x + __dx * __e, __cur.y + __dy * __e);'
            '  $.CGEventPost($.kCGHIDEventTap, $.CGEventCreateMouseEvent(null, $.kCGEventMouseMoved, __p, $.kCGMouseButtonLeft));'
            '  if (__steps > 1) $.NSThread.sleepForTimeInterval(0.011);'
            '}'
            'const pt = $.CGPointMake(__tx, __ty);'
        )

    def background_button(self, win: WindowInfo, ctrl: UIControl) -> bool:
        """Only native push buttons in the authorized process can bypass the physical cursor."""
        if (os.name != "nt" or os.environ.get("CCODE_DISABLE_BG_CONTROL") == "1"
                or win.minimized or not ctrl.native_handle or not ctrl.name
                or not ctrl.role.casefold().endswith("button") or ctrl.sensitive
                or not ctrl.visible or not ctrl.enabled):
            return False
        import ctypes
        import ctypes.wintypes as wt
        ui = ctypes.windll.user32
        child = wt.HWND(ctrl.native_handle)
        pid = wt.DWORD()
        ui.GetWindowThreadProcessId(child, ctypes.byref(pid))
        if (pid.value != win.pid or not ui.IsChild(wt.HWND(win.hwnd), child)
                or not ui.IsWindowEnabled(child) or not ui.IsWindowVisible(child)):
            return False
        cls = ctypes.create_unicode_buffer(256)
        ui.GetClassNameW(child, cls, len(cls))
        if not re.fullmatch(r"(?:Button|WindowsForms10\.BUTTON\..+)", cls.value, re.I):
            return False
        rect = wt.RECT()
        x, y = ctrl.center()
        return bool(ui.GetWindowRect(child, ctypes.byref(rect))
                    and rect.left <= x < rect.right and rect.top <= y < rect.bottom
                    and (ui.GetWindowLongW(child, -16) & 15) in (0, 1))

    def invoke_control(self, win: WindowInfo, ctrl: UIControl) -> bool:
        """MC-10: Focus-free background control activation without stealing physical pointer or foreground focus.

        Returns False cleanly when unsupported so the caller falls back to physical click().
        """
        if ctrl.sensitive or not ctrl.enabled or not ctrl.visible:
            return False
        if os.environ.get("CCODE_DISABLE_BG_CONTROL") == "1":
            return False
        cx, cy = ctrl.center()
        try:
            from . import native_bridge
            if sys.platform == "darwin":
                return native_bridge.mac_invoke_control_ax(win.pid, cx, cy)
            if os.name == "nt":
                return native_bridge.win_invoke_control_background(
                    win.hwnd, ctrl.native_handle, cx, cy, ctrl.role
                )
            if sys.platform.startswith("linux"):
                return native_bridge.linux_click_window(win.hwnd, cx, cy)
        except Exception:
            return False
        return False

    def scroll_control(self, win: WindowInfo, ctrl: UIControl | None, delta_y: int) -> bool:
        """MC-10: Focus-free background window scroll without moving the physical mouse when supported."""
        if os.environ.get("CCODE_DISABLE_BG_CONTROL") == "1":
            return False
        sx, sy = ctrl.center() if ctrl is not None else window_relative_to_screen(win.width / 2.0, win.height / 2.0, win)
        try:
            from . import native_bridge
            if os.name == "nt":
                return native_bridge.win_scroll_background(win.hwnd, sx, sy, delta_y)
            if sys.platform.startswith("linux"):
                return native_bridge.linux_scroll_window(win.hwnd, sx, sy, delta_y)
        except Exception:
            return False
        return False

    def click(self, x: float, y: float, *, button: str = "left", double: bool = False) -> bool:
        if os.name == "nt":
            try:
                from ccode import windows_tools
                kind = "double_click" if double else ("right_click" if button == "right" else "click")
                res = windows_tools.send_input_action(
                    kind,
                    x=int(round(x)),
                    y=int(round(y)),
                    button=button,
                )
                return bool(res.get("ok"))
            except Exception:
                return False
        if sys.platform == "darwin":
            if os.environ.get("CCODE_SMOOTH_CURSOR") != "1":
                try:
                    from . import native_bridge
                    if native_bridge.mac_click_fast(x, y, button=button, double=double):
                        return True
                except Exception:
                    pass
            is_right = (button or "left").lower() == "right"
            ev_down = "$.kCGEventRightMouseDown" if is_right else "$.kCGEventLeftMouseDown"
            ev_up = "$.kCGEventRightMouseUp" if is_right else "$.kCGEventLeftMouseUp"
            cg_btn = "$.kCGMouseButtonRight" if is_right else "$.kCGMouseButtonLeft"
            clicks = 2 if double else 1
            jxa = (
                self._mac_smooth_glide_jxa(x, y, steps=12)
                + f'for (let c = 1; c <= {clicks}; c++) {{'
                + f'  const down = $.CGEventCreateMouseEvent(null, {ev_down}, pt, {cg_btn});'
                + f'  const up = $.CGEventCreateMouseEvent(null, {ev_up}, pt, {cg_btn});'
                + '  $.CGEventSetIntegerValueField(down, $.kCGMouseEventClickState, c);'
                + '  $.CGEventSetIntegerValueField(up, $.kCGMouseEventClickState, c);'
                + '  $.CGEventPost($.kCGHIDEventTap, down);'
                + '  $.NSThread.sleepForTimeInterval(0.025);'
                + '  $.CGEventPost($.kCGHIDEventTap, up);'
                + '  if (c < ' + str(clicks) + ') $.NSThread.sleepForTimeInterval(0.045);'
                + '}'
            )
            try:
                r = subprocess.run(["osascript", "-l", "JavaScript", "-e", jxa], capture_output=True, text=True, timeout=4, check=False)
                return r.returncode == 0
            except Exception:
                return False
        if sys.platform.startswith("linux"):
            from . import native_bridge
            return native_bridge.linux_click_window(0, x, y, button=button, double=double)
        return False

    def _win_type_via_clipboard(self, win: WindowInfo, text: str, *, sensitive: bool = False) -> bool:
        """Safe UTF-8/CJK/multiline paste on Windows with foreground verification and clipboard save/restore."""
        if sensitive or not text or os.name != "nt":
            return False
        try:
            import ctypes
            import ctypes.wintypes as wt
            from ccode import windows_tools

            u32 = ctypes.windll.user32
            u32.GetForegroundWindow.restype = wt.HWND
            if win.hwnd and int(u32.GetForegroundWindow() or 0) != int(win.hwnd):
                return False
            saved: str | None = None
            try:
                saved = windows_tools.clipboard_get()
            except Exception:
                saved = None
            normalized = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
            try:
                windows_tools.clipboard_set(normalized)
                if win.hwnd and int(u32.GetForegroundWindow() or 0) != int(win.hwnd):
                    return False
                res = windows_tools.send_input_action("hotkey", keys="ctrl+v")
                if not res.get("ok"):
                    return False
                time.sleep(0.12)
                return True
            finally:
                if saved is not None:
                    try:
                        windows_tools.clipboard_set(saved)
                    except Exception:
                        pass
        except Exception:
            return False

    def type_into_control(self, win: WindowInfo, ctrl: UIControl, text: str) -> bool:
        """Insert literal text at the selection, not via the user's active IME."""
        if not ctrl.focused or ctrl.sensitive or not ctrl.enabled or not ctrl.visible:
            return False
        if os.name == "nt":
            if ctrl.native_handle:
                from ccode.windows_tools import append_edit_text
                if append_edit_text(win.hwnd, ctrl.native_handle, text):
                    return True
            has_newline = "\n" in text or "\r" in text
            if has_newline:
                if not (ctrl.multiline or any(k in (ctrl.role or "").lower() for k in ("document", "textarea"))):
                    return False
                return self._win_type_via_clipboard(win, text, sensitive=ctrl.sensitive)
            if len(text) > 80:
                return self._win_type_via_clipboard(win, text, sensitive=ctrl.sensitive)
            return self.type_text(text, sensitive=ctrl.sensitive)
        if sys.platform != "darwin":
            return "\n" not in text and "\r" not in text and self.type_text(text)
        data = dict(pid=win.pid, rect=[win.x, win.y, win.width, win.height],
                    field=[ctrl.x, ctrl.y, ctrl.width, ctrl.height], role=ctrl.role, text=text)
        script = "const target = " + json.dumps(data) + ";\n" + """
        const se = Application('System Events');
        const proc = se.processes.whose({unixId: {_equals: target.pid}})()[0];
        function matches(obj, rect) {
            const box = obj.position().concat(obj.size());
            return rect.every((v, i) => Math.abs(v - box[i]) < 2);
        }
        const win = proc.attributes.byName('AXFocusedWindow').value();
        const field = proc.attributes.byName('AXFocusedUIElement').value();
        if (!matches(win, target.rect) || !matches(field, target.field) ||
            field.role() !== target.role || /secure/i.test(String(field.subrole() || '')) ||
            field.enabled() === false) throw Error('target changed');
        const selection = field.attributes.byName('AXSelectedText');
        if (!proc.frontmost() || !field.focused()) throw Error('focus lost');
        if (selection.exists() && selection.settable()) {
            if (String(selection.value() || '').length) throw Error('selection not empty');
            selection.value = target.text;
        } else {
            if (/[\\r\\n]/.test(target.text) && !target.multiline) throw Error('multiline unavailable');
            if (/[^\\x20-\\x7e]/.test(target.text)) {
                console.log('USE_CLIPBOARD_PASTE');
            } else {
                se.keystroke(target.text);
            }
        }
        """
        data_with_multiline = dict(data, multiline=bool(ctrl.multiline or "textarea" in (ctrl.role or "").lower()))
        script = "const target = " + json.dumps(data_with_multiline) + ";\n" + script.split(";\n", 1)[1]
        try:
            result = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-"], input=script,
                                    capture_output=True, text=True, timeout=5, check=False)
            if result.returncode != 0:
                return False
            combined_out = (result.stdout or "") + "\n" + (result.stderr or "")
            if "USE_CLIPBOARD_PASTE" in combined_out:
                return self._mac_type_via_clipboard(text, sensitive=ctrl.sensitive)
            return True
        except (OSError, subprocess.SubprocessError):
            return False

    @staticmethod
    def _needs_mac_clipboard_input(text: str) -> bool:
        return any(ord(ch) > 127 or ch in "\r\n" for ch in (text or ""))

    def _mac_type_via_clipboard(self, text: str, *, sensitive: bool = False) -> bool:
        """CU-14: Safe UTF-8/CJK paste fallback on macOS with clipboard save & restore (never for sensitive fields)."""
        if sensitive or not text:
            return False
        env = dict(os.environ)
        env.setdefault("LANG", "en_US.UTF-8")
        env.setdefault("LC_ALL", "en_US.UTF-8")
        saved_bytes: bytes | None = None
        try:
            prev = subprocess.run(["/usr/bin/pbpaste"], capture_output=True, timeout=2, check=False, env=env)
            if prev.returncode == 0:
                saved_bytes = prev.stdout
        except (OSError, subprocess.SubprocessError):
            saved_bytes = None
        try:
            copied = subprocess.run(
                ["/usr/bin/pbcopy"],
                input=text.encode("utf-8"),
                capture_output=True,
                timeout=2,
                check=False,
                env=env,
            )
            if copied.returncode != 0:
                return False
            paste_script = 'Application("System Events").keystroke("v", {using: "command down"});'
            pasted = subprocess.run(
                ["/usr/bin/osascript", "-l", "JavaScript", "-e", paste_script],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
                env=env,
            )
            if pasted.returncode != 0:
                return False
            time.sleep(0.06)
            return True
        except (OSError, subprocess.SubprocessError):
            return False
        finally:
            if saved_bytes is not None:
                try:
                    subprocess.run(
                        ["/usr/bin/pbcopy"],
                        input=saved_bytes,
                        capture_output=True,
                        timeout=2,
                        check=False,
                        env=env,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass

    def type_text(self, text: str, *, sensitive: bool = False) -> bool:
        if sensitive:
            return False
        if os.name == "nt":
            try:
                from ccode import windows_tools
                return bool(windows_tools.send_input_action("type", text=text).get("ok"))
            except Exception:
                return False
        if sys.platform == "darwin":
            if self._needs_mac_clipboard_input(text):
                return self._mac_type_via_clipboard(text, sensitive=sensitive)
            script = f'Application("System Events").keystroke({json.dumps(text)});'
            try:
                r = subprocess.run(["osascript", "-l", "JavaScript", "-e", script], capture_output=True, text=True, timeout=4, check=False)
                return r.returncode == 0
            except Exception:
                return False
        if sys.platform.startswith("linux"):
            from .linux_adapter import LinuxDesktopAdapter
            return LinuxDesktopAdapter().type_text(text)
        return False

    def send_hotkey(self, window: WindowInfo | None, keys: list[str]) -> bool:
        """CU-14: Dispatch a keyboard shortcut combo on Windows, macOS, or Linux."""
        from .safety import normalize_hotkey_keys

        tokens = normalize_hotkey_keys(keys)
        if not tokens:
            return False
        if os.name == "nt":
            win_map = {
                "cmd": "ctrl",
                "command": "ctrl",
                "meta": "win",
                "super": "win",
                "option": "alt",
                "control": "ctrl",
                "return": "enter",
                "escape": "esc",
                "del": "delete",
            }
            mapped = [win_map.get(tok, tok) for tok in tokens]
            try:
                from ccode import windows_tools
                return bool(windows_tools.send_input_action("hotkey", keys="+".join(mapped)).get("ok"))
            except Exception:
                return False
        if sys.platform == "darwin":
            mod_map = {
                "cmd": "command down",
                "command": "command down",
                "meta": "command down",
                "super": "command down",
                "ctrl": "control down",
                "control": "control down",
                "alt": "option down",
                "option": "option down",
                "shift": "shift down",
            }
            key_codes = {
                "enter": 36, "return": 36, "tab": 48, "space": 49,
                "backspace": 51, "esc": 53, "escape": 53, "delete": 117, "del": 117,
                "left": 123, "right": 124, "down": 125, "up": 126,
                "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
                "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
                "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
            }
            mods: list[str] = []
            primary = ""
            for tok in tokens:
                if tok in mod_map:
                    m = mod_map[tok]
                    if m not in mods:
                        mods.append(m)
                else:
                    primary = tok
            if not primary:
                return False
            using_clause = f", {{using: {json.dumps(mods)}}}" if mods else ""
            if primary in key_codes:
                script = f'Application("System Events").keyCode({key_codes[primary]}{using_clause});'
            elif len(primary) == 1:
                script = f'Application("System Events").keystroke({json.dumps(primary)}{using_clause});'
            else:
                return False
            try:
                r = subprocess.run(
                    ["/usr/bin/osascript", "-l", "JavaScript", "-e", script],
                    capture_output=True,
                    text=True,
                    timeout=4,
                    check=False,
                )
                return r.returncode == 0
            except Exception:
                return False
        if sys.platform.startswith("linux"):
            import shutil
            if not shutil.which("xdotool"):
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
                r = subprocess.run(cmd, capture_output=True, timeout=4, check=False)
                return r.returncode == 0
            except Exception:
                return False
        return False

    def scroll(self, x: float, y: float, delta_y: int) -> bool:
        if sys.platform == "darwin":
            if os.environ.get("CCODE_SMOOTH_CURSOR") != "1":
                try:
                    from . import native_bridge
                    if native_bridge.mac_scroll_fast(x, y, delta_y):
                        return True
                except Exception:
                    pass
            jxa = (
                self._mac_smooth_glide_jxa(x, y, steps=8)
                + f'const ev = $.CGEventCreateScrollWheelEvent(null, $.kCGScrollEventUnitLine, 1, {int(delta_y)});'
                + '$.CGEventPost($.kCGHIDEventTap, ev);'
            )
            try:
                r = subprocess.run(["osascript", "-l", "JavaScript", "-e", jxa], capture_output=True, text=True, timeout=4, check=False)
                return r.returncode == 0
            except Exception:
                return False
        if os.name == "nt":
            try:
                from ccode import windows_tools
                return bool(
                    windows_tools.send_input_action(
                        "scroll",
                        x=int(round(x)),
                        y=int(round(y)),
                        delta=int(delta_y),
                    ).get("ok")
                )
            except Exception:
                return False
        if sys.platform.startswith("linux"):
            from . import native_bridge
            return native_bridge.linux_scroll_window(0, x, y, delta_y)
        return False

    def drag_drop(self, src_x: float, src_y: float, dst_x: float, dst_y: float) -> bool:
        if sys.platform == "darwin":
            if os.environ.get("CCODE_SMOOTH_CURSOR") != "1":
                try:
                    from . import native_bridge
                    if native_bridge.mac_drag_fast(src_x, src_y, dst_x, dst_y):
                        return True
                except Exception:
                    pass
            jxa = (
                self._mac_smooth_glide_jxa(src_x, src_y, steps=10)
                + f'const __sx = {float(src_x)}, __sy = {float(src_y)}, __ex = {float(dst_x)}, __ey = {float(dst_y)};'
                + '$.CGEventPost($.kCGHIDEventTap, $.CGEventCreateMouseEvent(null, $.kCGEventLeftMouseDown, pt, $.kCGMouseButtonLeft));'
                + '$.NSThread.sleepForTimeInterval(0.025);'
                + 'for (let k = 1; k <= 14; k++) {'
                + '  const t = k / 14; const e = 1 - Math.pow(1 - t, 3);'
                + '  const dp = $.CGPointMake(__sx + (__ex - __sx) * e, __sy + (__ey - __sy) * e);'
                + '  $.CGEventPost($.kCGHIDEventTap, $.CGEventCreateMouseEvent(null, $.kCGEventLeftMouseDragged, dp, $.kCGMouseButtonLeft));'
                + '  $.NSThread.sleepForTimeInterval(0.012);'
                + '}'
                + '$.CGEventPost($.kCGHIDEventTap, $.CGEventCreateMouseEvent(null, $.kCGEventLeftMouseUp, $.CGPointMake(__ex, __ey), $.kCGMouseButtonLeft));'
            )
            try:
                r = subprocess.run(["osascript", "-l", "JavaScript", "-e", jxa], capture_output=True, text=True, timeout=5, check=False)
                return r.returncode == 0
            except Exception:
                return False
        if os.name == "nt":
            try:
                from ccode import windows_tools
                return bool(
                    windows_tools.send_input_action(
                        "drag",
                        x=int(round(src_x)),
                        y=int(round(src_y)),
                        dst_x=int(round(dst_x)),
                        dst_y=int(round(dst_y)),
                    ).get("ok")
                )
            except Exception:
                return False
        if sys.platform.startswith("linux"):
            from .linux_adapter import LinuxDesktopAdapter
            return LinuxDesktopAdapter().drag_drop(src_x, src_y, dst_x, dst_y)
        return False

    def launch_app(self, app_query: str, *, wait_seconds: float = 8.0) -> WindowInfo | None:
        """Find an existing window for app_query or launch the application process and return its WindowInfo."""
        spec = resolve_app_spec(app_query)
        before_wins = self.list_windows()
        before_hwnds = {w.hwnd for w in before_wins}

        def _matches(w: WindowInfo) -> bool:
            return window_matches_app(w, spec)

        def _focus(chosen: WindowInfo) -> WindowInfo | None:
            identity = chosen.identity_fingerprint()
            if os.name == "nt" and spec.get("dynamic_title") and chosen.hwnd not in before_hwnds:
                # Cold launches can activate an untitled startup window. Wait for
                # the player frame to settle before the one initial focus request.
                stable = 0
                last_frame = None
                settle_deadline = min(deadline, time.monotonic() + 5.0)
                while time.monotonic() < settle_deadline:
                    time.sleep(0.12)
                    windows = self.list_windows()
                    current = next((w for w in windows if w.hwnd == chosen.hwnd), None)
                    if current is None or current.identity_fingerprint() != identity:
                        return None
                    if any(w.active and w.pid != chosen.pid and
                           not any(old.active and old.hwnd == w.hwnd for old in before_wins)
                           for w in windows):
                        return None
                    frame = (current.x, current.y, current.width, current.height, current.title, current.active)
                    stable = stable + 1 if frame == last_frame else 1
                    last_frame = frame
                    if stable >= 20:
                        chosen = current
                        break
                else:
                    return None
            if not chosen.active or chosen.minimized:
                if not self.focus_window(chosen.hwnd):
                    return None
            # Poll the original handle without refocusing.
            for attempt in range(12):
                if attempt:
                    time.sleep(0.15 if sys.platform == "darwin" else 0.12)
                current = next((w for w in self.list_windows() if w.hwnd == chosen.hwnd), None)
                if current is None or current.identity_fingerprint() != identity:
                    return None
                if current.active and not current.minimized and _matches(current):
                    return current
            return None

        existing = [w for w in before_wins if _matches(w)]
        if existing:
            existing.sort(key=lambda w: (not w.active, w.minimized, -(w.width * w.height)))
            return _focus(existing[0])

        launched = False
        if os.name == "nt":
            import shutil
            exe_candidates: list[str] = []
            for p_str in spec.get("win_paths", ()):
                expanded = os.path.expandvars(p_str)
                if os.path.isfile(expanded):
                    exe_candidates.append(expanded)
            for exe_name in spec.get("win_exes", ()):
                found = shutil.which(exe_name)
                if found:
                    exe_candidates.append(found)
                try:
                    import winreg
                    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                        try:
                            with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}") as k:
                                reg_path, _ = winreg.QueryValueEx(k, "")
                                if isinstance(reg_path, str) and os.path.isfile(reg_path.strip('"')):
                                    exe_candidates.append(reg_path.strip('"'))
                        except OSError:
                            continue
                except Exception:
                    pass

            # Only exact, unique Start Menu names: never launch a merely similar shortcut.
            if not exe_candidates:
                aliases = {a.casefold() for a in (*spec["aliases"], spec["label"])}
                links = set()
                for var in ("ProgramData", "APPDATA"):
                    if not os.environ.get(var):
                        continue
                    menu = Path(os.environ[var]) / "Microsoft/Windows/Start Menu/Programs"
                    try:
                        links.update(p for p in menu.rglob("*.lnk") if p.stem.casefold() in aliases)
                    except OSError:
                        continue
                if len(links) == 1:
                    try:
                        os.startfile(str(links.pop()))
                        launched = True
                    except OSError:
                        pass
            for exe in exe_candidates:
                try:
                    subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    launched = True
                    break
                except OSError:
                    continue

            if not launched:
                for fallback in (*spec.get("win_exes", ()), app_query.strip()):
                    if not fallback:
                        continue
                    try:
                        os.startfile(fallback)  # type: ignore[attr-defined]
                        launched = True
                        break
                    except OSError:
                        continue
        elif sys.platform == "darwin":
            mac_app = spec.get("mac_app") or app_query.strip()
            if mac_app:
                try:
                    res = subprocess.run(["/usr/bin/open", "-a", mac_app], capture_output=True, text=True, timeout=8, check=False)
                    launched = res.returncode == 0
                    if launched:
                        # Also activate all windows across Spaces (e.g. fullscreen Chrome on Desktop 2).
                        act_jxa = (
                            'ObjC.import("AppKit");'
                            f'const target = {json.dumps(mac_app.lower())};'
                            'const apps = $.NSWorkspace.sharedWorkspace.runningApplications;'
                            'for (let i = 0; i < apps.count; i++) {'
                            '  const a = apps.objectAtIndex(i);'
                            '  const nm = String(ObjC.unwrap(a.localizedName) || "").toLowerCase();'
                            '  if (nm === target || nm.includes(target)) { a.activateWithOptions(3); break; }'
                            '}'
                        )
                        subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", act_jxa], capture_output=True, text=True, timeout=3, check=False)
                except Exception:
                    launched = False

        if not launched:
            return None

        deadline = time.monotonic() + max(1.5, float(wait_seconds))
        while time.monotonic() < deadline:
            time.sleep(0.3)
            now_wins = self.list_windows()
            matched_new = [w for w in now_wins if w.hwnd not in before_hwnds and _matches(w)]
            if matched_new:
                matched_new.sort(key=lambda w: (not w.active, w.minimized, -(w.width * w.height)))
                focused = _focus(matched_new[0])
                if focused is not None or (os.name == "nt" and spec.get("dynamic_title")):
                    return focused
            matched_any = [w for w in now_wins if _matches(w)]
            if matched_any:
                matched_any.sort(key=lambda w: (not w.active, w.minimized, -(w.width * w.height)))
                focused = _focus(matched_any[0])
                if focused is not None:
                    return focused
        return None

    def open_file_in_app(self, app_query: str, file_path: Path) -> bool:
        """Open a local draft file directly in the requested desktop editor (Notepad / TextEdit / Notes)."""
        path = Path(file_path).resolve()
        if not path.is_file():
            return False
        spec = resolve_app_spec(app_query or "Notepad")
        if os.name == "nt":
            import shutil
            exe_candidates: list[str] = []
            for p_str in spec.get("win_paths", ()):
                expanded = os.path.expandvars(p_str)
                if os.path.isfile(expanded):
                    exe_candidates.append(expanded)
            for exe_name in spec.get("win_exes", ()):
                found = shutil.which(exe_name)
                if found:
                    exe_candidates.append(found)
                elif exe_name.lower().endswith(".exe"):
                    exe_candidates.append(exe_name)
            for exe in exe_candidates:
                try:
                    subprocess.Popen([exe, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except OSError:
                    continue
            try:
                os.startfile(str(path))  # type: ignore[attr-defined]
                return True
            except OSError:
                return False
        if sys.platform == "darwin":
            mac_app = spec.get("mac_app") or "TextEdit"
            try:
                res = subprocess.run(
                    ["/usr/bin/open", "-a", mac_app, str(path)],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    check=False,
                )
                return res.returncode == 0
            except Exception:
                return False
        if sys.platform.startswith("linux"):
            import shutil
            opener = shutil.which("xdg-open")
            if opener:
                try:
                    subprocess.Popen([opener, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except OSError:
                    return False
        return False


_APP_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "label": "Google Chrome",
        "aliases": ("chrome", "chrome浏览器", "chorme", "chrom", "chroem", "google chrome", "谷歌", "谷歌浏览器"),
        "win_exes": ("chrome.exe",),
        "win_paths": (
            r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
            r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
            r"%LocalAppData%\Google\Chrome\Application\chrome.exe",
        ),
        "mac_app": "Google Chrome",
        "match": ("chrome", "google chrome"),
    },
    {
        "label": "Microsoft Edge",
        "aliases": ("edge", "edge浏览器", "msedge", "microsoft edge", "微软浏览器"),
        "win_exes": ("msedge.exe",),
        "win_paths": (
            r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
            r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
        ),
        "mac_app": "Microsoft Edge",
        "match": ("msedge", "microsoft edge", "edge"),
    },
    {
        "label": "Firefox",
        "aliases": ("firefox", "火狐", "火狐浏览器"),
        "win_exes": ("firefox.exe",),
        "win_paths": (
            r"%ProgramFiles%\Mozilla Firefox\firefox.exe",
            r"%ProgramFiles(x86)%\Mozilla Firefox\firefox.exe",
        ),
        "mac_app": "Firefox",
        "match": ("firefox",),
    },
    {
        "label": "Safari",
        "aliases": ("safari",),
        "win_exes": (),
        "win_paths": (),
        "mac_app": "Safari",
        "match": ("safari",),
    },
    {
        "label": "Notepad",
        "aliases": ("notepad", "记事本", "textedit", "文本编辑"),
        "win_exes": ("notepad.exe",),
        "win_paths": (),
        "mac_app": "TextEdit",
        "match": ("notepad", "记事本", "textedit", "文本编辑"),
    },
    {
        "label": "Calculator",
        "aliases": ("calc", "calculator", "计算器"),
        "win_exes": ("calc.exe",),
        "win_paths": (),
        "mac_app": "Calculator",
        "match": ("calc", "calculator", "calculatorapp", "计算器"),
    },
    {
        "label": "Explorer",
        "aliases": ("explorer", "资源管理器", "文件管理器", "finder", "访达"),
        "win_exes": ("explorer.exe",),
        "win_paths": (),
        "mac_app": "Finder",
        "match": ("explorer", "finder", "文件资源管理器"),
    },
    {
        "label": "VS Code",
        "aliases": ("vscode", "vs code", "visual studio code", "code"),
        "win_exes": ("Code.exe", "code.cmd"),
        "win_paths": (
            r"%LocalAppData%\Programs\Microsoft VS Code\Code.exe",
            r"%ProgramFiles%\Microsoft VS Code\Code.exe",
        ),
        "mac_app": "Visual Studio Code",
        "match": ("code", "visual studio code"),
    },
    {
        "label": "Paint",
        "aliases": ("paint", "mspaint", "画图"),
        "win_exes": ("mspaint.exe",),
        "win_paths": (),
        "mac_app": "Preview",
        "match": ("mspaint", "paint", "画图"),
    },
    {
        "label": "WeChat",
        "aliases": ("wechat", "weixin", "微信"),
        "win_exes": ("WeChat.exe", "Weixin.exe"),
        "win_paths": (
            r"%ProgramFiles%\Tencent\WeChat\WeChat.exe",
            r"%ProgramFiles(x86)%\Tencent\WeChat\WeChat.exe",
            r"%ProgramFiles%\Tencent\Weixin\Weixin.exe",
        ),
        "mac_app": "WeChat",
        "match": ("wechat", "weixin", "微信"),
    },
    {'label': 'QQ Music',
     'dynamic_title': True,
     'aliases': ('qq音乐', 'qq music', 'qqmusic'),
     'win_exes': ('QQMusic.exe',),
     'win_paths': ('%ProgramFiles(x86)%\\Tencent\\QQMusic\\QQMusic.exe',
                   '%ProgramFiles%\\Tencent\\QQMusic\\QQMusic.exe',
                   '%LocalAppData%\\Tencent\\QQMusic\\QQMusic.exe'),
     'mac_app': 'QQMusic',
     'match': ('qqmusic', 'qq音乐', 'qq music')},
    {'label': 'NetEase Cloud Music',
     'dynamic_title': True,
     'aliases': ('网易云音乐', '网易云', 'cloudmusic'),
     'win_exes': ('cloudmusic.exe',),
     'win_paths': ('%ProgramFiles(x86)%\\NetEase\\CloudMusic\\cloudmusic.exe',
                   '%ProgramFiles%\\NetEase\\CloudMusic\\cloudmusic.exe',
                   '%LocalAppData%\\NetEase\\CloudMusic\\cloudmusic.exe'),
     'mac_app': 'NeteaseMusic',
     'match': ('cloudmusic', 'neteasemusic', '网易云音乐', '网易云')},
    {'label': 'QQ Browser',
     'aliases': ('qq浏览器', 'qqbrowser'),
     'win_exes': ('QQBrowser.exe',),
     'win_paths': ('%ProgramFiles(x86)%\\Tencent\\QQBrowser\\QQBrowser.exe',
                   '%ProgramFiles%\\Tencent\\QQBrowser\\QQBrowser.exe',
                   '%LocalAppData%\\Tencent\\QQBrowser\\QQBrowser.exe'),
     'mac_app': 'QQBrowser',
     'match': ('qqbrowser', 'qq浏览器')},
    {'label': 'KuGou Music',
     'aliases': ('酷狗音乐', '酷狗', 'kugou'),
     'win_exes': ('KuGou.exe',),
     'win_paths': ('%ProgramFiles(x86)%\\KuGou\\KGMusic\\KuGou.exe',
                   '%ProgramFiles%\\KuGou\\KGMusic\\KuGou.exe',
                   '%LocalAppData%\\KuGou\\KGMusic\\KuGou.exe'),
     'mac_app': 'KuGou',
     'match': ('kugou', '酷狗音乐', '酷狗')},
    {'label': 'WeCom',
     'aliases': ('企业微信', 'wecom', 'wxwork'),
     'win_exes': ('WXWork.exe',),
     'win_paths': ('%ProgramFiles(x86)%\\WXWork\\WXWork.exe',
                   '%ProgramFiles%\\WXWork\\WXWork.exe',
                   '%LocalAppData%\\WXWork\\WXWork.exe'),
     'mac_app': 'WeCom',
     'match': ('wxwork', 'wecom', '企业微信')},
    {'label': 'Bilibili',
     'aliases': ('b站', '哔哩哔哩', 'bilibili'),
     'win_exes': ('哔哩哔哩.exe',),
     'win_paths': ('%ProgramFiles(x86)%\\bilibili\\哔哩哔哩.exe',
                   '%ProgramFiles%\\bilibili\\哔哩哔哩.exe',
                   '%LocalAppData%\\bilibili\\哔哩哔哩.exe'),
     'mac_app': 'Bilibili',
     'match': ('哔哩哔哩', 'bilibili', 'b站')},
    {
        "label": "QQ",
        "aliases": ("qq",),
        "win_exes": ("QQ.exe",),
        "win_paths": (
            r"%ProgramFiles%\Tencent\QQNT\QQ.exe",
            r"%ProgramFiles(x86)%\Tencent\QQ\Bin\QQ.exe",
        ),
        "mac_app": "QQ",
        "match": ("qq",),
    },
    {
        "label": "Settings",
        "aliases": ("settings", "系统设置", "windows设置", "设置"),
        "win_exes": ("ms-settings:",),
        "win_paths": (),
        "mac_app": "System Settings",
        "match": ("settings", "systemsettings", "设置"),
    },
    {
        "label": "Terminal",
        "aliases": ("terminal", "终端", "iterm", "powershell", "cmd", "命令提示符", "wt"),
        "win_exes": ("wt.exe", "powershell.exe", "cmd.exe"),
        "win_paths": (),
        "mac_app": "Terminal",
        "match": ("terminal", "终端", "iterm2", "windowsterminal", "powershell", "cmd"),
    },
    {
        "label": "Notes",
        "aliases": ("notes", "备忘录", "便签"),
        "win_exes": ("notepad.exe",),
        "win_paths": (),
        "mac_app": "Notes",
        "match": ("notes", "备忘录", "notepad"),
    },
    {
        "label": "Cursor",
        "aliases": ("cursor",),
        "win_exes": ("Cursor.exe",),
        "win_paths": (r"%LocalAppData%\Programs\cursor\Cursor.exe",),
        "mac_app": "Cursor",
        "match": ("cursor",),
    },
    {
        "label": "Microsoft Word",
        "aliases": ("word", "winword", "microsoft word"),
        "win_exes": ("WINWORD.EXE",),
        "win_paths": (
            r"%ProgramFiles%\Microsoft Office\root\Office16\WINWORD.EXE",
            r"%ProgramFiles(x86)%\Microsoft Office\root\Office16\WINWORD.EXE",
        ),
        "mac_app": "Microsoft Word",
        "match": ("winword", "microsoft word", "word"),
    },
    {
        "label": "Microsoft Excel",
        "aliases": ("excel", "microsoft excel"),
        "win_exes": ("EXCEL.EXE",),
        "win_paths": (
            r"%ProgramFiles%\Microsoft Office\root\Office16\EXCEL.EXE",
            r"%ProgramFiles(x86)%\Microsoft Office\root\Office16\EXCEL.EXE",
        ),
        "mac_app": "Microsoft Excel",
        "match": ("excel", "microsoft excel"),
    },
    {
        "label": "WPS Office",
        "aliases": ("wps", "wps office", "wps表格"),
        "win_exes": ("wps.exe",),
        "win_paths": (r"%LocalAppData%\Kingsoft\WPS Office\ksolaunch.exe",),
        "mac_app": "wpsoffice",
        "match": ("wps", "wpsoffice", "et", "wpp"),
    },
    {
        "label": "Feishu",
        "aliases": ("feishu", "lark", "飞书"),
        "win_exes": ("Feishu.exe", "Lark.exe"),
        "win_paths": (r"%LocalAppData%\Feishu\Feishu.exe",),
        "mac_app": "Feishu",
        "match": ("feishu", "lark", "飞书"),
    },
    {
        "label": "DingTalk",
        "aliases": ("dingtalk", "钉钉"),
        "win_exes": ("DingTalk.exe",),
        "win_paths": (r"%ProgramFiles(x86)%\DingDing\DingtalkLauncher.exe",),
        "mac_app": "DingTalk",
        "match": ("dingtalk", "钉钉"),
    },
)


_MAC_NAMES = {
    "TextEdit": ("文本编辑", "文字編輯"),
    "Finder": ("访达", "訪達"),
    "Preview": ("预览", "預覽"),
    "System Settings": ("系统设置", "系統設定", "System Preferences", "系统偏好设置"),
    "Calculator": ("计算器", "計算機"),
    "Visual Studio Code": ("Code", "VS Code"),
    "QQMusic": ("QQ音乐", "QQ Music"),
    "WeChat": ("微信", "Weixin"),
    "Terminal": ("终端", "終端機"),
    "Notes": ("备忘录", "備忘錄"),
    "Feishu": ("飞书", "Lark"),
    "DingTalk": ("钉钉",),
}


def window_matches_app(window: WindowInfo, spec: dict[str, Any]) -> bool:
    """Never use a document or browser tab title as an application identity."""
    owner = window.app.strip().casefold().removesuffix(".exe")
    return (bool(window.hwnd and window.pid and owner)
            and (window.minimized or (window.width > 0 and window.height > 0))
            and any(owner == token.casefold().removesuffix(".exe") for token in spec["match"]))


def _platform_spec(entry):
    name = entry.get("mac_app")
    if sys.platform != "darwin" or not name:
        return entry
    names = (name, *_MAC_NAMES.get(name, ()))
    return {**entry, "label": entry["label"] if name == "QQMusic" else name, "match": tuple(n.lower() for n in names)}


_EDITOR_CATALOG_LABELS = frozenset({"Notepad", "TextEdit", "Notes"})


def is_text_editor_spec(spec: dict[str, Any] | None) -> bool:
    """Return True only for catalogued plain-text editors (Notepad / TextEdit / Notes)."""
    if not isinstance(spec, dict) or spec.get("uncatalogued"):
        return False
    return (
        str(spec.get("label") or "") in _EDITOR_CATALOG_LABELS
        or str(spec.get("mac_app") or "") in _EDITOR_CATALOG_LABELS
    )


def match_catalog_app_prefix(text: str) -> tuple[str, dict[str, Any]] | None:
    """Match the longest known catalog app alias at the start of `text`.

    Prevents slicing into a longer ASCII identifier such as 'Notepad++' or 'CodeMirror'.
    """
    src = (text or "").lstrip()
    if not src:
        return None
    candidates: list[tuple[str, dict[str, Any]]] = []
    for entry in _APP_CATALOG:
        spec = _platform_spec(entry)
        names = set(entry["aliases"]) | {entry["label"]}
        if entry.get("mac_app"):
            names.add(str(entry["mac_app"]))
        if sys.platform == "darwin":
            names.update(spec.get("match", ()))
        for name in names:
            clean = str(name or "").strip()
            if clean:
                candidates.append((clean, spec))
    candidates.sort(key=lambda item: -len(item[0]))
    for alias, spec in candidates:
        parts = re.findall(r"[A-Za-z0-9]+|[^\sA-Za-z0-9]+", alias)
        if not parts:
            continue
        pattern = r"\s*".join(re.escape(part) for part in parts)
        m = re.match(pattern, src, re.I)
        if not m:
            continue
        matched = m.group(0)
        rest = src[m.end():]
        if matched and matched[-1].isascii() and matched[-1].isalnum() and rest and re.match(r"[A-Za-z0-9_+.-]", rest):
            continue
        return matched, spec
    return None


def resolve_app_spec(raw: str) -> dict[str, Any]:
    """Resolve user-provided app name (including common aliases/typos like 'chorme') to launch metadata."""
    cleaned = re.sub(r"[\s,，。！!？?]+$", "", (raw or "").strip()).strip('"\'「」《》')
    low = cleaned.lower()
    compact = re.sub(r"\s+", "", low)
    for entry in _APP_CATALOG:
        spec = _platform_spec(entry)
        aliases_compact = {re.sub(r"\s+", "", a) for a in entry["aliases"]}
        if (low in entry["aliases"] or compact in aliases_compact or low == entry["label"].lower()
                or compact == re.sub(r"\s+", "", entry["label"].lower())
                or (sys.platform == "darwin" and low in spec["match"])):
            return spec
    if low.isascii() and len(low) >= 4:
        import difflib
        alias_map = {a: entry for entry in _APP_CATALOG for a in entry["aliases"] if a.isascii() and len(a) >= 4}
        close = difflib.get_close_matches(low, list(alias_map.keys()), n=1, cutoff=0.78)
        if close:
            return _platform_spec(alias_map[close[0]])
    return {
        "label": cleaned or "Application",
        "uncatalogued": True,
        "aliases": (low,),
        "win_exes": (cleaned, f"{cleaned}.exe") if cleaned and not low.endswith(".exe") else ((cleaned,) if cleaned else ()),
        "win_paths": (),
        "mac_app": cleaned,
        "match": (low,) if low else (),
    }
