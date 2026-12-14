"""Content fingerprint shared by the native bundle, backend and static assets."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

_TEXT_CODE_SUFFIXES = {".py", ".js", ".css", ".html", ".svg"}
_BINARY_ASSET_SUFFIXES = {".png", ".woff", ".woff2", ".ttf"}


def source_build_id(root: Path | None = None) -> str:
    explicit = os.environ.get("CCODE_BUILD_ID") or os.environ.get("CYBERFOX_BUILD_ID")
    if root is None and explicit:
        return explicit.strip()[:16]
    base = root or Path(__file__).parent
    if root is None:
        for candidate in (base / "build-id.txt", base.parent / "build-id.txt", base.parent.parent / "build-id.txt"):
            if candidate.is_file():
                text = candidate.read_text(encoding="utf-8-sig", errors="ignore").strip()
                if text:
                    return text[:16]
    digest = hashlib.sha256()
    for path in sorted(base.rglob("*")):
        if "__pycache__" in path.parts or not path.is_file():
            continue
        suffix = path.suffix
        if suffix in _TEXT_CODE_SUFFIXES:
            digest.update(path.relative_to(base).as_posix().encode())
            digest.update(path.read_bytes())
        elif suffix in _BINARY_ASSET_SUFFIXES:
            stat = path.stat()
            digest.update(f"{path.relative_to(base).as_posix()}:{stat.st_size}".encode())
    return digest.hexdigest()[:16]


BUILD_ID = source_build_id()
