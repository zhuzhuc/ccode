"""Short-lived official Codex app-server sessions. Credentials stay in Codex."""
import asyncio
import time
from contextvars import Context
import json
import os
import shutil
import tempfile
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException

from ccode.configuration import apply_account_proxy, data_dir
from ccode.account_profile import directory as profile_directory, profile

router = APIRouter(prefix="/api/codex")
_login = None
_login_slot = None

# The built-in provider can retry WebSocket upgrades five times before
# falling back to HTTP. Use the same official auth and default endpoint,
# but negotiate Responses over SSE from the first request.
_CHAT_PROVIDER = "ccode_http"
_HTTP_CONFIG = (
    f'model_providers.{_CHAT_PROVIDER}='
    '{name="OpenAI",wire_api="responses",requires_openai_auth=true,'
    'supports_websockets=false,stream_max_retries=1}'
)


def executable():
    name = "codex.exe" if os.name == "nt" else "codex"
    package_root = Path(__file__).resolve().parent.parent
    bundled = package_root / "bin" / name
    if package_root.name == "server" and bundled.is_file() and os.access(bundled, os.X_OK):
        return str(bundled)
    found = shutil.which(name) or (shutil.which("codex") if os.name == "nt" else None)
    roots = [Path.home() / ".local/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    if os.name == "nt":
        appdata = Path(os.environ.get("APPDATA", Path.home() / "AppData/Roaming"))
        local_appdata = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        roots = [appdata / "npm", Path.home() / ".local/bin"]
        desktop_bin = local_appdata / "OpenAI/Codex/bin"
        if desktop_bin.is_dir():
            try:
                subdirs = sorted(
                    (p for p in desktop_bin.iterdir() if p.is_dir()),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                roots.extend(subdirs)
            except OSError:
                pass
    if os.name == "nt" and found and Path(found).parent.resolve() == Path.cwd():
        found = None
    for directory in ([Path(found).parent] if found else []) + roots:
        # Prefer the native binary within the official npm distribution. GUI
        # launches often lack node on PATH and Windows uses a .cmd shim.
        package = (directory if os.name == "nt" else directory.parent / "lib") / "node_modules/@openai/codex"
        for binary in package.glob("node_modules/@openai/codex-*/vendor/*/*/" + name):
            if binary.is_file() and os.access(binary, os.X_OK):
                return str(binary)
        binary = directory / name
        if binary.is_file() and os.access(binary, os.X_OK):
            return str(binary)
    raise HTTPException(503, "未找到 Codex CLI，请先安装官方 Codex CLI 后刷新。")


class Session:
    def __init__(self, process):
        self.process = process
        self.sequence = 0
        self.pending = []

    async def send(self, message):
        self.process.stdin.write((json.dumps(message, ensure_ascii=False) + "\n").encode())
        await self.process.stdin.drain()

    async def receive(self):
        while True:
            raw = await self.process.stdout.readline()
            if not raw:
                raise HTTPException(502, "Codex 服务已退出，请检查 CLI 版本与登录状态。")
            message = json.loads(raw)
            if "method" in message and "id" in message:
                # No interactive tool approvals or credential requests from chat.
                await self.send({"id": message["id"], "error": {"code": -32601, "message": "Unsupported request"}})
                continue
            return message

    async def call(self, method, params=None):
        self.sequence += 1
        request = {"method": method, "id": self.sequence}
        if params is not None:
            request["params"] = params
        await self.send(request)
        while True:
            message = await self.receive()
            if message.get("id") != self.sequence:
                if message.get("method") in EVENTS:
                    self.pending.append(message)
                continue
            if "error" in message:
                raise HTTPException(502, f"Codex {method} 失败，请检查网络、账号授权和 CLI 版本。")
            return message.get("result") or {}

    async def event(self):
        return self.pending.pop(0) if self.pending else await self.receive()


EVENTS = {"account/rateLimits/updated", "error", "account/login/completed", "item/agentMessage/delta",
          "item/reasoning/summaryTextDelta", "item/completed", "turn/completed", "thread/tokenUsage/updated"}


def private_environment():
    """Every operation, including logout, uses ccode's own credential store."""
    home = data_dir(str(Path.home() / ".ccode")).expanduser().resolve() / profile_directory("codex-account")
    try:
        external = { (Path.home() / ".codex").resolve() }
        if os.environ.get("CODEX_HOME"):
            external.add(Path(os.environ["CODEX_HOME"]).expanduser().resolve())
        if home.resolve() in external or home.is_symlink():
            raise HTTPException(503, "Codex 登录目录与外部配置冲突，已停止访问。")
        home.mkdir(mode=0o700, parents=True, exist_ok=True)
        if home.resolve() != home or (home / "auth.json").is_symlink():
            raise HTTPException(503, "Codex 登录目录必须独立，不能使用链接。")
        if os.name != "nt":
            home.chmod(0o700)
    except OSError as exc:
        raise HTTPException(503, "无法创建 ccode 独立登录目录。") from exc
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("CCODE_", "OPENAI_", "CYBERFOX_", "CODEX_", "CHATGPT_"))}
    env["CODEX_HOME"] = str(home)
    return apply_account_proxy(env, probe_ports=True)


