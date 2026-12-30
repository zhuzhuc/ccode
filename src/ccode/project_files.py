"""Scoped project file tools with optimistic conflict checks, streaming slices, and symbol outlines."""
from __future__ import annotations

import ast
import contextvars
import fnmatch
import hashlib
import os
import re
import tempfile
from pathlib import Path

from ccode.configuration import replace_file_atomic

project_root = contextvars.ContextVar('ccode_project_root', default=None)
_pre_write_backup_hook = None


def set_pre_write_backup_hook(hook) -> None:
    """Register an optional S09 pre-modification backup callback(path: Path) invoked before atomic writes."""
    global _pre_write_backup_hook
    _pre_write_backup_hook = hook


LIMIT = 1024 * 1024
STREAM_READ_MAX_BYTES = 100 * 1024 * 1024
SHA_HASH_MAX_BYTES = 4 * 1024 * 1024
LINE_SLICE_MAX_LINES = 400
LINE_SLICE_MAX_CHARS = 18000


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
    from ccode.context_policy import remember_file
    digest = hashlib.sha256(data).hexdigest()
    remember_file(path, digest)
    return {'path': str(path), 'content': data.decode('utf-8'), 'sha256': digest}


def write_project_file(relative, content, expected_sha256=None):
    path = target_path(relative)
    data = content.encode('utf-8')
    if len(data) > LIMIT:
        raise ValueError('文件内容超过 1 MiB')
    from ccode.subagents.control import active
    agent = active.get()
    if agent is not None:
        claimed = agent.claim(path)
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
        if os.name != 'nt':
            os.chmod(temporary, mode)
        # Recheck immediately before replacement as writing/fsyncing a large file
        # gives an editor time to change the destination after the initial read.
        target_path(relative)
        latest = path.read_bytes() if path.exists() else None
        if latest != before_data:
            raise ValueError('文件发生变化；请重新读取后提交修改')
        if _pre_write_backup_hook is not None:
            try:
                _pre_write_backup_hook(path)
            except PermissionError:
                raise
            except Exception:
                pass
        replace_file_atomic(temporary, path)
        if agent is not None:
            agent.changed.add(claimed)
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
        rel = fp.resolve().relative_to(root).as_posix()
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


def _match_glob_patterns(rel_posix: str, glob_spec: str) -> bool:
    if not glob_spec or not glob_spec.strip():
        return True
    patterns = [p.strip().replace('\\', '/') for p in re.split(r'[,;\s]+', glob_spec.strip()) if p.strip()]
    if not patterns:
        return True
    name = rel_posix.rsplit('/', 1)[-1]
    for pat in patterns:
        if '/' in pat:
            if fnmatch.fnmatch(rel_posix, pat) or fnmatch.fnmatch(rel_posix.lower(), pat.lower()):
                return True
        else:
            if fnmatch.fnmatch(name, pat) or fnmatch.fnmatch(name.lower(), pat.lower()):
                return True
    return False


