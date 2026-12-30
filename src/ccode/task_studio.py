"""Durable execution evidence, conservative snapshots and source-backed memory."""
from __future__ import annotations

import base64
import contextvars
import difflib
import hashlib
import json
import os
import sqlite3
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from ccode.configuration import data_dir, env, connect_sqlite, replace_file_atomic

active_task = contextvars.ContextVar('ccode_task', default=None)
MAX_FILE = 512 * 1024
MAX_TOTAL = 16 * 1024 * 1024


def digest(data):
    return hashlib.sha256(data).hexdigest()


MAX_ENTRIES = 10000
IGNORED_DIRS = {
    '.git', '.venv', 'venv', 'node_modules', 'build', 'dist', 'archive',
    '__pycache__', '.pytest_cache', '.mypy_cache',
    'browser_profile', 'logs', 'cache', 'tmp', 'temp', 'AppData', 'Application Support', '.ccode',
    'cyberfox_runs', 'cyberfox_uploads', 'WebView2',
}
IGNORED_SUFFIXES = (
    '.pem', '.key', '.sqlite', '.sqlite3', '.sqlite3-wal', '.sqlite3-shm',
    '.db-wal', '.db-shm', '.db-journal',
)


def excluded_name(name):
    path = Path(str(name).replace(chr(92), '/'))
    low = str(path).lower()
    return (
        any(part in IGNORED_DIRS for part in path.parts)
        or path.name.lower() in {'transportsecurity', 'preferences', 'local state',
                                  'network persistent state', 'cookies', 'cookies-journal'}
        or path.name.startswith('.env')
        or path.name in {'mcp.json', 'skills.json', '.DS_Store', 'Thumbs.db', 'server-port.json', 'win-prefs.json'}
        or low.endswith(IGNORED_SUFFIXES)
    )


def snapshot(root):
    """Bounded text baseline for Git projects and ordinary directories alike."""
    root = Path(root).resolve()
    result, skipped = {}, []
    if not root.is_dir():
        return {}, ['*']
    try:
        extra = {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)} if os.name == 'nt' else {}
        proc = subprocess.run(['git', '-C', str(root), 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], capture_output=True, timeout=5, check=True, **extra)
        names = sorted(set(os.fsdecode(proc.stdout).split('\0')) - {''})
    except (OSError, subprocess.SubprocessError):
        names = []
        count = 0

        def unreadable(error):
            try:
                relative = Path(error.filename).relative_to(root).as_posix()
                skipped.append('*' if relative == '.' else relative + '/')
            except (TypeError, ValueError):
                skipped.append('*')

        for current, directories, files in os.walk(root, followlinks=False, onerror=unreadable):
            rel = Path(current).relative_to(root)
            kept = []
            for name in sorted(directories):
                relative = (rel / name).as_posix()
                count += 1
                if excluded_name(relative) or (Path(current) / name).is_symlink() or count > MAX_ENTRIES:
                    skipped.append(relative + '/')
                else:
                    kept.append(name)
            directories[:] = kept
            for name in sorted(files):
                relative = (rel / name).as_posix()
                count += 1
                if count > MAX_ENTRIES:
                    skipped.append(relative)
                else:
                    names.append(relative)
            if count > MAX_ENTRIES:
                # Remaining subtrees are explicitly excluded, never inferred deleted.
                skipped.extend((rel / name).as_posix() + '/' for name in directories)
                directories[:] = []
    total = 0
    for index, name in enumerate(names):
        path = root / name
        if index >= MAX_ENTRIES or excluded_name(name) or path.is_symlink() or not path.resolve().is_relative_to(root):
            skipped.append(name)
            continue
        if not path.is_file():
            continue
        try:
            st = path.stat()
            size = st.st_size
            if size > MAX_FILE or total + size > MAX_TOTAL:
                skipped.append(name)
                continue
            data = path.read_bytes()
            if b'\0' in data:
                skipped.append(name)
                continue
            data.decode('utf-8')
            mode = st.st_mode & 0o777
        except (OSError, UnicodeError):
            skipped.append(name)
            continue
        total += len(data)
        result[name] = file_state(data, mode)
    return result, skipped


def file_state(data, mode):
    return None if data is None else {'data': base64.b64encode(data).decode(), 'hash': digest(data), 'mode': mode}


