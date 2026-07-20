from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class Event:
    id: int
    step: int
    kind: str
    payload: dict[str, Any]
    created_at: str


class Memory:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.connection = sqlite3.connect(self.path)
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
        self.connection.commit()

    def add(self, step: int, kind: str, payload: dict[str, Any]) -> None:
        self.connection.execute(
            "INSERT INTO events (step, kind, payload) VALUES (?, ?, ?)",
            (step, kind, json.dumps(payload, sort_keys=True)),
        )
        self.connection.commit()

    def recent(self, limit: int = 12) -> list[Event]:
        return self.events(limit=limit)

    def events(self, limit: int = 100) -> list[Event]:
        rows = self.connection.execute(
            "SELECT id, step, kind, payload, created_at FROM events ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        events = [
            Event(
                id=row[0],
                step=row[1],
                kind=row[2],
                payload=json.loads(row[3]),
                created_at=row[4],
            )
            for row in reversed(rows)
        ]
        return events

    def close(self) -> None:
        self.connection.close()