def fulltext_search_project(
    root_path: str | Path,
    query: str,
    *,
    regex: bool = False,
    case_sensitive: bool = False,
    glob: str = '',
    max_results: int = 200,
    max_files: int = 3000,
) -> dict[str, object]:
    """Structured full-text search across a project root with regex, case, and glob filters."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError('query 必须是非空字符串')
    root = Path(root_path).resolve()
    if not root.is_dir():
        raise ValueError('项目目录不存在')

    needle = query.strip()
    limit = max(1, min(500, int(max_results or 200)))
    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        pattern = re.compile(needle if regex else re.escape(needle), flags)
    except re.error as exc:
        raise ValueError(f'无效的正则表达式：{exc}') from exc

    files_out: list[dict[str, object]] = []
    hits_flat: list[dict[str, object]] = []
    total_matches = 0
    files_scanned = 0
    truncated = False

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in _SEARCH_SKIP_DIRS and not (Path(dirpath) / d).is_symlink()
        )
        for fname in sorted(filenames):
            if files_scanned >= max_files:
                truncated = True
                break
            fp = Path(dirpath) / fname
            if fp.is_symlink():
                continue
            try:
                rel = fp.resolve().relative_to(root).as_posix()
            except ValueError:
                continue
            if glob and not _match_glob_patterns(rel, glob):
                continue
            try:
                if not fp.is_file() or fp.stat().st_size > 1024 * 1024:
                    continue
                raw = fp.read_bytes()
                if b'\x00' in raw[:4096]:
                    continue
                text = raw.decode('utf-8', errors='ignore')
            except OSError:
                continue
            files_scanned += 1
            file_hits: list[dict[str, object]] = []
            for line_no, line in enumerate(text.splitlines(), 1):
                m = pattern.search(line)
                if not m:
                    continue
                total_matches += 1
                if len(hits_flat) < limit:
                    # Clip overly long lines around the match so UI stays fast
                    start, end = m.start(), m.end()
                    display = line
                    offset = 0
                    if len(display) > 260:
                        win_start = max(0, start - 80)
                        win_end = min(len(display), max(end + 120, win_start + 240))
                        display = display[win_start:win_end]
                        offset = win_start
                    hit = {
                        'path': rel,
                        'full_path': str(fp.resolve()),
                        'line': line_no,
                        'column': start + 1,
                        'text': display,
                        'match_start': max(0, start - offset),
                        'match_end': max(0, min(len(display), end - offset)),
                    }
                    hits_flat.append(hit)
                    file_hits.append(hit)
                else:
                    truncated = True
            if file_hits:
                files_out.append({
                    'path': rel,
                    'full_path': str(fp.resolve()),
                    'name': fname,
                    'count': len(file_hits),
                    'matches': file_hits,
                })
        if files_scanned >= max_files:
            break

    return {
        'root': str(root),
        'root_name': root.name or str(root),
        'query': needle,
        'regex': bool(regex),
        'case_sensitive': bool(case_sensitive),
        'glob': glob or '',
        'files_scanned': files_scanned,
        'total_matches': total_matches,
        'truncated': truncated or total_matches > len(hits_flat),
        'files': files_out,
        'matches': hits_flat,
    }


def fulltext_search_projects(
    roots: list[str | Path],
    query: str,
    *,
    regex: bool = False,
    case_sensitive: bool = False,
    glob: str = '',
    max_results: int = 200,
) -> dict[str, object]:
    """Cross-project full-text search across multiple registered/recent project roots."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError('query 必须是非空字符串')
    limit = max(1, min(500, int(max_results or 200)))
    seen: set[str] = set()
    projects_out: list[dict[str, object]] = []
    all_matches: list[dict[str, object]] = []
    total_matches = 0
    total_scanned = 0
    truncated = False

    for raw_root in roots:
        if not raw_root:
            continue
        try:
            rp = Path(raw_root).expanduser().resolve()
        except OSError:
            continue
        key = str(rp).lower() if os.name == 'nt' else str(rp)
        if key in seen or not rp.is_dir():
            continue
        seen.add(key)
        remaining = limit - len(all_matches)
        if remaining <= 0:
            truncated = True
            break
        res = fulltext_search_project(
            rp,
            query,
            regex=regex,
            case_sensitive=case_sensitive,
            glob=glob,
            max_results=remaining,
        )
        total_scanned += int(res['files_scanned'])
        total_matches += int(res['total_matches'])
        if res['truncated']:
            truncated = True
        proj_files = res['files']
        if proj_files:
            projects_out.append({
                'root': str(rp),
                'root_name': rp.name or str(rp),
                'total_matches': res['total_matches'],
                'files': proj_files,
            })
            for hit in res['matches']:
                all_matches.append({**hit, 'project_root': str(rp), 'project_name': rp.name or str(rp)})

    return {
        'query': query.strip(),
        'regex': bool(regex),
        'case_sensitive': bool(case_sensitive),
        'glob': glob or '',
        'projects_searched': len(seen),
        'files_scanned': total_scanned,
        'total_matches': total_matches,
        'truncated': truncated or total_matches > len(all_matches),
        'projects': projects_out,
        'matches': all_matches,
    }


def _stream_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as stream:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _is_binary_file(path: Path) -> bool:
    with path.open('rb') as stream:
        sample = stream.read(4096)
    return b'\x00' in sample


