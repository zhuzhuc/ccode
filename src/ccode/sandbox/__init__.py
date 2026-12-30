"""ccode Sandbox Isolation & Permission System (v0.1.2 / Roadmap Stage 2: S01-S12)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ccode.sandbox.audit import (
    BackupRecord,
    FileBackupManager,
    SandboxAuditStore,
    redact_sensitive,
    redact_structure,
)
from ccode.sandbox.isolation import (
    IsolatedRunResult,
    ResourceLimits,
    SandboxInitError,
    SandboxedProcessRunner,
    TaskWorkspace,
    TaskWorkspaceManager,
    build_macos_seatbelt_profile,
    evaluate_platform_isolation,
    inspect_credential_isolation,
)
from ccode.sandbox.policy import (
    SANDBOX_MODE_POLICIES,
    ModePolicy,
    NetworkDecision,
    NetworkGrant,
    NetworkPolicyManager,
    PathAccessDecision,
    PathBoundaryGuard,
    SandboxMode,
    normalize_sandbox_mode,
)


class SandboxManager:
    """Unified Sandbox & Permission Facade implementing S01-S12 with fail-closed semantics."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = Path(base_dir)
        self.audit = SandboxAuditStore(self.base_dir / "_sandbox_audit.sqlite3")
        self.backups = FileBackupManager(
            self.base_dir / "_sandbox_backups",
            self.base_dir / "_sandbox_audit.sqlite3",
            self.audit,
        )
        self.workspaces = TaskWorkspaceManager(self.base_dir / "_task_workspaces")
        self.path_guard = PathBoundaryGuard()
        self.network = NetworkPolicyManager()
        self.runner = SandboxedProcessRunner()

        self._modes: dict[str, SandboxMode] = {}
        self._authorized_dirs: dict[str, list[Path]] = {}
        self._initialized: bool = False
        self._fail_closed: bool = False
        self._init_error: str | None = None

    def initialize(self, *, fail_probe: bool = False) -> dict[str, Any]:
        """S12: Initialize sandbox subsystems; fail closed on any error (never silently downgrade)."""
        try:
            if fail_probe:
                raise SandboxInitError("沙箱初始化自检失败（fail_probe 触发）")
            self.audit.initialize()
            self.backups.initialize()
            self.workspaces.initialize()
            self._initialized = True
            self._fail_closed = False
            self._init_error = None
            return self.runtime_status()
        except Exception as exc:
            self._initialized = False
            self._fail_closed = True
            self._init_error = redact_sensitive(str(exc) or type(exc).__name__)
            try:
                self.audit.record(
                    conversation_id="",
                    event_type="init_error",
                    category="sandbox",
                    action="initialize",
                    decision="fail_closed",
                    reason=self._init_error,
                )
            except Exception:
                pass
            return self.runtime_status()

    def ensure_ready(self) -> None:
        if not self._initialized and not self._fail_closed:
            self.initialize()

    @property
    def is_fail_closed(self) -> bool:
        return self._fail_closed

    def assert_restricted_allowed(self, *, conversation_id: str = "", action: str = "restricted_op") -> None:
        """S12: Block any restricted operation when sandbox initialization failed; keep chat_only safe."""
        self.ensure_ready()
        if self._fail_closed:
            reason = f"沙箱隔离初始化失败，已禁止受限操作（仅保留纯聊天）：{self._init_error or '未知错误'}"
            try:
                self.audit.record(
                    conversation_id=conversation_id,
                    event_type="denial",
                    category="sandbox",
                    action=action,
                    decision="denied_fail_closed",
                    reason=reason,
                )
            except Exception:
                pass
            raise PermissionError(reason)

    # ─── Mode & Scope Management ─────────────────────────────────────────────

    def set_mode(self, conversation_id: str, mode: str) -> ModePolicy:
        self.ensure_ready()
        norm = normalize_sandbox_mode(mode)
        if self._fail_closed and norm != "chat_only":
            self.assert_restricted_allowed(conversation_id=conversation_id, action=f"set_mode:{norm}")
        self._modes[conversation_id] = norm
        self.audit.record(
            conversation_id=conversation_id,
            event_type="operation",
            category="mode",
            action="set_mode",
            decision="allowed",
            mode=norm,
            reason=f"切换沙箱模式为 {SANDBOX_MODE_POLICIES[norm].label_zh}",
        )
        return SANDBOX_MODE_POLICIES[norm]

    def get_mode(self, conversation_id: str, *, fallback_chat_mode: str = "agent") -> SandboxMode:
        if self._fail_closed:
            return "chat_only"
        if conversation_id in self._modes:
            return self._modes[conversation_id]
        return normalize_sandbox_mode(None, fallback_chat_mode=fallback_chat_mode)

    def authorize_directory(self, conversation_id: str, directory: str | Path) -> list[str]:
        self.assert_restricted_allowed(conversation_id=conversation_id, action="authorize_directory")
        resolved = Path(directory).expanduser().resolve(strict=False)
        roots = self._authorized_dirs.setdefault(conversation_id, [])
        if resolved not in roots:
            roots.append(resolved)
        self.audit.record(
            conversation_id=conversation_id,
            event_type="approval",
            category="filesystem",
            action="authorize_directory",
            decision="allowed",
            target=str(resolved),
            mode=self.get_mode(conversation_id),
        )
        return [str(p) for p in roots]

    def authorized_roots(self, conversation_id: str, *, task_id: str | None = None, extra_root: str | Path | None = None) -> list[Path]:
        mode = self.get_mode(conversation_id)
        policy = SANDBOX_MODE_POLICIES[mode]
        if policy.temp_workspace_only:
            if task_id:
                ws = self.workspaces.get(task_id)
                if ws is not None:
                    return [ws.path]
            active = [Path(w["path"]) for w in self.workspaces.list_active(conversation_id)]
            return active
        roots = list(self._authorized_dirs.get(conversation_id, ()))
        if extra_root:
            extra_p = Path(extra_root).expanduser().resolve(strict=False)
            if extra_p not in roots:
                roots.insert(0, extra_p)
        return roots

    # ─── S02: File Boundary Check ────────────────────────────────────────────

    def check_file_access(
        self,
        conversation_id: str,
        raw_path: str | Path,
        *,
        write: bool = False,
        task_id: str = "",
        extra_root: str | Path | None = None,
    ) -> PathAccessDecision:
        self.ensure_ready()
        if self._fail_closed:
            reason = f"沙箱隔离未就绪，已禁用文件访问（仅保留纯聊天）：{self._init_error}"
            return PathAccessDecision(False, reason)
        mode = self.get_mode(conversation_id)
        roots = self.authorized_roots(conversation_id, task_id=task_id or None, extra_root=extra_root)
        decision = self.path_guard.check(raw_path, authorized_roots=roots, mode=mode, write=write)
        self.audit.record(
            conversation_id=conversation_id,
            task_id=task_id,
            event_type="operation" if decision.allowed else "denial",
            category="filesystem",
            action="file_write" if write else "file_read",
            decision="allowed" if decision.allowed else "denied",
            target=str(raw_path),
            mode=mode,
            reason=decision.reason,
            details={"symlink_blocked": decision.symlink_blocked, "matched_root": decision.matched_root},
        )
        return decision

    # ─── S03: Network Permission Check & Grants ──────────────────────────────

    def grant_network(
        self,
        conversation_id: str,
        target: str,
        *,
        purpose: str,
        ttl_s: float | None = 3600.0,
    ) -> NetworkGrant:
        self.assert_restricted_allowed(conversation_id=conversation_id, action="grant_network")
        grant = self.network.grant(conversation_id, target, purpose=purpose, ttl_s=ttl_s)
        self.resolve_network_approval_wait(conversation_id, target=grant.host, allowed=True)
        self.audit.record(
            conversation_id=conversation_id,
            event_type="approval",
            category="network",
            action="grant_network",
            decision="allowed",
            target=grant.host,
            mode=self.get_mode(conversation_id),
            reason=grant.purpose,
            details={"expires_at": grant.expires_at},
        )
        return grant

    def begin_network_approval_wait(self, conversation_id: str, target: str, *, purpose: str = "") -> str:
        """Track a sandbox network approval wait in the active StreamManager so timing excludes user wait."""
        from ccode.runtime.events import begin_active_approval
        host = self.network.extract_host(target)[0] or target
        tok = f"sandbox:{conversation_id}:{host}"
        pending = getattr(self, "_pending_network_waits", None)
        if pending is None:
            pending = {}
            self._pending_network_waits = pending
        pending[(conversation_id, host)] = tok
        return begin_active_approval(conversation_id, kind="sandbox", token=tok, label=purpose or host)

    def resolve_network_approval_wait(self, conversation_id: str, *, target: str = "", allowed: bool = False) -> int:
        """Close any active sandbox network approval wait interval for this conversation/target."""
        from ccode.runtime.events import end_active_approval
        pending = getattr(self, "_pending_network_waits", None)
        if not pending:
            return 0
        host = self.network.extract_host(target)[0] if target else ""
        total = 0
        for key in list(pending.keys()):
            cid_k, host_k = key
            if cid_k != conversation_id:
                continue
            if host and host_k != host:
                continue
            tok = pending.pop(key)
            total += end_active_approval(conversation_id, token=tok, kind="sandbox")
        return total

    def check_network_access(
        self,
        conversation_id: str,
        target: str,
        *,
        purpose: str = "",
        task_id: str = "",
        is_model_endpoint: bool = False,
    ) -> NetworkDecision:
        self.ensure_ready()
        mode = self.get_mode(conversation_id)
        if self._fail_closed and not is_model_endpoint:
            reason = f"沙箱隔离未就绪，已禁止非模型网络请求：{self._init_error}"
            return NetworkDecision(False, reason, host=self.network.extract_host(target)[0], purpose=purpose, mode="chat_only")
        decision = self.network.check(
            conversation_id,
            target,
            mode=mode,
            purpose=purpose,
            is_model_endpoint=is_model_endpoint,
        )
        self.audit.record(
            conversation_id=conversation_id,
            task_id=task_id,
            event_type="operation" if decision.allowed else "denial",
            category="network",
            action="network_request",
            decision="allowed" if decision.allowed else "denied",
            target=decision.host or target,
            mode=mode,
            reason=decision.reason,
            details={"purpose": decision.purpose, "is_model_endpoint": is_model_endpoint},
        )
        return decision

    # ─── S07: Revoke Temporary Grants ────────────────────────────────────────

    def revoke_all_grants(self, conversation_id: str, *, reason: str = "user_revoke") -> dict[str, int]:
        self.ensure_ready()
        net_removed = self.network.revoke(conversation_id)
        dir_removed = len(self._authorized_dirs.pop(conversation_id, []))
        self.audit.record(
            conversation_id=conversation_id,
            event_type="revoke",
            category="permissions",
            action="revoke_all_grants",
            decision="revoked",
            target=conversation_id,
            mode=self.get_mode(conversation_id),
            reason=reason,
            details={"network_grants_removed": net_removed, "directory_grants_removed": dir_removed},
        )
        return {"network_grants_removed": net_removed, "directory_grants_removed": dir_removed}

    # ─── S04 & S10: Task Workspace + Process Cleanup ─────────────────────────

    def prepare_task_workspace(self, conversation_id: str, task_id: str) -> TaskWorkspace:
        self.assert_restricted_allowed(conversation_id=conversation_id, action="prepare_task_workspace")
        ws = self.workspaces.create(conversation_id, task_id)
        self.audit.record(
            conversation_id=conversation_id,
            task_id=task_id,
            event_type="operation",
            category="workspace",
            action="create_temp_workspace",
            decision="allowed",
            target=str(ws.path),
            mode=self.get_mode(conversation_id),
        )
        return ws

    def cleanup_task(self, task_id: str, *, conversation_id: str = "", reason: str = "task_finished") -> dict[str, Any]:
        procs = self.runner.cleanup_task(task_id)
        ws_cleaned = self.workspaces.cleanup_task(task_id)
        if self._initialized:
            self.audit.record(
                conversation_id=conversation_id,
                task_id=task_id,
                event_type="cleanup",
                category="process",
                action="cleanup_task",
                decision="cleaned",
                reason=reason,
                details={"processes_terminated": procs, "workspace_removed": ws_cleaned},
            )
        return {"processes_terminated": procs, "workspace_removed": ws_cleaned}

    def cleanup_conversation(self, conversation_id: str, *, reason: str = "conversation_closed") -> dict[str, Any]:
        grants = self.revoke_all_grants(conversation_id, reason=reason)
        procs = self.runner.cleanup_conversation(conversation_id)
        ws_removed = self.workspaces.cleanup_conversation(conversation_id)
        self._modes.pop(conversation_id, None)
        return {**grants, "processes_terminated": procs, "workspaces_removed": ws_removed}

    def cleanup_all(self) -> dict[str, int]:
        procs = self.runner.cleanup_all()
        ws = self.workspaces.cleanup_all()
        return {"processes_terminated": procs, "workspaces_removed": ws}

    # ─── S09: Backup & Restore ───────────────────────────────────────────────

    def backup_before_write(self, path: str | Path, *, conversation_id: str, task_id: str = "") -> BackupRecord:
        self.assert_restricted_allowed(conversation_id=conversation_id, action="backup_before_write")
        return self.backups.snapshot_before_modify(Path(path), conversation_id=conversation_id, task_id=task_id)

    def restore_backup(self, backup_id: str, *, conversation_id: str | None = None) -> dict[str, Any]:
        self.assert_restricted_allowed(conversation_id=conversation_id or "", action="restore_backup")
        return self.backups.restore(backup_id, conversation_id=conversation_id)

    # ─── S01 + S04 + S05 + S10: Isolated Process Execution ───────────────────

    async def run_isolated_command(
        self,
        argv: list[str],
        *,
        conversation_id: str,
        task_id: str,
        limits: ResourceLimits | None = None,
        allow_network: bool | None = None,
        strict_os_sandbox: bool = False,
    ) -> IsolatedRunResult:
        self.assert_restricted_allowed(conversation_id=conversation_id, action="run_isolated_command")
        mode = self.get_mode(conversation_id)
        if mode in {"chat_only", "read_only"}:
            raise PermissionError(f"当前模式「{SANDBOX_MODE_POLICIES[mode].label_zh}」禁止执行子进程命令。")
        ws = self.prepare_task_workspace(conversation_id, task_id)
        writable = [ws.path]
        if mode == "workspace":
            writable.extend(self._authorized_dirs.get(conversation_id, ()))
        eff_network = bool(allow_network) if allow_network is not None else (mode != "isolated" and bool(self.network.list_grants(conversation_id)))
        res = await self.runner.run(
            argv,
            cwd=ws.path,
            writable_dirs=writable,
            conversation_id=conversation_id,
            task_id=task_id,
            allow_network=eff_network,
            limits=limits,
            use_os_sandbox=True,
            strict_os_sandbox=strict_os_sandbox,
        )
        self.audit.record(
            conversation_id=conversation_id,
            task_id=task_id,
            event_type="operation",
            category="process",
            action="run_isolated_command",
            decision="allowed" if res.ok else "failed",
            target=" ".join(argv[:4]),
            mode=mode,
            details={
                "exit_code": res.exit_code,
                "timed_out": res.timed_out,
                "killed_for_limit": res.killed_for_limit,
                "os_sandbox_applied": res.os_sandbox_applied,
                "sandbox_mechanism": res.sandbox_mechanism,
                "duration_ms": res.duration_ms,
            },
        )
        return res

    # ─── S11: Runtime Detection & Effective Scope Status ─────────────────────

    def runtime_status(self, conversation_id: str | None = None) -> dict[str, Any]:
        mode = self.get_mode(conversation_id) if conversation_id else ("chat_only" if self._fail_closed else "workspace")
        policy = SANDBOX_MODE_POLICIES[mode]
        roots = [str(p) for p in self._authorized_dirs.get(conversation_id, ())] if conversation_id else []
        net_grants = self.network.list_grants(conversation_id) if conversation_id else []
        active_ws = self.workspaces.list_active(conversation_id)
        active_procs = self.runner.active_processes(conversation_id=conversation_id)
        disabled_caps = (
            ["file_read", "file_write", "terminal", "network_tools", "office_edit", "desktop_control"]
            if self._fail_closed
            else (["file_read", "file_write", "terminal", "desktop_control"] if mode == "chat_only" else [])
        )
        return {
            "initialized": self._initialized,
            "fail_closed": self._fail_closed,
            "init_error": self._init_error,
            "mode": mode,
            "mode_policy": policy.to_dict(),
            "available_modes": [p.to_dict() for p in SANDBOX_MODE_POLICIES.values()],
            "effective_scope": {
                "file_access": "denied" if self._fail_closed else policy.file_access,
                "file_access_zh": "禁止（沙箱未就绪）" if self._fail_closed else policy.file_access_zh,
                "network": "model_only" if self._fail_closed else policy.network,
                "network_zh": "仅模型服务（沙箱未就绪）" if self._fail_closed else policy.network_zh,
                "desktop": "denied" if self._fail_closed else policy.desktop,
                "desktop_zh": "禁止" if self._fail_closed else policy.desktop_zh,
                "authorized_roots": [] if self._fail_closed else roots,
                "network_grants": [] if self._fail_closed else net_grants,
            },
            "platform_isolation": self.runner.platform_info,
            "credential_isolation": inspect_credential_isolation(),
            "active_task_workspaces": active_ws,
            "active_processes": active_procs,
            "disabled_capabilities": disabled_caps,
            "pure_chat_available": True,
        }


__all__ = [
    "BackupRecord",
    "FileBackupManager",
    "IsolatedRunResult",
    "ModePolicy",
    "NetworkDecision",
    "NetworkGrant",
    "NetworkPolicyManager",
    "PathAccessDecision",
    "PathBoundaryGuard",
    "ResourceLimits",
    "SANDBOX_MODE_POLICIES",
    "SandboxAuditStore",
    "SandboxInitError",
    "SandboxManager",
    "SandboxMode",
    "SandboxedProcessRunner",
    "TaskWorkspace",
    "TaskWorkspaceManager",
    "build_macos_seatbelt_profile",
    "evaluate_platform_isolation",
    "inspect_credential_isolation",
    "normalize_sandbox_mode",
    "redact_sensitive",
    "redact_structure",
]
