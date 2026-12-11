"""Small, atomic local configuration helpers, dynamic env resolution, and tuned SQLite."""
from __future__ import annotations

import base64
import ctypes
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


def env(name: str, default: str | None = None) -> str | None:
    """Read CCODE_<name> first, falling back to legacy CYBERFOX_<name> dynamically."""
    key = name[6:] if name.startswith("CCODE_") else name[9:] if name.startswith("CYBERFOX_") else name
    val = os.environ.get(f"CCODE_{key}")
    if val is not None:
        return val
    return os.environ.get(f"CYBERFOX_{key}", default)


def data_dir(default: str | None = None) -> Path:
    """Resolve runtime data directory dynamically."""
    raw = env("DATA_DIR")
    return Path(raw) if raw else Path(default if default is not None else os.getcwd())


def config_candidates(filename: str, env_key: str | None = None) -> list[Path]:
    """Ordered candidate config files: explicit env override, CWD, ~/.ccode, ~/.cyberfox."""
    candidates: list[Path] = []
    if env_key:
        override = env(env_key)
        if override:
            candidates.append(Path(override).expanduser())
    home = Path.home()
    candidates.extend([
        Path(filename),
        home / ".ccode" / filename,
        home / ".cyberfox" / filename,
    ])
    return candidates


def writable_config_path(candidates: list[Path]) -> Path:
    return next((path for path in candidates if path.is_file()), candidates[0])


def replace_file_atomic(src: str | Path, dst: str | Path) -> None:
    """Atomic file replacement resilient to transient Windows Defender / Indexer locks."""
    if os.name != "nt":
        os.replace(src, dst)
        return
    delay = 0.015
    for attempt in range(5):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(delay)
            delay *= 2


def write_json_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        replace_file_atomic(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


_WAL_INITIALIZED: set[str] = set()


def connect_sqlite(path: str | Path, timeout: float = 10.0) -> sqlite3.Connection:
    """Open a SQLite connection with WAL, NORMAL sync, busy_timeout, and memory temp_store."""
    resolved = Path(path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    key = str(resolved)
    db = sqlite3.connect(resolved, timeout=timeout)
    if key not in _WAL_INITIALIZED or not resolved.exists():
        db.execute("PRAGMA journal_mode=WAL")
        _WAL_INITIALIZED.add(key)
    # Connection-scoped pragmas must be applied on every connection.
    db.execute("PRAGMA synchronous=NORMAL")
    db.execute(f"PRAGMA busy_timeout={max(1000, int(timeout * 1000))}")
    db.execute("PRAGMA temp_store=MEMORY")
    db.execute("PRAGMA cache_size=-4000")
    db.execute("PRAGMA foreign_keys=ON")
    return db


# ─── Encrypted Local Provider API Key Vault ─────────────────────────────────

_CREDENTIAL_PROVIDERS = ("openai", "deepseek", "groq", "custom")
_PROVIDER_ENV_KEYS = {
    "openai": "OPENAI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "groq": "GROQ_API_KEY",
}


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_protect(plaintext: str) -> str | None:
    """Encrypt UTF-8 string using Windows DPAPI bound to the current user account."""
    if os.name != "nt":
        return None
    raw = plaintext.encode("utf-8")
    if not raw:
        return ""
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        # CRYPTPROTECT_UI_FORBIDDEN = 0x1
        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob), "ccode-api-key", None, None, None, 0x1, ctypes.byref(out_blob)
        )
        if not ok:
            return None
        try:
            encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
            return base64.b64encode(encrypted).decode("ascii")
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def _dpapi_unprotect(encoded: str) -> str:
    """Decrypt a Windows DPAPI base64 payload."""
    if os.name != "nt" or not encoded:
        return ""
    try:
        raw = base64.b64decode(encoded.encode("ascii"))
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(raw, len(raw))
        in_blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, None, None, None, 0x1, ctypes.byref(out_blob)
        )
        if not ok:
            return ""
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData).decode("utf-8", errors="ignore")
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return ""


_MAC_KEYCHAIN_SERVICE = "ccode.api_key"


