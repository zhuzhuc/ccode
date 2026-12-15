"""R05 ToolRouter, R07 SessionManager, and R08 TaskManager."""
from __future__ import annotations

import asyncio
import inspect
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable, Literal

from ccode.runtime.errors import ErrorManager, RuntimeErrorInfo
from ccode.runtime.events import EventBus


# ─── R05: ToolRouter ─────────────────────────────────────────────────────────

@dataclass(slots=True)
class ToolCallRequest:
    tool: str
    arguments: dict[str, Any]
    conversation_id: str
    task_id: str = ""
    provider: str = ""
    mode: str = "agent"
    project_root: str | None = None
    call_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])


@dataclass(slots=True)
class ToolCallResult:
    ok: bool
    tool: str
    call_id: str
    output: Any = None
    error: dict[str, Any] | None = None
    duration_ms: int = 0
    permission_decision: str = "allowed"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RegisteredTool:
    name: str
    handler: Callable[[ToolCallRequest], Awaitable[Any] | Any]
    required_args: tuple[str, ...] = ()
    allowed_modes: tuple[str, ...] = ("agent", "plan")
    requires_permission: bool = False
    description: str = ""


class ToolRouter:
    """R05: Unified tool dispatch with argument schema validation, permission gates, and EventBus tracing."""

    def __init__(self, event_bus: EventBus, errors: ErrorManager) -> None:
        self._bus = event_bus
        self._errors = errors
        self._tools: dict[str, RegisteredTool] = {}
        self._permission_gate: Callable[[ToolCallRequest], Awaitable[bool] | bool] | None = None

    def register(
        self,
        name: str,
        handler: Callable[[ToolCallRequest], Awaitable[Any] | Any],
        *,
        required_args: tuple[str, ...] = (),
        allowed_modes: tuple[str, ...] = ("agent", "plan"),
        requires_permission: bool = False,
        description: str = "",
    ) -> None:
        self._tools[name] = RegisteredTool(
            name=name,
            handler=handler,
            required_args=required_args,
            allowed_modes=allowed_modes,
            requires_permission=requires_permission,
            description=description,
        )

    def set_permission_gate(self, gate: Callable[[ToolCallRequest], Awaitable[bool] | bool] | None) -> None:
        self._permission_gate = gate

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": t.name,
                "required_args": list(t.required_args),
                "allowed_modes": list(t.allowed_modes),
                "requires_permission": t.requires_permission,
                "description": t.description,
            }
            for t in self._tools.values()
        ]

    async def execute(self, req: ToolCallRequest) -> ToolCallResult:
        started = time.monotonic()
        tool = self._tools.get(req.tool)
        if tool is None:
            err = self._errors.classify(ValueError(f"Unknown tool: {req.tool}"), provider=req.provider, tool=req.tool)
            return ToolCallResult(ok=False, tool=req.tool, call_id=req.call_id, error=err.to_dict())

        # Mode boundary check (e.g., ask mode denies mutating/local tools)
        mode_l = (req.mode or "agent").strip().lower()
        if tool.allowed_modes and mode_l not in tool.allowed_modes:
            err = self._errors.classify(
                PermissionError(f"当前模式（{mode_l}）不允许调用工具 {req.tool}。"),
                provider=req.provider,
                tool=req.tool,
            )
            return ToolCallResult(
                ok=False,
                tool=req.tool,
                call_id=req.call_id,
                error=err.to_dict(),
                permission_decision="denied_by_mode",
            )

        # Argument schema validation
        if not isinstance(req.arguments, dict):
            err = self._errors.classify(ValueError("Tool arguments must be a JSON object"), provider=req.provider, tool=req.tool)
            return ToolCallResult(ok=False, tool=req.tool, call_id=req.call_id, error=err.to_dict())
        missing = [arg for arg in tool.required_args if arg not in req.arguments or req.arguments[arg] in (None, "")]
        if missing:
            err = self._errors.classify(
                ValueError(f"参数校验失败：工具 {req.tool} 缺少必填参数 {', '.join(missing)}"),
                provider=req.provider,
                tool=req.tool,
            )
            return ToolCallResult(ok=False, tool=req.tool, call_id=req.call_id, error=err.to_dict())

        # Permission gate
        if tool.requires_permission and self._permission_gate is not None:
            gate_res = self._permission_gate(req)
            allowed = await gate_res if inspect.isawaitable(gate_res) else bool(gate_res)
            if not allowed:
                err = self._errors.classify(
                    PermissionError(f"用户或策略拒绝了工具 {req.tool} 的权限请求。"),
                    provider=req.provider,
                    tool=req.tool,
                )
                self._bus.publish(
                    req.conversation_id,
                    "step",
                    {"call_id": req.call_id, "tool": req.tool, "status": "denied", "ok": False},
                    task_id=req.task_id,
                    step_id=req.call_id,
                )
                return ToolCallResult(
                    ok=False,
                    tool=req.tool,
                    call_id=req.call_id,
                    error=err.to_dict(),
                    permission_decision="denied",
                )

        self._bus.publish(
            req.conversation_id,
            "step",
            {"call_id": req.call_id, "tool": req.tool, "status": "running"},
            task_id=req.task_id,
            step_id=req.call_id,
        )
        try:
            raw = tool.handler(req)
            out = await raw if inspect.isawaitable(raw) else raw
            dur = int(round((time.monotonic() - started) * 1000))
            self._bus.publish(
                req.conversation_id,
                "step",
                {"call_id": req.call_id, "tool": req.tool, "status": "done", "ok": True, "duration_ms": dur},
                task_id=req.task_id,
                step_id=req.call_id,
            )
            return ToolCallResult(ok=True, tool=req.tool, call_id=req.call_id, output=out, duration_ms=dur)
        except Exception as exc:
            dur = int(round((time.monotonic() - started) * 1000))
            err = self._errors.classify(exc, provider=req.provider, tool=req.tool)
            self._bus.publish(
                req.conversation_id,
                "step",
                {"call_id": req.call_id, "tool": req.tool, "status": "failed", "ok": False, "error": err.to_dict()},
                task_id=req.task_id,
                step_id=req.call_id,
            )
            return ToolCallResult(ok=False, tool=req.tool, call_id=req.call_id, error=err.to_dict(), duration_ms=dur)


