"""R04 StreamManager & R06 EventBus: sequenced conversation/task/step events and unified stream timing."""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Literal

from ccode.runtime.errors import RuntimeErrorInfo

EventKind = Literal[
    "phase",
    "first_token",
    "delta",
    "reasoning",
    "step",
    "context",
    "approval_wait",
    "done",
    "interrupted",
    "error",
    "task_state",
]


@dataclass(slots=True)
class RuntimeEvent:
    conversation_id: str
    task_id: str
    step_id: str
    seq: int
    kind: EventKind
    payload: dict[str, Any]
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EventBus:
    """R06 EventBus: assigns monotonic per-conversation sequence numbers with strict conversation isolation."""

    def __init__(self, max_events_per_conversation: int = 512) -> None:
        self._max_events = max_events_per_conversation
        self._seq: dict[str, int] = {}
        self._buffers: dict[str, list[RuntimeEvent]] = {}
        self._subscribers: dict[str, list[Callable[[RuntimeEvent], None]]] = {}

    def publish(
        self,
        conversation_id: str,
        kind: EventKind,
        payload: dict[str, Any],
        *,
        task_id: str = "",
        step_id: str = "",
    ) -> RuntimeEvent:
        seq = self._seq.get(conversation_id, 0) + 1
        self._seq[conversation_id] = seq
        event = RuntimeEvent(
            conversation_id=conversation_id,
            task_id=task_id,
            step_id=step_id or f"s{seq}",
            seq=seq,
            kind=kind,
            payload=dict(payload),
        )
        buf = self._buffers.setdefault(conversation_id, [])
        buf.append(event)
        if len(buf) > self._max_events:
            del buf[: len(buf) - self._max_events]
        for cb in list(self._subscribers.get(conversation_id, ())):
            try:
                cb(event)
            except Exception:
                pass
        return event

    def subscribe(self, conversation_id: str, callback: Callable[[RuntimeEvent], None]) -> Callable[[], None]:
        subs = self._subscribers.setdefault(conversation_id, [])
        subs.append(callback)

        def unsubscribe() -> None:
            items = self._subscribers.get(conversation_id)
            if items and callback in items:
                items.remove(callback)
                if not items:
                    self._subscribers.pop(conversation_id, None)

        return unsubscribe

    def history(self, conversation_id: str, *, since_seq: int = 0, limit: int = 200) -> list[dict[str, Any]]:
        buf = self._buffers.get(conversation_id, [])
        filtered = [ev.to_dict() for ev in buf if ev.seq > since_seq]
        return filtered[-max(1, limit) :]

    def last_seq(self, conversation_id: str) -> int:
        return self._seq.get(conversation_id, 0)

    def clear(self, conversation_id: str) -> None:
        self._buffers.pop(conversation_id, None)
        self._seq.pop(conversation_id, None)
        self._subscribers.pop(conversation_id, None)

    def stats(self) -> dict[str, int]:
        return {
            "conversations": len(self._buffers),
            "buffered_events": sum(len(v) for v in self._buffers.values()),
        }


def _merge_intervals(
    intervals: list[tuple[float, float]],
    *,
    clamp_start: float | None = None,
    clamp_end: float | None = None,
) -> float:
    """Return total non-overlapping duration in seconds across intervals, optionally clamped to [clamp_start, clamp_end]."""
    cleaned: list[tuple[float, float]] = []
    for s, e in intervals:
        lo = max(s, clamp_start) if clamp_start is not None else s
        hi = min(e, clamp_end) if clamp_end is not None else e
        if hi > lo:
            cleaned.append((lo, hi))
    if not cleaned:
        return 0.0
    cleaned.sort(key=lambda pair: pair[0])
    total = 0.0
    cur_s, cur_e = cleaned[0]
    for s, e in cleaned[1:]:
        if s <= cur_e:
            if e > cur_e:
                cur_e = e
        else:
            total += cur_e - cur_s
            cur_s, cur_e = s, e
    total += cur_e - cur_s
    return total


