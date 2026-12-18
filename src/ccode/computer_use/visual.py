"""Window-local geometry and visual evidence. No desktop capture or input here."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

from .adapter import ScreenshotRecord, WindowInfo
from .planner import VisualClick


def geometry(window: WindowInfo):
    return (window.identity_fingerprint(), window.title, window.x, window.y, window.width, window.height)


@dataclass(frozen=True)
class VisualTarget:
    shot: ScreenshotRecord
    window: tuple
    x: int
    y: int
    screen_x: int
    screen_y: int

    def marker(self):
        return {"shot_id": self.shot.shot_id, "x": self.x, "y": self.y}

    def check_frame(self, frame: ScreenshotRecord):
        if (frame.hwnd != self.shot.hwnd or frame.conversation_id != self.shot.conversation_id
                or (frame.width, frame.height) != (self.shot.width, self.shot.height)):
            raise ValueError("窗口或截图尺寸已改变。")
        px, py = self.x * frame.width / 1000, self.y * frame.height / 1000
        if any(left - 5 <= px <= left + width + 5 and top - 5 <= py <= top + height + 5
               for left, top, width, height in frame.masks):
            raise ValueError("点击位置接近隐私遮挡区。")


def locate(window: WindowInfo, frame: ScreenshotRecord, decision: VisualClick) -> VisualTarget:
    if window.hwnd != frame.hwnd or window.minimized or not window.active:
        raise ValueError("请先确认目标窗口位于前台。")
    if not all(isfinite(n) and n > 0 for n in (window.width, window.height, frame.width, frame.height)):
        raise ValueError("无效的窗口尺寸。")
    if abs((frame.width / window.width) / (frame.height / window.height) - 1) > .02:
        raise ValueError("窗口与截图比例不一致。")
    # UI Automation uses physical screen units on Windows, AX uses points on macOS.
    # Map each axis from the actual captured rectangle, including negative screen origins.
    x = round(window.x + window.width * decision.x / 1000)
    y = round(window.y + window.height * decision.y / 1000)
    if not (window.x + 3 <= x < window.x + window.width - 3 and
            window.y + 3 <= y < window.y + window.height - 3):
        raise ValueError("点击位置过于接近窗口边缘。")
    target = VisualTarget(frame, geometry(window), decision.x, decision.y, x, y)
    target.check_frame(frame)
    return target


def difference(before: ScreenshotRecord, after: ScreenshotRecord, target: VisualTarget) -> tuple[int, int]:
    """Count visibly changed pixels in a bounded thumbnail and around the approved target."""
    import fitz
    if (before.width, before.height) != (after.width, after.height):
        raise ValueError("截图尺寸已改变。")

    def pixels(record):
        pix = fitz.Pixmap(str(record.path))
        if pix.alpha:
            pix = fitz.Pixmap(pix, 0)
        if pix.n != 3:
            pix = fitz.Pixmap(fitz.csRGB, pix)
        while max(pix.width, pix.height) > 400:
            pix.shrink(1)
        return pix.width, pix.height, pix.samples

    width, height, first = pixels(before)
    _, _, second = pixels(after)
    center_x, center_y = width * target.x // 1000, height * target.y // 1000
    total = local = 0
    for i in range(0, len(first), 3):
        if (abs(first[i] - second[i]) + abs(first[i+1] - second[i+1]) +
                abs(first[i+2] - second[i+2])) < 72:
            continue
        total += 1
        y, x = divmod(i // 3, width)
        if abs(x - center_x) <= 16 and abs(y - center_y) <= 16:
            local += 1
    return total, local
