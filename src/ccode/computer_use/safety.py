"""Computer Use Safety, Approval Cards, High-Risk Confirmation, Auth Handoff, C17 Emergency Stop & C18 Takeover."""
from __future__ import annotations

import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

ApprovalDecisionKind = Literal["deny", "allow_once", "allow_session", "allow_task"]

# Roadmap-mandated high-risk actions requiring extra confirmation (NEVER session-remembered)
HIGH_RISK_ACTION_TYPES = frozenset({
    "delete",
    "overwrite",
    "batch_move",
    "send_message",
    "upload",
    "system_settings",
    "install",
    "payment",
    "account_action",
})

_HIGH_RISK_TEXT_RE = re.compile(
    r"(?:\b(?:delete|remove|erase|overwrite|replace\s+all|batch\s+move|send\s+email|send\s+message|"
    r"upload|publish|system\s+settings|preferences|install|uninstall|pay|checkout|purchase|transfer|billing|"
    r"sign\s*out|delete\s+account|change\s+password)\b|"
    r"删除|清空|覆盖|批量移动|外发|发送消息|发送邮件|上传|系统设置|偏好设置|安装|卸载|付款|支付|结账|转账|账号操作|注销)",
    re.IGNORECASE,
)

# Roadmap-mandated identity/secret prompts that MUST hand control back to the user
_AUTH_HANDOFF_RE = re.compile(
    r"(?:\b(?:password|passcode|captcha|recaptcha|turnstile|hcaptcha|otp|2fa|mfa|totp|"
    r"verification\s*code|authenticate|biometric|touch\s*id|face\s*id|sign\s*in\s*prompt)\b|"
    r"密码|口令|验证码|图形验证|人机验证|动态码|双重验证|身份验证|指纹|刷脸|安全确认)",
    re.IGNORECASE,
)

_HOTKEY_ALIASES: dict[str, str] = {
    "control": "ctrl",
    "ctl": "ctrl",
    "command": "cmd",
    "super": "meta",
    "win": "meta",
    "windows": "meta",
    "option": "alt",
    "opt": "alt",
    "del": "delete",
    "escape": "esc",
    "return": "enter",
}

_DANGEROUS_HOTKEY_SETS: tuple[frozenset[str], ...] = (
    frozenset({"alt", "f4"}),
    frozenset({"cmd", "q"}),
    frozenset({"meta", "q"}),
    frozenset({"ctrl", "q"}),
    frozenset({"ctrl", "alt", "delete"}),
    frozenset({"ctrl", "alt", "end"}),
    frozenset({"cmd", "alt", "esc"}),
    frozenset({"delete"}),
    frozenset({"shift", "delete"}),
    frozenset({"ctrl", "shift", "delete"}),
    frozenset({"cmd", "backspace"}),
    frozenset({"cmd", "delete"}),
    frozenset({"meta", "r"}),
)


def normalize_hotkey_keys(keys: list[str] | tuple[str, ...] | str) -> list[str]:
    """Normalize a hotkey combo into lowercase non-empty tokens."""
    if isinstance(keys, str):
        raw_items = re.split(r"[\s+]+", keys.strip())
    else:
        raw_items = [str(k or "").strip() for k in (keys or [])]
    out: list[str] = []
    for item in raw_items:
        tok = item.strip().lower()
        if not tok:
            continue
        out.append(tok)
    return out


def is_dangerous_hotkey(keys: list[str] | tuple[str, ...] | str) -> bool:
    """CU-14: Identify destructive or system-critical shortcuts requiring high-risk confirmation."""
    tokens = normalize_hotkey_keys(keys)
    if not tokens:
        return False
    canonical = frozenset(_HOTKEY_ALIASES.get(tok, tok) for tok in tokens)
    return canonical in _DANGEROUS_HOTKEY_SETS


