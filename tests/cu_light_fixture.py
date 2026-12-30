"""Zero-heavy-dependency deterministic Computer Use fixtures for cold-start benchmarks & tests.

Deliberately avoids importing pytest, fitz/PyMuPDF, pydantic, httpx, fastapi, or ccode.web so
cold-start latency measurements reflect real Computer Use startup cost rather than test harness weight.
"""
from __future__ import annotations

import struct
import time
import zlib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ccode.computer_use.adapter import AppInfo, DisplayInfo, OCRBlock, UIControl, WindowInfo

CID = "auto-test"


@dataclass
class LightChatRequest:
    """Minimal ChatRequest-compatible dataclass with zero Pydantic/FastAPI overhead."""

    message: str = "点击保存按钮"
    conversation_id: str | None = CID
    mode: str = "agent"
    sandbox_mode: str | None = "computer_use"
    stream: bool = True
    use_tools: bool = True
    provider: str = "ollama"
    model: str = "gemma3:1b"
    ollama_url: str = "http://127.0.0.1:11434"
    api_key: str = ""
    file_id: str | None = None
    office_files: list[str] = field(default_factory=list)
    media_ids: list[str] = field(default_factory=list)
    approved_app: str | None = None
    resume_task_id: str | None = None
    resume_digest: str | None = None
    folder_path: str | None = None
    computer_images: bool = False
    browser_open: bool = False
    deep_think: bool = False
    reasoning_effort: str = "medium"
    codex_effort: str | None = None
    max_output_tokens: int | None = None
    target: str | None = None
    context_share: str = "private"
    clear_replies: bool = False

    def model_copy(self, *, update: dict[str, Any] | None = None) -> "LightChatRequest":
        return replace(self, **(update or {}))


def request(message: str = "点击保存按钮", **kw: Any) -> LightChatRequest:
    return LightChatRequest(conversation_id=CID, message=message, sandbox_mode="computer_use", stream=True, **kw)


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)


def make_light_png(path: Path, width: int = 320, height: int = 200) -> Path:
    """Write a valid RGB PNG using only Python stdlib (no fitz/PIL required)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    # Solid white scanlines (filter byte 0 + RGB 255,255,255 per pixel)
    row = b"\x00" + (b"\xff\xff\xff" * width)
    raw = row * height
    idat = zlib.compress(raw, level=1)
    png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")
    path.write_bytes(png)
    return path


class FakeDesktopAdapter:
    """Deterministic desktop harness with zero heavy test dependencies."""

    def __init__(self) -> None:
        self.displays = [
            DisplayInfo("d1", "Built-in Retina", 0.0, 0.0, 1440.0, 900.0, 2.0, True),
            DisplayInfo("d2", "External 4K", -1920.0, 0.0, 1920.0, 1080.0, 1.5, False),
        ]
        self.apps = [
            AppInfo("TextEdit", 1001, "com.apple.TextEdit", active=True),
            AppInfo("Safari", 1002, "com.apple.Safari", active=False),
        ]
        self.windows = [
            WindowInfo(101, 1001, "TextEdit", "Draft.txt", 100.0, 100.0, 640.0, 400.0, active=True),
            WindowInfo(202, 1002, "Safari", "Docs Portal", 200.0, 120.0, 900.0, 600.0, active=False),
        ]
        self.controls: dict[int, list[UIControl]] = {
            101: [
                UIControl("btn-save", "AXButton", "Save", value="", x=140, y=140, width=80, height=30, focused=False, enabled=True),
                UIControl("txt-note", "AXTextField", "Notes", value="hello", x=140, y=200, width=220, height=30, focused=True, enabled=True),
                UIControl("txt-pass", "AXSecureTextField", "Password", value="s3cr3t", x=140, y=250, width=220, height=30, focused=False, enabled=True, sensitive=True),
                UIControl("scroll-main", "AXScrollArea", "Document", x=110, y=110, width=600, height=360, scrollable=True, scroll_y=0.0, scroll_max_y=1200.0),
            ],
            202: [
                UIControl("web-btn", "AXButton", "Export Report", x=240, y=180, width=120, height=32, enabled=True),
                UIControl("web-text", "AXStaticText", "Summary", value="Q4 Revenue +18%", x=240, y=230, width=300, height=24),
                UIControl("web-otp", "AXTextField", "Verification Code", value="123456", x=240, y=270, width=120, height=24, sensitive=True),
            ],
        }
        self.click_calls: list[tuple[float, float]] = []
        self.type_calls: list[str] = []
        self.scroll_calls: list[int] = []
        self.drag_calls: list[tuple[float, float, float, float]] = []

    def platform_capabilities(self):
        return {"platform": "mock", "c01_apps": "mock", "c02_windows": "mock", "c03_capture": "mock", "c04_controls": "mock", "c05_ocr": "mock", "c06_displays": "mock"}

    def system_permissions(self):
        return {"platform": "mock", "accessibility": True, "screen_recording": True}

    def list_displays(self):
        return list(self.displays)

    def list_apps(self):
        return list(self.apps)

    def list_windows(self, query: str = ""):
        q = (query or "").strip().lower()
        return [w for w in self.windows if not q or q in w.app.lower() or q in w.title.lower()]

    def focus_window(self, hwnd: int) -> bool:
        found = False
        for w in self.windows:
            w.active = (w.hwnd == hwnd)
            if w.active:
                found = True
        return found

    def capture_window(self, hwnd: int, dest_dir: Path) -> Path:
        return make_light_png(dest_dir / f"raw_{hwnd}_{time.time_ns()}.png", width=640, height=400)

    def inspect_controls(self, hwnd: int):
        return [UIControl(**{k: getattr(c, k) for k in UIControl.__slots__}) for c in self.controls.get(hwnd, [])]

    def ocr_image(self, image_path: Path):
        return [
            OCRBlock("Public Header", 0.99, 20, 24, 140, 22, sensitive=False),
            OCRBlock("Password: secret-value", 0.98, 20, 84, 210, 24, sensitive=True),
        ]

    def click(self, x: float, y: float, *, button: str = "left", double: bool = False) -> bool:
        self.click_calls.append((x, y))
        for ctrls in self.controls.values():
            for c in ctrls:
                if c.x <= x <= c.x + c.width and c.y <= y <= c.y + c.height:
                    c.focused = True
                    c.value = (c.value or "") + "[clicked]"
        return True

    def type_text(self, text: str) -> bool:
        self.type_calls.append(text)
        for ctrls in self.controls.values():
            for c in ctrls:
                if c.focused and not c.sensitive:
                    c.value += text
        return True

    def scroll(self, x: float, y: float, delta_y: int) -> bool:
        self.scroll_calls.append(delta_y)
        for ctrls in self.controls.values():
            for c in ctrls:
                if c.scrollable:
                    c.scroll_y = max(0.0, min(c.scroll_max_y, c.scroll_y + abs(delta_y)))
        return True

    def drag_drop(self, src_x: float, src_y: float, dst_x: float, dst_y: float) -> bool:
        self.drag_calls.append((src_x, src_y, dst_x, dst_y))
        return True
