"""R01 ModelAdapter, R02 ProviderManager, R10 UsageManager, R12 ConnectionPool."""
from __future__ import annotations

import asyncio
import inspect
import time
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable

from fastapi import HTTPException

from ccode.runtime.capabilities import ModelHealth
from ccode.runtime.errors import ErrorManager
from ccode.runtime.events import StreamManager


# ─── R01: ModelAdapter ───────────────────────────────────────────────────────

@dataclass(slots=True)
class AdapterRequest:
    conversation_id: str
    task_id: str
    provider: str
    model: str
    message: str
    account_slot: str = "1"
    context: list[dict[str, Any]] = field(default_factory=list)
    mode: str = "agent"
    use_tools: bool = True
    reasoning_effort: str = "medium"
    max_output_tokens: int | None = None
    raw_request: Any = None


@dataclass(slots=True)
class AdapterResponse:
    provider: str
    model: str
    account_slot: str
    text: str
    usage: dict[str, Any] = field(default_factory=dict)
    limits: list[dict[str, Any]] = field(default_factory=list)
    timing: dict[str, int | None] = field(default_factory=dict)
    cancelled: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ModelAdapter(ABC):
    """R01: Unified request, response, stream-event, and cancellation interface across providers."""

    provider_id: str = ""

    def __init__(self) -> None:
        self._cancel_events: dict[str, asyncio.Event] = {}

    def begin_cancel_scope(self, conversation_id: str) -> asyncio.Event:
        ev = asyncio.Event()
        self._cancel_events[conversation_id] = ev
        return ev

    def cancel(self, conversation_id: str) -> bool:
        ev = self._cancel_events.get(conversation_id)
        if ev is not None:
            ev.set()
            return True
        return False

    def end_cancel_scope(self, conversation_id: str) -> None:
        self._cancel_events.pop(conversation_id, None)

    @abstractmethod
    async def generate(
        self,
        req: AdapterRequest,
        stream: StreamManager,
        *,
        on_delta: Callable[[str], None] | None = None,
        on_reasoning: Callable[[str, str], None] | None = None,
        on_phase: Callable[[str], None] | None = None,
        on_limits: Callable[[list[dict[str, Any]]], None] | None = None,
    ) -> AdapterResponse:
        ...


class CallableModelAdapter(ModelAdapter):
    """Wraps a provider async generator/coroutine (Codex, Claude, Antigravity, DeepSeek, Ollama) behind ModelAdapter."""

    def __init__(
        self,
        provider_id: str,
        handler: Callable[
            [
                AdapterRequest,
                Callable[[str], None],
                Callable[[str, str], None],
                Callable[[str], None],
                Callable[[list[dict[str, Any]]], None],
                asyncio.Event,
            ],
            Awaitable[tuple[str, dict[str, Any]]],
        ],
    ) -> None:
        super().__init__()
        self.provider_id = provider_id
        self._handler = handler

    async def generate(
        self,
        req: AdapterRequest,
        stream: StreamManager,
        *,
        on_delta: Callable[[str], None] | None = None,
        on_reasoning: Callable[[str, str], None] | None = None,
        on_phase: Callable[[str], None] | None = None,
        on_limits: Callable[[list[dict[str, Any]]], None] | None = None,
    ) -> AdapterResponse:
        cancel_ev = self.begin_cancel_scope(req.conversation_id)
        limits: list[dict[str, Any]] = []

        def emit_delta(chunk: str) -> None:
            if cancel_ev.is_set():
                raise asyncio.CancelledError()
            stream.emit_delta(req.conversation_id, chunk)
            if on_delta:
                on_delta(chunk)

        def emit_reasoning(summary: str, key: str = "thought") -> None:
            if cancel_ev.is_set():
                raise asyncio.CancelledError()
            stream.emit_reasoning(req.conversation_id, summary, key=key)
            if on_reasoning:
                on_reasoning(summary, key)

        def emit_phase(phase: str) -> None:
            stream.mark_phase(req.conversation_id, phase)
            if on_phase:
                on_phase(phase)

        def collect_limits(items: list[dict[str, Any]]) -> None:
            if items:
                limits.clear()
                limits.extend(items)
                if on_limits:
                    on_limits(items)

        try:
            if cancel_ev.is_set():
                raise asyncio.CancelledError()
            text, usage = await self._handler(
                req, emit_delta, emit_reasoning, emit_phase, collect_limits, cancel_ev
            )
            timing = stream.active_state(req.conversation_id)
            return AdapterResponse(
                provider=req.provider,
                model=req.model,
                account_slot=req.account_slot,
                text=text,
                usage=dict(usage or {}),
                limits=limits,
                timing=timing.timing() if timing else {},
            )
        finally:
            self.end_cancel_scope(req.conversation_id)


