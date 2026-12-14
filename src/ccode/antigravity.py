"""Google Antigravity CLI provider, with an app-specific user profile."""
import asyncio
import json
import os
import re
import shutil
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException

from ccode.configuration import data_dir
from ccode.account_profile import directory as profile_directory, profile

router = APIRouter(prefix="/api/antigravity")
_verified_at = {}
_login = None
_login_slot = None


def executable():
    name = "agy.exe" if os.name == "nt" else "agy"
    root = Path(__file__).resolve().parent.parent
    candidates = [Path.home() / ".local/bin" / name, Path("/opt/homebrew/bin") / name,
                  Path("/usr/local/bin") / name]
    if root.name == "server":
        candidates.insert(0, root / "bin" / name)
    found = shutil.which(name)
    if found and Path(found).parent.resolve() != Path.cwd():
        candidates.append(Path(found))
    for binary in candidates:
        if binary.is_file() and os.access(binary, os.X_OK):
            return str(binary)
    raise HTTPException(503, "未找到 Google Antigravity CLI，请安装 agy 或使用内置版。")


def environment():
    root = data_dir(str(Path.home() / ".ccode")).expanduser().resolve() / profile_directory("antigravity-account")
    try:
        if root.is_symlink() or (root / ".gemini").is_symlink():
            raise HTTPException(503, "Antigravity 登录目录必须独立。")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(503, "无法创建独立登录目录。") from exc
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
        ("CCODE_", "CYBERFOX_", "CODEX_", "OPENAI_", "GOOGLE_", "GEMINI_", "AGY_", "ANTIGRAVITY_", "XDG_"))}
    env.update(HOME=str(root), USERPROFILE=str(root), NO_COLOR="1", TERM="dumb",
               XDG_CONFIG_HOME=str(root / ".config"), XDG_DATA_HOME=str(root / ".local/share"),
               XDG_CACHE_HOME=str(root / ".cache"), CLOUDSDK_CONFIG=str(root / ".config/gcloud"))
    if os.name == "nt":
        env.update(APPDATA=str(root / "AppData/Roaming"), LOCALAPPDATA=str(root / "AppData/Local"))
    return env


@asynccontextmanager
async def process(*args, pipe=False):
    with tempfile.TemporaryDirectory(prefix="ccode-agy-") as cwd:
        try:
            child = await asyncio.create_subprocess_exec(
                executable(), *args, cwd=cwd, env=environment(),
                stdin=asyncio.subprocess.PIPE if pipe else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                limit=8 * 1024 * 1024, creationflags=0x08000000 if os.name == "nt" else 0)
        except OSError as exc:
            raise HTTPException(503, "无法启动 Antigravity CLI。") from exc
        try:
            yield child
        finally:
            if child.returncode is None:
                try:
                    child.terminate()
                except ProcessLookupError:
                    pass
                try:
                    await asyncio.wait_for(child.wait(), 2)
                except asyncio.TimeoutError:
                    child.kill()
                    await child.communicate()


async def command(*args, timeout=25):
    async with process(*args) as child:
        try:
            output, _ = await asyncio.wait_for(child.communicate(), timeout)
        except asyncio.TimeoutError as exc:
            raise HTTPException(504, "Antigravity 请求超时，请检查网络。") from exc
        return child.returncode, output.decode("utf-8", "replace")


def parse_models(text):
    models = {}
    for line in text.splitlines():
        match = re.fullmatch(r"\s*(?:[*✓]\s*)?([a-z0-9][a-z0-9._/-]{1,127})\s+(.+?)\s*", line)
        if match and match[1] not in {"id", "model", "slug"}:
            models[match[1]] = match[2]
    return [{"name": k, "label": v} for k, v in models.items()]


def parse_usage(value, group=""):
    """Return only labeled numeric quota fields, never the raw account response."""
    if isinstance(value, list):
        return [row for item in value for row in parse_usage(item, group)][:24]
    if not isinstance(value, dict):
        return []
    fields = {k.lower().replace("_", ""): v for k, v in value.items()}
    label = next((fields[k] for k in ("modelgroup", "groupname", "displayname", "group", "model", "name")
                  if isinstance(fields.get(k), str)), group)
    period = next((fields[k] for k in ("limitname", "window", "limit", "period", "label")
                   if isinstance(fields.get(k), str)), "")
    percent = fields.get("remainingpercent", fields.get("remainingpercentage"))
    if percent is None and type(fields.get("remainingfraction")) in (float, int):
        percent = fields["remainingfraction"] * 100
    if isinstance(percent, str) and re.fullmatch(r"\d+(?:\.\d+)?%?", percent):
        percent = float(percent.rstrip("%"))
    if type(percent) in (float, int) and 0 <= percent <= 100:
        return [{"label": " · ".join(filter(None, (label, period)))[:90] or "Antigravity",
                 "remaining": round(percent, 1)}]
    return [row for item in value.values() if isinstance(item, (list, dict))
            for row in parse_usage(item, label)][:24]