def _local_mcp_cli_args() -> list[str]:
    from ccode.mcp import active_local_mcp_url
    url = active_local_mcp_url()
    if not url:
        return []
    return ["-c", f'mcp_servers.ccode.url="{url}"']


@asynccontextmanager
async def session():
    binary = executable()
    env = private_environment()
    mcp_args = _local_mcp_cli_args()
    with tempfile.TemporaryDirectory(prefix="ccode-chat-") as cwd:
        try:
            proc = await asyncio.create_subprocess_exec(
                binary, "app-server", "--listen", "stdio://", "-c", 'model_provider="openai"',
                "-c", 'cli_auth_credentials_store="file"', "-c", _HTTP_CONFIG,
                "-c", "features.shell_tool=false", "-c", 'web_search="disabled"',
                *mcp_args,
                cwd=cwd, env=env, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, limit=8*1024*1024,
                creationflags=0x08000000 if os.name == "nt" else 0)
        except OSError as exc:
            raise HTTPException(503, "无法启动 Codex CLI，请检查安装和执行权限。") from exc
        try:
            rpc = Session(proc)
            await rpc.call("initialize", {"clientInfo": {"name": "ccode", "title": "ccode", "version": "1.0"}})
            await rpc.send({"method": "initialized", "params": {}})
            yield rpc
        except (ValueError, ConnectionError) as exc:
            raise HTTPException(502, "Codex 通信中断，请刷新后重试。") from exc
        finally:
            try:
                # Close stdin and drain the response pipe before the event loop shuts down.
                await asyncio.wait_for(proc.communicate(b""), 2)
            except asyncio.TimeoutError:
                if proc.returncode is None:
                    proc.kill()
                await proc.communicate()


# Only an initialized, unused process may be handed off. Never pool a thread,
# a prompt, or a process that has received a user message.
prewarm_enabled = False
_warming = {}
_ready = {}
_catalogs = {}
_accounts = {}


async def _prepare(slot):
    manager = session()
    try:
        rpc = await asyncio.wait_for(manager.__aenter__(), 15)
    except Exception:
        return  # Optional optimization. The normal start path reports errors.
    pair = _ready[slot] = (manager, rpc)
    try:
        await asyncio.sleep(300)
    finally:
        if _ready.get(slot) is pair:
            _ready.pop(slot)
            await manager.__aexit__(None, None, None)


def prepare_next():
    slot = profile.get()
    if not prewarm_enabled or slot in _warming or _login:
        return
    context = Context()
    context.run(profile.set, slot)
    task = context.run(asyncio.create_task, _prepare(slot))
    _warming[slot] = task

    def finished(done):
        if _warming.get(slot) is done:
            _warming.pop(slot)
        if not done.cancelled():
            done.exception()
    context.run(task.add_done_callback, finished)


async def clear_prepared(all_profiles=False):
    slots = set(_catalogs) | set(_warming) | set(_accounts) if all_profiles else [profile.get()]
    for slot in slots:
        _catalogs.pop(slot, None)
        _accounts.pop(slot, None)
        task = _warming.get(slot)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@asynccontextmanager
async def chat_session():
    slot = profile.get()
    pair = _ready.pop(slot, None)
    if pair:
        manager, rpc = pair
        _warming.pop(slot).cancel()
        if rpc.process.returncode is None:
            try:
                yield rpc
            except (ValueError, ConnectionError) as exc:
                raise HTTPException(502, "Codex 通信中断，请刷新后重试。") from exc
            finally:
                await manager.__aexit__(None, None, None)
            return
        await manager.__aexit__(None, None, None)
    async with session() as rpc:
        yield rpc