def classify_action_risk(action: str, target: str = "", purpose: str = "") -> dict[str, Any]:
    """Classify whether an action requires extra confirmation or mandatory handoff to user."""
    combined = f"{action} {target} {purpose}"
    if _AUTH_HANDOFF_RE.search(combined):
        return {
            "risk_level": "handoff_required",
            "handoff_to_user": True,
            "requires_extra_confirm": True,
            "allow_session_scope": False,
            "reason": "涉及密码、验证码或身份验证，已自动暂停并交还用户手动完成。",
        }
    act_l = (action or "").strip().lower()
    if act_l == "hotkey" and is_dangerous_hotkey(target):
        return {
            "risk_level": "high",
            "handoff_to_user": False,
            "requires_extra_confirm": True,
            "allow_session_scope": False,
            "reason": "高风险快捷键（关闭应用/删除/系统中断），需要额外确认且不可记住本次会话。",
        }
    if act_l in HIGH_RISK_ACTION_TYPES or _HIGH_RISK_TEXT_RE.search(combined):
        return {
            "risk_level": "high",
            "handoff_to_user": False,
            "requires_extra_confirm": True,
            "allow_session_scope": False,
            "reason": "高风险操作（删除/覆盖/批量移动/外发/上传/系统设置/安装/付款/账号操作），需要额外确认且不可记住本次会话。",
        }
    return {
        "risk_level": "standard",
        "handoff_to_user": False,
        "requires_extra_confirm": False,
        "allow_session_scope": True,
        "reason": "受控桌面操作，需在已授权应用范围内确认执行。",
    }


