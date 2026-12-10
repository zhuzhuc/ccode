"""Bounded recursive text reading with explicit omissions and continuation."""
import os
import time
from pathlib import Path

EXCLUDED = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', '.pytest_cache', 'build', 'dist', '.DS_Store'}
MAX_ENTRIES = 3000
MAX_FILE_BYTES = 256 * 1024
MAX_TEXT = 2 * 1024 * 1024
PAGE = 4200

_FOLDER_PAGE_CACHE: dict[tuple, tuple[float, list, list, bool, str]] = {}


def _scan_folder(root: Path):
    entries, skipped, chunks = [], [], []
    count = total = 0
    limited = False

    def error(exc):
        skipped.append({'path': str(exc.filename), 'reason': '无读取权限：' + str(exc.strerror)})

    for parent, dirs, names in os.walk(root, followlinks=False, onerror=error):
        kept = []
        for name in sorted(dirs):
            p = Path(parent)/name
            rel = p.relative_to(root).as_posix()
            count += 1
            if count > MAX_ENTRIES:
                limited = True
                break
            if name in EXCLUDED or p.is_symlink():
                skipped.append({'path': rel+'/', 'reason': '依赖/生成目录或符号链接'})
            else:
                kept.append(name)
                entries.append({'path': rel+'/', 'kind': 'directory'})
        dirs[:] = kept
        if limited:
            break
        for name in sorted(names):
            count += 1
            if count > MAX_ENTRIES or total >= MAX_TEXT:
                limited = True
                break
            p = Path(parent)/name
            rel = p.relative_to(root).as_posix()
            if p.is_symlink() or not p.resolve().is_relative_to(root):
                skipped.append({'path': rel, 'reason': '符号链接'})
                continue
            if name in EXCLUDED or name.startswith('.env') or name.endswith(('.pem', '.key')):
                skipped.append({'path': rel, 'reason': '生成文件或敏感配置'})
                continue
            try:
                size = p.stat().st_size
                if not p.is_file() or size > MAX_FILE_BYTES:
                    skipped.append({'path': rel, 'reason': '非普通文件或超过 256 KiB'})
                    continue
                with p.open('rb') as stream:
                    data = stream.read(MAX_FILE_BYTES+1)
                if len(data) > MAX_FILE_BYTES or b'\0' in data:
                    skipped.append({'path': rel, 'reason': '二进制或过大文件'})
                    continue
                text = data.decode('utf-8-sig')
            except (OSError, UnicodeError) as exc:
                skipped.append({'path': rel, 'reason': str(exc)[:150]})
                continue
            chunk = f'\n--- FILE: {rel} ---\n{text}\n'
            if total + len(chunk) > MAX_TEXT:
                limited = True
                break
            chunks.append(chunk)
            total += len(chunk)
            entries.append({'path': rel, 'kind': 'file', 'size': size})
        if limited:
            break
    return entries, skipped, limited, ''.join(chunks)


