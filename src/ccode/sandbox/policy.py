"""S02 PathBoundaryGuard, S03 NetworkPolicyManager, and 6-mode Sandbox Policy definitions."""
from __future__ import annotations

import ipaddress
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

SandboxMode = Literal[
    "chat_only",
    "read_only",
    "workspace",
    "office",
    "computer_use",
    "isolated",
]


@dataclass(frozen=True, slots=True)
class ModePolicy:
    id: SandboxMode
    label_zh: str
    label_en: str
    file_access: str
    file_access_zh: str
    network: str
    network_zh: str
    desktop: str
    desktop_zh: str
    chat_mode: Literal["ask", "plan", "agent"]
    allows_file_read: bool
    allows_file_write: bool
    copy_first: bool = False
    temp_workspace_only: bool = False
    network_default_allow: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


SANDBOX_MODE_POLICIES: dict[SandboxMode, ModePolicy] = {
    "chat_only": ModePolicy(
        id="chat_only",
        label_zh="纯对话",
        label_en="Chat Only",
        file_access="denied",
        file_access_zh="禁止",
        network="model_only",
        network_zh="仅模型服务",
        desktop="denied",
        desktop_zh="禁止",
        chat_mode="ask",
        allows_file_read=False,
        allows_file_write=False,
    ),
    "read_only": ModePolicy(
        id="read_only",
        label_zh="只读",
        label_en="Read Only",
        file_access="scoped_read",
        file_access_zh="指定范围只读",
        network="restricted",
        network_zh="受限",
        desktop="denied",
        desktop_zh="禁止",
        chat_mode="plan",
        allows_file_read=True,
        allows_file_write=False,
    ),
    "workspace": ModePolicy(
        id="workspace",
        label_zh="工作区",
        label_en="Workspace",
        file_access="workspace_rw",
        file_access_zh="工作区内读写",
        network="approval_required",
        network_zh="按需审批",
        desktop="denied",
        desktop_zh="禁止",
        chat_mode="agent",
        allows_file_read=True,
        allows_file_write=True,
    ),
    "office": ModePolicy(
        id="office",
        label_zh="办公",
        label_en="Office",
        file_access="office_copy_first",
        file_access_zh="已选文档，副本优先",
        network="approval_required",
        network_zh="按需审批",
        desktop="scoped_app",
        desktop_zh="指定应用",
        chat_mode="agent",
        allows_file_read=True,
        allows_file_write=True,
        copy_first=True,
    ),
    "computer_use": ModePolicy(
        id="computer_use",
        label_zh="Computer Use",
        label_en="Computer Use",
        file_access="per_item_approval",
        file_access_zh="逐项授权",
        network="restricted",
        network_zh="受限",
        desktop="scoped_app",
        desktop_zh="指定应用",
        chat_mode="agent",
        allows_file_read=True,
        allows_file_write=True,
    ),
    "isolated": ModePolicy(
        id="isolated",
        label_zh="隔离环境",
        label_en="Isolated",
        file_access="temp_workspace",
        file_access_zh="临时工作区",
        network="denied",
        network_zh="默认关闭",
        desktop="isolated_desktop",
        desktop_zh="隔离桌面",
        chat_mode="agent",
        allows_file_read=True,
        allows_file_write=True,
        temp_workspace_only=True,
    ),
}


def normalize_sandbox_mode(raw: str | None, *, fallback_chat_mode: str = "agent") -> SandboxMode:
    val = (raw or "").strip().lower()
    if val in SANDBOX_MODE_POLICIES:
        return val  # type: ignore[return-value]
    if val == "ask" or (not val and fallback_chat_mode == "ask"):
        return "chat_only"
    if val == "plan" or (not val and fallback_chat_mode == "plan"):
        return "read_only"
    return "workspace"


# ─── S02: PathBoundaryGuard ──────────────────────────────────────────────────

_SENSITIVE_DIR_NAMES = frozenset({
    ".ssh",
    ".gnupg",
    ".aws",
    ".kube",
    ".docker",
    "Keychains",
    "Credentials",
})


