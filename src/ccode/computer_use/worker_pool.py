"""Multi-Cursor Parallel Worker Pool, Per-Window Lock Table, Millisecond CursorLease,
and Unified Live Agent / Cluster Board snapshot builder."""
from __future__ import annotations

import asyncio
import contextlib
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Literal

if TYPE_CHECKING:
    from ccode.api_models import ChatRequest
    from ccode.key_pool import KeyPoolRouter

WorkerStatus = Literal[
    "queued",
    "running",
    "waiting_approval",
    "paused",
    "takeover",
    "completed",
    "failed",
    "stopped",
]

CURSOR_PALETTE = (
    "#3b82f6",  # Blue
    "#10b981",  # Emerald
    "#f59e0b",  # Amber
    "#a855f7",  # Purple
    "#ec4899",  # Pink
    "#06b6d4",  # Cyan
)


class WindowLockTable:
    """Per-window and per-conversation non-blocking locks so distinct windows run in parallel."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._active_cids: set[str] = set()
        self._active_hwnds: dict[int, str] = {}  # hwnd -> owner cid

    def acquire_cid(self, cid: str) -> bool:
        key = cid or "default"
        with self._guard:
            if key in self._active_cids:
                return False
            self._active_cids.add(key)
            return True

    def bind_hwnd(self, cid: str, hwnd: int) -> bool:
        if not hwnd:
            return True
        key = cid or "default"
        with self._guard:
            owner = self._active_hwnds.get(hwnd)
            if owner is not None and owner != key:
                return False
            # Release any previous hwnd held by this cid
            stale = [h for h, o in self._active_hwnds.items() if o == key and h != hwnd]
            for h in stale:
                self._active_hwnds.pop(h, None)
            self._active_hwnds[hwnd] = key
            return True

    def release(self, cid: str) -> None:
        key = cid or "default"
        with self._guard:
            self._active_cids.discard(key)
            stale = [h for h, o in self._active_hwnds.items() if o == key]
            for h in stale:
                self._active_hwnds.pop(h, None)

    def hwnd_owner(self, hwnd: int) -> str | None:
        with self._guard:
            return self._active_hwnds.get(hwnd)

    def active_count(self) -> int:
        with self._guard:
            return len(self._active_cids)


class CursorLease:
    """Ultra-short lock held ONLY while injecting a physical OS pointer event."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._holder: str = ""
        self._leases_granted: int = 0

    @contextlib.contextmanager
    def hold(self, worker_id: str, timeout_s: float = 5.0):
        acquired = self._lock.acquire(timeout=max(0.1, float(timeout_s)))
        if not acquired:
            raise TimeoutError("物理鼠标租约等待超时，请稍后重试。")
        self._holder = worker_id
        self._leases_granted += 1
        try:
            yield
        finally:
            self._holder = ""
            self._lock.release()

    def stats(self) -> dict[str, Any]:
        return {"holder": self._holder, "leases_granted": self._leases_granted}


_WINDOW_LOCKS = WindowLockTable()
_CURSOR_LEASE = CursorLease()


def get_window_locks() -> WindowLockTable:
    return _WINDOW_LOCKS


def get_cursor_lease() -> CursorLease:
    return _CURSOR_LEASE


@dataclass
class WorkerStepRecord:
    seq: int
    ts: float
    phase: str
    summary: str
    app: str = ""
    state: str = ""
    status: str = "ok"
    duration_ms: int = 0
    preview_url: str = ""
    cursor: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "ts": self.ts,
            "phase": self.phase,
            "summary": self.summary,
            "app": self.app,
            "state": self.state,
            "status": self.status,
            "duration_ms": self.duration_ms,
            "preview_url": self.preview_url,
            "cursor": dict(self.cursor) if self.cursor else None,
        }


