"""Persist the selected project independently from a terminal's mutable cwd."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ccode.configuration import connect_sqlite


class ProjectStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS projects (conversation_id TEXT PRIMARY KEY, root TEXT, previous_cwd TEXT)')
            db.execute('CREATE INDEX IF NOT EXISTS idx_projects_root ON projects(root)')
            db.execute(
                '''
                CREATE TABLE IF NOT EXISTS recent_projects (
                    root TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    last_opened_at REAL NOT NULL,
                    open_tabs_json TEXT NOT NULL DEFAULT '[]',
                    expanded_dirs_json TEXT NOT NULL DEFAULT '[]'
                )
                '''
            )
            db.execute('CREATE INDEX IF NOT EXISTS idx_recent_projects_ts ON recent_projects(last_opened_at DESC)')

    def db(self):
        return connect_sqlite(self.path, timeout=10)

    def get(self, cid):
        with self.db() as db:
            row = db.execute('SELECT root,previous_cwd FROM projects WHERE conversation_id=?', (cid,)).fetchone()
        return {'root': row[0], 'previous_cwd': row[1]} if row else None

    def select(self, cid, root, previous_cwd):
        root_str = str(Path(root).resolve())
        name = Path(root_str).name or root_str
        now = time.time()
        with self.db() as db:
            old = db.execute('SELECT previous_cwd FROM projects WHERE conversation_id=?', (cid,)).fetchone()
            db.execute('INSERT OR REPLACE INTO projects VALUES (?,?,?)',
                       (cid, root_str, old[0] if old else previous_cwd))
            existing = db.execute(
                'SELECT open_tabs_json, expanded_dirs_json FROM recent_projects WHERE root=?',
                (root_str,),
            ).fetchone()
            open_tabs_json = existing[0] if existing else '[]'
            expanded_dirs_json = existing[1] if existing else '[]'
            db.execute(
                '''
                INSERT OR REPLACE INTO recent_projects
                    (root, name, last_opened_at, open_tabs_json, expanded_dirs_json)
                VALUES (?,?,?,?,?)
                ''',
                (root_str, name, now, open_tabs_json, expanded_dirs_json),
            )

    def record_recent(self, root: str | Path) -> dict[str, Any]:
        root_str = str(Path(root).expanduser().resolve())
        name = Path(root_str).name or root_str
        now = time.time()
        with self.db() as db:
            existing = db.execute(
                'SELECT open_tabs_json, expanded_dirs_json FROM recent_projects WHERE root=?',
                (root_str,),
            ).fetchone()
            open_tabs_json = existing[0] if existing else '[]'
            expanded_dirs_json = existing[1] if existing else '[]'
            db.execute(
                '''
                INSERT OR REPLACE INTO recent_projects
                    (root, name, last_opened_at, open_tabs_json, expanded_dirs_json)
                VALUES (?,?,?,?,?)
                ''',
                (root_str, name, now, open_tabs_json, expanded_dirs_json),
            )
        return self.get_recent_state(root_str) or {
            'root': root_str,
            'name': name,
            'last_opened_at': now,
            'open_tabs': [],
            'expanded_dirs': [],
        }

    def _row_to_recent(self, row: tuple[Any, ...]) -> dict[str, Any]:
        try:
            open_tabs = json.loads(row[3]) if row[3] else []
            if not isinstance(open_tabs, list):
                open_tabs = []
        except Exception:
            open_tabs = []
        try:
            expanded_dirs = json.loads(row[4]) if row[4] else []
            if not isinstance(expanded_dirs, list):
                expanded_dirs = []
        except Exception:
            expanded_dirs = []
        p = Path(row[0])
        return {
            'root': row[0],
            'name': row[1],
            'last_opened_at': float(row[2]),
            'open_tabs': [str(x) for x in open_tabs if isinstance(x, str)][:40],
            'expanded_dirs': [str(x) for x in expanded_dirs if isinstance(x, str)][:200],
            'exists': p.is_dir(),
        }

    def list_recent(self, limit: int = 20) -> list[dict[str, Any]]:
        bound = max(1, min(100, int(limit or 20)))
        with self.db() as db:
            rows = db.execute(
                '''
                SELECT root, name, last_opened_at, open_tabs_json, expanded_dirs_json
                FROM recent_projects
                ORDER BY last_opened_at DESC
                LIMIT ?
                ''',
                (bound,),
            ).fetchall()
        return [self._row_to_recent(r) for r in rows]

    def get_recent_state(self, root: str | Path) -> dict[str, Any] | None:
        root_str = str(Path(root).expanduser().resolve())
        with self.db() as db:
            row = db.execute(
                '''
                SELECT root, name, last_opened_at, open_tabs_json, expanded_dirs_json
                FROM recent_projects
                WHERE root=?
                ''',
                (root_str,),
            ).fetchone()
        return self._row_to_recent(row) if row else None

    def save_recent_state(
        self,
        root: str | Path,
        *,
        open_tabs: list[str] | None = None,
        expanded_dirs: list[str] | None = None,
    ) -> dict[str, Any]:
        root_str = str(Path(root).expanduser().resolve())
        name = Path(root_str).name or root_str
        now = time.time()
        with self.db() as db:
            existing = db.execute(
                'SELECT open_tabs_json, expanded_dirs_json, last_opened_at FROM recent_projects WHERE root=?',
                (root_str,),
            ).fetchone()
            cur_tabs = existing[0] if existing else '[]'
            cur_dirs = existing[1] if existing else '[]'
            ts = float(existing[2]) if existing else now
            if open_tabs is not None:
                clean_tabs = [str(x) for x in open_tabs if isinstance(x, str) and x.strip()][:40]
                cur_tabs = json.dumps(clean_tabs, ensure_ascii=False)
            if expanded_dirs is not None:
                clean_dirs = [str(x) for x in expanded_dirs if isinstance(x, str) and x.strip()][:200]
                cur_dirs = json.dumps(clean_dirs, ensure_ascii=False)
            db.execute(
                '''
                INSERT OR REPLACE INTO recent_projects
                    (root, name, last_opened_at, open_tabs_json, expanded_dirs_json)
                VALUES (?,?,?,?,?)
                ''',
                (root_str, name, max(ts, now), cur_tabs, cur_dirs),
            )
        return self.get_recent_state(root_str) or {
            'root': root_str,
            'name': name,
            'last_opened_at': now,
            'open_tabs': open_tabs or [],
            'expanded_dirs': expanded_dirs or [],
        }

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