@dataclass(slots=True)
class ComputerApprovalCard:
    """In-conversation approval card contract: action, scope, purpose, data destination, and options."""
    token: str
    conversation_id: str
    action: str
    scope: str
    purpose: str
    data_destination: str
    risk_level: str
    requires_extra_confirm: bool
    allow_session_scope: bool
    automatic: bool = False
    window_title: str = ""
    allow_task_scope: bool = False
    task_granted: bool = False
    visual_target: dict[str, Any] | None = None
    target: str = ""
    status: Literal["pending", "allowed_once", "allowed_session", "denied", "timed_out", "cancelled"] = "pending"
    created_at: float = field(default_factory=time.time)
    expires_at: float = field(default_factory=lambda: time.time() + 90.0)
    resolved_at: float | None = None

    def is_expired(self, now: float | None = None) -> bool:
        return (now if now is not None else time.time()) > self.expires_at

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ApprovalGate:
    """Manages Computer Use approval cards, timeouts, extra confirmations, and session-scoped grants."""

    def __init__(self, *, default_timeout_s: float = 90.0) -> None:
        self.default_timeout_s = max(0.01, float(default_timeout_s))
        self._pending: dict[str, ComputerApprovalCard] = {}
        self._session_grants: dict[str, set[str]] = {}

    def _grant_key(self, action: str, scope: str) -> str:
        return f"{action.strip().lower()}::{scope.strip().lower()}"

    def has_session_grant(self, conversation_id: str, action: str, scope: str, *, allow_session_scope: bool) -> bool:
        if not allow_session_scope:
            return False
        return self._grant_key(action, scope) in self._session_grants.get(conversation_id, set())

    def create_card(
        self,
        *,
        conversation_id: str,
        action: str,
        scope: str,
        purpose: str,
        data_destination: str,
        target: str = "",
        timeout_s: float | None = None,
        automatic: bool = False,
        visual_target: dict[str, Any] | None = None,
    ) -> ComputerApprovalCard:
        risk = classify_action_risk(action, target, purpose)
        now = time.time()
        card = ComputerApprovalCard(
            token=uuid.uuid4().hex[:14],
            conversation_id=conversation_id,
            action=action,
            scope=scope,
            purpose=purpose or f"执行 {action}",
            data_destination=data_destination or "仅本机已授权应用（不上传外部服务）",
            risk_level=risk["risk_level"],
            requires_extra_confirm=bool(risk["requires_extra_confirm"]),
            automatic=automatic,
            allow_task_scope=automatic and action in {"click", "type_text", "scroll", "hotkey"} and risk["risk_level"] == "standard",
            visual_target=visual_target,
            allow_session_scope=not automatic and bool(risk["allow_session_scope"]),
            target=target,
            created_at=now,
            expires_at=now + (timeout_s if timeout_s is not None else self.default_timeout_s),
        )
        self._pending[card.token] = card
        return card

    def create_task_token(
        self,
        *,
        conversation_id: str,
        action: str,
        scope: str,
        purpose: str,
        data_destination: str,
        target: str = "",
        timeout_s: float | None = None,
        visual_target: dict[str, Any] | None = None,
    ) -> ComputerApprovalCard:
        """Create a single-use automatic token already in allowed_once state for task-scoped standard actions.

        Never enters pending state, cannot bypass high-risk or handoff checks, and cannot be reused.
        """
        risk = classify_action_risk(action, target, purpose)
        if risk["handoff_to_user"] or risk["risk_level"] != "standard":
            raise PermissionError(risk["reason"])
        now = time.time()
        card = ComputerApprovalCard(
            token=uuid.uuid4().hex[:14],
            conversation_id=conversation_id,
            action=action,
            scope=scope,
            purpose=purpose or f"执行 {action}",
            data_destination=data_destination or "仅本机已授权应用（不上传外部服务）",
            risk_level=risk["risk_level"],
            requires_extra_confirm=False,
            automatic=True,
            visual_target=visual_target,
            allow_session_scope=False,
            target=target,
            status="allowed_once",
            created_at=now,
            expires_at=now + (timeout_s if timeout_s is not None else self.default_timeout_s),
            resolved_at=now,
        )
        self._pending[card.token] = card
        return card

    def resolve(
        self,
        token: str,
        decision: ApprovalDecisionKind,
        *,
        extra_confirmed: bool = False,
        now: float | None = None,
    ) -> ComputerApprovalCard:
        card = self._pending.get(token)
        if card is None:
            raise KeyError("审批卡不存在或已失效。")
        if card.status != "pending":
            return card
        ts = now if now is not None else time.time()
        if card.is_expired(ts):
            card.status = "timed_out"
            card.resolved_at = ts
            return card

        if decision == "deny":
            card.status = "denied"
            card.resolved_at = ts
            return card

        if card.requires_extra_confirm and not extra_confirmed:
            raise PermissionError("高风险操作必须勾选额外二次确认后才能批准。")

        if decision == "allow_task":
            if not card.allow_task_scope:
                raise PermissionError("此操作不支持本任务授权。")
            card.task_granted = True
        if decision == "allow_session":
            if not card.allow_session_scope:
                raise PermissionError("该操作不可设置「本次会话允许」，仅支持单次确认。")
            self._session_grants.setdefault(card.conversation_id, set()).add(self._grant_key(card.action, card.scope))
            card.status = "allowed_session"
        else:
            card.status = "allowed_once"
        card.resolved_at = ts
        return card

    def get(self, token: str) -> ComputerApprovalCard | None:
        card = self._pending.get(token)
        if card is not None and card.status == "pending" and card.is_expired():
            card.status = "timed_out"
            card.resolved_at = time.time()
        return card

    def pending_for(self, conversation_id: str) -> list[dict[str, Any]]:
        now = time.time()
        out: list[dict[str, Any]] = []
        for card in self._pending.values():
            if card.conversation_id != conversation_id:
                continue
            if card.status == "pending" and card.is_expired(now):
                card.status = "timed_out"
                card.resolved_at = now
            if card.status == "pending":
                out.append(card.to_dict())
        return out

    def cancel_conversation(self, conversation_id: str) -> int:
        cancelled = 0
        now = time.time()
        for card in self._pending.values():
            if card.conversation_id == conversation_id and card.status == "pending":
                card.status = "cancelled"
                card.resolved_at = now
                cancelled += 1
        self._session_grants.pop(conversation_id, None)
        return cancelled

    def cancel_all(self) -> int:
        cancelled = 0
        now = time.time()
        for card in self._pending.values():
            if card.status == "pending":
                card.status = "cancelled"
                card.resolved_at = now
                cancelled += 1
        self._session_grants.clear()
        return cancelled