@dataclass(slots=True)
class PathAccessDecision:
    allowed: bool
    reason: str
    resolved_path: str | None = None
    matched_root: str | None = None
    symlink_blocked: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PathBoundaryGuard:
    """S02: Confines file access strictly to authorized directories with realpath & symlink boundary checks."""

    @staticmethod
    def _contains_symlink_escape(target: Path, authorized_root: Path) -> bool:
        """Check every component from target up to authorized_root for symlink traversal."""
        cur = target
        visited: set[Path] = set()
        while True:
            if cur in visited:
                return True
            visited.add(cur)
            if cur.is_symlink():
                try:
                    real = cur.resolve(strict=False)
                except OSError:
                    return True
                if not real.is_relative_to(authorized_root):
                    return True
                # Even in-root symlinks are blocked for write safety when pointing across boundaries
                return True
            if cur == authorized_root or cur == cur.parent:
                break
            cur = cur.parent
        return False

    @staticmethod
    def _is_sensitive_path(resolved: Path) -> bool:
        parts = set(resolved.parts)
        if parts & _SENSITIVE_DIR_NAMES:
            return True
        if os.name != "nt":
            if resolved in {Path("/etc"), Path("/private/etc"), Path("/var/db")} or any(
                resolved.is_relative_to(p)
                for p in (Path("/etc"), Path("/private/etc"), Path("/System"))
                if p.exists()
            ):
                return True
        return False

    def check(
        self,
        raw_path: str | Path,
        *,
        authorized_roots: list[Path],
        mode: SandboxMode,
        write: bool = False,
        allow_git_meta: bool = False,
    ) -> PathAccessDecision:
        policy = SANDBOX_MODE_POLICIES[mode]
        if not policy.allows_file_read:
            return PathAccessDecision(False, f"当前模式「{policy.label_zh}」禁止所有本地文件访问。")
        if write and not policy.allows_file_write:
            return PathAccessDecision(False, f"当前模式「{policy.label_zh}」禁止写入或修改文件。")

        text = str(raw_path or "").strip()
        if not text or "\x00" in text:
            return PathAccessDecision(False, "文件路径为空或包含非法空字节。")

        if not authorized_roots:
            return PathAccessDecision(False, "未授予任何目录范围，请先选择项目文件夹或临时工作区。")

        norm_roots: list[Path] = []
        for r in authorized_roots:
            try:
                norm_roots.append(Path(r).expanduser().resolve(strict=False))
            except OSError:
                continue
        if not norm_roots:
            return PathAccessDecision(False, "已授权目录无效或不可访问。")

        requested = Path(text).expanduser()
        if ".." in requested.parts:
            return PathAccessDecision(False, "路径包含越界相对跳转（..），已拒绝访问。")

        # Resolve relative paths against the primary authorized root.
        candidate = requested if requested.is_absolute() else (norm_roots[0] / requested)
        try:
            real_target = candidate.resolve(strict=False)
        except OSError as exc:
            return PathAccessDecision(False, f"无法解析真实路径：{exc}")

        if self._is_sensitive_path(real_target):
            return PathAccessDecision(
                False,
                f"路径 {real_target} 属于受保护的系统或凭证目录，已拒绝访问。",
                resolved_path=str(real_target),
            )

        matched_root: Path | None = None
        for root in norm_roots:
            if real_target == root or real_target.is_relative_to(root):
                matched_root = root
                break

        if matched_root is None:
            return PathAccessDecision(
                False,
                f"越界访问已拦截：{real_target} 不在已授权目录范围内。",
                resolved_path=str(real_target),
            )

        if self._contains_symlink_escape(candidate, matched_root):
            return PathAccessDecision(
                False,
                f"检测到符号链接边界风险（{candidate}），已阻止通过链接访问或修改文件。",
                resolved_path=str(real_target),
                matched_root=str(matched_root),
                symlink_blocked=True,
            )

        rel_parts = real_target.relative_to(matched_root).parts if real_target != matched_root else ()
        if write and not allow_git_meta and ".git" in rel_parts:
            return PathAccessDecision(
                False,
                "不允许直接写入 .git 元数据目录。",
                resolved_path=str(real_target),
                matched_root=str(matched_root),
            )

        return PathAccessDecision(
            True,
            "路径校验通过。",
            resolved_path=str(real_target),
            matched_root=str(matched_root),
        )


# ─── S03: NetworkPolicyManager ───────────────────────────────────────────────

@dataclass(slots=True)
class NetworkGrant:
    conversation_id: str
    host: str
    purpose: str
    schemes: tuple[str, ...] = ("https", "http")
    granted_at: float = field(default_factory=time.time)
    expires_at: float | None = None

    def is_expired(self, now: float | None = None) -> bool:
        if self.expires_at is None:
            return False
        return (now if now is not None else time.time()) > self.expires_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "conversation_id": self.conversation_id,
            "host": self.host,
            "purpose": self.purpose,
            "schemes": list(self.schemes),
            "granted_at": self.granted_at,
            "expires_at": self.expires_at,
        }


@dataclass(slots=True)
class NetworkDecision:
    allowed: bool
    reason: str
    host: str
    purpose: str = ""
    mode: str = ""
    requires_approval: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


MODEL_SERVICE_HOSTS = frozenset({
    "127.0.0.1",
    "localhost",
    "::1",
    "api.openai.com",
    "api.anthropic.com",
    "api.deepseek.com",
    "chatgpt.com",
    "claude.ai",
    "generativelanguage.googleapis.com",
})


