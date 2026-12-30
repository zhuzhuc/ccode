"""ccode Unified Agent Runtime (v0.1.1 / Roadmap Stage 1: R01-R12)."""
from __future__ import annotations

from typing import Any

from ccode import __version__
from ccode.runtime.capabilities import CORE_PROVIDERS, CapabilityRegistry, ModelHealth
from ccode.runtime.errors import ErrorCategory, ErrorManager, RuntimeErrorInfo
from ccode.runtime.events import EventBus, RuntimeEvent, StreamManager, StreamTurnState
from ccode.runtime.retry import (
    RETRYABLE_HTTP_STATUS,
    RetryBudget,
    RetryPolicy,
    SideEffectGuard,
    is_mutating_tool,
    is_transient_network_error,
    run_with_retry,
)
from ccode.runtime.providers import (
    AdapterRequest,
    AdapterResponse,
    CallableModelAdapter,
    ConnectionPool,
    ModelAdapter,
    PooledConnection,
    ProviderManager,
    UsageManager,
)
from ccode.runtime.sessions import (
    ManagedTask,
    RegisteredTool,
    SessionManager,
    SessionState,
    TaskManager,
    ToolCallRequest,
    ToolCallResult,
    ToolRouter,
)


class AgentRuntime:
    """Single runtime facade unifying R01-R12 across providers, sessions, tools, streams, and telemetry."""

    def __init__(self, *, usage_tracker: Any | None = None, sandbox: Any | None = None) -> None:
        self.errors = ErrorManager()
        self.event_bus = EventBus()
        self.streams = StreamManager(self.event_bus)
        self.capabilities = CapabilityRegistry()
        self.health = ModelHealth(self.errors)
        self.pool = ConnectionPool()
        self.providers = ProviderManager(self.pool, self.health)
        self.usage = UsageManager(usage_tracker)
        self.tools = ToolRouter(self.event_bus, self.errors)
        self.sessions = SessionManager()
        self.tasks = TaskManager(self.event_bus)
        self.sandbox = sandbox

    def status(self) -> dict[str, Any]:
        expired = self.tasks.expire_stale()
        return {
            "version": __version__,
            "stage": "0.1.3-computer-use",
            "providers": self.providers.list_providers(),
            "health": self.health.snapshot(),
            "pool": self.pool.stats(),
            "events": self.event_bus.stats(),
            "active_tasks": [t for t in self.tasks.list_tasks(limit=30) if t["state"] in {"running", "paused"}],
            "expired_cleaned": len(expired),
            "recent_errors": self.errors.recent(limit=10),
            "sandbox": self.sandbox.runtime_status() if self.sandbox is not None else None,
        }


__all__ = [
    "AgentRuntime",
    "CORE_PROVIDERS",
    "CapabilityRegistry",
    "ModelHealth",
    "ErrorCategory",
    "ErrorManager",
    "RuntimeErrorInfo",
    "EventBus",
    "RuntimeEvent",
    "StreamManager",
    "StreamTurnState",
    "RETRYABLE_HTTP_STATUS",
    "RetryBudget",
    "RetryPolicy",
    "SideEffectGuard",
    "is_mutating_tool",
    "is_transient_network_error",
    "run_with_retry",
    "AdapterRequest",
    "AdapterResponse",
    "CallableModelAdapter",
    "ConnectionPool",
    "ModelAdapter",
    "PooledConnection",
    "ProviderManager",
    "UsageManager",
    "ManagedTask",
    "RegisteredTool",
    "SessionManager",
    "SessionState",
    "TaskManager",
    "ToolCallRequest",
    "ToolCallResult",
    "ToolRouter",
]