# ─── R07: SessionManager ─────────────────────────────────────────────────────

@dataclass
class SessionState:
    conversation_id: str
    provider: str = "ollama"
    account_slot: str = "1"
    model: str = ""
    mode: str = "agent"
    project_root: str | None = None
    draft: str = ""
    attachments: list[str] = field(default_factory=list)
    temp_grants: set[str] = field(default_factory=set)
    generation: int = 1
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "conversation_id": self.conversation_id,
            "provider": self.provider,
            "account_slot": self.account_slot,
            "model": self.model,
            "mode": self.mode,
            "project_root": self.project_root,
            "draft_len": len(self.draft),
            "attachments": list(self.attachments),
            "temp_grants": sorted(self.temp_grants),
            "generation": self.generation,
            "updated_at": self.updated_at,
        }


class SessionManager:
    """R07: Strictly isolates per-conversation context, drafts, attachments, workspace, and temporary grants.

    Every account/model switch increments `generation` and revokes temporary grants so stale in-flight
    responses can never write back into a switched or different conversation.
    """

    def __init__(self) -> None:
        self._sessions: dict[str, SessionState] = {}

    def get(self, conversation_id: str) -> SessionState:
        st = self._sessions.get(conversation_id)
        if st is None:
            st = SessionState(conversation_id=conversation_id)
            self._sessions[conversation_id] = st
        return st

    def configure(
        self,
        conversation_id: str,
        *,
        provider: str | None = None,
        account_slot: str | None = None,
        model: str | None = None,
        mode: str | None = None,
        project_root: str | None = None,
        attachments: list[str] | None = None,
        draft: str | None = None,
    ) -> SessionState:
        st = self.get(conversation_id)
        account_changed = (
            (provider is not None and provider != st.provider)
            or (account_slot is not None and str(account_slot) != st.account_slot)
        )
        model_changed = model is not None and model != st.model
        if account_changed:
            st.temp_grants.clear()
            st.generation += 1
        elif model_changed:
            st.generation += 1
        if provider is not None:
            st.provider = provider
        if account_slot is not None:
            st.account_slot = str(account_slot or "1")
        if model is not None:
            st.model = model
        if mode is not None:
            st.mode = mode
        if project_root is not None:
            st.project_root = project_root
        if attachments is not None:
            st.attachments = list(attachments)
        if draft is not None:
            st.draft = draft
        st.updated_at = time.time()
        return st

    def grant_temporary(self, conversation_id: str, scope: str) -> None:
        st = self.get(conversation_id)
        st.temp_grants.add(scope)
        st.updated_at = time.time()

    def has_grant(self, conversation_id: str, scope: str) -> bool:
        st = self._sessions.get(conversation_id)
        return bool(st and scope in st.temp_grants)

    def revoke_grants(self, conversation_id: str, scope: str | None = None) -> None:
        st = self._sessions.get(conversation_id)
        if st is None:
            return
        if scope is None:
            st.temp_grants.clear()
        else:
            st.temp_grants.discard(scope)
        st.updated_at = time.time()

    def snapshot_generation(self, conversation_id: str) -> int:
        return self.get(conversation_id).generation

    def accepts_write(self, conversation_id: str, *, expected_generation: int, expected_provider: str | None = None, expected_slot: str | None = None) -> bool:
        st = self._sessions.get(conversation_id)
        if st is None:
            return False
        if st.generation != expected_generation:
            return False
        if expected_provider is not None and st.provider != expected_provider:
            return False
        if expected_slot is not None and st.account_slot != str(expected_slot):
            return False
        return True

    def close(self, conversation_id: str) -> None:
        st = self._sessions.pop(conversation_id, None)
        if st is not None:
            st.temp_grants.clear()

    def list_sessions(self) -> list[dict[str, Any]]:
        return [st.to_dict() for st in self._sessions.values()]


