"""Unified bounded network retry controller and non-replay side-effect guard (v2.8)."""
from __future__ import annotations

import asyncio
import inspect
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, TypeVar

T = TypeVar("T")

RETRYABLE_HTTP_STATUS: frozenset[int] = frozenset({408, 409, 425, 429, 500, 502, 503, 504})

_MUTATING_EXACT_TOOLS: frozenset[str] = frozenset({
    "project_file_write",
    "project_file_patch",
    "terminal_run",
    "terminal_start",
    "terminal_stop",
    "terminal_send",
    "open_app",
    "invoke_subagent",
    "kill_subagent",
    "computer_click",
    "computer_type",
    "computer_scroll",
    "computer_drag",
    "computer_action",
    "browser_click",
    "browser_type",
    "browser_fill",
    "browser_navigate",
    "browser_press",
    "browser_scroll",
    "browser_eval",
    "browser_action",
    "office_create",
    "office_edit",
    "office_write",
})

_MUTATING_PREFIXES: tuple[str, ...] = (
    "computer_",
    "desktop_",
    "terminal_",
    "write_",
    "edit_",
    "patch_",
    "delete_",
    "remove_",
    "create_",
    "save_",
    "run_",
    "exec_",
    "shell_",
)

_READONLY_MCP_HINTS: tuple[str, ...] = (
    "get_",
    "list_",
    "read_",
    "search_",
    "query_",
    "describe_",
    "inspect_",
    "fetch_",
    "find_",
    "view_",
    "show_",
    "status",
    "info",
)


