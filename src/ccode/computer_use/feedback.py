"""Read-only, bounded checks. A receipt contains no field text or input payload."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import time

CHECK_SECONDS = 2.4


def digest(value):
    return sha256(value.replace("\r\n", "\n").encode()).digest()


def geometry(win):
    return win.identity_fingerprint(), win.display_id, win.x, win.y, win.width, win.height


@dataclass(frozen=True)
class Receipt:
    action: str
    window: tuple
    title: bytes
    control: str
    value: bytes
    focused: bool
    offset: float
    delta: int
    visible: tuple

    @classmethod
    def before(cls, action, win, controls, ctrl, *, text="", delta=0):
        return cls(action, geometry(win), digest(win.title), ctrl.control_id if ctrl else "",
                   digest((ctrl.value or "") + text) if ctrl else b"", bool(ctrl and ctrl.focused),
                   ctrl.scroll_y if ctrl else 0, delta,
                   tuple((c.control_id, c.y) for c in controls if c.visible))

    def observe(self, adapter):
        win = next((w for w in adapter.list_windows() if geometry(w) == self.window), None)
        if not win or win.minimized:
            return "window_changed", self.offset
        return self.compare(adapter.inspect_controls(win.hwnd), win)

    def compare(self, controls, win):
        if geometry(win) != self.window:
            return "window_changed", self.offset
        if not controls:
            return "loading", self.offset
        matches = [c for c in controls if c.control_id == self.control]
        if len(matches) > 1:
            return "ambiguous", self.offset
        control = matches[0] if matches else None
        if control and control.sensitive:
            return "sensitive", self.offset
        if self.action == "click":
            if (digest(win.title) != self.title or not control or not control.enabled
                    or self.focused != control.focused or digest(control.value or "") != self.value):
                return "verified", self.offset
        elif digest(win.title) != self.title:
            return "window_changed", self.offset
        elif self.control and not control:
            return "missing", self.offset
        elif self.action == "type_text":
            if digest(control.value or "") == self.value:
                return "verified", self.offset
        elif control and control.scroll_y != self.offset:
            direction = (control.scroll_y - self.offset) * self.delta
            return ("verified" if direction < 0 else "wrong_direction"), control.scroll_y
        elif not control or not control.scroll_max_y:
            old = dict(self.visible)
            shifts = [(c.y - old[c.control_id]) * self.delta for c in controls
                      if c.visible and c.control_id in old and c.y != old[c.control_id]]
            if shifts and min(shifts) > 0:
                return "verified", self.offset
        return "unchanged", self.offset

    def wait(self, adapter, valid):
        deadline = time.monotonic() + CHECK_SECONDS
        delay = .04
        while valid():
            try:
                status, offset = self.observe(adapter)
            except Exception:
                status, offset = "observation_failed", self.offset
            if status not in {"unchanged", "loading", "observation_failed", "missing"} or time.monotonic() >= deadline:
                return (status, offset) if valid() else ("cancelled", self.offset)
            time.sleep(min(delay, max(0, deadline - time.monotonic())))
            delay = min(.2, delay * 2)
        return "cancelled", self.offset
