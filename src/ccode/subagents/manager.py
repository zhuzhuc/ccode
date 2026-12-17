"""SubagentManager: bounded parallel subagents with isolated context, permissions, and optional Git worktrees."""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

MAX_CONCURRENT_SUBAGENTS = 3

SUBAGENT_SPECS: dict[str, dict[str, Any]] = {
    "research": {
        "label_zh": "调研代理",
        "label_en": "Research",
        "read_only": True,
        "mode": "plan",
        "system_prefix": (
            "You are a focused read-only Research Subagent of ccode. "
            "Explore files, symbols, logs, or structure thoroughly, never mutate files, "
            "and return a concise, factual summary with exact file paths and line numbers."
        ),
    },
    "browser": {
        "label_zh": "浏览器代理",
        "label_en": "Browser",
        "read_only": False,
        "mode": "agent",
        "system_prefix": (
            "You are ccode's dedicated Built-in Browser Subagent. "
            "Operate the persistent built-in Chromium browser to inspect or act on web pages, "
            "pause for human login/CAPTCHA whenever required, and return a concise verified summary."
        ),
    },
    "coder": {
        "label_zh": "编码代理",
        "label_en": "Coder",
        "read_only": False,
        "mode": "agent",
        "system_prefix": (
            "You are a focused Coder Subagent of ccode. "
            "Implement the requested scoped changes cleanly, verify with tests or checks, "
            "and report exact changed files and verification results."
        ),
    },
    "reviewer": {
        "label_zh": "审查代理",
        "label_en": "Reviewer",
        "read_only": True,
        "mode": "plan",
        "system_prefix": (
            "You are a read-only Reviewer Subagent of ccode. "
            "Audit code changes, edge cases, regressions, and security boundaries without editing files; "
            "return concrete findings ordered by severity with file/line references."
        ),
    },
}


@dataclass
class SubagentRecord:
    subagent_id: str
    parent_conversation_id: str
    subagent_type: str
    role: str
    prompt: str
    workspace_mode: str = "inherit"
    workspace_root: str | None = None
    sandbox_mode: str = "workspace"
    status: str = "queued"  # queued | running | completed | failed | cancelled
    created_at: float = field(default_factory=time.time)
    started_at: float = 0.0
    finished_at: float = 0.0
    summary: str = ""
    output: str = ""
    error: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    _task: asyncio.Task[Any] | None = field(default=None, repr=False)
    _done_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)

    @property
    def duration_ms(self) -> int:
        if not self.started_at:
            return 0
        end = self.finished_at or time.time()
        return max(1, int((end - self.started_at) * 1000))

    def to_dict(self, *, include_output: bool = True) -> dict[str, Any]:
        spec = SUBAGENT_SPECS.get(self.subagent_type, {})
        d: dict[str, Any] = {
            "subagent_id": self.subagent_id,
            "parent_conversation_id": self.parent_conversation_id,
            "subagent_type": self.subagent_type,
            "role": self.role or spec.get("label_zh", self.subagent_type),
            "prompt": self.prompt[:400],
            "workspace_mode": self.workspace_mode,
            "workspace_root": self.workspace_root,
            "sandbox_mode": self.sandbox_mode,
            "status": self.status,
            "created_at": self.created_at,
            "duration_ms": self.duration_ms,
            "summary": self.summary,
            "error": self.error,
            "step_count": len(self.steps),
            "steps": self.steps[-12:],
        }
        if include_output:
            d["output"] = self.output[:12000]
        return d


