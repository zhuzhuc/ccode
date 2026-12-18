"""Persist the selected project independently from a terminal's mutable cwd."""
from __future__ import annotations

from pathlib import Path

from ccode.configuration import connect_sqlite


class ProjectStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS projects (conversation_id TEXT PRIMARY KEY, root TEXT, previous_cwd TEXT)')
            db.execute('CREATE INDEX IF NOT EXISTS idx_projects_root ON projects(root)')

    def db(self):
        return connect_sqlite(self.path, timeout=10)

    def get(self, cid):
        with self.db() as db:
            row = db.execute('SELECT root,previous_cwd FROM projects WHERE conversation_id=?', (cid,)).fetchone()
        return {'root': row[0], 'previous_cwd': row[1]} if row else None

    def select(self, cid, root, previous_cwd):
        with self.db() as db:
            old = db.execute('SELECT previous_cwd FROM projects WHERE conversation_id=?', (cid,)).fetchone()
            db.execute('INSERT OR REPLACE INTO projects VALUES (?,?,?)',
                       (cid, str(root), old[0] if old else previous_cwd))

    def users(self, root):
        with self.db() as db:
            return [row[0] for row in db.execute('SELECT conversation_id FROM projects WHERE root=?', (str(root),))]

    def clear(self, cid):
        with self.db() as db:
            db.execute('DELETE FROM projects WHERE conversation_id=?', (cid,))


def directory(path, cwd):
    root = Path(path).expanduser()
    root = (root if root.is_absolute() else Path(cwd) / root).resolve()
    if not root.is_dir():
        raise ValueError('所选项目文件夹不存在')
    return str(root)