async def verified_models(rpc, info, requested=None):
    slot = profile.get()
    identity = info.get("accountId") or info.get("email")
    key = hash((identity, info.get("planType")))
    cached = _catalogs.get(slot)
    if (identity and requested and cached and cached[0] == key
            and time.monotonic() - cached[1] < 60
            and any(m["name"] == requested for m in cached[2])):
        return cached[2]
    models = await catalog(rpc)
    if identity:
        _catalogs[slot] = (key, time.monotonic(), models)
    return models


async def account(rpc, *, reuse=False):
    slot = profile.get()
    if reuse:
        cached = _accounts.get(slot)
        if cached and time.monotonic() - cached[1] < 300:
            return cached[0]
    info = (await rpc.call("account/read", {"refreshToken": False})).get("account") or {}
    valid = info if info.get("type") == "chatgpt" else {}
    if valid:
        _accounts[slot] = (valid, time.monotonic())
    else:
        _accounts.pop(slot, None)
    return valid


async def catalog(rpc):
    from ccode.context_policy import record_limit
    models = []
    cursor = None
    for _ in range(20):
        page = await rpc.call("model/list", {"cursor": cursor, "limit": 100})
        for item in page["data"]:
            if not item.get("hidden") and item.get("model"):
                signal = dict(item)
                caps = signal.get("capabilities")
                if isinstance(caps, dict):
                    for key, target_flag in (("tools", "supports_tools"), ("coding", "supports_coding"),
                                             ("vision", "supports_vision"), ("reasoning", "supports_reasoning")):
                        val = caps.get(key)
                        if isinstance(val, dict):
                            val = val.get("supported")
                        if type(val) is bool:
                            signal.setdefault(target_flag, val)
                if "supports_tools" not in signal and (
                    signal.get("supportedTools") or signal.get("supportsTools") is True
                    or signal.get("toolCalling") is True or signal.get("supportsParallelToolCalls") is True
                ):
                    signal["supports_tools"] = True
                if "supports_coding" not in signal and (
                    signal.get("supportsCoding") is True or signal.get("coding") is True
                    or (isinstance(signal.get("supportedTasks"), list)
                        and any(str(t).strip().lower() in {"coding", "code"} for t in signal["supportedTasks"]))
                ):
                    signal["supports_coding"] = True
                models.append({"name": item["model"], "label": item.get("displayName") or item["model"],
                               **record_limit("codex", item["model"], signal, "codex/catalog"),
                               **({"inputModalities": item["inputModalities"]}
                                  if isinstance(item.get("inputModalities"), list) else {}),
                               "default": bool(item.get("isDefault")),
                               "defaultEffort": item.get("defaultReasoningEffort"),
                               "efforts": [e["reasoningEffort"] for e in item.get("supportedReasoningEfforts", [])]})
        cursor = page.get("nextCursor")
        if not cursor:
            break
    return models


async def bounded(operation, seconds=25):
    try:
        return await asyncio.wait_for(operation, seconds)
    except asyncio.TimeoutError as exc:
        raise HTTPException(504, "Codex 请求超时，请检查网络或重新授权。") from exc


def codex_quota(response):
    buckets = response.get("rateLimitsByLimitId") or {}
    return buckets.get("codex") or response.get("rateLimits") or {}


def quota_windows(response):
    quota = codex_quota(response)
    windows = []
    for key in ("primary", "secondary"):
        window = quota.get(key) or {}
        used = window.get("usedPercent")
        if isinstance(used, (int, float)):
            windows.append({"used": max(0, min(100, used)), "minutes": window.get("windowDurationMins"),
                            "resetsAt": window.get("resetsAt")})
    return windows


def turn_error(error):
    info = (error or {}).get("codexErrorInfo")
    kind = next(iter(info), "") if isinstance(info, dict) else info
    if kind in ("usageLimitExceeded", "rateLimitExceeded"):
        return HTTPException(429, "Codex 可用额度不足或请求过快，请查看额度重置时间。")
    if kind in ("unauthorized", "authExpired"):
        return HTTPException(401, "ccode 的 ChatGPT 登录已过期，请重新登录。")
    if kind in ("responseStreamDisconnected", "responseStreamConnectionFailed", "httpConnectionFailed"):
        return HTTPException(502, "Codex 连接中断，请检查网络后重试。")
    return HTTPException(502, "Codex 未完成回复，请检查当前模型与网络后重试。")


