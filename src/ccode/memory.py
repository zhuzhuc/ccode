from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ccode.configuration import connect_sqlite

_RUN_NOTIFIERS: dict[str, asyncio.Event] = {}


def notify_run_event(path: str | Path) -> None:
    ev = _RUN_NOTIFIERS.get(str(Path(path).resolve()))
    if ev is not None:
        ev.set()


def get_run_notifier(path: str | Path) -> asyncio.Event:
    key = str(Path(path).resolve())
    ev = _RUN_NOTIFIERS.get(key)
    if ev is None:
        ev = asyncio.Event()
        _RUN_NOTIFIERS[key] = ev
    return ev


def clear_run_notifier(path: str | Path) -> None:
    ev = _RUN_NOTIFIERS.pop(str(Path(path).resolve()), None)
    if ev is not None:
        ev.set()


@dataclass
class Event:
    id: int
    step: int
    kind: str
    payload: dict[str, Any]
    created_at: str


class Memory:
    def __init__(self, path: str, *, create_schema: bool = True) -> None:
        self.path = Path(path)
        self.connection = connect_sqlite(self.path)
        if create_schema:
            self.connection.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  step INTEGER NOT NULL,
                  kind TEXT NOT NULL,
                  payload TEXT NOT NULL,
                  created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            self.connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind)"
            )
            self.connection.commit()

    def add(self, step: int, kind: str, payload: dict[str, Any]) -> None:
        self.connection.execute(
            "INSERT INTO events (step, kind, payload) VALUES (?, ?, ?)",
            (step, kind, json.dumps(payload, sort_keys=True)),
        )
        self.connection.commit()
        notify_run_event(self.path)

    def events_since(self, since_id: int = 0, limit: int = 1000) -> list[Event]:
        """Return events with id > since_id, oldest first."""
        rows = self.connection.execute(
            "SELECT id, step, kind, payload, created_at FROM events "
            "WHERE id > ? ORDER BY id ASC LIMIT ?",
            (since_id, limit),
        ).fetchall()
        return [
            Event(
                id=row[0],
                step=row[1],
                kind=row[2],
                payload=json.loads(row[3]),
                created_at=row[4],
            )
            for row in rows
        ]

    def events_by_kinds(self, kinds: tuple[str, ...]) -> list[Event]:
        """Fetch all events matching specific kinds via idx_events_kind without truncation."""
        if not kinds:
            return []
        placeholders = ",".join("?" for _ in kinds)
        rows = self.connection.execute(
            f"SELECT id, step, kind, payload, created_at FROM events "
            f"WHERE kind IN ({placeholders}) ORDER BY id ASC",
            kinds,
        ).fetchall()
        return [
            Event(
                id=row[0],
                step=row[1],
                kind=row[2],
                payload=json.loads(row[3]),
                created_at=row[4],
            )
            for row in rows
        ]

    def recent(self, limit: int = 12) -> list[Event]:
        return self.events(limit=limit)

    def events(self, limit: int = 100) -> list[Event]:
        rows = self.connection.execute(
            "SELECT id, step, kind, payload, created_at FROM events ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            Event(
                id=row[0],
                step=row[1],
                kind=row[2],
                payload=json.loads(row[3]),
                created_at=row[4],
            )
            for row in reversed(rows)
        ]

    def close(self) -> None:
        self.connection.close()
