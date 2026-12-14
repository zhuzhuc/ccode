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


def _get_pooled_client(trust_env: bool) -> httpx.AsyncClient:
    try:
        loop_id = id(asyncio.get_running_loop())
    except RuntimeError:
        loop_id = 0
    key = (trust_env, loop_id)
    client = _POOLED_CLIENTS.get(key)
    if client is None or client.is_closed:
        try:
            client = httpx.AsyncClient(
                trust_env=trust_env,
                limits=httpx.Limits(max_keepalive_connections=20, max_connections=64),
            )
        except ImportError:
            if not trust_env:
                raise
            client = httpx.AsyncClient(
                trust_env=False,
                limits=httpx.Limits(max_keepalive_connections=20, max_connections=64),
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
        "default_model": "gpt-4o-mini",
        "needs_key": True,
        "env_key": "OPENAI_API_KEY",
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
    "openai":   ["gpt-4o", "gpt-4o-mini", "gpt-4.1", "o3-mini", "gpt-4-turbo"],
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
        self.usage = {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "cached_tokens": 0,
            "eval_duration_ns": 0,
            "prompt_eval_duration_ns": 0,
        }

    def set_reasoning_sink(self, sink) -> None:
        self._reasoning_sink = sink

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
        async with client_session(endpoint, timeout=TEXT_TIMEOUT) as client:
            for retry_attempt in range(3):
                async with client.stream("POST", endpoint, json=payload, headers=headers, timeout=TEXT_TIMEOUT) as response:
                    if response.status_code >= 400:
                        raw_err = (await response.aread()).decode("utf-8", errors="ignore")
                        if retry_attempt < 2 and self.provider_id == "ollama" and "think" in payload and self._think_unsupported_status(response.status_code, raw_err):
                            payload.pop("think", None)
                            continue
                        if retry_attempt < 2 and "reasoning_effort" in payload and response.status_code in {400, 422}:
                            payload.pop("reasoning_effort", None)
                            continue
                        if retry_attempt < 2 and self.provider_id != "ollama" and response.status_code in {400, 422}:
                            clamped = self._clamp_max_tokens_from_error(payload, raw_err)
                            if clamped is not None:
                                budget = clamped
                                continue
                        try:
                            response.raise_for_status()
                        except httpx.HTTPStatusError as error:
                            raise format_provider_error(error, self.provider_id) from error
                    # Some compatibility servers ignore stream=true and return JSON.
                    if "application/json" in response.headers.get("content-type", ""):
                        data = json.loads(await response.aread())
                        check_generation(data, budget=budget)
                        self._record_usage(data)
                        if self.provider_id == "ollama" and data.get("thinking") and callable(self._reasoning_sink):
                            self._reasoning_sink(str(data["thinking"]))
                        yield (data.get("response", "") if self.provider_id == "ollama" else
                               data["choices"][0]["message"].get("content", ""))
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
                                    self._reasoning_sink(str(data["thinking"]))
                                yield str(data.get("response") or "")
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
                                        self._reasoning_sink(r_piece)
                                    yield str(delta_obj.get("content") or "")
                    if not finished:
                        raise LlmError('模型响应流提前结束，未收到完成标记，本次生成未完成。')
                    return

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
                               attempts: int = 3) -> httpx.Response:
        """POST with bounded exponential backoff on transient failures, reusing pooled HTTP client."""
        last_error: Exception | None = None
        async with client_session(url, timeout=timeout) as client:
            for attempt in range(attempts):
                try:
                    response = await client.post(url, json=payload, headers=headers or {}, timeout=timeout)
                    if response.status_code in RETRY_STATUS and attempt < attempts - 1:
                        await asyncio.sleep(0.6 * (2 ** attempt))
                        continue
                    response.raise_for_status()
                    return response
                except (httpx.TimeoutException, httpx.ConnectError, httpx.ReadError) as error:
                    last_error = error
                    if attempt == attempts - 1:
                        break
                    await asyncio.sleep(0.6 * (2 ** attempt))
                except httpx.HTTPStatusError as error:
                    if error.response.status_code in RETRY_STATUS and attempt < attempts - 1:
                        last_error = error
                        await asyncio.sleep(0.6 * (2 ** attempt))
                        continue
                    raise format_provider_error(error, self.provider_id) from error
        raise LlmError(f"{PROVIDER_DEFAULTS.get(self.provider_id, {}).get('label', self.provider_id)} "
                       f"请求失败: {last_error}")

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

    async def chat_tools(self, messages: list[dict[str, Any]],
                         tools: list[dict[str, Any]]) -> dict[str, Any]:
        """Native tool calling through /api/chat."""
        mode = "tool" if tools else "text"
        budget = self._effective_output_budget(mode)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "stream": False,
            "keep_alive": "15m",
            "options": {"temperature": 0.1, "num_predict": budget},
        }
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
        """Stream native tool-calling turns through /api/chat."""
        mode = "tool" if tools else "text"
        budget = self._effective_output_budget(mode)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "stream": True,
            "keep_alive": "15m",
            "options": {"temperature": 0.1, "num_predict": budget},
        }
        think_flag = self._ollama_think_param()
        if think_flag is not None:
            payload["think"] = think_flag
        async with client_session(self.base_url, timeout=TEXT_TIMEOUT) as client:
            for retry_plain in (False, True):
                async with client.stream("POST", f"{self.base_url}/api/chat", json=payload, timeout=TEXT_TIMEOUT) as response:
                    if response.status_code >= 400:
                        raw_err = (await response.aread()).decode("utf-8", errors="ignore")
                        if not retry_plain and "think" in payload and self._think_unsupported_status(response.status_code, raw_err):
                            payload.pop("think", None)
                            continue
                        try:
                            response.raise_for_status()
                        except httpx.HTTPStatusError as error:
                            raise format_provider_error(error, self.provider_id) from error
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
                        yield out_chunk
                    if not finished:
                        raise LlmError('模型工具响应流提前结束，未执行本次生成的工具调用。')
                    return

    async def list_models(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        if make_client is _DEFAULT_MAKE_CLIENT:
            cached = _OLLAMA_MODELS_CACHE.get(self.base_url)
            if cached and (now - cached[0]) <= 5.0:
                return list(cached[1])
        installed: list[dict[str, Any]] = []
        running: set[str] = set()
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
        models = [
            {
                "name": item.get("name"),
                "running": item.get("name") in running,
                "size": item.get("size"),
                "modified_at": item.get("modified_at"),
            }
            for item in installed if item.get("name")
        ]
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

    async def chat_tools(self, messages: list[dict[str, Any]],
                         tools: list[dict[str, Any]]) -> dict[str, Any]:
        """Native tool calling through OpenAI-compatible /chat/completions."""
        mode = "tool" if tools else "text"
        budget = self._effective_output_budget(mode)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.1 if tools else 0.7,
            **self._completion_limit(mode),
        }
        if tools:
            payload["tools"] = tools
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
        check_generation(data, mode, budget=budget)
        self._record_usage(data)
        message = (data.get("choices") or [{}])[0].get("message") or {}
        out: dict[str, Any] = {
            "content": (message.get("content") or "").strip(),
            "tool_calls": message.get("tool_calls") or [],
        }
        if message.get("reasoning_content"):
            out["reasoning_content"] = message["reasoning_content"]
        return out

    async def stream_chat_tools(self, messages: list[dict[str, Any]],
                                tools: list[dict[str, Any]]):
        """Stream native tool-calling turns through OpenAI-compatible /chat/completions."""
        mode = "tool" if tools else "text"
        budget = self._effective_output_budget(mode)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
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
        async with client_session(endpoint, timeout=TEXT_TIMEOUT) as client:
            for retry_attempt in range(3):
                async with client.stream("POST", endpoint, json=payload, headers=self._headers(), timeout=TEXT_TIMEOUT) as response:
                    if response.status_code >= 400:
                        raw_err = (await response.aread()).decode("utf-8", errors="ignore")
                        if retry_attempt < 2 and "reasoning_effort" in payload and response.status_code in {400, 422}:
                            payload.pop("reasoning_effort", None)
                            continue
                        if retry_attempt < 2 and response.status_code in {400, 422}:
                            clamped = self._clamp_max_tokens_from_error(payload, raw_err)
                            if clamped is not None:
                                budget = clamped
                                continue
                        try:
                            response.raise_for_status()
                        except httpx.HTTPStatusError as error:
                            raise format_provider_error(error, self.provider_id) from error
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
                        yield chunk
                        return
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
                            yield {"delta": "", "reasoning_delta": r_piece, "tool_calls": [], "done": False}
                        for tc in delta.get("tool_calls") or []:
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
                            yield {"delta": content_piece, "tool_calls": [], "done": False}
                    if not finished:
                        raise LlmError('模型工具响应流提前结束，未执行本次生成的工具调用。')
                    final_calls = [pending_calls[i] for i in sorted(pending_calls)] if pending_calls else []
                    final_chunk: dict[str, Any] = {"delta": "", "tool_calls": final_calls, "done": True}
                    if reasoning_parts:
                        final_chunk["reasoning_content"] = "".join(reasoning_parts)
                    yield final_chunk
                    return

    @staticmethod
    def _extract_model_names(payload: Any) -> list[str]:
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

        async def _fetch_once(trust_env: bool) -> tuple[list[dict[str, Any]] | None, int | None, str]:
            last_status: int | None = None
            last_detail = ""
            # Use a fresh client so changes to OS/Clash/v2rayN proxy settings take effect immediately.
            client_kwargs: dict[str, Any] = {"follow_redirects": True}
            if make_client is _DEFAULT_MAKE_CLIENT:
                client_kwargs["trust_env"] = trust_env
            async with make_client(self.base_url, timeout=12, **client_kwargs) as client:
                for idx, url in enumerate(urls):
                    response = await client.get(url, headers=self._headers(), timeout=12)
                    if response.status_code in (404, 405) and idx + 1 < len(urls):
                        last_status = response.status_code
                        last_detail = self._extract_error_detail(response)
                        continue
                    if response.status_code >= 400:
                        last_status = response.status_code
                        last_detail = self._extract_error_detail(response)
                        return None, last_status, last_detail
                    names = self._extract_model_names(response.json())
                    return [{"name": n, "running": False} for n in names], response.status_code, ""
            return None, last_status, last_detail

        want_env = not is_loopback_url(self.base_url)
        modes = [True, False] if (want_env and make_client is _DEFAULT_MAKE_CLIENT) else [want_env]
        last_status: int | None = None
        last_detail = ""
        last_exc: Exception | None = None
        for idx, use_env in enumerate(modes):
            try:
                models, status_code, detail = await _fetch_once(use_env)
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
            except httpx.TimeoutException as exc:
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


# ---- Factory ----

def create_llm(
    provider: str = "ollama",
    model: str = "",
    api_key: str = "",
    base_url: str = "",
) -> LLMProvider:
    """Create an LLM provider instance.

    Args:
        provider: one of 'ollama', 'openai', 'groq', 'deepseek', 'custom'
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
