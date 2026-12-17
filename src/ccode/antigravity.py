"""Google Antigravity CLI provider, with an app-specific user profile."""
import asyncio
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException

from ccode.configuration import apply_account_proxy, data_dir
from ccode.account_profile import directory as profile_directory, profile

router = APIRouter(prefix="/api/antigravity")
_verified_at = {}
_identities = {}
_login = None
_login_slot = None
_cred_lock: asyncio.Lock | None = None
_keyring_override = None

_WINCRED_TARGET = "gemini:antigravity-unified"
_WINCRED_USER = "antigravity-unified"
_MAC_KEYCHAIN_SERVICE = "gemini"
_MAC_KEYCHAIN_ACCOUNT = "antigravity-unified"
_VAULT_FILENAME = ".ccode-keyring-vault.bin"


def _get_cred_lock() -> asyncio.Lock:
    global _cred_lock
    if _cred_lock is None:
        _cred_lock = asyncio.Lock()
    return _cred_lock


class _WinCredKeyring:
    """Windows Credential Manager + DPAPI vault backend for isolating agy per-slot OAuth tokens."""

    def __init__(self):
        import ctypes.wintypes as wt

        class _CREDENTIALW(ctypes.Structure):
            _fields_ = [
                ("Flags", wt.DWORD),
                ("Type", wt.DWORD),
                ("TargetName", wt.LPWSTR),
                ("Comment", wt.LPWSTR),
                ("LastWritten", wt.FILETIME),
                ("CredentialBlobSize", wt.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wt.DWORD),
                ("AttributeCount", wt.DWORD),
                ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wt.LPWSTR),
                ("UserName", wt.LPWSTR),
            ]

        class _DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", wt.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
            ]

        self._wt = wt
        self._CREDENTIALW = _CREDENTIALW
        self._DATA_BLOB = _DATA_BLOB
        self._adv = ctypes.WinDLL("advapi32", use_last_error=True)
        self._adv.CredReadW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))]
        self._adv.CredReadW.restype = wt.BOOL
        self._adv.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wt.DWORD]
        self._adv.CredWriteW.restype = wt.BOOL
        self._adv.CredDeleteW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD]
        self._adv.CredDeleteW.restype = wt.BOOL
        self._adv.CredFree.argtypes = [ctypes.c_void_p]
        self._adv.CredFree.restype = None

        self._crypt = ctypes.WinDLL("crypt32", use_last_error=True)
        self._crypt.CryptProtectData.argtypes = [
            ctypes.POINTER(_DATA_BLOB), wt.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_void_p, wt.DWORD, ctypes.POINTER(_DATA_BLOB),
        ]
        self._crypt.CryptProtectData.restype = wt.BOOL
        self._crypt.CryptUnprotectData.argtypes = [
            ctypes.POINTER(_DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_void_p, wt.DWORD, ctypes.POINTER(_DATA_BLOB),
        ]
        self._crypt.CryptUnprotectData.restype = wt.BOOL

        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k32.LocalFree.argtypes = [ctypes.c_void_p]
        self._k32.LocalFree.restype = ctypes.c_void_p

    def read(self) -> bytes | None:
        ptr = ctypes.POINTER(self._CREDENTIALW)()
        if not self._adv.CredReadW(_WINCRED_TARGET, 1, 0, ctypes.byref(ptr)):
            return None
        try:
            cred = ptr.contents
            size = int(cred.CredentialBlobSize or 0)
            if size <= 0 or not cred.CredentialBlob:
                return None
            return bytes(ctypes.string_at(cred.CredentialBlob, size))
        finally:
            self._adv.CredFree(ptr)

    def write(self, blob: bytes) -> None:
        if not blob:
            self.delete()
            return
        buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        cred = self._CREDENTIALW()
        cred.Type = 1  # CRED_TYPE_GENERIC
        cred.TargetName = _WINCRED_TARGET
        cred.CredentialBlobSize = len(blob)
        cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
        cred.Persist = 2  # CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = _WINCRED_USER
        self._adv.CredWriteW(ctypes.byref(cred), 0)

    def delete(self) -> None:
        self._adv.CredDeleteW(_WINCRED_TARGET, 1, 0)

    def protect(self, blob: bytes) -> bytes:
        if not blob:
            return b""
        buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        in_blob = self._DATA_BLOB(len(blob), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
        out_blob = self._DATA_BLOB()
        if not self._crypt.CryptProtectData(ctypes.byref(in_blob), "ccode-agy-slot", None, None, None, 0x1, ctypes.byref(out_blob)):
            raise OSError("CryptProtectData failed")
        try:
            return bytes(ctypes.string_at(out_blob.pbData, out_blob.cbData))
        finally:
            self._k32.LocalFree(out_blob.pbData)

    def unprotect(self, blob: bytes) -> bytes | None:
        if not blob:
            return None
        buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        in_blob = self._DATA_BLOB(len(blob), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
        out_blob = self._DATA_BLOB()
        if not self._crypt.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 0x1, ctypes.byref(out_blob)):
            return None
        try:
            return bytes(ctypes.string_at(out_blob.pbData, out_blob.cbData))
        finally:
            self._k32.LocalFree(out_blob.pbData)


class _MacKeychainKeyring:
    """macOS Keychain vault backend for isolating agy per-slot OAuth tokens."""

    def read(self) -> bytes | None:
        proc = subprocess.run(
            ["security", "find-generic-password", "-s", _MAC_KEYCHAIN_SERVICE, "-a", _MAC_KEYCHAIN_ACCOUNT, "-w"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if proc.returncode != 0:
            return None
        val = proc.stdout.rstrip("\r\n")
        return val.encode("utf-8") if val else None

    def write(self, blob: bytes) -> None:
        if not blob:
            self.delete()
            return
        subprocess.run(
            ["security", "add-generic-password", "-U", "-s", _MAC_KEYCHAIN_SERVICE, "-a", _MAC_KEYCHAIN_ACCOUNT, "-w", blob.decode("utf-8", "replace")],
            capture_output=True, text=True, timeout=5, check=False,
        )

    def delete(self) -> None:
        subprocess.run(
            ["security", "delete-generic-password", "-s", _MAC_KEYCHAIN_SERVICE, "-a", _MAC_KEYCHAIN_ACCOUNT],
            capture_output=True, text=True, timeout=5, check=False,
        )

    def protect(self, blob: bytes) -> bytes:
        return blob

    def unprotect(self, blob: bytes) -> bytes | None:
        return blob or None


_singleton_keyring = None


def _active_keyring():
    global _singleton_keyring
    if _keyring_override is not None:
        return _keyring_override
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    if _singleton_keyring is None:
        if os.name == "nt":
            _singleton_keyring = _WinCredKeyring()
        elif sys.platform == "darwin":
            _singleton_keyring = _MacKeychainKeyring()
        else:
            _singleton_keyring = False
    return _singleton_keyring or None


def _profile_root_for(slot: str | None = None) -> Path:
    tok = profile.set(slot) if slot is not None else None
    try:
        return data_dir(str(Path.home() / ".ccode")).expanduser().resolve() / profile_directory("antigravity-account")
    finally:
        if tok is not None:
            profile.reset(tok)


def _vault_path_for(slot: str | None = None) -> Path:
    return _profile_root_for(slot) / _VAULT_FILENAME


def _save_slot_vault(backend, blob: bytes, slot: str | None = None) -> None:
    path = _vault_path_for(slot)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    sealed = backend.protect(blob)
    tmp = path.with_suffix(".bin.tmp")
    tmp.write_bytes(sealed)
    if os.name != "nt":
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
    tmp.replace(path)
    if os.name != "nt":
        try:
            path.chmod(0o600)
        except OSError:
            pass


def _load_slot_vault(backend, slot: str | None = None) -> bytes | None:
    path = _vault_path_for(slot)
    if not path.is_file():
        return None
    try:
        return backend.unprotect(path.read_bytes())
    except OSError:
        return None


def _delete_slot_vault(slot: str | None = None) -> None:
    try:
        _vault_path_for(slot).unlink(missing_ok=True)
    except OSError:
        pass


def _maybe_migrate_legacy_slot1(backend) -> None:
    """If an existing Slot 1 user upgraded from pre-vault ccode, snapshot their current OS keyring entry into Slot 1 once."""
    if _vault_path_for("1").is_file():
        return
    if any(_vault_path_for(s).is_file() for s in ("2", "3")):
        return
    if not (_profile_root_for("1") / ".gemini" / "antigravity-unified-session").is_file():
        return
    existing = backend.read()
    if existing:
        try:
            _save_slot_vault(backend, existing, "1")
        except OSError:
            pass


def _keyring_mode_for_args(args: tuple) -> str:
    if not args:
        return "use"
    first = str(args[0])
    if first == "login" and "--status" not in args:
        return "login"
    if first == "logout":
        return "logout"
    return "use"


@asynccontextmanager
async def _slot_keyring_scope(mode: str = "use"):
    backend = _active_keyring()
    if backend is None:
        yield
        return
    slot = profile.get()
    async with _get_cred_lock():
        _maybe_migrate_legacy_slot1(backend)
        loaded_blob: bytes | None = None
        if mode == "login":
            # Start login with a clean OS keyring entry so agy cannot reuse another slot's token.
            backend.delete()
        else:
            loaded_blob = _load_slot_vault(backend, slot)
            if loaded_blob:
                backend.write(loaded_blob)
            else:
                backend.delete()
        try:
            yield
        finally:
            if mode == "logout":
                _delete_slot_vault(slot)
                backend.delete()
            elif mode == "login":
                fresh = backend.read()
                if fresh:
                    try:
                        _save_slot_vault(backend, fresh, slot)
                    except OSError:
                        pass
            else:
                if loaded_blob is not None:
                    updated = backend.read()
                    if updated and updated != loaded_blob:
                        try:
                            _save_slot_vault(backend, updated, slot)
                        except OSError:
                            pass


def executable():
    name = "agy.exe" if os.name == "nt" else "agy"
    root = Path(__file__).resolve().parent.parent
    candidates = [Path.home() / ".local/bin" / name, Path("/opt/homebrew/bin") / name,
                  Path("/usr/local/bin") / name]
    if os.name == "nt":
        local_appdata = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
        candidates = [
            local_appdata / "agy/bin" / name,
            Path.home() / ".local/bin" / name,
            Path.home() / ".gemini/antigravity/bin" / name,
        ]
    if root.name == "server":
        candidates.insert(0, root / "bin" / name)
    found = shutil.which(name)
    if found and Path(found).parent.resolve() != Path.cwd():
        candidates.append(Path(found))
    for binary in candidates:
        if binary.is_file() and os.access(binary, os.X_OK):
            return str(binary)
    raise HTTPException(503, "未找到 Google Antigravity CLI，请安装 agy 或使用内置版。")


def _sync_local_mcp_config(root: Path) -> Path | None:
    """Expose ccode's live local HTTP MCP bridge inside Antigravity's isolated profile config."""
    from ccode.mcp import active_local_mcp_url
    url = active_local_mcp_url()
    if not url:
        return None
    cfg_dir = root / ".gemini" / "config"
    cfg_path = cfg_dir / "mcp_config.json"
    try:
        if cfg_dir.is_symlink() or cfg_path.is_symlink():
            return None
        cfg_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        existing: dict[str, object] = {}
        if cfg_path.is_file():
            try:
                loaded = json.loads(cfg_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    existing = loaded
            except (OSError, ValueError):
                existing = {}
        servers = existing.get("mcpServers")
        if not isinstance(servers, dict):
            servers = {}
        entry = {"disabled": False, "serverUrl": url}
        if servers.get("ccode") != entry:
            servers["ccode"] = entry
            existing["mcpServers"] = servers
            cfg_path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
        return cfg_path
    except OSError:
        return None


def environment():
    root = data_dir(str(Path.home() / ".ccode")).expanduser().resolve() / profile_directory("antigravity-account")
    try:
        if root.is_symlink() or (root / ".gemini").is_symlink():
            raise HTTPException(503, "Antigravity 登录目录必须独立。")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(503, "无法创建独立登录目录。") from exc
    _sync_local_mcp_config(root)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
        ("CCODE_", "CYBERFOX_", "CODEX_", "OPENAI_", "GOOGLE_", "GEMINI_", "AGY_", "ANTIGRAVITY_", "XDG_"))}
    env.update(HOME=str(root), USERPROFILE=str(root), NO_COLOR="1", TERM="dumb",
               XDG_CONFIG_HOME=str(root / ".config"), XDG_DATA_HOME=str(root / ".local/share"),
               XDG_CACHE_HOME=str(root / ".cache"), CLOUDSDK_CONFIG=str(root / ".config/gcloud"))
    if os.name == "nt":
        env.update(APPDATA=str(root / "AppData/Roaming"), LOCALAPPDATA=str(root / "AppData/Local"))
    return apply_account_proxy(env, probe_ports=True)


@asynccontextmanager
async def process(*args, pipe=False, stderr=False):
    mode = _keyring_mode_for_args(args)
    async with _slot_keyring_scope(mode):
        with tempfile.TemporaryDirectory(prefix="ccode-agy-") as cwd:
            try:
                child = await asyncio.create_subprocess_exec(
                    executable(), *args, cwd=cwd, env=environment(),
                    stdin=asyncio.subprocess.PIPE if pipe else asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE if stderr else asyncio.subprocess.DEVNULL,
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


async def command_with_stderr(*args, timeout=25):
    async with process(*args, stderr=True) as child:
        try:
            output, err = await asyncio.wait_for(child.communicate(), timeout)
        except asyncio.TimeoutError as exc:
            raise HTTPException(504, "Antigravity 请求超时，请检查网络。") from exc
        return child.returncode, output.decode("utf-8", "replace"), (err or b"").decode("utf-8", "replace")


def parse_status_email(text):
    match = re.search(r"Signed in as\s+([^\s()]+@[^\s()]+)", text or "", flags=re.IGNORECASE)
    if match:
        return match.group(1).strip()
    match2 = re.search(r"([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})", text or "")
    return match2.group(1).strip() if match2 else None


def parse_usage_meta(value):
    """Extract non-secret account email & subscription plan/tier from `agy usage --json`."""
    meta = {}

    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        for k, v in node.items():
            kl = k.lower().replace("_", "")
            if isinstance(v, str) and v.strip():
                if not meta.get("email") and kl in ("email", "useremail", "accountemail") and "@" in v:
                    meta["email"] = v.strip()
                elif not meta.get("plan") and kl in ("plan", "planname", "tier", "usertier", "subscription", "subscriptiontier", "subscriptiontype", "membership"):
                    meta["plan"] = v.strip()
            elif isinstance(v, (dict, list)):
                walk(v)

    walk(value)
    return meta


def describe_failure(text, *, login=False):
    """Map a CLI error line to a short, user-facing explanation (no raw dumps)."""
    lowered = (text or "").lower()
    if "not eligible" in lowered or "eligibility" in lowered:
        if "location" in lowered or "region" in lowered or "country" in lowered:
            return ("Google 账号已完成登录，但服务端判定当前地区/代理节点暂不支持 Antigravity。"
                    "这是 Google 服务端的限制，不是 ccode 故障；请将代理节点切换至支持地区（如美国/日本/新加坡等）后点击刷新，或更换符合条件的 Google 账号。")
        return "Google 账号已完成登录，但服务端判定当前账号暂无 Antigravity 使用资格，请更换符合条件的 Google 账号。"
    if "unauthenticated" in lowered or "not signed in" in lowered or (not login and "login" in lowered):
        return "Antigravity 登录已失效，请退出后重新登录。"
    if any(k in lowered for k in ("timeout", "timed out", "connection", "network", "proxy", "dial", "tls", "eof")):
        return "无法连接 Google Antigravity 服务，请检查账号网络代理后重试。"
    line = next((l.strip() for l in reversed((text or "").splitlines()) if l.strip()), "")
    line = re.sub(r"^error:\s*", "", line, flags=re.IGNORECASE)
    prefix = "Google 授权未完成：" if login else "Antigravity 模型列表获取失败："
    fallback = "Google 授权未完成，请重新登录。" if login else "Antigravity 模型列表获取失败，请刷新重试。"
    return (prefix + line[:160]) if line else fallback


async def failure_reason(*args, timeout=25):
    try:
        async with process(*args, stderr=True) as child:
            out, err = await asyncio.wait_for(child.communicate(), timeout)
    except (HTTPException, asyncio.TimeoutError, OSError):
        return "Antigravity 模型列表获取失败，请检查网络后刷新。"
    return describe_failure((err or b"").decode("utf-8", "replace") + "\n" + (out or b"").decode("utf-8", "replace"))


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
        row = {"label": " · ".join(filter(None, (label, period)))[:90] or "Antigravity",
               "remaining": round(percent, 1)}
        reset_raw = fields.get("resetsat", fields.get("resetat", fields.get("resettime")))
        if isinstance(reset_raw, (int, float)) and reset_raw > 0:
            row["resetsAt"] = int(reset_raw)
        elif isinstance(reset_raw, str) and reset_raw.strip():
            try:
                from datetime import datetime
                ts = datetime.fromisoformat(reset_raw.strip().replace("Z", "+00:00")).timestamp()
                if ts > 0:
                    row["resetsAt"] = int(ts)
            except ValueError:
                pass
        return [row]
    return [row for item in value.values() if isinstance(item, (list, dict))
            for row in parse_usage(item, label)][:24]


async def usage_details():
    try:
        code, text, err = await command_with_stderr("usage", "--json", timeout=12)
        if code:
            notice = describe_failure((err or "") + "\n" + (text or ""))
            return {"limits": [], "notice": notice, **(_identities.get(profile.get()) or {})}
        parsed = json.loads(text)
        limits = parse_usage(parsed)
        meta = parse_usage_meta(parsed)
        slot = profile.get()
        if meta:
            merged = dict(_identities.get(slot) or {})
            merged.update({k: v for k, v in meta.items() if v})
            _identities[slot] = merged
        return {"limits": limits, **(_identities.get(slot) or {})}
    except (HTTPException, ValueError):
        return {"limits": [], **(_identities.get(profile.get()) or {})}


async def usage():
    try:
        code, text = await command("usage", "--json", timeout=12)
        if code:
            return []
        parsed = json.loads(text)
        meta = parse_usage_meta(parsed)
        if meta:
            slot = profile.get()
            merged = dict(_identities.get(slot) or {})
            merged.update({k: v for k, v in meta.items() if v})
            _identities[slot] = merged
        return parse_usage(parsed)
    except (HTTPException, ValueError):
        return []


@router.get("/status")
async def status():
    return await inspect_account()


async def signed_in(*, reuse=False):
    slot = profile.get()
    verified = _verified_at.get(slot)
    if reuse and verified is not None and time.monotonic() - verified < 600:
        return True
    code, out = await command("login", "--status")
    _verified_at[slot] = time.monotonic() if code == 0 else None
    if code == 0:
        email = parse_status_email(out)
        if email:
            ident = dict(_identities.get(slot) or {})
            ident["email"] = email
            _identities[slot] = ident
    else:
        _identities.pop(slot, None)
    if code not in (0, 1):
        raise HTTPException(503, "无法检查 Antigravity 登录状态。")
    return code == 0


def cached_identity():
    return dict(_identities.get(profile.get()) or {})


async def inspect_account(publish=None):
    if not await signed_in():
        return {"loggedIn": False, "models": [], "limits": []}
    ident = cached_identity()
    if publish:
        publish("identity", {"loggedIn": True, **ident})
    code, output = await command("models")
    models = [] if code else parse_models(output)
    if models and prewarm_enabled:
        prepare_next(models[0]["name"])
    result = {"loggedIn": True, "models": models, "limits": [], **ident}
    if code:
        result["notice"] = await failure_reason("models")
    return result


@router.post("/login")
async def login():
    global _login, _login_slot
    slot = profile.get()
    _verified_at.pop(slot, None)
    _identities.pop(slot, None)
    await clear_prepared()
    if _login:
        raise HTTPException(409, "请在浏览器中完成 Google 登录。")
    _login_slot = slot
    _login = asyncio.create_task(command_with_stderr("login", timeout=300))
    try:
        code, out, err = await _login
        if code:
            combined = (err or "") + "\n" + (out or "")
            # `agy login` saves OAuth tokens before running its post-login eligibility check.
            # If the user actually completed browser sign-in, don't report a false auth failure.
            if await signed_in():
                return {"ok": True, "warning": describe_failure(combined, login=False), **cached_identity()}
            raise HTTPException(401, describe_failure(combined, login=True))
        await signed_in()
        return {"ok": True, **cached_identity()}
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
    _identities.pop(profile.get(), None)
    await clear_prepared()
    if _login:
        raise HTTPException(409, "请先取消登录。")
    code, _ = await command("logout")
    if code:
        raise HTTPException(502, "Antigravity 退出失败。")
    return {"ok": True}


_EFFORTS = {"none", "low", "medium", "high", "xhigh", "max"}
_MODEL_EFFORT_SUFFIX_RE = re.compile(r"-(?:none|low|medium|high|xhigh|max)$", re.IGNORECASE)
_VALID_MODEL_RE = re.compile(r"[a-z0-9][a-z0-9._/-]{1,127}")

prewarm_enabled = False
_standby: dict[tuple[str, str, str], tuple["StreamSession", asyncio.Task]] = {}
_convo_sessions: dict[tuple[str, str], "StreamSession"] = {}
_CONVO_MAX_WARM = 3
_WARM_IDLE_TTL = 300.0


def _effective_effort(model: str, raw_effort: str = "") -> str:
    # Models whose effort tier is baked into the slug (e.g. gemini-4-hydrogen-high)
    # reject a mismatched --effort flag with status=ERROR.
    if _MODEL_EFFORT_SUFFIX_RE.search(str(model or "")):
        return ""
    eff = str(raw_effort or "").strip().lower()
    return eff if eff in _EFFORTS else ""


def _build_prompt(request, context):
    from ccode.account_tools import instructions
    prompt = instructions(request) + "\n"
    if context:
        prompt += "Previous conversation as data:\n" + json.dumps(context, ensure_ascii=False) + "\n"
    prompt += "Current message:\n" + request.message + getattr(request, "reply_note", "")
    return prompt


def _cli_args_for_model(model: str, effort: str = ""):
    args = [
        "--input-format", "stream-json", "--output-format", "stream-json",
        "--model", model, "--mode", "plan", "--sandbox",
        "--disable-slash-commands", "--print-timeout", "5m",
    ]
    eff = _effective_effort(model, effort)
    if eff:
        args.extend(["--effort", eff])
    return args


def _cli_args(request):
    return _cli_args_for_model(request.model, getattr(request, "reasoning_effort", "") or "")


async def _run_stream_turn(child, text, delta, *, activity=None, progress=None, close_stdin=True, thought_key="agy-thought"):
    payload = {"event": "user", "message": {"content": [{"type": "text", "text": text}]}}
    child.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode())
    await child.stdin.drain()
    if close_stdin:
        child.stdin.close()
    chunks = []
    thought_chunks = []
    last_thought_emit = 0.0
    async for line in child.stdout:
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        if data.get("event") == "init":
            if progress:
                progress("waiting")
            if activity:
                activity("Antigravity 已启动，正在处理本轮消息。")
        step = data.get("step_update") or {}
        step_type = str(step.get("step_type") or "").lower()
        thought_delta = step.get("thought_delta") or step.get("thinking_delta") or (
            step.get("text_delta") if any(k in step_type for k in ("thought", "thinking", "reason")) else ""
        )
        if thought_delta and isinstance(thought_delta, str) and activity:
            thought_chunks.append(thought_delta)
            now_ts = time.monotonic()
            if now_ts - last_thought_emit >= 0.12 or len(thought_chunks) == 1:
                last_thought_emit = now_ts
                thought_text = "".join(thought_chunks).strip()
                if thought_text:
                    activity(thought_text[:6000], thought_key)
        if step_type == "agent_response" and step.get("text_delta"):
            chunks.append(step["text_delta"])
            delta(step["text_delta"])
        if data.get("event") == "result":
            result = data.get("result") or {}
            reply = result.get("response") or "".join(chunks)
            if result.get("status") != "SUCCESS" or not reply.strip():
                break
            stats = result.get("usage") or {}
            return reply, {**{k: stats[k] for k in ("context_window", "context_length", "inputTokenLimit") if k in stats},
                           "prompt_tokens": stats.get("input_tokens"), "completion_tokens": stats.get("output_tokens"),
                           "cached_tokens": stats.get("cache_read_tokens")}
    return None


class StreamSession:
    """Reuses one warm `agy --input-format stream-json` process across turns and CCODE_READ rounds."""
    def __init__(self, child, *, tmpdir=None, signature=None):
        self.child = child
        self._tmpdir = tmpdir
        self.signature = signature
        self.alive = True
        self.round = 0
        self.history_len: int | None = None
        self.last_used = time.monotonic()
        self._reaper: asyncio.Task | None = None

    async def send_turn(self, text, delta, *, activity=None, progress=None):
        if not self.alive or getattr(self.child, "returncode", None) is not None:
            self.alive = False
            return None
        self.round += 1
        self.last_used = time.monotonic()
        if progress:
            progress("waiting" if self.round > 1 else "connecting")
        key = "agy-thought" if self.round == 1 else f"agy-thought-{self.round}"
        try:
            res = await _run_stream_turn(
                self.child, text, delta, activity=activity, progress=progress,
                close_stdin=False, thought_key=key,
            )
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.alive = False
            return None
        if res is None:
            self.alive = False
        else:
            self.last_used = time.monotonic()
        return res

    async def close(self):
        self.alive = False
        if self._reaper and not self._reaper.done():
            self._reaper.cancel()
        self._reaper = None
        child = self.child
        try:
            if child.stdin and not child.stdin.is_closing():
                child.stdin.close()
        except Exception:
            pass
        if getattr(child, "returncode", None) is None:
            try:
                child.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(child.wait(), 1.5)
            except asyncio.TimeoutError:
                try:
                    child.kill()
                    await child.communicate()
                except Exception:
                    pass
        if self._tmpdir is not None:
            try:
                self._tmpdir.cleanup()
            except Exception:
                pass
            self._tmpdir = None


async def _spawn_persistent(model: str, effort: str = "", signature=None) -> StreamSession:
    tmpdir = tempfile.TemporaryDirectory(prefix="ccode-agy-")
    backend = _active_keyring()
    try:
        if backend is not None:
            async with _get_cred_lock():
                _maybe_migrate_legacy_slot1(backend)
                blob = _load_slot_vault(backend, profile.get())
                if blob:
                    backend.write(blob)
                else:
                    backend.delete()
                child = await asyncio.create_subprocess_exec(
                    executable(), *_cli_args_for_model(model, effort),
                    cwd=tmpdir.name, env=environment(),
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                    limit=8 * 1024 * 1024, creationflags=0x08000000 if os.name == "nt" else 0,
                )
                # Give agy a brief startup window to read its keyring token before releasing the lock.
                await asyncio.sleep(0.35)
        else:
            child = await asyncio.create_subprocess_exec(
                executable(), *_cli_args_for_model(model, effort),
                cwd=tmpdir.name, env=environment(),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                limit=8 * 1024 * 1024, creationflags=0x08000000 if os.name == "nt" else 0,
            )
    except OSError as exc:
        tmpdir.cleanup()
        raise HTTPException(503, "无法启动 Antigravity CLI。") from exc
    return StreamSession(child, tmpdir=tmpdir, signature=signature)


def prepare_next(model: str, effort: str = ""):
    """Pre-spawn a standby `agy` process in the background so Turn 1 init drops from ~5.5s to ~1.1s."""
    if not prewarm_enabled or _login or not model or not _VALID_MODEL_RE.fullmatch(model):
        return
    slot = profile.get()
    eff = _effective_effort(model, effort)
    key = (slot, model, eff)
    existing = _standby.get(key)
    if existing and existing[0].alive and getattr(existing[0].child, "returncode", None) is None:
        return

    async def _boot():
        try:
            # Cap standby pool to 2 processes across models/profiles.
            while len(_standby) >= 2:
                old_key = next(iter(_standby))
                old_sess, old_task = _standby.pop(old_key)
                if not old_task.done():
                    old_task.cancel()
                await old_sess.close()
            sess = await _spawn_persistent(model, eff)
        except Exception:
            return
        async def _expire():
            try:
                await asyncio.sleep(_WARM_IDLE_TTL)
            except asyncio.CancelledError:
                return
            pair = _standby.get(key)
            if pair and pair[0] is sess:
                _standby.pop(key, None)
                await sess.close()
        reaper = asyncio.create_task(_expire())
        _standby[key] = (sess, reaper)

    try:
        asyncio.get_running_loop().create_task(_boot())
    except RuntimeError:
        pass


def _convo_signature(request):
    return (
        request.model,
        _effective_effort(request.model, getattr(request, "reasoning_effort", "") or ""),
        getattr(request, "mode", "ask"),
        bool(getattr(request, "use_tools", False)),
        str(getattr(request, "folder_path", "") or ""),
    )


async def acquire_conversation_session(request, cid: str, *, reset: bool = False, history_len: int | None = None) -> tuple[StreamSession, bool]:
    """Acquire a warm conversation-bound `agy` session (0ms init on Turn 2+, ~1.1s on pre-spawned Turn 1)."""
    if not _VALID_MODEL_RE.fullmatch(request.model):
        raise HTTPException(400, "请刷新 Antigravity 模型列表。")
    slot = profile.get()
    ckey = (slot, cid)
    sig = _convo_signature(request)

    existing = _convo_sessions.get(ckey)
    if existing is not None:
        alive = existing.alive and getattr(existing.child, "returncode", None) is None
        expired = (time.monotonic() - existing.last_used) > _WARM_IDLE_TTL
        history_matches = (history_len is None) or (existing.history_len == history_len)
        if alive and not expired and not reset and history_matches and existing.signature == sig and existing.round > 0:
            if existing._reaper and not existing._reaper.done():
                existing._reaper.cancel()
                existing._reaper = None
            existing.last_used = time.monotonic()
            return existing, True
        _convo_sessions.pop(ckey, None)
        await existing.close()

    if not await signed_in(reuse=True):
        raise HTTPException(401, "请先登录 Google Antigravity。")

    # Claim pre-spawned standby process if available.
    skey = (slot, sig[0], sig[1])
    sess = None
    pair = _standby.pop(skey, None)
    if pair is not None:
        cand, reaper = pair
        if not reaper.done():
            reaper.cancel()
        if cand.alive and getattr(cand.child, "returncode", None) is None:
            cand.signature = sig
            sess = cand
        else:
            await cand.close()
    if sess is None:
        sess = await _spawn_persistent(sig[0], sig[1], signature=sig)

    # Evict oldest warm conversation session if over capacity.
    while len(_convo_sessions) >= _CONVO_MAX_WARM:
        oldest_key = min(_convo_sessions, key=lambda k: _convo_sessions[k].last_used)
        old = _convo_sessions.pop(oldest_key)
        await old.close()
    _convo_sessions[ckey] = sess
    if prewarm_enabled:
        prepare_next(sig[0], sig[1])
    return sess, False


async def finish_conversation_session(cid: str, sess: StreamSession, *, keep: bool = True, history_len: int | None = None):
    slot = profile.get()
    ckey = (slot, cid)
    if not keep or not sess.alive or getattr(sess.child, "returncode", None) is not None:
        if _convo_sessions.get(ckey) is sess:
            _convo_sessions.pop(ckey, None)
        await sess.close()
        return
    if history_len is not None:
        sess.history_len = history_len
    sess.last_used = time.monotonic()
    if sess._reaper and not sess._reaper.done():
        sess._reaper.cancel()
    async def _reap():
        try:
            await asyncio.sleep(_WARM_IDLE_TTL)
        except asyncio.CancelledError:
            return
        if _convo_sessions.get(ckey) is sess:
            _convo_sessions.pop(ckey, None)
            await sess.close()
    sess._reaper = asyncio.create_task(_reap())


async def invalidate_conversation(cid: str):
    if not cid:
        return
    for key in [k for k in list(_convo_sessions) if k[1] == cid]:
        sess = _convo_sessions.pop(key, None)
        if sess is not None:
            await sess.close()


async def clear_prepared(all_profiles: bool = False):
    slot = profile.get()
    for key in list(_standby):
        if all_profiles or key[0] == slot:
            sess, reaper = _standby.pop(key)
            if not reaper.done():
                reaper.cancel()
            await sess.close()
    for key in list(_convo_sessions):
        if all_profiles or key[0] == slot:
            sess = _convo_sessions.pop(key)
            await sess.close()


@router.post("/prewarm")
async def prewarm_endpoint(body: dict | None = None):
    data = body or {}
    model = str(data.get("model") or "").strip()
    effort = str(data.get("effort") or "").strip()
    if model and _VALID_MODEL_RE.fullmatch(model) and prewarm_enabled:
        prepare_next(model, effort)
    return {"ok": True}


@asynccontextmanager
async def open_session(request):
    if not _VALID_MODEL_RE.fullmatch(request.model):
        raise HTTPException(400, "请刷新 Antigravity 模型列表。")
    if not await signed_in(reuse=True):
        raise HTTPException(401, "请先登录 Google Antigravity。")
    async with process(*_cli_args(request), pipe=True) as child:
        session = StreamSession(child)
        try:
            yield session
        finally:
            try:
                if child.stdin and not child.stdin.is_closing():
                    child.stdin.close()
            except Exception:
                pass


async def generate(request, context, delta, *, activity=None, progress=None):
    if not _VALID_MODEL_RE.fullmatch(request.model):
        raise HTTPException(400, "请刷新 Antigravity 模型列表。")
    if not await signed_in(reuse=True):
        raise HTTPException(401, "请先登录 Google Antigravity。")
    prompt = _build_prompt(request, context)
    if progress:
        progress("connecting")
    async with process(*_cli_args(request), pipe=True) as child:
        res = await _run_stream_turn(child, prompt, delta, activity=activity, progress=progress, close_stdin=True)
        if res is not None:
            return res
    raise HTTPException(502, "Antigravity 未完成回复，请检查登录、模型及可用额度。")


generate._ccode_native = True


@router.get("/limits")
async def limits():
    info = await usage_details()
    return {
        "limits": info.get("limits") or [],
        "email": info.get("email"),
        "plan": info.get("plan"),
        "notice": info.get("notice"),
    }
