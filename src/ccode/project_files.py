"""Scoped project file tools with optimistic conflict checks and atomic writes."""
import contextvars
import hashlib
import os
import tempfile
from pathlib import Path

project_root = contextvars.ContextVar('ccode_project_root', default=None)
LIMIT = 1024 * 1024


def target_path(relative):
    if not isinstance(relative, str) or not relative.strip() or '\0' in relative:
        raise ValueError('path 必须是非空的有效路径')
    root = project_root.get()
    if not root:
        raise ValueError('请先选择项目文件夹，再使用项目文件工具')
    root = Path(root).resolve()
    requested = Path(relative)
    path = requested if requested.is_absolute() else root / requested
    if '..' in requested.parts or not path.resolve().is_relative_to(root):
        raise ValueError('目标文件必须位于所选项目文件夹内')
    for parent in [path, *path.parents]:
        if parent == root:
            break
        if parent.is_symlink():
            raise ValueError('不通过符号链接修改项目文件')
    if '.git' in path.relative_to(root).parts:
        raise ValueError('不直接修改 Git 元数据')
    return path


def read_project_file(relative):
    path = target_path(relative)
    if not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError('文件不存在、不是普通文件或超过 1 MiB')
    data = path.read_bytes()
    return {'path': str(path), 'content': data.decode('utf-8'), 'sha256': hashlib.sha256(data).hexdigest()}


def write_project_file(relative, content, expected_sha256=None):
    path = target_path(relative)
    data = content.encode('utf-8')
    if len(data) > LIMIT:
        raise ValueError('文件内容超过 1 MiB')
    before_data = None
    if path.exists():
        current = read_project_file(relative)
        before_data = current['content'].encode('utf-8')
        if not expected_sha256 or current['sha256'] != expected_sha256:
            raise ValueError('文件已存在或发生变化；请先 project_file_read 获取当前 sha256，再提交修改')
    elif expected_sha256:
        raise ValueError('文件已被删除；请重新检查目标')
    digest = hashlib.sha256(data).hexdigest()
    if before_data == data:
        return {'path': str(path), 'bytes': len(data), 'sha256': digest, 'changed': False}
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, temporary = tempfile.mkstemp(prefix='.ccode-edit-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temporary, mode)
        # Recheck immediately before replacement as writing/fsyncing a large file
        # gives an editor time to change the destination after the initial read.
        target_path(relative)
        latest = path.read_bytes() if path.exists() else None
        if latest != before_data:
            raise ValueError('文件发生变化；请重新读取后提交修改')
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    try:
        from ccode.task_studio import active_task
        active = active_task.get()
        if active:
            active[0].record_file_write(active[1], path, before_data, data, mode)
    except Exception:
        # The file has already been committed. A review journal failure must not
        # tell the model that it should repeat the write.
        pass
    import difflib
    old_lines = before_data.decode('utf-8', 'replace').splitlines(True) if before_data else []
    new_lines = content.splitlines(True)
    diff_lines = list(difflib.unified_diff(old_lines, new_lines))
    added = sum(1 for l in diff_lines if l.startswith('+') and not l.startswith('+++'))
    removed = sum(1 for l in diff_lines if l.startswith('-') and not l.startswith('---'))
    return {'path': str(path), 'bytes': len(data), 'sha256': digest, 'changed': True, 'added': added, 'removed': removed}


def patch_project_file(relative, edits, expected_sha256):
    """Apply ordered exact replacements as one conflict-checked atomic write."""
    if not isinstance(edits, list) or not 1 <= len(edits) <= 100:
        raise ValueError('edits 必须包含 1–100 个替换片段')
    current = read_project_file(relative)
    if not expected_sha256 or current['sha256'] != expected_sha256:
        raise ValueError('文件发生变化；请重新读取当前 sha256 后再修改')
    content = current['content']
    for idx, edit in enumerate(edits, 1):
        if not isinstance(edit, dict):
            raise ValueError(f'第 {idx} 个片段格式无效：必须为包含 old_text 和 new_text 的对象')
        # Accept old_string/new_string aliases emitted by Codex/DeepSeek-style models.
        old = edit.get('old_text') if 'old_text' in edit else edit.get('old_string')
        new = edit.get('new_text') if 'new_text' in edit else edit.get('new_string')
        extra = set(edit) - {'old_text', 'new_text', 'old_string', 'new_string'}
        if extra or old is None or new is None:
            raise ValueError(f'第 {idx} 个片段必须包含 old_text 和 new_text（不允许额外字段：{", ".join(sorted(extra))}）')
        if not isinstance(old, str) or not old or not isinstance(new, str):
            raise ValueError(f'第 {idx} 个片段的 old_text 必须为非空字符串，new_text 必须为字符串')
        hits = content.count(old)
        if hits == 0:
            first_line = old.splitlines()[0].strip() if old.splitlines() else ''
            hint_lines = [i + 1 for i, ln in enumerate(content.splitlines()) if first_line and first_line in ln][:5]
            hint = f'（首行文本在以下行号附近出现：{hint_lines}，请检查缩进与换行符）' if hint_lines else ''
            raise ValueError(f'第 {idx} 个片段的 old_text 在 {relative} 中出现 0 次（必须恰好匹配一次）{hint}。请先用 project_file_read 核对最新内容后再重试。')
        if hits > 1:
            line_nums = []
            pos = 0
            while len(line_nums) < 8:
                found = content.find(old, pos)
                if found < 0:
                    break
                line_nums.append(content[:found].count('\n') + 1)
                pos = found + len(old)
            raise ValueError(f'第 {idx} 个片段的 old_text 在 {relative} 中出现了 {hits} 次（位于第 {line_nums} 行，必须恰好匹配一次），请增加更多前后上下文行以唯一匹配。')
        content = content.replace(old, new, 1)
    return write_project_file(relative, content, expected_sha256)


_SEARCH_SKIP_DIRS = {'.git', 'node_modules', '.venv', 'venv', '__pycache__', 'build', 'dist', '.pytest_cache', '.mypy_cache'}


def search_project_files(query, relative='.', max_results=40):
    """Search UTF-8 project files on demand with line numbers and truncation guidance."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError('query 必须是非空字符串')
    base = target_path(relative or '.')
    root = Path(project_root.get()).resolve()
    needle = query.strip()
    needle_lower = needle.lower()
    matches = []
    total_matches = 0
    files_scanned = 0
    files = [base] if base.is_file() else []
    if base.is_dir():
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in _SEARCH_SKIP_DIRS and not (Path(dirpath) / d).is_symlink())
            for fname in sorted(filenames):
                fp = Path(dirpath) / fname
                if not fp.is_symlink():
                    files.append(fp)
    for fp in files:
        if files_scanned >= 1000:
            break
        try:
            if not fp.is_file() or fp.stat().st_size > 512 * 1024:
                continue
            raw = fp.read_bytes()
            if b'\x00' in raw[:4096]:
                continue
            text = raw.decode('utf-8', errors='ignore')
        except OSError:
            continue
        files_scanned += 1
        rel = str(fp.resolve().relative_to(root))
        for line_no, line in enumerate(text.splitlines(), 1):
            if needle_lower in line.lower():
                total_matches += 1
                if len(matches) < max_results:
                    matches.append(f'{rel}:{line_no}: {line.strip()[:200]}')
    return {
        'query': needle,
        'path': str(base.resolve().relative_to(root)) if base.resolve() != root else '.',
        'files_scanned': files_scanned,
        'total_matches': total_matches,
        'truncated': total_matches > len(matches),
        'matches': matches,
    }