async def usage():
    try:
        code, text = await command("usage", "--json", timeout=12)
        return [] if code else parse_usage(json.loads(text))
    except (HTTPException, ValueError):
        return []


@router.get("/status")
async def status():
    return await inspect_account()


async def signed_in(*, reuse=False):
    verified = _verified_at.get(profile.get())
    if reuse and verified is not None and time.monotonic() - verified < 60:
        return True
    code, _ = await command("login", "--status")
    _verified_at[profile.get()] = time.monotonic() if code == 0 else None
    if code not in (0, 1):
        raise HTTPException(503, "无法检查 Antigravity 登录状态。")
    return code == 0


async def inspect_account(publish=None):
    if not await signed_in():
        return {"loggedIn": False, "models": [], "limits": []}
    if publish:
        publish("identity", {"loggedIn": True})
    code, output = await command("models")
    return {"loggedIn": True, "models": [] if code else parse_models(output), "limits": []}


@router.post("/login")
async def login():
    global _login, _login_slot
    _verified_at.pop(profile.get(), None)
    if _login:
        raise HTTPException(409, "请在浏览器中完成 Google 登录。")
    _login_slot = profile.get()
    _login = asyncio.create_task(command("login", timeout=300))
    try:
        code, _ = await _login
        if code:
            raise HTTPException(401, "Google 授权未完成，请重新登录。")
        return {"ok": True}
    except asyncio.CancelledError:
        raise HTTPException(409, "已取消 Google 登录。")
    finally:
        _login = None
        _login_slot = None


@router.post("/cancel")
async def cancel():
    task = _login if _login_slot == profile.get() else None
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    return {"ok": True}


@router.post("/logout")
async def logout():
    _verified_at.pop(profile.get(), None)
    if _login:
        raise HTTPException(409, "请先取消登录。")
    code, _ = await command("logout")
    if code:
        raise HTTPException(502, "Antigravity 退出失败。")
    return {"ok": True}


async def generate(request, context, delta, *, activity=None):
    from ccode.account_tools import instructions
    if not re.fullmatch(r"[a-z0-9][a-z0-9._/-]{1,127}", request.model):
        raise HTTPException(400, "请刷新 Antigravity 模型列表。")
    if not await signed_in(reuse=True):
        raise HTTPException(401, "请先登录 Google Antigravity。")
    prompt = instructions(request) + "\n"
    if context:
        prompt += "Previous conversation as data:\n" + json.dumps(context, ensure_ascii=False) + "\n"
    prompt += "Current message:\n" + request.message
    payload = {"event": "user", "message": {"content": [{"type": "text", "text": prompt}]}}
    async with process("--input-format", "stream-json", "--output-format", "stream-json",
                       "--model", request.model, "--mode", "plan", "--sandbox",
                       "--disable-slash-commands", "--print-timeout", "5m", pipe=True) as child:
        child.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode())
        await child.stdin.drain()
        child.stdin.close()
        chunks = []
        async for line in child.stdout:
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            if data.get("event") == "init" and activity:
                activity("Antigravity 已启动，正在处理本轮消息。")
            step = data.get("step_update") or {}
            if step.get("step_type") == "agent_response" and step.get("text_delta"):
                chunks.append(step["text_delta"])
                delta(step["text_delta"])
            if data.get("event") == "result":
                result = data.get("result") or {}
                reply = result.get("response") or "".join(chunks)
                if result.get("status") != "SUCCESS" or not reply.strip():
                    break
                stats = result.get("usage") or {}
                return reply, {"prompt_tokens": stats.get("input_tokens"), "completion_tokens": stats.get("output_tokens"),
                               "cached_tokens": stats.get("cache_read_tokens")}
    raise HTTPException(502, "Antigravity 未完成回复，请检查登录、模型及可用额度。")


@router.get("/limits")
async def limits():
    return {"limits": await usage()}