async def inspect_account(publish=None, *, include_email=False):
    async with session() as rpc:
        info = await account(rpc)
        if not info:
            return {"loggedIn": False, "models": []}
        result = {"loggedIn": True, "plan": info.get("planType")}
        if include_email and info.get("email"):
            result["email"] = info.get("email")
        if publish:
            publish("identity", dict(result))
        result["models"] = await verified_models(rpc, info)
        if publish:
            publish("models", dict(result))
            prepare_next()
        try:
            limits = await asyncio.wait_for(rpc.call("account/rateLimits/read", {}), 5)
            result["limits"] = quota_windows(limits)
            quota = codex_quota(limits)
            credits = quota.get("credits") or {}
            if quota.get("rateLimitReachedType") and not (credits.get("hasCredits") or credits.get("unlimited")):
                result["blocked"] = True
        except (HTTPException, asyncio.TimeoutError):
            pass  # Quota is optional, even for an authenticated account.
        return result


@router.get("/status")
async def status():
    return await bounded(inspect_account())


async def authorize():
    async with session() as rpc:
        login = await rpc.call("account/login/start", {"type": "chatgpt"})
        url = login.get("authUrl", "")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname not in {"auth.openai.com", "chatgpt.com"}:
            raise HTTPException(502, "Codex 未返回有效的官方登录地址。")
        try:
            if not await asyncio.to_thread(webbrowser.open, url):
                raise HTTPException(503, "无法打开浏览器，请在终端执行 codex login。")
            while True:
                msg = await rpc.event()
                data = msg.get("params", {})
                if msg.get("method") == "account/login/completed" and data.get("loginId") == login.get("loginId"):
                    if not data.get("success"):
                        raise HTTPException(401, "登录未完成，请重试。")
                    return {"ok": True}
        except asyncio.CancelledError:
            try:
                await asyncio.wait_for(rpc.call("account/login/cancel", {"loginId": login["loginId"]}), 2)
            except (asyncio.TimeoutError, HTTPException, ConnectionError):
                pass  # Closing the dedicated server also releases its callback.
            raise


@router.post("/login")
async def login():
    global _login, _login_slot
    if _login:
        raise HTTPException(409, "正在等待浏览器授权。")
    await clear_prepared()
    if _login:
        raise HTTPException(409, "正在等待浏览器授权。")
    _login_slot = profile.get()
    _login = asyncio.create_task(bounded(authorize(), 300))
    try:
        return await _login
    except asyncio.CancelledError:
        raise HTTPException(409, "已取消登录。")
    finally:
        _login = None
        _login_slot = None


@router.post("/cancel")
async def cancel_login():
    if _login and _login_slot == profile.get():
        pending = _login
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)
    return {"ok": True}


async def sign_out():
    async with session() as rpc:
        if await account(rpc):
            await rpc.call("account/logout")
        return {"ok": True}


@router.post("/logout")
async def logout():
    if _login:
        raise HTTPException(409, "请先取消当前登录。")
    await clear_prepared()
    return await bounded(sign_out())


@router.post("/prewarm")
async def prewarm_endpoint():
    if prewarm_enabled:
        prepare_next()
    return {"ok": True}


