"""Conversation-scoped, quota-managed output archives with indexed paging."""
from __future__ import annotations

import bisect
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from contextlib import contextmanager
from pathlib import Path


def preview(text: str, limit: int = 6000) -> str:
    if len(text) <= limit:
        return text
    marker = '\n… [middle omitted; read archived output with tool_output_read] …\n'
    if limit <= len(marker):
        return text[:max(0, limit)]
    room = limit - len(marker)
    return text[:room // 2] + marker + text[-(room - room // 2):]


def setting(name, default):
    raw = os.environ.get('CCODE_LOG_' + name, os.environ.get('CYBERFOX_LOG_' + name, str(default)))
    try:
        value = int(raw)
        if value < 1:
            raise ValueError()
        return value
    except ValueError:
        raise ValueError('CCODE_LOG_' + name + ' 必须为正整数') from None


class CappedWriter:
    def __init__(self, handle, maximum):
        self.handle, self.maximum = handle, maximum
        self.written = 0
        self.limited = False

    def write(self, text):
        raw = text.encode('utf-8')
        room = max(0, self.maximum - self.written)
        if len(raw) > room:
            raw = raw[:room]
            text = raw.decode('utf-8', errors='ignore')
            self.limited = True
            written_bytes = len(text.encode('utf-8'))
        else:
            written_bytes = len(raw)
        self.handle.write(text)
        self.written += written_bytes


class OutputLogs:
    def __init__(self, root: Path, session: str):
        self.base = Path(root) / 'tool_outputs'
        self.root = self.base / hashlib.sha256(session.encode()).hexdigest()

    def create(self):
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        log_id = uuid.uuid4().hex
        path = self.root / (log_id + '.txt')
        path.touch(mode=0o600, exist_ok=False)
        path.with_suffix('.active').touch(mode=0o600)
        return log_id, path

    @contextmanager
    def writer(self, log_id, path):
        limit = min(setting('MAX_BYTES', 16 * 1024 * 1024), setting('TOTAL_BYTES', 256 * 1024 * 1024))
        writer = None
        try:
            with path.open('w', encoding='utf-8', newline='') as handle:
                writer = CappedWriter(handle, limit)
                yield writer
        finally:
            if writer and writer.limited:
                path.with_suffix('.meta.json').write_text(json.dumps({'limited': True}), encoding='utf-8')
            path.with_suffix('.active').unlink(missing_ok=True)
            self.cleanup(protected=path)

    def save(self, text: str) -> str:
        log_id, path = self.create()
        with self.writer(log_id, path) as writer:
            writer.write(text)
        return log_id

    @staticmethod
    def _remove(path):
        for suffix in ('.txt', '.index.json', '.meta.json', '.active'):
            path.with_suffix(suffix).unlink(missing_ok=True)

    def cleanup(self, *, all_logs=False, protected=None):
        cutoff = time.time() - setting('RETENTION_DAYS', 14) * 86400
        maximum = setting('TOTAL_BYTES', 256 * 1024 * 1024)
        completed, active_bytes, removed = [], 0, 0
        for path in self.base.glob('*/*.txt'):
            try:
                stat = path.stat()
                active = path.with_suffix('.active')
                if active.exists() and active.stat().st_mtime > time.time() - 86400:
                    active_bytes += stat.st_size
                    continue
                if path != protected and (all_logs or stat.st_mtime < cutoff):
                    self._remove(path)
                    removed += 1
                else:
                    completed.append((stat.st_mtime, stat.st_size, path))
            except FileNotFoundError:
                continue
        total = active_bytes + sum(size for _, size, _ in completed)
        for _, size, path in sorted(completed):
            if total <= maximum:
                break
            if path == protected:
                continue
            self._remove(path)
            total -= size
            removed += 1
        return {'removed': removed, 'bytes': total, 'max_bytes': maximum,
                'retention_days': setting('RETENTION_DAYS', 14)}

    def stats(self):
        sizes = []
        for path in self.base.glob('*/*.txt'):
            try:
                sizes.append(path.stat().st_size)
            except FileNotFoundError:
                pass  # Cleanup may run concurrently with the settings page.
        return {'files': len(sizes), 'bytes': sum(sizes),
                'max_bytes': setting('TOTAL_BYTES', 256 * 1024 * 1024),
                'per_log_bytes': setting('MAX_BYTES', 16 * 1024 * 1024),
                'retention_days': setting('RETENTION_DAYS', 14)}

    def delete_session(self):
        if self.root.is_dir():
            shutil.rmtree(self.root)

    def _index(self, path):
        stat = path.stat()
        identity = [stat.st_size, stat.st_mtime_ns]
        index_path = path.with_suffix('.index.json')
        try:
            value = json.loads(index_path.read_text())
            if value['identity'] == identity:
                return value
        except (FileNotFoundError, ValueError, KeyError):
            pass
        points, count = [[0, 0]], 0
        with path.open(encoding='utf-8', errors='replace', newline='') as handle:
            while text := handle.read(65536):
                count += len(text)
                points.append([count, handle.tell()])
        value = {'identity': identity, 'points': points, 'characters': count}
        # Active output may still change: don't persist an index until finalized.
        if not path.with_suffix('.active').exists() and (path.stat().st_size, path.stat().st_mtime_ns) == (stat.st_size, stat.st_mtime_ns):
            from ccode.configuration import write_json_atomic
            write_json_atomic(index_path, value)
        return value

    def read(self, log_id: str, offset: int = 0) -> dict:
        if not re.fullmatch(r'[0-9a-f]{32}', log_id) or offset < 0:
            return {'ok': False, 'output': 'Invalid log_id or offset.'}
        path = self.root / (log_id + '.txt')
        try:
            index = self._index(path)
            points = index['points']
            checkpoint = points[max(0, bisect.bisect_right([p[0] for p in points], offset) - 1)]
            with path.open(encoding='utf-8', errors='replace', newline='') as handle:
                handle.seek(checkpoint[1])
                handle.read(min(max(0, offset - checkpoint[0]), max(0, index['characters'] - checkpoint[0])))
                text = handle.read(4200)
                more = bool(handle.read(1))
            limited = path.with_suffix('.meta.json').exists()
        except FileNotFoundError:
            return {'ok': False, 'output': 'Output log expired, cleared, or not found in this conversation.'}
        return {'ok': True, 'output': text, 'log_id': log_id, 'offset': offset,
                'limited': limited, 'total_chars': index['characters'],
                'next_offset': offset + len(text) if more else None}