def read_project_file_slice(relative, *, start_line=None, end_line=None, offset=0,
                            page_chars=4200, max_lines=LINE_SLICE_MAX_LINES,
                            max_chars=LINE_SLICE_MAX_CHARS):
    """Read a project file via legacy offset paging OR streaming line-range slicing (>1 MiB supported)."""
    path = target_path(relative)
    if not path.is_file():
        raise ValueError('文件不存在或不是普通文件')
    size = path.stat().st_size
    if size > STREAM_READ_MAX_BYTES:
        raise ValueError(f'文件过大（{size:,} 字节），超过 100 MiB 流式读取上限')
    if _is_binary_file(path):
        raise ValueError('目标文件为二进制文件，请改用二进制分析工具')

    use_line_mode = (start_line is not None) or (end_line is not None) or (size > LIMIT)
    if not use_line_mode:
        current = read_project_file(relative)
        content = current['content']
        if offset > len(content):
            raise ValueError('分页位置已失效，请从 offset=0 重新读取')
        page = content[offset:offset + page_chars]
        s_line = content[:offset].count('\n') + 1
        e_line = s_line + max(0, page.count('\n') - (1 if page.endswith('\n') else 0))
        next_off = offset + len(page) if offset + len(page) < len(content) else None
        return {
            'path': current['path'],
            'sha256': current['sha256'],
            'size_bytes': size,
            'offset': offset,
            'total_chars': len(content),
            'start_line': s_line,
            'end_line': e_line,
            'next_offset': next_off,
            'mode': 'offset',
            'page': page,
        }

    req_start = max(1, int(start_line or 1))
    if end_line is not None:
        req_end = max(req_start, int(end_line))
        req_end = min(req_end, req_start + max_lines - 1)
    else:
        req_end = req_start + min(max_lines, 200) - 1

    collected: list[str] = []
    char_count = 0
    truncated_by_chars = False
    actual_end = req_start - 1
    total_lines = 0
    with path.open('r', encoding='utf-8', errors='replace') as stream:
        for line_no, raw_line in enumerate(stream, 1):
            total_lines = line_no
            if line_no < req_start or line_no > req_end:
                continue
            if truncated_by_chars:
                continue
            clean = raw_line.rstrip('\r\n')
            formatted = f'{line_no}: {clean}'
            if collected and (char_count + len(formatted) + 1) > max_chars:
                truncated_by_chars = True
                continue
            if not collected and len(formatted) > max_chars:
                formatted = formatted[:max_chars] + ' …(line truncated)'
                truncated_by_chars = True
            collected.append(formatted)
            char_count += len(formatted) + 1
            actual_end = line_no

    if total_lines > 0 and req_start > total_lines:
        raise ValueError(f'start_line ({req_start}) 超出文件总行数（共 {total_lines} 行）')

    has_more = actual_end < total_lines
    meta: dict[str, object] = {
        'path': str(path),
        'size_bytes': size,
        'total_lines': total_lines,
        'start_line': req_start if collected else min(req_start, total_lines),
        'end_line': actual_end if collected else min(req_start, total_lines),
        'has_more': has_more,
        'next_start_line': (actual_end + 1) if has_more else None,
        'truncated_by_chars': truncated_by_chars,
        'mode': 'lines',
        'page': '\n'.join(collected),
    }
    if size <= SHA_HASH_MAX_BYTES:
        meta['sha256'] = _stream_sha256(path)
    else:
        meta['read_only_large'] = True
    from ccode.context_policy import remember_file
    remember_file(path, meta.get('sha256'))
    return meta


_OUTLINE_PATTERNS: dict[str, list[tuple[str, re.Pattern[str]]]] = {
    'js': [
        ('class', re.compile(r'^\s*(?:export\s+(?:default\s+)?)?(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)')),
        ('fn', re.compile(r'^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\*?\s+([A-Za-z_$][\w$]*)\s*\(')),
        ('type', re.compile(r'^\s*(?:export\s+)?(?:interface|type|enum)\s+([A-Za-z_$][\w$]*)')),
        ('const_fn', re.compile(r'^\s*(?:export\s+)?(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>')),
        ('method', re.compile(r'^  (?:async\s+)?([A-Za-z_$][\w$]*)\s*\([^;]*\)\s*\{')),
    ],
    'rs': [
        ('mod', re.compile(r'^\s*(?:pub(?:\([^)]*\))?\s+)?mod\s+([A-Za-z_][\w]*)')),
        ('struct', re.compile(r'^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait)\s+([A-Za-z_][\w]*)')),
        ('impl', re.compile(r'^\s*impl(?:<[^>]+>)?\s+([A-Za-z_][\w:<>,\s]{1,60})')),
        ('fn', re.compile(r'^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+([A-Za-z_][\w]*)')),
    ],
    'go': [
        ('type', re.compile(r'^\s*type\s+([A-Za-z_][\w]*)\s+(?:struct|interface)')),
        ('fn', re.compile(r'^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_][\w]*)\s*\(')),
    ],
    'clike': [
        ('class', re.compile(r'^\s*(?:public|private|protected|internal|final|abstract|static\s+)*(?:class|struct|interface|enum|namespace)\s+([A-Za-z_][\w]*)')),
        ('fn', re.compile(r'^(?:[A-Za-z_][\w:<>*&\s]{1,60})\s+([A-Za-z_][\w:]*)\s*\([^;]*\)\s*(?:const\s*)?\{')),
    ],
    'md': [
        ('heading', re.compile(r'^(#{1,4})\s+(.+?)\s*#*$')),
    ],
    'css': [
        ('section', re.compile(r'^/\*\s*[─═\-*]+\s*(.+?)\s*[─═\-*]*\s*\*/')),
        ('at', re.compile(r'^@(?:keyframes|media)\s+([^{]{1,60})')),
    ],
    'sh': [
        ('fn', re.compile(r'^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)\s*\{|^\s*function\s+([A-Za-z_][\w-]*)', re.I)),
    ],
}