@dataclass
class CursorWorker:
    worker_id: str
    conversation_id: str
    label: str
    color: str
    goal: str
    provider: str
    model: str
    target_app: str = ""
    target_hwnd: int = 0
    target_title: str = ""
    status: WorkerStatus = "queued"
    current_phase: str = "queued"
    current_summary: str = "等待启动…"
    steps: list[WorkerStepRecord] = field(default_factory=list)
    latest_preview_url: str = ""
    latest_cursor: dict[str, Any] | None = None
    reply: str = ""
    error: str = ""
    started_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    _task: asyncio.Task[Any] | None = field(default=None, repr=False)
    _step_seq: int = field(default=0, repr=False)
    _last_step_ts: float = field(default_factory=time.monotonic, repr=False)

    def record_progress(self, event: dict[str, Any]) -> None:
        now = time.time()
        mono = time.monotonic()
        elapsed_ms = max(0, int(round((mono - self._last_step_ts) * 1000)))
        self._last_step_ts = mono
        self._step_seq += 1
        phase = str(event.get("phase") or "step")
        summary = str(event.get("summary") or "").strip()
        app = str(event.get("app") or self.target_app)
        state = str(event.get("state") or "")
        preview_url = str(event.get("preview_url") or "")
        cursor = event.get("cursor") if isinstance(event.get("cursor"), dict) else None

        if app:
            self.target_app = app
        if event.get("window_title"):
            self.target_title = str(event["window_title"])
        if preview_url:
            self.latest_preview_url = preview_url
        if cursor:
            self.latest_cursor = dict(cursor)

        self.current_phase = phase
        if summary:
            self.current_summary = summary
        self.updated_at = now

        step_status = "ok"
        if phase == "approval" or event.get("pending_approvals"):
            self.status = "waiting_approval"
            step_status = "awaiting_approval"
        elif state == "paused_user_takeover":
            self.status = "takeover"
            step_status = "paused"
        elif state.startswith("paused") or state == "awaiting_user_auth":
            self.status = "paused"
            step_status = "paused"
        elif state == "emergency_stopped":
            self.status = "stopped"
            step_status = "blocked"
        elif phase == "end":
            ok = event.get("ok") is not False and event.get("status") not in {"failed", "cancelled"}
            if self.status in {"takeover", "paused"} and not ok:
                step_status = "paused"
            elif event.get("status") == "cancelled":
                self.status = "stopped"
                step_status = "blocked"
            elif ok:
                self.status = "completed"
            else:
                self.status = "failed"
                step_status = "failed"
        else:
            self.status = "running"

        self.steps.append(
            WorkerStepRecord(
                seq=self._step_seq,
                ts=now,
                phase=phase,
                summary=summary or phase,
                app=app,
                state=state,
                status=step_status,
                duration_ms=elapsed_ms,
                preview_url=preview_url,
                cursor=cursor,
            )
        )
        if len(self.steps) > 120:
            self.steps = self.steps[-120:]

    @property
    def task(self) -> asyncio.Task[Any] | None:
        return self._task

    def to_dict(self, ctrl: Any | None = None, *, include_steps: bool = True) -> dict[str, Any]:
        sess_dict: dict[str, Any] = {}
        pending_approvals: list[dict[str, Any]] = []
        controller_timeline: list[dict[str, Any]] = []
        preview_url = self.latest_preview_url
        cursor = dict(self.latest_cursor) if self.latest_cursor else None
        if ctrl is not None:
            sess = ctrl._session(self.conversation_id)
            sess_dict = sess.to_dict()
            pending_approvals = ctrl.approvals.pending_for(self.conversation_id)
            controller_timeline = [e.to_dict() for e in sess.timeline[-40:]]
            latest_prev = ctrl.screenshots.latest(self.conversation_id)
            if latest_prev is not None:
                preview_url = latest_prev.to_dict().get("url") or preview_url
            if isinstance(sess.last_cursor, dict):
                cursor = dict(sess.last_cursor)
            if sess.authorized_hwnd:
                self.target_hwnd = int(sess.authorized_hwnd)
            if sess.authorized_app:
                self.target_app = str(sess.authorized_app)
            if sess.authorized_title:
                self.target_title = str(sess.authorized_title)
            if pending_approvals and self.status == "running":
                self.status = "waiting_approval"

        duration_ms = int(round(((self.finished_at or time.time()) - self.started_at) * 1000))
        metrics = dict(sess_dict.get("metrics") or {})
        out: dict[str, Any] = {
            "id": self.worker_id,
            "worker_id": self.worker_id,
            "kind": "desktop_worker",
            "conversation_id": self.conversation_id,
            "label": self.label,
            "color": self.color,
            "goal": self.goal,
            "provider": self.provider,
            "model": self.model,
            "target_app": self.target_app,
            "target_hwnd": self.target_hwnd,
            "target_title": self.target_title,
            "status": self.status,
            "phase": self.current_phase,
            "summary": self.current_summary,
            "preview_url": preview_url,
            "cursor": cursor,
            "pending_approvals": pending_approvals,
            "metrics": metrics,
            "route": metrics.get("last_route") or {},
            "stages": metrics.get("stages") or {},
            "reply": self.reply,
            "error": self.error,
            "started_at": self.started_at,
            "updated_at": self.updated_at,
            "finished_at": self.finished_at,
            "duration_ms": max(0, duration_ms),
            "step_count": len(self.steps),
        }
        if include_steps:
            out["steps"] = [s.to_dict() for s in self.steps]
            out["timeline"] = controller_timeline[-40:]
        return out


