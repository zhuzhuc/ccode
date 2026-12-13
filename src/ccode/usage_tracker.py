"""Incremental local SQLite usage ledger for today/month/hourly token & cache stats."""
from __future__ import annotations

import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from ccode.configuration import connect_sqlite


class UsageTracker:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._ready = False

    @contextmanager
    def _connect(self):
        need_init = not self._ready or not self.path.exists()
        db = connect_sqlite(self.path, timeout=5)
        try:
            with db:
                if need_init:
                    db.execute(
                        "CREATE TABLE IF NOT EXISTS usage_events ("
                        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                        "ts REAL NOT NULL, "
                        "provider TEXT NOT NULL, "
                        "model TEXT NOT NULL, "
                        "prompt_tokens INTEGER NOT NULL, "
                        "completion_tokens INTEGER NOT NULL, "
                        "cached_tokens INTEGER NOT NULL, "
                        "duration_ms INTEGER NOT NULL, "
                        "conversation_id TEXT NOT NULL)"
                    )
                    db.execute("CREATE INDEX IF NOT EXISTS idx_usage_ts ON usage_events(ts)")
                    self._ready = True
                yield db
        finally:
            db.close()

    def record(
        self,
        *,
        provider: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        cached_tokens: int = 0,
        duration_ms: int = 0,
        conversation_id: str = "",
        ts: float | None = None,
    ) -> None:
        now = float(ts if ts is not None else time.time())
        with self._connect() as db:
            db.execute(
                "INSERT INTO usage_events(ts, provider, model, prompt_tokens, completion_tokens, cached_tokens, duration_ms, conversation_id) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    now,
                    str(provider or "ollama"),
                    str(model or "unknown"),
                    max(0, int(prompt_tokens)),
                    max(0, int(completion_tokens)),
                    max(0, int(cached_tokens)),
                    max(0, int(duration_ms)),
                    str(conversation_id or ""),
                ),
            )

    def summary(self, now: float | None = None) -> dict:
        ts_now = float(now if now is not None else time.time())
        dt = datetime.fromtimestamp(ts_now)
        day_start = datetime(dt.year, dt.month, dt.day).timestamp()
        month_start = datetime(dt.year, dt.month, 1).timestamp()
        window_start = ts_now - 5 * 3600  # 5-hour sliding quota window

        with self._connect() as db:
            def _agg(since: float) -> dict:
                row = db.execute(
                    "SELECT COUNT(*), COALESCE(SUM(prompt_tokens),0), COALESCE(SUM(completion_tokens),0), "
                    "COALESCE(SUM(cached_tokens),0), COALESCE(SUM(duration_ms),0) "
                    "FROM usage_events WHERE ts >= ?",
                    (since,),
                ).fetchone()
                turns, inp, out, cache, dur = (int(x or 0) for x in row)
                total = inp + out
                hit = min(99, round((cache / inp) * 100)) if inp > 0 else 0
                return {
                    "turns": turns,
                    "input_tokens": inp,
                    "output_tokens": out,
                    "cached_tokens": cache,
                    "total_tokens": total,
                    "cache_hit_rate": hit,
                    "duration_ms": dur,
                }

            today = _agg(day_start)
            month = _agg(month_start)
            window_5h = _agg(window_start)

            # 12-hour hourly buckets for sparkline
            hourly = [0] * 12
            hour_base = int(ts_now // 3600) * 3600 - 11 * 3600
            for (ev_ts, ev_in, ev_out) in db.execute(
                "SELECT ts, prompt_tokens, completion_tokens FROM usage_events WHERE ts BETWEEN ? AND ?",
                (hour_base, ts_now),
            ):
                bucket = int((ev_ts - hour_base) // 3600)
                if 0 <= bucket < 12:
                    hourly[bucket] += int(ev_in or 0) + int(ev_out or 0)

            models = [
                dict(provider=provider, model=model, input_tokens=inp, output_tokens=out,
                     cached_tokens=cached, avg_duration_ms=round(duration or 0))
                for provider, model, inp, out, cached, duration in db.execute(
                    "SELECT provider, model, SUM(prompt_tokens), SUM(completion_tokens), "
                    "SUM(cached_tokens), AVG(NULLIF(duration_ms, 0)) FROM usage_events "
                    "WHERE ts BETWEEN ? AND ? GROUP BY provider, model ORDER BY MAX(ts) DESC",
                    (month_start, ts_now),
                )
            ]
            providers = []
            for (prov, turns, total, cache, inp) in db.execute(
                "SELECT provider, COUNT(*), COALESCE(SUM(prompt_tokens+completion_tokens),0), "
                "COALESCE(SUM(cached_tokens),0), COALESCE(SUM(prompt_tokens),0) "
                "FROM usage_events WHERE ts >= ? GROUP BY provider ORDER BY 3 DESC LIMIT 6",
                (month_start,),
            ):
                providers.append({
                    "provider": prov,
                    "turns": int(turns),
                    "total_tokens": int(total),
                    "cache_hit_rate": min(99, round((int(cache) / int(inp)) * 100)) if int(inp) > 0 else 0,
                })

        return {
            "today": today,
            "month": month,
            "window_5h": window_5h,
            "hourly": hourly,
            "models": models,
            "providers": providers,
            "updated_at": ts_now,
        }