_EXT_TO_OUTLINE_FAMILY = {
    'py': 'py',
    'js': 'js', 'mjs': 'js', 'cjs': 'js', 'jsx': 'js', 'ts': 'js', 'tsx': 'js',
    'rs': 'rs',
    'go': 'go',
    'c': 'clike', 'h': 'clike', 'cpp': 'clike', 'cc': 'clike', 'hpp': 'clike',
    'java': 'clike', 'cs': 'clike', 'swift': 'clike',
    'md': 'md', 'markdown': 'md',
    'css': 'css', 'scss': 'css',
    'ps1': 'sh', 'psm1': 'sh', 'sh': 'sh', 'bash': 'sh', 'zsh': 'sh',
}


def extract_outline_from_path(path: Path, *, max_symbols: int = 120) -> dict[str, object]:
    """Fast, bounded symbol outline extractor (Python AST + streaming regex for other languages)."""
    ext = path.suffix.lstrip('.').lower()
    family = _EXT_TO_OUTLINE_FAMILY.get(ext, '')
    size = path.stat().st_size
    symbols: list[dict[str, object]] = []
    total_lines = 0

    if family == 'py' and size <= SHA_HASH_MAX_BYTES:
        try:
            text = path.read_text(encoding='utf-8', errors='replace')
            total_lines = text.count('\n') + (0 if text.endswith('\n') or not text else 1)
            tree = ast.parse(text)
            for node in tree.body:
                if len(symbols) >= max_symbols:
                    break
                if isinstance(node, ast.ClassDef):
                    symbols.append({
                        'kind': 'class',
                        'name': node.name,
                        'start_line': node.lineno,
                        'end_line': getattr(node, 'end_lineno', node.lineno),
                    })
                    for child in node.body:
                        if len(symbols) >= max_symbols:
                            break
                        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            symbols.append({
                                'kind': 'method',
                                'name': f'{node.name}.{child.name}',
                                'start_line': child.lineno,
                                'end_line': getattr(child, 'end_lineno', child.lineno),
                            })
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols.append({
                        'kind': 'async_fn' if isinstance(node, ast.AsyncFunctionDef) else 'fn',
                        'name': node.name,
                        'start_line': node.lineno,
                        'end_line': getattr(node, 'end_lineno', node.lineno),
                    })
            return {'language': 'python', 'total_lines': total_lines, 'size_bytes': size, 'symbols': symbols}
        except SyntaxError:
            # Fall back to streaming regex if file currently has partial/invalid Python syntax.
            symbols = []

    patterns = _OUTLINE_PATTERNS.get(family) or [
        ('def', re.compile(r'^\s*(?:async\s+)?(?:def|class|function|fn|func)\s+([A-Za-z_][\w]*)')),
    ]
    skip_js = {'if', 'for', 'while', 'switch', 'catch', 'return', 'else', 'try'}
    with path.open('r', encoding='utf-8', errors='replace') as stream:
        for line_no, raw_line in enumerate(stream, 1):
            total_lines = line_no
            if len(symbols) >= max_symbols:
                continue
            line = raw_line.rstrip('\r\n')
            if not line.strip():
                continue
            for kind, pat in patterns:
                m = pat.match(line)
                if not m:
                    continue
                if family == 'md':
                    name = f"{m.group(1)} {m.group(2).strip()}"
                else:
                    name = next((g for g in m.groups() if g), '').strip()
                if not name or (family == 'js' and kind == 'method' and name in skip_js):
                    break
                symbols.append({'kind': kind, 'name': name[:90], 'start_line': line_no})
                break

    return {
        'language': family or ext or 'text',
        'total_lines': total_lines,
        'size_bytes': size,
        'symbols': symbols,
    }


def outline_project_file(relative, *, max_symbols: int = 120) -> dict[str, object]:
    """Return symbol outline and line map for any scoped UTF-8 project file."""
    path = target_path(relative)
    if not path.is_file():
        raise ValueError('文件不存在或不是普通文件')
    size = path.stat().st_size
    if size > STREAM_READ_MAX_BYTES:
        raise ValueError(f'文件过大（{size:,} 字节），超过 100 MiB 上限')
    if _is_binary_file(path):
        raise ValueError('目标文件为二进制文件，无法提取符号大纲')
    out = extract_outline_from_path(path, max_symbols=max_symbols)
    out['path'] = str(path)
    out['truncated'] = len(out['symbols']) >= max_symbols
    return out