class NetworkPolicyManager:
    """S03: Independent per-conversation network permission manager with explicit target & purpose."""

    def __init__(self) -> None:
        self._grants: dict[str, dict[str, NetworkGrant]] = {}

    @staticmethod
    def extract_host(target: str) -> tuple[str, str]:
        raw = (target or "").strip()
        if not raw:
            return "", ""
        if "://" not in raw:
            raw = "https://" + raw
        parsed = urlsplit(raw)
        host = (parsed.hostname or "").strip().lower()
        scheme = (parsed.scheme or "https").strip().lower()
        return host, scheme

    def grant(
        self,
        conversation_id: str,
        target: str,
        *,
        purpose: str,
        ttl_s: float | None = 3600.0,
    ) -> NetworkGrant:
        host, scheme = self.extract_host(target)
        if not host:
            raise ValueError("网络授权目标不能为空或格式无效。")
        clean_purpose = (purpose or "").strip()
        if not clean_purpose:
            raise ValueError("网络授权必须说明明确用途（purpose）。")
        now = time.time()
        entry = NetworkGrant(
            conversation_id=conversation_id,
            host=host,
            purpose=clean_purpose,
            schemes=("https", "http") if scheme in {"http", "https"} else (scheme,),
            granted_at=now,
            expires_at=(now + ttl_s) if ttl_s is not None else None,
        )
        self._grants.setdefault(conversation_id, {})[host] = entry
        return entry

    def revoke(self, conversation_id: str, host: str | None = None) -> int:
        bucket = self._grants.get(conversation_id)
        if not bucket:
            return 0
        if host is None:
            count = len(bucket)
            self._grants.pop(conversation_id, None)
            return count
        norm, _ = self.extract_host(host)
        if norm in bucket:
            bucket.pop(norm, None)
            if not bucket:
                self._grants.pop(conversation_id, None)
            return 1
        return 0

    def list_grants(self, conversation_id: str) -> list[dict[str, Any]]:
        now = time.time()
        bucket = self._grants.get(conversation_id, {})
        active: list[dict[str, Any]] = []
        for h, g in list(bucket.items()):
            if g.is_expired(now):
                bucket.pop(h, None)
            else:
                active.append(g.to_dict())
        return active

    def check(
        self,
        conversation_id: str,
        target: str,
        *,
        mode: SandboxMode,
        purpose: str = "",
        is_model_endpoint: bool = False,
    ) -> NetworkDecision:
        host, scheme = self.extract_host(target)
        policy = SANDBOX_MODE_POLICIES[mode]
        if not host:
            return NetworkDecision(False, "目标网络地址无效。", host="", purpose=purpose, mode=mode)

        if scheme not in {"http", "https"}:
            return NetworkDecision(
                False,
                f"不允许使用非 HTTP(S) 协议（{scheme}）。",
                host=host,
                purpose=purpose,
                mode=mode,
            )

        # In chat_only, ONLY configured model service calls are allowed; tool/agent outbound calls are denied.
        if mode == "chat_only":
            if is_model_endpoint or host in MODEL_SERVICE_HOSTS:
                return NetworkDecision(True, "纯对话模式仅允许模型服务连接。", host=host, purpose=purpose or "model_api", mode=mode)
            return NetworkDecision(
                False,
                f"纯对话模式禁止访问外部目标 {host}（仅允许模型服务）。",
                host=host,
                purpose=purpose,
                mode=mode,
            )

        # Check explicit per-conversation grant first (never shared across conversations!)
        now = time.time()
        bucket = self._grants.get(conversation_id, {})
        grant = bucket.get(host)
        if grant is not None:
            if grant.is_expired(now):
                bucket.pop(host, None)
            elif scheme in grant.schemes:
                return NetworkDecision(
                    True,
                    f"已获得本会话网络授权（目标：{host}，用途：{grant.purpose}）。",
                    host=host,
                    purpose=grant.purpose,
                    mode=mode,
                )

        # In isolated mode, network is disabled by default (even model tools cannot reach out without explicit grant).
        if mode == "isolated":
            return NetworkDecision(
                False,
                f"隔离环境默认关闭网络，已阻止访问 {host}（如需访问请显式授予目标与用途）。",
                host=host,
                purpose=purpose,
                mode=mode,
                requires_approval=True,
            )

        # Model endpoints are allowed in non-isolated modes
        if is_model_endpoint:
            return NetworkDecision(True, "已允许当前模型服务连接。", host=host, purpose=purpose or "model_api", mode=mode)

        # Prevent silent private-network/metadata SSRF (e.g. cloud IMDS 169.254.169.254) without explicit grant
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_link_local or str(ip) == "169.254.169.254":
                return NetworkDecision(
                    False,
                    f"检测到链路本地/云元数据地址 {host}，必须显式授权后方可访问。",
                    host=host,
                    purpose=purpose,
                    mode=mode,
                    requires_approval=True,
                )
        except ValueError:
            pass

        return NetworkDecision(
            False,
            f"当前模式「{policy.label_zh}」访问 {host} 需要先明确授权目标与用途。",
            host=host,
            purpose=purpose,
            mode=mode,
            requires_approval=True,
        )