# ─── R12: ConnectionPool ─────────────────────────────────────────────────────

@dataclass
class PooledConnection:
    provider: str
    account_slot: str
    model_key: str
    conversation_id: str | None
    handle: Any
    created_at: float = field(default_factory=time.monotonic)
    last_used_at: float = field(default_factory=time.monotonic)
    in_use: bool = False
    reuses: int = 0
    closer: Callable[[Any], Awaitable[None] | None] | None = None


class ConnectionPool:
    """R12: Manages warm prewarmed/reusable connections with strict (provider, account_slot) isolation.

    Cross-account reuse is structurally impossible: every key includes account_slot and
    `acquire()` verifies slot equality before handing out a handle.
    """

    def __init__(self, *, idle_ttl_s: float = 300.0, max_per_provider: int = 4) -> None:
        self.idle_ttl_s = idle_ttl_s
        self.max_per_provider = max_per_provider
        self._entries: dict[tuple[str, str, str, str], PooledConnection] = {}
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def _key(self, provider: str, account_slot: str, model_key: str, conversation_id: str = "") -> tuple[str, str, str, str]:
        return (
            (provider or "").strip().lower(),
            str(account_slot or "1"),
            (model_key or "").strip(),
            conversation_id or "",
        )

    async def _close_entry(self, entry: PooledConnection) -> None:
        closer = entry.closer
        if closer is not None:
            try:
                res = closer(entry.handle)
                if inspect.isawaitable(res):
                    await res
            except Exception:
                pass
            return
        close_fn = getattr(entry.handle, "close", None)
        if callable(close_fn):
            try:
                res = close_fn()
                if inspect.isawaitable(res):
                    await res
            except Exception:
                pass

    async def evict_expired(self) -> int:
        now = time.monotonic()
        expired_keys = [
            k
            for k, entry in list(self._entries.items())
            if not entry.in_use and (now - entry.last_used_at) > self.idle_ttl_s
        ]
        for k in expired_keys:
            entry = self._entries.pop(k, None)
            if entry is not None:
                self._evictions += 1
                await self._close_entry(entry)
        return len(expired_keys)

    async def acquire(
        self,
        provider: str,
        account_slot: str,
        model_key: str,
        *,
        conversation_id: str = "",
        factory: Callable[[], Awaitable[Any]] | None = None,
        closer: Callable[[Any], Awaitable[None] | None] | None = None,
        is_alive: Callable[[Any], bool] | None = None,
    ) -> tuple[PooledConnection, bool]:
        await self.evict_expired()
        slot = str(account_slot or "1")
        key = self._key(provider, slot, model_key, conversation_id)
        existing = self._entries.get(key)
        if existing is not None:
            # Hard invariant: never cross-pollinate handles between different account slots.
            alive = (is_alive(existing.handle) if is_alive else True) and existing.account_slot == slot
            if alive and not existing.in_use:
                existing.in_use = True
                existing.last_used_at = time.monotonic()
                existing.reuses += 1
                self._hits += 1
                return existing, True
            if not alive:
                self._entries.pop(key, None)
                self._evictions += 1
                await self._close_entry(existing)

        # Try standby entry for the SAME (provider, account_slot, model_key) only.
        if conversation_id:
            standby_key = self._key(provider, slot, model_key, "")
            standby = self._entries.pop(standby_key, None)
            if standby is not None:
                alive = (is_alive(standby.handle) if is_alive else True) and standby.account_slot == slot
                if alive and not standby.in_use:
                    standby.conversation_id = conversation_id
                    standby.in_use = True
                    standby.last_used_at = time.monotonic()
                    standby.reuses += 1
                    self._entries[key] = standby
                    self._hits += 1
                    return standby, False
                self._evictions += 1
                await self._close_entry(standby)

        if factory is None:
            raise HTTPException(503, f"没有可用的 {provider} 连接工厂。")

        # Enforce capacity cap per provider
        prov_keys = [k for k in self._entries if k[0] == key[0] and not self._entries[k].in_use]
        while len([k for k in self._entries if k[0] == key[0]]) >= self.max_per_provider and prov_keys:
            oldest = min(prov_keys, key=lambda k: self._entries[k].last_used_at)
            prov_keys.remove(oldest)
            old_entry = self._entries.pop(oldest, None)
            if old_entry is not None:
                self._evictions += 1
                await self._close_entry(old_entry)

        handle = await factory()
        entry = PooledConnection(
            provider=key[0],
            account_slot=slot,
            model_key=key[2],
            conversation_id=conversation_id or None,
            handle=handle,
            in_use=True,
            closer=closer,
        )
        self._entries[key] = entry
        self._misses += 1
        return entry, False

    async def prewarm(
        self,
        provider: str,
        account_slot: str,
        model_key: str,
        factory: Callable[[], Awaitable[Any]],
        *,
        closer: Callable[[Any], Awaitable[None] | None] | None = None,
    ) -> PooledConnection:
        entry, _ = await self.acquire(
            provider, account_slot, model_key, conversation_id="", factory=factory, closer=closer
        )
        entry.in_use = False
        entry.last_used_at = time.monotonic()
        return entry

    async def release(self, entry: PooledConnection, *, keep: bool = True) -> None:
        key = self._key(entry.provider, entry.account_slot, entry.model_key, entry.conversation_id or "")
        entry.in_use = False
        entry.last_used_at = time.monotonic()
        if not keep:
            if self._entries.get(key) is entry:
                self._entries.pop(key, None)
            await self._close_entry(entry)

    async def invalidate_account(self, provider: str, account_slot: str) -> int:
        prov = (provider or "").strip().lower()
        slot = str(account_slot or "1")
        removed = 0
        for k in [k for k in list(self._entries) if k[0] == prov and k[1] == slot]:
            entry = self._entries.pop(k, None)
            if entry is not None:
                removed += 1
                await self._close_entry(entry)
        return removed

    async def invalidate_conversation(self, conversation_id: str) -> int:
        if not conversation_id:
            return 0
        removed = 0
        for k in [k for k in list(self._entries) if k[3] == conversation_id]:
            entry = self._entries.pop(k, None)
            if entry is not None:
                removed += 1
                await self._close_entry(entry)
        return removed

    async def close_all(self) -> None:
        for k in list(self._entries):
            entry = self._entries.pop(k, None)
            if entry is not None:
                await self._close_entry(entry)

    def stats(self) -> dict[str, Any]:
        by_slot: dict[str, int] = {}
        for k in self._entries:
            label = f"{k[0]}:#{k[1]}"
            by_slot[label] = by_slot.get(label, 0) + 1
        return {
            "active_connections": len(self._entries),
            "hits": self._hits,
            "misses": self._misses,
            "evictions": self._evictions,
            "by_account_slot": by_slot,
        }


