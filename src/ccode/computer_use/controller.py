"""C07-C20 Computer Use Execution Controller, Office/Browser Workflows, Guards, Verification & Timeline."""
from __future__ import annotations

import shutil
import threading
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal

from ccode.computer_use.feedback import Receipt, classify_computer_error
from ccode.computer_use.adapter import (
    DesktopAdapter,
    DisplayInfo,
    PrivacyScreenshotManager,
    SystemDesktopAdapter,
    UIControl,
    WindowInfo,
    find_display_for_point,
    is_sensitive_control,
    logical_to_physical,
    resolve_app_spec,
    screen_to_window_relative,
    window_matches_app,
    window_relative_to_screen,
)
from ccode.computer_use.safety import (
    ApprovalDecisionKind,
    ApprovalGate,
    ComputerApprovalCard,
    classify_action_risk,
    normalize_hotkey_keys,
)

SessionExecutionState = Literal[
    "idle",
    "running",
    "paused",
    "paused_identity_change",
    "paused_focus_lost",
    "paused_window_closed",
    "paused_user_takeover",
    "awaiting_user_auth",
    "emergency_stopped",
]


@dataclass(slots=True)
class TimelineEntry:
    """C20: Structured action timeline entry with target, timing, verification, and failure reason."""
    step_id: str
    ts: float
    conversation_id: str
    action: str
    target: str
    app: str = ""
    hwnd: int = 0
    status: Literal["ok", "failed", "blocked", "paused", "awaiting_approval", "handoff_user"] = "ok"
    verified: bool = False
    verification_detail: str = ""
    duration_ms: int = 0
    failure_reason: str = ""
    screenshot_id: str | None = None
    approval_token: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ComputerSession:
    conversation_id: str
    generation: int = 0
    checkpoint: Any = field(default=None, repr=False)
    owner: str = ""
    metrics: dict = field(default_factory=dict)
    frame_seq: int = 0
    task_active: bool = False
    state: SessionExecutionState = "idle"
    authorized_app: str = ""
    authorized_hwnd: int = 0
    authorized_pid: int = 0
    authorized_title: str = ""
    identity_fingerprint: str = ""
    last_foreground_fingerprint: str = ""
    last_verified_at: float | None = None
    pause_reason: str = ""
    last_error: dict[str, Any] | None = None
    last_cursor: dict[str, Any] | None = None
    cursor_seq: int = 0
    timeline: list[TimelineEntry] = field(default_factory=list)
    updated_at: float = field(default_factory=time.time)

    def revoke_window(self) -> None:
        """Invalidate in-flight work and drop all live window data, not the audit trail."""
        self.generation += 1
        self.task_active = False
        self.checkpoint = self.last_cursor = self.last_verified_at = None
        self.owner = self.authorized_app = self.authorized_title = ""
        self.authorized_hwnd = self.authorized_pid = 0
        self.identity_fingerprint = self.last_foreground_fingerprint = ""

    def to_dict(self) -> dict[str, Any]:
        if self.checkpoint and self.checkpoint.expires <= time.monotonic():
            self.checkpoint = None
        return {
            "conversation_id": self.conversation_id,
            "state": self.state,
            "task_active": self.task_active,
            "generation": self.generation,
            "metrics": dict(self.metrics),
            "checkpoint": self.checkpoint.public() if self.checkpoint and not self.task_active else None,
            "authorized_app": self.authorized_app,
            "authorized_hwnd": self.authorized_hwnd,
            "authorized_pid": self.authorized_pid,
            "authorized_title": self.authorized_title,
            "identity_fingerprint": self.identity_fingerprint,
            "pause_reason": self.pause_reason,
            "last_verified_at": self.last_verified_at,
            "cursor": dict(self.last_cursor) if self.last_cursor else None,
            "timeline_count": len(self.timeline),
            "updated_at": self.updated_at,
        }


