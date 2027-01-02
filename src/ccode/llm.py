from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import time
from abc import ABC, abstractmethod
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from typing import Any

import httpx

from ccode.configuration import env as _cfg_env, get_saved_api_key as _get_saved_api_key


# ─── Proxy handling for local endpoints ────────────────────────────────────
# httpx honours HTTP_PROXY / HTTPS_PROXY (trust_env=True by default). Desktop
# proxy clients (Clash, Surge, …) set those for the whole login session, so a
# request to 127.0.0.1:11434 leaves the machine and comes back as
# "502 Bad Gateway" — Ollama looks unreachable even though it is running.
# Loopback traffic must never be proxied, so any client aimed at a local URL
# opts out of the environment.
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}


def is_loopback_url(url: str | None) -> bool:
    """True when `url` points at this machine (localhost / 127.x / ::1)."""
    if not url:
        return False
    try:
        host = (httpx.URL(str(url)).host or "").strip("[]").lower()
    except Exception:
        return False
    if host in _LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        # Not an IP literal — a DNS name like 127.0.0.1.evil.example.com
        return False


def make_client(url: str | None = None, timeout: float | httpx.Timeout = 8.0,
                **kwargs: Any) -> httpx.AsyncClient:
    """AsyncClient that bypasses system/env proxies for loopback targets.

    Remote providers keep trust_env=True, so corporate proxies still work where
    they are actually needed. Falls back to trust_env=False if a SOCKS proxy is
    configured in the OS/env without socksio installed.
    """
    if "trust_env" not in kwargs:
        kwargs["trust_env"] = not is_loopback_url(url)
    try:
        return httpx.AsyncClient(timeout=timeout, **kwargs)
    except ImportError:
        if kwargs.get("trust_env", True):
            kwargs["trust_env"] = False
            return httpx.AsyncClient(timeout=timeout, **kwargs)
        raise


_DEFAULT_MAKE_CLIENT = make_client
_POOLED_CLIENTS: dict[tuple[bool, int], httpx.AsyncClient] = {}
_OLLAMA_MODELS_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def _http2_supported() -> bool:
    try:
        import h2  # noqa: F401
        return True
    except ImportError:
        return False


def _get_pooled_client(trust_env: bool) -> httpx.AsyncClient:
    try:
        loop_id = id(asyncio.get_running_loop())
    except RuntimeError:
        loop_id = 0
    key = (trust_env, loop_id)
    client = _POOLED_CLIENTS.get(key)
    if client is None or client.is_closed:
        use_http2 = _http2_supported()
        limits = httpx.Limits(max_keepalive_connections=40, max_connections=128)
        try:
            client = httpx.AsyncClient(
                trust_env=trust_env,
                http2=use_http2,
                limits=limits,
            )
        except ImportError:
            if not trust_env:
                raise
            client = httpx.AsyncClient(
                trust_env=False,
                http2=use_http2,
                limits=limits,
            )
        _POOLED_CLIENTS[key] = client
    return client


@asynccontextmanager
async def client_session(url: str | None = None, timeout: float | httpx.Timeout = 8.0):
    """Yield a shared pooled AsyncClient, or honor monkeypatched make_client in tests."""
    if make_client is not _DEFAULT_MAKE_CLIENT:
        async with make_client(url, timeout=timeout) as client:
            yield client
        return
    client = _get_pooled_client(not is_loopback_url(url))
    yield client


async def close_http_pools() -> None:
    """Close shared LLM connection pools cleanly on server shutdown."""
    for client in list(_POOLED_CLIENTS.values()):
        try:
            if not client.is_closed:
                await client.aclose()
        except Exception:
            pass
    _POOLED_CLIENTS.clear()


PROVIDER_DEFAULTS: dict[str, dict[str, Any]] = {
    "ollama": {
        "label": "Ollama",
        "base_url": "http://127.0.0.1:11434",
        "default_model": "qwen2.5:7b",
        "needs_key": False,
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o",
        "needs_key": True,
        "env_key": "OPENAI_API_KEY",
    },
    "gemini": {
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com",
        "default_model": "gemini-2.5-flash",
        "needs_key": True,
        "env_key": "GEMINI_API_KEY",
    },
    "groq": {
        "label": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "llama-3.3-70b-versatile",
        "needs_key": True,
        "env_key": "GROQ_API_KEY",
    },
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "needs_key": True,
        "env_key": "DEEPSEEK_API_KEY",
    },
    "custom": {
        "label": "Custom (OpenAI-compatible)",
        "base_url": "http://127.0.0.1:8080/v1",
        "default_model": "default",
        "needs_key": False,
    },
}

# Models advertised when a provider does not expose a listing endpoint.
CLOUD_MODELS: dict[str, list[str]] = {
    "openai":   ["gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini", "gpt-5", "o3", "o4-mini"],
    "gemini":   ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash", "gemini-2.5-flash-lite"],
    "groq":     ["llama-3.3-70b-versatile", "mixtral-8x7b-32768", "gemma2-9b-it", "llama-3.1-8b-instant"],
    "deepseek": ["deepseek-flash", "deepseek-v4-pro", "deepseek-chat", "deepseek-reasoner"],
    "custom":   ["default"],
}

JSON_TIMEOUT = 120.0
TEXT_TIMEOUT = 180.0
RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class LlmError(RuntimeError):
    pass


# Purpose-specific budgets also cover text-protocol tool calls and memory updates.
_GENERATION_MODE = ContextVar('generation_mode', default='text')
OUTPUT_DEFAULTS = {'text': 4096, 'tool': 8192, 'summary': 1024}


@contextmanager
def generation_mode(kind: str):
    if kind not in OUTPUT_DEFAULTS:
        raise ValueError('Unknown generation purpose: ' + kind)
    token = _GENERATION_MODE.set(kind)
    try:
        yield
    finally:
        _GENERATION_MODE.reset(token)


def output_budget(kind: str | None = None) -> int:
    kind = kind or _GENERATION_MODE.get()
    suffix = kind.upper() + '_MAX_TOKENS'
    value = _cfg_env(suffix)
    if value is None:
        return OUTPUT_DEFAULTS[kind]
    try:
        budget = int(value)
    except ValueError:
        raise LlmError(f'CCODE_{suffix} 必须是 256–32768 之间的整数') from None
    if not 256 <= budget <= 32768:
        raise LlmError(f'CCODE_{suffix} 必须在 256–32768 之间')
    return budget


class LlmTruncatedError(LlmError):
    """Incomplete generations must never become executable tool arguments."""


def check_generation(data: dict[str, Any], kind: str | None = None, *, budget: int | None = None) -> None:
    kind = kind or _GENERATION_MODE.get()
    reasons = [data.get('done_reason')]
    reasons.extend(choice.get('finish_reason') for choice in data.get('choices', []))
    if 'length' in reasons:
        setting = 'CCODE_' + kind.upper() + '_MAX_TOKENS'
        limit = budget if budget is not None else output_budget(kind)
        raise LlmTruncatedError(
            f'模型输出被长度限制截断（预算 {limit} tokens），本次生成未完成。'
            f'未采用不完整的工具参数。可在「设置 → 模型 → 最大输出与对话长度」中调大上限，或调整 {setting}；'
            '如果仍然截断，请缩短上下文或检查模型自身上限。')


def _extract_response_error_detail(response: httpx.Response | None) -> str:
    """Safely extract a concise error message from an HTTP error response."""
    if response is None:
        return ""
    try:
        raw_body = (response.text or "").strip()
    except Exception:
        return ""
    if not raw_body:
        return ""
    if raw_body.startswith("{"):
        try:
            parsed = json.loads(raw_body)
            err_obj = parsed.get("error")
            if isinstance(err_obj, dict) and err_obj.get("message"):
                return str(err_obj["message"]).strip()[:300]
            if isinstance(err_obj, str) and err_obj.strip():
                return err_obj.strip()[:300]
            if parsed.get("detail"):
                return str(parsed["detail"]).strip()[:300]
            if parsed.get("message"):
                return str(parsed["message"]).strip()[:300]
        except Exception:
            pass
    return raw_body.splitlines()[0].strip()[:240]


def format_provider_error(error: httpx.HTTPStatusError, provider: str) -> LlmError:
    """Turn common provider failures into actionable UI-facing errors."""
    status = error.response.status_code
    label = PROVIDER_DEFAULTS.get(provider, {}).get("label", provider)
    detail = _extract_response_error_detail(error.response)
    if status == 401:
        return LlmError(f"{label} API Key 无效或未填写，请在模型配置中检查 API Key")
    if status == 403:
        return LlmError(f"{label} 拒绝了请求（403）：API Key 可能没有该模型的访问权限")
    if status == 404:
        if provider == "ollama" and detail and "model" in detail.lower() and "not found" in detail.lower():
            return LlmError(f"Ollama 未找到该模型（{detail}）。请在「设置 → 模型」中选择已安装的模型，或在终端执行 ollama pull 下载。")
        if detail:
            return LlmError(f"{label} 模型或接口不存在（{detail}），请检查模型名称和 API 地址: {error.request.url}")
        return LlmError(f"模型或接口不存在，请检查模型名称和 API 地址: {error.request.url}")
    if status == 429:
        return LlmError(f"{label} 触发速率限制（429），请稍后重试或降低并发")
    if detail:
        return LlmError(f"{label} 请求失败 ({status}): {detail}")
    return LlmError(f"{label} 请求失败 ({status}): {error}")


