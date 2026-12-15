"""R03 CapabilityRegistry & R11 ModelHealth: truthful capability matrix and provider connection health."""
from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from ccode.runtime.errors import ErrorManager, RuntimeErrorInfo

CORE_PROVIDERS = ("codex", "claude", "antigravity", "deepseek", "ollama")

_VISION_MODEL_RE = re.compile(
    r"(?:llava|vision|qwen2\.?5?-?vl|qwen3-?vl|minicpm-v|llama3\.2-vision|gemma3|pixtral|moondream|bakllava|cogvlm)",
    re.IGNORECASE,
)
_REASONING_MODEL_RE = re.compile(
    r"(?:deepseek-r1|reasoner|qwq|qwen3|thinking|o1|o3|o4|gpt-5|claude-3\.7|claude-4|opus-4|sonnet-4|gemini-2\.5|gemini-3|gemini-4)",
    re.IGNORECASE,
)


@dataclass(slots=True)
class CapabilityItem:
    available: bool
    reason: str
    verified: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class CapabilityRegistry:
    """R03: Reports real capabilities by provider, model, auth, and mode. Missing capabilities are never marked available."""

    def evaluate(
        self,
        provider: str,
        model: str = "",
        *,
        authenticated: bool = True,
        mode: str = "agent",
        has_workspace: bool = False,
        has_office_attachment: bool = False,
        sandbox_mode: str | None = None,
        sandbox_fail_closed: bool = False,
    ) -> dict[str, Any]:
        prov = (provider or "ollama").strip().lower()
        mod = (model or "").strip()
        mode_l = (mode or "agent").strip().lower()
        sb_mode = (sandbox_mode or "").strip().lower()
        is_account = prov in {"codex", "claude", "antigravity"}

        def cap(ok: bool, reason: str, *, verified: bool = True) -> dict[str, Any]:
            return CapabilityItem(available=ok, reason=reason, verified=verified).to_dict()

        # 1. Streaming chat
        if not authenticated:
            auth_reason = (
                f"尚未登录 {prov.title()} 账号"
                if is_account
                else ("未配置 API Key" if prov in {"deepseek", "openai", "custom"} else "本地模型服务未就绪")
            )
            streaming_chat = cap(False, auth_reason)
        elif not mod:
            streaming_chat = cap(False, "尚未选择可用模型")
        else:
            streaming_chat = cap(True, "已支持 SSE 实时流式输出")

        # 2. Public reasoning summary
        if not streaming_chat["available"]:
            reasoning_summary = cap(False, streaming_chat["reason"])
        elif prov in {"codex", "claude", "antigravity"}:
            reasoning_summary = cap(True, "支持流式公开推理摘要")
        elif prov == "deepseek":
            if _REASONING_MODEL_RE.search(mod):
                reasoning_summary = cap(True, "DeepSeek Reasoner 支持推理摘要输出")
            else:
                reasoning_summary = cap(False, f"模型 {mod} 不返回推理摘要字段（需 deepseek-reasoner）")
        elif prov == "ollama":
            if _REASONING_MODEL_RE.search(mod):
                reasoning_summary = cap(True, "本地推理模型支持思考过程输出")
            else:
                reasoning_summary = cap(False, f"模型 {mod} 未提供独立推理摘要")
        else:
            reasoning_summary = cap(
                bool(_REASONING_MODEL_RE.search(mod)),
                "支持推理摘要" if _REASONING_MODEL_RE.search(mod) else "取决于自定义接口是否返回 reasoning_content",
                verified=False,
            )

        # 3. File read (project/workspace scoped)
        if sandbox_fail_closed:
            file_read = cap(False, "沙箱隔离初始化失败，已禁用受限文件访问（仅保留纯聊天）")
        elif not streaming_chat["available"]:
            file_read = cap(False, streaming_chat["reason"])
        elif mode_l == "ask" or sb_mode == "chat_only":
            file_read = cap(False, "当前为纯对话/问答模式（Ask），已禁用本地文件读取")
        elif is_account and not has_workspace:
            file_read = cap(True, "可在用户逐项授权后读取已选目录/项目文件")
        else:
            file_read = cap(True, "支持工作区路径边界与符号链接校验下的受控文件读取")

        # 4. Office document analysis
        if not streaming_chat["available"]:
            office_analysis = cap(False, streaming_chat["reason"])
        else:
            office_analysis = cap(
                True,
                "支持 DOCX / XLSX / XLS / PPTX / PDF / CSV / TSV 解析与问答"
                + ("（当前已挂载办公文档）" if has_office_attachment else ""),
            )

        # 5. Image understanding (strictly truthful per provider/model)
        if not streaming_chat["available"]:
            image_understanding = cap(False, streaming_chat["reason"])
        elif (sb_mode == "computer_use" and mode_l == "agent" and not sandbox_fail_closed
              and prov in {"ollama", "custom", "openai", "codex"}):
            image_understanding = cap(
                False, "Computer Use 已接入按任务授权的窗口图片传输，当前模型的视觉能力未经验证。", verified=False)
        elif prov == "deepseek":
            image_understanding = cap(False, "DeepSeek 文本对话接口不支持多模态图片输入")
        elif prov == "ollama":
            if _VISION_MODEL_RE.search(mod):
                image_understanding = cap(
                    False,
                    f"模型 {mod} 具备视觉权重，但当前聊天客户端尚未接入图片多模态载荷（可用本地 OCR 与图像取证分析）",
                )
            else:
                image_understanding = cap(False, f"当前 Ollama 模型 {mod} 为纯文本模型，暂不支持图片多模态输入")
        elif prov == "claude":
            image_understanding = cap(False, "当前 Messages 客户端仅封装文本与办公文档上下文，暂未开放多模态图片块输入")
        elif prov in {"codex", "antigravity"}:
            image_understanding = cap(False, "当前 CLI 会话桥接仅传输文本消息，暂未开放图片附件多模态输入")
        else:
            image_understanding = cap(False, "自定义 OpenAI 兼容客户端当前仅发送文本消息")

        # 6. Desktop control / Computer Use (Stage 3 — v0.1.3)
        if sandbox_fail_closed:
            desktop_control = cap(
                False,
                "沙箱隔离初始化失败，已禁用受控桌面操控（仅保留纯聊天）",
            )
        elif sb_mode in {"computer_use", "office", "isolated"}:
            desktop_control = cap(
                True,
                "已支持受控 Computer Use（指定窗口授权、隐私截屏遮挡、每步校验、用户接管与全局急停，系统权限由 OS 确认）",
            )
        else:
            desktop_control = cap(
                False,
                f"当前模式（{sb_mode or mode_l}）禁止桌面操控；请切换至「Computer Use」或「办公」模式后授权指定应用",
            )

        # 7. Multi-Agent collaboration (Stage 4 — v0.1.4)
        multi_agent = cap(
            False,
            "多 Agent 角色协作调度规划于 v0.1.4，当前为单会话运行时",
        )

        # 8. Sandbox constraints (Stage 2 — v0.1.2)
        if sandbox_fail_closed:
            sandbox_isolation = cap(
                False,
                "沙箱隔离初始化失败，已启用失败封闭策略：停止受限操作，仅保留纯聊天",
            )
        else:
            sandbox_isolation = cap(
                True,
                "已启用 v0.1.2 沙箱隔离：6 模式权限边界、路径与符号链接校验、独立网络审批、SQLite 脱敏审计、修改前备份恢复与 OS 进程隔离",
            )

        capabilities = {
            "streaming_chat": streaming_chat,
            "reasoning_summary": reasoning_summary,
            "file_read": file_read,
            "office_analysis": office_analysis,
            "image_understanding": image_understanding,
            "desktop_control": desktop_control,
            "multi_agent": multi_agent,
            "sandbox_isolation": sandbox_isolation,
        }
        return {
            "provider": prov,
            "model": mod,
            "authenticated": authenticated,
            "mode": mode_l,
            "capabilities": capabilities,
        }

    def matrix(self, states: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """Build the 5-provider acceptance matrix (Codex, Claude, Antigravity, DeepSeek, Ollama)."""
        info = states or {}
        rows: list[dict[str, Any]] = []
        for prov in CORE_PROVIDERS:
            entry = info.get(prov) or {}
            rows.append(
                self.evaluate(
                    prov,
                    str(entry.get("model") or ""),
                    authenticated=bool(entry.get("authenticated", False)),
                    mode=str(entry.get("mode") or "agent"),
                    has_workspace=bool(entry.get("has_workspace", False)),
                    has_office_attachment=bool(entry.get("has_office_attachment", False)),
                )
            )
        return rows


@dataclass(slots=True)
class HealthRecord:
    provider: str
    slot: str = "1"
    status: str = "unknown"  # healthy | degraded | offline | unauthenticated | unknown
    last_success_at: str | None = None
    last_success_epoch: float | None = None
    last_checked_at: str | None = None
    last_latency_ms: int | None = None
    consecutive_failures: int = 0
    last_error: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ModelHealth:
    """R11 ModelHealth: tracks connection status per (provider, slot) and retains last successful timestamp."""

    def __init__(self, errors: ErrorManager) -> None:
        self._errors = errors
        self._records: dict[tuple[str, str], HealthRecord] = {}

    def _entry(self, provider: str, slot: str = "1") -> HealthRecord:
        key = ((provider or "ollama").strip().lower(), str(slot or "1"))
        rec = self._records.get(key)
        if rec is None:
            rec = HealthRecord(provider=key[0], slot=key[1])
            self._records[key] = rec
        return rec

    def record_success(self, provider: str, slot: str = "1", *, latency_ms: int | None = None) -> dict[str, Any]:
        rec = self._entry(provider, slot)
        now_iso = datetime.now(timezone.utc).isoformat()
        rec.status = "healthy"
        rec.last_success_at = now_iso
        rec.last_success_epoch = time.time()
        rec.last_checked_at = now_iso
        if latency_ms is not None:
            rec.last_latency_ms = max(0, int(latency_ms))
        rec.consecutive_failures = 0
        rec.last_error = None
        return rec.to_dict()

    def record_failure(
        self,
        provider: str,
        slot: str = "1",
        *,
        error: BaseException | RuntimeErrorInfo | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        rec = self._entry(provider, slot)
        rec.last_checked_at = datetime.now(timezone.utc).isoformat()
        rec.consecutive_failures += 1
        err_info: RuntimeErrorInfo | None = None
        if isinstance(error, RuntimeErrorInfo):
            err_info = error
        elif error is not None:
            err_info = self._errors.classify(error, provider=provider, model=model)
        if err_info is not None:
            rec.last_error = err_info.to_dict()
            if err_info.category == "auth":
                rec.status = "unauthenticated"
            elif err_info.category in {"network", "quota"}:
                rec.status = "offline" if rec.consecutive_failures >= 2 else "degraded"
            else:
                rec.status = "degraded"
        else:
            rec.status = "degraded"
        return rec.to_dict()

    async def probe(
        self,
        provider: str,
        slot: str,
        checker: Callable[[], Awaitable[bool]],
        *,
        model: str | None = None,
    ) -> dict[str, Any]:
        started = time.monotonic()
        try:
            ok = await checker()
        except Exception as exc:
            return self.record_failure(provider, slot, error=exc, model=model)
        elapsed_ms = int(round((time.monotonic() - started) * 1000))
        if ok:
            return self.record_success(provider, slot, latency_ms=elapsed_ms)
        rec = self._entry(provider, slot)
        rec.last_checked_at = datetime.now(timezone.utc).isoformat()
        rec.last_latency_ms = elapsed_ms
        rec.status = "unauthenticated" if provider in {"codex", "claude", "antigravity"} else "offline"
        return rec.to_dict()

    def get(self, provider: str, slot: str = "1") -> dict[str, Any]:
        return self._entry(provider, slot).to_dict()

    def snapshot(self) -> list[dict[str, Any]]:
        return [rec.to_dict() for _, rec in sorted(self._records.items())]
