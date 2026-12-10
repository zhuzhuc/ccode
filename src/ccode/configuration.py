"""Small, atomic local configuration helpers, dynamic env resolution, and tuned SQLite."""
from __future__ import annotations

import json
import os
import sqlite3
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