# ─── R08: TaskManager ────────────────────────────────────────────────────────

TaskState = Literal["pending", "running", "paused", "completed", "cancelled", "failed", "expired"]


@dataclass
class ManagedTask:
    task_id: str
    conversation_id: str
    provider: str = ""
    model: str = ""
    account_slot: str = "1"
    state: TaskState = "pending"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    expires_at: float = field(default_factory=lambda: time.time() + 1800.0)
    auto_resend_blocked: bool = False
    error: dict[str, Any] | None = None
    _resume_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    _asyncio_task: asyncio.Task | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self._resume_event.set()

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "conversation_id": self.conversation_id,
            "provider": self.provider,
            "model": self.model,
            "account_slot": self.account_slot,
            "state": self.state,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "expires_at": self.expires_at,
            "auto_resend_blocked": self.auto_resend_blocked,
            "error": self.error,
        }


class TaskManager:
    """R08: Manages task lifecycle (running, pause, resume, cancel without auto-resend, and expiration)."""

    def __init__(self, event_bus: EventBus, *, default_ttl_s: float = 1800.0) -> None:
        self._bus = event_bus
        self._default_ttl_s = default_ttl_s
        self._tasks: dict[str, ManagedTask] = {}
        self._active_by_cid: dict[str, str] = {}

    def create(
        self,
        conversation_id: str,
        *,
        task_id: str | None = None,
        provider: str = "",
        model: str = "",
        account_slot: str = "1",
        ttl_s: float | None = None,
        asyncio_task: asyncio.Task | None = None,
    ) -> ManagedTask:
        tid = task_id or uuid.uuid4().hex
        now = time.time()
        task = ManagedTask(
            task_id=tid,
            conversation_id=conversation_id,
            provider=provider,
            model=model,
            account_slot=str(account_slot or "1"),
            state="running",
            created_at=now,
            updated_at=now,
            expires_at=now + (ttl_s if ttl_s is not None else self._default_ttl_s),
            _asyncio_task=asyncio_task,
        )
        self._tasks[tid] = task
        self._active_by_cid[conversation_id] = tid
        self._bus.publish(conversation_id, "task_state", {"state": "running"}, task_id=tid)
        return task

    def get(self, task_id: str) -> ManagedTask | None:
        return self._tasks.get(task_id)

    def active_for(self, conversation_id: str) -> ManagedTask | None:
        tid = self._active_by_cid.get(conversation_id)
        if not tid:
            return None
        task = self._tasks.get(tid)
        if task is None or task.state not in {"pending", "running", "paused"}:
            self._active_by_cid.pop(conversation_id, None)
            return None
        return task

    def pause(self, task_id: str) -> ManagedTask | None:
        task = self._tasks.get(task_id)
        if task is None or task.state != "running":
            return None
        task.state = "paused"
        task.updated_at = time.time()
        task._resume_event.clear()
        self._bus.publish(task.conversation_id, "task_state", {"state": "paused"}, task_id=task_id)
        return task

    def resume(self, task_id: str) -> ManagedTask | None:
        task = self._tasks.get(task_id)
        if task is None or task.state != "paused":
            return None
        if time.time() > task.expires_at:
            self._expire_task(task)
            return None
        task.state = "running"
        task.updated_at = time.time()
        task._resume_event.set()
        self._bus.publish(task.conversation_id, "task_state", {"state": "running"}, task_id=task_id)
        return task

    async def checkpoint(self, task_id: str) -> None:
        """Cooperative pause/expiry checkpoint inside a running task."""
        task = self._tasks.get(task_id)
        if task is None:
            return
        if task.state == "cancelled":
            raise asyncio.CancelledError()
        if time.time() > task.expires_at:
            self._expire_task(task)
            raise asyncio.CancelledError("Task expired")
        if task.state == "paused":
            remaining = max(0.05, task.expires_at - time.time())
            try:
                await asyncio.wait_for(task._resume_event.wait(), timeout=remaining)
            except asyncio.TimeoutError as exc:
                self._expire_task(task)
                raise asyncio.CancelledError("Paused task expired") from exc
            if task.state in {"cancelled", "expired"}:
                raise asyncio.CancelledError()

    def cancel(self, task_id: str) -> ManagedTask | None:
        task = self._tasks.get(task_id)
        if task is None:
            return None
        if task.state in {"completed", "failed", "expired", "cancelled"}:
            return task
        task.state = "cancelled"
        task.auto_resend_blocked = True
        task.updated_at = time.time()
        task._resume_event.set()
        if self._active_by_cid.get(task.conversation_id) == task_id:
            self._active_by_cid.pop(task.conversation_id, None)
        cur_task = None
        try:
            cur_task = asyncio.current_task()
        except RuntimeError:
            cur_task = None
        if task._asyncio_task is not None and task._asyncio_task is not cur_task and not task._asyncio_task.done():
            task._asyncio_task.cancel()
        self._bus.publish(
            task.conversation_id,
            "task_state",
            {"state": "cancelled", "auto_resend_blocked": True},
            task_id=task_id,
        )
        return task

    def finish(
        self,
        task_id: str,
        *,
        state: Literal["completed", "failed", "cancelled"] = "completed",
        error: RuntimeErrorInfo | None = None,
    ) -> ManagedTask | None:
        task = self._tasks.get(task_id)
        if task is None:
            return None
        if task.state == "cancelled" and state == "completed":
            # Never overwrite an explicit cancellation with completed.
            state = "cancelled"
        task.state = state
        if state == "cancelled":
            task.auto_resend_blocked = True
        if error is not None:
            task.error = error.to_dict()
        task.updated_at = time.time()
        task._resume_event.set()
        if self._active_by_cid.get(task.conversation_id) == task_id:
            self._active_by_cid.pop(task.conversation_id, None)
        self._bus.publish(task.conversation_id, "task_state", {"state": state}, task_id=task_id)
        return task

    def _expire_task(self, task: ManagedTask) -> None:
        task.state = "expired"
        task.auto_resend_blocked = True
        task.updated_at = time.time()
        task._resume_event.set()
        if self._active_by_cid.get(task.conversation_id) == task.task_id:
            self._active_by_cid.pop(task.conversation_id, None)
        if task._asyncio_task is not None and not task._asyncio_task.done():
            task._asyncio_task.cancel()
        self._bus.publish(task.conversation_id, "task_state", {"state": "expired"}, task_id=task.task_id)

    def expire_stale(self, *, now: float | None = None) -> list[str]:
        ts = now if now is not None else time.time()
        expired_ids: list[str] = []
        for task in list(self._tasks.values()):
            if task.state in {"pending", "running", "paused"} and ts > task.expires_at:
                self._expire_task(task)
                expired_ids.append(task.task_id)
        return expired_ids

    def list_tasks(self, *, conversation_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        self.expire_stale()
        items = list(self._tasks.values())
        if conversation_id:
            items = [t for t in items if t.conversation_id == conversation_id]
        items.sort(key=lambda t: t.updated_at, reverse=True)
        return [t.to_dict() for t in items[: max(1, limit)]]
