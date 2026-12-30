"""Scoped Git SCM engine with structured unified diff hunk slicing and hunk-level accept/reject."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

_HUNK_HEADER_RE = re.compile(
    r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$"
)
_DIFF_GIT_RE = re.compile(r"^diff --git a/(.+) b/(.+)$")


def _clean_git_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("LC_ALL", "C.UTF-8")
    return env


def _run_git(
    root: str | Path,
    *args: str,
    input_bytes: bytes | None = None,
    timeout: int = 20,
    check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise ValueError("项目目录不存在")
    hooks_path = "NUL" if os.name == "nt" else "/dev/null"
    extra: dict[str, Any] = (
        {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
        if os.name == "nt"
        else {}
    )
    cmd = [
        "git",
        "-c",
        f"core.hooksPath={hooks_path}",
        "-c",
        "color.ui=false",
        "-c",
        "core.quotepath=false",
        "-C",
        str(root_path),
        *args,
    ]
    try:
        proc = subprocess.run(
            cmd,
            input=input_bytes,
            capture_output=True,
            env=_clean_git_env(),
            timeout=timeout,
            **extra,
        )
    except FileNotFoundError as exc:
        raise ValueError("未找到 git 可执行文件") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Git 命令执行超时") from exc
    if check and proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip() or proc.stdout.decode("utf-8", "replace").strip()
        raise ValueError(err or "Git 操作失败")
    return proc


def _validate_rel_path(root: str | Path, rel_path: str) -> str:
    if not isinstance(rel_path, str) or not rel_path.strip() or "\0" in rel_path:
        raise ValueError("无效的文件路径")
    norm = rel_path.strip().replace("\\", "/")
    p = Path(norm)
    if p.is_absolute() or ".." in p.parts or ".git" in p.parts:
        raise ValueError(f"路径超出当前项目范围：{rel_path}")
    root_path = Path(root).resolve()
    full = (root_path / p).resolve(strict=False)
    if not full.is_relative_to(root_path):
        raise ValueError(f"路径超出当前项目范围：{rel_path}")
    return p.as_posix()


def is_git_repo(root: str | Path) -> bool:
    try:
        proc = _run_git(root, "rev-parse", "--is-inside-work-tree", check=False)
        return proc.returncode == 0 and proc.stdout.decode("utf-8", "replace").strip() == "true"
    except ValueError:
        return False


def parse_unified_hunks(diff_text: str) -> list[dict[str, Any]]:
    """Parse a unified diff into per-file sections with addressable hunks."""
    if not diff_text:
        return []

    raw_lines = diff_text.splitlines(keepends=True)
    files: list[dict[str, Any]] = []
    cur_file: dict[str, Any] | None = None
    cur_hunk: dict[str, Any] | None = None

    def _finish_hunk() -> None:
        nonlocal cur_hunk
        if cur_file is not None and cur_hunk is not None:
            cur_hunk["patch"] = build_single_hunk_patch(cur_file["header_lines"], cur_hunk)
            cur_file["hunks"].append(cur_hunk)
        cur_hunk = None

    def _finish_file() -> None:
        nonlocal cur_file
        _finish_hunk()
        if cur_file is not None:
            files.append(cur_file)
        cur_file = None

    def _ensure_file(fallback_path: str = "") -> dict[str, Any]:
        nonlocal cur_file
        if cur_file is None:
            cur_file = {
                "path": fallback_path,
                "old_path": fallback_path,
                "new_path": fallback_path,
                "header_lines": [],
                "binary": False,
                "hunks": [],
            }
        return cur_file

    for line in raw_lines:
        stripped = line.rstrip("\r\n")
        if stripped.startswith("diff --git "):
            _finish_file()
            m = _DIFF_GIT_RE.match(stripped)
            old_p = m.group(1) if m else ""
            new_p = m.group(2) if m else ""
            cur_file = {
                "path": new_p or old_p,
                "old_path": old_p,
                "new_path": new_p,
                "header_lines": [line],
                "binary": False,
                "hunks": [],
            }
            continue

        if cur_hunk is None and stripped.startswith("--- "):
            f = _ensure_file()
            f["header_lines"].append(line)
            cand = stripped[4:].split("\t", 1)[0].strip()
            if cand.startswith("a/"):
                cand = cand[2:]
            if cand and cand != "/dev/null":
                f["old_path"] = cand
                if not f["path"]:
                    f["path"] = cand
            continue

        if cur_hunk is None and stripped.startswith("+++ "):
            f = _ensure_file()
            f["header_lines"].append(line)
            cand = stripped[4:].split("\t", 1)[0].strip()
            if cand.startswith("b/"):
                cand = cand[2:]
            if cand and cand != "/dev/null":
                f["new_path"] = cand
                f["path"] = cand
            continue

        m_hunk = _HUNK_HEADER_RE.match(stripped)
        if m_hunk:
            f = _ensure_file()
            _finish_hunk()
            old_start = int(m_hunk.group(1))
            old_lines = int(m_hunk.group(2)) if m_hunk.group(2) is not None else 1
            new_start = int(m_hunk.group(3))
            new_lines = int(m_hunk.group(4)) if m_hunk.group(4) is not None else 1
            idx = len(f["hunks"])
            cur_hunk = {
                "id": f"{f['path']}#hunk-{idx}",
                "index": idx,
                "path": f["path"],
                "header": stripped,
                "header_raw": line,
                "old_start": old_start,
                "old_lines": old_lines,
                "new_start": new_start,
                "new_lines": new_lines,
                "added": 0,
                "removed": 0,
                "lines": [],
                "raw_lines": [],
            }
            continue

        if cur_hunk is not None:
            if stripped.startswith("+") or stripped.startswith("-") or stripped.startswith(" ") or stripped.startswith("\\"):
                cur_hunk["lines"].append(stripped)
                cur_hunk["raw_lines"].append(line)
                if stripped.startswith("+"):
                    cur_hunk["added"] += 1
                elif stripped.startswith("-"):
                    cur_hunk["removed"] += 1
            else:
                # Non-hunk trailing line ends current hunk
                _finish_hunk()
        elif cur_file is not None:
            cur_file["header_lines"].append(line)
            if stripped.startswith("Binary files ") or stripped == "GIT binary patch":
                cur_file["binary"] = True

    _finish_file()
    return files


def build_single_hunk_patch(file_header: list[str], hunk: dict[str, Any]) -> str:
    """Build a standalone, `git apply`-compatible patch for a single parsed hunk."""
    parts: list[str] = []
    for hline in file_header:
        parts.append(hline if hline.endswith("\n") else hline + "\n")
    h_raw = hunk.get("header_raw") or (hunk["header"] + "\n")
    parts.append(h_raw if h_raw.endswith("\n") else h_raw + "\n")
    raw_lines = hunk.get("raw_lines")
    if raw_lines is not None:
        for rl in raw_lines:
            parts.append(rl if rl.endswith("\n") else rl + "\n")
    else:
        for ln in hunk.get("lines", []):
            parts.append(ln + "\n")
    text = "".join(parts)
    if text and not text.endswith("\n"):
        text += "\n"
    return text


def apply_hunk_to_text(current_text: str, hunk: dict[str, Any], *, reverse: bool = False) -> str:
    """Apply or reverse a single parsed unified diff hunk directly against UTF-8 text.

    Used by TaskStudio hunk-level accept/reject so non-Git projects also support hunk review.
    """
    raw_lines = hunk.get("raw_lines")
    if raw_lines is None:
        raw_lines = [ln + "\n" for ln in hunk.get("lines", [])]

    expected: list[str] = []
    replacement: list[str] = []
    expected_no_nl = False
    replacement_no_nl = False

    last_kind = ""
    for line in raw_lines:
        if line.startswith("\\"):
            if last_kind == "expected":
                expected_no_nl = True
            elif last_kind == "replacement":
                replacement_no_nl = True
            elif last_kind == "both":
                expected_no_nl = True
                replacement_no_nl = True
            continue
        prefix = line[:1]
        body = line[1:]
        if not reverse:
            if prefix == " ":
                expected.append(body)
                replacement.append(body)
                last_kind = "both"
            elif prefix == "-":
                expected.append(body)
                last_kind = "expected"
            elif prefix == "+":
                replacement.append(body)
                last_kind = "replacement"
        else:
            if prefix == " ":
                expected.append(body)
                replacement.append(body)
                last_kind = "both"
            elif prefix == "+":
                expected.append(body)
                last_kind = "expected"
            elif prefix == "-":
                replacement.append(body)
                last_kind = "replacement"

    if expected_no_nl and expected:
        expected[-1] = expected[-1].rstrip("\r\n")
    if replacement_no_nl and replacement:
        replacement[-1] = replacement[-1].rstrip("\r\n")

    # Normalize CRLF vs LF matching cleanly while preserving current text's EOL style
    lines = current_text.splitlines(keepends=True)

    def _norm(seq: list[str]) -> list[str]:
        return [s.rstrip("\r\n") for s in seq]

    norm_lines = _norm(lines)
    norm_exp = _norm(expected)
    start_hint = max(0, (hunk["new_start"] if reverse else hunk["old_start"]) - 1)

    if not norm_exp:
        pos = min(start_hint, len(lines))
        lines[pos:pos] = replacement
        return "".join(lines)

    # Search at exact hint first, then expand outward
    match_idx: int | None = None
    span = len(norm_exp)
    if start_hint + span <= len(norm_lines) and norm_lines[start_hint : start_hint + span] == norm_exp:
        match_idx = start_hint
    else:
        max_offset = max(start_hint, len(norm_lines) - start_hint)
        for delta in range(1, max_offset + 1):
            for cand in (start_hint - delta, start_hint + delta):
                if 0 <= cand and cand + span <= len(norm_lines):
                    if norm_lines[cand : cand + span] == norm_exp:
                        match_idx = cand
                        break
            if match_idx is not None:
                break

    if match_idx is None:
        raise ValueError("当前文件内容与目标变更块不匹配，可能已在其他位置修改")

    # Preserve whether the file ends with a newline if modifying at EOF
    if not expected_no_nl and replacement_no_nl and replacement:
        replacement[-1] = replacement[-1].rstrip("\r\n")
    elif expected_no_nl and not replacement_no_nl and replacement and not replacement[-1].endswith("\n"):
        replacement[-1] = replacement[-1] + "\n"

    updated = lines[:match_idx] + replacement + lines[match_idx + span :]
    return "".join(updated)


def git_status(root: str | Path) -> dict[str, Any]:
    """Return structured Git status: branch, ahead/behind, staged, unstaged, untracked."""
    root_path = Path(root).resolve()
    if not is_git_repo(root_path):
        return {
            "is_repo": False,
            "root": str(root_path),
            "branch": None,
            "ahead": 0,
            "behind": 0,
            "staged": [],
            "unstaged": [],
            "untracked": [],
            "clean": True,
        }

    proc = _run_git(root_path, "status", "--porcelain=v1", "-b", "--untracked-files=all")
    text = proc.stdout.decode("utf-8", "replace")
    lines = text.splitlines()

    branch: str | None = None
    upstream: str | None = None
    ahead = 0
    behind = 0
    staged: list[dict[str, str]] = []
    unstaged: list[dict[str, str]] = []
    untracked: list[dict[str, str]] = []

    if lines and lines[0].startswith("## "):
        header = lines[0][3:].strip()
        if header.startswith("No commits yet on "):
            branch = header[len("No commits yet on ") :].strip()
        elif header.startswith("HEAD (no branch)"):
            branch = "HEAD (detached)"
        else:
            branch_part = header
            bracket = ""
            if " [" in header and header.endswith("]"):
                branch_part, bracket = header.rsplit(" [", 1)
                bracket = bracket[:-1]
            if "..." in branch_part:
                branch, upstream = branch_part.split("...", 1)
            else:
                branch = branch_part
            if bracket:
                m_a = re.search(r"ahead (\d+)", bracket)
                m_b = re.search(r"behind (\d+)", bracket)
                if m_a:
                    ahead = int(m_a.group(1))
                if m_b:
                    behind = int(m_b.group(1))
        lines = lines[1:]

    for raw in lines:
        if len(raw) < 4:
            continue
        x, y = raw[0], raw[1]
        path_field = raw[3:]
        if " -> " in path_field:
            old_p, new_p = path_field.split(" -> ", 1)
            rel = new_p.strip()
            orig = old_p.strip()
        else:
            rel = path_field.strip()
            orig = ""
        if x == "?" and y == "?":
            untracked.append({"path": rel, "status": "??"})
            continue
        if x != " " and x != "?":
            item = {"path": rel, "status": x}
            if orig:
                item["orig_path"] = orig
            staged.append(item)
        if y != " " and y != "?":
            item = {"path": rel, "status": y}
            if orig:
                item["orig_path"] = orig
            unstaged.append(item)

    return {
        "is_repo": True,
        "root": str(root_path),
        "branch": branch,
        "upstream": upstream,
        "ahead": ahead,
        "behind": behind,
        "staged": staged,
        "unstaged": unstaged,
        "untracked": untracked,
        "clean": not (staged or unstaged or untracked),
    }


def git_log(root: str | Path, *, limit: int = 30, path: str | None = None) -> dict[str, Any]:
    """Return recent commit history with short hash, author, date, subject, and stat counts."""
    root_path = Path(root).resolve()
    if not is_git_repo(root_path):
        return {"is_repo": False, "root": str(root_path), "commits": []}

    bound = max(1, min(100, int(limit or 30)))
    args = [
        "log",
        f"-n{bound}",
        "--date=iso-strict",
        "--pretty=format:%x1e%H%x1f%h%x1f%an%x1f%ae%x1f%ad%x1f%s%x1f",
        "--numstat",
    ]
    if path:
        rel = _validate_rel_path(root_path, path)
        args.extend(["--", rel])

    proc = _run_git(root_path, *args, check=False)
    if proc.returncode != 0:
        # Empty repo with zero commits returns non-zero on git log
        return {"is_repo": True, "root": str(root_path), "commits": []}

    raw = proc.stdout.decode("utf-8", "replace")
    commits: list[dict[str, Any]] = []
    for chunk in raw.split("\x1e"):
        chunk = chunk.strip()
        if not chunk:
            continue
        fields = chunk.split("\x1f")
        if len(fields) < 6:
            continue
        full_hash, short_hash, author, email, date_str, subject = fields[:6]
        stat_blob = fields[6] if len(fields) > 6 else ""
        files_changed = 0
        insertions = 0
        deletions = 0
        changed_files: list[dict[str, Any]] = []
        for sline in stat_blob.splitlines():
            sline = sline.strip()
            if not sline:
                continue
            parts = sline.split("\t")
            if len(parts) < 3:
                continue
            add_s, del_s, fpath = parts[0], parts[1], parts[2]
            files_changed += 1
            add_n = int(add_s) if add_s.isdigit() else 0
            del_n = int(del_s) if del_s.isdigit() else 0
            insertions += add_n
            deletions += del_n
            changed_files.append({"path": fpath, "added": add_n, "removed": del_n})
        commits.append(
            {
                "hash": full_hash,
                "short_hash": short_hash,
                "author": author,
                "email": email,
                "date": date_str,
                "subject": subject,
                "files_changed": files_changed,
                "insertions": insertions,
                "deletions": deletions,
                "files": changed_files[:50],
            }
        )
    return {"is_repo": True, "root": str(root_path), "commits": commits}


def git_diff(
    root: str | Path,
    *,
    path: str | None = None,
    staged: bool = False,
    commit: str | None = None,
) -> dict[str, Any]:
    """Return structured diff parsed into files and addressable hunks."""
    root_path = Path(root).resolve()
    if not is_git_repo(root_path):
        raise ValueError("当前目录不是 Git 仓库")

    rel = _validate_rel_path(root_path, path) if path else None
    if commit:
        commit_clean = commit.strip()
        if not re.fullmatch(r"[0-9a-fA-F]{4,64}", commit_clean):
            raise ValueError("无效的提交哈希")
        args = ["show", "--format=", "--patch", "--no-ext-diff", commit_clean]
        if rel:
            args.extend(["--", rel])
    else:
        args = ["diff", "--no-ext-diff"]
        if staged:
            args.append("--cached")
        if rel:
            args.extend(["--", rel])

    proc = _run_git(root_path, *args)
    diff_text = proc.stdout.decode("utf-8", "replace")

    # If requesting diff for a specific untracked file, synthesize an all-additions diff.
    if not diff_text and rel and not staged and not commit:
        full = root_path / rel
        if full.is_file() and not full.is_symlink():
            ls = _run_git(root_path, "ls-files", "--others", "--exclude-standard", "--", rel, check=False)
            if ls.stdout.strip():
                raw_bytes = full.read_bytes()
                if b"\x00" not in raw_bytes[:4096] and len(raw_bytes) <= 1024 * 1024:
                    file_lines = raw_bytes.decode("utf-8", "replace").splitlines(keepends=True)
                    count = len(file_lines)
                    header = [
                        f"diff --git a/{rel} b/{rel}\n",
                        "new file mode 100644\n",
                        "--- /dev/null\n",
                        f"+++ b/{rel}\n",
                        f"@@ -0,0 +1,{count} @@\n",
                    ]
                    body = ["+" + ln for ln in file_lines]
                    if body and not body[-1].endswith("\n"):
                        body.append("\n\\ No newline at end of file\n")
                    diff_text = "".join(header + body)

    parsed_files = parse_unified_hunks(diff_text)
    public_files = []
    for f in parsed_files:
        public_hunks = [
            {
                "id": h["id"],
                "index": h["index"],
                "path": h["path"],
                "header": h["header"],
                "old_start": h["old_start"],
                "old_lines": h["old_lines"],
                "new_start": h["new_start"],
                "new_lines": h["new_lines"],
                "added": h["added"],
                "removed": h["removed"],
                "lines": h["lines"],
                "patch": h["patch"],
            }
            for h in f["hunks"]
        ]
        public_files.append(
            {
                "path": f["path"],
                "old_path": f["old_path"],
                "new_path": f["new_path"],
                "binary": f["binary"],
                "hunks": public_hunks,
            }
        )

    return {
        "root": str(root_path),
        "path": rel,
        "staged": bool(staged),
        "commit": commit,
        "diff": diff_text,
        "files": public_files,
        "hunks": [h for f in public_files for h in f["hunks"]],
    }


def git_stage(root: str | Path, paths: list[str]) -> dict[str, Any]:
    root_path = Path(root).resolve()
    if not paths:
        raise ValueError("请指定需要暂存的文件")
    clean = [_validate_rel_path(root_path, p) for p in paths]
    _run_git(root_path, "add", "--", *clean)
    return {"ok": True, "staged": clean, "status": git_status(root_path)}


def git_unstage(root: str | Path, paths: list[str]) -> dict[str, Any]:
    root_path = Path(root).resolve()
    if not paths:
        raise ValueError("请指定需要取消暂存的文件")
    clean = [_validate_rel_path(root_path, p) for p in paths]
    has_head = _run_git(root_path, "rev-parse", "--verify", "HEAD", check=False).returncode == 0
    if has_head:
        _run_git(root_path, "reset", "HEAD", "--", *clean)
    else:
        _run_git(root_path, "rm", "--cached", "--", *clean)
    return {"ok": True, "unstaged": clean, "status": git_status(root_path)}


def git_discard(root: str | Path, paths: list[str]) -> dict[str, Any]:
    root_path = Path(root).resolve()
    if not paths:
        raise ValueError("请指定需要放弃修改的文件")
    clean = [_validate_rel_path(root_path, p) for p in paths]
    untracked_set = set(
        _run_git(root_path, "ls-files", "--others", "--exclude-standard", "--", *clean, check=False)
        .stdout.decode("utf-8", "replace")
        .splitlines()
    )
    tracked = [p for p in clean if p not in untracked_set]
    untracked = [p for p in clean if p in untracked_set]
    if tracked:
        _run_git(root_path, "checkout", "--", *tracked)
    for rel in untracked:
        target = root_path / rel
        if target.is_file() and not target.is_symlink():
            target.unlink()
    return {"ok": True, "discarded": clean, "status": git_status(root_path)}


def git_apply_hunk(
    root: str | Path,
    path: str,
    hunk_index: int,
    action: str,
) -> dict[str, Any]:
    """Apply hunk-level stage (accept), unstage, or discard (reject) for a single hunk."""
    root_path = Path(root).resolve()
    rel = _validate_rel_path(root_path, path)
    act = str(action or "").strip().lower()
    if act not in {"accept", "stage", "unstage", "reject", "discard"}:
        raise ValueError(f"不支持的分块操作：{action}")
    if hunk_index < 0:
        raise ValueError("无效的 hunk_index")

    from_staged = act == "unstage"
    diff_info = git_diff(root_path, path=rel, staged=from_staged)
    matching_file = next((f for f in diff_info["files"] if f["path"] == rel), None)
    if not matching_file and diff_info["files"]:
        matching_file = diff_info["files"][0]
    if not matching_file or hunk_index >= len(matching_file["hunks"]):
        raise ValueError(f"未找到文件 {rel} 的第 {hunk_index} 个变更块")

    hunk = matching_file["hunks"][hunk_index]
    patch_bytes = hunk["patch"].encode("utf-8")

    # Check if this is an untracked file being accepted/rejected
    is_untracked = (
        not from_staged
        and bool(
            _run_git(root_path, "ls-files", "--others", "--exclude-standard", "--", rel, check=False)
            .stdout.strip()
        )
    )
    if is_untracked:
        if act in {"accept", "stage"}:
            _run_git(root_path, "add", "--", rel)
        else:
            target = root_path / rel
            if target.is_file() and not target.is_symlink():
                target.unlink()
    elif act in {"accept", "stage"}:
        _run_git(root_path, "apply", "--cached", "--whitespace=nowarn", "-", input_bytes=patch_bytes)
    elif act == "unstage":
        _run_git(root_path, "apply", "--cached", "-R", "--whitespace=nowarn", "-", input_bytes=patch_bytes)
    else:
        # reject / discard working tree hunk
        _run_git(root_path, "apply", "-R", "--whitespace=nowarn", "-", input_bytes=patch_bytes)

    return {
        "ok": True,
        "path": rel,
        "hunk_index": hunk_index,
        "action": act,
        "status": git_status(root_path),
        "diff": git_diff(root_path, path=rel, staged=from_staged),
    }
