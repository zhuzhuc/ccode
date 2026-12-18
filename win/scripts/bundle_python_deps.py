"""Copy the exact transitive runtime dependency closure of requirements.txt into a standalone site-packages directory."""
from __future__ import annotations

import importlib.metadata as md
import pathlib
import re
import shutil
import sys


def resolve_closure(req_file: pathlib.Path) -> dict[str, set[str]]:
    roots: list[tuple[str, set[str]]] = []
    for raw in req_file.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        m = re.match(r"^([A-Za-z0-9_.-]+)(?:\[([^\]]+)\])?", line)
        if m:
            extras = {e.strip().lower() for e in (m.group(2) or "").split(",") if e.strip()}
            roots.append((m.group(1), extras))

    seen: dict[str, set[str]] = {}
    queue = list(roots)
    while queue:
        name, wanted_extras = queue.pop(0)
        try:
            dist = md.distribution(name)
        except md.PackageNotFoundError:
            continue
        key = dist.metadata["Name"].lower().replace("_", "-")
        prev = seen.get(key)
        if prev is not None and wanted_extras.issubset(prev):
            continue
        merged = (prev or set()) | wanted_extras
        seen[key] = merged
        for req in (dist.requires or []):
            dep_part, _, marker = req.partition(";")
            marker_l = marker.lower()
            if "extra ==" in marker_l or "extra==" in marker_l:
                em = re.search(r'extra\s*==\s*["\']([^"\']+)["\']', marker_l)
                if not em or em.group(1) not in merged:
                    continue
            if "sys_platform" in marker_l and "win32" not in marker_l and "!=" not in marker_l:
                continue
            if 'os_name == "posix"' in marker_l or "os_name == 'posix'" in marker_l:
                continue
            dm = re.match(r"^\s*([A-Za-z0-9_.-]+)(?:\[([^\]]+)\])?", dep_part)
            if dm:
                sub_extras = {e.strip().lower() for e in (dm.group(2) or "").split(",") if e.strip()}
                queue.append((dm.group(1), sub_extras))
    return seen


def copy_closure(req_file: pathlib.Path, dst_site: pathlib.Path) -> tuple[list[str], int]:
    seen = resolve_closure(req_file)
    dst_site.mkdir(parents=True, exist_ok=True)
    copied = 0
    for key in sorted(seen):
        dist = md.distribution(key)
        for rel in (dist.files or []):
            rel_str = str(rel).replace("\\", "/")
            if (
                rel_str.startswith("..")
                or "/__pycache__/" in rel_str
                or rel_str.endswith((".pyc", ".pyo", ".pdb"))
            ):
                continue
            src = pathlib.Path(dist.locate_file(rel))
            if not src.is_file():
                continue
            dst = dst_site / pathlib.Path(*rel.parts)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied += 1
    return sorted(seen), copied


def main() -> None:
    req_file = pathlib.Path(sys.argv[1])
    dst_site = pathlib.Path(sys.argv[2])
    pkgs, copied = copy_closure(req_file, dst_site)
    print(f"Copied {len(pkgs)} runtime distributions ({copied} files): {', '.join(pkgs)}")


if __name__ == "__main__":
    main()