class ComputerUseController:
    """Controlled Computer Use coordinator implementing C01-C20 with strict safety & verification."""

    def __init__(
        self,
        *,
        base_dir: Path,
        sandbox: Any | None = None,
        adapter: DesktopAdapter | None = None,
        approval_timeout_s: float = 90.0,
        max_screenshots: int = 10,
        screenshot_retention_s: float = 300.0,
    ) -> None:
        self.base_dir = Path(base_dir)
        self.sandbox = sandbox
        self.adapter: DesktopAdapter = adapter or SystemDesktopAdapter()
        self.screenshots = PrivacyScreenshotManager(
            self.base_dir / "_computer_screenshots",
            max_retained=max_screenshots,
            retention_seconds=screenshot_retention_s,
        )
        self.approvals = ApprovalGate(default_timeout_s=approval_timeout_s)
        self._sessions: dict[str, ComputerSession] = {}
        self._emergency_stopped_global: bool = False
        self._emergency_stopped_at: float | None = None
        # CU-18: TTL cache for OS permission probes + throttled screenshot pruning on polling
        self._perm_cache: dict[str, Any] | None = None
        self._perm_cache_at: float = 0.0
        self._perm_cache_ttl_s: float = 5.0
        self._perm_lock = threading.Lock()
        self._last_prune_at: float = 0.0
        self._prune_interval_s: float = 1.0

    def is_emergency_stopped(self) -> bool:
        return bool(self._emergency_stopped_global)

    def invalidate_permissions_cache(self) -> None:
        with self._perm_lock:
            self._perm_cache = None
            self._perm_cache_at = 0.0

    def get_system_permissions(self, *, force_refresh: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if not force_refresh:
            with self._perm_lock:
                if self._perm_cache is not None and (now - self._perm_cache_at) < self._perm_cache_ttl_s:
                    return dict(self._perm_cache)
        perms = dict(self.adapter.system_permissions() or {})
        with self._perm_lock:
            self._perm_cache = dict(perms)
            self._perm_cache_at = time.monotonic()
        return perms

    def recheck_state(self, conversation_id: str) -> dict[str, Any]:
        """CU-16: Read-only reconnect state recheck — verifies permissions and window presence, NEVER replays actions."""
        sess = self._session(conversation_id)
        perms = self.get_system_permissions(force_refresh=True)
        perms_ok = not (
            perms.get("accessibility") is False
            or perms.get("screen_recording") is False
            or (perms.get("all_granted") is False and perms.get("supported") is not False)
        )
        window_present: bool | None = None
        if sess.authorized_hwnd:
            windows = self.adapter.list_windows()
            win = next((w for w in windows if w.hwnd == sess.authorized_hwnd), None)
            if win is not None:
                if win.identity_fingerprint() != sess.identity_fingerprint:
                    window_present = False
                    sess.state = "paused_identity_change"
                    sess.pause_reason = f"重连核对发现窗口身份变化（原 {sess.identity_fingerprint} → 现 {win.identity_fingerprint()}），未重放操作。"
                    sess.last_error = classify_computer_error(sess.pause_reason, state=sess.state, permissions=perms)
                else:
                    window_present = True
            else:
                probe = getattr(self.adapter, "window_present", None)
                present = probe(sess.authorized_hwnd, sess.authorized_pid) if callable(probe) else False
                window_present = bool(present) if present is not None else None
                if present is False:
                    sess.state = "paused_window_closed"
                    sess.pause_reason = f"重连核对发现已授权窗口 {sess.authorized_app}#{sess.authorized_hwnd} 已关闭，未重放操作。"
                    sess.last_error = classify_computer_error(sess.pause_reason, state=sess.state, permissions=perms)
                else:
                    sess.state = "paused_focus_lost"
                    sess.pause_reason = "授权窗口暂不可见，请恢复该窗口后手动继续，未重放操作。"
                    sess.last_error = classify_computer_error(sess.pause_reason, state=sess.state, permissions=perms)

        if not perms_ok:
            sess.last_error = classify_computer_error("", state=sess.state, permissions=perms)
        elif sess.checkpoint and (sess.checkpoint.pending_action or sess.checkpoint.receipt):
            sess.last_error = classify_computer_error(
                "上一步操作结果待确认，请重新核对窗口状态。未重复操作。",
                state=sess.state,
                pending_action=True,
            )
        elif window_present is True and sess.state == "running":
            if sess.last_error and sess.last_error.get("category") in {"permission_missing", "target_closed"}:
                sess.last_error = None

        return {
            "checked_at": time.time(),
            "permissions_ok": perms_ok,
            "window_present": window_present,
            "replayed": False,
        }

    def _session(self, conversation_id: str) -> ComputerSession:
        cid = conversation_id or "default"
        sess = self._sessions.get(cid)
        if sess is None:
            sess = ComputerSession(conversation_id=cid)
            self._sessions[cid] = sess
        return sess

    def _audit(self, conversation_id: str, *, event_type: str, action: str, decision: str, target: str = "", reason: str = "", details: dict[str, Any] | None = None) -> None:
        if self.sandbox is None:
            return
        try:
            self.sandbox.audit.record(
                conversation_id=conversation_id,
                event_type=event_type,
                category="computer_use",
                action=action,
                decision=decision,
                target=target,
                mode=self.sandbox.get_mode(conversation_id),
                reason=reason,
                details=details or {},
            )
        except Exception:
            pass

    def _record_step(
        self,
        sess: ComputerSession,
        *,
        action: str,
        target: str,
        status: Literal["ok", "failed", "blocked", "paused", "awaiting_approval", "handoff_user"],
        started: float,
        verified: bool = False,
        verification_detail: str = "",
        failure_reason: str = "",
        screenshot_id: str | None = None,
        approval_token: str | None = None,
    ) -> TimelineEntry:
        dur_ms = max(0, int(round((time.monotonic() - started) * 1000)))
        entry = TimelineEntry(
            step_id=uuid.uuid4().hex[:10],
            ts=time.time(),
            conversation_id=sess.conversation_id,
            action=action,
            target=target,
            app=sess.authorized_app,
            hwnd=sess.authorized_hwnd,
            status=status,
            verified=verified,
            verification_detail=verification_detail,
            duration_ms=dur_ms,
            failure_reason=failure_reason,
            screenshot_id=screenshot_id,
            approval_token=approval_token,
        )
        sess.timeline.append(entry)
        if len(sess.timeline) > 200:
            del sess.timeline[: len(sess.timeline) - 200]
        sess.updated_at = time.time()
        if verified:
            sess.last_verified_at = sess.updated_at
        self._audit(
            sess.conversation_id,
            event_type="operation" if status == "ok" else "denial",
            action=action,
            decision=status,
            target=target,
            reason=failure_reason or verification_detail,
            details={"verified": verified, "duration_ms": dur_ms, "hwnd": sess.authorized_hwnd, "app": sess.authorized_app},
        )
        return entry

    def _record_cursor(
        self,
        sess: ComputerSession,
        win: WindowInfo | None,
        x: float,
        y: float,
        *,
        action: str,
        label: str = "",
    ) -> dict[str, Any]:
        w = float(getattr(win, "width", 0) or 0) if win is not None else 0.0
        h = float(getattr(win, "height", 0) or 0) if win is not None else 0.0
        wx = float(getattr(win, "x", 0) or 0) if win is not None else 0.0
        wy = float(getattr(win, "y", 0) or 0) if win is not None else 0.0
        rel_x = max(0.0, min(1.0, (float(x) - wx) / w)) if w > 0 else 0.5
        rel_y = max(0.0, min(1.0, (float(y) - wy) / h)) if h > 0 else 0.5
        sess.cursor_seq += 1
        now = time.time()
        payload = {
            "x": round(float(x), 1),
            "y": round(float(y), 1),
            "rel_x": round(rel_x, 4),
            "rel_y": round(rel_y, 4),
            "action": str(action or "move"),
            "label": str(label or "")[:80],
            "seq": sess.cursor_seq,
            "ts": now,
        }
        sess.last_cursor = payload
        sess.updated_at = now
        return payload

    def _check_sandbox_ready(self, conversation_id: str, action: str) -> None:
        if self.sandbox is not None and self.sandbox.is_fail_closed:
            self.sandbox.assert_restricted_allowed(conversation_id=conversation_id, action=f"computer:{action}")

    # ─── C01, C02, C04, C05, C06 Discovery ───────────────────────────────────

    def list_apps(self) -> list[dict[str, Any]]:
        return [a.to_dict() for a in self.adapter.list_apps()]

    def list_windows(self, query: str = "") -> list[dict[str, Any]]:
        return [w.to_dict() for w in self.adapter.list_windows(query)]

    def list_displays(self) -> list[dict[str, Any]]:
        return [d.to_dict() for d in self.adapter.list_displays()]

    def inspect_controls(self, conversation_id: str, hwnd: int | None = None) -> list[dict[str, Any]]:
        sess = self._session(conversation_id)
        target_hwnd = int(hwnd or sess.authorized_hwnd)
        if not target_hwnd or target_hwnd != sess.authorized_hwnd:
            return []
        win, error = self._verify_authorized_window(sess, require_focused=False)
        if error or win is None:
            return []
        return [c.to_dict() for c in self.adapter.inspect_controls(target_hwnd)]

    def ocr_screenshot(self, shot_id: str) -> list[dict[str, Any]]:
        rec = self.screenshots.get(shot_id)
        if rec is None:
            raise KeyError("截图不存在或已过期。")
        return [b.to_dict() for b in self.adapter.ocr_image(rec.path)]

    # ─── C03 + C19 Privacy-Redacted Window Capture ───────────────────────────

    def capture_preview(self, conversation_id: str, *, hwnd: int | None = None,
                        recheck=None) -> dict[str, Any]:
        self._check_sandbox_ready(conversation_id, "capture_preview")
        sess = self._session(conversation_id)
        target_hwnd = int(hwnd or sess.authorized_hwnd)
        if not target_hwnd:
            raise ValueError("尚未指定授权窗口。")
        if target_hwnd != sess.authorized_hwnd:
            raise PermissionError("只能截取已授权的窗口。")
        win, error = self._verify_authorized_window(sess, require_focused=False, recheck=recheck)
        if error or win is None or win.minimized:
            raise RuntimeError(error or "请先恢复最小化的窗口。")
        generation = sess.generation
        sess.frame_seq += 1
        sequence = sess.frame_seq

        # A newly opened Cocoa window can still be resizing on its first frame.
        # Wait only for that frame; never relax the post-capture identity/bounds check.
        if sys.platform == "darwin" and sequence == 1 and isinstance(self.adapter, SystemDesktopAdapter):
            for _ in range(3):
                time.sleep(0.08)
                fresh, error = self._verify_authorized_window(sess, require_focused=False, recheck=recheck)
                if (error or not fresh or fresh.minimized or generation != sess.generation
                        or sequence != sess.frame_seq or fresh.title != win.title):
                    raise RuntimeError(error or "截图前窗口已改变。")
                if (fresh.x, fresh.y, fresh.width, fresh.height) == (win.x, win.y, win.width, win.height):
                    break
                win = fresh
            else:
                raise RuntimeError("窗口尺寸尚未稳定，请稍后重试。")

        raw_png = self.adapter.capture_window(target_hwnd, self.screenshots.store_dir / "_raw")
        try:
            import struct
            raw_bytes = raw_png.read_bytes()
            header = raw_bytes[:24]
            if not header.startswith(b"\x89PNG\r\n\x1a\n") or min(win.width, win.height) <= 0:
                raise RuntimeError("无法核对窗口截图尺寸。")
            width, height = struct.unpack(">II", header[16:24])
            sx, sy = width / win.width, height / win.height

            privacy_boxes: list[tuple[float, float, float, float]] = []
            # 1. Mask sensitive Accessibility/UIA controls
            for ctrl in self.adapter.inspect_controls(target_hwnd):
                if ctrl.sensitive or is_sensitive_control(ctrl.role, ctrl.name):
                    rx, ry = screen_to_window_relative(ctrl.x, ctrl.y, win)
                    privacy_boxes.append((rx * sx, ry * sy, max(20.0, ctrl.width * sx), max(16.0, ctrl.height * sy)))

            # 2. Mask sensitive OCR text regions (passwords/OTP/keys/cards) with honest fallback warning (CU-07)
            caps = self.adapter.platform_capabilities() or {}
            ocr_unavailable = caps.get("c05_ocr") == "unavailable"
            ocr_redaction_warning = bool(ocr_unavailable)
            redaction_mode = "controls_only" if ocr_unavailable else "controls_and_ocr"
            if not ocr_unavailable:
                try:
                    for block in self.adapter.ocr_image(raw_png):
                        if block.sensitive:
                            privacy_boxes.append((block.x, block.y, block.width, block.height))
                except Exception:
                    ocr_redaction_warning = True
                    redaction_mode = "controls_only"

            # Remove temporary raw capture before registering redacted bytes to disk
            if raw_png.exists() and raw_png.parent.name == "_raw":
                raw_png.unlink(missing_ok=True)

            current, error = self._verify_authorized_window(sess, require_focused=False, recheck=recheck)
            if (error or not current or generation != sess.generation or sequence != sess.frame_seq or current.title != win.title
                    or (current.x, current.y, current.width, current.height) != (win.x, win.y, win.width, win.height)):
                raise RuntimeError(error or "截图期间窗口已改变。")
            rec = self.screenshots.register(
                conversation_id=conversation_id,
                hwnd=target_hwnd,
                app=win.app,
                png_bytes=raw_bytes,
                privacy_boxes=privacy_boxes,
                redaction_mode=redaction_mode,
                ocr_redaction_warning=ocr_redaction_warning,
                shared_with_model=False,
            )
            if sequence != sess.frame_seq or generation != sess.generation:
                self.screenshots.discard(rec.shot_id)
                raise RuntimeError("窗口已切换，丢弃过期预览。")
            if sess.last_cursor is None:
                self._record_cursor(
                    sess,
                    win,
                    win.x + win.width / 2.0,
                    win.y + win.height / 2.0,
                    action="preview",
                    label=win.app,
                )
            return rec.to_dict()
        finally:
            if raw_png.exists() and raw_png.parent.name == "_raw":
                raw_png.unlink(missing_ok=True)

    # ─── C07 Window Authorization, Focus, Identity & Preemption Verification ─

    def authorize_window(
        self,
        conversation_id: str,
        *,
        hwnd: int | None = None,
        app: str = "",
        purpose: str = "",
        capture_initial_preview: bool = True,
        before_authorize=None,
    ) -> dict[str, Any]:
        self._check_sandbox_ready(conversation_id, "authorize_window")
        if self._emergency_stopped_global:
            raise PermissionError("已触发全局紧急停止，请先重置紧急停止状态后再授权窗口。")
        windows = self.adapter.list_windows()
        target: WindowInfo | None = None
        if hwnd:
            target = next((w for w in windows if w.hwnd == int(hwnd)), None)
        elif app:
            spec = resolve_app_spec(app)
            candidates = [w for w in windows if window_matches_app(w, spec)]
            if len(candidates) > 1:
                raise ValueError("同一应用有多个窗口，请明确选择要授权的窗口。")
            target = next(iter(candidates), None)
        if target is None:
            raise KeyError("未找到目标窗口，请刷新窗口列表后重新选择。")

        sess = self._session(conversation_id)
        if before_authorize:
            before_authorize(target)
        sess.checkpoint = None
        if sess.authorized_hwnd and (sess.identity_fingerprint != target.identity_fingerprint()
                                     or sess.authorized_title != target.title):
            self.approvals.cancel_conversation(conversation_id)
            self.screenshots.wipe_conversation(conversation_id)
            # Cursor coordinates belong to the old window; keep the HUD sequence monotonic.
            sess.last_cursor = None
        sess.authorized_app = target.app
        sess.generation += 1
        sess.authorized_hwnd = target.hwnd
        sess.authorized_pid = target.pid
        sess.authorized_title = target.title
        sess.identity_fingerprint = target.identity_fingerprint()
        sess.last_foreground_fingerprint = target.identity_fingerprint()
        sess.state = "running"
        sess.pause_reason = ""
        sess.last_error = None
        sess.updated_at = time.time()

        preview = None
        if capture_initial_preview:
            try:
                t_preview = time.monotonic()
                preview = self.capture_preview(conversation_id, hwnd=target.hwnd)
                sess.metrics["first_frame_ms"] = round((time.monotonic() - t_preview) * 1000)
            except Exception:
                preview = None

        self._audit(
            conversation_id,
            event_type="approval",
            action="authorize_window",
            decision="allowed",
            target=f"{target.app}#{target.hwnd} ({target.title})",
            reason=purpose or "授权 Computer Use 操作指定窗口",
        )
        return {"ok": True, "session": sess.to_dict(), "window": target.to_dict(), "preview": preview}

    def _verify_authorized_window(
        self,
        sess: ComputerSession,
        *,
        require_focused: bool = True,
        allow_refocus: bool = False,
        recheck=None,
    ) -> tuple[WindowInfo | None, str | None]:
        """C07 + C17 + C18: Guard against emergency stop, user takeover, window close, identity change, focus loss, and preemption."""
        if self._emergency_stopped_global or sess.state == "emergency_stopped":
            return None, "全局紧急停止已生效，所有桌面自动化操作已中止。"
        # Only the matching live receipt may request a local redacted frame
        # while paused. Do not unpause the session or permit focus/input.
        if recheck is not None and (require_focused or allow_refocus or recheck is not sess.checkpoint
                                    or not recheck.public() or not recheck.receipt
                                    or recheck.identity != sess.identity_fingerprint):
            return None, "核对请求已过期。"
        if recheck is None and sess.state == "paused_user_takeover":
            return None, "用户已接管控制权，自动输入已暂停，需用户手动恢复。"
        if (sess.state in {"paused_identity_change", "paused_window_closed", "awaiting_user_auth"}
                or (recheck is None and sess.state in {"paused", "paused_focus_lost"})):
            return None, sess.pause_reason or f"当前会话处于暂停状态（{sess.state}），请确认后再恢复。"
        if not sess.authorized_hwnd:
            return None, "尚未授权任何目标窗口，请先在右侧 Computer 面板选择并授权窗口。"

        generation = sess.generation
        windows = self.adapter.list_windows()
        if sess.generation != generation:
            return None, "窗口授权已改变，请重新确认。"
        win = next((w for w in windows if w.hwnd == sess.authorized_hwnd), None)
        if win is None:
            # A different Space, minimized window or failed enumeration is not proof of closure.
            probe = getattr(self.adapter, "window_present", None)
            present = probe(sess.authorized_hwnd, sess.authorized_pid) if probe else False
            if sess.generation != generation:
                return None, "窗口授权已改变，请重新确认。"
            if present is not False:
                sess.state = "paused_focus_lost"
                sess.pause_reason = ("授权窗口暂不可见，请切回原桌面并恢复该窗口，再手动继续。"
                                     if present else "无法核实授权窗口状态，请刷新窗口列表后再继续。")
                return None, sess.pause_reason
            sess.state = "paused_window_closed"
            sess.pause_reason = f"已授权窗口 {sess.authorized_app}#{sess.authorized_hwnd} 已关闭，任务已自动暂停。"
            return None, sess.pause_reason

        # C07: Window identity changed (PID or app mismatch)
        if win.identity_fingerprint() != sess.identity_fingerprint:
            sess.state = "paused_identity_change"
            sess.pause_reason = f"窗口身份发生变化（原 {sess.identity_fingerprint} → 现 {win.identity_fingerprint()}），已自动暂停。"
            return None, sess.pause_reason

        if recheck is not None and (recheck is not sess.checkpoint or win.title != recheck.title):
            return None, "窗口或核对请求已变化。"

        # C18: Detect unexpected foreground preemption by user (another app became active)
        fg = next((w for w in windows if w.active), None)
        if require_focused and not win.active:
            if fg is not None and fg.hwnd != win.hwnd:
                # User switched to another application -> treat as user preemption / focus loss!
                if allow_refocus and fg.app == sess.authorized_app:
                    if self.adapter.focus_window(win.hwnd):
                        if sess.generation != generation:
                            return None, "窗口授权已改变，请重新确认。"
                        return self._verify_authorized_window(sess, require_focused=True, allow_refocus=False)
                sess.state = "paused_user_takeover" if fg.app != sess.authorized_app else "paused_focus_lost"
                sess.pause_reason = (
                    f"检测到用户切换至其他应用（{fg.app}），判定为用户抢占并暂停自动输入。"
                    if fg.app != sess.authorized_app
                    else f"授权窗口 {win.app} 已失焦，已自动暂停。"
                )
                return None, sess.pause_reason
            sess.state = "paused_focus_lost"
            sess.pause_reason = f"授权窗口 {win.app} 已失焦，已自动暂停。"
            return None, sess.pause_reason

        return win, None

    # ─── C17 & C18 Lifecycle Controls ────────────────────────────────────────

    def pause(self, conversation_id: str, reason: str = "用户主动暂停") -> dict[str, Any]:
        sess = self._session(conversation_id)
        sess.generation += 1
        if sess.state != "emergency_stopped":
            self.approvals.cancel_conversation(conversation_id)
            sess.state = "paused"
            sess.pause_reason = reason
            sess.updated_at = time.time()
        return {"ok": True, "session": sess.to_dict()}

    def takeover(self, conversation_id: str, reason: str = "用户接管控制权，暂停自动输入") -> dict[str, Any]:
        sess = self._session(conversation_id)
        if self._emergency_stopped_global:
            return {"ok": False, "session": sess.to_dict()}
        sess.state = "paused_user_takeover"
        sess.generation += 1
        sess.pause_reason = reason
        sess.updated_at = time.time()
        self.approvals.cancel_conversation(conversation_id)
        self._audit(conversation_id, event_type="operation", action="user_takeover", decision="paused", reason=reason)
        return {"ok": True, "session": sess.to_dict()}

    def resume(self, conversation_id: str) -> dict[str, Any]:
        if self._emergency_stopped_global:
            raise PermissionError("全局紧急停止未解除，请先重置紧急停止状态。")
        sess = self._session(conversation_id)
        if sess.state == "emergency_stopped":
            raise PermissionError("当前会话处于紧急停止状态，请重新授权窗口。")
        sess.state = "running" if sess.authorized_hwnd else "idle"
        sess.pause_reason = ""
        sess.updated_at = time.time()
        return {"ok": True, "session": sess.to_dict()}

    def stop(self, conversation_id: str, reason: str = "用户停止 Computer Use 任务") -> dict[str, Any]:
        sess = self._session(conversation_id)
        sess.revoke_window()
        sess.state = "emergency_stopped" if self._emergency_stopped_global else "idle"
        sess.pause_reason = reason
        sess.updated_at = time.time()
        cancelled = self.approvals.cancel_conversation(conversation_id)
        wiped = self.screenshots.wipe_conversation(conversation_id)
        self._audit(conversation_id, event_type="cleanup", action="stop_session", decision="stopped", reason=reason, details={"cancelled_approvals": cancelled, "wiped_screenshots": wiped})
        return {"ok": True, "session": sess.to_dict(), "cancelled_approvals": cancelled, "wiped_screenshots": wiped}

    def emergency_stop(self, *, reason: str = "全局紧急停止快捷键触发") -> dict[str, Any]:
        """C17: Global emergency stop halts ALL sessions, cancels ALL approvals, and wipes ALL screenshots."""
        self._emergency_stopped_global = True
        self._emergency_stopped_at = time.time()
        affected = 0
        for sess in self._sessions.values():
            sess.revoke_window()
            sess.state = "emergency_stopped"
            sess.pause_reason = reason
            sess.updated_at = self._emergency_stopped_at
            affected += 1
        cancelled = self.approvals.cancel_all()
        wiped = self.screenshots.wipe_all()
        self._audit("", event_type="cleanup", action="emergency_stop", decision="stopped", reason=reason, details={"affected_sessions": affected, "cancelled_approvals": cancelled, "wiped_screenshots": wiped})
        return {
            "ok": True,
            "emergency_stopped": True,
            "affected_sessions": affected,
            "cancelled_approvals": cancelled,
            "wiped_screenshots": wiped,
            "reason": reason,
        }

    def reset_emergency_stop(self) -> dict[str, Any]:
        self._emergency_stopped_global = False
        for sess in self._sessions.values():
            if sess.state == "emergency_stopped":
                sess.state = "idle"
                sess.pause_reason = ""
                sess.authorized_hwnd = 0
                sess.identity_fingerprint = ""
        return {"ok": True, "emergency_stopped": False}

    # ─── Approval Resolution ─────────────────────────────────────────────────

    def resolve_approval(
        self,
        token: str,
        decision: ApprovalDecisionKind,
        *,
        extra_confirmed: bool = False,
    ) -> dict[str, Any]:
        card = self.approvals.resolve(token, decision, extra_confirmed=extra_confirmed)
        self._audit(
            card.conversation_id,
            event_type="approval",
            action=f"approval:{card.action}",
            decision=card.status,
            target=card.target or card.scope,
            reason=card.purpose,
            details={"risk_level": card.risk_level, "extra_confirmed": extra_confirmed},
        )
        return {"ok": True, "card": card.to_dict()}

    # ─── Core Action Dispatcher (C07-C16 + C20) ──────────────────────────────

    def visual_click(self, cid, *, target, token, purpose, guard, on_dispatch=None):
        """Internal-only. The marker is bound to the exact frame the user approved."""
        from .visual import difference, geometry
        started = time.monotonic()
        sess = self._session(cid)
        card = self.approvals.get(token)
        if (not card or not card.automatic or card.action not in {"visual_click", "click_point", "click"} or card.status != "allowed_once"
                or card.conversation_id != cid or card.scope != f"{sess.authorized_app}#{sess.authorized_hwnd}"
                or card.visual_target != target.marker() or card.purpose != purpose or card.is_expired()
                or self.screenshots.get(target.shot.shot_id) is not target.shot):
            raise ValueError("坐标点击授权已失效。")
        action_name = card.action
        card.status = "cancelled"

        def verify_window():
            guard()
            win, err = self._verify_authorized_window(sess, require_focused=True)
            if err or not win or not win.active or win.minimized or geometry(win) != target.window:
                raise ValueError("目标窗口已移动、失焦或内容已切换。")
            guard()

        def snapshot():
            preview = self.capture_preview(cid, hwnd=target.shot.hwnd)
            frame = self.screenshots.get(preview["shot_id"])
            if not frame:
                raise ValueError("无法核对截图。")
            return frame

        sent = verified = False
        reason = "目标状态无法确认。"
        try:
            verify_window()
            fresh = snapshot()
            target.check_frame(fresh)
            total, local = difference(target.shot, fresh, target)
            if local or total > 24:
                raise ValueError("审批后画面已变化，请重新确认目标。")
            verify_window()
            if card.is_expired():
                raise ValueError("坐标点击授权已超时。")
            x, y = target.screen_x, target.screen_y
            if not self.adapter.point_in_window(target.shot.hwnd, x, y):
                raise ValueError("点击位置被遮挡或不属于授权窗口。")
            guard()
            win_now = WindowInfo(target.shot.hwnd, sess.authorized_pid, sess.authorized_app, sess.authorized_title,
                                 float(target.window[2]), float(target.window[3]), float(target.window[4]), float(target.window[5]), True)
            self._record_cursor(sess, win_now, x, y, action=action_name, label=card.target or "点击")
            if on_dispatch:
                on_dispatch(target)
            sent = True
            if not self.adapter.click(x, y):
                raise ValueError("系统未确认点击。")
            deadline = time.monotonic() + 2.5
            for delay in (0, .04, .22, .68, 1.10):
                if time.monotonic() + delay > deadline:
                    break
                if delay:
                    time.sleep(delay)
                verify_window()
                after = snapshot()
                guard()
                target.check_frame(after)
                total, local = difference(fresh, after, target)
                if local >= 8 or total >= 80:
                    verified = True
                    break
            if not verified:
                raise ValueError("点击结果待确认，请重新查看结果。不会重复操作。")
            reason = ""
        except ValueError as exc:
            reason = str(exc)
        finally:
            self._record_step(sess, action=action_name, target=card.target,
                status="ok" if verified else "failed" if sent else "blocked", started=started,
                verified=verified, verification_detail="已对比点击前后窗口画面" if verified else "",
                failure_reason=reason, screenshot_id=target.shot.shot_id)
        return {"verified": verified, "reason": reason,
                "delivery": "verified" if verified else "pending" if sent else "not_sent"}

    def perform_hotkey(
        self,
        conversation_id: str,
        keys: list[str] | str,
        *,
        purpose: str = "",
        data_destination: str = "",
        approval_token: str | None = None,
        before_input=None,
        on_wait: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
        on_dispatch=None,
    ) -> dict[str, Any]:
        """CU-14: Execute a guarded keyboard shortcut combo against the authorized foreground window."""
        norm = normalize_hotkey_keys(keys)
        return self.execute_action(
            conversation_id,
            action="hotkey",
            params={"keys": norm},
            purpose=purpose,
            data_destination=data_destination,
            approval_token=approval_token,
            before_input=before_input,
            on_wait=on_wait,
            cancel_event=cancel_event,
            on_dispatch=on_dispatch,
        )

    def _gate_approval(
        self,
        sess: ComputerSession,
        *,
        action: str,
        scope: str,
        purpose: str,
        data_destination: str,
        target: str,
        approval_token: str | None,
        started: float,
    ) -> tuple[bool, dict[str, Any] | None]:
        risk = classify_action_risk(action, target, purpose)
        if risk["handoff_to_user"]:
            sess.state = "awaiting_user_auth"
            sess.pause_reason = risk["reason"]
            entry = self._record_step(
                sess,
                action=action,
                target=target,
                status="handoff_user",
                started=started,
                verified=False,
                failure_reason=risk["reason"],
            )
            return False, {"ok": False, "handoff_to_user": True, "reason": risk["reason"], "timeline_entry": entry.to_dict()}

        if self.approvals.has_session_grant(sess.conversation_id, action, scope, allow_session_scope=risk["allow_session_scope"]):
            return True, None

        if approval_token:
            card = self.approvals.get(approval_token)
            if card is None or card.conversation_id != sess.conversation_id:
                entry = self._record_step(sess, action=action, target=target, status="blocked", started=started, failure_reason="审批令牌无效或不属于当前会话。")
                return False, {"ok": False, "blocked": True, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            if card.status in {"denied", "cancelled"}:
                entry = self._record_step(sess, action=action, target=target, status="blocked", started=started, failure_reason="用户已拒绝该操作，未执行。", approval_token=approval_token)
                return False, {"ok": False, "denied": True, "blocked": True, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            if card.is_expired() or card.status == "timed_out":
                entry = self._record_step(sess, action=action, target=target, status="blocked", started=started, failure_reason="审批已超时，已取消执行。", approval_token=approval_token)
                return False, {"ok": False, "timed_out": True, "blocked": True, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            if card.status in {"allowed_once", "allowed_session"}:
                if card.action == action:
                    if card.status == "allowed_once":
                        # Consume single-use token so it cannot be replayed
                        card.status = "cancelled"
                    return True, None

        card = self.approvals.create_card(
            conversation_id=sess.conversation_id,
            action=action,
            scope=scope,
            purpose=purpose,
            data_destination=data_destination,
            target=target,
        )
        entry = self._record_step(
            sess,
            action=action,
            target=target,
            status="awaiting_approval",
            started=started,
            verification_detail="等待用户审批确认",
            approval_token=card.token,
        )
        return False, {"ok": False, "approval_required": True, "approval_card": card.to_dict(), "timeline_entry": entry.to_dict()}

    def _verify_input_feedback(
        self, sess: ComputerSession, generation: int, sent: bool, label: str,
        changed: Callable[[list[UIControl], WindowInfo], bool], *,
        on_wait: Callable[[str], None] | None, cancel_event: threading.Event | None,
        background_only: bool = False,
    ) -> tuple[bool, str]:
        """Poll only local observations; never dispatch input from verification."""
        if not sent:
            return False, f"系统未确认{label}，请检查窗口焦点和辅助功能权限。"

        def interrupted():
            return (sess.generation != generation or self._emergency_stopped_global
                    or sess.state != "running" or (cancel_event is not None and cancel_event.is_set()))

        # AX/UIA updates can lag input. Keep the synchronous fast path and
        # bound both the number of reads and time spent scheduling new ones.
        deadline = time.monotonic() + 2.5
        stopped = f"任务或窗口状态已改变，已停止核对{label}结果。"
        for attempt, delay in enumerate((0, .03, .14, .68, 1.20)):
            if interrupted():
                return False, stopped
            if delay:
                if time.monotonic() + delay > deadline:
                    break
                if attempt == 1 and on_wait:
                    on_wait(f"已发送{label}操作，等待界面更新，不会重复操作。")
                if cancel_event is None:
                    time.sleep(delay)
                elif cancel_event.wait(delay):
                    return False, stopped
                if interrupted():
                    return False, stopped
                if time.monotonic() >= deadline:
                    break
            current, error = self._verify_authorized_window(sess, require_focused=not background_only, allow_refocus=False)
            if error or not current or current.minimized or interrupted():
                return False, error or stopped
            try:
                controls = self.adapter.inspect_controls(current.hwnd)
            except Exception:
                return False, "读取控件失败，请重新查看结果。不会重复操作。"
            if interrupted():
                return False, stopped
            if controls and changed(controls, current):
                return True, ""
        return False, f"已发送{label}操作，结果待确认。请重新查看结果，系统不会重复操作。"

    def execute_action(
        self,
        conversation_id: str,
        *,
        action: str,
        params: dict[str, Any] | None = None,
        purpose: str = "",
        data_destination: str = "",
        approval_token: str | None = None,
        before_input=None,
        on_wait: Callable[[str], None] | None = None,
        cancel_event: threading.Event | None = None,
        on_dispatch=None,
        background_only: bool = False,
    ) -> dict[str, Any]:
        started = time.monotonic()
        self._check_sandbox_ready(conversation_id, action)
        sess = self._session(conversation_id)
        p = dict(params or {})
        act = (action or "").strip().lower()
        if approval_token:
            card = self.approvals.get(approval_token)
            if card and card.automatic and (not before_input or card.purpose != purpose
                    or card.scope != f"{sess.authorized_app}#{sess.authorized_hwnd}"
                    or card.action != act or card.conversation_id != conversation_id or card.status != "allowed_once"):
                return {"ok": False, "blocked": True, "reason": "此审批仅适用于原桌面任务的单次操作。"}

        if self._emergency_stopped_global or sess.state == "emergency_stopped":
            entry = self._record_step(sess, action=act, target=str(p.get("target") or ""), status="blocked", started=started, failure_reason="全局紧急停止生效中，拒绝执行。")
            return {"ok": False, "emergency_stopped": True, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

        # P1 Office/PDF document actions operate on copy-first files and do not require an active GUI window handle
        if act in {"word", "excel", "pdf"}:
            return self._execute_office_action(sess, act, p, purpose=purpose, data_destination=data_destination, approval_token=approval_token, started=started)

        # C12 Browser office actions
        if act == "browser_office":
            return self._execute_browser_office(sess, p, purpose=purpose, data_destination=data_destination, approval_token=approval_token, started=started)

        # C07 Switch authorized app
        if act == "switch_app":
            win, err = self._verify_authorized_window(sess, require_focused=False)
            if err or win is None:
                entry = self._record_step(sess, action=act, target=sess.authorized_app, status="paused", started=started, failure_reason=err or "窗口不可用")
                return {"ok": False, "paused": True, "state": sess.state, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            if before_input:
                before_input()
            focused = self.adapter.focus_window(win.hwnd)
            # C16 verify focused state
            after = next((w for w in self.adapter.list_windows() if w.hwnd == win.hwnd), None)
            verified = bool(focused and after is not None and after.active and after.identity_fingerprint() == sess.identity_fingerprint)
            if after is not None and after.identity_fingerprint() != sess.identity_fingerprint:
                sess.state = "paused_identity_change"
                sess.pause_reason = "切换应用后窗口身份发生变化，已暂停。"
                verified = False
            entry = self._record_step(
                sess,
                action=act,
                target=f"{win.app}#{win.hwnd}",
                status="ok" if verified else "paused",
                started=started,
                verified=verified,
                verification_detail="已切换至授权应用并验证前台焦点" if verified else "",
                failure_reason="" if verified else (sess.pause_reason or "未能确认目标窗口获得焦点"),
            )
            return {"ok": verified, "verified": verified, "state": sess.state, "timeline_entry": entry.to_dict()}

        # All interactive GUI actions (C08 click, C09 type_text, C10 scroll, C11 drag_drop) require verified window & approval
        target_label = str(p.get("control_name") or p.get("control_id") or p.get("destination") or p.get("target") or sess.authorized_app)
        scope = f"{sess.authorized_app}#{sess.authorized_hwnd}" if sess.authorized_hwnd else "desktop"

        generation = sess.generation
        if background_only and (act != "click" or not before_input or not approval_token
                                or p.get("double") or p.get("button", "left") != "left"):
            return {"ok": False, "reason": "并行后台操作只支持已授权的按钮单击。"}
        win, err = self._verify_authorized_window(sess, require_focused=not background_only)
        if err or win is None:
            entry = self._record_step(sess, action=act, target=target_label, status="paused", started=started, failure_reason=err or "窗口状态异常")
            return {"ok": False, "paused": True, "state": sess.state, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

        # C08: Click control and verify observable state change (C16)
        if act == "click":
            ok_ap, gate_resp = self._gate_approval(
                sess,
                action=act,
                scope=scope,
                purpose=purpose or f"点击控件 {target_label}",
                data_destination=data_destination or f"仅作用于本机已授权应用 {win.app}",
                target=target_label,
                approval_token=approval_token,
                started=started,
            )
            if not ok_ap:
                return gate_resp  # type: ignore[return-value]

            controls_before = self.adapter.inspect_controls(win.hwnd)
            ctrl = self._locate_control(controls_before, control_id=p.get("control_id"), name=p.get("control_name"), role=p.get("role"))
            if ctrl is None:
                entry = self._record_step(sess, action=act, target=target_label, status="failed", started=started, failure_reason=f"未在窗口 {win.app} 中找到控件 {target_label}。")
                return {"ok": False, "verified": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            if not ctrl.enabled:
                entry = self._record_step(sess, action=act, target=ctrl.name or ctrl.control_id, status="failed", started=started, failure_reason=f"控件 {ctrl.name or ctrl.control_id} 当前不可用（disabled）。")
                return {"ok": False, "verified": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            if ctrl.sensitive or is_sensitive_control(ctrl.role, ctrl.name):
                sess.state = "awaiting_user_auth"
                sess.pause_reason = f"控件 {ctrl.name or ctrl.control_id} 涉及身份验证/敏感字段，已交还用户操作。"
                entry = self._record_step(sess, action=act, target=ctrl.name or ctrl.control_id, status="handoff_user", started=started, failure_reason=sess.pause_reason)
                return {"ok": False, "handoff_to_user": True, "reason": sess.pause_reason, "timeline_entry": entry.to_dict()}

            cx, cy = ctrl.center()
            displays = self.adapter.list_displays()
            disp = find_display_for_point(cx, cy, displays)
            px, py = logical_to_physical(cx, cy, disp)
            if before_input:
                before_input(ctrl)
            if background_only and not self.adapter.background_button(win, ctrl):
                return {"ok": False, "reason": "后台按钮已失效，未发送输入。"}
            self._record_cursor(sess, win, cx, cy, action="click", label=ctrl.name or ctrl.control_id)
            receipt = Receipt.before(act, win, controls_before, ctrl)
            if on_dispatch:
                on_dispatch(receipt)
            button = str(p.get("button") or "left")
            double = bool(p.get("double"))
            invoke = getattr(self.adapter, "invoke_control", None)
            bg_used = False
            if invoke is not None and button == "left" and not double and not p.get("force_physical"):
                try:
                    bg_used = bool(invoke(win, ctrl))
                except Exception:
                    bg_used = False
            clicked = bg_used or (not background_only and self.adapter.click(cx, cy, button=button, double=double))

            def changed(controls, current):
                status, _ = receipt.compare(controls, current)
                return status == "verified"

            verified, reason = self._verify_input_feedback(
                sess, generation, clicked, "点击", changed, on_wait=on_wait, cancel_event=cancel_event,
                background_only=background_only)
            mode_note = "（后台无焦点直控）" if bg_used else ""
            entry = self._record_step(
                sess,
                action=act,
                target=ctrl.name or ctrl.control_id,
                status="ok" if verified else "failed",
                started=started,
                verified=verified,
                verification_detail=f"点击 ({cx:.0f},{cy:.0f}) [物理 {px},{py}]{mode_note} 并验证界面状态变化" if verified else "",
                failure_reason=reason,
            )
            return {"ok": verified, "verified": verified, "reason": reason, "background_control": bg_used,
                    "delivery": "verified" if verified else "pending", "coords": {"logical": [cx, cy], "physical": [px, py]}, "timeline_entry": entry.to_dict()}

        # C09: Type text with pre-input focus & target field verification + sensitive handoff
        if act == "type_text":
            text = str(p.get("text") or "")
            controls_before = self.adapter.inspect_controls(win.hwnd)
            ctrl = self._locate_control(controls_before, control_id=p.get("control_id"), name=p.get("control_name"), role=p.get("role"))
            if ctrl is None:
                entry = self._record_step(sess, action=act, target=target_label, status="failed", started=started, failure_reason=f"输入前校验失败：未找到目标输入框 {target_label}。")
                return {"ok": False, "verified": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            if ctrl.sensitive or is_sensitive_control(ctrl.role, ctrl.name):
                sess.state = "awaiting_user_auth"
                sess.pause_reason = f"目标字段「{ctrl.name or ctrl.control_id}」属于密码/验证码/身份验证字段，禁止自动输入，已交还用户。"
                entry = self._record_step(sess, action=act, target=ctrl.name or ctrl.control_id, status="handoff_user", started=started, failure_reason=sess.pause_reason)
                return {"ok": False, "handoff_to_user": True, "reason": sess.pause_reason, "timeline_entry": entry.to_dict()}
            if not ctrl.enabled or not ctrl.visible:
                return {"ok": False, "verified": False, "reason": "输入框不可用或不可见，未发送输入。"}
            if not ctrl.focused:
                entry = self._record_step(sess, action=act, target=ctrl.name or ctrl.control_id, status="paused", started=started, failure_reason=f"输入前焦点核对失败：字段「{ctrl.name or ctrl.control_id}」未获得焦点，已阻止误输入。")
                sess.state = "paused_focus_lost"
                sess.pause_reason = entry.failure_reason
                return {"ok": False, "paused": True, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

            ok_ap, gate_resp = self._gate_approval(
                sess,
                action=act,
                scope=scope,
                purpose=purpose or f"向字段 {ctrl.name or ctrl.control_id} 输入文本",
                data_destination=data_destination or f"仅写入本机应用 {win.app} 的字段 {ctrl.name or ctrl.control_id}",
                target=ctrl.name or ctrl.control_id,
                approval_token=approval_token,
                started=started,
            )
            if not ok_ap:
                return gate_resp  # type: ignore[return-value]

            if before_input:
                before_input(ctrl)
            tcx, tcy = ctrl.center()
            self._record_cursor(sess, win, tcx, tcy, action="type_text", label=ctrl.name or ctrl.control_id)
            insert = getattr(self.adapter, "type_into_control", None)
            receipt = Receipt.before(act, win, controls_before, ctrl, text=text)
            if on_dispatch:
                on_dispatch(receipt)
            typed = insert(win, ctrl, text) if insert else self.adapter.type_text(text)

            def changed(controls, current):
                status, _ = receipt.compare(controls, current)
                return status == "verified"

            verified, reason = self._verify_input_feedback(
                sess, generation, typed, "输入", changed, on_wait=on_wait, cancel_event=cancel_event)
            entry = self._record_step(
                sess,
                action=act,
                target=ctrl.name or ctrl.control_id,
                status="ok" if verified else "failed",
                started=started,
                verified=verified,
                verification_detail=f"焦点核对通过，已输入 {len(text)} 字符并确认字段值更新" if verified else "",
                failure_reason=reason,
            )
            return {"ok": verified, "verified": verified,
                    "delivery": "verified" if verified else "pending",
                    "reason": reason, "timeline_entry": entry.to_dict()}

        # C10: Page scroll & visible region check
        if act == "scroll":
            delta_y = int(p.get("delta_y") or -300)
            ok_ap, gate_resp = self._gate_approval(
                sess,
                action=act,
                scope=scope,
                purpose=purpose or f"滚动窗口 {win.app} 可视区域",
                data_destination=data_destination or f"仅作用于本机已授权窗口 {win.app}",
                target=target_label,
                approval_token=approval_token,
                started=started,
            )
            if not ok_ap:
                return gate_resp  # type: ignore[return-value]

            before_ctrls = self.adapter.inspect_controls(win.hwnd)
            candidates = [c for c in before_ctrls if c.scrollable and c.visible and c.enabled
                          and (not p.get("control_id") or p["control_id"] == c.control_id)]
            if len(candidates) > 1 or (not candidates and p.get("control_id")):
                return {"verified": False, "delivery": "not_sent", "reason": "请指定唯一的滚动区域。"}
            scroll_ctrl = next(iter(candidates), None)
            before_y = scroll_ctrl.scroll_y if scroll_ctrl else 0.0
            if before_input and scroll_ctrl and scroll_ctrl.scroll_max_y > 0 and (
                    (delta_y > 0 and before_y <= 0) or (delta_y < 0 and before_y >= scroll_ctrl.scroll_max_y)):
                return {"verified": False, "delivery": "not_sent", "reason": "已到达滚动边界。"}
            sx, sy = scroll_ctrl.center() if scroll_ctrl else window_relative_to_screen(win.width / 2.0, win.height / 2.0, win)
            if before_input:
                before_input(scroll_ctrl)
            self._record_cursor(sess, win, sx, sy, action="scroll", label="向下滚动" if delta_y < 0 else "向上滚动")
            receipt = Receipt.before(act, win, before_ctrls, scroll_ctrl, delta=delta_y)
            if on_dispatch:
                on_dispatch(receipt)
            bg_scroll = getattr(self.adapter, "scroll_control", None)
            bg_used = False
            if bg_scroll is not None and not p.get("force_physical"):
                try:
                    bg_used = bool(bg_scroll(win, scroll_ctrl, delta_y))
                except Exception:
                    bg_used = False
            scrolled = True if bg_used else self.adapter.scroll(sx, sy, delta_y)
            after_y = before_y

            def changed(controls, current):
                nonlocal after_y
                status, after_y = receipt.compare(controls, current)
                if not before_input and scroll_ctrl and scroll_ctrl.scroll_max_y > 0 and after_y == before_y:
                    return after_y >= scroll_ctrl.scroll_max_y if delta_y < 0 else after_y <= 0
                return status == "verified"

            verified, reason = self._verify_input_feedback(
                sess, generation, scrolled, "滚动", changed, on_wait=on_wait, cancel_event=cancel_event)
            mode_note = "（后台无焦点直控）" if bg_used else ""
            entry = self._record_step(
                sess,
                action=act,
                target=f"{win.app} (delta_y={delta_y})",
                status="ok" if verified else "failed",
                started=started,
                verified=verified,
                verification_detail=f"滚动完成{mode_note}（scroll_y: {before_y:.0f} → {after_y:.0f}）" if verified else "",
                failure_reason=reason,
            )
            return {"ok": verified, "verified": verified, "reason": reason, "background_control": bg_used,
                    "delivery": "verified" if verified else "pending", "scroll_y": {"before": before_y, "after": after_y}, "timeline_entry": entry.to_dict()}

        # CU-14: Guarded keyboard shortcut (`hotkey`)
        if act == "hotkey":
            keys = normalize_hotkey_keys(p.get("keys") or p.get("text") or "")
            if not keys:
                entry = self._record_step(sess, action=act, target="hotkey", status="failed", started=started, failure_reason="快捷键缺少 keys 参数。")
                return {"ok": False, "verified": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            combo = "+".join(keys)
            controls_before = self.adapter.inspect_controls(win.hwnd)
            focused_ctrl = next((c for c in controls_before if c.focused), None)
            if focused_ctrl and (focused_ctrl.sensitive or is_sensitive_control(focused_ctrl.role, focused_ctrl.name)):
                sess.state = "awaiting_user_auth"
                sess.pause_reason = f"敏感字段「{focused_ctrl.name or focused_ctrl.control_id}」拥有焦点，禁止发送快捷键，已交还用户。"
                entry = self._record_step(sess, action=act, target=combo, status="handoff_user", started=started, failure_reason=sess.pause_reason)
                return {"ok": False, "handoff_to_user": True, "reason": sess.pause_reason, "timeline_entry": entry.to_dict()}

            ok_ap, gate_resp = self._gate_approval(
                sess,
                action=act,
                scope=scope,
                purpose=purpose or f"发送快捷键 {combo}",
                data_destination=data_destination or f"仅作用于本机已授权应用 {win.app}",
                target=combo,
                approval_token=approval_token,
                started=started,
            )
            if not ok_ap:
                return gate_resp  # type: ignore[return-value]

            if before_input:
                before_input(None)
            else:
                cx, cy = win.x + win.width / 2.0, win.y + win.height / 2.0
                hit_test = getattr(self.adapter, "point_in_window", None)
                if callable(hit_test) and not hit_test(win.hwnd, cx, cy):
                    entry = self._record_step(sess, action=act, target=combo, status="blocked", started=started, failure_reason="目标窗口被遮挡或已失焦，未发送快捷键。")
                    return {"ok": False, "verified": False, "blocked": True, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

            self._record_cursor(sess, win, win.x + win.width / 2.0, win.y + win.height / 2.0, action="hotkey", label=combo)
            receipt = Receipt.before(act, win, controls_before, focused_ctrl)
            if on_dispatch:
                on_dispatch(receipt)
            send_fn = getattr(self.adapter, "send_hotkey", None)
            if not callable(send_fn):
                entry = self._record_step(sess, action=act, target=combo, status="failed", started=started, failure_reason="当前桌面适配器不支持快捷键发送。")
                return {"ok": False, "verified": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

            sent = bool(send_fn(win, keys))
            if not sent:
                entry = self._record_step(sess, action=act, target=combo, status="failed", started=started, failure_reason=f"系统未确认快捷键 {combo} 发送。")
                return {"ok": False, "verified": False, "delivery": "pending", "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

            # Verify window stayed valid & check if UI state changed
            interrupted = (
                sess.generation != generation
                or self._emergency_stopped_global
                or sess.state != "running"
                or (cancel_event is not None and cancel_event.is_set())
            )
            if interrupted:
                entry = self._record_step(sess, action=act, target=combo, status="paused", started=started, failure_reason="任务状态已改变，停止核对快捷键结果。")
                return {"ok": False, "verified": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            after_win, after_err = self._verify_authorized_window(sess, require_focused=False, allow_refocus=False)
            if after_err or after_win is None:
                entry = self._record_step(sess, action=act, target=combo, status="paused", started=started, failure_reason=after_err or "快捷键发送后窗口状态异常。")
                return {"ok": False, "verified": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            after_ctrls = self.adapter.inspect_controls(after_win.hwnd)
            status_code, _ = receipt.compare(after_ctrls, after_win)
            observed_change = status_code in {"verified", "window_changed"}
            detail = (
                f"已发送快捷键 {combo} 并确认界面状态变化"
                if observed_change
                else f"已向焦点窗口发送快捷键 {combo}"
            )
            entry = self._record_step(
                sess,
                action=act,
                target=combo,
                status="ok",
                started=started,
                verified=True,
                verification_detail=detail,
            )
            return {
                "ok": True,
                "verified": True,
                "observed_change": observed_change,
                "keys": keys,
                "combo": combo,
                "delivery": "verified",
                "timeline_entry": entry.to_dict(),
            }

        # CU-13: OCR-grounded click-and-type when structured UI controls are unavailable
        if act == "type_point":
            text = str(p.get("text") or "")
            x = p.get("x")
            y = p.get("y")
            if not text or x is None or y is None:
                entry = self._record_step(sess, action=act, target=target_label, status="failed", started=started, failure_reason="缺少文本或目标坐标。")
                return {"ok": False, "verified": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            ok_ap, gate_resp = self._gate_approval(
                sess,
                action=act,
                scope=scope,
                purpose=purpose or f"在 OCR 目标「{target_label}」输入文本",
                data_destination=data_destination or f"仅作用于本机已授权应用 {win.app}",
                target=target_label,
                approval_token=approval_token,
                started=started,
            )
            if not ok_ap:
                return gate_resp  # type: ignore[return-value]
            fx, fy = float(x), float(y)
            if not (win.x <= fx < win.x + win.width and win.y <= fy < win.y + win.height):
                entry = self._record_step(sess, action=act, target=target_label, status="blocked", started=started, failure_reason="目标坐标超出授权窗口边界。")
                return {"ok": False, "verified": False, "blocked": True, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            if before_input:
                before_input(None)
            hit_test = getattr(self.adapter, "point_in_window", None)
            if callable(hit_test) and not hit_test(win.hwnd, fx, fy):
                entry = self._record_step(sess, action=act, target=target_label, status="blocked", started=started, failure_reason="目标区域被遮挡或失焦，未发送输入。")
                return {"ok": False, "verified": False, "blocked": True, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
            self._record_cursor(sess, win, fx, fy, action="type_text", label=target_label)
            clicked = self.adapter.click(fx, fy)
            typed = bool(clicked and self.adapter.type_text(text))
            entry = self._record_step(
                sess,
                action=act,
                target=target_label,
                status="ok" if typed else "failed",
                started=started,
                verified=typed,
                verification_detail=f"已定位 OCR 区域并输入 {len(text)} 字符" if typed else "",
                failure_reason="" if typed else "系统未确认 OCR 坐标输入",
            )
            return {"ok": typed, "verified": typed, "delivery": "verified" if typed else "pending", "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

        # C11: File drag-and-drop (explicitly listing sources and destination)
        if act == "drag_drop":
            sources = [str(s) for s in (p.get("sources") or []) if str(s).strip()]
            destination = str(p.get("destination") or "").strip()
            if not sources or not destination:
                entry = self._record_step(sess, action=act, target=destination or "drag_drop", status="failed", started=started, failure_reason="文件拖放必须明确列出 sources（来源）和 destination（目的地）。")
                return {"ok": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

            # Validate every source file against Sandbox S02 boundary!
            if self.sandbox is not None:
                for src in sources:
                    dec = self.sandbox.check_file_access(sess.conversation_id, src, write=False)
                    if not dec.allowed:
                        entry = self._record_step(sess, action=act, target=src, status="blocked", started=started, failure_reason=f"来源文件未通过路径边界校验：{dec.reason}")
                        return {"ok": False, "blocked": True, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

            summary_target = f"来源[{', '.join(Path(s).name for s in sources[:3])}] → 目的地[{destination}]"
            ok_ap, gate_resp = self._gate_approval(
                sess,
                action="batch_move" if len(sources) > 1 else act,
                scope=f"{scope} | {summary_target}",
                purpose=purpose or f"拖放文件：{summary_target}",
                data_destination=data_destination or f"目的地：{destination}",
                target=summary_target,
                approval_token=approval_token,
                started=started,
            )
            if not ok_ap:
                return gate_resp  # type: ignore[return-value]

            src_pt = p.get("src_coords") or [win.x + 40, win.y + 40]
            dst_pt = p.get("dst_coords") or [win.x + win.width / 2.0, win.y + win.height / 2.0]
            self._record_cursor(sess, win, float(dst_pt[0]), float(dst_pt[1]), action="drag_drop", label=destination)
            dropped = self.adapter.drag_drop(float(src_pt[0]), float(src_pt[1]), float(dst_pt[0]), float(dst_pt[1]))
            entry = self._record_step(
                sess,
                action=act,
                target=summary_target,
                status="ok" if dropped else "failed",
                started=started,
                verified=bool(dropped),
                verification_detail=f"已完成文件拖放：{summary_target}" if dropped else "",
                failure_reason="" if dropped else "系统未能完成拖放操作",
            )
            return {"ok": bool(dropped), "verified": bool(dropped), "sources": sources, "destination": destination, "timeline_entry": entry.to_dict()}

        entry = self._record_step(sess, action=act, target=target_label, status="failed", started=started, failure_reason=f"不支持的 Computer Use 操作：{act}")
        return {"ok": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

    # ─── C12: Browser Office Operations (P1) ─────────────────────────────────

    def _execute_browser_office(
        self,
        sess: ComputerSession,
        p: dict[str, Any],
        *,
        purpose: str,
        data_destination: str,
        approval_token: str | None,
        started: float,
    ) -> dict[str, Any]:
        sub_op = str(p.get("op") or "navigate").strip().lower()
        url = str(p.get("url") or "").strip()
        target = url or str(p.get("control_name") or p.get("control_id") or "browser")
        if url and self.sandbox is not None:
            net_dec = self.sandbox.check_network_access(sess.conversation_id, url, purpose=purpose or f"browser_office:{sub_op}")
            if not net_dec.allowed:
                entry = self._record_step(sess, action="browser_office", target=url, status="blocked", started=started, failure_reason=net_dec.reason)
                return {"ok": False, "blocked": True, "reason": net_dec.reason, "timeline_entry": entry.to_dict()}
        if sub_op not in {"extract_visible_text", "click_element"}:
            reason = "当前窗口不支持此浏览器操作，请使用内建浏览器进行导航或填写。"
            entry = self._record_step(sess, action="browser_office", target=target, status="failed", started=started, failure_reason=reason)
            return {"ok": False, "verified": False, "reason": reason, "timeline_entry": entry.to_dict()}

        ok_ap, gate_resp = self._gate_approval(
            sess,
            action=f"browser_office:{sub_op}",
            scope=f"browser:{sess.authorized_app or 'Browser'}",
            purpose=purpose or f"浏览器办公操作 {sub_op} ({target})",
            data_destination=data_destination or (url or "本机浏览器当前页"),
            target=target,
            approval_token=approval_token,
            started=started,
        )
        if not ok_ap:
            return gate_resp  # type: ignore[return-value]

        win, err = self._verify_authorized_window(sess, require_focused=True)
        if err or win is None:
            entry = self._record_step(sess, action="browser_office", target=target, status="paused", started=started, failure_reason=err or "浏览器窗口不可用")
            return {"ok": False, "paused": True, "state": sess.state, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

        controls = self.adapter.inspect_controls(win.hwnd)
        if sub_op == "extract_visible_text":
            visible_texts = [c.value or c.name for c in controls if c.visible and not c.sensitive and (c.value or c.name)]
            entry = self._record_step(sess, action="browser_office", target=target, status="ok", started=started, verified=True, verification_detail=f"已提取 {len(visible_texts)} 条可见非敏感文本")
            return {"ok": True, "verified": True, "visible_texts": visible_texts, "timeline_entry": entry.to_dict()}

        ctrl = self._locate_control(controls, control_id=p.get("control_id"), name=p.get("control_name"), role=p.get("role"))
        if not ctrl or not ctrl.visible or not ctrl.enabled or ctrl.sensitive or is_sensitive_control(ctrl.role, ctrl.name):
            entry = self._record_step(sess, action="browser_office", target=target, status="failed", started=started, failure_reason="未找到可操作的非敏感页面元素")
            return {"ok": False, "verified": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
        cx, cy = ctrl.center()
        self._record_cursor(sess, win, cx, cy, action="click", label=ctrl.name or ctrl.control_id)
        clicked = self.adapter.click(cx, cy)
        entry = self._record_step(sess, action="browser_office", target=ctrl.name or ctrl.control_id, status="ok" if clicked else "failed", started=started, verified=bool(clicked), verification_detail="已点击浏览器办公控件" if clicked else "", failure_reason="" if clicked else "点击失败")
        return {"ok": bool(clicked), "verified": bool(clicked), "timeline_entry": entry.to_dict()}

    # ─── C13 Word, C14 Excel, C15 PDF Structured Office Automation (P1) ──────

    def _execute_office_action(
        self,
        sess: ComputerSession,
        kind: str,
        p: dict[str, Any],
        *,
        purpose: str,
        data_destination: str,
        approval_token: str | None,
        started: float,
    ) -> dict[str, Any]:
        raw_path = str(p.get("path") or "").strip()
        op = str(p.get("op") or "read").strip().lower()
        copy_first = bool(p.get("copy_first", True))
        if not raw_path:
            entry = self._record_step(sess, action=kind, target=op, status="failed", started=started, failure_reason="缺少文档路径 path。")
            return {"ok": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

        is_write = op not in {"read", "read_summary", "list_sheets", "read_range", "inspect", "read_page", "search_text"}
        if self.sandbox is not None:
            dec = self.sandbox.check_file_access(sess.conversation_id, raw_path, write=is_write)
            if not dec.allowed:
                entry = self._record_step(sess, action=f"{kind}:{op}", target=raw_path, status="blocked", started=started, failure_reason=dec.reason)
                return {"ok": False, "blocked": True, "reason": dec.reason, "timeline_entry": entry.to_dict()}

        src = Path(raw_path).expanduser().resolve(strict=False)
        if not src.is_file():
            entry = self._record_step(sess, action=f"{kind}:{op}", target=raw_path, status="failed", started=started, failure_reason=f"文档不存在：{src.name}")
            return {"ok": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}

        if is_write:
            act_name = "overwrite" if not copy_first else f"{kind}:{op}"
            ok_ap, gate_resp = self._gate_approval(
                sess,
                action=act_name,
                scope=str(src),
                purpose=purpose or f"{kind.upper()} 文档处理 {op}（{'副本优先' if copy_first else '直接覆盖原文件'}）",
                data_destination=data_destination or str(src.parent),
                target=src.name,
                approval_token=approval_token,
                started=started,
            )
            if not ok_ap:
                return gate_resp  # type: ignore[return-value]

        # C13 Word (.docx)
        if kind == "word":
            import docx

            doc = docx.Document(str(src))
            if op in {"read", "read_summary"}:
                paras = [para.text.strip() for para in doc.paragraphs if para.text.strip()]
                entry = self._record_step(sess, action="word:read_summary", target=src.name, status="ok", started=started, verified=True, verification_detail=f"读取 {len(paras)} 段正文、{len(doc.tables)} 个表格")
                return {"ok": True, "verified": True, "paragraphs": len(paras), "tables": len(doc.tables), "preview": "\n".join(paras[:10]), "timeline_entry": entry.to_dict()}

            out_path = src.with_name(f"{src.stem}.edited{src.suffix}") if copy_first else src
            if not copy_first and self.sandbox is not None:
                self.sandbox.backup_before_write(src, conversation_id=sess.conversation_id, task_id="computer-word")

            changed = 0
            if op == "replace_text":
                old_text = str(p.get("old_text") or "")
                new_text = str(p.get("new_text") or "")
                for para in doc.paragraphs:
                    if old_text and old_text in para.text:
                        para.text = para.text.replace(old_text, new_text)
                        changed += 1
            elif op == "append_section":
                heading = str(p.get("heading") or "").strip()
                body = str(p.get("body") or "").strip()
                if heading:
                    doc.add_heading(heading, level=2)
                    changed += 1
                if body:
                    doc.add_paragraph(body)
                    changed += 1
            doc.save(str(out_path))
            # C16 verify written file by re-opening
            verify_doc = docx.Document(str(out_path))
            verified = out_path.is_file() and len(verify_doc.paragraphs) >= 1
            entry = self._record_step(sess, action=f"word:{op}", target=out_path.name, status="ok" if verified else "failed", started=started, verified=verified, verification_detail=f"已输出 {out_path.name} 并复读校验通过（变更 {changed} 处）" if verified else "")
            return {"ok": verified, "verified": verified, "output_path": str(out_path), "changed": changed, "timeline_entry": entry.to_dict()}

        # C14 Excel (.xlsx)
        if kind == "excel":
            import openpyxl

            wb = openpyxl.load_workbook(str(src))
            try:
                if op == "list_sheets":
                    sheets = list(wb.sheetnames)
                    entry = self._record_step(sess, action="excel:list_sheets", target=src.name, status="ok", started=started, verified=True, verification_detail=f"共 {len(sheets)} 个工作表")
                    return {"ok": True, "verified": True, "sheets": sheets, "timeline_entry": entry.to_dict()}

                sheet_name = str(p.get("sheet") or wb.sheetnames[0])
                ws = wb[sheet_name]
                if op in {"read", "read_range"}:
                    max_r = int(p.get("max_rows") or 30)
                    max_c = int(p.get("max_cols") or 12)
                    rows = [[ws.cell(r, c).value for c in range(1, min(max_c, ws.max_column or 1) + 1)] for r in range(1, min(max_r, ws.max_row or 1) + 1)]
                    entry = self._record_step(sess, action="excel:read_range", target=f"{src.name}!{sheet_name}", status="ok", started=started, verified=True, verification_detail=f"读取 {len(rows)} 行数据")
                    return {"ok": True, "verified": True, "sheet": sheet_name, "rows": rows, "timeline_entry": entry.to_dict()}

                out_path = src.with_name(f"{src.stem}.edited{src.suffix}") if copy_first else src
                if not copy_first and self.sandbox is not None:
                    self.sandbox.backup_before_write(src, conversation_id=sess.conversation_id, task_id="computer-excel")

                updates: dict[str, Any] = dict(p.get("cells") or {})
                for coord, val in updates.items():
                    ws[str(coord)] = val
                appended = 0
                for row in list(p.get("append_rows") or []):
                    ws.append(list(row))
                    appended += 1
                wb.save(str(out_path))
            finally:
                wb.close()

            # C16 readback verification
            vb = openpyxl.load_workbook(str(out_path))
            try:
                vws = vb[sheet_name]
                checks_ok = all(vws[str(coord)].value == val for coord, val in updates.items())
            finally:
                vb.close()
            entry = self._record_step(sess, action=f"excel:{op}", target=f"{out_path.name}!{sheet_name}", status="ok" if checks_ok else "failed", started=started, verified=checks_ok, verification_detail=f"已保存 {out_path.name} 并回读校验通过（更新 {len(updates)} 格 / 追加 {appended} 行）" if checks_ok else "回读校验不匹配")
            return {"ok": checks_ok, "verified": checks_ok, "output_path": str(out_path), "updated_cells": len(updates), "appended_rows": appended, "timeline_entry": entry.to_dict()}

        # C15 PDF reading & search
        if kind == "pdf":
            import fitz

            doc = fitz.open(str(src))
            try:
                total_pages = len(doc)
                if op == "search_text":
                    query = str(p.get("query") or "").strip()
                    if not query:
                        entry = self._record_step(sess, action="pdf:search_text", target=src.name, status="failed", started=started, failure_reason="PDF 检索缺少 query 参数。")
                        return {"ok": False, "reason": entry.failure_reason, "timeline_entry": entry.to_dict()}
                    matches: list[dict[str, Any]] = []
                    for idx in range(total_pages):
                        page = doc[idx]
                        rects = page.search_for(query)
                        if rects:
                            text = page.get_text("text")
                            pos = text.lower().find(query.lower())
                            snippet = text[max(0, pos - 40) : pos + len(query) + 80].replace("\n", " ") if pos >= 0 else ""
                            matches.append({"page": idx + 1, "hits": len(rects), "snippet": snippet})
                    entry = self._record_step(sess, action="pdf:search_text", target=f"{src.name} ({query})", status="ok", started=started, verified=True, verification_detail=f"检索 {total_pages} 页，命中 {len(matches)} 页")
                    return {"ok": True, "verified": True, "total_pages": total_pages, "query": query, "matches": matches, "timeline_entry": entry.to_dict()}

                page_no = max(1, min(total_pages, int(p.get("page") or 1)))
                text = doc[page_no - 1].get_text("text") if total_pages else ""
                entry = self._record_step(sess, action="pdf:read_page", target=f"{src.name}#p{page_no}", status="ok", started=started, verified=True, verification_detail=f"读取第 {page_no}/{total_pages} 页（{len(text)} 字符）")
                return {"ok": True, "verified": True, "total_pages": total_pages, "page": page_no, "text": text, "timeline_entry": entry.to_dict()}
            finally:
                doc.close()

        raise ValueError(f"Unknown office kind: {kind}")

    @staticmethod
    def _locate_control(controls: list[UIControl], *, control_id: str | None = None, name: str | None = None, role: str | None = None) -> UIControl | None:
        if control_id:
            for c in controls:
                if c.control_id == control_id:
                    return c
        if name:
            name_l = name.strip().lower()
            for c in controls:
                if name_l in (c.name or "").lower() and (not role or role.lower() in (c.role or "").lower()):
                    return c
        if role:
            role_l = role.strip().lower()
            for c in controls:
                if role_l in (c.role or "").lower():
                    return c
        return None

    # ─── Status & Timeline (C20) ─────────────────────────────────────────────

    def timeline(self, conversation_id: str, limit: int = 50) -> list[dict[str, Any]]:
        sess = self._session(conversation_id)
        return [e.to_dict() for e in sess.timeline[-max(1, min(200, int(limit))) :]]

    def status(self, conversation_id: str, *, force_recheck: bool = False) -> dict[str, Any]:
        sess = self._session(conversation_id)
        recheck_info: dict[str, Any] | None = None
        if force_recheck:
            recheck_info = self.recheck_state(sess.conversation_id)
            self.screenshots.prune()
            self._last_prune_at = time.monotonic()
            # recheck_state already refreshed OS permissions; reuse fresh cache entry
            perms = self.get_system_permissions(force_refresh=False)
        else:
            now_mono = time.monotonic()
            if (now_mono - self._last_prune_at) >= self._prune_interval_s:
                self.screenshots.prune()
                self._last_prune_at = now_mono
            perms = self.get_system_permissions(force_refresh=False)

        latest_shot = self.screenshots.latest(sess.conversation_id, skip_prune=True)
        err_payload = sess.last_error
        if err_payload is None:
            pending_cp = bool(sess.checkpoint and (sess.checkpoint.pending_action or sess.checkpoint.receipt))
            if (
                sess.state in {"paused_window_closed", "paused_identity_change", "paused_focus_lost", "emergency_stopped"}
                or pending_cp
                or perms.get("accessibility") is False
                or perms.get("screen_recording") is False
            ):
                err_payload = classify_computer_error(
                    sess.pause_reason,
                    state=sess.state,
                    permissions=perms,
                    pending_action=pending_cp,
                )

        out: dict[str, Any] = {
            "session": sess.to_dict(),
            "cursor": dict(sess.last_cursor) if sess.last_cursor else None,
            "emergency_stopped": self._emergency_stopped_global or sess.state == "emergency_stopped",
            "emergency_hotkey": "Ctrl+Alt+Shift+Esc (Windows) / ⌃⌥⇧Esc (macOS) · ⌘⇧Esc / Ctrl+Shift+Esc",
            "latest_preview": latest_shot.to_dict() if latest_shot else None,
            "retained_screenshots": self.screenshots.count(sess.conversation_id, skip_prune=True),
            "pending_approvals": self.approvals.pending_for(sess.conversation_id),
            "timeline": self.timeline(sess.conversation_id, limit=30),
            "platform_capabilities": self.adapter.platform_capabilities(),
            "system_permissions": perms,
            "error": err_payload,
        }
        if recheck_info is not None:
            out["recheck"] = recheck_info
        return out
