"""Opt-in Git worktrees and non-Git isolated directory snapshots; review a complete patch before applying to the source."""
from __future__ import annotations

import codecs
import difflib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import uuid
from pathlib import Path

from ccode.configuration import connect_sqlite, replace_file_atomic

_COPY_SKIP_DIRS = {
    '.git', 'node_modules', '.venv', 'venv', '__pycache__', 'build', 'dist',
    '.pytest_cache', '.mypy_cache', '.ruff_cache', '.ccode',
}
_COPY_MAX_FILE_BYTES = 8 * 1024 * 1024
_COPY_MAX_TOTAL_BYTES = 64 * 1024 * 1024
_COPY_MAX_FILES = 5000


class Workspaces:
    def __init__(self, db_path, directory):
        self.path, self.directory = Path(db_path), Path(directory).resolve()
        with connect_sqlite(self.path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS workspaces(root TEXT PRIMARY KEY, body TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS workspace_previews(root TEXT PRIMARY KEY, sha256 TEXT NOT NULL, patch BLOB NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS workspace_manifests(root TEXT PRIMARY KEY, manifest_json TEXT NOT NULL)')

    def _git(self, root, *args, input=None, env=None):
        options = {key: value for key, value in (os.environ if env is None else env).items()
                   if not key.startswith('GIT_')}
        if env is not None and 'GIT_INDEX_FILE' in env:
            options['GIT_INDEX_FILE'] = env['GIT_INDEX_FILE']
        options['GIT_TERMINAL_PROMPT'] = '0'
        # Spool stdout so a large binary diff is not captured unbounded in RAM.
        hooks_path = 'NUL' if os.name == 'nt' else '/dev/null'
        extra = {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)} if os.name == 'nt' else {}
        with tempfile.TemporaryFile() as output:
            process = subprocess.run(['git', '-c', f'core.hooksPath={hooks_path}', '-c', 'color.ui=false', '-C', str(root), *args],
                                     input=input, stdout=output, stderr=subprocess.PIPE, env=options, timeout=30, **extra)
            if process.returncode:
                raise ValueError(process.stderr.decode('utf-8', 'replace').strip() or 'Git 操作失败')
            if output.tell() > 32 * 1024 * 1024:
                raise ValueError('Git 输出超过 32 MiB，请拆分工作区或手动合入')
            output.seek(0)
            return output.read()

    def branch(self, root):
        try:
            return self._git(root, 'branch', '--show-current').decode('utf-8', 'replace').strip() or None
        except (ValueError, OSError, subprocess.SubprocessError):
            return None

    def get(self, root):
        with connect_sqlite(self.path) as db:
            row = db.execute('SELECT body FROM workspaces WHERE root=?', (str(Path(root).resolve()),)).fetchone()
        return json.loads(row[0]) if row else None

    def _save(self, value):
        with connect_sqlite(self.path) as db:
            db.execute('INSERT OR REPLACE INTO workspaces VALUES (?,?)', (value['root'], json.dumps(value)))

    def _save_manifest(self, root_str: str, manifest: dict[str, dict[str, object]]) -> None:
        with connect_sqlite(self.path) as db:
            db.execute(
                'INSERT OR REPLACE INTO workspace_manifests(root, manifest_json) VALUES (?,?)',
                (root_str, json.dumps(manifest, sort_keys=True, ensure_ascii=False)),
            )

    def _get_manifest(self, root_str: str) -> dict[str, dict[str, object]]:
        with connect_sqlite(self.path) as db:
            row = db.execute('SELECT manifest_json FROM workspace_manifests WHERE root=?', (root_str,)).fetchone()
        if not row:
            return {}
        return json.loads(row[0])

    def _scan_dir_files(self, base: Path) -> dict[str, dict[str, object]]:
        base = Path(base).resolve()
        out: dict[str, dict[str, object]] = {}
        total_bytes = 0
        count = 0
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in _COPY_SKIP_DIRS and not (Path(dirpath) / d).is_symlink()
            )
            for fname in sorted(filenames):
                fp = Path(dirpath) / fname
                if fp.is_symlink():
                    continue
                try:
                    st = fp.stat()
                except OSError:
                    continue
                if st.st_size > _COPY_MAX_FILE_BYTES:
                    continue
                if total_bytes + st.st_size > _COPY_MAX_TOTAL_BYTES or count >= _COPY_MAX_FILES:
                    continue
                try:
                    data = fp.read_bytes()
                except OSError:
                    continue
                rel = fp.resolve().relative_to(base).as_posix()
                out[rel] = {
                    'sha256': hashlib.sha256(data).hexdigest(),
                    'size': len(data),
                    'mode': st.st_mode & 0o777,
                }
                total_bytes += len(data)
                count += 1
        return out

    def create_isolated_copy(self, source):
        """Create an isolated directory snapshot copy for non-Git projects (or explicit copy isolation)."""
        source = Path(source).resolve()
        if not source.is_dir():
            raise ValueError('所选项目文件夹不存在')
        if self.get(source):
            raise ValueError('当前已经是隔离工作区，请先切换到原项目')
        token = uuid.uuid4().hex
        target = self.directory / token
        base_dir = self.directory / (token + '.base')
        self.directory.mkdir(parents=True, exist_ok=True)
        target.mkdir(parents=True, exist_ok=True)
        base_dir.mkdir(parents=True, exist_ok=True)

        manifest: dict[str, dict[str, object]] = {}
        total_bytes = 0
        count = 0
        try:
            for dirpath, dirnames, filenames in os.walk(source, followlinks=False):
                dirnames[:] = sorted(
                    d for d in dirnames
                    if d not in _COPY_SKIP_DIRS and not (Path(dirpath) / d).is_symlink()
                )
                for fname in sorted(filenames):
                    fp = Path(dirpath) / fname
                    if fp.is_symlink():
                        continue
                    try:
                        st = fp.stat()
                    except OSError:
                        continue
                    if st.st_size > _COPY_MAX_FILE_BYTES:
                        continue
                    if total_bytes + st.st_size > _COPY_MAX_TOTAL_BYTES or count >= _COPY_MAX_FILES:
                        continue
                    try:
                        data = fp.read_bytes()
                    except OSError:
                        continue
                    rel = fp.resolve().relative_to(source).as_posix()
                    dst = target / rel
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(data)
                    bdst = base_dir / rel
                    bdst.parent.mkdir(parents=True, exist_ok=True)
                    bdst.write_bytes(data)
                    mode = st.st_mode & 0o777
                    if os.name != 'nt':
                        try:
                            os.chmod(dst, mode)
                        except OSError:
                            pass
                    manifest[rel] = {
                        'sha256': hashlib.sha256(data).hexdigest(),
                        'size': len(data),
                        'mode': mode,
                    }
                    total_bytes += len(data)
                    count += 1
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            shutil.rmtree(base_dir, ignore_errors=True)
            raise

        base_digest = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode('utf-8')).hexdigest()
        value = {
            'root': str(target),
            'source': str(source),
            'base': base_digest,
            'base_dir': str(base_dir),
            'branch': None,
            'mode': 'copy',
            'status': 'isolated',
        }
        self._save(value)
        self._save_manifest(str(target), manifest)
        return value

    def _build_copy_patch(self, root, value) -> tuple[bytes, list[str]]:
        target = Path(value['root']).resolve()
        base_dir = Path(value.get('base_dir') or '').resolve() if value.get('base_dir') else None
        manifest = self._get_manifest(value['root'])
        current = self._scan_dir_files(target)
        changed: list[str] = []
        chunks: list[str] = []

        for rel in sorted(set(manifest) | set(current)):
            old_meta = manifest.get(rel)
            new_meta = current.get(rel)
            if old_meta and new_meta and old_meta['sha256'] == new_meta['sha256']:
                continue
            changed.append(rel)
            old_bytes = b''
            if old_meta and base_dir and (base_dir / rel).is_file():
                old_bytes = (base_dir / rel).read_bytes()
            new_bytes = b''
            if new_meta and (target / rel).is_file():
                new_bytes = (target / rel).read_bytes()

            is_bin = (b'\x00' in old_bytes[:4096]) or (b'\x00' in new_bytes[:4096])
            if not is_bin:
                try:
                    old_text = old_bytes.decode('utf-8') if old_meta else ''
                    new_text = new_bytes.decode('utf-8') if new_meta else ''
                except UnicodeDecodeError:
                    is_bin = True

            if is_bin:
                old_sha = old_meta['sha256'] if old_meta else '0' * 64
                new_sha = new_meta['sha256'] if new_meta else '0' * 64
                chunks.append(
                    f'diff --git a/{rel} b/{rel}\n'
                    f'Binary files a/{rel} ({old_sha[:12]}) and b/{rel} ({new_sha[:12]}) differ\n'
                )
            else:
                from_label = f'a/{rel}' if old_meta else '/dev/null'
                to_label = f'b/{rel}' if new_meta else '/dev/null'
                diff_lines = list(
                    difflib.unified_diff(
                        old_text.splitlines(True),
                        new_text.splitlines(True),
                        fromfile=from_label,
                        tofile=to_label,
                    )
                )
                chunks.append(f'diff --git a/{rel} b/{rel}\n' + ''.join(diff_lines))

        patch = ''.join(chunks).encode('utf-8')
        if len(patch) > 32 * 1024 * 1024:
            raise ValueError('隔离变更超过 32 MiB，请拆分工作区或手动合入')
        return patch, changed

    def preview_isolated_diff(self, root):
        value = self.get(root)
        if not value or value.get('mode') != 'copy':
            raise ValueError('当前工作区不是已登记的副本隔离工作区')
        if value['status'] != 'isolated':
            raise ValueError('此工作区已合入；请从原项目创建新的隔离工作区')
        patch, changed = self._build_copy_patch(root, value)
        digest = hashlib.sha256(patch).hexdigest()
        with connect_sqlite(self.path) as db:
            db.execute('INSERT OR REPLACE INTO workspace_previews VALUES (?,?,?)', (value['root'], digest, patch))
        page = self.preview_page(root, digest, 0)
        page['changed_paths'] = changed
        return page

    def apply_isolated_copy(self, root, expected_sha256):
        value = self.get(root)
        if not value or value.get('mode') != 'copy':
            raise ValueError('当前工作区不是已登记的副本隔离工作区')
        if value['status'] != 'isolated':
            raise ValueError('此工作区已合入；请从原项目创建新的隔离工作区')
        patch, changed = self._build_copy_patch(root, value)
        if not patch or not changed:
            raise ValueError('隔离工作区没有变更')
        if hashlib.sha256(patch).hexdigest() != expected_sha256:
            raise ValueError('隔离工作区在预览后发生变化；请重新预览')

        source = Path(value['source']).resolve()
        target = Path(value['root']).resolve()
        manifest = self._get_manifest(value['root'])
        current = self._scan_dir_files(target)

        # Preflight: ensure source has not diverged from baseline for any tracked or added file
        for rel, old_meta in manifest.items():
            src_file = source / rel
            if not src_file.is_file() or src_file.is_symlink():
                raise ValueError(f'原项目文件已变化或删除（{rel}）；未合入任何隔离变更')
            if hashlib.sha256(src_file.read_bytes()).hexdigest() != old_meta['sha256']:
                raise ValueError(f'原项目文件存在并发修改（{rel}）；未合入任何隔离变更')
        for rel in changed:
            if rel not in manifest:
                src_file = source / rel
                if src_file.exists():
                    raise ValueError(f'原项目已存在同名文件（{rel}）；未合入任何隔离变更')

        # Apply changes atomically to source
        for rel in changed:
            src_file = source / rel
            dst_in_copy = target / rel
            if rel in current and dst_in_copy.is_file():
                src_file.parent.mkdir(parents=True, exist_ok=True)
                data = dst_in_copy.read_bytes()
                fd, tmp = tempfile.mkstemp(prefix='.ccode-apply-', dir=src_file.parent)
                try:
                    with os.fdopen(fd, 'wb') as out:
                        out.write(data)
                        out.flush()
                    if os.name != 'nt':
                        os.chmod(tmp, int(current[rel].get('mode', 0o644)))
                    replace_file_atomic(tmp, src_file)
                finally:
                    if os.path.exists(tmp):
                        os.unlink(tmp)
            elif rel in manifest and rel not in current:
                if src_file.is_file() and not src_file.is_symlink():
                    src_file.unlink()

        value['status'] = 'applied'
        value['applied_sha256'] = expected_sha256
        self._save(value)
        return value

    def cleanup_isolated_copy(self, root):
        value = self.get(root)
        if not value or value.get('mode') != 'copy' or value['status'] != 'applied' or not value.get('applied_sha256'):
            raise ValueError('只允许清理已合入且有补丁记录的隔离工作区')
        target = Path(value['root'])
        if target.is_symlink() or not target.resolve().is_relative_to(self.directory):
            raise ValueError('隔离目录路径已变化，未清理')
        patch, _ = self._build_copy_patch(root, value)
        if hashlib.sha256(patch).hexdigest() != value['applied_sha256']:
            raise ValueError('隔离工作区在合入后发生变化，未清理任何内容')
        shutil.rmtree(target)
        base_dir = Path(value['base_dir']) if value.get('base_dir') else None
        if base_dir and base_dir.exists() and base_dir.resolve().is_relative_to(self.directory):
            shutil.rmtree(base_dir, ignore_errors=True)
        value['status'] = 'removed'
        self._save(value)
        with connect_sqlite(self.path) as db:
            db.execute('DELETE FROM workspace_previews WHERE root=?', (value['root'],))
            db.execute('DELETE FROM workspace_manifests WHERE root=?', (value['root'],))
        return value

    def create(self, source, *, mode: str | None = None):
        source = Path(source).resolve()
        if self.get(source):
            raise ValueError('当前已经是隔离工作区，请先切换到原项目')
        if mode == 'copy':
            return self.create_isolated_copy(source)
        try:
            toplevel = self._git(source, 'rev-parse', '--show-toplevel').decode('utf-8', 'replace').strip()
            is_git_root = Path(toplevel).resolve() == source
        except (ValueError, OSError, subprocess.SubprocessError):
            is_git_root = False
        if not is_git_root:
            if mode == 'git':
                raise ValueError('请选择 Git 仓库根目录')
            return self.create_isolated_copy(source)
        if self._git(source, 'status', '--porcelain', '--untracked-files=all').strip():
            raise ValueError('原项目有未提交修改；请先提交或自行保存后再创建隔离工作区')
        base = self._git(source, 'rev-parse', 'HEAD').decode().strip()
        token = uuid.uuid4().hex
        target = self.directory / token
        self.directory.mkdir(parents=True, exist_ok=True)
        branch = 'codex/task-' + token[:12]
        self._git(source, 'worktree', 'add', '-b', branch, str(target), base)
        value = {'root': str(target), 'source': str(source), 'base': base, 'branch': branch, 'mode': 'git', 'status': 'isolated'}
        self._save(value)
        return value

    def changed_paths(self, root):
        """Include new, committed and unstaged files without touching the user's index."""
        value = self.get(root)
        if not value or value['status'] != 'isolated':
            raise ValueError('未登记的隔离工作区')
        if value.get('mode') == 'copy':
            _, changed = self._build_copy_patch(root, value)
            return sorted(changed)
        paths = self._git(root, 'diff', '--no-renames', '--name-only', '-z', value['base'], '--')
        paths += self._git(root, 'ls-files', '-z', '--others', '--exclude-standard')
        return sorted({os.fsdecode(name) for name in paths.split(b'\0') if name})

    def patch(self, root):
        value = self.get(root)
        if not value:
            raise ValueError('当前工作区不是已登记的隔离工作区')
        if value['status'] != 'isolated':
            raise ValueError('此工作区已合入；请从原项目创建新的隔离工作区')
        if value.get('mode') == 'copy':
            patch, _ = self._build_copy_patch(root, value)
            return value, patch
        return value, self._build_patch(root, value)

    def _build_patch(self, root, value):
        # A temporary index includes new files without staging the user's index.
        with tempfile.TemporaryDirectory(prefix='ccode-worktree-index-') as temp:
            env = dict(os.environ, GIT_INDEX_FILE=str(Path(temp) / 'index'))
            self._git(root, 'read-tree', 'HEAD', env=env)
            self._git(root, 'add', '--all', '--', '.', env=env)
            patch = self._git(root, 'diff', '--cached', '--binary', '--no-ext-diff', value['base'], '--', '.', env=env)
        if len(patch) > 32 * 1024 * 1024:
            raise ValueError('隔离变更超过 32 MiB，请拆分工作区或手动合入')
        return patch

    def preview(self, root):
        value = self.get(root)
        if value and value.get('mode') == 'copy':
            return self.preview_isolated_diff(root)
        value, patch = self.patch(root)
        digest = hashlib.sha256(patch).hexdigest()
        with connect_sqlite(self.path) as db:
            db.execute('INSERT OR REPLACE INTO workspace_previews VALUES (?,?,?)', (value['root'], digest, patch))
        return self.preview_page(root, digest, 0)

    def preview_page(self, root, digest, offset=0):
        value = self.get(root)
        if not value or not re.fullmatch(r'[0-9a-f]{64}', digest) or offset < 0:
            raise ValueError('无效的隔离补丁预览请求')
        with connect_sqlite(self.path) as db:
            row = db.execute('SELECT length(patch),substr(patch,?,?) FROM workspace_previews WHERE root=? AND sha256=?',
                             (offset + 1, 100000, value['root'], digest)).fetchone()
        if row is None:
            raise ValueError('补丁预览已更新或清理，请重新预览')
        size, raw = row
        if offset > size:
            raise ValueError('补丁分页位置超出范围')
        decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        text = decoder.decode(raw, final=offset + len(raw) == size)
        consumed = len(raw) - len(decoder.getstate()[0])
        next_offset = offset + consumed if offset + consumed < size else None
        return {**value, 'sha256': digest, 'bytes': size, 'diff': text, 'offset': offset,
                'offset_unit': 'bytes', 'next_offset': next_offset, 'limited': next_offset is not None}

    def preview_bytes(self, root, digest):
        value = self.get(root)
        if not value or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('无效的隔离补丁下载请求')
        with connect_sqlite(self.path) as db:
            row = db.execute('SELECT patch FROM workspace_previews WHERE root=? AND sha256=?', (value['root'], digest)).fetchone()
        if not row:
            raise ValueError('补丁预览已更新或清理，请重新预览')
        return row[0]

    def list(self, source):
        source = str(Path(source).resolve())
        with connect_sqlite(self.path) as db:
            rows = db.execute('SELECT body FROM workspaces ORDER BY rowid DESC').fetchall()
        return [value for row in rows if (value := json.loads(row[0]))['source'] == source and value['status'] != 'removed']

    def remove_applied(self, root):
        value = self.get(root)
        if value and value.get('mode') == 'copy':
            return self.cleanup_isolated_copy(root)
        if not value or value['status'] != 'applied' or not value.get('applied_sha256'):
            raise ValueError('只允许清理已合入且有补丁记录的隔离工作区')
        target = Path(value['root'])
        if target.is_symlink() or not target.resolve().is_relative_to(self.directory):
            raise ValueError('隔离目录路径已变化，未清理')
        # Ignored files (e.g. a local .env) are not represented by the patch.
        if self._git(root, 'ls-files', '--others', '--ignored', '--exclude-standard', '-z'):
            raise ValueError('隔离目录有被 Git 忽略的文件，请自行保留后再清理')
        patch = self._build_patch(root, value)
        if hashlib.sha256(patch).hexdigest() != value['applied_sha256']:
            raise ValueError('隔离工作区在合入后发生变化，未清理任何内容')
        # Dirty bytes match the already-applied patch; keep the branch/commits.
        self._git(value['source'], 'worktree', 'remove', '--force', str(target))
        value['status'] = 'removed'
        self._save(value)
        with connect_sqlite(self.path) as db:
            db.execute('DELETE FROM workspace_previews WHERE root=?', (value['root'],))
        return value

    def apply(self, root, expected_sha256):
        value = self.get(root)
        if value and value.get('mode') == 'copy':
            return self.apply_isolated_copy(root, expected_sha256)
        value, patch = self.patch(root)
        if not patch:
            raise ValueError('隔离工作区没有变更')
        if hashlib.sha256(patch).hexdigest() != expected_sha256:
            raise ValueError('隔离工作区在预览后发生变化；请重新预览')
        source = value['source']
        if self._git(source, 'rev-parse', 'HEAD').decode().strip() != value['base']:
            raise ValueError('原项目的提交已变化，请手动合入以解决冲突')
        if self._git(source, 'status', '--porcelain', '--untracked-files=all').strip():
            raise ValueError('原项目有未提交修改；未合入任何隔离变更')
        self._git(source, 'apply', '--check', '--binary', '-', input=patch)
        self._git(source, 'apply', '--binary', '-', input=patch)
        value['status'] = 'applied'
        value['applied_sha256'] = expected_sha256
        self._save(value)
        return value