@dataclass
class StreamTurnState:
    conversation_id: str
    task_id: str
    provider: str
    model: str
    sent_monotonic: float = field(default_factory=time.monotonic)
    accepted_monotonic: float | None = None
    first_token_monotonic: float | None = None
    finished_monotonic: float | None = None
    approval_wait_ms: int = 0
    _approval_started: float | None = None
    _active_approvals: dict[str, tuple[str, float]] = field(default_factory=dict)
    _approval_intervals: list[tuple[float, float]] = field(default_factory=list)
    _approval_intervals_by_kind: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    delta_chunks: int = 0
    reasoning_keys: set[str] = field(default_factory=set)
    completed: bool = False
    interrupted: bool = False

    def begin_approval(self, kind: str = "read", token: str | None = None, *, now: float | None = None) -> str:
        norm_kind = (kind or "read").strip().lower() or "read"
        tok = token or f"{norm_kind}:{uuid.uuid4().hex[:8]}"
        ts = time.monotonic() if now is None else float(now)
        if tok not in self._active_approvals:
            self._active_approvals[tok] = (norm_kind, ts)
        if self._approval_started is None:
            self._approval_started = ts
        return tok

    def end_approval(self, token: str | None = None, *, kind: str | None = None, now: float | None = None) -> int:
        ts = time.monotonic() if now is None else float(now)
        entry: tuple[str, float] | None = None
        if token is not None and token in self._active_approvals:
            entry = self._active_approvals.pop(token)
        elif token is None:
            norm_kind = (kind or "").strip().lower()
            for k_tok in list(self._active_approvals.keys()):
                k_name, _ = self._active_approvals[k_tok]
                if not norm_kind or k_name == norm_kind:
                    entry = self._active_approvals.pop(k_tok)
                    break
        if entry is None:
            return 0
        k_name, started = entry
        if ts > started:
            self._approval_intervals.append((started, ts))
            self._approval_intervals_by_kind.setdefault(k_name, []).append((started, ts))
        if not self._active_approvals:
            self._approval_started = None
        self.approval_wait_ms = max(
            0,
            int(round(_merge_intervals(self._all_intervals(ts), clamp_start=self.sent_monotonic, clamp_end=ts) * 1000)),
        )
        return max(0, int(round((ts - started) * 1000)))

    def close_all_approvals(self, *, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else float(now)
        for tok in list(self._active_approvals.keys()):
            self.end_approval(tok, now=ts)
        if self._approval_started is not None:
            if ts > self._approval_started:
                self._approval_intervals.append((self._approval_started, ts))
                self._approval_intervals_by_kind.setdefault("read", []).append((self._approval_started, ts))
            self._approval_started = None
        self.approval_wait_ms = max(
            0,
            int(round(_merge_intervals(self._all_intervals(ts), clamp_start=self.sent_monotonic, clamp_end=ts) * 1000)),
        )

    def _all_intervals(self, end_t: float) -> list[tuple[float, float]]:
        ivs = list(self._approval_intervals)
        for _, started in self._active_approvals.values():
            if end_t > started:
                ivs.append((started, end_t))
        if not self._active_approvals and self._approval_started is not None and end_t > self._approval_started:
            ivs.append((self._approval_started, end_t))
        return ivs

    def _intervals_by_kind(self, end_t: float) -> dict[str, list[tuple[float, float]]]:
        grouped: dict[str, list[tuple[float, float]]] = {
            k: list(v) for k, v in self._approval_intervals_by_kind.items()
        }
        for k_name, started in self._active_approvals.values():
            if end_t > started:
                grouped.setdefault(k_name, []).append((started, end_t))
        return grouped

    def timing(self, *, now: float | None = None) -> dict[str, Any]:
        end_t = float(now) if now is not None else (self.finished_monotonic or time.monotonic())
        total_ms = max(0, int(round((end_t - self.sent_monotonic) * 1000)))
        all_ivs = self._all_intervals(end_t)
        merged_wait_s = _merge_intervals(all_ivs, clamp_start=self.sent_monotonic, clamp_end=end_t)
        merged_wait_ms = max(0, int(round(merged_wait_s * 1000)))
        # Keep compatibility if approval_wait_ms was manually mutated in a test without intervals
        if not all_ivs and self.approval_wait_ms > 0:
            merged_wait_ms = int(self.approval_wait_ms)
            merged_wait_s = merged_wait_ms / 1000.0
        else:
            self.approval_wait_ms = merged_wait_ms
        active_ms = max(0, total_ms - merged_wait_ms)

        by_kind_raw = self._intervals_by_kind(end_t)
        waits_by_kind: dict[str, int] = {}
        for k_name, ivs in by_kind_raw.items():
            ms_val = max(0, int(round(_merge_intervals(ivs, clamp_start=self.sent_monotonic, clamp_end=end_t) * 1000)))
            if ms_val > 0 or ivs:
                waits_by_kind[k_name] = ms_val

        if self.accepted_monotonic is not None:
            pre_ack_wait = _merge_intervals(all_ivs, clamp_start=self.sent_monotonic, clamp_end=self.accepted_monotonic)
            send_to_ack_ms: int | None = max(
                0,
                int(round(((self.accepted_monotonic - self.sent_monotonic) - pre_ack_wait) * 1000)),
            )
        else:
            send_to_ack_ms = None

        if self.first_token_monotonic is not None:
            ttft_ms: int | None = max(0, int(round((self.first_token_monotonic - self.sent_monotonic) * 1000)))
            pre_ft_wait = _merge_intervals(all_ivs, clamp_start=self.sent_monotonic, clamp_end=self.first_token_monotonic)
            net_first_token_ms: int | None = max(
                0,
                int(round(((self.first_token_monotonic - self.sent_monotonic) - pre_ft_wait) * 1000)),
            )
        else:
            ttft_ms = None
            net_first_token_ms = None

        if self.first_token_monotonic is not None and self.accepted_monotonic is not None:
            mid_wait = _merge_intervals(all_ivs, clamp_start=self.accepted_monotonic, clamp_end=self.first_token_monotonic)
            ack_to_first_token_ms: int | None = max(
                0,
                int(round((max(0.0, self.first_token_monotonic - self.accepted_monotonic) - mid_wait) * 1000)),
            )
        else:
            ack_to_first_token_ms = None

        if self.first_token_monotonic is not None:
            generation_ms: int | None = max(0, int(round((end_t - self.first_token_monotonic) * 1000)))
            gen_wait = _merge_intervals(all_ivs, clamp_start=self.first_token_monotonic, clamp_end=end_t)
            net_generation_ms: int | None = max(
                0,
                int(round((max(0.0, end_t - self.first_token_monotonic) - gen_wait) * 1000)),
            )
        else:
            generation_ms = None
            net_generation_ms = None

        return {
            "total_ms": total_ms,
            "active_ms": active_ms,
            "prep_ms": send_to_ack_ms,
            "preparation_ms": send_to_ack_ms,
            "send_to_ack_ms": send_to_ack_ms,
            "first_token_ms": ttft_ms,
            "net_first_token_ms": net_first_token_ms,
            "after_accept_ms": ack_to_first_token_ms,
            "ack_to_first_token_ms": ack_to_first_token_ms,
            "approval_wait_ms": merged_wait_ms,
            "approval_waits_by_kind": waits_by_kind,
            "generation_ms": generation_ms,
            "net_generation_ms": net_generation_ms,
        }


class StreamManager:
    """R04 StreamManager: normalizes first-token, delta, public reasoning, completion, and interruption streams."""

    def __init__(self, event_bus: EventBus) -> None:
        self._bus = event_bus
        self._active: dict[str, StreamTurnState] = {}
        self._waiters: dict[str, asyncio.Event] = {}

    def begin(self, conversation_id: str, task_id: str, *, provider: str = "", model: str = "") -> StreamTurnState:
        state = StreamTurnState(
            conversation_id=conversation_id,
            task_id=task_id,
            provider=provider,
            model=model,
        )
        self._active[conversation_id] = state
        self._waiter(conversation_id).clear()
        self._emit(conversation_id, "phase", {"phase": "connecting"}, task_id=task_id)
        return state

    def mark_phase(self, conversation_id: str, phase: str) -> RuntimeEvent:
        state = self._active.get(conversation_id)
        if state and phase == "waiting" and state.accepted_monotonic is None:
            state.accepted_monotonic = time.monotonic()
        return self._emit(conversation_id, "phase", {"phase": phase}, task_id=state.task_id if state else "")

    def begin_approval(
        self,
        conversation_id: str,
        kind: str = "read",
        token: str | None = None,
        *,
        label: str = "",
    ) -> str:
        state = self._active.get(conversation_id)
        norm_kind = (kind or "read").strip().lower() or "read"
        tok = state.begin_approval(norm_kind, token) if state is not None else (token or f"{norm_kind}:{uuid.uuid4().hex[:8]}")
        self._emit(
            conversation_id,
            "approval_wait",
            {"waiting": True, "kind": norm_kind, "token": tok, "label": label},
            task_id=state.task_id if state else "",
        )
        return tok

    def end_approval(
        self,
        conversation_id: str,
        token: str | None = None,
        *,
        kind: str | None = None,
    ) -> int:
        state = self._active.get(conversation_id)
        elapsed_ms = state.end_approval(token, kind=kind) if state is not None else 0
        self._emit(
            conversation_id,
            "approval_wait",
            {"waiting": False, "kind": (kind or "").strip().lower(), "token": token or "", "elapsed_ms": elapsed_ms},
            task_id=state.task_id if state else "",
        )
        return elapsed_ms

    def begin_approval_wait(
        self,
        conversation_id: str,
        *,
        label: str = "",
        kind: str = "read",
        token: str | None = None,
    ) -> RuntimeEvent:
        state = self._active.get(conversation_id)
        norm_kind = (kind or "read").strip().lower() or "read"
        tok = state.begin_approval(norm_kind, token) if state is not None else (token or "")
        return self._emit(
            conversation_id,
            "approval_wait",
            {"waiting": True, "kind": norm_kind, "token": tok, "label": label},
            task_id=state.task_id if state else "",
        )

    def end_approval_wait(
        self,
        conversation_id: str,
        *,
        token: str | None = None,
        kind: str | None = None,
    ) -> None:
        state = self._active.get(conversation_id)
        if state is not None:
            state.end_approval(token, kind=kind)

    def emit_delta(self, conversation_id: str, text: str) -> RuntimeEvent:
        state = self._active.get(conversation_id)
        task_id = state.task_id if state else ""
        if state and text and text.strip() and state.first_token_monotonic is None:
            state.first_token_monotonic = time.monotonic()
            self._emit(conversation_id, "first_token", state.timing(), task_id=task_id)
        if state:
            state.delta_chunks += 1
        return self._emit(conversation_id, "delta", {"text": text}, task_id=task_id)

    def emit_reasoning(self, conversation_id: str, summary: str, *, key: str = "thought") -> RuntimeEvent:
        state = self._active.get(conversation_id)
        task_id = state.task_id if state else ""
        if state:
            state.reasoning_keys.add(key)
        return self._emit(
            conversation_id,
            "reasoning",
            {"summary": summary, "key": key},
            task_id=task_id,
            step_id=f"reasoning:{key}",
        )

    def emit_step(self, conversation_id: str, step: dict[str, Any]) -> RuntimeEvent:
        state = self._active.get(conversation_id)
        task_id = state.task_id if state else ""
        step_id = str(step.get("call_id") or step.get("id") or f"step-{uuid.uuid4().hex[:6]}")
        return self._emit(conversation_id, "step", step, task_id=task_id, step_id=step_id)

    def emit_context(self, conversation_id: str, notice: dict[str, Any]) -> RuntimeEvent:
        state = self._active.get(conversation_id)
        task_id = state.task_id if state else ""
        step_id = str(notice.get("call_id") or notice.get("id") or f"ctx-{uuid.uuid4().hex[:6]}")
        return self._emit(conversation_id, "context", notice, task_id=task_id, step_id=step_id)

    def complete(self, conversation_id: str, *, response: str = "", usage: dict[str, Any] | None = None) -> dict[str, Any]:
        state = self._active.pop(conversation_id, None)
        timing: dict[str, Any] = {}
        task_id = ""
        if state:
            now_t = time.monotonic()
            state.close_all_approvals(now=now_t)
            if state.first_token_monotonic is None and response.strip():
                state.first_token_monotonic = now_t
            state.finished_monotonic = now_t
            state.completed = True
            timing = state.timing(now=now_t)
            task_id = state.task_id
        self._emit(
            conversation_id,
            "done",
            {"timing": timing, "usage": usage or {}, "response_chars": len(response)},
            task_id=task_id,
        )
        return timing

    def interrupt(
        self,
        conversation_id: str,
        *,
        reason: str = "cancelled",
        error: RuntimeErrorInfo | None = None,
    ) -> dict[str, Any]:
        state = self._active.pop(conversation_id, None)
        timing: dict[str, Any] = {}
        task_id = ""
        if state:
            now_t = time.monotonic()
            state.close_all_approvals(now=now_t)
            state.finished_monotonic = now_t
            state.interrupted = True
            timing = state.timing(now=now_t)
            task_id = state.task_id
        payload: dict[str, Any] = {"reason": reason, "timing": timing}
        if error is not None:
            payload["error"] = error.to_dict()
        self._emit(conversation_id, "interrupted", payload, task_id=task_id)
        return timing

    def active_state(self, conversation_id: str) -> StreamTurnState | None:
        return self._active.get(conversation_id)

    def _waiter(self, conversation_id: str) -> asyncio.Event:
        w = self._waiters.get(conversation_id)
        if w is None:
            w = asyncio.Event()
            self._waiters[conversation_id] = w
        return w

    def _emit(
        self,
        conversation_id: str,
        kind: EventKind,
        payload: dict[str, Any],
        *,
        task_id: str = "",
        step_id: str = "",
    ) -> RuntimeEvent:
        ev = self._bus.publish(conversation_id, kind, payload, task_id=task_id, step_id=step_id)
        self._waiter(conversation_id).set()
        return ev


_ACTIVE_STREAM_MANAGER: StreamManager | None = None


def set_active_stream_manager(manager: StreamManager | None) -> None:
    global _ACTIVE_STREAM_MANAGER
    _ACTIVE_STREAM_MANAGER = manager


def get_active_stream_manager() -> StreamManager | None:
    return _ACTIVE_STREAM_MANAGER


def begin_active_approval(
    conversation_id: str,
    kind: str = "read",
    token: str | None = None,
    *,
    label: str = "",
) -> str:
    mgr = _ACTIVE_STREAM_MANAGER
    if mgr is None or not conversation_id:
        return token or f"{kind}:{uuid.uuid4().hex[:8]}"
    try:
        return mgr.begin_approval(conversation_id, kind=kind, token=token, label=label)
    except Exception:
        return token or ""


def end_active_approval(
    conversation_id: str,
    token: str | None = None,
    *,
    kind: str | None = None,
) -> int:
    mgr = _ACTIVE_STREAM_MANAGER
    if mgr is None or not conversation_id:
        return 0
    try:
        return mgr.end_approval(conversation_id, token=token, kind=kind)
    except Exception:
        return 0


def mark_active_phase(conversation_id: str, phase: str) -> None:
    mgr = _ACTIVE_STREAM_MANAGER
    if mgr is None or not conversation_id:
        return
    try:
        mgr.mark_phase(conversation_id, phase)
    except Exception:
        pass