def _use_mac_keychain() -> bool:
    """Use macOS Keychain unless tests/caller explicitly isolate CREDENTIALS_PATH."""
    return sys.platform == "darwin" and not env("CREDENTIALS_PATH")


def _keychain_set(provider: str, plaintext: str) -> bool:
    if not _use_mac_keychain():
        return False
    try:
        r = subprocess.run(
            ["/usr/bin/security", "add-generic-password", "-U", "-s", _MAC_KEYCHAIN_SERVICE, "-a", provider, "-w", plaintext],
            capture_output=True, text=True, timeout=5, check=False,
        )
        return r.returncode == 0
    except Exception:
        return False


def _keychain_get(provider: str) -> str:
    if not _use_mac_keychain():
        return ""
    try:
        r = subprocess.run(
            ["/usr/bin/security", "find-generic-password", "-s", _MAC_KEYCHAIN_SERVICE, "-a", provider, "-w"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _keychain_delete(provider: str) -> None:
    if not _use_mac_keychain():
        return
    try:
        subprocess.run(
            ["/usr/bin/security", "delete-generic-password", "-s", _MAC_KEYCHAIN_SERVICE, "-a", provider],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except Exception:
        pass


def credentials_path() -> Path:
    """Resolve local credential vault path outside project repositories."""
    explicit = env("CREDENTIALS_PATH")
    if explicit:
        return Path(explicit).expanduser()
    raw_dir = env("DATA_DIR")
    if raw_dir:
        return Path(raw_dir).expanduser() / "provider_keys.json"
    return Path.home() / ".ccode" / "provider_keys.json"


def mask_api_key(key: str) -> str:
    clean = (key or "").strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return "••••" + clean[-2:] if len(clean) >= 4 else "••••"
    prefix = clean[:3] if clean.startswith("sk-") else clean[:2]
    return f"{prefix}••••{clean[-4:]}"


def _read_credential_store() -> dict[str, Any]:
    path = credentials_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_saved_api_key(provider: str) -> str:
    prov = (provider or "").strip().lower()
    if prov not in _CREDENTIAL_PROVIDERS:
        return ""
    store = _read_credential_store()
    entry = store.get(prov)
    if isinstance(entry, str):
        return entry.strip()
    if not isinstance(entry, dict):
        return ""
    enc = str(entry.get("enc") or "")
    val = str(entry.get("v") or "")
    if enc == "keychain":
        return _keychain_get(prov)
    if not val:
        return ""
    if enc == "dpapi":
        return _dpapi_unprotect(val).strip()
    return val.strip()


def set_saved_api_key(provider: str, api_key: str) -> dict[str, dict[str, Any]]:
    prov = (provider or "").strip().lower()
    if prov not in _CREDENTIAL_PROVIDERS:
        raise ValueError(f"Unsupported provider: {provider}")
    store = _read_credential_store()
    clean = (api_key or "").strip()
    if not clean:
        store.pop(prov, None)
        _keychain_delete(prov)
    else:
        protected = _dpapi_protect(clean)
        if protected:
            store[prov] = {"enc": "dpapi", "v": protected, "updated_at": int(time.time())}
        elif _keychain_set(prov, clean):
            store[prov] = {"enc": "keychain", "v": "", "updated_at": int(time.time())}
        else:
            store[prov] = {"enc": "plain", "v": clean, "updated_at": int(time.time())}
    path = credentials_path()
    write_json_atomic(path, store)
    if os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return list_saved_credentials()


def list_saved_credentials() -> dict[str, dict[str, Any]]:
    store = _read_credential_store()
    result: dict[str, dict[str, Any]] = {}
    for prov in _CREDENTIAL_PROVIDERS:
        saved_val = get_saved_api_key(prov)
        env_name = _PROVIDER_ENV_KEYS.get(prov, "")
        env_val = os.environ.get(env_name, "").strip() if env_name else ""
        entry = store.get(prov)
        encrypted = isinstance(entry, dict) and entry.get("enc") in {"dpapi", "keychain"}
        result[prov] = {
            "saved": bool(saved_val),
            "masked": mask_api_key(saved_val) if saved_val else (mask_api_key(env_val) if env_val else ""),
            "encrypted": bool(saved_val and encrypted),
            "env_configured": bool(env_val),
        }
    return result