def atomic_restore(path, data, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.ccode-restore-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != 'nt':
            os.chmod(temporary, mode)
        replace_file_atomic(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def diagnose(output):
    value = output.lower()
    for words, category, hint in [
        (('permission denied', 'operation not permitted'), 'permission', '检查文件权限或审批状态，不自动提升权限。'),
        (('command not found', 'modulenotfounderror', 'no module named'), 'dependency', '检查解释器、依赖和 PATH，修正环境后再试。'),
        (('no such file', 'not found'), 'path', '先核实真实路径与当前工作目录。'),
        (('timeout', 'timed out', 'connection reset', 'temporarily unavailable'), 'transient', '可能是暂时性故障；调整方案后有限重试。'),
        (('assertionerror', 'failed', 'syntaxerror'), 'validation', '读取失败位置，修复原因后重新验证。'),
    ]:
        if any(word in value for word in words):
            return {'category': category, 'hint': hint}
    return {'category': 'execution', 'hint': '检查命令和实际输出，避免重复执行同一失败操作。'}


def _split_task_blobs(task: dict) -> tuple[dict, str | None, str | None]:
    """Separate multi-MB base64 snapshots from compact task metadata."""
    has_before = 'before' in task
    before_json = json.dumps(task['before'], ensure_ascii=False) if has_before else None
    raw_changes = task.get('changes') or []
    has_change_blobs = any(('before' in c or 'after' in c) for c in raw_changes)
    if has_change_blobs:
        changes_blobs_json = json.dumps(
            [{'before': c.get('before'), 'after': c.get('after')} for c in raw_changes],
            ensure_ascii=False,
        )
        slim_changes = [{k: v for k, v in c.items() if k not in {'before', 'after'}} for c in raw_changes]
    else:
        changes_blobs_json = None
        slim_changes = raw_changes
    meta = {k: v for k, v in task.items() if k != 'before'}
    meta['changes'] = slim_changes
    return meta, before_json, changes_blobs_json


def _merge_task_blobs(task: dict, blob_row: tuple | None) -> dict:
    if not blob_row:
        return task
    before_json, changes_blobs_json = blob_row
    out = dict(task)
    if before_json is not None and 'before' not in out:
        out['before'] = json.loads(before_json)
    if changes_blobs_json is not None and out.get('changes'):
        blobs = json.loads(changes_blobs_json)
        merged = []
        for idx, c in enumerate(out['changes']):
            if idx < len(blobs) and ('before' not in c and 'after' not in c):
                merged.append({**c, 'before': blobs[idx].get('before'), 'after': blobs[idx].get('after')})
            else:
                merged.append(c)
        out['changes'] = merged
    return out


class TaskStudio:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, body TEXT NOT NULL, root TEXT, status TEXT);
                CREATE TABLE IF NOT EXISTS task_blobs(task_id TEXT PRIMARY KEY, before_json TEXT, changes_blobs_json TEXT);
                CREATE TABLE IF NOT EXISTS events(task_id TEXT, seq INTEGER, body TEXT, PRIMARY KEY(task_id,seq));
                CREATE TABLE IF NOT EXISTS revisions(task_id TEXT, seq INTEGER, path TEXT, body TEXT, PRIMARY KEY(task_id,seq));
                CREATE TABLE IF NOT EXISTS memories(id TEXT PRIMARY KEY, body TEXT NOT NULL, root TEXT);
                CREATE TABLE IF NOT EXISTS evaluations(id TEXT PRIMARY KEY, body TEXT NOT NULL);
            ''')
            task_cols = {r[1] for r in db.execute("PRAGMA table_info(tasks)").fetchall()}
            if 'root' not in task_cols:
                db.execute("ALTER TABLE tasks ADD COLUMN root TEXT")
            if 'status' not in task_cols:
                db.execute("ALTER TABLE tasks ADD COLUMN status TEXT")
            mem_cols = {r[1] for r in db.execute("PRAGMA table_info(memories)").fetchall()}
            if 'root' not in mem_cols:
                db.execute("ALTER TABLE memories ADD COLUMN root TEXT")
            db.execute("UPDATE tasks SET root=json_extract(body,'$.root'), status=json_extract(body,'$.status') WHERE root IS NULL OR status IS NULL")
            db.execute("UPDATE memories SET root=json_extract(body,'$.root') WHERE root IS NULL")
            db.execute("CREATE INDEX IF NOT EXISTS idx_tasks_root ON tasks(root)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status_root ON tasks(status, root)")
            db.execute("CREATE INDEX IF NOT EXISTS idx_memories_root ON memories(root)")
        # Running records from a previous server process are interrupted, never successful.
        with self.db() as db:
            running_ids = [r[0] for r in db.execute("SELECT id FROM tasks WHERE status='running'").fetchall()]
        for tid in running_ids:
            task = self.get(tid)
            task['status'] = 'interrupted'
            task['interrupted_at'] = time.time()
            self.save(task)

    def db(self):
        return connect_sqlite(self.path, timeout=10)

    def _write_task(self, db, task: dict, *, preserve_existing_blobs: bool = False):
        meta, before_json, changes_blobs_json = _split_task_blobs(task)
        db.execute(
            'INSERT OR REPLACE INTO tasks(id, body, root, status) VALUES (?,?,?,?)',
            (meta['id'], json.dumps(meta, ensure_ascii=False), meta.get('root'), meta.get('status')),
        )
        if before_json is not None or changes_blobs_json is not None:
            db.execute(
                'INSERT OR REPLACE INTO task_blobs(task_id, before_json, changes_blobs_json) VALUES (?,?,?)',
                (meta['id'], before_json, changes_blobs_json),
            )
        elif not preserve_existing_blobs:
            db.execute('DELETE FROM task_blobs WHERE task_id=?', (meta['id'],))

    def save(self, task):
        with self.db() as db:
            self._write_task(db, task)

    def get_meta(self, tid):
        """Fast metadata-only lookup without reading multi-MB snapshot blobs."""
        with self.db() as db:
            row = db.execute('SELECT body FROM tasks WHERE id=?', (tid,)).fetchone()
        if not row:
            raise KeyError(tid)
        return json.loads(row[0])

    def get(self, tid):
        with self.db() as db:
            row = db.execute('SELECT body FROM tasks WHERE id=?', (tid,)).fetchone()
            if not row:
                raise KeyError(tid)
            blob_row = db.execute(
                'SELECT before_json, changes_blobs_json FROM task_blobs WHERE task_id=?',
                (tid,),
            ).fetchone()
        return _merge_task_blobs(json.loads(row[0]), blob_row)

    def list(self, root=None):
        with self.db() as db:
            if root is None:
                rows = db.execute('SELECT body FROM tasks ORDER BY rowid DESC LIMIT 200').fetchall()
            else:
                rows = db.execute(
                    'SELECT body FROM tasks WHERE root=? ORDER BY rowid DESC LIMIT 200',
                    (str(Path(root).resolve()),),
                ).fetchall()
        return [json.loads(row[0]) for row in rows]

    def start(self, request, root):
        resolved_path = Path(root).resolve()
        resolved_root = str(resolved_path)
        mode = str(getattr(request, 'mode', 'agent') or 'agent').strip().lower()
        explicit_folder = bool(getattr(request, 'folder_path', None))
        # Account chat supports approved reads only. Never diff the implicit home/root directory
        # or read-only modes (ask/plan) — scanning ~ takes 1+ second before the first LLM token.
        _parts_lower = {part.casefold() for part in resolved_path.parts}
        _in_temp = resolved_path.is_relative_to(Path(tempfile.gettempdir()).resolve())
        _in_appdata = bool({'appdata', 'application support'} & _parts_lower)
        track_changes = (
            bool(request.use_tools)
            and request.provider not in {"codex", "antigravity", "claude"}
            and mode not in {"ask", "plan"}
            and explicit_folder
            and resolved_path not in {Path.home().resolve(), resolved_path.parent}
            and not (env('DATA_DIR') and resolved_path.is_relative_to(data_dir().resolve()))
            and '.ccode' not in _parts_lower
            and (not _in_appdata or _in_temp)
            and getattr(request, 'sandbox_mode', None) != 'computer_use'
        )
        before, skipped = snapshot(root) if track_changes else ({}, [])
        task = dict(id=uuid.uuid4().hex, conversation_id=request.conversation_id, title=request.message[:120],
                    provider=request.provider, model=request.model, root=resolved_root,
                    status='running', started=time.time(), before=before, snapshot_enabled=track_changes, skipped=skipped,
                    changes=[], review='pending', response='', token_usage=None,
                    goal=request.message, request={key: getattr(request, key, None) for key in
                        ('folder_path', 'file_id', 'use_tools', 'deep_think', 'target')})
        with self.db() as db:
            if getattr(request, 'resume_task_id', None):
                db.execute('BEGIN IMMEDIATE')
            overlap_rows = db.execute(
                "SELECT id, body FROM tasks WHERE status='running' AND root=?",
                (resolved_root,),
            ).fetchall()
            task['overlap'] = bool(overlap_rows)
            for other_id, other_body in overlap_rows:
                other_meta = json.loads(other_body)
                if not other_meta.get('overlap'):
                    other_meta['overlap'] = True
                    db.execute(
                        'UPDATE tasks SET body=? WHERE id=?',
                        (json.dumps(other_meta, ensure_ascii=False), other_id),
                    )
            if getattr(request, 'resume_task_id', None):
                row = db.execute('SELECT body FROM tasks WHERE id=?', (request.resume_task_id,)).fetchone()
                if not row:
                    raise ValueError('原任务不存在')
                parent = json.loads(row[0])
                if parent['status'] not in {'interrupted', 'failed', 'cancelled'} or parent['root'] != task['root']:
                    raise ValueError('原任务状态或工作区已变化，请重新核对')
                if parent.get('continued_by'):
                    raise ValueError('原任务已有后续任务，请查看最新任务记录')
                task['resumed_from'] = parent['id']
                parent['continued_by'] = task['id']
                self._write_task(db, task)
                db.execute('UPDATE tasks SET body=? WHERE id=?', (json.dumps(parent, ensure_ascii=False), parent['id']))
            else:
                self._write_task(db, task)
            entry = {'type': 'task_start', 'summary': '接收任务', 'status': 'running', 'timestamp': time.time()}
            db.execute('INSERT INTO events VALUES (?, 1, ?)', (task['id'], json.dumps(entry, ensure_ascii=False)))
        return task['id']

    def event(self, tid, event):
        # Do not persist model reasoning; record actions, results and concise status only.
        if event.get('type') in {'think', 'reasoning'}:
            return
        entry = dict(event, timestamp=time.time())
        with self.db() as db:
            db.execute('INSERT INTO events SELECT ?,COALESCE(MAX(seq),0)+1,? FROM events WHERE task_id=?',
                       (tid, json.dumps(entry, ensure_ascii=False), tid))

    def recovery(self, tid):
        task = self.get(tid)
        if task['status'] not in {'interrupted', 'failed', 'cancelled'}:
            raise ValueError('只有中断、失败或已停止的任务可以继续')
        if task.get('continued_by'):
            raise ValueError('此任务已有后续任务：' + task['continued_by'])
        root = Path(task['root'])
        if not root.is_dir() or root.is_symlink() or str(root.resolve()) != str(root):
            raise ValueError('原工作区不存在或路径已变化，请先检查项目')
        current, skipped = snapshot(root)
        expected = dict(task.get('before', {}))
        baseline = 'before' in task
        if not baseline:
            expected.update({c['path']: c.get('after') for c in task.get('changes', [])})
        with self.db() as db:
            revisions = db.execute('SELECT path,body FROM revisions WHERE task_id=? ORDER BY seq', (tid,)).fetchall()
        for name, raw in revisions:
            expected[name] = json.loads(raw)['after']
        for name in expected:
            path = root / name
            if name in current or not path.exists():
                continue
            if Path(name).is_absolute() or '..' in Path(name).parts or path.is_symlink() or not path.resolve().is_relative_to(root):
                skipped.append(name)
                continue
            try:
                if path.is_file() and path.stat().st_size <= 1024 * 1024:
                    data = path.read_bytes()
                    data.decode('utf-8')
                    current[name] = file_state(data, path.stat().st_mode & 0o777)
                else:
                    skipped.append(name)
            except (OSError, UnicodeError):
                skipped.append(name)
        changed = []
        for name in sorted((set(current) | set(expected)) if baseline else set(expected)):
            old, now = expected.get(name), current.get(name)
            if old != now:
                changed.append({'path': name, 'status': 'unavailable' if name in skipped else 'deleted' if now is None else 'added' if old is None else 'modified',
                                'expected_hash': old['hash'] if old else None, 'current_hash': now['hash'] if now else None})
        operations = {}
        events = self.events(tid)
        for event in events:
            if not event.get('tool'):
                continue
            key = event.get('call_id') or 'event-' + str(event['seq'])
            previous = operations.get(key, {})
            status = event.get('status') or ('completed' if event.get('ok') else 'unknown')
            if event.get('type') == 'tool_start':
                status = 'unknown'
            if status in {'pending', 'running'}:
                status = 'unknown'
            operations[key] = {**previous, 'tool': event['tool'], 'status': status,
                               'summary': str(event.get('summary') or event.get('reason') or '')[:1000],
                               'output': str(event.get('output') or '')[-1600:], 'exit_code': event.get('exit_code')}
        recorded = list(operations.values())
        goal = task.get('goal') or task.get('request', {}).get('message') or task['title']
        payload = {'task_id': tid, 'root': str(root), 'goal': goal, 'status': task['status'],
                   'files': {name: [value['hash'], value['mode']] for name, value in current.items()},
                   'last_event': events[-1]['seq'] if events else 0, 'continued_by': task.get('continued_by'), 'skipped': skipped}
        signature = digest(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode())
        return {'task_id': tid, 'root': str(root), 'goal': goal, 'legacy_goal': not bool(task.get('goal')),
                'digest': signature, 'operations': recorded[-20:], 'operation_count': len(recorded),
                'uncertain_count': sum(o['status'] == 'unknown' for o in recorded),
                'changed_files': changed[:100], 'changed_count': len(changed), 'skipped_count': len(skipped),
                'file_count': len(current), 'baseline_available': baseline,
                'file_id': task.get('request', {}).get('file_id'), 'use_tools': task.get('request', {}).get('use_tools', True)}

    def events(self, tid):
        with self.db() as db:
            rows = db.execute('SELECT seq,body FROM events WHERE task_id=? ORDER BY seq', (tid,)).fetchall()
        return [dict(json.loads(body), seq=seq) for seq, body in rows]

    def record_file_write(self, tid, path, before_data, after_data, mode):
        """Record each scoped write, including ignored files missing from the baseline."""
        try:
            task = self.get_meta(tid)
            root = Path(task['root']).resolve()
            path = Path(path)
            name = path.resolve().relative_to(root).as_posix()
            if excluded_name(name) or path.is_symlink():
                return
            before = file_state(before_data, mode)
            after = file_state(after_data, mode)
            entry = dict(before=before, after=after, timestamp=time.time())
            with self.db() as db:
                db.execute('INSERT INTO revisions SELECT ?,COALESCE(MAX(seq),0)+1,?,? FROM revisions WHERE task_id=?',
                           (tid, name, json.dumps(entry), tid))
            self.event(tid, {'type': 'file_revision', 'path': name, 'summary': '已记录文件修改：' + name,
                             'before_hash': before['hash'] if before else None, 'after_hash': after['hash']})
        except (OSError, ValueError, KeyError, sqlite3.Error):
            # A journal error must not disguise a successfully committed file write.
            return

    def finish(self, tid, status, response=''):
        task = self.get(tid)
        after, skipped = snapshot(task['root']) if task['snapshot_enabled'] else ({}, [])
        excluded = set(task['skipped']) | set(skipped)
        before = task.get('before', {})
        revisions = {}
        with self.db() as db:
            rows = db.execute('SELECT path,body FROM revisions WHERE task_id=? ORDER BY seq', (tid,)).fetchall()
        for name, raw in rows:
            record = json.loads(raw)
            if name not in revisions:
                revisions[name] = dict(before=record['before'], after=record['after'], count=1)
            else:
                revisions[name]['after'] = record['after']
                revisions[name]['count'] += 1
        changes = []
        for name in sorted(set(before) | set(after) | set(revisions)):
            journal = revisions.get(name)
            is_excluded = any(item == '*' or name == item or item.endswith('/') and name.startswith(item) for item in excluded)
            if is_excluded and not journal:
                continue
            old, new = before.get(name), after.get(name)
            if journal:
                if name not in before:
                    old = journal['before']
                if name not in after:
                    path = Path(task['root']) / name
                    if path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(Path(task['root'])) and path.stat().st_size <= 1024 * 1024:
                        data = path.read_bytes()
                        try:
                            data.decode('utf-8')
                            new = file_state(data, path.stat().st_mode & 0o777)
                        except UnicodeError:
                            excluded.add(name)
                            continue
                    elif path.exists() or path.is_symlink():
                        excluded.add(name)
                        continue
            if old == new:
                continue
            a = base64.b64decode(old['data']).decode() if old else ''
            b = base64.b64decode(new['data']).decode() if new else ''
            diff_lines = list(difflib.unified_diff(a.splitlines(True), b.splitlines(True), fromfile='a/'+name, tofile='b/'+name))
            added = sum(1 for line in diff_lines if line.startswith('+') and not line.startswith('+++'))
            removed = sum(1 for line in diff_lines if line.startswith('-') and not line.startswith('---'))
            full_path = Path(task['root']) / name
            changes.append(dict(path=name, name=full_path.name, dir=str(full_path.parent),
                                added=added, removed=removed,
                                before=old, after=new, review='pending', revisions=journal['count'] if journal else 0,
                                diff=''.join(diff_lines)))
        events = self.events(tid)
        tools = {}
        verification = {'status': 'not_verified', 'checks': [], 'reason': '尚未执行可确认的自动验证', 'repair_attempts': 0}
        for event in events:
            if event.get('tool') and event.get('type') != 'tool_start':
                tools[event.get('call_id') or str(event['seq'])] = event
            if event.get('type') == 'verification' and event.get('status') in {'passed', 'failed', 'not_verified'}:
                verification = {key: event[key] for key in ('status', 'checks', 'reason', 'repair_attempts', 'kinds') if key in event}
        failures = sum(e.get('ok') is False for e in tools.values())
        task.update(status=status, response=response, ended=time.time(), changes=changes,
                    duration_ms=round((time.time()-task['started'])*1000), tool_calls=len(tools), failures=failures,
                    verification=verification, skipped=sorted(excluded))
        task.pop('before', None)
        self.save(task)
        self.event(tid, {'type': 'task_end', 'status': status, 'summary': '执行结束，验证结果请查看工具证据'})

    def public(self, task):
        return {k: v for k, v in task.items() if k not in {'before', 'changes', 'request', 'goal'}} | {
            'changes': [{k: v for k, v in c.items() if k not in {'before', 'after'}} for c in task['changes']]}

    def review(self, tid, action, paths=None):
        if action not in {'accept', 'revert'}:
            raise ValueError('不支持的审阅操作')
        task = self.get(tid)
        if task['status'] == 'running':
            raise ValueError('任务未结束，不能审阅')
        with self.db() as db:
            running_in_root = db.execute(
                "SELECT 1 FROM tasks WHERE status='running' AND root=? LIMIT 1",
                (task['root'],),
            ).fetchone()
        if running_in_root:
            raise ValueError('工作区正在执行任务，请结束后再审阅')
        if action == 'revert' and task.get('overlap'):
            raise ValueError('执行期间有其他任务同时访问工作区，无法确定变更归属；请手动审阅')
        pending = [c for c in task['changes'] if c.get('review', task['review']) == 'pending']
        if paths is None:
            changes = pending
        else:
            wanted = set(paths)
            changes = [c for c in pending if c['path'] in wanted]
            if not wanted or {c['path'] for c in changes} != wanted:
                raise ValueError('选择的文件不存在或已审阅')
        if not changes:
            raise ValueError('没有待审阅的文件')
        if action == 'revert':
            root = Path(task['root']).resolve()
            # Preflight all selected paths before touching any file.
            for change in changes:
                relative = Path(change['path'])
                path = root / relative
                if relative.is_absolute() or '..' in relative.parts or path.is_symlink() or not path.resolve().is_relative_to(root):
                    raise ValueError('路径已变化：' + change['path'])
                for parent in path.parents:
                    if parent == root:
                        break
                    if parent.is_symlink() or parent.exists() and not parent.is_dir():
                        raise ValueError('父目录已变化：' + change['path'])
                expected = change['after']
                if expected is None:
                    matches = not path.exists()
                else:
                    matches = path.is_file() and digest(path.read_bytes()) == expected['hash'] and path.stat().st_mode & 0o777 == expected['mode']
                if not matches:
                    raise ValueError('检测到任务之后的修改，未撤销任何文件：' + change['path'])
            for change in changes:
                path = root / change['path']
                old = change['before']
                if old is None:
                    path.unlink()
                else:
                    atomic_restore(path, base64.b64decode(old['data']), old['mode'])
        review_status = 'reverted' if action == 'revert' else 'accepted'
        for change in changes:
            change['review'] = review_status
        states = {c.get('review', 'pending') for c in task['changes']}
        task['review'] = 'pending' if 'pending' in states else next(iter(states)) if len(states) == 1 else 'mixed'
        self.save(task)
        self.event(tid, {'type': 'review', 'status': review_status, 'paths': [c['path'] for c in changes]})
        return self.public(task)

    def review_hunk(self, tid: str, path: str, hunk_index: int, action: str):
        """Accept or reject/revert a single unified-diff hunk of an agent-generated file change."""
        from ccode.git_scm import apply_hunk_to_text, parse_unified_hunks

        act = str(action or '').strip().lower()
        if act not in {'accept', 'reject', 'revert'}:
            raise ValueError('不支持的分块审阅操作')
        is_reject = act in {'reject', 'revert'}

        task = self.get(tid)
        if task['status'] == 'running':
            raise ValueError('任务未结束，不能审阅')
        with self.db() as db:
            running_in_root = db.execute(
                "SELECT 1 FROM tasks WHERE status='running' AND root=? LIMIT 1",
                (task['root'],),
            ).fetchone()
        if running_in_root:
            raise ValueError('工作区正在执行任务，请结束后再审阅')
        if is_reject and task.get('overlap'):
            raise ValueError('执行期间有其他任务同时访问工作区，无法确定变更归属；请手动审阅')

        norm_path = str(path or '').strip().replace('\\', '/')
        change = next(
            (c for c in task['changes'] if c['path'] == norm_path and c.get('review', task['review']) == 'pending'),
            None,
        )
        if not change:
            raise ValueError('选择的文件不存在或已审阅')

        parsed = parse_unified_hunks(change.get('diff') or '')
        hunks = [h for f in parsed for h in f['hunks']]
        if hunk_index < 0 or hunk_index >= len(hunks):
            raise ValueError(f'变更块索引无效：{hunk_index}')
        hunk = hunks[hunk_index]

        before_state = change.get('before')
        after_state = change.get('after')
        before_text = base64.b64decode(before_state['data']).decode('utf-8') if before_state else ''
        after_text = base64.b64decode(after_state['data']).decode('utf-8') if after_state else ''
        mode = (after_state or before_state or {}).get('mode', 0o644)

        root = Path(task['root']).resolve()
        relative = Path(change['path'])
        full_path = root / relative
        if relative.is_absolute() or '..' in relative.parts or full_path.is_symlink() or not full_path.resolve().is_relative_to(root):
            raise ValueError('路径已变化：' + change['path'])

        if is_reject:
            if after_state is None:
                matches = not full_path.exists()
            else:
                matches = full_path.is_file() and digest(full_path.read_bytes()) == after_state['hash']
            if not matches:
                raise ValueError('检测到任务之后的修改，未撤销变更块：' + change['path'])

            updated_text = apply_hunk_to_text(after_text, hunk, reverse=True)
            updated_bytes = updated_text.encode('utf-8')
            if before_state is None and updated_text == '':
                if full_path.is_file():
                    full_path.unlink()
                change['after'] = None
            else:
                atomic_restore(full_path, updated_bytes, mode)
                change['after'] = file_state(updated_bytes, mode)
            change['_hunks_rejected'] = int(change.get('_hunks_rejected') or 0) + 1
            after_text = updated_text
        else:
            # Accept this hunk by advancing the pending baseline (`before`) forward with this hunk
            updated_before = apply_hunk_to_text(before_text, hunk, reverse=False)
            updated_before_bytes = updated_before.encode('utf-8')
            change['before'] = file_state(updated_before_bytes, mode)
            change['_hunks_accepted'] = int(change.get('_hunks_accepted') or 0) + 1
            before_text = updated_before

        diff_lines = list(
            difflib.unified_diff(
                before_text.splitlines(True),
                after_text.splitlines(True),
                fromfile='a/' + change['path'],
                tofile='b/' + change['path'],
            )
        )
        change['diff'] = ''.join(diff_lines)
        change['added'] = sum(1 for line in diff_lines if line.startswith('+') and not line.startswith('+++'))
        change['removed'] = sum(1 for line in diff_lines if line.startswith('-') and not line.startswith('---'))

        if not change['diff']:
            acc = int(change.get('_hunks_accepted') or 0)
            rej = int(change.get('_hunks_rejected') or 0)
            if acc > 0 and rej > 0:
                change['review'] = 'mixed'
            elif rej > 0:
                change['review'] = 'reverted'
            else:
                change['review'] = 'accepted'

        states = {c.get('review', 'pending') for c in task['changes']}
        task['review'] = 'pending' if 'pending' in states else next(iter(states)) if len(states) == 1 else 'mixed'
        self.save(task)
        self.event(tid, {'type': 'review_hunk', 'action': act, 'path': change['path'], 'hunk_index': hunk_index})
        return self.public(task)

    def list_file_revisions(self, root: str | Path, rel_path: str, *, limit: int = 30) -> list[dict]:
        """List historical TaskStudio file revisions for a given file inside `root`."""
        resolved_root = str(Path(root).resolve())
        norm_rel = str(rel_path or '').strip().replace('\\', '/')
        bound = max(1, min(100, int(limit or 30)))
        with self.db() as db:
            rows = db.execute(
                '''
                SELECT r.task_id, r.seq, r.path, r.body, t.body
                FROM revisions r
                JOIN tasks t ON t.id = r.task_id
                WHERE t.root = ? AND r.path = ?
                ORDER BY r.rowid DESC
                LIMIT ?
                ''',
                (resolved_root, norm_rel, bound),
            ).fetchall()
        out = []
        for task_id, seq, p, raw_rev, raw_task in rows:
            try:
                rev = json.loads(raw_rev)
                tmeta = json.loads(raw_task)
            except Exception:
                continue
            out.append({
                'id': f'rev:{task_id}:{seq}',
                'task_id': task_id,
                'seq': int(seq),
                'path': p,
                'task_title': tmeta.get('title', ''),
                'timestamp': float(rev.get('timestamp') or tmeta.get('ended') or tmeta.get('started') or 0),
                'before': rev.get('before'),
                'after': rev.get('after'),
            })
        return out

    def get_file_revision(self, task_id: str, seq: int) -> dict | None:
        with self.db() as db:
            row = db.execute(
                '''
                SELECT r.task_id, r.seq, r.path, r.body, t.root
                FROM revisions r
                JOIN tasks t ON t.id = r.task_id
                WHERE r.task_id = ? AND r.seq = ?
                ''',
                (task_id, int(seq)),
            ).fetchone()
        if not row:
            return None
        rev = json.loads(row[3])
        return {
            'task_id': row[0],
            'seq': int(row[1]),
            'path': row[2],
            'root': row[4],
            'timestamp': float(rev.get('timestamp') or 0),
            'before': rev.get('before'),
            'after': rev.get('after'),
        }

    def forget(self, root, mid):
        resolved_root = str(Path(root).resolve())
        with self.db() as db:
            row = db.execute('SELECT body FROM memories WHERE id=?', (mid,)).fetchone()
            if not row or json.loads(row[0])['root'] != resolved_root:
                raise ValueError('记忆不存在于当前工作区')
            db.execute('DELETE FROM memories WHERE id=?', (mid,))

    def memories(self, root):
        resolved = Path(root).resolve()
        resolved_str = str(resolved)
        with self.db() as db:
            rows = db.execute('SELECT body FROM memories WHERE root=?', (resolved_str,)).fetchall()
        result = []
        for row in rows:
            memory = json.loads(row[0])
            path = resolved / memory['source']
            try:
                memory['stale'] = not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(resolved) or digest(path.read_bytes()) != memory['source_hash']
            except OSError:
                memory['stale'] = True
            result.append(memory)
        return result

    def remember(self, root, source, content, mid=None):
        root = Path(root).resolve()
        path = root / source
        if path.is_symlink() or not path.resolve().is_relative_to(root) or not path.is_file() or path.stat().st_size > MAX_FILE:
            raise ValueError('来源必须是工作区内的小型文本文件')
        value = dict(id=mid or uuid.uuid4().hex, root=str(root), source=source, source_hash=digest(path.read_bytes()), content=content[:4000], updated=time.time())
        if mid:
            with self.db() as db:
                old = db.execute('SELECT body FROM memories WHERE id=?', (mid,)).fetchone()
            if not old or json.loads(old[0])['root'] != str(root):
                raise ValueError('记忆不存在于当前工作区')
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO memories(id, body, root) VALUES (?,?,?)',
                       (value['id'], json.dumps(value, ensure_ascii=False), str(root)))
        return value

    def discover(self, root):
        existing = {m['source'] for m in self.memories(root)}
        for name in ('README.md', 'AGENTS.md', 'pyproject.toml', 'package.json'):
            path = Path(root) / name
            if path.is_file() and not path.is_symlink() and path.stat().st_size <= MAX_FILE and name not in existing:
                self.remember(root, name, path.read_text(errors='replace')[:3000])
        return self.memories(root)

    def memory_context(self, root, query):
        words = set(query.lower().split())
        memories = [m for m in self.memories(root) if not m['stale']]
        memories.sort(key=lambda m: sum(w in m['content'].lower() for w in words), reverse=True)
        return '\n'.join(f"Source: {m['source']}\n{m['content']}" for m in memories[:4])[:6000]