class SubagentManager:
    """Manages isolated child agents spawned by the main agent or UI."""

    def __init__(
        self,
        *,
        sandbox: Any = None,
        workspaces: Any = None,
        browser: Any = None,
        progress_cb: Callable[[str, dict[str, Any]], None] | None = None,
        runner_cb: Callable[..., Any] | None = None,
    ) -> None:
        self.sandbox = sandbox
        self.workspaces = workspaces
        self.browser = browser
        self._progress_cb = progress_cb
        self._runner_cb = runner_cb
        self._records: dict[str, SubagentRecord] = {}
        self._browser_lock = asyncio.Lock()

    def set_hooks(
        self,
        *,
        progress_cb: Callable[[str, dict[str, Any]], None] | None = None,
        runner_cb: Callable[..., Any] | None = None,
        browser: Any = None,
    ) -> None:
        if progress_cb is not None:
            self._progress_cb = progress_cb
        if runner_cb is not None:
            self._runner_cb = runner_cb
        if browser is not None:
            self.browser = browser

    def _emit_parent_progress(self, rec: SubagentRecord, *, detail: str = "") -> None:
        if self._progress_cb is None:
            return
        ok = rec.status == "completed"
        event: dict[str, Any] = {
            "type": "subagent",
            "tool": "invoke_subagent",
            "call_id": f"sub-{rec.subagent_id}",
            "subagent_id": rec.subagent_id,
            "subagent_type": rec.subagent_type,
            "role": rec.role,
            "status": rec.status if rec.status in {"running", "completed", "failed", "cancelled"} else "running",
            "ok": ok,
            "summary": detail or rec.summary or rec.prompt[:90],
            "output": rec.output[:4000] if rec.output else rec.error,
            "duration_ms": rec.duration_ms if rec.finished_at else None,
        }
        try:
            self._progress_cb(rec.parent_conversation_id, event)
        except Exception:
            pass

    def _assert_permitted(self, parent_cid: str, subagent_type: str, parent_sandbox_mode: str) -> None:
        if subagent_type not in SUBAGENT_SPECS:
            raise ValueError(f"不支持的子代理类型：{subagent_type}（可选：{', '.join(SUBAGENT_SPECS)}）")
        if self.sandbox is not None and getattr(self.sandbox, "is_fail_closed", False):
            raise PermissionError("沙箱隔离未就绪（失败封闭），禁止启动子代理。")
        mode = parent_sandbox_mode or "workspace"
        spec = SUBAGENT_SPECS[subagent_type]
        if mode == "chat_only":
            raise PermissionError("纯对话模式下禁止启动子代理，请切换至工作区或只读模式。")
        if mode == "read_only" and not spec["read_only"]:
            raise PermissionError(f"只读沙箱模式不允许启动写入/控制类子代理（{subagent_type}），仅允许 research / reviewer。")
        if mode == "isolated" and subagent_type == "browser":
            raise PermissionError("隔离环境模式默认禁用联网浏览器子代理。")

        active_count = sum(
            1 for r in self._records.values()
            if r.parent_conversation_id == parent_cid and r.status in {"queued", "running"}
        )
        if active_count >= MAX_CONCURRENT_SUBAGENTS:
            raise RuntimeError(f"当前对话已有 {active_count} 个运行中子代理（上限 {MAX_CONCURRENT_SUBAGENTS}），请等待完成或终止后再创建。")

    async def spawn(
        self,
        *,
        parent_conversation_id: str,
        subagent_type: str,
        prompt: str,
        role: str = "",
        workspace: str = "inherit",
        parent_request: Any = None,
        parent_sandbox_mode: str = "workspace",
        parent_folder_path: str | None = None,
        wait: bool = False,
        timeout: float = 180.0,
    ) -> SubagentRecord:
        stype = (subagent_type or "research").strip().lower()
        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            raise ValueError("子代理任务描述 prompt 不能为空。")
        self._assert_permitted(parent_conversation_id, stype, parent_sandbox_mode)

        spec = SUBAGENT_SPECS[stype]
        sid = f"sa-{uuid.uuid4().hex[:10]}"
        ws_mode = workspace if workspace in {"inherit", "worktree"} else "inherit"
        ws_root = parent_folder_path

        # Optional Git Worktree isolation for parallel coder subagents
        if ws_mode == "worktree" and stype == "coder" and parent_folder_path and self.workspaces is not None:
            try:
                iso = await asyncio.to_thread(self.workspaces.create, sid, parent_folder_path)
                if isinstance(iso, dict) and iso.get("root"):
                    ws_root = str(iso["root"])
            except Exception:
                # Fall back to inherit only if repo is not a clean git repo; record clearly.
                ws_mode = "inherit"

        rec = SubagentRecord(
            subagent_id=sid,
            parent_conversation_id=parent_conversation_id,
            subagent_type=stype,
            role=(role or spec["label_zh"]).strip()[:48],
            prompt=clean_prompt,
            workspace_mode=ws_mode,
            workspace_root=ws_root,
            sandbox_mode="read_only" if spec["read_only"] else parent_sandbox_mode,
            status="running",
            started_at=time.time(),
            summary=clean_prompt[:96],
        )
        self._records[sid] = rec
        # Prune oldest completed records beyond 60
        if len(self._records) > 60:
            done_ids = [
                k for k, v in self._records.items()
                if v.status in {"completed", "failed", "cancelled"}
            ]
            for old_id in done_ids[:-40]:
                self._records.pop(old_id, None)

        self._emit_parent_progress(rec, detail=f"{rec.role} · {clean_prompt[:64]}")
        rec._task = asyncio.create_task(self._execute(rec, parent_request))

        if wait:
            await self.wait_for(sid, timeout=timeout)
        return rec

    async def _execute(self, rec: SubagentRecord, parent_request: Any) -> None:
        spec = SUBAGENT_SPECS[rec.subagent_type]
        try:
            if rec.subagent_type == "browser":
                if self.browser is None:
                    raise RuntimeError("内建浏览器服务尚未初始化。")
                from ccode.api_models import ChatRequest
                from ccode.browser.agent import BrowserAgentRun

                req_obj = (
                    parent_request.model_copy(update={
                        "conversation_id": rec.subagent_id,
                        "message": rec.prompt,
                        "mode": "agent",
                        "use_tools": True,
                        "browser_open": True,
                    })
                    if parent_request is not None
                    else ChatRequest(conversation_id=rec.subagent_id, message=rec.prompt, sandbox_mode=rec.sandbox_mode)
                )

                def _report(phase: str, label: str, **kw: Any) -> None:
                    rec.steps.append({"phase": phase, "summary": label, "ts": time.time()})
                    rec.summary = label
                    self._emit_parent_progress(rec, detail=label)

                async with self._browser_lock:
                    run = BrowserAgentRun(self.browser, req_obj, _report)
                    reply = await run.run()
                rec.output = reply
                rec.summary = reply.splitlines()[0][:120] if reply else "浏览器子代理已完成"
                rec.status = "completed" if run.status == "completed" else ("cancelled" if run.status == "cancelled" else "failed")
            else:
                if self._runner_cb is None:
                    raise RuntimeError("子代理执行引擎未配置。")
                combined_prompt = f"{spec['system_prefix']}\n\nTask:\n{rec.prompt}"
                if rec.messages:
                    combined_prompt += "\n\nAdditional follow-up guidance:\n" + "\n".join(rec.messages)
                result = await self._runner_cb(rec, combined_prompt, parent_request)
                if isinstance(result, dict):
                    reply = str(result.get("response") or result.get("output") or "").strip()
                    for st in (result.get("steps") or [])[-10:]:
                        if isinstance(st, dict):
                            rec.steps.append({"tool": st.get("tool", ""), "summary": str(st.get("summary") or "")[:120]})
                    rec.output = reply or "(子代理未返回文本内容)"
                    rec.summary = rec.output.splitlines()[0][:120]
                    rec.status = "completed" if result.get("status", "completed") != "failed" else "failed"
                else:
                    rec.output = str(result or "")
                    rec.summary = rec.output.splitlines()[0][:120] if rec.output else "已完成"
                    rec.status = "completed"
        except asyncio.CancelledError:
            rec.status = "cancelled"
            rec.error = "子代理已被终止"
            rec.summary = "已终止"
        except Exception as exc:
            rec.status = "failed"
            rec.error = str(exc)
            rec.summary = f"执行失败：{exc}"[:120]
        finally:
            rec.finished_at = time.time()
            rec._done_event.set()
            self._emit_parent_progress(rec)

    async def wait_for(self, subagent_id: str, *, timeout: float = 180.0) -> SubagentRecord:
        rec = self._records.get(subagent_id)
        if rec is None:
            raise KeyError(f"未找到子代理：{subagent_id}")
        if not rec._done_event.is_set():
            try:
                await asyncio.wait_for(rec._done_event.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                pass
        return rec

    def get(self, subagent_id: str) -> SubagentRecord | None:
        return self._records.get(subagent_id)

    def list_for(self, parent_conversation_id: str | None = None) -> list[dict[str, Any]]:
        items = [
            r.to_dict(include_output=False)
            for r in self._records.values()
            if not parent_conversation_id or r.parent_conversation_id == parent_conversation_id
        ]
        items.sort(key=lambda x: x["created_at"], reverse=True)
        return items

    async def send_message(self, subagent_id: str, message: str, *, parent_request: Any = None, wait: bool = True) -> SubagentRecord:
        rec = self._records.get(subagent_id)
        if rec is None:
            raise KeyError(f"未找到子代理：{subagent_id}")
        text = (message or "").strip()
        if not text:
            raise ValueError("消息内容不能为空。")
        rec.messages.append(text)
        if rec.status in {"completed", "failed", "cancelled"}:
            # Relaunch this subagent in-place with accumulated context (preserving ID & role)
            rec.status = "running"
            rec.error = ""
            rec.started_at = time.time()
            rec.finished_at = 0.0
            rec._done_event = asyncio.Event()
            self._emit_parent_progress(rec, detail=f"继续任务 · {text[:64]}")
            rec._task = asyncio.create_task(self._execute(rec, parent_request))
        if wait:
            await self.wait_for(subagent_id)
        return rec

    async def kill(self, subagent_id: str) -> bool:
        rec = self._records.get(subagent_id)
        if rec is None:
            return False
        if rec._task is not None and not rec._task.done():
            rec._task.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(rec._task), timeout=2.0)
            except BaseException:
                pass
        if rec.status in {"queued", "running"}:
            rec.status = "cancelled"
            rec.finished_at = time.time()
            rec._done_event.set()
            self._emit_parent_progress(rec, detail="已手动终止")
        return True

    async def cancel_for_conversation(self, parent_conversation_id: str) -> int:
        targets = [
            r.subagent_id for r in self._records.values()
            if r.parent_conversation_id == parent_conversation_id and r.status in {"queued", "running"}
        ]
        for sid in targets:
            await self.kill(sid)
        return len(targets)

    async def shutdown_all(self) -> None:
        for sid in list(self._records.keys()):
            await self.kill(sid)