def read_folder(path, *, cwd=None, offset=0):
    root = Path(path).expanduser()
    root = (root if root.is_absolute() else Path(cwd or os.getcwd()) / root).resolve()
    if not root.is_dir():
        raise ValueError(f'文件夹不存在或不是目录：{root}')
    if offset < 0:
        raise ValueError('offset 不能为负数')
    try:
        mtime_ns = root.stat().st_mtime_ns
    except OSError:
        mtime_ns = 0
    cache_key = (str(root), MAX_ENTRIES, MAX_FILE_BYTES, MAX_TEXT, mtime_ns)
    now = time.monotonic()
    cached = _FOLDER_PAGE_CACHE.get(cache_key) if offset > 0 else None
    if cached and (now - cached[0]) <= 30.0:
        _, entries, skipped, limited, body = cached
    else:
        entries, skipped, limited, body = _scan_folder(root)
        if len(_FOLDER_PAGE_CACHE) >= 12:
            _FOLDER_PAGE_CACHE.pop(next(iter(_FOLDER_PAGE_CACHE)))
        _FOLDER_PAGE_CACHE[cache_key] = (now, entries, skipped, limited, body)
    if offset > len(body):
        raise ValueError('分页位置已失效；目录可能已变化，请从 offset=0 重新读取')
    page = body[offset:offset+PAGE]
    next_offset = offset+len(page) if offset+len(page) < len(body) else None
    file_count = sum(e['kind']=='file' for e in entries)
    file_names = [e['path'] for e in entries if e['kind'] == 'file'][:40]
    listing = ('文件清单：' + ', '.join(file_names) + (' ...' if file_count > 40 else '') + '\n') if file_names and offset == 0 else ''
    header = f'文件夹：{root}\n递归收集 {file_count} 个文本文件；跳过 {len(skipped)} 项；目录扫描上限：{"已达到，结果不完整" if limited else "未达到"}。\n' + listing
    footer = f'\n本页字符 {offset}–{offset+len(page)}/{len(body)}。'
    if next_offset is not None:
        footer += f' 如需读取特定文件请直接调用 project_file_read(path=文件名)；如需继续翻页浏览目录请调用 host_folder_read(path={str(root)!r}, offset={next_offset})。'
    else:
        footer += ' 已到已收集文本末尾。'
    if skipped:
        footer += '\n跳过示例：' + '; '.join(s['path']+': '+s['reason'] for s in skipped[:5])[:500]
    return dict(path=str(root), entries=entries, skipped=skipped, limited=limited,
                file_count=file_count, total_chars=len(body), next_offset=next_offset,
                output=header+page+footer)


def requested_folder(message, history, cwd):
    """Resolve explicit requests only from existing paths or observed directory listings."""
    import re
    import shlex
    from ccode.chat_support import _LS_LINE
    match = re.fullmatch(r'(?:请|帮我|请帮我)?\s*(?:打开|读取|浏览|查看|读一下|open|read)\s*(?:整个|这个)?(?:文件夹|目录)?\s*(.+?)(?:这个文件夹|文件夹|目录)?[。！!]?\s*', message, re.I)
    if not match:
        sub_match = re.search(r'(?:修改|编辑|查看|读取|打开|在)\s*([^\s/，`"\']+?)\s*(?:里面的|中的|里的|目录下的|文件夹下的)\s*[\w.-]+', message, re.I)
        if sub_match:
            folder_name = sub_match.group(1).strip().strip('`"\'')
            for base_dir in (Path(cwd), Path.home() / 'Desktop', Path.home()):
                cand = (base_dir / folder_name).resolve()
                if cand.is_dir():
                    return str(cand)
        return None
    name = match.group(1).strip().strip('`"\'')
    if not name or name in {'.', '..'}:
        return None
    candidate = Path(name).expanduser()
    direct = candidate if candidate.is_absolute() else Path(cwd)/candidate
    if direct.is_dir():
        return str(direct.resolve())
    for item in reversed(history[-80:]):
        if item.get('role') != 'observation':
            continue
        content = item.get('content', '')
        command = re.search(r'Command: (ls[^\n]*)', content)
        if not command:
            continue
        try:
            tokens = [
                tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in {"'", '"'} else tok
                for tok in shlex.split(command.group(1), posix=(os.name != 'nt'))
            ]
        except ValueError:
            continue
        paths = [part for part in tokens[1:] if not part.startswith('-')]
        if len(paths) != 1:
            continue
        base = Path(paths[0]).expanduser()
        if not base.is_absolute():
            continue  # Historical relative cwd cannot safely be inferred.
        for line in content.splitlines():
            entry = _LS_LINE.match(line.strip())
            if entry and entry.group(1).startswith('d') and entry.group(4).strip() == name:
                resolved = base / name
                if resolved.is_dir():
                    return str(resolved.resolve())
    return None