class ComputerWorkerPool:
    """Manages parallel multi-cursor desktop workers and renders unified Agent Board snapshots."""

    def __init__(self, controller: Any) -> None:
        self.ctrl = controller
        self._lock = threading.Lock()
        self._workers: dict[str, CursorWorker] = {}
        self._seq = 0

    def _active_workers_locked(self) -> list[CursorWorker]:
        return [
            w for w in self._workers.values()
            if w.status in {"queued", "running", "waiting_approval", "paused", "takeover"}
        ]

    def spawn(
        self,
        *,
        goal: str,
        hwnd: int = 0,
        app: str = "",
        provider: str = "openai",
        model: str = "gpt-4o",
        api_key: str = "",
        base_url: str = "",
        ollama_url: str = "",
        computer_images: bool = False,
        label: str = "",
        node_id: str = "",
        parent_cid: str = "",
        planner_factory: Callable[[ChatRequest, str], Any] | None = None,
    ) -> CursorWorker:
        clean_goal = (goal or "").strip()
        if not clean_goal:
            raise ValueError("请填写该鼠标 Worker 的执行目标。")
        if self.ctrl.is_emergency_stopped():
            raise PermissionError("当前处于全局紧急停止状态，请先解除急停。")
        if parent_cid and self.ctrl.sandbox and (
                self.ctrl.sandbox.is_fail_closed or self.ctrl.sandbox.get_mode(parent_cid) != "computer_use"):
            raise PermissionError("请先在当前对话选择 Computer Use 模式。")

        from ccode.api_models import ChatRequest
        from ccode.key_pool import get_key_pool_router

        cfg = get_key_pool_router().get_config()
        max_parallel = max(1, int(cfg.max_parallel_workers or 3))

        remote_adapter = None
        worker_ctrl = self.ctrl
        clean_node = (node_id or "").strip()
        if clean_node:
            from .controller import ComputerUseController
            from .remote_adapter import get_remote_node_registry
            remote_adapter = get_remote_node_registry().adapter_for(clean_node)
            worker_ctrl = ComputerUseController(
                base_dir=self.ctrl.base_dir / "_remote" / clean_node,
                adapter=remote_adapter,
            )

        with self._lock:
            active = self._active_workers_locked()
            if len(active) >= max_parallel:
                raise ValueError(f"当前已达并行鼠标上限（{max_parallel} 路），请等待已有任务完成或调高并行数。")
            if hwnd and not clean_node:
                for w in active:
                    if w.target_hwnd == int(hwnd):
                        raise ValueError(f"窗口 #{hwnd} 正由「{w.label}」控制中，请勿重复绑定同一窗口。")
            self._seq += 1
            idx = self._seq
            worker_id = f"cursor-{idx}-{uuid.uuid4().hex[:6]}"
            cid = f"cuw-{worker_id}"
            color = CURSOR_PALETTE[(idx - 1) % len(CURSOR_PALETTE)]
            worker = CursorWorker(
                worker_id=worker_id,
                conversation_id=cid,
                label=(label or "").strip() or f"Cursor #{idx}",
                color=color,
                goal=clean_goal,
                provider=(provider or "openai").strip().lower(),
                model=(model or "gpt-4o").strip(),
                target_app=(app or "").strip(),
                target_hwnd=int(hwnd or 0),
                status="running",
                current_phase="starting",
                current_summary="正在初始化并行鼠标 Worker…",
            )
            self._workers[worker_id] = worker
            # Keep history bounded
            if len(self._workers) > 48:
                done_ids = [
                    k for k, v in sorted(self._workers.items(), key=lambda kv: kv[1].updated_at)
                    if v.status in {"completed", "failed", "stopped"}
                ]
                for old_id in done_ids[: len(self._workers) - 48]:
                    self._workers.pop(old_id, None)

        if hwnd:
            worker_ctrl.authorize_window(
                worker.conversation_id,
                hwnd=int(hwnd),
                purpose=f"{worker.label}: {clean_goal[:60]}",
                capture_initial_preview=True,
            )
        elif app:
            try:
                worker_ctrl.authorize_window(
                    worker.conversation_id,
                    app=app,
                    purpose=f"{worker.label}: {clean_goal[:60]}",
                    capture_initial_preview=True,
                )
            except Exception:
                # Allow DesktopRun to auto-launch the target app if it isn't open yet
                pass

        req = ChatRequest(
            conversation_id=worker.conversation_id,
            message=f"@computer {clean_goal}" if not clean_goal.startswith("@computer") else clean_goal,
            provider=worker.provider,
            model=worker.model,
            api_key=api_key,
            base_url=base_url,
            ollama_url=ollama_url,
            mode="agent",
            use_tools=True,
            sandbox_mode="computer_use",
            computer_images=bool(computer_images),
            stream=True,
        )

        async def _runner() -> None:
            from ccode.computer_use.agent_loop import DesktopRun, intent as desktop_intent

            def _report_cb(phase: str, summary: str = "") -> None:
                sess = worker_ctrl._session(worker.conversation_id)
                latest_prev = worker_ctrl.screenshots.latest(worker.conversation_id)
                pending = worker_ctrl.approvals.pending_for(worker.conversation_id)
                worker.record_progress({
                    "phase": phase,
                    "summary": summary,
                    "app": sess.authorized_app or worker.target_app,
                    "window_title": sess.authorized_title or worker.target_title,
                    "state": sess.state or "running",
                    "preview_url": (latest_prev.to_dict().get("url") if latest_prev else "") or "",
                    "cursor": dict(sess.last_cursor) if isinstance(sess.last_cursor, dict) else None,
                    "pending_approvals": pending,
                })

            kind = desktop_intent(req, has_authorized_window=bool(hwnd or app)) or "act"
            planner = planner_factory(req, worker.worker_id) if planner_factory else None
            run = DesktopRun(
                worker_ctrl,
                req,
                _report_cb,
                planner=planner,
                parallel_worker=True,
                parent_cid=parent_cid,
                worker_id=worker.worker_id,
            )
            try:
                reply = await run.run(kind)
                worker.reply = str(reply or "")
                worker.updated_at = time.time()
                worker.finished_at = worker.updated_at
                if worker.status not in {"stopped", "paused", "takeover"}:
                    worker.status = "completed" if run.status == "completed" else (
                        "stopped" if run.status == "cancelled" else "failed"
                    )
                if worker.status == "failed" and not worker.error:
                    worker.error = worker.reply
                worker.record_progress({
                    "phase": "end",
                    "ok": worker.status == "completed",
                    "status": "cancelled" if worker.status == "stopped" else ("completed" if worker.status == "completed" else "failed"),
                    "summary": worker.reply[:140] or ("任务已完成" if worker.status == "completed" else "任务未完成"),
                })
            except asyncio.CancelledError:
                worker.status = "stopped"
                worker.current_phase = "stopped"
                worker.current_summary = "已手动停止"
                worker.finished_at = time.time()
                worker.updated_at = worker.finished_at
                raise
            except Exception as exc:
                worker.status = "failed"
                worker.error = str(exc)
                worker.current_phase = "error"
                worker.current_summary = f"执行异常：{str(exc)[:120]}"
                worker.finished_at = time.time()
                worker.updated_at = worker.finished_at
            finally:
                if remote_adapter is not None:
                    remote_adapter.close()

        loop = asyncio.get_running_loop()
        worker._task = loop.create_task(_runner(), name=f"ccode-{worker.worker_id}")
        return worker

    def get(self, worker_id: str) -> CursorWorker | None:
        with self._lock:
            return self._workers.get(worker_id)

    def control(self, worker_id: str, action: str) -> dict[str, Any]:
        worker = self.get(worker_id)
        if worker is None:
            raise KeyError(f"未找到 Worker: {worker_id}")
        act = (action or "").strip().lower()
        if act == "pause":
            self.ctrl.pause(worker.conversation_id, reason="看板手动暂停")
            worker.status = "paused"
            worker.current_summary = "已暂停"
            worker.updated_at = time.time()
        elif act == "resume":
            self.ctrl.resume(worker.conversation_id)
            worker.status = "running"
            worker.current_summary = "已恢复执行"
            worker.updated_at = time.time()
        elif act == "takeover":
            self.ctrl.takeover(worker.conversation_id, reason="看板手动接管")
            worker.status = "takeover"
            worker.current_summary = "用户已接管 · 自动输入暂停"
            worker.updated_at = time.time()
        elif act == "stop":
            self.ctrl.stop(worker.conversation_id, reason="看板手动停止")
            if worker._task and not worker._task.done():
                worker._task.cancel()
            worker.status = "stopped"
            worker.current_phase = "stopped"
            worker.current_summary = "已停止"
            worker.finished_at = time.time()
            worker.updated_at = worker.finished_at
        else:
            raise ValueError(f"不支持的控制指令: {action}")
        return worker.to_dict(self.ctrl)

    def emergency_stop_all(self, reason: str = "看板触发全局紧急停止") -> dict[str, Any]:
        res = self.ctrl.emergency_stop(reason=reason)
        with self._lock:
            workers = list(self._workers.values())
        stopped_count = 0
        now = time.time()
        for w in workers:
            if w._task and not w._task.done():
                w._task.cancel()
                stopped_count += 1
            if w.status in {"queued", "running", "waiting_approval", "paused", "takeover"}:
                w.status = "stopped"
                w.current_phase = "emergency_stopped"
                w.current_summary = reason
                w.finished_at = now
                w.updated_at = now
        res["stopped_workers"] = stopped_count
        return res

    def _chat_sessions_as_cards(self, known_cids: set[str]) -> list[dict[str, Any]]:
        """Expose active or recent chat-triggered Computer Use sessions on the board too."""
        cards: list[dict[str, Any]] = []
        sessions = getattr(self.ctrl, "_sessions", {})
        for cid, sess in list(sessions.items()):
            if cid in known_cids:
                continue
            if not sess.task_active and not sess.timeline and not sess.authorized_hwnd:
                continue
            sess_d = sess.to_dict()
            pending = self.ctrl.approvals.pending_for(cid)
            timeline = [e.to_dict() for e in sess.timeline[-40:]]
            latest_prev_rec = self.ctrl.screenshots.latest(cid)
            latest_prev = latest_prev_rec.to_dict() if latest_prev_rec else {}
            raw_state = str(sess_d.get("state") or "idle")
            if self.ctrl.is_emergency_stopped():
                status = "stopped"
            elif pending:
                status = "waiting_approval"
            elif raw_state == "paused_user_takeover":
                status = "takeover"
            elif raw_state.startswith("paused") or raw_state == "awaiting_user_auth":
                status = "paused"
            elif sess_d.get("task_active"):
                status = "running"
            elif timeline and timeline[-1].get("status") == "failed":
                status = "failed"
            else:
                status = "completed"
            steps = [
                {
                    "seq": i,
                    "ts": float(item.get("ts") or sess.updated_at),
                    "phase": str(item.get("action") or "step"),
                    "summary": f"{item.get('action', '')} · {item.get('target') or item.get('app') or ''}".strip(" ·"),
                    "app": str(item.get("app") or sess.authorized_app),
                    "state": raw_state,
                    "status": str(item.get("status") or "ok"),
                    "duration_ms": int(item.get("duration_ms") or 0),
                    "detail": str(item.get("failure_reason") or item.get("verification_detail") or ""),
                }
                for i, item in enumerate(timeline[-40:], 1)
            ]
            metrics = dict(sess_d.get("metrics") or {})
            cards.append({
                "id": f"chat-{cid}",
                "worker_id": "",
                "kind": "chat_desktop",
                "conversation_id": cid,
                "label": f"对话桌面 · {sess.authorized_app or 'Computer Use'}",
                "color": "#6366f1",
                "goal": (sess.checkpoint.goal if sess.checkpoint else "") or f"对话 {cid[:8]} 桌面操控",
                "provider": "",
                "model": "",
                "target_app": str(sess_d.get("authorized_app") or ""),
                "target_hwnd": int(sess_d.get("authorized_hwnd") or 0),
                "target_title": str(sess_d.get("authorized_title") or ""),
                "status": status,
                "phase": raw_state,
                "summary": (steps[-1]["summary"] if steps else "已授权桌面窗口"),
                "preview_url": str(latest_prev.get("url") or ""),
                "cursor": dict(sess.last_cursor) if isinstance(sess.last_cursor, dict) else None,
                "pending_approvals": pending,
                "metrics": metrics,
                "route": metrics.get("last_route") or {},
                "stages": metrics.get("stages") or {},
                "reply": "",
                "error": str(timeline[-1].get("failure_reason") or "") if timeline and timeline[-1].get("status") == "failed" else "",
                "started_at": float(timeline[0]["ts"]) if timeline else sess.updated_at,
                "updated_at": sess.updated_at,
                "finished_at": None if sess.task_active else sess.updated_at,
                "duration_ms": int(sum(int(it.get("duration_ms") or 0) for it in timeline)),
                "step_count": len(steps),
                "steps": steps,
                "timeline": timeline[-40:],
            })
        return cards

    def board_snapshot(
        self,
        *,
        subagent_manager: Any | None = None,
        key_pool_router: KeyPoolRouter | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            worker_list = sorted(self._workers.values(), key=lambda w: w.updated_at, reverse=True)
        known_cids = {w.conversation_id for w in worker_list}
        desktop_cards = [w.to_dict(self.ctrl) for w in worker_list]
        desktop_cards.extend(self._chat_sessions_as_cards(known_cids))
        desktop_cards.sort(key=lambda c: float(c.get("updated_at") or 0), reverse=True)

        subagent_cards: list[dict[str, Any]] = []
        if subagent_manager is not None:
            try:
                raw_subs = subagent_manager.list_for(None)
            except Exception:
                raw_subs = []
            for s in raw_subs:
                sid = str(s.get("subagent_id") or "")
                raw_tl = list(s.get("timeline") or [])
                steps = [
                    {
                        "seq": i,
                        "ts": float(ev.get("ts") or s.get("created_at") or 0),
                        "phase": str(ev.get("event") or ev.get("kind") or "step"),
                        "summary": str(ev.get("detail") or ev.get("summary") or ev.get("event") or ""),
                        "status": "failed" if "fail" in str(ev.get("event") or "") else "ok",
                        "duration_ms": 0,
                    }
                    for i, ev in enumerate(raw_tl[-48:], 1)
                ]
                subagent_cards.append({
                    "id": f"sa-{sid}",
                    "subagent_id": sid,
                    "kind": "subagent",
                    "conversation_id": str(s.get("parent_conversation_id") or ""),
                    "label": str(s.get("role") or s.get("subagent_type") or "Subagent"),
                    "color": "#0ea5e9",
                    "goal": str(s.get("prompt") or ""),
                    "provider": "",
                    "model": str(s.get("model") or ""),
                    "target_app": str(s.get("subagent_type") or ""),
                    "target_hwnd": 0,
                    "target_title": str(s.get("task") or ""),
                    "status": str(s.get("status") or "running"),
                    "phase": str(s.get("status") or "running"),
                    "summary": str(s.get("summary") or (steps[-1]["summary"] if steps else "执行中…")),
                    "preview_url": "",
                    "cursor": None,
                    "pending_approvals": [],
                    "metrics": dict(s.get("usage") or {}),
                    "route": {},
                    "stages": {},
                    "reply": str(s.get("output") or ""),
                    "error": str(s.get("error") or ""),
                    "files": list(s.get("files") or []),
                    "conflicts": list(s.get("conflicts") or []),
                    "evidence": list(s.get("evidence") or []),
                    "started_at": float(s.get("created_at") or 0),
                    "updated_at": float(s.get("created_at") or 0) + (float(s.get("duration_ms") or 0) / 1000.0),
                    "finished_at": None if s.get("status") in {"queued", "running", "paused"} else (
                        float(s.get("created_at") or 0) + (float(s.get("duration_ms") or 0) / 1000.0)
                    ),
                    "duration_ms": int(s.get("duration_ms") or 0),
                    "step_count": max(len(steps), int(s.get("step_count") or 0)),
                    "steps": steps,
                    "timeline": raw_tl[-48:],
                })

        from ccode.key_pool import get_key_pool_router

        router = key_pool_router or get_key_pool_router()
        kp = router.status()
        active_states = {"queued", "running", "waiting_approval", "paused", "takeover"}
        active_cursors = [
            {
                "worker_id": c["id"],
                "label": c["label"],
                "color": c["color"],
                "app": c["target_app"],
                "hwnd": c["target_hwnd"],
                "cursor": c["cursor"],
                "status": c["status"],
            }
            for c in desktop_cards
            if c["status"] in active_states and isinstance(c.get("cursor"), dict)
        ]

        from .remote_adapter import get_remote_node_registry
        remote_nodes = get_remote_node_registry().list_nodes()

        return {
            "ts": time.time(),
            "emergency_stopped": bool(self.ctrl.is_emergency_stopped()),
            "cursor_lease": _CURSOR_LEASE.stats(),
            "workers": desktop_cards,
            "subagents": subagent_cards,
            "cursors": active_cursors,
            "key_pool": kp,
            "remote_nodes": remote_nodes,
            "summary": {
                "active_workers": sum(1 for c in desktop_cards if c["status"] in active_states),
                "total_workers": len(desktop_cards),
                "active_subagents": sum(1 for c in subagent_cards if c["status"] in {"queued", "running", "paused"}),
                "total_subagents": len(subagent_cards),
                "pending_approvals": sum(len(c.get("pending_approvals") or []) for c in desktop_cards),
                "healthy_keys": int(kp["summary"]["healthy"]),
                "cooling_keys": int(kp["summary"]["cooling"]),
                "total_keys": int(kp["summary"]["total"]),
                "failovers": int(kp["summary"]["failovers"]),
            },
        }