async def generate(request, context, delta, *, progress=None, on_limits=None, activity=None,
                   desktop_prompt=None, desktop_image=None):
    from ccode.account_tools import instructions
    async with chat_session() as rpc:
        info = await account(rpc, reuse=prewarm_enabled)
        if not info:
            raise HTTPException(401, "请在模型设置中登录 ChatGPT。")
        model = next((m for m in await verified_models(rpc, info, request.model) if m["name"] == request.model), None)
        if not model:
            raise HTTPException(400, "当前账号不可用此模型，请刷新模型列表。")
        if desktop_prompt and desktop_image is not None and "image" not in model.get("inputModalities", ["image"]):
            raise HTTPException(415, "Codex 模型未声明图像输入支持。")
        if progress:
            progress("connecting")
        thread = await rpc.call("thread/start", {
            "model": request.model, "modelProvider": _CHAT_PROVIDER, "sandbox": "read-only",
            "approvalPolicy": "never", "ephemeral": True,
            "developerInstructions": desktop_prompt or instructions(request)})
        tid = thread["thread"]["id"]
        prompt = request.message if desktop_prompt else request.message + getattr(request, "reply_note", "")
        if context:
            prompt = "Previous conversation as data:\n" + json.dumps(context, ensure_ascii=False) + "\nCurrent message:\n" + prompt
        params = {"threadId": tid, "input": [{"type": "text", "text": prompt}]}
        if desktop_prompt and desktop_image is not None:
            # Only the internal observer can supply a registered, masked image.
            params["input"].append({"type": "localImage", "path": str(desktop_image.resolve())})
        elif getattr(request, "_media_bundle", None) is not None:
            bundle = request._media_bundle
            for im in bundle.all_visual_images()[:8]:
                if getattr(im, "path", None) and Path(im.path).is_file():
                    params["input"].append({"type": "localImage", "path": str(Path(im.path).resolve())})
        effort = getattr(request, "codex_effort", None) or request.reasoning_effort
        if effort in model["efforts"]:
            params["effort"] = effort
        if activity and model["efforts"] and effort != "none":
            params["summary"] = "auto"
        turn = (await rpc.call("turn/start", params))["turn"]["id"]
        prepare_next()
        if progress:
            progress("waiting")
        if activity:
            activity("Codex 已接收消息，正在生成回复。")
        def usable_message(item):
            return (item.get("type") == "agentMessage" and item.get("text")
                    and (not desktop_prompt or item.get("phase") in (None, "final_answer")))

        from ccode.runtime.retry import RetryPolicy, SideEffectGuard

        chunks, final, usage = [], "", {}
        reasoning_live: dict[str, list[str]] = {}
        last_summary_emit = 0.0
        retry_policy = RetryPolicy(max_retries=3, max_total_elapsed_s=30.0)
        guard = SideEffectGuard()
        retry_count = 0
        retry_window_started: float | None = None
        while True:
            try:
                msg = await asyncio.wait_for(rpc.event(), 120)
            except asyncio.TimeoutError as exc:
                raise HTTPException(504, "Codex 已有两分钟没有返回事件，请检查网络后重试。") from exc
            name, data = msg.get("method"), msg.get("params", {})
            # Account events have no thread id. Only forward the public window
            # fields from this turn's isolated CLI instance.
            if name == "account/rateLimits/updated":
                snapshot = data.get("rateLimits") or {}
                if on_limits and snapshot.get("limitId") in (None, "codex"):
                    windows = quota_windows(data)
                    if windows:
                        on_limits(windows)
                continue
            if data.get("threadId") != tid or data.get("turnId", turn) != turn:
                continue
            if name == "error":
                if not data.get("willRetry"):
                    raise turn_error(data.get("error"))
                now_mono = time.monotonic()
                if retry_window_started is None:
                    retry_window_started = now_mono
                retry_count += 1
                if (
                    not guard.can_retry()
                    or retry_count > retry_policy.max_retries
                    or (now_mono - retry_window_started) > retry_policy.max_total_elapsed_s
                ):
                    raise turn_error(data.get("error"))
                if progress:
                    progress("retrying")
                continue
            if name == "item/reasoning/summaryTextDelta" and activity:
                piece = data.get("delta") or data.get("text") or ""
                if isinstance(piece, str) and piece:
                    rid = str(data.get("itemId") or data.get("item_id") or "turn")
                    buf = reasoning_live.setdefault(rid, [])
                    buf.append(piece)
                    now_ts = time.monotonic()
                    if now_ts - last_summary_emit >= 0.12 or len(buf) == 1:
                        last_summary_emit = now_ts
                        public = "".join(buf).strip()
                        if public:
                            activity(public[:6000], "summary-" + rid)
                continue
            if name == "item/completed" and data["item"].get("type") == "reasoning":
                summary = data["item"].get("summary") or []
                if activity and isinstance(summary, list):
                    public = "\n".join(t for t in summary if isinstance(t, str)).strip()
                    if public:
                        activity(public[:6000], "summary-" + str(data["item"].get("id", "turn")))
                continue
            if name == "item/agentMessage/delta":
                if not desktop_prompt:
                    if data.get("delta"):
                        guard.mark_output()
                    chunks.append(data["delta"])
                    delta(data["delta"])
            elif name == "item/completed" and usable_message(data["item"]):
                guard.mark_output()
                final = data["item"]["text"]
            elif name == "thread/tokenUsage/updated":
                from ccode.context_policy import record_limit
                record_limit("codex", request.model, data.get("tokenUsage"), "codex/usage")
                stats = data.get("tokenUsage", {}).get("last") or {}
                usage = {"prompt_tokens": stats.get("inputTokens"), "completion_tokens": stats.get("outputTokens"),
                         "cached_tokens": stats.get("cachedInputTokens")}
            elif name == "turn/completed" and data["turn"]["id"] == turn:
                result = data["turn"]
                if result["status"] != "completed":
                    raise turn_error(result.get("error"))
                messages = [item["text"] for item in result.get("items") or [] if usable_message(item)]
                reply = (messages[-1] if messages else final) or "".join(chunks)
                if not reply.strip():
                    raise HTTPException(502, "Codex 返回了空回复，请重试或切换模型。")
                prepare_next()
                return reply, usage
