"""Isolated Claude (Anthropic) account OAuth login, model discovery, quota tracking, and chat transport."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ccode.account_profile import directory as profile_directory, profile
from ccode.configuration import account_proxy_status, apply_account_proxy, data_dir

router = APIRouter(prefix="/api/claude", tags=["claude"])

OAUTH_CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
OAUTH_AUTHORIZE_URL = "https://claude.ai/oauth/authorize"
OAUTH_TOKEN_URL = "https://console.anthropic.com/v1/oauth/token"
API_BASE_URL = "https://api.anthropic.com"
ANTHROPIC_VERSION = "2023-06-01"
OAUTH_BETA_HEADER = "oauth-2025-04-20"
MESSAGES_BETA_HEADER = "oauth-2025-04-20,interleaved-thinking-2025-05-14"
CLAUDE_USER_AGENT = "claude-code/2.1.0"
OAUTH_SCOPES = "org:create_api_key user:profile user:inference user:sessions:claude_code"

_VALID_MODEL_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{1,127}$")
_DATE_SUFFIX_RE = re.compile(r"-(\d{8})$")
_THINKING_EFFORTS = ["low", "medium", "high", "max"]

# Fallback subscription model catalog when /v1/models is restricted on a consumer OAuth token.
_FALLBACK_MODELS: list[dict[str, object]] = [
    {
        "name": "claude-sonnet-4-6",
        "label": "Claude Sonnet 4.6",
        "default": True,
        "defaultEffort": "medium",
        "efforts": list(_THINKING_EFFORTS),
    },
    {
        "name": "claude-opus-4-6",
        "label": "Claude Opus 4.6",
        "default": False,
        "defaultEffort": "medium",
        "efforts": list(_THINKING_EFFORTS),
    },
    {
        "name": "claude-haiku-4-5-20251001",
        "label": "Claude Haiku 4.5",
        "default": False,
        "defaultEffort": "medium",
        "efforts": list(_THINKING_EFFORTS),
    },
    {
        "name": "claude-sonnet-4-5-20250929",
        "label": "Claude Sonnet 4.5",
        "default": False,
        "defaultEffort": "medium",
        "efforts": list(_THINKING_EFFORTS),
    },
    {
        "name": "claude-opus-4-5-20251101",
        "label": "Claude Opus 4.5",
        "default": False,
        "defaultEffort": "medium",
        "efforts": list(_THINKING_EFFORTS),
    },
]

_login: asyncio.Task | None = None
_login_slot: str | None = None
_refresh_locks: dict[str, asyncio.Lock] = {}
_catalogs: dict[str, tuple[float, list[dict[str, object]]]] = {}
_profiles: dict[str, tuple[float, dict[str, object]]] = {}
_usage_cache: dict[str, tuple[float, dict[str, object]]] = {}
_usage_backoff: dict[str, float] = {}


class ClaudeImportRequest(BaseModel):
    source: str = Field(default="", max_length=32)
    token: str = Field(default="", max_length=4096)


def home() -> Path:
    path = data_dir(str(Path.home() / ".ccode")).expanduser().resolve() / profile_directory("claude-account")
    path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            path.chmod(0o700)
        except OSError:
            pass
    return path


def credentials_path() -> Path:
    return home() / "credentials.json"


def has_saved_credentials(slot: str | None = None) -> bool:
    tok = profile.set(slot) if slot is not None else None
    try:
        base = data_dir(str(Path.home() / ".ccode")).expanduser().resolve()
        path = base / profile_directory("claude-account") / "credentials.json"
        return path.is_file()
    finally:
        if tok is not None:
            profile.reset(tok)


def _write_credentials(oauth: dict[str, object]) -> None:
    path = credentials_path()
    payload = {"claudeAiOauth": oauth}
    tmp = path.with_suffix(".json.tmp")
    raw = json.dumps(payload, ensure_ascii=False, indent=2)
    tmp.write_text(raw, encoding="utf-8")
    if os.name != "nt":
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
    tmp.replace(path)
    if os.name != "nt":
        try:
            path.chmod(0o600)
        except OSError:
            pass


def read_credentials() -> dict[str, object] | None:
    path = credentials_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    oauth = data.get("claudeAiOauth")
    if isinstance(oauth, dict) and str(oauth.get("accessToken") or "").strip():
        return dict(oauth)
    if str(data.get("accessToken") or "").strip():
        return dict(data)
    return None


def delete_credentials() -> None:
    path = credentials_path()
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _effective_proxy_url() -> str | None:
    try:
        info = account_proxy_status(probe_ports=True)
        url = str(info.get("effective") or "").strip()
        return url or None
    except Exception:
        return None


def _http_client(*, timeout: float = 20.0) -> httpx.AsyncClient:
    proxy_url = _effective_proxy_url()
    kwargs: dict[str, object] = {
        "timeout": httpx.Timeout(timeout, connect=min(10.0, timeout)),
        "trust_env": False,
        "follow_redirects": True,
    }
    if proxy_url:
        kwargs["proxy"] = proxy_url
    return httpx.AsyncClient(**kwargs)


def _pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def _auth_mode(creds: dict[str, object]) -> str:
    mode = str(creds.get("authMode") or "").strip().lower()
    if mode in {"oauth", "setup_token", "api_key"}:
        return mode
    tok = str(creds.get("accessToken") or "").strip()
    if tok.startswith("sk-ant-api"):
        return "api_key"
    if tok.startswith("sk-ant-oat"):
        return "setup_token"
    return "oauth"


def _auth_headers(creds: dict[str, object], *, beta: str = OAUTH_BETA_HEADER, include_version: bool = True) -> dict[str, str]:
    token = str(creds.get("accessToken") or "").strip()
    headers = {
        "Accept": "application/json",
        "User-Agent": CLAUDE_USER_AGENT,
    }
    if include_version:
        headers["anthropic-version"] = ANTHROPIC_VERSION
    if _auth_mode(creds) == "api_key":
        headers["x-api-key"] = token
    else:
        headers["Authorization"] = f"Bearer {token}"
        if beta:
            headers["anthropic-beta"] = beta
    return headers


def _parse_iso_ts(raw: object) -> float | None:
    if isinstance(raw, (int, float)) and raw > 0:
        val = float(raw)
        return val / 1000.0 if val > 1e12 else val
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        num = float(text)
        if num > 0:
            return num / 1000.0 if num > 1e12 else num
    except ValueError:
        pass
    try:
        iso = text[:-1] + "+00:00" if text.endswith("Z") else text
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except ValueError:
        return None


def _normalize_pct(raw: object) -> float | None:
    if not isinstance(raw, (int, float)):
        try:
            raw = float(str(raw).strip())
        except (ValueError, TypeError):
            return None
    val = float(raw)
    if val < 0:
        return None
    # Unified ratelimit headers sometimes report 0.0-1.0 fraction while /api/oauth/usage reports 0-100%.
    if 0.0 < val <= 1.0:
        # Careful: utilization=1.0 in /api/oauth/usage means 1.0% (not 100%), so callers distinguish.
        return round(val, 1)
    return round(min(100.0, val), 1)


def parse_usage_payload(payload: object) -> tuple[list[dict[str, object]], bool, dict[str, object] | None]:
    """Parse Anthropic /api/oauth/usage JSON into standardized ccode quota windows."""
    if not isinstance(payload, dict):
        return [], False, None

    specs = [
        ("five_hour", "5小时", "Session (5h)", 300),
        ("seven_day", "本周", "Weekly", 10080),
        ("seven_day_sonnet", "本周 Sonnet", "Weekly (Sonnet)", 10080),
        ("seven_day_opus", "本周 Opus", "Weekly (Opus)", 10080),
        ("seven_day_cowork", "本周 Cowork", "Weekly (Cowork)", 10080),
    ]
    windows: list[dict[str, object]] = []
    blocked = False
    for key, label, name, mins in specs:
        entry = payload.get(key)
        if not isinstance(entry, dict):
            continue
        util_raw = entry.get("utilization")
        if not isinstance(util_raw, (int, float)):
            continue
        used = max(0.0, min(100.0, round(float(util_raw), 1)))
        remaining = max(0.0, min(100.0, round(100.0 - used, 1)))
        resets_at = _parse_iso_ts(entry.get("resets_at") or entry.get("resetsAt"))
        windows.append({
            "key": key,
            "label": label,
            "name": name,
            "minutes": mins,
            "used": used,
            "remaining": remaining,
            "resetsAt": resets_at,
        })
        if key in {"five_hour", "seven_day"} and used >= 100.0:
            blocked = True

    extra_raw = payload.get("extra_usage")
    extra: dict[str, object] | None = None
    if isinstance(extra_raw, dict) and extra_raw.get("is_enabled"):
        extra = {
            "enabled": True,
            "monthlyLimit": extra_raw.get("monthly_limit"),
            "usedCredits": extra_raw.get("used_credits"),
            "utilization": extra_raw.get("utilization"),
        }
        blocked = False

    return windows, blocked, extra


def parse_ratelimit_headers(headers: httpx.Headers | dict[str, str]) -> list[dict[str, object]]:
    """Extract live 5h/7d utilization windows from Anthropic unified ratelimit response headers."""
    lowered = {str(k).lower(): str(v) for k, v in headers.items()}
    windows: list[dict[str, object]] = []
    for prefix, key, label, name, mins in (
        ("5h", "five_hour", "5小时", "Session (5h)", 300),
        ("7d", "seven_day", "本周", "Weekly", 10080),
    ):
        raw_util = lowered.get(f"anthropic-ratelimit-unified-{prefix}-utilization")
        if raw_util is None:
            continue
        try:
            num = float(raw_util.strip())
        except ValueError:
            continue
        used = num * 100.0 if 0.0 <= num <= 1.0 else num
        used = max(0.0, min(100.0, round(used, 1)))
        remaining = max(0.0, min(100.0, round(100.0 - used, 1)))
        resets_at = _parse_iso_ts(lowered.get(f"anthropic-ratelimit-unified-{prefix}-reset"))
        windows.append({
            "key": key,
            "label": label,
            "name": name,
            "minutes": mins,
            "used": used,
            "remaining": remaining,
            "resetsAt": resets_at,
        })
    return windows


def _friendly_model_label(model_id: str, display_name: str = "") -> str:
    clean_disp = str(display_name or "").strip()
    if clean_disp:
        return clean_disp
    base = _DATE_SUFFIX_RE.sub("", model_id.strip())
    parts = base.split("-")
    if len(parts) >= 4 and parts[0] == "claude":
        # e.g. claude-sonnet-4-6 -> Claude Sonnet 4.6, claude-3-7-sonnet -> Claude 3.7 Sonnet
        if parts[1].isdigit() and parts[2].isdigit():
            family = " ".join(p.capitalize() for p in parts[3:])
            return f"Claude {parts[1]}.{parts[2]} {family}".strip()
        if parts[2].isdigit() and parts[3].isdigit():
            return f"Claude {parts[1].capitalize()} {parts[2]}.{parts[3]}"
        if parts[2].isdigit():
            return f"Claude {parts[1].capitalize()} {parts[2]}"
    return " ".join(p.capitalize() for p in parts)


def _supports_thinking(model_id: str) -> bool:
    low = model_id.lower()
    if any(tag in low for tag in ("claude-opus-4", "claude-sonnet-4", "claude-haiku-4-5", "claude-haiku-4.5", "claude-3-7-sonnet", "claude-3.7-sonnet")):
        return True
    return False


def _model_rank(model_id: str) -> tuple[int, int, str]:
    low = model_id.lower()
    ver = 0
    m = re.search(r"-(4)-(\d+)", low)
    if m:
        ver = 400 + int(m.group(2)) * 10
    elif "-4-" in low or low.endswith("-4"):
        ver = 400
    elif "3-7" in low:
        ver = 370
    elif "3-5" in low:
        ver = 350
    elif "-3-" in low:
        ver = 300
    tier = 3 if "sonnet" in low else 2 if "opus" in low else 1 if "haiku" in low else 0
    return (ver, tier, low)


def parse_models_payload(payload: object) -> list[dict[str, object]]:
    if not isinstance(payload, dict):
        return []
    raw_items = payload.get("data")
    if not isinstance(raw_items, list):
        return []
    seen: set[str] = set()
    models: list[dict[str, object]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip()
        if not mid or not mid.startswith("claude-") or mid in seen:
            continue
        seen.add(mid)
        thinking = _supports_thinking(mid)
        from ccode.context_policy import record_limit
        signal = dict(item)
        signal.setdefault("supports_tools", True)
        if "thinking" not in signal and "supports_thinking" not in signal:
            signal["thinking"] = thinking
        if thinking:
            signal.setdefault("efforts", list(_THINKING_EFFORTS))
            signal.setdefault("supports_reasoning", True)
        models.append({
            "name": mid,
            **record_limit("claude", mid, signal, "claude/models"),
            "label": _friendly_model_label(mid, str(item.get("display_name") or "")),
            "default": False,
            "defaultEffort": "medium" if thinking else None,
            "efforts": list(_THINKING_EFFORTS) if thinking else [],
            "createdAt": item.get("created_at"),
        })
    models.sort(key=lambda m: _model_rank(str(m["name"])), reverse=True)
    if models:
        default_item = next((m for m in models if "sonnet" in str(m["name"]).lower()), models[0])
        default_item["default"] = True
    return models


def _format_plan_name(creds: dict[str, object], profile_data: dict[str, object] | None = None) -> str:
    prof = profile_data or {}
    org = prof.get("organization") if isinstance(prof.get("organization"), dict) else {}
    raw = (
        org.get("organization_type")
        or prof.get("subscription_type")
        or creds.get("subscriptionType")
        or ""
    )
    text = str(raw or "").strip().lower()
    if "max" in text:
        return "Claude Max"
    if "pro" in text:
        return "Claude Pro"
    if "team" in text:
        return "Claude Team"
    if "enterprise" in text:
        return "Claude Enterprise"
    if _auth_mode(creds) == "api_key":
        return "API Key"
    if text:
        return text.replace("_", " ").title()
    return "Claude"


async def refresh_access_token(creds: dict[str, object]) -> dict[str, object] | None:
    refresh_token = str(creds.get("refreshToken") or "").strip()
    if not refresh_token:
        return None
    slot = profile.get()
    lock = _refresh_locks.setdefault(slot, asyncio.Lock())
    async with lock:
        latest = read_credentials()
        if latest and latest.get("accessToken") != creds.get("accessToken"):
            exp = _parse_iso_ts(latest.get("expiresAt"))
            if exp is None or exp - time.time() > 300:
                return latest
        body = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": OAUTH_CLIENT_ID,
        }
        async with _http_client(timeout=20.0) as client:
            resp = await client.post(
                OAUTH_TOKEN_URL,
                json=body,
                headers={"Content-Type": "application/json", "User-Agent": CLAUDE_USER_AGENT},
            )
        if resp.status_code != 200:
            return None
        try:
            data = resp.json()
        except ValueError:
            return None
        access = str(data.get("access_token") or "").strip()
        if not access:
            return None
        expires_in = int(data.get("expires_in") or 3600)
        updated = dict(creds)
        updated["accessToken"] = access
        if data.get("refresh_token"):
            updated["refreshToken"] = str(data["refresh_token"])
        updated["expiresAt"] = int((time.time() + max(60, expires_in)) * 1000)
        if isinstance(data.get("scope"), str):
            updated["scopes"] = [s for s in data["scope"].split() if s]
        _write_credentials(updated)
        return updated


async def ensure_credentials(*, force_refresh: bool = False) -> dict[str, object] | None:
    creds = read_credentials()
    if not creds:
        return None
    if _auth_mode(creds) == "api_key":
        return creds
    exp = _parse_iso_ts(creds.get("expiresAt"))
    needs_refresh = force_refresh or (exp is not None and exp - time.time() < 300)
    if needs_refresh and creds.get("refreshToken"):
        refreshed = await refresh_access_token(creds)
        if refreshed:
            return refreshed
        if force_refresh or (exp is not None and exp <= time.time()):
            return None
    return creds


async def fetch_profile(creds: dict[str, object], *, reuse: bool = True) -> dict[str, object]:
    slot = profile.get()
    if reuse:
        cached = _profiles.get(slot)
        if cached and time.monotonic() - cached[0] < 300:
            return dict(cached[1])
    if _auth_mode(creds) == "api_key":
        return {}
    try:
        async with _http_client(timeout=12.0) as client:
            resp = await client.get(
                f"{API_BASE_URL}/api/oauth/profile",
                headers=_auth_headers(creds, include_version=False),
            )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict):
                _profiles[slot] = (time.monotonic(), data)
                # Persist useful non-secret profile metadata alongside credentials.
                acct = data.get("account") if isinstance(data.get("account"), dict) else {}
                org = data.get("organization") if isinstance(data.get("organization"), dict) else {}
                changed = False
                updated = dict(creds)
                if acct.get("email") and updated.get("email") != acct.get("email"):
                    updated["email"] = str(acct["email"])
                    changed = True
                if acct.get("display_name") and updated.get("accountName") != acct.get("display_name"):
                    updated["accountName"] = str(acct["display_name"])
                    changed = True
                org_type = org.get("organization_type") or data.get("subscription_type")
                if org_type and updated.get("subscriptionType") != org_type:
                    updated["subscriptionType"] = str(org_type)
                    changed = True
                tier = org.get("rate_limit_tier")
                if tier and updated.get("rateLimitTier") != tier:
                    updated["rateLimitTier"] = str(tier)
                    changed = True
                if changed:
                    _write_credentials(updated)
                return data
    except Exception:
        pass
    return {}


async def fetch_models(creds: dict[str, object], *, reuse: bool = True) -> tuple[list[dict[str, object]], str | None, bool]:
    """Return (models, notice, auth_failed)."""
    slot = profile.get()
    if reuse:
        cached = _catalogs.get(slot)
        if cached and time.monotonic() - cached[0] < 60:
            return list(cached[1]), None, False
    try:
        async with _http_client(timeout=15.0) as client:
            resp = await client.get(
                f"{API_BASE_URL}/v1/models?limit=100",
                headers=_auth_headers(creds),
            )
        if resp.status_code == 401 and creds.get("refreshToken"):
            refreshed = await ensure_credentials(force_refresh=True)
            if not refreshed:
                return [], "Claude 登录已过期，请重新登录。", True
            async with _http_client(timeout=15.0) as client:
                resp = await client.get(
                    f"{API_BASE_URL}/v1/models?limit=100",
                    headers=_auth_headers(refreshed),
                )
        if resp.status_code == 401:
            return [], "Claude 授权已失效，请重新登录。", True
        if resp.status_code == 200:
            models = parse_models_payload(resp.json())
            if models:
                _catalogs[slot] = (time.monotonic(), models)
                return models, None, False
        # Some consumer OAuth tokens restrict /v1/models while still supporting /v1/messages & /api/oauth/usage.
        from ccode.context_policy import record_limit
        fallback = []
        for m in _FALLBACK_MODELS:
            entry = dict(m)
            mid = str(entry["name"])
            thinking = bool(entry.get("efforts")) or _supports_thinking(mid)
            record_limit("claude", mid, {"supports_tools": True, "thinking": thinking,
                                         "efforts": list(entry.get("efforts") or [])}, "claude/models")
            fallback.append(entry)
        _catalogs[slot] = (time.monotonic(), fallback)
        return fallback, None, False
    except httpx.HTTPError:
        cached = _catalogs.get(slot)
        if cached:
            return list(cached[1]), "网络波动，暂用上次获取的模型列表。", False
        return [dict(m) for m in _FALLBACK_MODELS], "未能拉取实时模型列表，已使用默认 Claude 模型清单。", False


async def fetch_usage(creds: dict[str, object], *, refresh: bool = False) -> dict[str, object]:
    """Fetch 5-hour & 7-day Claude quota windows from /api/oauth/usage with 45s cache & 429 backoff."""
    slot = profile.get()
    now = time.monotonic()
    if not refresh:
        cached = _usage_cache.get(slot)
        if cached and now - cached[0] < 45.0:
            return dict(cached[1])
    backoff_until = _usage_backoff.get(slot, 0.0)
    if now < backoff_until:
        cached = _usage_cache.get(slot)
        if cached:
            return dict(cached[1])
        return {"limits": [], "blocked": False, "notice": "额度查询频繁，稍后将自动重试。"}

    if _auth_mode(creds) == "api_key":
        result = {"limits": [], "blocked": False, "notice": "API Key 模式按量计费，无订阅 5 小时/周额度窗口。"}
        _usage_cache[slot] = (now, result)
        return result

    try:
        async with _http_client(timeout=15.0) as client:
            resp = await client.get(
                f"{API_BASE_URL}/api/oauth/usage",
                headers=_auth_headers(creds, include_version=False),
            )
        if resp.status_code == 401 and creds.get("refreshToken"):
            refreshed = await ensure_credentials(force_refresh=True)
            if refreshed:
                async with _http_client(timeout=15.0) as client:
                    resp = await client.get(
                        f"{API_BASE_URL}/api/oauth/usage",
                        headers=_auth_headers(refreshed, include_version=False),
                    )
        if resp.status_code == 429:
            retry_after = 90.0
            try:
                retry_after = max(30.0, min(300.0, float(resp.headers.get("retry-after") or 90)))
            except ValueError:
                pass
            _usage_backoff[slot] = time.monotonic() + retry_after
            cached = _usage_cache.get(slot)
            if cached:
                return dict(cached[1])
            return {"limits": [], "blocked": False, "notice": "Anthropic 额度接口限流，稍后将自动刷新。"}
        if resp.status_code == 200:
            windows, blocked, extra = parse_usage_payload(resp.json())
            result: dict[str, object] = {"limits": windows, "blocked": blocked}
            if extra:
                result["extraUsage"] = extra
            _usage_cache[slot] = (time.monotonic(), result)
            return dict(result)
    except Exception:
        cached = _usage_cache.get(slot)
        if cached:
            return dict(cached[1])
    return {"limits": [], "blocked": False}


async def clear_prepared(all_profiles: bool = False) -> None:
    if all_profiles:
        _catalogs.clear()
        _profiles.clear()
        _usage_cache.clear()
        _usage_backoff.clear()
        return
    slot = profile.get()
    _catalogs.pop(slot, None)
    _profiles.pop(slot, None)
    _usage_cache.pop(slot, None)
    _usage_backoff.pop(slot, None)


def _discover_cli_credentials() -> dict[str, object] | None:
    """Optionally read local Claude Code CLI credentials (~/.claude/.credentials.json or macOS Keychain)."""
    candidates = [
        Path.home() / ".claude" / ".credentials.json",
        Path.home() / ".claude" / "credentials.json",
    ]
    for path in candidates:
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
                if isinstance(oauth, dict) and str(oauth.get("accessToken") or "").strip():
                    return dict(oauth)
            except (OSError, ValueError):
                continue
    if sys.platform == "darwin":
        try:
            proc = subprocess.run(
                ["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
                capture_output=True, text=True, timeout=5, check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout.strip())
                oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
                if isinstance(oauth, dict) and str(oauth.get("accessToken") or "").strip():
                    return dict(oauth)
        except Exception:
            pass
    return None


def cli_credentials_available() -> bool:
    return _discover_cli_credentials() is not None


async def inspect_account(publish=None, *, refresh_usage: bool = False) -> dict[str, object]:
    creds = await ensure_credentials()
    if not creds:
        return {
            "loggedIn": False,
            "models": [],
            "limits": [],
            "cliImportAvailable": cli_credentials_available(),
        }
    prof = await fetch_profile(creds, reuse=not refresh_usage)
    plan = _format_plan_name(creds, prof)
    email = str((prof.get("account") or {}).get("email") if isinstance(prof.get("account"), dict) else "" or creds.get("email") or "").strip()
    identity = {
        "loggedIn": True,
        "plan": plan,
        "email": email or None,
        "authMode": _auth_mode(creds),
    }
    if publish:
        publish("identity", dict(identity))

    models, model_notice, auth_failed = await fetch_models(creds, reuse=not refresh_usage)
    if auth_failed:
        delete_credentials()
        await clear_prepared()
        return {
            "loggedIn": False,
            "models": [],
            "limits": [],
            "notice": model_notice,
            "cliImportAvailable": cli_credentials_available(),
        }
    result: dict[str, object] = {**identity, "models": models}
    if publish:
        publish("models", dict(result))

    usage_info = await fetch_usage(creds, refresh=refresh_usage)
    result["limits"] = usage_info.get("limits") or []
    if usage_info.get("blocked"):
        result["blocked"] = True
    if usage_info.get("extraUsage"):
        result["extraUsage"] = usage_info["extraUsage"]
    notice = model_notice or usage_info.get("notice")
    if notice:
        result["notice"] = notice
    return result


@router.get("/status")
async def status(refresh: bool = False) -> dict[str, object]:
    return await inspect_account(refresh_usage=refresh)


@router.get("/limits")
async def limits(refresh: bool = True) -> dict[str, object]:
    creds = await ensure_credentials()
    if not creds:
        return {"limits": [], "blocked": False}
    return await fetch_usage(creds, refresh=refresh)


def _callback_html(title: str, detail: str, ok: bool) -> bytes:
    accent = "#d97757" if ok else "#dc2626"
    body = (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title>"
        "<style>body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;"
        "display:grid;place-items:center;min-height:100vh;margin:0;background:#f7f7f8;color:#111}"
        ".card{max-width:420px;padding:28px 32px;border-radius:16px;background:#fff;"
        "box-shadow:0 12px 36px rgba(0,0,0,.08);text-align:center}"
        f"h2{{margin:0 0 10px;font-size:19px;color:{accent}}}p{{margin:0;color:#555;font-size:14px;line-height:1.6}}</style>"
        f"</head><body><div class='card'><h2>{html.escape(title)}</h2><p>{html.escape(detail)}</p></div></body></html>"
    ).encode("utf-8")
    header = (
        f"HTTP/1.1 {'200 OK' if ok else '400 Bad Request'}\r\n"
        "Content-Type: text/html; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\n"
        "Connection: close\r\n\r\n"
    ).encode("ascii")
    return header + body


async def _exchange_oauth_code(code: str, state: str, verifier: str, redirect_uri: str) -> dict[str, object]:
    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "state": state,
        "client_id": OAUTH_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
    }
    try:
        async with _http_client(timeout=25.0) as client:
            resp = await client.post(
                OAUTH_TOKEN_URL,
                json=payload,
                headers={"Content-Type": "application/json", "User-Agent": CLAUDE_USER_AGENT},
            )
    except httpx.HTTPError as exc:
        raise HTTPException(502, "无法连接 Anthropic 授权服务，请检查账号网络代理后重试。") from exc
    if resp.status_code != 200:
        detail = ""
        try:
            err_json = resp.json()
            detail = str(err_json.get("error_description") or err_json.get("error") or "")
        except ValueError:
            detail = resp.text[:160]
        raise HTTPException(401, f"Claude 授权换取令牌失败（HTTP {resp.status_code}）{('：' + detail) if detail else ''}。")
    try:
        data = resp.json()
    except ValueError as exc:
        raise HTTPException(502, "Anthropic 授权服务返回了无效数据。") from exc
    access = str(data.get("access_token") or "").strip()
    if not access:
        raise HTTPException(401, "Anthropic 未返回有效的访问令牌，请重试。")
    expires_in = int(data.get("expires_in") or 3600)
    acct = data.get("account") if isinstance(data.get("account"), dict) else {}
    org = data.get("organization") if isinstance(data.get("organization"), dict) else {}
    creds: dict[str, object] = {
        "accessToken": access,
        "refreshToken": str(data.get("refresh_token") or ""),
        "expiresAt": int((time.time() + max(60, expires_in)) * 1000),
        "scopes": [s for s in str(data.get("scope") or OAUTH_SCOPES).split() if s],
        "authMode": "oauth",
    }
    if acct.get("email_address") or acct.get("email"):
        creds["email"] = str(acct.get("email_address") or acct.get("email"))
    if org.get("name"):
        creds["accountName"] = str(org["name"])
    _write_credentials(creds)
    return creds


async def authorize() -> dict[str, object]:
    verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(24)
    loop = asyncio.get_running_loop()
    result_future: asyncio.Future[tuple[str, str]] = loop.create_future()

    async def handle_callback(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            req_line = await asyncio.wait_for(reader.readline(), 5.0)
            # Drain remaining request headers briefly
            for _ in range(32):
                line = await asyncio.wait_for(reader.readline(), 2.0)
                if line in (b"\r\n", b"\n", b""):
                    break
            parts = req_line.decode("latin1", errors="ignore").split()
            target = parts[1] if len(parts) >= 2 else "/"
            parsed = urlsplit(target)
            if parsed.path != "/callback":
                writer.write(_callback_html("无效回调", "请通过 ccode 发起 Claude 登录。", False))
                await writer.drain()
                return
            qs = parse_qs(parsed.query)
            err = (qs.get("error") or [""])[0]
            if err:
                writer.write(_callback_html("Claude 登录未完成", f"授权被拒绝或取消（{err}）。请返回 ccode 重试。", False))
                await writer.drain()
                if not result_future.done():
                    result_future.set_exception(HTTPException(401, "Claude 登录已取消或未授权。"))
                return
            code = (qs.get("code") or [""])[0].strip()
            got_state = (qs.get("state") or [""])[0].strip()
            if not code or got_state != state:
                writer.write(_callback_html("校验失败", "授权状态不匹配，请关闭页面并在 ccode 中重新登录。", False))
                await writer.drain()
                if not result_future.done():
                    result_future.set_exception(HTTPException(401, "Claude 授权校验失败，请重试。"))
                return
            writer.write(_callback_html("Claude 登录成功", "授权已完成，可以关闭此页面返回 ccode。", True))
            await writer.drain()
            if not result_future.done():
                result_future.set_result((code, got_state))
        except Exception:
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    server = await asyncio.start_server(handle_callback, host="127.0.0.1", port=0)
    try:
        sock = server.sockets[0]
        port = sock.getsockname()[1]
        redirect_uri = f"http://localhost:{port}/callback"
        query = urlencode({
            "code": "true",
            "client_id": OAUTH_CLIENT_ID,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "scope": OAUTH_SCOPES,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        })
        auth_url = f"{OAUTH_AUTHORIZE_URL}?{query}"
        parsed = urlsplit(auth_url)
        if parsed.scheme != "https" or parsed.hostname != "claude.ai":
            raise HTTPException(502, "Claude 登录地址校验失败。")
        opened = await asyncio.to_thread(webbrowser.open, auth_url)
        if not opened:
            raise HTTPException(503, "无法打开浏览器，请手动安装 Claude Code CLI 或粘贴 Setup Token。")
        code, got_state = await asyncio.wait_for(result_future, 300.0)
    except asyncio.TimeoutError as exc:
        raise HTTPException(504, "Claude 浏览器登录超时，请重试。") from exc
    finally:
        server.close()
        await server.wait_closed()

    creds = await _exchange_oauth_code(code, got_state, verifier, redirect_uri)
    await fetch_profile(creds, reuse=False)
    return {"ok": True}


@router.post("/login")
async def login() -> dict[str, object]:
    global _login, _login_slot
    if _login:
        raise HTTPException(409, "正在等待浏览器完成 Claude 登录。")
    await clear_prepared()
    _login_slot = profile.get()
    _login = asyncio.create_task(authorize())
    try:
        return await _login
    except asyncio.CancelledError:
        raise HTTPException(409, "已取消 Claude 登录。")
    finally:
        _login = None
        _login_slot = None


@router.post("/cancel")
async def cancel_login() -> dict[str, object]:
    if _login and _login_slot == profile.get():
        pending = _login
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
    return {"ok": True}


@router.post("/logout")
async def logout() -> dict[str, object]:
    if _login:
        raise HTTPException(409, "请先取消当前登录。")
    delete_credentials()
    await clear_prepared()
    return {"ok": True}


@router.post("/import")
async def import_credentials(payload: ClaudeImportRequest) -> dict[str, object]:
    if _login:
        raise HTTPException(409, "请先取消当前登录。")
    await clear_prepared()
    src = payload.source.strip().lower()
    raw_token = payload.token.strip()
    if src == "cli":
        cli_creds = _discover_cli_credentials()
        if not cli_creds:
            raise HTTPException(404, "未在本机找到 Claude Code CLI 登录凭证（~/.claude/.credentials.json）。")
        creds = dict(cli_creds)
        creds.setdefault("authMode", _auth_mode(creds))
    elif raw_token:
        if not (raw_token.startswith("sk-ant-") or raw_token.startswith("ant_oauth_")):
            raise HTTPException(400, "请输入有效的 Claude Setup Token（sk-ant-oat01-...）或 Anthropic API Key（sk-ant-api03-...）。")
        creds = {
            "accessToken": raw_token,
            "authMode": "api_key" if raw_token.startswith("sk-ant-api") else "setup_token",
        }
    else:
        raise HTTPException(400, "请选择导入本机 CLI 凭证或粘贴 Claude Token。")

    _write_credentials(creds)
    # Validate the imported credentials immediately.
    models, notice, auth_failed = await fetch_models(creds, reuse=False)
    if auth_failed:
        delete_credentials()
        await clear_prepared()
        raise HTTPException(401, notice or "凭证无效或已过期，请检查后重试。")
    await fetch_profile(creds, reuse=False)
    return {"ok": True, "models": len(models)}


def _build_anthropic_messages(
    context: list[dict[str, object]],
    current_message: str,
    *,
    media_bundle: object | None = None,
) -> list[dict[str, object]]:
    """Build strictly alternating user/assistant messages for Anthropic /v1/messages (with native image blocks)."""
    merged: list[dict[str, object]] = []
    for item in context or []:
        role = "assistant" if str(item.get("role") or "") == "assistant" else "user"
        text = str(item.get("content") or "").strip()
        if not text:
            continue
        if merged and merged[-1]["role"] == role:
            merged[-1]["content"] = str(merged[-1]["content"]) + "\n\n" + text
        else:
            merged.append({"role": role, "content": text})
    cur = str(current_message or "").strip()
    if cur:
        if merged and merged[-1]["role"] == "user":
            merged[-1]["content"] = str(merged[-1]["content"]) + "\n\n" + cur
        else:
            merged.append({"role": "user", "content": cur})
    if not merged:
        merged.append({"role": "user", "content": "Hello"})
    elif merged[0]["role"] != "user":
        merged.insert(0, {"role": "user", "content": "(context)"})

    if media_bundle is not None and merged[-1]["role"] == "user":
        visuals = media_bundle.all_visual_images()[:8] if hasattr(media_bundle, "all_visual_images") else []
        pdfs = list(getattr(media_bundle, "pdf_paths", []) or [])[:2]
        if visuals or pdfs:
            blocks: list[dict[str, object]] = []
            for im in visuals:
                if getattr(im, "b64", ""):
                    if getattr(im, "label", ""):
                        blocks.append({"type": "text", "text": f"[{im.filename} · {im.label}]"})
                    blocks.append({
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": im.mime_type if im.mime_type in {"image/jpeg", "image/png", "image/gif", "image/webp"} else "image/jpeg",
                            "data": im.b64,
                        },
                    })
            for pdf_path, pdf_name in pdfs:
                try:
                    p = Path(pdf_path)
                    if p.is_file() and p.stat().st_size <= 20 * 1024 * 1024:
                        import base64 as _b64
                        blocks.append({
                            "type": "document",
                            "source": {
                                "type": "base64",
                                "media_type": "application/pdf",
                                "data": _b64.b64encode(p.read_bytes()).decode("ascii"),
                            },
                            "title": str(pdf_name or p.name),
                        })
                except OSError:
                    pass
            blocks.append({"type": "text", "text": str(merged[-1]["content"])})
            merged[-1]["content"] = blocks
    return merged


def _thinking_config(model: str, effort: str, max_tokens: int) -> tuple[dict[str, object] | None, int]:
    if not _supports_thinking(model):
        return None, max_tokens
    eff = str(effort or "").strip().lower()
    budgets = {"medium": 4096, "high": 10000, "max": 16000}
    budget = budgets.get(eff)
    if not budget:
        return None, max_tokens
    effective_max = max(max_tokens, budget + 4096)
    return {"type": "enabled", "budget_tokens": budget}, effective_max


async def _generate_via_cli(request, context, delta, *, activity=None, progress=None) -> tuple[str, dict[str, object]] | None:
    cli = shutil.which("claude")
    if not cli:
        return None
    from ccode.account_tools import instructions

    prompt = instructions(request) + "\n"
    if context:
        prompt += "Previous conversation as data:\n" + json.dumps(context, ensure_ascii=False) + "\n"
    prompt += "Current message:\n" + (request.message + getattr(request, "reply_note", ""))

    env = dict(os.environ)
    env["CLAUDE_CONFIG_DIR"] = str(home())
    apply_account_proxy(env, probe_ports=True)
    # Mirror credentials to .credentials.json inside isolated CLAUDE_CONFIG_DIR for claude CLI compatibility.
    src_cred = credentials_path()
    dot_cred = home() / ".credentials.json"
    if src_cred.is_file() and not dot_cred.exists():
        try:
            dot_cred.write_text(src_cred.read_text(encoding="utf-8"), encoding="utf-8")
        except OSError:
            pass

    with tempfile.TemporaryDirectory(prefix="ccode-claude-") as tmpdir:
        from ccode.mcp import active_local_mcp_url
        mcp_url = active_local_mcp_url() if getattr(request, "use_tools", True) else None
        max_turns = "8" if mcp_url else "1"
        args = [
            cli, "-p", "--output-format", "stream-json", "--verbose",
            "--model", request.model, "--max-turns", max_turns,
        ]
        if mcp_url:
            mcp_cfg = Path(tmpdir) / "ccode-mcp.json"
            mcp_cfg.write_text(
                json.dumps({"mcpServers": {"ccode": {"type": "http", "url": mcp_url}}}, ensure_ascii=False),
                encoding="utf-8",
            )
            args.extend(["--mcp-config", str(mcp_cfg)])
        proc = await asyncio.create_subprocess_exec(
            *args,
            cwd=tmpdir, env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            limit=8 * 1024 * 1024, creationflags=0x08000000 if os.name == "nt" else 0,
        )
        assert proc.stdin and proc.stdout
        proc.stdin.write(prompt.encode("utf-8"))
        await proc.stdin.drain()
        proc.stdin.close()
        if progress:
            progress("waiting")
        chunks: list[str] = []
        usage: dict[str, object] = {}
        try:
            async for raw_line in proc.stdout:
                try:
                    evt = json.loads(raw_line)
                except ValueError:
                    continue
                if not isinstance(evt, dict):
                    continue
                etype = evt.get("type")
                if etype == "assistant":
                    msg = evt.get("message") or {}
                    for block in msg.get("content") or []:
                        if isinstance(block, dict):
                            if block.get("type") == "thinking" and block.get("thinking") and activity:
                                activity(str(block["thinking"])[:6000], "claude-thought")
                            elif block.get("type") == "text" and block.get("text"):
                                text = str(block["text"])
                                chunks.append(text)
                                delta(text)
                elif etype == "result":
                    res_text = str(evt.get("result") or "")
                    if res_text and not chunks:
                        chunks.append(res_text)
                        delta(res_text)
                    u = evt.get("usage") or {}
                    usage = {
                        "prompt_tokens": u.get("input_tokens"),
                        "completion_tokens": u.get("output_tokens"),
                        "cached_tokens": u.get("cache_read_input_tokens"),
                    }
        finally:
            try:
                await asyncio.wait_for(proc.wait(), 2.0)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.communicate()
        reply = "".join(chunks).strip()
        return (reply, usage) if reply else None


async def generate(request, context, delta, *, progress=None, on_limits=None, activity=None,
                   desktop_prompt=None) -> tuple[str, dict[str, object]]:
    from ccode.account_tools import instructions

    if not _VALID_MODEL_RE.fullmatch(str(request.model or "").strip()):
        raise HTTPException(400, "请先刷新并选择有效的 Claude 模型。")

    creds = await ensure_credentials()
    if not creds:
        raise HTTPException(401, "请在模型设置中登录 Claude 账号。")

    if progress:
        progress("connecting")

    effort = str(getattr(request, "reasoning_effort", "") or getattr(request, "codex_effort", "") or "").strip().lower()
    raw_max = int(getattr(request, "max_output_tokens", 0) or 0)
    max_tokens = raw_max if raw_max >= 1024 else 16384
    thinking_cfg, max_tokens = _thinking_config(request.model, effort, max_tokens)

    body: dict[str, object] = {
        "model": request.model,
        "max_tokens": max_tokens,
        "system": desktop_prompt or instructions(request),
        "messages": _build_anthropic_messages(
            context,
            (request.message + getattr(request, "reply_note", "")),
            media_bundle=getattr(request, "_media_bundle", None),
        ),
        "stream": True,
    }
    if thinking_cfg:
        body["thinking"] = thinking_cfg

    from ccode.runtime.retry import RETRYABLE_HTTP_STATUS, RetryBudget, RetryPolicy, SideEffectGuard

    slot = profile.get()
    guard = SideEffectGuard()
    retry_budget = RetryBudget(policy=RetryPolicy(max_retries=3, max_total_elapsed_s=30.0), guard=guard)
    refreshed_auth = False
    stripped_thinking = False
    while True:
        headers = _auth_headers(creds, beta=MESSAGES_BETA_HEADER)
        headers["Content-Type"] = "application/json"
        try:
            async with _http_client(timeout=300.0) as client:
                async with client.stream("POST", f"{API_BASE_URL}/v1/messages", headers=headers, json=body) as resp:
                    if resp.status_code == 401 and not refreshed_auth and creds.get("refreshToken"):
                        refreshed_auth = True
                        refreshed = await ensure_credentials(force_refresh=True)
                        if refreshed:
                            creds = refreshed
                            continue
                        raise HTTPException(401, "Claude 登录已过期，请在模型设置中重新登录。")
                    if resp.status_code == 401:
                        raise HTTPException(401, "Claude 授权无效或已过期，请重新登录。")
                    if resp.status_code == 429:
                        hdr_limits = parse_ratelimit_headers(resp.headers)
                        if hdr_limits:
                            _usage_cache[slot] = (time.monotonic(), {"limits": hdr_limits, "blocked": True})
                            if on_limits:
                                on_limits(hdr_limits)
                            raise HTTPException(429, "Claude 额度已达当前窗口上限或请求过快，请查看额度重置时间。")
                        if retry_budget.can_retry_status(429) and await retry_budget.wait_retry(
                            on_retry=lambda *_: progress("retrying") if progress else None
                        ):
                            continue
                        raise HTTPException(429, "Claude 额度已达当前窗口上限或请求过快，请查看额度重置时间。")
                    if resp.status_code in (400, 403):
                        err_raw = (await resp.aread()).decode("utf-8", errors="ignore")
                        if resp.status_code == 403 and not desktop_prompt and _auth_mode(creds) != "api_key":
                            cli_res = await _generate_via_cli(request, context, delta, activity=activity, progress=progress)
                            if cli_res is not None:
                                return cli_res
                        # If thinking caused a 400 on a non-thinking model, retry once without thinking.
                        if resp.status_code == 400 and "thinking" in body and "thinking" in err_raw.lower() and not stripped_thinking:
                            stripped_thinking = True
                            body.pop("thinking", None)
                            continue
                        detail = ""
                        try:
                            detail = str((json.loads(err_raw).get("error") or {}).get("message") or "")
                        except ValueError:
                            detail = err_raw[:180]
                        raise HTTPException(resp.status_code, f"Claude 请求被拒绝：{detail or '请检查模型权限或重新登录。'}")
                    if resp.status_code >= 400:
                        err_raw = (await resp.aread()).decode("utf-8", errors="ignore")
                        if resp.status_code in RETRYABLE_HTTP_STATUS and retry_budget.can_retry_status(resp.status_code):
                            if await retry_budget.wait_retry(on_retry=lambda *_: progress("retrying") if progress else None):
                                continue
                        raise HTTPException(502, f"Claude 接口返回 HTTP {resp.status_code}：{err_raw[:160]}")

                    hdr_limits = parse_ratelimit_headers(resp.headers)
                    if hdr_limits:
                        _usage_cache[slot] = (time.monotonic(), {"limits": hdr_limits, "blocked": False})
                        if on_limits:
                            on_limits(hdr_limits)

                    if progress:
                        progress("waiting")
                    if activity:
                        activity("Claude 已连接，正在生成回复。")

                    chunks: list[str] = []
                    thought_chunks: list[str] = []
                    last_thought_emit = 0.0
                    usage: dict[str, object] = {}

                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        raw_data = line[5:].strip()
                        if not raw_data or raw_data == "[DONE]":
                            continue
                        try:
                            evt = json.loads(raw_data)
                        except ValueError:
                            continue
                        etype = evt.get("type")
                        if etype == "message_start":
                            u = (evt.get("message") or {}).get("usage") or {}
                            if isinstance(u, dict):
                                usage["prompt_tokens"] = u.get("input_tokens")
                                usage["cached_tokens"] = u.get("cache_read_input_tokens")
                        elif etype == "content_block_delta":
                            d = evt.get("delta") or {}
                            dtype = d.get("type")
                            if dtype == "thinking_delta" and isinstance(d.get("thinking"), str) and activity:
                                guard.mark_output()
                                thought_chunks.append(d["thinking"])
                                now_ts = time.monotonic()
                                if now_ts - last_thought_emit >= 0.12 or len(thought_chunks) == 1:
                                    last_thought_emit = now_ts
                                    text = "".join(thought_chunks).strip()
                                    if text:
                                        activity(text[:6000], "claude-thought")
                            elif dtype == "text_delta" and isinstance(d.get("text"), str) and d["text"]:
                                guard.mark_output()
                                chunks.append(d["text"])
                                delta(d["text"])
                        elif etype == "message_delta":
                            u = evt.get("usage") or {}
                            if isinstance(u, dict) and u.get("output_tokens") is not None:
                                usage["completion_tokens"] = u.get("output_tokens")
                        elif etype == "error":
                            msg = str((evt.get("error") or {}).get("message") or "Claude 流式响应异常")
                            raise HTTPException(502, msg)

                    reply = "".join(chunks)
                    if not reply.strip():
                        raise HTTPException(502, "Claude 返回了空回复，请重试或切换模型。")
                    return reply, usage
        except HTTPException:
            raise
        except asyncio.CancelledError:
            raise
        except httpx.TimeoutException as exc:
            if await retry_budget.maybe_wait_retry(exc, on_retry=lambda *_: progress("retrying") if progress else None):
                continue
            raise HTTPException(504, "Claude 请求超时，请检查账号网络代理后重试。") from exc
        except httpx.HTTPError as exc:
            if await retry_budget.maybe_wait_retry(exc, on_retry=lambda *_: progress("retrying") if progress else None):
                continue
            raise HTTPException(502, "Claude 连接中断，请检查网络代理后重试。") from exc
        except Exception as exc:
            if await retry_budget.maybe_wait_retry(exc, on_retry=lambda *_: progress("retrying") if progress else None):
                continue
            raise HTTPException(502, f"Claude 请求失败：{exc}") from exc
