"""CU-23: Strict allowlist sanitized diagnostic report builder for Computer Use.

Guarantees zero leakage of screenshots, base64/data URIs, file contents, API tokens,
account IDs/emails, window titles, user prompts, or full local filesystem paths.
"""
from __future__ import annotations

import platform
import re
import sys
from datetime import datetime, timezone
from typing import Any

from .feedback import CANONICAL_ERROR_CATEGORIES, classify_computer_error

STAGE_DURATION_KEYS: tuple[str, ...] = (
    "queue_ms",
    "window_ms",
    "controls_ms",
    "capture_ms",
    "first_frame_ms",
    "first_status_ms",
    "plan_ms",
    "model_ms",
    "exec_ms",
    "verification_ms",
)

_ALLOWED_PHASES = frozenset({
    "idle",
    "preflight",
    "auto_mode",
    "launch",
    "authorize",
    "approval",
    "observe",
    "planning",
    "execute",
    "wait",
    "switch",
    "focus",
    "verified",
    "preview",
    "end",
})

_ALLOWED_ACTION_TYPES = frozenset({
    "click",
    "click_point",
    "visual_click",
    "type_text",
    "type_point",
    "scroll",
    "hotkey",
    "drag_drop",
    "switch_app",
    "switch_window",
    "observe",
    "preview",
    "browser_office",
    "word",
    "excel",
    "pdf",
    "unknown",
})

_ALLOWED_VERIFICATION_STATUS = frozenset({
    "ok",
    "failed",
    "blocked",
    "paused",
    "awaiting_approval",
    "handoff_user",
    "verified",
    "unconfirmed",
    "unknown",
})

