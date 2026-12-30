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
    delta_chunks: int = 0
    reasoning_keys: set[str] = field(default_factory=set)
    completed: bool = False
    interrupted: bool = False

    def timing(self) -> dict[str, int | None]:
        now = self.finished_monotonic or time.monotonic()
        total_ms = max(0, int(round((now - self.sent_monotonic) * 1000)))
        prep_ms = (
            max(0, int(round((self.accepted_monotonic - self.sent_monotonic) * 1000)))
            if self.accepted_monotonic is not None
            else None
        )
        ttft_ms = (
            max(0, int(round((self.first_token_monotonic - self.sent_monotonic) * 1000)))
            if self.first_token_monotonic is not None
            else None
        )
        after_accept_ms = (
            max(0, int(round((self.first_token_monotonic - self.accepted_monotonic) * 1000)))
            if self.first_token_monotonic is not None and self.accepted_monotonic is not None
            else None
        )
        generation_ms = (
            max(0, int(round((now - self.first_token_monotonic) * 1000)))
            if self.first_token_monotonic is not None
            else None
        )
        return {
            "total_ms": total_ms,
            "prep_ms": prep_ms,
            "first_token_ms": ttft_ms,
            "after_accept_ms": after_accept_ms,
            "approval_wait_ms": self.approval_wait_ms,
            "generation_ms": generation_ms,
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

    def begin_approval_wait(self, conversation_id: str, *, label: str = "") -> RuntimeEvent:
        state = self._active.get(conversation_id)
        if state and state._approval_started is None:
            state._approval_started = time.monotonic()
        return self._emit(
            conversation_id,
            "approval_wait",
            {"waiting": True, "label": label},
            task_id=state.task_id if state else "",
        )

    def end_approval_wait(self, conversation_id: str) -> None:
        state = self._active.get(conversation_id)
        if state and state._approval_started is not None:
            state.approval_wait_ms += max(0, int(round((time.monotonic() - state._approval_started) * 1000)))
            state._approval_started = None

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

    def complete(self, conversation_id: str, *, response: str = "", usage: dict[str, Any] | None = None) -> dict[str, int | None]:
        state = self._active.pop(conversation_id, None)
        timing: dict[str, int | None] = {}
        task_id = ""
        if state:
            if state._approval_started is not None:
                state.approval_wait_ms += max(0, int(round((time.monotonic() - state._approval_started) * 1000)))
                state._approval_started = None
            if state.first_token_monotonic is None and response.strip():
                state.first_token_monotonic = time.monotonic()
            state.finished_monotonic = time.monotonic()
            state.completed = True
            timing = state.timing()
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
    ) -> dict[str, int | None]:
        state = self._active.pop(conversation_id, None)
        timing: dict[str, int | None] = {}
        task_id = ""
        if state:
            if state._approval_started is not None:
                state.approval_wait_ms += max(0, int(round((time.monotonic() - state._approval_started) * 1000)))
                state._approval_started = None
            state.finished_monotonic = time.monotonic()
            state.interrupted = True
            timing = state.timing()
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