def is_mutating_tool(tool_name: str) -> bool:
    """Return True if executing the tool can mutate files, shell, desktop, browser, or external state."""
    name = (tool_name or "").strip().lower()
    if not name:
        return False
    if name in _MUTATING_EXACT_TOOLS:
        return True
    if name.startswith("mcp_") or name.startswith("mcp:"):
        tail = name.split(":", 1)[-1] if ":" in name else name[4:]
        if any(tail.startswith(p) or tail.endswith(p) for p in _READONLY_MCP_HINTS):
            return False
        return True
    if name.startswith("browser_"):
        return name not in {"browser_status", "browser_screenshot", "browser_snapshot", "browser_read", "browser_tabs"}
    return name.startswith(_MUTATING_PREFIXES)


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Caps BOTH total retry count and cumulative wall-clock elapsed duration."""

    max_retries: int = 3
    max_total_elapsed_s: float = 30.0
    base_delay_s: float = 0.5
    max_delay_s: float = 8.0

    def compute_delay(self, retry_index: int) -> float:
        base = max(0.0, float(self.base_delay_s))
        cap = max(base, float(self.max_delay_s))
        return min(cap, base * (2 ** max(0, int(retry_index))))


@dataclass
class SideEffectGuard:
    """Prevents transparent replay once any output/tool-call was emitted or any side effect executed."""

    emitted_output: bool = False
    executed_side_effects: list[str] = field(default_factory=list)

    def mark_output(self) -> None:
        self.emitted_output = True

    def mark_tool_call(self, tool_name: str = "") -> None:
        self.emitted_output = True
        if tool_name and is_mutating_tool(tool_name):
            self.record_side_effect(f"tool_call:{tool_name}")

    def record_side_effect(self, action: str) -> None:
        label = str(action or "side_effect").strip() or "side_effect"
        self.executed_side_effects.append(label)

    def can_retry(self) -> bool:
        return (not self.emitted_output) and (len(self.executed_side_effects) == 0)

    def block_reason(self) -> str:
        if self.executed_side_effects:
            return f"side_effect_executed:{self.executed_side_effects[-1]}"
        if self.emitted_output:
            return "output_already_emitted"
        return ""


def is_transient_network_error(exc: BaseException) -> bool:
    """Return True only for retryable transient transport or 408/409/425/429/5xx errors."""
    if isinstance(exc, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
        return False
    if isinstance(exc, (TimeoutError, ConnectionError, BrokenPipeError, ConnectionResetError)):
        return True
    cls_name = type(exc).__name__
    mod_name = type(exc).__module__ or ""
    if mod_name.startswith("httpx") or mod_name.startswith("httpcore"):
        if cls_name in {
            "TimeoutException",
            "ConnectTimeout",
            "ReadTimeout",
            "WriteTimeout",
            "PoolTimeout",
            "ConnectError",
            "ReadError",
            "WriteError",
            "RemoteProtocolError",
            "NetworkError",
        }:
            return True
    resp = getattr(exc, "response", None)
    status = getattr(resp, "status_code", None) if resp is not None else getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status in RETRYABLE_HTTP_STATUS
    return False


async def _invoke_on_retry(
    on_retry: Callable[[int, BaseException | None, float], Any] | None,
    attempt_num: int,
    exc: BaseException | None,
    delay: float,
) -> None:
    if on_retry is None:
        return
    res = on_retry(attempt_num, exc, delay)
    if inspect.isawaitable(res):
        await res


class RetryBudget:
    """Stateful retry budget for streaming generators and multi-stage request loops."""

    def __init__(
        self,
        *,
        policy: RetryPolicy | None = None,
        guard: SideEffectGuard | None = None,
        is_retryable: Callable[[BaseException], bool] | None = None,
        sleep_fn: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.policy = policy or RetryPolicy()
        self.guard = guard if guard is not None else SideEffectGuard()
        self.is_retryable = is_retryable or is_transient_network_error
        self.sleep_fn = sleep_fn
        self.clock = clock
        self.started = self.clock()
        self.retries_used = 0

    def elapsed_s(self) -> float:
        return max(0.0, self.clock() - self.started)

    def remaining_s(self) -> float:
        return max(0.0, float(self.policy.max_total_elapsed_s) - self.elapsed_s())

    def next_delay_s(self) -> float | None:
        if not self.guard.can_retry():
            return None
        if self.retries_used >= max(0, int(self.policy.max_retries)):
            return None
        rem = self.remaining_s()
        if rem <= 0.0:
            return None
        raw = self.policy.compute_delay(self.retries_used)
        # Never sleep past the remaining budget; keep tiny headroom so we don't sleep
        # only to immediately expire if raw_delay >= remaining.
        delay = min(raw, rem)
        if delay < 0.0:
            return None
        return delay

    def can_retry_status(self, status_code: int) -> bool:
        return status_code in RETRYABLE_HTTP_STATUS and self.next_delay_s() is not None

    async def wait_retry(
        self,
        exc: BaseException | None = None,
        *,
        on_retry: Callable[[int, BaseException | None, float], Any] | None = None,
    ) -> bool:
        delay = self.next_delay_s()
        if delay is None:
            return False
        self.retries_used += 1
        await _invoke_on_retry(on_retry, self.retries_used, exc, delay)
        if delay > 0:
            await self.sleep_fn(delay)
        # Re-check elapsed budget after sleep (handles slow clocks or long waits)
        if self.elapsed_s() >= float(self.policy.max_total_elapsed_s) and float(self.policy.max_total_elapsed_s) > 0:
            return False
        return self.guard.can_retry()

    async def maybe_wait_retry(
        self,
        exc: BaseException,
        *,
        on_retry: Callable[[int, BaseException | None, float], Any] | None = None,
    ) -> bool:
        if isinstance(exc, asyncio.CancelledError):
            return False
        if not self.guard.can_retry():
            return False
        if not self.is_retryable(exc):
            return False
        return await self.wait_retry(exc, on_retry=on_retry)


async def run_with_retry(
    fn: Callable[..., Awaitable[T]],
    *,
    policy: RetryPolicy | None = None,
    guard: SideEffectGuard | None = None,
    is_retryable: Callable[[BaseException], bool] | None = None,
    sleep_fn: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    clock: Callable[[], float] = time.monotonic,
    on_retry: Callable[[int, BaseException | None, float], Any] | None = None,
) -> T:
    """Execute async `fn` with bounded retry count, bounded total elapsed duration, and side-effect safety."""
    eff_policy = policy or RetryPolicy()
    budget = RetryBudget(
        policy=eff_policy,
        guard=guard,
        is_retryable=is_retryable,
        sleep_fn=sleep_fn,
        clock=clock,
    )
    takes_attempt = False
    try:
        sig = inspect.signature(fn)
        params = [
            p for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
        takes_attempt = bool(params) or has_varargs
    except (TypeError, ValueError):
        takes_attempt = False

    attempt = 0
    while True:
        try:
            if takes_attempt:
                return await fn(attempt)
            return await fn()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            should_retry = await budget.maybe_wait_retry(exc, on_retry=on_retry)
            if not should_retry:
                raise
            attempt += 1


__all__ = [
    "RETRYABLE_HTTP_STATUS",
    "RetryBudget",
    "RetryPolicy",
    "SideEffectGuard",
    "is_mutating_tool",
    "is_transient_network_error",
    "run_with_retry",
]
