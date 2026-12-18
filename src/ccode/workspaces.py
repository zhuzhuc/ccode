"""Opt-in Git worktrees; review a complete patch before applying to the source."""
from __future__ import annotations

import hashlib
import codecs
import re
import json
import os
import sqlite3
import subprocess
import tempfile
import uuid
from pathlib import Path


from ccode.configuration import connect_sqlite


class Workspaces:
    def __init__(self, db_path, directory):
        self.path, self.directory = Path(db_path), Path(directory).resolve()
        with connect_sqlite(self.path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS workspaces(root TEXT PRIMARY KEY, body TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS workspace_previews(root TEXT PRIMARY KEY, sha256 TEXT NOT NULL, patch BLOB NOT NULL)')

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

    def create(self, source):
        source = Path(source).resolve()
        if self.get(source):
            raise ValueError('当前已经是隔离工作区，请先切换到原项目')
        toplevel = self._git(source, 'rev-parse', '--show-toplevel').decode('utf-8', 'replace').strip()
        if Path(toplevel).resolve() != source:
            raise ValueError('请选择 Git 仓库根目录')
        if self._git(source, 'status', '--porcelain', '--untracked-files=all').strip():
            raise ValueError('原项目有未提交修改；请先提交或自行保存后再创建隔离工作区')
        base = self._git(source, 'rev-parse', 'HEAD').decode().strip()
        token = uuid.uuid4().hex
        target = self.directory / token
        self.directory.mkdir(parents=True, exist_ok=True)
        branch = 'codex/task-' + token[:12]
        self._git(source, 'worktree', 'add', '-b', branch, str(target), base)
        value = {'root': str(target), 'source': str(source), 'base': base, 'branch': branch, 'status': 'isolated'}
        self._save(value)
        return value

    def changed_paths(self, root):
        """Include new, committed and unstaged files without touching the user's index."""
        value = self.get(root)
        if not value or value['status'] != 'isolated':
            raise ValueError('未登记的隔离工作区')
        paths = self._git(root, 'diff', '--no-renames', '--name-only', '-z', value['base'], '--')
        paths += self._git(root, 'ls-files', '-z', '--others', '--exclude-standard')
        return sorted({os.fsdecode(name) for name in paths.split(b'\0') if name})

    def patch(self, root):
        value = self.get(root)
        if not value:
            raise ValueError('当前工作区不是已登记的隔离工作区')
        if value['status'] != 'isolated':
            raise ValueError('此工作区已合入；请从原项目创建新的隔离工作区')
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