# ---- Abstract Provider ----

class LLMProvider(ABC):
    """Base class for LLM providers."""

    def __init__(self, model: str, base_url: str, api_key: str = "", provider_id: str = "",
                 reasoning_effort: str = "medium", max_tokens: int | None = None):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.provider_id = provider_id or self.__class__.__name__
        effort = str(reasoning_effort or "medium").strip().lower()
        self.reasoning_effort = effort if effort in {"low", "medium", "high"} else "medium"
        self.max_tokens: int | None = int(max_tokens) if max_tokens and int(max_tokens) > 0 else None
        self._reasoning_sink = None
        self._phase_sink = None
        self.usage = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cached_tokens": 0,
            "eval_duration_ns": 0,
            "prompt_eval_duration_ns": 0,
        }

    def set_reasoning_sink(self, sink) -> None:
        self._reasoning_sink = sink

    def set_phase_sink(self, sink) -> None:
        self._phase_sink = sink

    def _emit_phase(self, phase: str) -> None:
        sink = getattr(self, "_phase_sink", None)
        if callable(sink):
            try:
                sink(phase)
            except Exception:
                pass

    def _ollama_think_param(self) -> bool | None:
        if self.reasoning_effort == "low":
            return False
        if self.reasoning_effort == "high":
            return True
        return None

    @staticmethod
    def _think_unsupported_status(status_code: int, body_text: str) -> bool:
        if status_code not in {400, 422}:
            return False
        low = (body_text or "").lower()
        return "think" in low or "unknown field" in low or "invalid" in low

    def _record_usage(self, data: dict[str, Any]) -> None:
        if not isinstance(data, dict):
            return
        usage = data.get("usage")
        if isinstance(usage, dict):
            self.usage["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
            self.usage["completion_tokens"] += int(usage.get("completion_tokens") or 0)
            details = usage.get("prompt_tokens_details") or {}
            reported_cache = details.get("cached_tokens")
            if reported_cache is None:
                reported_cache = usage.get("prompt_cache_hit_tokens")
            if reported_cache is not None:
                self.usage["cache_reported"] = 1
            cached = int(reported_cache or 0)
            self.usage["cached_tokens"] += cached
        if data.get("prompt_eval_count"):
            self.usage["prompt_tokens"] += int(data.get("prompt_eval_count") or 0)
        if data.get("eval_count"):
            self.usage["completion_tokens"] += int(data.get("eval_count") or 0)
        if data.get("eval_duration"):
            self.usage["eval_duration_ns"] = int(self.usage.get("eval_duration_ns") or 0) + int(data.get("eval_duration") or 0)
        if data.get("prompt_eval_duration"):
            self.usage["prompt_eval_duration_ns"] = int(self.usage.get("prompt_eval_duration_ns") or 0) + int(data.get("prompt_eval_duration") or 0)

    def _is_reasoning_model(self) -> bool:
        low_m = (self.model or "").lower()
        return any(k in low_m for k in (
            "deepseek-v3", "deepseek-v4", "deepseek-flash", "deepseek-reasoner", "deepseek-r1",
            "glm-5", "glm-4.5", "glm-z", "kimi", "minimax", "doubao", "seed",
            "qwen3", "qwq", "o1", "o3", "o4", "gpt-5", "codex",
            "claude-3.7", "claude-4", "claude-sonnet", "claude-opus",
            "gemini-2.5", "gemini-3", "gemini-4",
        ))

    def _effective_output_budget(self, kind: str | None = None) -> int:
        from ccode.subagents.control import active
        configured = self._configured_output_budget(kind)
        agent = active.get()
        if agent is None:
            return configured
        cap = agent.budget.token_cap()
        if cap is None:
            return configured
        remaining = cap - (agent.tokens or 0)
        if remaining <= 0:
            raise RuntimeError("Token 或成本预算已用尽")
        return min(configured, remaining)

    def _configured_output_budget(self, kind: str | None = None) -> int:
        eff_kind = kind or _GENERATION_MODE.get()
        if eff_kind in {'text', 'tool'} and getattr(self, 'max_tokens', None):
            return max(256, min(131072, int(self.max_tokens)))
        suffix = eff_kind.upper() + '_MAX_TOKENS'
        if _cfg_env(suffix) is not None:
            return output_budget(eff_kind)
        base = output_budget(eff_kind)
        if eff_kind not in {'text', 'tool'}:
            return base
        if self._is_reasoning_model():
            # Reasoning models count thinking tokens inside max_tokens; 4096 truncates answers.
            if self.provider_id != "ollama":
                return 32768 if self.reasoning_effort == "high" else 16384
            return 16384 if self.reasoning_effort == "high" else 8192
        if self.provider_id != "ollama":
            # Cloud / custom OpenAI-compatible endpoints default to generous budgets (16K–32K)
            # so long code analysis and multi-step answers do not truncate at 4096 tokens.
            return 32768 if self.reasoning_effort == "high" else max(base, 16384)
        if self.reasoning_effort == "high":
            return max(base, 8192)
        return base

    @staticmethod
    def _clamp_max_tokens_from_error(payload: dict[str, Any], raw_err: str) -> int | None:
        key = 'max_completion_tokens' if 'max_completion_tokens' in payload else ('max_tokens' if 'max_tokens' in payload else None)
        if not key:
            return None
        current = int(payload.get(key) or 0)
        if current <= 4096:
            return None
        low = (raw_err or "").lower()
        if not ("max_tokens" in low or "max_completion_tokens" in low):
            return None
        if not any(w in low for w in ("exceed", "maximum", "limit", "range", "invalid", "less than", "<=", "at most", "between", "upper", "too large", "supported")):
            return None
        nums = [int(n) for n in re.findall(r"\b(\d{3,6})\b", raw_err or "") if 1024 <= int(n) < current]
        next_limit = max(nums) if nums else (16384 if current > 16384 else 8192 if current > 8192 else 4096)
        payload[key] = next_limit
        return next_limit

    def _completion_limit(self, kind: str | None = None) -> dict[str, int]:
        key = 'max_completion_tokens' if self.provider_id == 'openai' else 'max_tokens'
        return {key: self._effective_output_budget(kind)}

    @abstractmethod
    async def complete_json(self, prompt: str) -> dict[str, Any]:
        """Get a structured JSON action from the model."""
        ...

    @abstractmethod
    async def complete_text(self, prompt: str) -> str:
        """Get a free-text response."""
        ...

    async def stream_text(self, prompt: str):
        """Stream public answer text; forward optional thinking tokens to reasoning sink if set."""
        from ccode.runtime.retry import RetryBudget, RetryPolicy, SideEffectGuard

        budget = self._effective_output_budget()
        if self.provider_id == "ollama":
            endpoint = self.base_url + "/api/generate"
            payload: dict[str, Any] = {"model": self.model, "prompt": prompt, "stream": True,
                       "options": {"temperature": 0.7, "num_predict": budget}}
            think_flag = self._ollama_think_param()
            if think_flag is not None:
                payload["think"] = think_flag
            headers = {}
        else:
            endpoint = self.base_url + "/chat/completions"
            payload = {"model": self.model, "stream": True, **self._completion_limit(),
                       "messages": [{"role": "user", "content": prompt}]}
            if self.provider_id == "openai":
                payload["stream_options"] = {"include_usage": True}
            if self._supports_openai_reasoning_effort():
                payload["reasoning_effort"] = self.reasoning_effort
            headers = {"Authorization": "Bearer " + self.api_key} if self.api_key else {}
        guard = SideEffectGuard()
        retry_budget = RetryBudget(policy=RetryPolicy(max_retries=3, max_total_elapsed_s=30.0), guard=guard)
        compat_attempts = 0
        async with client_session(endpoint, timeout=TEXT_TIMEOUT) as client:
            while True:
                try:
                    async with client.stream("POST", endpoint, json=payload, headers=headers, timeout=TEXT_TIMEOUT) as response:
                        if response.status_code >= 400:
                            raw_err = (await response.aread()).decode("utf-8", errors="ignore")
                            if compat_attempts < 2 and self.provider_id == "ollama" and "think" in payload and self._think_unsupported_status(response.status_code, raw_err):
                                payload.pop("think", None)
                                compat_attempts += 1
                                continue
                            if compat_attempts < 2 and "reasoning_effort" in payload and response.status_code in {400, 422}:
                                payload.pop("reasoning_effort", None)
                                compat_attempts += 1
                                continue
                            if compat_attempts < 2 and self.provider_id != "ollama" and response.status_code in {400, 422}:
                                clamped = self._clamp_max_tokens_from_error(payload, raw_err)
                                if clamped is not None:
                                    budget = clamped
                                    compat_attempts += 1
                                    continue
                            if response.status_code in RETRY_STATUS and retry_budget.can_retry_status(response.status_code):
                                if await retry_budget.wait_retry(on_retry=lambda *_: self._emit_phase("retrying")):
                                    continue
                            try:
                                response.raise_for_status()
                            except httpx.HTTPStatusError as error:
                                raise format_provider_error(error, self.provider_id) from error
                        self._emit_phase("waiting")
                        # Some compatibility servers ignore stream=true and return JSON.
                        if "application/json" in response.headers.get("content-type", ""):
                            data = json.loads(await response.aread())
                            check_generation(data, budget=budget)
                            self._record_usage(data)
                            if self.provider_id == "ollama" and data.get("thinking") and callable(self._reasoning_sink):
                                guard.mark_output()
                                self._reasoning_sink(str(data["thinking"]))
                            piece = (data.get("response", "") if self.provider_id == "ollama" else
                                     data["choices"][0]["message"].get("content", ""))
                            if piece:
                                guard.mark_output()
                            yield piece
                            return
                        finished = False
                        async for line in response.aiter_lines():
                            if self.provider_id == "ollama":
                                if line.strip():
                                    data = json.loads(line)
                                    check_generation(data, budget=budget)
                                    if data.get("done"):
                                        self._record_usage(data)
                                    finished = finished or bool(data.get('done'))
                                    if data.get("thinking") and callable(self._reasoning_sink):
                                        guard.mark_output()
                                        self._reasoning_sink(str(data["thinking"]))
                                    piece = str(data.get("response") or "")
                                    if piece:
                                        guard.mark_output()
                                    yield piece
                            elif line.startswith("data:"):
                                raw = line[5:].strip()
                                if raw == "[DONE]":
                                    finished = True
                                    break
                                if raw:
                                    data = json.loads(raw)
                                    check_generation(data, budget=budget)
                                    if data.get("usage"):
                                        self._record_usage(data)
                                    choices = data.get("choices") or []
                                    if choices:
                                        finished = finished or bool(choices[0].get('finish_reason'))
                                        delta_obj = choices[0].get("delta") or {}
                                        r_piece = str(delta_obj.get("reasoning_content") or delta_obj.get("reasoning") or "")
                                        if r_piece and callable(self._reasoning_sink):
                                            guard.mark_output()
                                            self._reasoning_sink(r_piece)
                                        piece = str(delta_obj.get("content") or "")
                                        if piece:
                                            guard.mark_output()
                                        yield piece
                        if not finished:
                            raise LlmError('模型响应流提前结束，未收到完成标记，本次生成未完成。')
                        return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if await retry_budget.maybe_wait_retry(exc, on_retry=lambda *_: self._emit_phase("retrying")):
                        continue
                    if isinstance(exc, httpx.HTTPStatusError):
                        raise format_provider_error(exc, self.provider_id) from exc
                    raise

    def _supports_openai_reasoning_effort(self) -> bool:
        low_m = (self.model or "").lower()
        if self.provider_id == "openai" and any(low_m.startswith(p) for p in ("o1", "o3", "o4", "gpt-5", "codex")):
            return True
        if self.provider_id == "deepseek" and any(k in low_m for k in ("deepseek-flash", "deepseek-v4")):
            return True
        return False

    async def list_models(self) -> list[dict[str, Any]]:
        raise LlmError("Provider does not support listing models")

    async def _post_with_retry(self, url: str, payload: dict[str, Any],
                               headers: dict[str, str] | None = None,
                               timeout: float = JSON_TIMEOUT,
                               attempts: int = 3,
                               max_total_elapsed_s: float = 30.0) -> httpx.Response:
        """POST with bounded retry count AND total elapsed duration cap, reusing pooled HTTP client."""
        from ccode.runtime.retry import RetryPolicy, run_with_retry

        policy = RetryPolicy(
            max_retries=max(0, int(attempts) - 1),
            max_total_elapsed_s=max_total_elapsed_s,
            base_delay_s=0.6,
            max_delay_s=8.0,
        )
        async with client_session(url, timeout=timeout) as client:
            async def _do_post(_attempt: int) -> httpx.Response:
                response = await client.post(url, json=payload, headers=headers or {}, timeout=timeout)
                response.raise_for_status()
                self._emit_phase("waiting")
                return response

            try:
                return await run_with_retry(
                    _do_post,
                    policy=policy,
                    on_retry=lambda *_: self._emit_phase("retrying"),
                )
            except httpx.HTTPStatusError as error:
                raise format_provider_error(error, self.provider_id) from error
            except (httpx.TimeoutException, httpx.ConnectError, httpx.ReadError, httpx.RemoteProtocolError, httpx.WriteError) as error:
                raise LlmError(f"{PROVIDER_DEFAULTS.get(self.provider_id, {}).get('label', self.provider_id)} "
                               f"请求失败: {error}") from error

    @staticmethod
    def _extract_json(text: str) -> dict[str, Any]:
        """Extract JSON object from model output safely using JSONDecoder.raw_decode."""
        if not text or not text.strip():
            raise json.JSONDecodeError("Empty response", text, 0)
        fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
        if fenced:
            text = fenced.group(1)
        stripped = text.strip()
        try:
            val = json.loads(stripped)
            if isinstance(val, dict):
                return val
        except json.JSONDecodeError:
            pass
        decoder = json.JSONDecoder()
        for idx, ch in enumerate(text):
            if ch != "{":
                continue
            try:
                obj, _ = decoder.raw_decode(text, idx)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
        raise json.JSONDecodeError(f"Could not extract JSON from: {text[:200]}", text, 0)

    def _fallback_action(self) -> dict[str, Any]:
        """Safe action so a single bad model reply does not abort the whole run."""
        return {"tool": "http_request", "reason": "Default fallback", "path": "/", "method": "GET"}


# ---- Ollama Provider ----

class OllamaProvider(LLMProvider):
    """Local Ollama API: /api/generate endpoint."""

    @staticmethod
    async def loaded_window(base_url: str, model: str) -> int | None:
        """Resolve the runner window after cold load without re-probing the catalog."""
        from ccode.context_policy import record_limit

        url = base_url.rstrip("/")
        try:
            async with client_session(url) as client:
                response = await asyncio.wait_for(client.get(f"{url}/api/ps", timeout=0.5), 0.6)
            if response.status_code != 200:
                return None
            payload = response.json()
        except (httpx.HTTPError, asyncio.TimeoutError, ValueError):
            # Missing/older /ps must not turn a successful answer into an error.
            return None
        rows = payload.get("models") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return None
        names = {model} if ":" in model.rsplit("/", 1)[-1] else {model, model + ":latest"}
        for row in rows:
            if not isinstance(row, dict) or str(row.get("name") or row.get("model")) not in names:
                continue
            info = record_limit("ollama", model, {"context_length": row.get("context_length")},
                                "ollama/ps", url)
            if info:
                _OLLAMA_MODELS_CACHE.pop(url, None)
                return info["context_tokens"]
        return None

    async def complete_json(self, prompt: str) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": "15m",
            # Ask Ollama to constrain decoding to JSON — removes most parse failures.
            "format": "json",
            "options": {"temperature": 0.1, "num_predict": output_budget("tool")},
        }
        response = await self._post_with_retry(
            f"{self.base_url}/api/generate", payload, timeout=JSON_TIMEOUT)
        data = response.json()
        check_generation(data, "tool")
        self._record_usage(data)
        raw = data.get("response", "")
        try:
            return self._extract_json(raw)
        except json.JSONDecodeError:
            if not raw.strip():
                raise LlmError("Ollama returned empty JSON response")
            raise LlmError(f"Ollama returned invalid JSON: {raw[:400]}")

    async def complete_text(self, prompt: str) -> str:
        budget = self._effective_output_budget()
        payload: dict[str, Any] = {
            "model": self.model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.7, "num_predict": budget},
        }
        think_flag = self._ollama_think_param()
        if think_flag is not None:
            payload["think"] = think_flag
        try:
            response = await self._post_with_retry(
                f"{self.base_url}/api/generate", payload, timeout=TEXT_TIMEOUT)
        except LlmError as error:
            cause = error.__cause__
            if ("think" in payload and isinstance(cause, httpx.HTTPStatusError)
                    and self._think_unsupported_status(cause.response.status_code, cause.response.text)):
                payload.pop("think", None)
                response = await self._post_with_retry(
                    f"{self.base_url}/api/generate", payload, timeout=TEXT_TIMEOUT)
            else:
                raise
        data = response.json()
        check_generation(data, budget=budget)
        self._record_usage(data)
        return data.get("response", "").strip()

    def _normalize_ollama_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Attach native Ollama 'images': [base64, ...] on user messages carrying a MediaBundle."""
        from ccode.multimodal import OLLAMA_VISION_RE
        can_vision = bool(OLLAMA_VISION_RE.search(self.model or ""))
        out: list[dict[str, Any]] = []
        for m in messages:
            item = {k: v for k, v in m.items() if k not in {"_media_bundle", "_media_progress"}}
            bundle = m.get("_media_bundle")
            if bundle is not None and can_vision and hasattr(bundle, "all_visual_images"):
                imgs = [im.b64 for im in bundle.all_visual_images()[:8] if getattr(im, "b64", "")]
                if imgs:
                    item["images"] = imgs
            out.append(item)
        return out

    async def chat_tools(self, messages: list[dict[str, Any]],
                         tools: list[dict[str, Any]]) -> dict[str, Any]:
        """Native tool calling & multimodal vision through /api/chat."""
        mode = "tool" if tools else "text"
        budget = self._effective_output_budget(mode)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._normalize_ollama_messages(messages),
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.1 if tools else 0.7, "num_predict": budget},
        }
        if not tools and getattr(self, "desktop_json", False):
            # Dedicated planner client only. Keep normal chat/tool calls unchanged.
            payload["format"] = self.desktop_json
            payload["options"]["temperature"] = 0
        if tools:
            payload["tools"] = tools
        think_flag = self._ollama_think_param()
        if think_flag is not None:
            payload["think"] = think_flag
        try:
            response = await self._post_with_retry(
                f"{self.base_url}/api/chat", payload, timeout=TEXT_TIMEOUT)
        except LlmError as error:
            cause = error.__cause__
            if ("think" in payload and isinstance(cause, httpx.HTTPStatusError)
                    and self._think_unsupported_status(cause.response.status_code, cause.response.text)):
                payload.pop("think", None)
                response = await self._post_with_retry(
                    f"{self.base_url}/api/chat", payload, timeout=TEXT_TIMEOUT)
            else:
                raise
        data = response.json()
        check_generation(data, mode, budget=budget)
        self._record_usage(data)
        message = data.get("message") or {}
        out: dict[str, Any] = {
            "content": (message.get("content") or "").strip(),
            "tool_calls": message.get("tool_calls") or [],
        }
        if message.get("thinking"):
            out["reasoning_content"] = str(message["thinking"])
        return out

    async def stream_chat_tools(self, messages: list[dict[str, Any]],
                                tools: list[dict[str, Any]]):
        """Stream native tool-calling & multimodal vision turns through /api/chat."""
        from ccode.runtime.retry import RetryBudget, RetryPolicy, SideEffectGuard

        mode = "tool" if tools else "text"
        budget = self._effective_output_budget(mode)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._normalize_ollama_messages(messages),
            "stream": True,
            "keep_alive": "15m",
            "options": {"temperature": 0.1 if tools else 0.7, "num_predict": budget},
        }
        if tools:
            payload["tools"] = tools
        think_flag = self._ollama_think_param()
        if think_flag is not None:
            payload["think"] = think_flag
        guard = SideEffectGuard()
        retry_budget = RetryBudget(policy=RetryPolicy(max_retries=3, max_total_elapsed_s=30.0), guard=guard)
        retried_plain = False
        async with client_session(self.base_url, timeout=TEXT_TIMEOUT) as client:
            while True:
                try:
                    async with client.stream("POST", f"{self.base_url}/api/chat", json=payload, timeout=TEXT_TIMEOUT) as response:
                        if response.status_code >= 400:
                            raw_err = (await response.aread()).decode("utf-8", errors="ignore")
                            if not retried_plain and "think" in payload and self._think_unsupported_status(response.status_code, raw_err):
                                payload.pop("think", None)
                                retried_plain = True
                                continue
                            if response.status_code in RETRY_STATUS and retry_budget.can_retry_status(response.status_code):
                                if await retry_budget.wait_retry(on_retry=lambda *_: self._emit_phase("retrying")):
                                    continue
                            try:
                                response.raise_for_status()
                            except httpx.HTTPStatusError as error:
                                raise format_provider_error(error, self.provider_id) from error
                        self._emit_phase("waiting")
                        if "application/json" in response.headers.get("content-type", ""):
                            data = json.loads(await response.aread())
                            check_generation(data, "tool" if tools else "text")
                            self._record_usage(data)
                            message = data.get("message") or {}
                            chunk = {
                                "delta": (message.get("content") or ""),
                                "tool_calls": message.get("tool_calls") or [],
                                "done": True,
                            }
                            if message.get("thinking"):
                                chunk["reasoning_content"] = str(message["thinking"])
                            if chunk["delta"] or chunk["tool_calls"] or chunk.get("reasoning_content"):
                                guard.mark_output()
                            yield chunk
                            return
                        finished = False
                        async for line in response.aiter_lines():
                            if not line.strip():
                                continue
                            data = json.loads(line)
                            check_generation(data, "tool" if tools else "text")
                            if data.get("done"):
                                self._record_usage(data)
                            finished = finished or bool(data.get('done'))
                            message = data.get("message") or {}
                            out_chunk: dict[str, Any] = {
                                "delta": str(message.get("content") or ""),
                                "tool_calls": message.get("tool_calls") or [],
                                "done": bool(data.get("done")),
                            }
                            if message.get("thinking"):
                                out_chunk["reasoning_delta"] = str(message["thinking"])
                            if out_chunk["delta"] or out_chunk["tool_calls"] or out_chunk.get("reasoning_delta"):
                                guard.mark_output()
                            yield out_chunk
                        if not finished:
                            raise LlmError('模型工具响应流提前结束，未执行本次生成的工具调用。')
                        return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if await retry_budget.maybe_wait_retry(exc, on_retry=lambda *_: self._emit_phase("retrying")):
                        continue
                    if isinstance(exc, httpx.HTTPStatusError):
                        raise format_provider_error(exc, self.provider_id) from exc
                    raise

    async def list_models(self) -> list[dict[str, Any]]:
        from ccode.multimodal import OLLAMA_VISION_RE, get_ollama_vision_capability, set_ollama_vision_capability

        now = time.monotonic()
        if make_client is _DEFAULT_MAKE_CLIENT:
            cached = _OLLAMA_MODELS_CACHE.get(self.base_url)
            if cached and (now - cached[0]) <= 5.0:
                return list(cached[1])
        installed: list[dict[str, Any]] = []
        running: set[str] = set()
        from ccode.context_policy import record_capabilities, record_limit, routing_capabilities
        vision_map: dict[str, bool] = {}
        limits = {}
        async with client_session(self.base_url, timeout=8) as client:
            tags_task = client.get(f"{self.base_url}/api/tags", timeout=8)
            ps_task = client.get(f"{self.base_url}/api/ps", timeout=8)
            tags_res, ps_res = await asyncio.gather(tags_task, ps_task, return_exceptions=True)
            if isinstance(tags_res, Exception):
                if isinstance(tags_res, httpx.HTTPError):
                    raise LlmError(f"cannot reach Ollama: {tags_res}") from tags_res
                raise tags_res
            try:
                tags_res.raise_for_status()
                installed = tags_res.json().get("models", [])
            except httpx.HTTPError as error:
                raise LlmError(f"cannot reach Ollama: {error}") from error
            if not isinstance(ps_res, Exception) and ps_res.status_code == 200:
                running = {m.get("name") for m in ps_res.json().get("models", []) if m.get("name")}
                for row in ps_res.json().get("models", []):
                    name = row.get("name")
                    if name:
                        limits[name] = record_limit("ollama", name, row, "ollama/ps", self.base_url)

            # Probe Ollama /api/show capabilities (prioritizing active/running models; never skip just because /api/ps set limits)
            all_names = [str(item.get("name") or "") for item in installed if item.get("name")]
            cached_caps = routing_capabilities("ollama", all_names, self.base_url)
            prioritized = sorted(
                all_names,
                key=lambda n: (n != self.model, n not in running, n),
            )
            to_probe: list[str] = []
            for mname in prioritized:
                known = get_ollama_vision_capability(mname)
                if known is not None:
                    vision_map[mname] = known
                missing_caps = mname not in cached_caps
                if len(to_probe) < 32 and (known is None or not limits.get(mname) or missing_caps):
                    to_probe.append(mname)

            async def _probe_one(model_name: str) -> tuple[str, bool | None]:
                try:
                    resp = await client.post(f"{self.base_url}/api/show", json={"name": model_name}, timeout=2.5)
                    if resp.status_code == 200:
                        body = resp.json() or {}
                        if not limits.get(model_name):
                            limits[model_name] = record_limit("ollama", model_name, body, "ollama/show", self.base_url)
                        else:
                            # Keep runtime /api/ps context_length while still caching /api/show capabilities.
                            record_capabilities("ollama", model_name, body, self.base_url)
                        caps = body.get("capabilities")
                        if isinstance(caps, list):
                            return model_name, any(str(c).lower() == "vision" for c in caps)
                        details = body.get("details") or {}
                        fams = [str(f).lower() for f in (details.get("families") or [])]
                        if any("clip" in f or "mllama" in f or "vl" in f or "vision" in f for f in fams):
                            record_capabilities("ollama", model_name, {"supports_vision": True}, self.base_url)
                            return model_name, True
                except Exception:
                    pass
                return model_name, None

            if to_probe:
                probed_results = await asyncio.gather(*(_probe_one(n) for n in to_probe), return_exceptions=True)
                for res in probed_results:
                    if isinstance(res, tuple):
                        mname, cap = res
                        if cap is not None:
                            set_ollama_vision_capability(mname, cap)
                            vision_map[mname] = cap

        models = []
        for item in installed:
            mname = item.get("name")
            if not mname:
                continue
            has_vision = vision_map[mname] if mname in vision_map else bool(OLLAMA_VISION_RE.search(str(mname)))
            models.append({
                "name": mname,
                "running": mname in running,
                "size": item.get("size"),
                "modified_at": item.get("modified_at"),
                "vision": has_vision,
                **limits.get(mname, {}),
            })
        models.sort(key=lambda item: (not item["running"], item["name"]))
        if make_client is _DEFAULT_MAKE_CLIENT:
            _OLLAMA_MODELS_CACHE[self.base_url] = (now, models)
        return models


# ---- OpenAI-compatible Provider (OpenAI / Groq / DeepSeek / Custom) ----

class OpenAICompatProvider(LLMProvider):
    """Provider for any OpenAI-compatible chat completions API."""

    def __init__(self, model: str, base_url: str, api_key: str = "", provider_id: str = "openai", **kwargs: Any):
        clean_url = (base_url or "").strip().rstrip("/")
        for suffix in ("/chat/completions", "/completions", "/models"):
            if clean_url.lower().endswith(suffix):
                clean_url = clean_url[:-len(suffix)].rstrip("/")
                break
        super().__init__(model=model, base_url=clean_url, api_key=api_key, provider_id=provider_id, **kwargs)

    async def complete_json(self, prompt: str) -> dict[str, Any]:
        messages = [
            {"role": "system", "content": "You are a cybersecurity automation engine. Return ONLY valid JSON objects. No explanations, no markdown."},
            {"role": "user", "content": prompt},
        ]
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.1,
            **self._completion_limit("tool"),
        }
        # Constrained decoding when the endpoint supports it; silently fall back if not.
        if self.provider_id in {"openai", "groq", "deepseek"}:
            payload["response_format"] = {"type": "json_object"}
        try:
            response = await self._post_with_retry(
                f"{self.base_url}/chat/completions", payload, headers=self._headers(),
                timeout=JSON_TIMEOUT)
        except LlmError as error:
            cause = error.__cause__
            unsupported = (isinstance(cause, httpx.HTTPStatusError)
                           and cause.response.status_code in {400, 422}
                           and 'response_format' in cause.response.text.lower())
            if "response_format" not in payload or not unsupported:
                raise
            payload.pop("response_format", None)
            response = await self._post_with_retry(
                f"{self.base_url}/chat/completions", payload, headers=self._headers(),
                timeout=JSON_TIMEOUT)
        data = response.json()
        check_generation(data, "tool")
        self._record_usage(data)
        raw = data["choices"][0]["message"].get("content") or ""
        try:
            return self._extract_json(raw)
        except json.JSONDecodeError:
            if not raw.strip():
                raise LlmError("Model returned empty JSON response")
            raise LlmError(f"Model returned invalid JSON: {raw[:400]}")

    async def complete_text(self, prompt: str) -> str:
        messages = [
            {"role": "system", "content": "You are ccode, a professional penetration testing and SRC vulnerability scanner assistant. Be direct, technical, and focused on security. Give a concise evidence summary and answer; do not expose internal reasoning."},
            {"role": "user", "content": prompt},
        ]
        budget = self._effective_output_budget()
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.7,
            **self._completion_limit(),
        }
        try:
            response = await self._post_with_retry(
                f"{self.base_url}/chat/completions", payload, headers=self._headers(),
                timeout=TEXT_TIMEOUT)
        except LlmError as exc:
            clamped = self._clamp_max_tokens_from_error(payload, str(exc))
            if clamped is None:
                raise
            budget = clamped
            response = await self._post_with_retry(
                f"{self.base_url}/chat/completions", payload, headers=self._headers(),
                timeout=TEXT_TIMEOUT)
        data = response.json()
        check_generation(data, budget=budget)
        self._record_usage(data)
        return (data["choices"][0]["message"].get("content") or "").strip()

    def _normalize_openai_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Convert user messages carrying a MediaBundle into OpenAI multimodal content arrays (image_url)."""
        from ccode.multimodal import get_custom_vision_pref

        allow_vision = self.provider_id != "deepseek"
        if self.provider_id == "custom":
            allow_vision = bool(get_custom_vision_pref(self.base_url, self.model)["effective"])
        if not allow_vision and any(m.get("_media_bundle") is not None for m in messages):
            return self._flatten_multimodal_messages(messages)

        out: list[dict[str, Any]] = []
        for m in messages:
            item = {k: v for k, v in m.items() if k not in {"_media_bundle", "_media_progress"}}
            bundle = m.get("_media_bundle")
            if bundle is not None and allow_vision and hasattr(bundle, "all_visual_images"):
                visuals = bundle.all_visual_images()[:8]
                if visuals and isinstance(item.get("content"), str):
                    parts: list[dict[str, Any]] = [{"type": "text", "text": item["content"]}]
                    for im in visuals:
                        if getattr(im, "b64", ""):
                            lbl = getattr(im, "label", "")
                            if lbl:
                                prefix = "Video frame @ " if im.source_kind == "video_frame" else ""
                                parts.append({"type": "text", "text": f"[{prefix}{lbl}]"})
                            detail_val = getattr(im, "detail", None) or getattr(bundle, "detail", "auto") or "auto"
                            parts.append({
                                "type": "image_url",
                                "image_url": {"url": im.data_url, "detail": detail_val},
                            })
                    item["content"] = parts
            out.append(item)
        return out

    @staticmethod
    def _has_multimodal_parts(payload_messages: list[dict[str, Any]]) -> bool:
        for m in payload_messages:
            content = m.get("content")
            if isinstance(content, list) and any(isinstance(p, dict) and p.get("type") == "image_url" for p in content):
                return True
        return False

    @staticmethod
    def _strip_image_detail(payload_messages: list[dict[str, Any]]) -> bool:
        stripped = False
        for m in payload_messages:
            content = m.get("content")
            if not isinstance(content, list):
                continue
            for part in content:
                if isinstance(part, dict) and part.get("type") == "image_url":
                    iu = part.get("image_url")
                    if isinstance(iu, dict) and "detail" in iu:
                        iu.pop("detail", None)
                        stripped = True
        return stripped

    @staticmethod
    def _is_multimodal_rejected(status_code: int, raw_err: str) -> bool:
        if status_code not in {400, 422}:
            return False
        return bool(re.search(
            r"image_url|image\s*(?:input|content|format|not\s+support|unsupport)|"
            r"does\s+not\s+support\s+(?:image|vision|multimodal)|"
            r"vision\s+not\s+supported|multimodal|invalid\s+(?:content|message\s+content)|"
            r"content\b.{0,40}(?:must\s+be\s+a?\s*string|expected\s+a?\s*string|string\s+type)|"
            r"不支持图片|不支持图像|不支持多模态|仅支持文本",
            raw_err or "",
            re.IGNORECASE,
        ))

    def _flatten_multimodal_messages(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Downgrade multimodal user messages to plain text + local OCR/metadata if a custom API rejects image_url."""
        from ccode.multimodal import build_fallback_media_context
        out: list[dict[str, Any]] = []
        for m in messages:
            item = {k: v for k, v in m.items() if k != "_media_bundle"}
            bundle = m.get("_media_bundle")
            if bundle is not None and getattr(bundle, "has_media", False):
                fallback = build_fallback_media_context(bundle)
                note = (
                    f"[注：当前接口模型 {self.model} 不支持 image_url 视觉直传，已自动回退本机 OCR 与媒体元数据分析。"
                    "如需原生像素识图，请切换支持视觉的模型（如 glm-4v-plus / qwen-vl / gpt-4o / gemini-2.5-flash）。]\n"
                )
                base_text = str(item.get("content") or "")
                item["content"] = (base_text + "\n\n" + note + fallback).strip()
            out.append(item)
        return out

    async def chat_tools(self, messages: list[dict[str, Any]],
                         tools: list[dict[str, Any]]) -> dict[str, Any]:
        """Native tool calling & multimodal vision through OpenAI-compatible /chat/completions."""
        mode = "tool" if tools else "text"
        budget = self._effective_output_budget(mode)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._normalize_openai_messages(messages),
            "temperature": 0.1 if tools else 0.7,
            **self._completion_limit(mode),
        }
        if tools:
            payload["tools"] = tools
        flattened_vision = False
        response = None
        for retry_attempt in range(4):
            try:
                response = await self._post_with_retry(
                    f"{self.base_url}/chat/completions", payload, headers=self._headers(),
                    timeout=TEXT_TIMEOUT)
                break
            except LlmError as exc:
                if retry_attempt >= 3:
                    raise
                clamped = self._clamp_max_tokens_from_error(payload, str(exc))
                if clamped is not None:
                    budget = clamped
                    continue
                cause = exc.__cause__
                status = cause.response.status_code if isinstance(cause, httpx.HTTPStatusError) else 0
                raw_err = cause.response.text if isinstance(cause, httpx.HTTPStatusError) else str(exc)
                if status in {400, 422} and self._strip_image_detail(payload["messages"]):
                    continue
                if not flattened_vision and self._has_multimodal_parts(payload["messages"]) and self._is_multimodal_rejected(status, raw_err):
                    if self.provider_id == "custom":
                        from ccode.multimodal import record_custom_vision_outcome
                        record_custom_vision_outcome(self.base_url, self.model, False)
                    payload["messages"] = self._flatten_multimodal_messages(messages)
                    flattened_vision = True
                    continue
                raise
        assert response is not None
        if self.provider_id == "custom" and not flattened_vision and self._has_multimodal_parts(payload["messages"]):
            from ccode.multimodal import record_custom_vision_outcome
            record_custom_vision_outcome(self.base_url, self.model, True)
        data = response.json()
        check_generation(data, mode, budget=budget)
        self._record_usage(data)
        message = (data.get("choices") or [{}])[0].get("message") or {}
        out: dict[str, Any] = {
            "content": (message.get("content") or "").strip(),
            "tool_calls": message.get("tool_calls") or [],
        }
        from ccode.chat_support import normalize_tool_message
        normalize_tool_message(out, tools)
        if message.get("reasoning_content"):
            out["reasoning_content"] = message["reasoning_content"]
        return out

    async def stream_chat_tools(self, messages: list[dict[str, Any]],
                                tools: list[dict[str, Any]]):
        """Stream native tool-calling & multimodal vision turns through OpenAI-compatible /chat/completions."""
        from ccode.runtime.retry import RetryBudget, RetryPolicy, SideEffectGuard

        mode = "tool" if tools else "text"
        budget = self._effective_output_budget(mode)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._normalize_openai_messages(messages),
            "stream": True,
            "temperature": 0.1 if tools else 0.7,
            **self._completion_limit(mode),
        }
        if self.provider_id == "openai":
            payload["stream_options"] = {"include_usage": True}
        if self._supports_openai_reasoning_effort():
            payload["reasoning_effort"] = self.reasoning_effort
        if tools:
            payload["tools"] = tools
        endpoint = f"{self.base_url}/chat/completions"
        flattened_vision = False
        guard = SideEffectGuard()
        retry_budget = RetryBudget(policy=RetryPolicy(max_retries=3, max_total_elapsed_s=30.0), guard=guard)
        compat_attempts = 0
        async with client_session(endpoint, timeout=TEXT_TIMEOUT) as client:
            while True:
                try:
                    async with client.stream("POST", endpoint, json=payload, headers=self._headers(), timeout=TEXT_TIMEOUT) as response:
                        if response.status_code >= 400:
                            raw_err = (await response.aread()).decode("utf-8", errors="ignore")
                            if compat_attempts < 3 and "reasoning_effort" in payload and response.status_code in {400, 422}:
                                payload.pop("reasoning_effort", None)
                                compat_attempts += 1
                                continue
                            if compat_attempts < 3 and response.status_code in {400, 422}:
                                clamped = self._clamp_max_tokens_from_error(payload, raw_err)
                                if clamped is not None:
                                    budget = clamped
                                    compat_attempts += 1
                                    continue
                                if self._strip_image_detail(payload["messages"]):
                                    compat_attempts += 1
                                    continue
                                if not flattened_vision and self._has_multimodal_parts(payload["messages"]) and self._is_multimodal_rejected(response.status_code, raw_err):
                                    if self.provider_id == "custom":
                                        from ccode.multimodal import record_custom_vision_outcome
                                        record_custom_vision_outcome(self.base_url, self.model, False)
                                    payload["messages"] = self._flatten_multimodal_messages(messages)
                                    flattened_vision = True
                                    compat_attempts += 1
                                    continue
                            if response.status_code in RETRY_STATUS and retry_budget.can_retry_status(response.status_code):
                                if await retry_budget.wait_retry(on_retry=lambda *_: self._emit_phase("retrying")):
                                    continue
                            try:
                                response.raise_for_status()
                            except httpx.HTTPStatusError as error:
                                raise format_provider_error(error, self.provider_id) from error
                        self._emit_phase("waiting")
                        if self.provider_id == "custom" and not flattened_vision and self._has_multimodal_parts(payload["messages"]):
                            from ccode.multimodal import record_custom_vision_outcome
                            record_custom_vision_outcome(self.base_url, self.model, True)
                        if "application/json" in response.headers.get("content-type", ""):
                            data = json.loads(await response.aread())
                            check_generation(data, mode, budget=budget)
                            self._record_usage(data)
                            message = (data.get("choices") or [{}])[0].get("message") or {}
                            chunk: dict[str, Any] = {
                                "delta": (message.get("content") or ""),
                                "tool_calls": message.get("tool_calls") or [],
                                "done": True,
                            }
                            if message.get("reasoning_content"):
                                chunk["reasoning_content"] = message["reasoning_content"]
                            from ccode.chat_support import normalize_tool_message
                            normalize_tool_message(chunk, tools, "delta")
                            if chunk["delta"] or chunk["tool_calls"] or chunk.get("reasoning_content"):
                                guard.mark_output()
                            yield chunk
                            return
                        from ccode.chat_support import _protocol_offset, normalize_tool_message
                        held = ""
                        prefix = []
                        finished = False
                        pending_calls: dict[int, dict[str, Any]] = {}
                        reasoning_parts: list[str] = []
                        async for line in response.aiter_lines():
                            if not line.startswith("data:"):
                                continue
                            raw = line[5:].strip()
                            if raw == "[DONE]":
                                finished = True
                                break
                            if not raw:
                                continue
                            data = json.loads(raw)
                            check_generation(data, mode, budget=budget)
                            if data.get("usage"):
                                self._record_usage(data)
                            choices = data.get("choices") or []
                            if not choices:
                                continue
                            choice = choices[0]
                            if choice.get("finish_reason"):
                                finished = True
                            delta = choice.get("delta") or {}
                            r_piece = str(delta.get("reasoning_content") or delta.get("reasoning") or "")
                            if r_piece:
                                reasoning_parts.append(r_piece)
                                guard.mark_output()
                                yield {"delta": "", "reasoning_delta": r_piece, "tool_calls": [], "done": False}
                            for tc in delta.get("tool_calls") or []:
                                guard.mark_output()
                                idx = int(tc.get("index", len(pending_calls)))
                                slot = pending_calls.setdefault(idx, {
                                    "id": tc.get("id") or "",
                                    "type": tc.get("type") or "function",
                                    "function": {"name": "", "arguments": ""},
                                })
                                if tc.get("id"):
                                    slot["id"] = tc["id"]
                                fn = tc.get("function") or {}
                                if fn.get("name"):
                                    slot["function"]["name"] += str(fn["name"])
                                if fn.get("arguments"):
                                    slot["function"]["arguments"] += str(fn["arguments"])
                            content_piece = str(delta.get("content") or "")
                            if content_piece:
                                held += content_piece
                                cut = _protocol_offset(held, streaming=True)
                                if cut:
                                    prefix.append(held[:cut])
                                    guard.mark_output()
                                    yield {"delta": held[:cut], "tool_calls": [], "done": False}
                                    held = held[cut:]
                        if not finished:
                            raise LlmError('模型工具响应流提前结束，未执行本次生成的工具调用。')
                        final_calls = [pending_calls[i] for i in sorted(pending_calls)] if pending_calls else []
                        final_chunk: dict[str, Any] = {"delta": "", "tool_calls": final_calls, "done": True}
                        if held:
                            final_chunk["delta"] = held
                            normalize_tool_message(final_chunk, [] if "`" in "".join(prefix) or "<think" in "".join(prefix) else tools, "delta")
                        if reasoning_parts:
                            final_chunk["reasoning_content"] = "".join(reasoning_parts)
                        if final_chunk["delta"] or final_chunk["tool_calls"] or final_chunk.get("reasoning_content"):
                            guard.mark_output()
                        yield final_chunk
                        return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if await retry_budget.maybe_wait_retry(exc, on_retry=lambda *_: self._emit_phase("retrying")):
                        continue
                    if isinstance(exc, httpx.HTTPStatusError):
                        raise format_provider_error(exc, self.provider_id) from exc
                    raise

    @staticmethod
    def _extract_model_names(payload: Any, metadata=None) -> list[str]:
        candidates: Any = []
        if isinstance(payload, list):
            candidates = payload
        elif isinstance(payload, dict):
            for key in ("data", "models", "items", "list", "result"):
                val = payload.get(key)
                if isinstance(val, list):
                    candidates = val
                    break
                if isinstance(val, dict):
                    for nested in ("models", "data", "list", "items"):
                        if isinstance(val.get(nested), list):
                            candidates = val[nested]
                            break
                    if candidates:
                        break
        names: list[str] = []
        seen: set[str] = set()
        for item in candidates:
            raw_name = ""
            if isinstance(item, str):
                raw_name = item.strip()
            elif isinstance(item, dict):
                for field in ("id", "model", "name", "slug", "model_id"):
                    val = item.get(field)
                    if isinstance(val, str) and val.strip():
                        raw_name = val.strip()
                        break
            if raw_name and raw_name not in seen:
                if metadata is not None and isinstance(item, dict):
                    metadata[raw_name] = item
                seen.add(raw_name)
                names.append(raw_name)
        names.sort()
        return names

    @staticmethod
    def _extract_error_detail(response: httpx.Response) -> str:
        try:
            body = response.json()
            if isinstance(body, dict):
                err = body.get("error")
                if isinstance(err, dict):
                    msg = str(err.get("message") or err.get("detail") or "").strip()
                    if msg:
                        return msg[:140]
                elif isinstance(err, str) and err.strip():
                    return err.strip()[:140]
                for key in ("message", "detail", "msg"):
                    val = body.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip()[:140]
        except Exception:
            pass
        return ""

    async def list_models(self) -> list[dict[str, Any]]:
        if not self.base_url:
            raise LlmError("请先填写接口地址（例如 https://token.sensenova.cn/v1）")
        urls = [f"{self.base_url}/models"]
        if not self.base_url.lower().endswith("/v1"):
            urls.append(f"{self.base_url}/v1/models")

        deadline = time.monotonic() + 9.5
        timeout = httpx.Timeout(connect=4.0, read=6.0, write=4.0, pool=4.0)

        async def _fetch_once(trust_env: bool) -> tuple[list[dict[str, Any]] | None, int | None, str]:
            last_status: int | None = None
            last_detail = ""
            # Use a fresh client so changes to OS/Clash/v2rayN proxy settings take effect immediately.
            client_kwargs: dict[str, Any] = {"follow_redirects": True}
            if make_client is _DEFAULT_MAKE_CLIENT:
                client_kwargs["trust_env"] = trust_env
            async with make_client(self.base_url, timeout=timeout, **client_kwargs) as client:
                for idx, url in enumerate(urls):
                    response = await client.get(url, headers=self._headers(), timeout=timeout)
                    if response.status_code in (404, 405) and idx + 1 < len(urls):
                        last_status = response.status_code
                        last_detail = self._extract_error_detail(response)
                        continue
                    if response.status_code >= 400:
                        last_status = response.status_code
                        last_detail = self._extract_error_detail(response)
                        return None, last_status, last_detail
                    from ccode.context_policy import record_limit
                    metadata = {}
                    names = self._extract_model_names(response.json(), metadata)
                    return [{"name": n, "running": False, **record_limit(
                        self.provider_id, n, metadata.get(n), "models", self.base_url
                    )} for n in names], response.status_code, ""
            return None, last_status, last_detail

        want_env = not is_loopback_url(self.base_url)
        modes = [True, False] if (want_env and make_client is _DEFAULT_MAKE_CLIENT) else [want_env]
        last_status: int | None = None
        last_detail = ""
        last_exc: Exception | None = None
        for idx, use_env in enumerate(modes):
            try:
                models, status_code, detail = await asyncio.wait_for(
                    _fetch_once(use_env), timeout=max(0, deadline - time.monotonic()))
                if models is not None:
                    return models
                # Retry direct when an active local proxy returns 502/503/504 for a domestic API.
                if status_code in (502, 503, 504) and idx + 1 < len(modes):
                    last_status, last_detail = status_code, detail
                    continue
                last_status, last_detail = status_code, detail
                break
            except (httpx.ProxyError, httpx.ConnectError, httpx.ConnectTimeout, ImportError) as exc:
                last_exc = exc
                if idx + 1 < len(modes):
                    continue
            except (asyncio.TimeoutError, httpx.TimeoutException) as exc:
                raise LlmError("拉取模型列表超时，请检查网络连接或接口地址。") from exc
            except httpx.HTTPError as exc:
                raise LlmError(f"无法连接接口地址：{type(exc).__name__}") from exc
            except (ValueError, TypeError) as exc:
                raise LlmError("接口返回了非 JSON 模型列表，请直接手动输入模型名称。") from exc

        if last_status is None and last_exc is not None:
            raise LlmError(f"无法连接接口地址：{type(last_exc).__name__}") from last_exc

        suffix = f"（{last_detail}）" if last_detail else ""
        if last_status in (401, 403):
            raise LlmError(f"鉴权失败（HTTP {last_status}），请检查 API Key 是否正确{suffix}")
        if last_status in (404, 405):
            raise LlmError(f"该接口未开放 /models 模型列表（HTTP {last_status}），请直接手动输入模型名称即可使用{suffix}")
        raise LlmError(f"拉取模型列表失败（HTTP {last_status}）{suffix}")

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers


# ---- Native Google Gemini Provider (Multimodal Images + Native Video via inline_data & Files API) ----

def _sanitize_gemini_schema(schema: Any) -> Any:
    """Strip JSON Schema keys Gemini functionDeclarations rejects (e.g. additionalProperties)."""
    if isinstance(schema, list):
        return [_sanitize_gemini_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k in {"additionalProperties", "$schema", "default", "minItems", "maxItems", "minLength", "maxLength", "minimum", "maximum"}:
            continue
        out[k] = _sanitize_gemini_schema(v)
    return out


class GeminiProvider(LLMProvider):
    """Native Google Gemini API client supporting inline images, Files API native video, streaming & tool calls."""

    def __init__(self, model: str, base_url: str = "https://generativelanguage.googleapis.com",
                 api_key: str = "", provider_id: str = "gemini", **kwargs: Any):
        clean = (base_url or "https://generativelanguage.googleapis.com").strip().rstrip("/")
        if clean.endswith("/v1beta"):
            clean = clean[:-7]
        super().__init__(model=model, base_url=clean, api_key=api_key, provider_id=provider_id, **kwargs)

    def _model_path(self) -> str:
        m = (self.model or "gemini-2.5-flash").strip()
        return m if m.startswith("models/") else f"models/{m}"

    def _record_gemini_usage(self, data: dict[str, Any]) -> None:
        meta = data.get("usageMetadata")
        if not isinstance(meta, dict):
            return
        pt = int(meta.get("promptTokenCount") or 0)
        ct = int(meta.get("candidatesTokenCount") or 0)
        cached = int(meta.get("cachedContentTokenCount") or 0)
        self.usage["prompt_tokens"] = self.usage.get("prompt_tokens", 0) + pt
        self.usage["completion_tokens"] = self.usage.get("completion_tokens", 0) + ct
        self.usage["total_tokens"] = self.usage.get("total_tokens", 0) + pt + ct
        if cached:
            self.usage["cached_tokens"] = self.usage.get("cached_tokens", 0) + cached

    async def _build_gemini_payload(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        *,
        temperature: float = 0.7,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        from ccode.multimodal import gemini_prepare_media_part

        sys_parts: list[str] = []
        contents: list[dict[str, Any]] = []

        for m in messages:
            role = str(m.get("role") or "user")
            if role == "system":
                txt = str(m.get("content") or "").strip()
                if txt:
                    sys_parts.append(txt)
                continue

            if role == "tool":
                fn_name = str(m.get("name") or "tool")
                parts = [{"functionResponse": {"name": fn_name, "response": {"output": str(m.get("content") or "")}}}]
                contents.append({"role": "user", "parts": parts})
                continue

            gem_role = "model" if role == "assistant" else "user"
            parts = []
            bundle = m.get("_media_bundle")
            progress_cb = m.get("_media_progress")
            if bundle is not None and gem_role == "user":
                for im in getattr(bundle, "images", [])[:8]:
                    if getattr(im, "b64", ""):
                        if getattr(im, "label", ""):
                            parts.append({"text": f"[{im.filename} · {im.label}]"})
                        parts.append({"inline_data": {"mime_type": im.mime_type, "data": im.b64}})
                for vid in getattr(bundle, "videos", [])[:2]:
                    if getattr(vid, "path", None) and vid.path.is_file():
                        vid_part = await gemini_prepare_media_part(
                            vid.path,
                            mime_type=vid.mime_type,
                            api_key=self.api_key,
                            base_url=self.base_url,
                            sha256=getattr(vid, "sha256", ""),
                            on_progress=progress_cb,
                        )
                        parts.append(vid_part)
                for aud in getattr(bundle, "audios", [])[:2]:
                    if getattr(aud, "path", None) and aud.path.is_file():
                        aud_part = await gemini_prepare_media_part(
                            aud.path,
                            mime_type=aud.mime_type,
                            api_key=self.api_key,
                            base_url=self.base_url,
                            sha256=getattr(aud, "sha256", ""),
                            on_progress=progress_cb,
                        )
                        parts.append(aud_part)

            txt = str(m.get("content") or "")
            if txt:
                parts.append({"text": txt})

            for tc in (m.get("tool_calls") or []):
                fn = tc.get("function") if isinstance(tc, dict) else None
                if isinstance(fn, dict) and fn.get("name"):
                    raw_args = fn.get("arguments") or {}
                    if isinstance(raw_args, str):
                        try:
                            raw_args = json.loads(raw_args)
                        except ValueError:
                            raw_args = {}
                    parts.append({"functionCall": {"name": str(fn["name"]), "args": raw_args if isinstance(raw_args, dict) else {}}})

            if not parts:
                continue
            if contents and contents[-1]["role"] == gem_role:
                contents[-1]["parts"].extend(parts)
            else:
                contents.append({"role": gem_role, "parts": parts})

        if not contents:
            contents = [{"role": "user", "parts": [{"text": "Hello"}]}]

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {
                "temperature": temperature,
                **({"maxOutputTokens": max_tokens} if max_tokens else {}),
            },
        }
        if sys_parts:
            payload["system_instruction"] = {"parts": [{"text": "\n\n".join(sys_parts)}]}
        if tools:
            decls = []
            for t in tools:
                fn = (t or {}).get("function")
                if not isinstance(fn, dict) or not fn.get("name"):
                    continue
                decl: dict[str, Any] = {
                    "name": str(fn["name"]),
                    "description": str(fn.get("description") or "")[:600],
                }
                params = fn.get("parameters")
                if isinstance(params, dict) and params.get("properties"):
                    decl["parameters"] = _sanitize_gemini_schema(params)
                decls.append(decl)
            if decls:
                payload["tools"] = [{"functionDeclarations": decls}]
        return payload

    @staticmethod
    def _extract_gemini_parts(data: dict[str, Any]) -> tuple[str, str, list[dict[str, Any]]]:
        text_out: list[str] = []
        thought_out: list[str] = []
        calls: list[dict[str, Any]] = []
        cands = data.get("candidates") or []
        if not cands:
            return "", "", []
        parts = ((cands[0].get("content") or {}).get("parts")) or []
        for idx, part in enumerate(parts):
            if not isinstance(part, dict):
                continue
            if part.get("thought") and part.get("text"):
                thought_out.append(str(part["text"]))
            elif part.get("text"):
                text_out.append(str(part["text"]))
            elif isinstance(part.get("functionCall"), dict):
                fc = part["functionCall"]
                calls.append({
                    "id": f"gem_{idx}_{int(time.time() * 1000)}",
                    "type": "function",
                    "function": {
                        "name": str(fc.get("name") or ""),
                        "arguments": json.dumps(fc.get("args") or {}, ensure_ascii=False),
                    },
                })
        return "".join(text_out), "".join(thought_out), calls

    async def complete_json(self, prompt: str) -> dict[str, Any]:
        payload = await self._build_gemini_payload(
            [
                {"role": "system", "content": "Return ONLY a valid JSON object. No markdown fences."},
                {"role": "user", "content": prompt},
            ],
            temperature=0.1,
            max_tokens=self._effective_output_budget("tool"),
        )
        payload["generationConfig"]["responseMimeType"] = "application/json"
        url = f"{self.base_url}/v1beta/{self._model_path()}:generateContent?key={self.api_key}"
        response = await self._post_with_retry(url, payload, headers={"Content-Type": "application/json"}, timeout=JSON_TIMEOUT)
        data = response.json()
        self._record_gemini_usage(data)
        raw, _, _ = self._extract_gemini_parts(data)
        return self._extract_json(raw)

    async def complete_text(self, prompt: str) -> str:
        res = await self.chat_tools([{"role": "user", "content": prompt}], [])
        return str(res.get("content") or "").strip()

    async def stream_text(self, prompt: str):
        async for ch in self.stream_chat_tools([{"role": "user", "content": prompt}], []):
            if ch.get("reasoning_delta") and self._reasoning_sink:
                try:
                    self._reasoning_sink(str(ch["reasoning_delta"]))
                except Exception:
                    pass
            if ch.get("delta"):
                yield str(ch["delta"])

    async def chat_tools(self, messages: list[dict[str, Any]],
                         tools: list[dict[str, Any]]) -> dict[str, Any]:
        mode = "tool" if tools else "text"
        payload = await self._build_gemini_payload(
            messages, tools, temperature=0.1 if tools else 0.7, max_tokens=self._effective_output_budget(mode),
        )
        url = f"{self.base_url}/v1beta/{self._model_path()}:generateContent?key={self.api_key}"
        response = await self._post_with_retry(url, payload, headers={"Content-Type": "application/json"}, timeout=TEXT_TIMEOUT)
        data = response.json()
        self._record_gemini_usage(data)
        txt, thought, calls = self._extract_gemini_parts(data)
        out: dict[str, Any] = {"content": txt.strip(), "tool_calls": calls}
        if thought.strip():
            out["reasoning_content"] = thought.strip()
        return out

    async def stream_chat_tools(self, messages: list[dict[str, Any]],
                                tools: list[dict[str, Any]]):
        from ccode.runtime.retry import RetryBudget, RetryPolicy, SideEffectGuard

        mode = "tool" if tools else "text"
        payload = await self._build_gemini_payload(
            messages, tools, temperature=0.1 if tools else 0.7, max_tokens=self._effective_output_budget(mode),
        )
        url = f"{self.base_url}/v1beta/{self._model_path()}:streamGenerateContent?alt=sse&key={self.api_key}"
        guard = SideEffectGuard()
        retry_budget = RetryBudget(policy=RetryPolicy(max_retries=3, max_total_elapsed_s=30.0), guard=guard)
        async with client_session(url, timeout=TEXT_TIMEOUT) as client:
            while True:
                try:
                    async with client.stream("POST", url, json=payload, headers={"Content-Type": "application/json"}, timeout=TEXT_TIMEOUT) as response:
                        if response.status_code >= 400:
                            if response.status_code in RETRY_STATUS and retry_budget.can_retry_status(response.status_code):
                                await response.aread()
                                if await retry_budget.wait_retry(on_retry=lambda *_: self._emit_phase("retrying")):
                                    continue
                            try:
                                response.raise_for_status()
                            except httpx.HTTPStatusError as error:
                                raise format_provider_error(error, self.provider_id) from error
                        self._emit_phase("waiting")
                        all_calls: list[dict[str, Any]] = []
                        async for line in response.aiter_lines():
                            if not line or not line.startswith("data:"):
                                continue
                            raw = line[5:].strip()
                            if not raw or raw == "[DONE]":
                                continue
                            try:
                                data = json.loads(raw)
                            except ValueError:
                                continue
                            self._record_gemini_usage(data)
                            txt, thought, calls = self._extract_gemini_parts(data)
                            if calls:
                                guard.mark_output()
                                all_calls.extend(calls)
                            if txt or thought:
                                guard.mark_output()
                                chunk: dict[str, Any] = {"delta": txt, "tool_calls": [], "done": False}
                                if thought:
                                    chunk["reasoning_delta"] = thought
                                yield chunk
                        if all_calls:
                            guard.mark_output()
                        yield {"delta": "", "tool_calls": all_calls, "done": True}
                        return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if await retry_budget.maybe_wait_retry(exc, on_retry=lambda *_: self._emit_phase("retrying")):
                        continue
                    if isinstance(exc, httpx.HTTPStatusError):
                        raise format_provider_error(exc, self.provider_id) from exc
                    raise

    async def list_models(self) -> list[dict[str, Any]]:
        if not self.api_key:
            return [{"name": m, "running": False} for m in CLOUD_MODELS["gemini"]]
        url = f"{self.base_url}/v1beta/models?key={self.api_key}"
        try:
            async with client_session(url, timeout=12) as client:
                resp = await client.get(url, timeout=12)
                resp.raise_for_status()
                items = (resp.json() or {}).get("models") or []
                from ccode.context_policy import record_limit
                limits = {}
                names: list[str] = []
                for it in items:
                    methods = it.get("supportedGenerationMethods") or []
                    raw_name = str(it.get("name") or "")
                    short = raw_name.split("/", 1)[-1] if "/" in raw_name else raw_name
                    if "generateContent" in methods and short.startswith("gemini"):
                        names.append(short)
                        limits[short] = record_limit("gemini", short, it, "gemini/inputTokenLimit")
                if names:
                    seen: set[str] = set()
                    ordered = [m for m in CLOUD_MODELS["gemini"] if m in names] + [m for m in names if m not in CLOUD_MODELS["gemini"]]
                    return [{"name": m, "running": False, **limits.get(m, {})}
                            for m in ordered if not (m in seen or seen.add(m))][:40]
        except Exception:
            pass
        return [{"name": m, "running": False} for m in CLOUD_MODELS["gemini"]]


# ---- Factory ----

def create_llm(
    provider: str = "ollama",
    model: str = "",
    api_key: str = "",
    base_url: str = "",
) -> LLMProvider:
    """Create an LLM provider instance.

    Args:
        provider: one of 'ollama', 'openai', 'gemini', 'groq', 'deepseek', 'custom'
        model: model name (uses default if empty)
        api_key: API key (reads from env if empty)
        base_url: override base URL (uses default if empty)
    """
    cfg = PROVIDER_DEFAULTS.get(provider, PROVIDER_DEFAULTS["ollama"])
    if not model:
        model = cfg["default_model"]
    if not base_url:
        base_url = cfg["base_url"]
    if not api_key and provider != "ollama":
        api_key = _get_saved_api_key(provider)
    if not api_key and cfg.get("needs_key"):
        api_key = os.environ.get(cfg.get("env_key", ""), "")

    if provider == "ollama":
        return OllamaProvider(model=model, base_url=base_url, provider_id="ollama")
    if provider == "gemini":
        return GeminiProvider(model=model, base_url=base_url, api_key=api_key, provider_id="gemini")
    return OpenAICompatProvider(model=model, base_url=base_url, api_key=api_key, provider_id=provider)


def get_available_providers() -> list[dict[str, Any]]:
    """Return list of available providers with their metadata."""
    result = []
    for pid, cfg in PROVIDER_DEFAULTS.items():
        has_key = True
        if cfg.get("needs_key"):
            env_key = cfg.get("env_key", "")
            has_key = bool(_get_saved_api_key(pid) or (os.environ.get(env_key, "") if env_key else False))
        result.append({
            "id": pid,
            "label": cfg["label"],
            "default_model": cfg["default_model"],
            "needs_key": cfg["needs_key"],
            "has_key": has_key,
        })
    return result
