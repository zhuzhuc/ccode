"""Read-only, bounded checks. A receipt contains no field text or input payload."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import re
import time
from typing import Any, Literal

CHECK_SECONDS = 2.4

CanonicalErrorCategory = Literal[
    "permission_missing",
    "target_closed",
    "model_offline",
    "quota_limit",
    "action_unconfirmed",
]

CANONICAL_ERROR_CATEGORIES: tuple[CanonicalErrorCategory, ...] = (
    "permission_missing",
    "target_closed",
    "model_offline",
    "quota_limit",
    "action_unconfirmed",
)

_PRIMARY_NEXT_STEP: dict[CanonicalErrorCategory, dict[str, str]] = {
    "permission_missing": {
        "action": "open_permissions",
        "label": "检查并开启系统权限",
        "detail": "请打开系统隐私设置确认辅助功能与屏幕录制权限，授权后再继续。",
    },
    "target_closed": {
        "action": "reselect_window",
        "label": "重新选择或打开目标窗口",
        "detail": "原授权窗口已关闭或身份变化，请刷新窗口列表并重新授权目标窗口。",
    },
    "model_offline": {
        "action": "switch_model",
        "label": "检查模型连接或切换模型",
        "detail": "当前模型不可达、未登录或不支持所需能力，请检查连接或切换可用模型。",
    },
    "quota_limit": {
        "action": "switch_account",
        "label": "切换账号或等待额度恢复",
        "detail": "模型请求达到速率或额度上限，请切换账号/模型或稍后重试。",
    },
    "action_unconfirmed": {
        "action": "recheck_state",
        "label": "重新核对窗口状态（不重放）",
        "detail": "操作结果尚未确认或中断，请只读核对当前窗口状态，切勿重复执行。",
    },
}

_QUOTA_RE = re.compile(r"429|quota|rate[\s_-]*limit|too many requests|额度|速率|限流|配额", re.I)
_MODEL_OFFLINE_RE = re.compile(
    r"offline|connection\s*refused|unreachable|connect\s*error|dns|未登录|未接入|"
    r"选择模型|模型连接|服务连接|不支持图片|不接受图像|模型规划|模型.*不可用|模型.*失败|账号和模型授权",
    re.I,
)
_TARGET_CLOSED_RE = re.compile(
    r"已关闭|找不到原窗口|未找到目标窗口|窗口已更换|身份发生变化|身份已变化|窗口身份|"
    r"尚未授权|重新授权窗口|目标窗口或标题已改变|target\s*closed|window\s*closed",
    re.I,
)
_PERMISSION_RE = re.compile(
    r"屏幕录制|辅助功能|assistive|tcc|uac|uipi|系统权限|权限不足|缺少.*权限|permission\s*denied|"
    r"screen\s*recording|accessibility.*denied|没有.*权限",
    re.I,
)
_UNCONFIRMED_RE = re.compile(
    r"待确认|核对结果|未验证到操作结果|不会重复|未重复|操作未确认|失焦|遮挡|超时|timeout|timed?\s*out|"
    r"手动接管|已暂停|已停止|unconfirmed",
    re.I,
)


def classify_computer_error(
    message: str = "",
    *,
    state: str = "",
    status_code: int | None = None,
    permissions: dict[str, Any] | None = None,
    pending_action: bool = False,
    recovery_kind: str = "",
) -> dict[str, Any] | None:
    """CU-16: Map any Computer Use failure into one of 5 canonical categories with strictly ONE primary next_step."""
    msg = (message or "").strip()
    st = (state or "").strip().lower()
    rk = (recovery_kind or "").strip().lower()
    perms = permissions if isinstance(permissions, dict) else {}

    category: CanonicalErrorCategory | None = None

    if status_code == 429 or _QUOTA_RE.search(msg):
        category = "quota_limit"
    elif (
        status_code in {401, 403, 415, 502, 503, 504}
        or rk in {"switch_vision_model", "switch_model"}
        or _MODEL_OFFLINE_RE.search(msg)
    ):
        category = "model_offline"
    elif st in {"paused_window_closed", "paused_identity_change"} or _TARGET_CLOSED_RE.search(msg):
        category = "target_closed"
    elif (
        perms.get("accessibility") is False
        or perms.get("screen_recording") is False
        or (perms.get("all_granted") is False and perms.get("supported") is not False)
        or _PERMISSION_RE.search(msg)
    ):
        category = "permission_missing"
    elif (
        pending_action
        or st in {"paused", "paused_focus_lost", "paused_user_takeover", "awaiting_user_auth", "emergency_stopped"}
        or _UNCONFIRMED_RE.search(msg)
    ):
        category = "action_unconfirmed"
    elif msg:
        category = "action_unconfirmed"

    if category is None:
        return None

    default_msg = {
        "permission_missing": "缺少系统辅助功能或屏幕录制权限，无法继续桌面控制。",
        "target_closed": "已授权目标窗口已关闭或身份变化，任务已暂停。",
        "model_offline": "模型通道离线、未授权或不支持当前识别方式。",
        "quota_limit": "模型请求触发速率或额度限制，桌面任务已停止。",
        "action_unconfirmed": "操作结果尚未确认，请先只读核对窗口状态。",
    }[category]

    return {
        "category": category,
        "message": (msg or default_msg)[:280],
        "next_step": dict(_PRIMARY_NEXT_STEP[category]),
    }


def canonical_error_category(
    message: str = "",
    *,
    succeeded: bool = False,
    state: str = "",
    status_code: int | None = None,
    permissions: dict[str, Any] | None = None,
    pending_action: bool = False,
    recovery_kind: str = "",
) -> str:
    if succeeded:
        return "none"
    classified = classify_computer_error(
        message,
        state=state,
        status_code=status_code,
        permissions=permissions,
        pending_action=pending_action,
        recovery_kind=recovery_kind,
    )
    return classified["category"] if classified else "action_unconfirmed"


def digest(value):
    return sha256(value.replace("\r\n", "\n").replace("\r", "\n").encode()).digest()


def geometry(win):
    return win.identity_fingerprint(), win.display_id, win.x, win.y, win.width, win.height


def _calculator_display(controls):
    return {c.control_id: digest(c.name + "\0" + c.value) for c in controls
            if c.visible and not c.sensitive and c.control_id in
            {"display-CalculatorResults", "display-CalculatorExpression"}}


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
    playback: tuple = ()
    calculator: tuple = ()
    value_candidates: tuple = ()
    editor_dirty_title: bool = False

    @classmethod
    def before(cls, action, win, controls, ctrl, *, text="", delta=0):
        playback = ()
        editor_dirty_title = False
        if action == "type_text" and win is not None:
            from .adapter import is_text_editor_spec, resolve_app_spec, window_matches_app
            spec = resolve_app_spec((win.app or "").strip().removesuffix(".exe"))
            editor_dirty_title = bool(is_text_editor_spec(spec) and window_matches_app(win, spec))
        if action == "click" and ctrl and ctrl.role.lower().endswith("button"):
            from .adapter import resolve_app_spec, window_matches_app
            opposite = {"play": "pause", "pause": "play", "播放": "暂停", "暂停": "播放"}.get(
                (ctrl.name or "").strip().casefold())
            if opposite:
                spec = resolve_app_spec(win.app.removesuffix(".exe"))
                if spec.get("dynamic_title") and window_matches_app(win, spec):
                    playback = (ctrl.role, ctrl.center(), opposite)
        calculator = ()
        if (action == "click" and ctrl and ctrl.role.lower().endswith("button")
                and win.app.casefold() == "calculatorapp.exe"):
            calculator = tuple(_calculator_display(controls).items())
        expected_value = b""
        value_candidates: tuple[bytes, ...] = ()
        if ctrl:
            full = ((ctrl.value or "") + text).replace("\r\n", "\n").replace("\r", "\n")
            expected_value = digest(full)
            if action == "type_text" and (len(full) > 120 or "\n" in full):
                full_crlf = full.replace("\n", "\r\n")
                # UIA / AX readbacks cap control values at 120 chars and may trim trailing newlines
                # or count CRLF as two characters; store only SHA-256 digests, never raw text.
                cands = [
                    expected_value,
                    digest(full.rstrip("\n")),
                    digest(full[:120]),
                    digest(full[:120].rstrip("\n")),
                    digest(full_crlf[:120]),
                    digest(full_crlf[:120].rstrip("\r\n")),
                ]
                value_candidates = tuple(dict.fromkeys(cands))
        return cls(action, geometry(win), digest(win.title), ctrl.control_id if ctrl else "",
                   expected_value, bool(ctrl and ctrl.focused),
                   ctrl.scroll_y if ctrl else 0, delta,
                   tuple((c.control_id, c.y) for c in controls if c.visible), playback, calculator,
                   value_candidates, editor_dirty_title)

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
        # Starting playback can update the track title and button together.
        # A changed title alone is never evidence of a successful click.
        if (self.playback and control and control.visible and control.enabled
                and (control.role, control.center(), (control.name or "").strip().casefold()) == self.playback):
            return "verified", self.offset
        if self.playback:
            # Focus and tooltip changes alone are not transport state changes.
            return "unchanged", self.offset
        if digest(win.title) != self.title:
            # Plain-text editors (e.g. Windows Notepad) prepend "*" or update an untitled tab title
            # immediately upon text insertion. Accept only when the exact control digest matches.
            if not (
                self.action == "type_text"
                and self.editor_dirty_title
                and control is not None
                and control.visible
                and digest(control.value or "") in (self.value_candidates or (self.value,))
            ):
                return "window_changed", self.offset
        if self.control and (not control or not control.visible):
            return "missing", self.offset
        if self.action == "click":
            if self.calculator and control.enabled:
                display = _calculator_display(controls)
                previous = dict(self.calculator)
                # The expression row is hidden before the first binary operator.
                # Require the same results row to still exist when it appears.
                if ("display-CalculatorResults" in previous and "display-CalculatorResults" in display
                        and "display-CalculatorExpression" not in previous
                        and "display-CalculatorExpression" in display):
                    return "verified", self.offset
                if any(key in display and display[key] != value for key, value in self.calculator):
                    return "verified", self.offset
            if not control.enabled or self.focused != control.focused or digest(control.value or "") != self.value:
                return "verified", self.offset
        elif self.action == "type_text":
            actual = digest(control.value or "")
            expected = self.value_candidates or (self.value,)
            if actual in expected:
                return "verified", self.offset
        elif self.action == "hotkey":
            if control and (self.focused != control.focused or digest(control.value or "") != self.value):
                return "verified", self.offset
            current_vis = tuple((c.control_id, c.y) for c in controls if c.visible)
            if current_vis != self.visible:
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