_SCRUB_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"data:image/[A-Za-z0-9.+-]+;base64,[A-Za-z0-9+/=]+", re.I), "[REDACTED_DATA_URI]"),
    (re.compile(r"\b(?:sk-ant-[A-Za-z0-9_\-]{8,}|sk-[A-Za-z0-9_\-]{10,}|ghp_[A-Za-z0-9]{16,}|AIza[A-Za-z0-9_\-]{20,}|AKIA[0-9A-Z]{16})\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"Bearer\s+[A-Za-z0-9._\-+/=]{6,}", re.I), "Bearer [REDACTED_TOKEN]"),
    (re.compile(r"(?:api[_\s-]?key|access[_\s-]?token|secret|password|token)\s*[:=]\s*\S+", re.I), "[REDACTED_SECRET]"),
    (re.compile(r"[A-Za-z]:\\(?:Users|Documents and Settings|ProgramData|Windows)[^\s\"'`,;)}\]]*", re.I), "[REDACTED_PATH]"),
    (re.compile(r"[A-Za-z]:/(?:Users|ProgramData|Windows)[^\s\"'`,;)}\]]*", re.I), "[REDACTED_PATH]"),
    (re.compile(r"/(?:Users|home|private|var/folders|tmp)/[^\s\"'`,;)}\]]*"), "[REDACTED_PATH]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"\b[A-Za-z0-9+/]{48,}={0,2}\b"), "[REDACTED_BLOB]"),
)


def scrub_diagnostic_text(value: str, *, max_len: int = 120) -> str:
    """Scrub tokens, local paths, emails, and base64 blobs from any diagnostic metadata string."""
    text = str(value or "").strip()
    for pat, repl in _SCRUB_PATTERNS:
        text = pat.sub(repl, text)
    return text[:max_len]


def _extract_duration_ms(metrics: dict[str, Any] | None) -> dict[str, int]:
    src = metrics if isinstance(metrics, dict) else {}
    stages = src.get("stages") if isinstance(src.get("stages"), dict) else {}
    out: dict[str, int] = {}
    for key in STAGE_DURATION_KEYS:
        raw = src.get(key)
        if raw is None and key in stages and isinstance(stages[key], dict):
            raw = stages[key].get("total_ms")
            if raw is None:
                raw = stages[key].get("last_ms")
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            out[key] = max(0, int(round(raw)))
    return out


def _extract_permissions(permissions: dict[str, Any] | None) -> dict[str, bool]:
    src = permissions if isinstance(permissions, dict) else {}
    out: dict[str, bool] = {}
    items = src.get("items") if isinstance(src.get("items"), list) else []
    item_map = {
        str(it.get("id") or ""): bool(it.get("granted"))
        for it in items
        if isinstance(it, dict) and isinstance(it.get("granted"), bool)
    }
    for key in ("accessibility", "screen_recording", "all_granted", "elevated", "supported"):
        val = src.get(key)
        if isinstance(val, bool):
            out[key] = val
        elif key in item_map:
            out[key] = item_map[key]
    return out


def _extract_failed_step(timeline: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    entries = timeline if isinstance(timeline, list) else []
    for idx in range(len(entries) - 1, -1, -1):
        entry = entries[idx]
        if not isinstance(entry, dict):
            continue
        status = str(entry.get("status") or "").strip().lower()
        verified = bool(entry.get("verified"))
        if status in {"failed", "blocked", "paused", "handoff_user"} or (status == "ok" and not verified):
            raw_act = str(entry.get("action") or "unknown").strip().lower().split(":", 1)[0]
            action_type = raw_act if raw_act in _ALLOWED_ACTION_TYPES else "unknown"
            ver_status = status if status in _ALLOWED_VERIFICATION_STATUS else ("verified" if verified else "unconfirmed")
            reason_raw = str(entry.get("failure_reason") or "")
            classified = classify_computer_error(reason_raw)
            reason_code = classified["category"] if classified else "action_unconfirmed"
            return {
                "step": idx + 1,
                "action_type": action_type,
                "verification_status": ver_status,
                "reason_code": reason_code,
            }
    return None


def build_status_diagnostic(
    *,
    version: str,
    metrics: dict[str, Any] | None = None,
    platform_name: str | None = None,
) -> dict[str, Any]:
    """Compact 5-key status diagnostic embedded in `/api/computer/status`."""
    src = metrics if isinstance(metrics, dict) else {}
    raw_phase = str(src.get("phase") or "idle").strip().lower()
    phase = raw_phase if raw_phase in _ALLOWED_PHASES else "idle"
    raw_cat = str(src.get("category") or "none").strip().lower()
    category = raw_cat if raw_cat in CANONICAL_ERROR_CATEGORIES or raw_cat == "none" else "action_unconfirmed"
    return {
        "version": scrub_diagnostic_text(version, max_len=40),
        "platform": scrub_diagnostic_text(platform_name or sys.platform, max_len=32),
        "phase": phase,
        "category": category,
        "duration_ms": _extract_duration_ms(src),
    }


def build_sanitized_diagnostic(
    *,
    version: str,
    platform_name: str | None = None,
    os_version: str | None = None,
    session: dict[str, Any] | None = None,
    metrics: dict[str, Any] | None = None,
    permissions: dict[str, Any] | None = None,
    timeline: list[dict[str, Any]] | None = None,
    error: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the strict-allowlist CU-23 diagnostic payload for `/api/computer/diagnostic`."""
    sess = session if isinstance(session, dict) else {}
    src_metrics = metrics if isinstance(metrics, dict) else (sess.get("metrics") if isinstance(sess.get("metrics"), dict) else {})
    compact = build_status_diagnostic(version=version, metrics=src_metrics, platform_name=platform_name)

    err_cat = ""
    if isinstance(error, dict) and str(error.get("category") or "") in CANONICAL_ERROR_CATEGORIES:
        err_cat = str(error["category"])
    category = err_cat or compact["category"]
    if category not in CANONICAL_ERROR_CATEGORIES and category != "none":
        category = "action_unconfirmed"

    raw_os = os_version if os_version is not None else f"{platform.system()} {platform.release()}".strip()
    return {
        "version": compact["version"],
        "platform": compact["platform"],
        "os_version": scrub_diagnostic_text(raw_os, max_len=80),
        "phase": compact["phase"],
        "category": category,
        "failed_step": _extract_failed_step(timeline),
        "permissions": _extract_permissions(permissions),
        "duration_ms": compact["duration_ms"],
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