# ─── R02: ProviderManager ────────────────────────────────────────────────────

@dataclass(slots=True)
class ProviderProfile:
    provider: str
    display_name: str
    auth_kind: str  # "oauth" | "api_key" | "local"
    supports_slots: bool = False
    slots: tuple[str, ...] = ("1",)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ProviderManager:
    """R02: Manages provider catalog, account slots, adapter lookup, and login/sign-out lifecycle."""

    DEFAULT_PROFILES: tuple[ProviderProfile, ...] = (
        ProviderProfile("ollama", "Ollama (本地)", "local", False, ("1",)),
        ProviderProfile("antigravity", "Antigravity (Google)", "oauth", True, ("1", "2", "3")),
        ProviderProfile("codex", "Codex (ChatGPT)", "oauth", True, ("1", "2", "3")),
        ProviderProfile("claude", "Claude (Anthropic)", "oauth", True, ("1", "2", "3")),
        ProviderProfile("deepseek", "DeepSeek", "api_key", False, ("1",)),
        ProviderProfile("custom", "自定义 OpenAI 兼容", "api_key", False, ("1",)),
    )

    def __init__(self, pool: ConnectionPool, health: ModelHealth) -> None:
        self._pool = pool
        self._health = health
        self._profiles: dict[str, ProviderProfile] = {p.provider: p for p in self.DEFAULT_PROFILES}
        self._adapters: dict[str, ModelAdapter] = {}
        self._active_slots: dict[str, str] = {p.provider: "1" for p in self.DEFAULT_PROFILES}
        self._auth_state: dict[tuple[str, str], dict[str, Any]] = {}

    def register_adapter(self, adapter: ModelAdapter) -> None:
        self._adapters[adapter.provider_id.strip().lower()] = adapter

    def get_adapter(self, provider: str) -> ModelAdapter | None:
        return self._adapters.get((provider or "").strip().lower())

    def set_active_slot(self, provider: str, slot: str) -> str:
        prov = (provider or "ollama").strip().lower()
        prof = self._profiles.get(prov)
        normalized = str(slot or "1").strip()
        if prof and normalized not in prof.slots:
            normalized = prof.slots[0]
        self._active_slots[prov] = normalized
        return normalized

    def active_slot(self, provider: str) -> str:
        return self._active_slots.get((provider or "ollama").strip().lower(), "1")

    def update_auth(
        self,
        provider: str,
        slot: str = "1",
        *,
        logged_in: bool,
        account_label: str = "",
        plan: str = "",
        models: list[str] | None = None,
    ) -> dict[str, Any]:
        key = ((provider or "").strip().lower(), str(slot or "1"))
        state = {
            "provider": key[0],
            "slot": key[1],
            "logged_in": bool(logged_in),
            "account_label": account_label,
            "plan": plan,
            "models": list(models or []),
            "updated_at": time.time(),
        }
        self._auth_state[key] = state
        if logged_in:
            self._health.record_success(key[0], key[1])
        return state

    def auth_info(self, provider: str, slot: str | None = None) -> dict[str, Any]:
        prov = (provider or "").strip().lower()
        resolved_slot = str(slot or self.active_slot(prov))
        return dict(
            self._auth_state.get(
                (prov, resolved_slot),
                {"provider": prov, "slot": resolved_slot, "logged_in": prov == "ollama", "models": []},
            )
        )

    async def on_sign_out(self, provider: str, slot: str = "1") -> None:
        prov = (provider or "").strip().lower()
        resolved_slot = str(slot or "1")
        self._auth_state[(prov, resolved_slot)] = {
            "provider": prov,
            "slot": resolved_slot,
            "logged_in": False,
            "account_label": "",
            "plan": "",
            "models": [],
            "updated_at": time.time(),
        }
        await self._pool.invalidate_account(prov, resolved_slot)

    def list_providers(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for prof in self._profiles.values():
            slot = self.active_slot(prof.provider)
            out.append(
                {
                    **prof.to_dict(),
                    "active_slot": slot,
                    "has_adapter": prof.provider in self._adapters,
                    "auth": self.auth_info(prof.provider, slot),
                    "health": self._health.get(prof.provider, slot),
                }
            )
        return out


# ─── R10: UsageManager ───────────────────────────────────────────────────────

class UsageManager:
    """R10: Unified Token, quota window, reset timestamp, and segmented turn-timing aggregator."""

    def __init__(self, tracker: Any | None = None) -> None:
        self._tracker = tracker
        self._quotas: dict[tuple[str, str], dict[str, Any]] = {}
        self._recent_timings: list[dict[str, Any]] = []

    def bind_tracker(self, tracker: Any) -> None:
        self._tracker = tracker

    def update_quota(
        self,
        provider: str,
        slot: str = "1",
        *,
        windows: list[dict[str, Any]],
        plan: str = "",
        blocked: bool = False,
    ) -> dict[str, Any]:
        key = ((provider or "").strip().lower(), str(slot or "1"))
        rec = {
            "provider": key[0],
            "slot": key[1],
            "plan": plan,
            "blocked": bool(blocked),
            "windows": list(windows),
            "updated_at": time.time(),
        }
        self._quotas[key] = rec
        return rec

    def record_turn(
        self,
        *,
        provider: str,
        model: str,
        account_slot: str = "1",
        conversation_id: str = "",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cached_tokens: int = 0,
        estimated: bool = False,
        timing: dict[str, int | None] | None = None,
    ) -> dict[str, Any]:
        seg = dict(timing or {})
        duration_ms = int(seg.get("total_ms") or 0)
        if self._tracker is not None and (prompt_tokens or completion_tokens):
            try:
                self._tracker.record(
                    provider=provider,
                    model=model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    cached_tokens=cached_tokens,
                    duration_ms=duration_ms,
                    conversation_id=conversation_id,
                    estimated=bool(estimated),
                )
            except TypeError:
                try:
                    self._tracker.record(
                        provider=provider,
                        model=model,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        cached_tokens=cached_tokens,
                        duration_ms=duration_ms,
                        conversation_id=conversation_id,
                    )
                except Exception:
                    pass
            except Exception:
                pass
        sample = {
            "provider": provider,
            "model": model,
            "account_slot": str(account_slot or "1"),
            "conversation_id": conversation_id,
            "prompt_tokens": int(prompt_tokens),
            "completion_tokens": int(completion_tokens),
            "cached_tokens": int(cached_tokens),
            "estimated": bool(estimated),
            "timing": seg,
            "recorded_at": time.time(),
        }
        self._recent_timings.append(sample)
        if len(self._recent_timings) > 64:
            del self._recent_timings[: len(self._recent_timings) - 64]
        return sample

    def summary(self) -> dict[str, Any]:
        ledger = self._tracker.summary() if self._tracker is not None else {}
        return {
            "ledger": ledger,
            "quotas": [v for _, v in sorted(self._quotas.items())],
            "recent_timings": self._recent_timings[-10:],
        }
