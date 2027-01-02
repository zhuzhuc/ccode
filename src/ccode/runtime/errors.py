"""R09 ErrorManager: structured classification across network, auth, quota, model, permission, and tool failures."""
from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

import httpx
from fastapi import HTTPException

ErrorCategory = Literal[
    "network",
    "auth",
    "quota",
    "model",
    "permission",
    "tool",
    "cancelled",
    "internal",
]


@dataclass(slots=True)
class RuntimeErrorInfo:
    category: ErrorCategory
    code: str
    status_code: int
    message: str
    retryable: bool = False
    provider: str | None = None
    model: str | None = None
    tool: str | None = None
    recovery_hint: str = ""
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ErrorManager:
    """Classifies raw exceptions into typed runtime error records and tracks recent failures."""

    def __init__(self, max_recent: int = 100) -> None:
        self._max_recent = max_recent
        self._recent: list[RuntimeErrorInfo] = []

    def classify(
        self,
        exc: BaseException,
        *,
        provider: str | None = None,
        model: str | None = None,
        tool: str | None = None,
    ) -> RuntimeErrorInfo:
        info = self._build(exc, provider=provider, model=model, tool=tool)
        self._recent.append(info)
        if len(self._recent) > self._max_recent:
            del self._recent[: len(self._recent) - self._max_recent]
        return info

    def recent(self, *, provider: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        items = self._recent
        if provider:
            items = [e for e in items if e.provider == provider]
        return [e.to_dict() for e in items[-max(1, limit) :]]

    def clear(self) -> None:
        self._recent.clear()

    @staticmethod
    def _build(
        exc: BaseException,
        *,
        provider: str | None = None,
        model: str | None = None,
        tool: str | None = None,
    ) -> RuntimeErrorInfo:
        if isinstance(exc, asyncio.CancelledError):
            return RuntimeErrorInfo(
                category="cancelled",
                code="turn_cancelled",
                status_code=499,
                message="任务已取消。",
                retryable=False,
                provider=provider,
                model=model,
                tool=tool,
            )

        if isinstance(exc, PermissionError):
            return RuntimeErrorInfo(
                category="permission",
                code="permission_denied",
                status_code=403,
                message=str(exc) or "权限被拒绝。",
                retryable=False,
                provider=provider,
                model=model,
                tool=tool,
                recovery_hint="请在授权确认中允许访问或在系统设置中授予目录权限。",
            )

        if isinstance(exc, (httpx.TimeoutException, asyncio.TimeoutError)):
            return RuntimeErrorInfo(
                category="network",
                code="request_timeout",
                status_code=504,
                message=str(exc) or "模型服务响应超时。",
                retryable=True,
                provider=provider,
                model=model,
                tool=tool,
                recovery_hint="请检查网络连接或账号代理后重试。",
            )

        if isinstance(exc, (httpx.HTTPError, ConnectionError, OSError)) and tool is None:
            return RuntimeErrorInfo(
                category="network",
                code="connection_error",
                status_code=502,
                message=str(exc) or "无法连接模型服务。",
                retryable=True,
                provider=provider,
                model=model,
                tool=tool,
                recovery_hint="请确认模型服务地址与本地代理设置。",
            )

        status_code = 500
        raw_msg = str(exc) or type(exc).__name__
        if isinstance(exc, HTTPException):
            status_code = int(exc.status_code)
            raw_msg = str(exc.detail or f"HTTP {status_code}")

        # The provider's recovery message contains “上限”; that is an output
        # budget, not an account quota. Preserve the typed cause across HTTP.
        from ccode.llm import LlmTruncatedError
        if isinstance(exc, LlmTruncatedError) or isinstance(exc.__cause__, LlmTruncatedError):
            return RuntimeErrorInfo(
                category="model", code="output_truncated", status_code=400,
                message=raw_msg, retryable=False, provider=provider, model=model, tool=tool,
                recovery_hint="请提高最大输出长度或拆分任务后重试；未执行被截断的工具调用。",
            )

        low = raw_msg.lower()

        if provider == "ollama" and ("prompt is longer than the context length" in low
                                     or "Ollama 上下文空间不足" in raw_msg):
            return RuntimeErrorInfo(
                category="model", code="context_length_exceeded", status_code=400,
                message=raw_msg, retryable=False, provider=provider, model=model, tool=tool,
                recovery_hint="请缩小文件读取范围或调大 Ollama 的上下文窗口。",
            )

        # Quota / rate limits
        if status_code == 429 or any(
            k in low for k in ("rate limit", "quota", "limit reached", "额度", "上限", "限流", "too many requests")
        ):
            return RuntimeErrorInfo(
                category="quota",
                code="quota_exceeded",
                status_code=429 if status_code == 500 else status_code,
                message=raw_msg,
                retryable=False,
                provider=provider,
                model=model,
                tool=tool,
                recovery_hint="请等待额度窗口重置，或切换其他账号槽位/模型。",
            )

        # Auth / credential errors
        if status_code == 401 or any(
            k in low
            for k in (
                "unauthorized",
                "invalid api key",
                "api key",
                "sign in",
                "logged out",
                "登录已过期",
                "请先登录",
                "授权无效",
                "授权未完成",
                "未登录",
            )
        ):
            return RuntimeErrorInfo(
                category="auth",
                code="auth_required",
                status_code=401 if status_code == 500 else status_code,
                message=raw_msg,
                retryable=False,
                provider=provider,
                model=model,
                tool=tool,
                recovery_hint="请在「设置 → 模型」重新登录账号或检查 API Key。",
            )

        # Permission errors
        if status_code == 403 and any(
            k in low for k in ("权限", "拒绝访问", "授权", "outside", "sandbox", "forbidden", "未获得")
        ):
            return RuntimeErrorInfo(
                category="permission",
                code="permission_denied",
                status_code=403,
                message=raw_msg,
                retryable=False,
                provider=provider,
                model=model,
                tool=tool,
                recovery_hint="请检查工作区路径边界与授权设置。",
            )

        # Tool errors
        if tool is not None or any(
            k in low for k in ("tool ", "工具", "参数校验", "unknown tool", "invalid arguments")
        ):
            return RuntimeErrorInfo(
                category="tool",
                code="tool_error",
                status_code=400 if status_code == 500 else status_code,
                message=raw_msg,
                retryable=False,
                provider=provider,
                model=model,
                tool=tool,
                recovery_hint="请检查工具参数与目标路径是否正确。",
            )

        # Network / upstream errors
        if status_code in (502, 503, 504) or any(
            k in low
            for k in (
                "timeout",
                "timed out",
                "connection",
                "proxy",
                "network",
                "dns",
                "ssl",
                "tls",
                "超时",
                "连接中断",
                "代理",
                "无法连接",
            )
        ):
            return RuntimeErrorInfo(
                category="network",
                code="upstream_network",
                status_code=status_code if status_code >= 400 else 502,
                message=raw_msg,
                retryable=True,
                provider=provider,
                model=model,
                tool=tool,
                recovery_hint="请检查网络连通性、本地 Ollama 服务或代理配置。",
            )

        # Model / request errors
        if status_code in (400, 404, 422) or any(
            k in low
            for k in (
                "model",
                "context length",
                "max_tokens",
                "模型",
                "长度限制",
                "截断",
                "空回复",
                "not found",
            )
        ):
            return RuntimeErrorInfo(
                category="model",
                code="model_error",
                status_code=status_code if status_code >= 400 else 400,
                message=raw_msg,
                retryable=status_code >= 500,
                provider=provider,
                model=model,
                tool=tool,
                recovery_hint="请刷新模型列表、切换可用模型或压缩当前上下文。",
            )

        return RuntimeErrorInfo(
            category="internal",
            code="internal_error",
            status_code=status_code,
            message=raw_msg,
            retryable=False,
            provider=provider,
            model=model,
            tool=tool,
        )
