"""Multi-API-Key encrypted pool, per-key token buckets, sticky worker routing,
millisecond 429/503/timeout circuit-breaker failover, and Fast/Slow dual-channel routing.

Designed for high-concurrency Computer Use worker clusters while staying 100%
backward-compatible with ccode's single-key credential vault (`configuration.py`).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal, TypeVar

from ccode.configuration import (
    _dpapi_protect,
    _dpapi_unprotect,
    _keychain_delete,
    _keychain_get,
    _keychain_set,
    data_dir,
    env,
    get_saved_api_key,
    mask_api_key,
    write_json_atomic,
)

ChannelRole = Literal["fast", "slow", "both"]
RouteChannel = Literal["fast", "slow"]

SUPPORTED_POOL_PROVIDERS = ("openai", "gemini", "deepseek", "groq", "custom", "ollama")
RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504, 529}
T = TypeVar("T")


def key_pool_path() -> Path:
    explicit = env("KEY_POOL_PATH")
    if explicit:
        return Path(explicit).expanduser()
    return data_dir() / "key_pool.json"


def _keychain_slot_name(key_id: str) -> str:
    return f"keypool:{key_id}"


def _protect_secret(key_id: str, plaintext: str) -> tuple[str, str]:
    clean = (plaintext or "").strip()
    if not clean:
        return "empty", ""
    protected = _dpapi_protect(clean)
    if protected:
        return "dpapi", protected
    if _keychain_set(_keychain_slot_name(key_id), clean):
        return "keychain", ""
    return "plain", clean


def _unprotect_secret(key_id: str, enc: str, value: str) -> str:
    if enc == "keychain":
        return _keychain_get(_keychain_slot_name(key_id)).strip()
    if enc == "dpapi":
        return _dpapi_unprotect(value).strip() if value else ""
    if enc == "plain":
        return (value or "").strip()
    return ""


def _delete_secret(key_id: str, enc: str) -> None:
    if enc == "keychain":
        _keychain_delete(_keychain_slot_name(key_id))


class _TokenBucket:
    """Continuous-refill token bucket for RPM and TPM enforcement (non-blocking)."""

    def __init__(self, capacity: float, refill_per_sec: float) -> None:
        self.capacity = max(1.0, float(capacity))
        self.refill_per_sec = max(0.01, float(refill_per_sec))
        self.tokens = self.capacity
        self.updated_at = time.monotonic()

    def _refill(self, now: float) -> None:
        elapsed = max(0.0, now - self.updated_at)
        if elapsed > 0:
            self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_per_sec)
            self.updated_at = now

    def can_consume(self, amount: float = 1.0, *, now: float | None = None) -> bool:
        self._refill(time.monotonic() if now is None else now)
        return self.tokens >= amount

    def consume(self, amount: float = 1.0, *, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        self._refill(t)
        if self.tokens < amount:
            return False
        self.tokens -= amount
        return True

    def deduct_post_facto(self, amount: float, *, now: float | None = None) -> None:
        t = time.monotonic() if now is None else now
        self._refill(t)
        self.tokens = max(0.0, self.tokens - max(0.0, amount))

    def available_ratio(self, *, now: float | None = None) -> float:
        self._refill(time.monotonic() if now is None else now)
        return round(self.tokens / self.capacity, 3)


@dataclass
class DualChannelConfig:
    """Fast (grounding/action) vs Slow (planning/recovery) model & low-latency settings."""

    enabled: bool = False
    fast_provider: str = ""
    fast_model: str = ""
    fast_base_url: str = ""
    slow_provider: str = ""
    slow_model: str = ""
    slow_base_url: str = ""
    fallback_providers: list[str] = field(default_factory=list)
    sticky_worker_affinity: bool = True
    sticky_max_in_flight: int = 3
    enable_action_chunking: bool = True
    max_chunk_actions: int = 3
    image_max_dim: int = 1280
    image_jpeg_quality: int = 75
    enable_fingerprint_cache: bool = True
    enable_som: bool = False
    max_parallel_workers: int = 3
    step_timeout_s: float = 18.0
    fast_timeout_s: float = 12.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "fast_provider": self.fast_provider,
            "fast_model": self.fast_model,
            "fast_base_url": self.fast_base_url,
            "slow_provider": self.slow_provider,
            "slow_model": self.slow_model,
            "slow_base_url": self.slow_base_url,
            "fallback_providers": list(self.fallback_providers),
            "sticky_worker_affinity": bool(self.sticky_worker_affinity),
            "sticky_max_in_flight": int(self.sticky_max_in_flight),
            "enable_action_chunking": bool(self.enable_action_chunking),
            "max_chunk_actions": int(self.max_chunk_actions),
            "image_max_dim": int(self.image_max_dim),
            "image_jpeg_quality": int(self.image_jpeg_quality),
            "enable_fingerprint_cache": bool(self.enable_fingerprint_cache),
            "enable_som": bool(self.enable_som),
            "max_parallel_workers": int(self.max_parallel_workers),
            "step_timeout_s": float(self.step_timeout_s),
            "fast_timeout_s": float(self.fast_timeout_s),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> DualChannelConfig:
        if not isinstance(data, dict):
            return cls()
        raw_fallbacks = data.get("fallback_providers") or []
        fallbacks = [
            str(p).strip().lower()
            for p in raw_fallbacks
            if str(p).strip().lower() in SUPPORTED_POOL_PROVIDERS
        ]
        return cls(
            enabled=bool(data.get("enabled", False)),
            fast_provider=str(data.get("fast_provider") or "").strip().lower(),
            fast_model=str(data.get("fast_model") or "").strip(),
            fast_base_url=str(data.get("fast_base_url") or "").strip(),
            slow_provider=str(data.get("slow_provider") or "").strip().lower(),
            slow_model=str(data.get("slow_model") or "").strip(),
            slow_base_url=str(data.get("slow_base_url") or "").strip(),
            fallback_providers=fallbacks[:6],
            sticky_worker_affinity=bool(data.get("sticky_worker_affinity", True)),
            sticky_max_in_flight=max(1, min(16, int(data.get("sticky_max_in_flight", 3) or 3))),
            enable_action_chunking=bool(data.get("enable_action_chunking", True)),
            max_chunk_actions=max(1, min(4, int(data.get("max_chunk_actions", 3) or 3))),
            image_max_dim=max(640, min(2048, int(data.get("image_max_dim", 1280) or 1280))),
            image_jpeg_quality=max(45, min(92, int(data.get("image_jpeg_quality", 75) or 75))),
            enable_fingerprint_cache=bool(data.get("enable_fingerprint_cache", True)),
            enable_som=bool(data.get("enable_som", False)),
            max_parallel_workers=max(1, min(12, int(data.get("max_parallel_workers", 3) or 3))),
            step_timeout_s=max(4.0, min(90.0, float(data.get("step_timeout_s", 18.0) or 18.0))),
            fast_timeout_s=max(3.0, min(60.0, float(data.get("fast_timeout_s", 12.0) or 12.0))),
        )


@dataclass
class KeySlot:
    key_id: str
    provider: str
    label: str = ""
    role: ChannelRole = "both"
    model: str = ""
    base_url: str = ""
    weight: int = 1
    rpm_limit: int = 60
    tpm_limit: int = 120_000
    enabled: bool = True
    enc: str = "plain"
    encrypted_value: str = ""
    created_at: int = field(default_factory=lambda: int(time.time()))
    # Ephemeral runtime health state (never persisted as raw secret)
    in_flight: int = 0
    total_requests: int = 0
    successes: int = 0
    rate_limits: int = 0
    errors: int = 0
    consecutive_failures: int = 0
    cooldown_until: float = 0.0
    last_error: str = ""
    ewma_latency_ms: float = 0.0
    rpm_bucket: _TokenBucket = field(init=False, repr=False)
    tpm_bucket: _TokenBucket = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.provider = (self.provider or "").strip().lower()
        self.role = self.role if self.role in {"fast", "slow", "both"} else "both"
        self.weight = max(1, min(10, int(self.weight or 1)))
        self.rpm_limit = max(1, int(self.rpm_limit or 60))
        self.tpm_limit = max(1000, int(self.tpm_limit or 120_000))
        self.rpm_bucket = _TokenBucket(self.rpm_limit, self.rpm_limit / 60.0)
        self.tpm_bucket = _TokenBucket(self.tpm_limit, self.tpm_limit / 60.0)

    def resolve_secret(self) -> str:
        return _unprotect_secret(self.key_id, self.enc, self.encrypted_value)

    def matches_role(self, channel: RouteChannel) -> bool:
        return self.role == "both" or self.role == channel

    def is_cooling_down(self, now: float) -> bool:
        return self.cooldown_until > now

    def public_dict(self, *, now: float | None = None) -> dict[str, Any]:
        t = time.monotonic() if now is None else now
        secret = self.resolve_secret()
        cooldown_rem = max(0.0, round(self.cooldown_until - t, 2))
        return {
            "key_id": self.key_id,
            "provider": self.provider,
            "label": self.label or f"{self.provider}-{self.key_id[:4]}",
            "role": self.role,
            "model": self.model,
            "base_url": self.base_url,
            "weight": self.weight,
            "rpm_limit": self.rpm_limit,
            "tpm_limit": self.tpm_limit,
            "enabled": self.enabled,
            "masked": mask_api_key(secret),
            "encrypted": self.enc in {"dpapi", "keychain"},
            "healthy": self.enabled and cooldown_rem <= 0.0,
            "cooldown_remaining_s": cooldown_rem,
            "in_flight": self.in_flight,
            "total_requests": self.total_requests,
            "successes": self.successes,
            "rate_limits": self.rate_limits,
            "errors": self.errors,
            "ewma_latency_ms": round(self.ewma_latency_ms, 1),
            "rpm_available_ratio": self.rpm_bucket.available_ratio(now=t),
            "last_error": self.last_error[:160],
        }


@dataclass(frozen=True)
class KeyLease:
    key_id: str
    provider: str
    api_key: str
    model: str
    base_url: str
    channel: RouteChannel
    label: str
    is_fallback_single_key: bool = False
    acquired_at: float = field(default_factory=time.monotonic)


def classify_retryable_error(exc: BaseException) -> tuple[bool, int | None, bool]:
    """Return `(retryable, status_code, is_timeout)` for an LLM exception."""
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return True, 408, True
    name = type(exc).__name__.lower()
    if "timeout" in name:
        return True, 408, True
    resp = getattr(exc, "response", None)
    status = getattr(resp, "status_code", None)
    if isinstance(status, int):
        return status in RETRYABLE_STATUS_CODES, status, status == 408
    msg = str(exc)
    low = msg.lower()
    if "429" in msg or "rate limit" in low or "too many requests" in low or "quota" in low:
        return True, 429, False
    if "503" in msg or "502" in msg or "504" in msg or "529" in msg or "overloaded" in low:
        code = 529 if "529" in msg else (503 if "503" in msg else 502)
        return True, code, False
    if "timed out" in low or "timeout" in low:
        return True, 408, True
    return False, None, False


class KeyPoolRouter:
    """Thread-safe multi-key router with token buckets, sticky affinity, and circuit breakers."""

    def __init__(self, *, store_path: Path | None = None, autoload: bool = True) -> None:
        self._path = store_path
        self._lock = threading.Lock()
        self._slots: dict[str, KeySlot] = {}
        self._worker_affinity: dict[tuple[str, str], str] = {}
        self._config = DualChannelConfig()
        self._failover_count = 0
        if autoload:
            self.reload()

    def _resolved_path(self) -> Path:
        return self._path or key_pool_path()

    def reload(self) -> None:
        path = self._resolved_path()
        with self._lock:
            self._slots.clear()
            self._worker_affinity.clear()
            if not path.is_file():
                self._config = DualChannelConfig()
                return
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                self._config = DualChannelConfig()
                return
            if not isinstance(raw, dict):
                self._config = DualChannelConfig()
                return
            self._config = DualChannelConfig.from_dict(raw.get("config"))
            for item in raw.get("keys") or []:
                if not isinstance(item, dict):
                    continue
                kid = str(item.get("key_id") or "").strip()
                prov = str(item.get("provider") or "").strip().lower()
                if not kid or prov not in SUPPORTED_POOL_PROVIDERS:
                    continue
                slot = KeySlot(
                    key_id=kid,
                    provider=prov,
                    label=str(item.get("label") or "").strip(),
                    role=str(item.get("role") or "both"),  # type: ignore[arg-type]
                    model=str(item.get("model") or "").strip(),
                    base_url=str(item.get("base_url") or "").strip(),
                    weight=int(item.get("weight", 1) or 1),
                    rpm_limit=int(item.get("rpm_limit", 60) or 60),
                    tpm_limit=int(item.get("tpm_limit", 120_000) or 120_000),
                    enabled=bool(item.get("enabled", True)),
                    enc=str(item.get("enc") or "plain"),
                    encrypted_value=str(item.get("v") or ""),
                    created_at=int(item.get("created_at") or time.time()),
                )
                self._slots[kid] = slot

    def _save_locked(self) -> None:
        path = self._resolved_path()
        payload = {
            "version": 1,
            "config": self._config.to_dict(),
            "keys": [
                {
                    "key_id": s.key_id,
                    "provider": s.provider,
                    "label": s.label,
                    "role": s.role,
                    "model": s.model,
                    "base_url": s.base_url,
                    "weight": s.weight,
                    "rpm_limit": s.rpm_limit,
                    "tpm_limit": s.tpm_limit,
                    "enabled": s.enabled,
                    "enc": s.enc,
                    "v": s.encrypted_value,
                    "created_at": s.created_at,
                }
                for s in self._slots.values()
            ],
        }
        write_json_atomic(path, payload)
        if os.name != "nt":
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass

    def get_config(self) -> DualChannelConfig:
        with self._lock:
            return DualChannelConfig.from_dict(self._config.to_dict())

    def update_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            merged = self._config.to_dict()
            merged.update(patch or {})
            self._config = DualChannelConfig.from_dict(merged)
            self._save_locked()
            return self._config.to_dict()

    def upsert_key(
        self,
        *,
        provider: str,
        api_key: str = "",
        key_id: str = "",
        label: str = "",
        role: ChannelRole = "both",
        model: str = "",
        base_url: str = "",
        weight: int = 1,
        rpm_limit: int = 60,
        tpm_limit: int = 120_000,
        enabled: bool = True,
    ) -> dict[str, Any]:
        prov = (provider or "").strip().lower()
        if prov not in SUPPORTED_POOL_PROVIDERS:
            raise ValueError(f"Unsupported key-pool provider: {provider}")
        if role not in {"fast", "slow", "both"}:
            raise ValueError(f"Unsupported role: {role}")
        with self._lock:
            existing = self._slots.get(key_id) if key_id else None
            kid = existing.key_id if existing else uuid.uuid4().hex[:12]
            clean_key = (api_key or "").strip()
            if clean_key:
                enc, enc_val = _protect_secret(kid, clean_key)
            elif existing is not None:
                enc, enc_val = existing.enc, existing.encrypted_value
            elif prov in {"ollama", "custom"}:
                enc, enc_val = "empty", ""
            else:
                raise ValueError("API Key 不能为空。")
            slot = KeySlot(
                key_id=kid,
                provider=prov,
                label=(label or "").strip()[:60],
                role=role,
                model=(model or "").strip()[:120],
                base_url=(base_url or "").strip()[:240],
                weight=weight,
                rpm_limit=rpm_limit,
                tpm_limit=tpm_limit,
                enabled=bool(enabled),
                enc=enc,
                encrypted_value=enc_val,
                created_at=existing.created_at if existing else int(time.time()),
            )
            self._slots[kid] = slot
            self._save_locked()
            return slot.public_dict()

    def remove_key(self, key_id: str) -> bool:
        with self._lock:
            slot = self._slots.pop(key_id, None)
            if slot is None:
                return False
            _delete_secret(slot.key_id, slot.enc)
            self._worker_affinity = {
                k: v for k, v in self._worker_affinity.items() if v != key_id
            }
            self._save_locked()
            return True

    def reset_key_cooldown(self, key_id: str) -> bool:
        with self._lock:
            slot = self._slots.get(key_id)
            if slot is None:
                return False
            slot.cooldown_until = 0.0
            slot.consecutive_failures = 0
            slot.last_error = ""
            return True

    def has_active_slots(self, *, provider: str = "", channel: RouteChannel | None = None) -> bool:
        prov = (provider or "").strip().lower()
        with self._lock:
            for s in self._slots.values():
                if not s.enabled:
                    continue
                if prov and s.provider != prov:
                    continue
                if channel and not s.matches_role(channel):
                    continue
                return True
        return False

    def status(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            keys = [s.public_dict(now=now) for s in self._slots.values()]
            healthy = sum(1 for k in keys if k["healthy"])
            cooling = sum(1 for k in keys if k["enabled"] and not k["healthy"])
            return {
                "config": self._config.to_dict(),
                "keys": keys,
                "summary": {
                    "total": len(keys),
                    "healthy": healthy,
                    "cooling": cooling,
                    "failovers": self._failover_count,
                },
            }

    def resolve_channel_target(
        self,
        channel: RouteChannel,
        *,
        default_provider: str,
        default_model: str,
        default_base_url: str = "",
    ) -> tuple[str, str, str]:
        with self._lock:
            cfg = self._config
            if not cfg.enabled:
                return default_provider, default_model, default_base_url
            if channel == "fast" and cfg.fast_provider:
                return (
                    cfg.fast_provider,
                    cfg.fast_model or default_model,
                    cfg.fast_base_url or default_base_url,
                )
            if channel == "slow" and cfg.slow_provider:
                return (
                    cfg.slow_provider,
                    cfg.slow_model or default_model,
                    cfg.slow_base_url or default_base_url,
                )
            return default_provider, default_model, default_base_url

    def _score_slot(self, slot: KeySlot) -> float:
        load_term = (slot.in_flight + 1.0) / float(slot.weight)
        latency_term = (slot.ewma_latency_ms / 1500.0) if slot.ewma_latency_ms > 0 else 0.0
        return load_term + latency_term * 0.35

    def _pick_from_candidates(
        self,
        candidates: list[KeySlot],
        *,
        worker_id: str,
        channel: RouteChannel,
        now: float,
    ) -> KeySlot | None:
        if not candidates:
            return None
        ready = [
            s for s in candidates
            if not s.is_cooling_down(now)
            and s.rpm_bucket.can_consume(1.0, now=now)
            and s.tpm_bucket.can_consume(250.0, now=now)
        ]
        if not ready:
            return None

        # Sticky worker routing for Prompt Caching (TTFT reduction)
        if worker_id and self._config.sticky_worker_affinity:
            aff_key = (worker_id, channel)
            sticky_id = self._worker_affinity.get(aff_key)
            if sticky_id:
                for s in ready:
                    if s.key_id == sticky_id and s.in_flight < self._config.sticky_max_in_flight:
                        return s
            # Initial consistent-hash placement across healthy ready slots
            ordered = sorted(ready, key=lambda s: s.key_id)
            digest = hashlib.blake2b(f"{worker_id}:{channel}".encode("utf-8"), digest_size=4).digest()
            idx = int.from_bytes(digest, "big") % len(ordered)
            preferred = ordered[idx]
            if preferred.in_flight < self._config.sticky_max_in_flight:
                self._worker_affinity[aff_key] = preferred.key_id
                return preferred

        chosen = min(ready, key=self._score_slot)
        if worker_id and self._config.sticky_worker_affinity:
            self._worker_affinity[(worker_id, channel)] = chosen.key_id
        return chosen

    def acquire(
        self,
        *,
        channel: RouteChannel = "fast",
        preferred_provider: str = "",
        default_model: str = "",
        default_base_url: str = "",
        default_api_key: str = "",
        worker_id: str = "",
        exclude_key_ids: set[str] | None = None,
        now: float | None = None,
    ) -> KeyLease:
        """Acquire the best healthy key slot for `channel`, with cross-provider fallback."""
        t = time.monotonic() if now is None else now
        excluded = exclude_key_ids or set()
        pref_prov = (preferred_provider or "").strip().lower()

        with self._lock:
            provider_order: list[str] = []
            if pref_prov:
                provider_order.append(pref_prov)
            for fb in self._config.fallback_providers:
                if fb and fb not in provider_order:
                    provider_order.append(fb)
            # Also consider any other enabled provider matching this channel if primary exhausted
            for s in self._slots.values():
                if s.enabled and s.provider not in provider_order:
                    provider_order.append(s.provider)

            # Tier 1: exact role match (`fast` or `slow`, or `both`)
            for prov in provider_order:
                cands = [
                    s for s in self._slots.values()
                    if s.enabled
                    and s.provider == prov
                    and s.key_id not in excluded
                    and s.matches_role(channel)
                ]
                chosen = self._pick_from_candidates(cands, worker_id=worker_id, channel=channel, now=t)
                if chosen is not None:
                    chosen.rpm_bucket.consume(1.0, now=t)
                    chosen.in_flight += 1
                    chosen.total_requests += 1
                    return KeyLease(
                        key_id=chosen.key_id,
                        provider=chosen.provider,
                        api_key=chosen.resolve_secret(),
                        model=chosen.model or default_model,
                        base_url=chosen.base_url or default_base_url,
                        channel=channel,
                        label=chosen.label or chosen.key_id,
                        acquired_at=t,
                    )

            # Tier 2: cross-role fallback if dedicated pool is completely cooling down
            for prov in provider_order:
                cands = [
                    s for s in self._slots.values()
                    if s.enabled and s.provider == prov and s.key_id not in excluded
                ]
                chosen = self._pick_from_candidates(cands, worker_id=worker_id, channel=channel, now=t)
                if chosen is not None:
                    chosen.rpm_bucket.consume(1.0, now=t)
                    chosen.in_flight += 1
                    chosen.total_requests += 1
                    return KeyLease(
                        key_id=chosen.key_id,
                        provider=chosen.provider,
                        api_key=chosen.resolve_secret(),
                        model=chosen.model or default_model,
                        base_url=chosen.base_url or default_base_url,
                        channel=channel,
                        label=chosen.label or chosen.key_id,
                        acquired_at=t,
                    )

        # Tier 3: Zero-config fallback to ccode's saved single key / request key
        fallback_key = (default_api_key or "").strip() or (
            get_saved_api_key(pref_prov) if pref_prov else ""
        )
        return KeyLease(
            key_id="__single__",
            provider=pref_prov or "openai",
            api_key=fallback_key,
            model=default_model,
            base_url=default_base_url,
            channel=channel,
            label="default",
            is_fallback_single_key=True,
            acquired_at=t,
        )

    def report_success(
        self,
        lease: KeyLease,
        *,
        latency_ms: float,
        tokens_used: int = 0,
        now: float | None = None,
    ) -> None:
        if lease.is_fallback_single_key:
            return
        t = time.monotonic() if now is None else now
        with self._lock:
            slot = self._slots.get(lease.key_id)
            if slot is None:
                return
            slot.in_flight = max(0, slot.in_flight - 1)
            slot.successes += 1
            slot.consecutive_failures = 0
            slot.last_error = ""
            lat = max(1.0, float(latency_ms))
            slot.ewma_latency_ms = lat if slot.ewma_latency_ms <= 0 else (slot.ewma_latency_ms * 0.7 + lat * 0.3)
            if tokens_used > 0:
                slot.tpm_bucket.deduct_post_facto(float(tokens_used), now=t)

    def report_failure(
        self,
        lease: KeyLease,
        *,
        status_code: int | None = None,
        is_timeout: bool = False,
        error: str = "",
        retry_after_s: float | None = None,
        now: float | None = None,
    ) -> float:
        """Release lease and trip circuit breaker cooldown if rate-limited or degraded.

        Returns applied cooldown seconds (`0.0` if non-retryable client error).
        """
        if lease.is_fallback_single_key:
            return 0.0
        t = time.monotonic() if now is None else now
        with self._lock:
            slot = self._slots.get(lease.key_id)
            if slot is None:
                return 0.0
            slot.in_flight = max(0, slot.in_flight - 1)
            slot.errors += 1
            slot.consecutive_failures += 1
            slot.last_error = (error or f"HTTP {status_code}")[:200]
            if status_code == 429:
                slot.rate_limits += 1
                base = retry_after_s if (retry_after_s and retry_after_s > 0) else 8.0
                cooldown = min(60.0, base * (2 ** min(3, slot.consecutive_failures - 1)))
                slot.cooldown_until = max(slot.cooldown_until, t + cooldown)
                return cooldown
            if is_timeout or (status_code in RETRYABLE_STATUS_CODES):
                cooldown = min(45.0, 3.0 * (2 ** min(3, slot.consecutive_failures - 1)))
                slot.cooldown_until = max(slot.cooldown_until, t + cooldown)
                return cooldown
            return 0.0

    async def execute_with_failover(
        self,
        *,
        channel: RouteChannel,
        preferred_provider: str,
        default_model: str,
        default_base_url: str = "",
        default_api_key: str = "",
        worker_id: str = "",
        max_attempts: int = 3,
        call_fn: Callable[[KeyLease], Awaitable[tuple[T, int]]],
    ) -> tuple[T, KeyLease, dict[str, Any]]:
        """Run `call_fn(lease)` with automatic millisecond key failover on 429/503/timeout."""
        tried: set[str] = set()
        attempts = 0
        failovers = 0
        last_exc: BaseException | None = None
        limit = max(1, min(6, int(max_attempts)))

        while attempts < limit:
            lease = self.acquire(
                channel=channel,
                preferred_provider=preferred_provider,
                default_model=default_model,
                default_base_url=default_base_url,
                default_api_key=default_api_key,
                worker_id=worker_id,
                exclude_key_ids=tried,
            )
            if not lease.is_fallback_single_key:
                tried.add(lease.key_id)
            attempts += 1
            started = time.monotonic()
            try:
                result, tokens_used = await call_fn(lease)
                latency_ms = round((time.monotonic() - started) * 1000.0, 1)
                self.report_success(lease, latency_ms=latency_ms, tokens_used=tokens_used)
                meta = {
                    "channel": channel,
                    "provider": lease.provider,
                    "model": lease.model,
                    "key_id": lease.key_id,
                    "key_label": lease.label,
                    "attempts": attempts,
                    "failovers": failovers,
                    "latency_ms": latency_ms,
                }
                return result, lease, meta
            except Exception as exc:
                last_exc = exc
                retryable, status_code, is_timeout = classify_retryable_error(exc)
                self.report_failure(
                    lease,
                    status_code=status_code,
                    is_timeout=is_timeout,
                    error=str(exc),
                )
                if not retryable or lease.is_fallback_single_key or attempts >= limit:
                    raise
                # Only retry if another untried healthy slot exists
                if not self._has_untried_ready_slot(tried):
                    raise
                failovers += 1
                with self._lock:
                    self._failover_count += 1

        assert last_exc is not None
        raise last_exc

    def _has_untried_ready_slot(self, excluded: set[str]) -> bool:
        now = time.monotonic()
        with self._lock:
            return any(
                s.enabled
                and s.key_id not in excluded
                and not s.is_cooling_down(now)
                and s.rpm_bucket.can_consume(1.0, now=now)
                for s in self._slots.values()
            )


_ROUTER_LOCK = threading.Lock()
_GLOBAL_ROUTER: KeyPoolRouter | None = None


def get_key_pool_router() -> KeyPoolRouter:
    global _GLOBAL_ROUTER
    with _ROUTER_LOCK:
        if _GLOBAL_ROUTER is None:
            _GLOBAL_ROUTER = KeyPoolRouter()
        return _GLOBAL_ROUTER


def reset_key_pool_router(*, store_path: Path | None = None, autoload: bool = True) -> KeyPoolRouter:
    global _GLOBAL_ROUTER
    with _ROUTER_LOCK:
        _GLOBAL_ROUTER = KeyPoolRouter(store_path=store_path, autoload=autoload)
        return _GLOBAL_ROUTER
