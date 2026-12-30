"""Incremental local SQLite usage ledger for today/month/hourly token & cache stats."""
from __future__ import annotations

import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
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
                        "conversation_id TEXT NOT NULL, "
                        "estimated INTEGER NOT NULL DEFAULT 0)"
                    )
                    cols = {row[1] for row in db.execute("PRAGMA table_info(usage_events)").fetchall()}
                    if "estimated" not in cols:
                        db.execute("ALTER TABLE usage_events ADD COLUMN estimated INTEGER NOT NULL DEFAULT 0")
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
        estimated: bool = False,
    ) -> None:
        now = float(ts if ts is not None else time.time())
        with self._connect() as db:
            db.execute(
                "INSERT INTO usage_events(ts, provider, model, prompt_tokens, completion_tokens, cached_tokens, duration_ms, conversation_id, estimated) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    now,
                    str(provider or "ollama"),
                    str(model or "unknown"),
                    max(0, int(prompt_tokens)),
                    max(0, int(completion_tokens)),
                    max(0, int(cached_tokens)),
                    max(0, int(duration_ms)),
                    str(conversation_id or ""),
                    1 if estimated else 0,
                ),
            )

    def summary(self, now: float | None = None) -> dict:
        ts_now = float(now if now is not None else time.time())
        dt = datetime.fromtimestamp(ts_now)
        day_start = datetime(dt.year, dt.month, dt.day).timestamp()
        month_start = datetime(dt.year, dt.month, 1).timestamp()
        window_start = ts_now - 5 * 3600  # 5-hour sliding quota window

        with self._connect() as db:
            def _agg(since: float, until: float | None = None) -> dict:
                if until is None:
                    row = db.execute(
                        "SELECT COUNT(*), COALESCE(SUM(prompt_tokens),0), COALESCE(SUM(completion_tokens),0), "
                        "COALESCE(SUM(cached_tokens),0), COALESCE(SUM(duration_ms),0), "
                        "COALESCE(SUM(CASE WHEN estimated != 0 THEN 1 ELSE 0 END), 0) "
                        "FROM usage_events WHERE ts >= ?",
                        (since,),
                    ).fetchone()
                else:
                    row = db.execute(
                        "SELECT COUNT(*), COALESCE(SUM(prompt_tokens),0), COALESCE(SUM(completion_tokens),0), "
                        "COALESCE(SUM(cached_tokens),0), COALESCE(SUM(duration_ms),0), "
                        "COALESCE(SUM(CASE WHEN estimated != 0 THEN 1 ELSE 0 END), 0) "
                        "FROM usage_events WHERE ts >= ? AND ts < ?",
                        (since, until),
                    ).fetchone()
                turns, inp, out, cache, dur, est_turns = (int(x or 0) for x in row)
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
                    "estimated_turns": est_turns,
                    "provider_reported_turns": max(0, turns - est_turns),
                    "has_estimated": est_turns > 0,
                }

            yesterday_start = day_start - 86400
            last_30d_start = ts_now - 30 * 86400
            today = _agg(day_start)
            yesterday = _agg(yesterday_start, day_start)
            last_30d = _agg(last_30d_start)
            month = _agg(month_start)
            lifetime = _agg(0.0)
            window_5h = _agg(window_start)

            longest_row = db.execute("SELECT COALESCE(MAX(duration_ms), 0) FROM usage_events").fetchone()
            longest_task_ms = int((longest_row[0] if longest_row else 0) or 0)

            # Daily aggregates across all history for peak daily, streaks, and 365-day heatmap
            day_totals: dict[date, int] = {}
            day_turns: dict[date, int] = {}
            for (ev_ts, ev_in, ev_out) in db.execute(
                "SELECT ts, prompt_tokens, completion_tokens FROM usage_events"
            ):
                d = datetime.fromtimestamp(float(ev_ts)).date()
                tok = int(ev_in or 0) + int(ev_out or 0)
                day_totals[d] = day_totals.get(d, 0) + tok
                day_turns[d] = day_turns.get(d, 0) + 1

            peak_daily_tokens = max(day_totals.values(), default=0)
            active_days = sorted(d for d, cnt in day_turns.items() if cnt > 0)
            longest_streak = 0
            run_streak = 0
            prev_day: date | None = None
            for d in active_days:
                if prev_day is not None and (d - prev_day).days == 1:
                    run_streak += 1
                else:
                    run_streak = 1
                if run_streak > longest_streak:
                    longest_streak = run_streak
                prev_day = d

            today_date = dt.date()
            current_streak = 0
            cursor_date = today_date if day_turns.get(today_date, 0) > 0 else (today_date - timedelta(days=1))
            while day_turns.get(cursor_date, 0) > 0:
                current_streak += 1
                cursor_date -= timedelta(days=1)

            start_365 = today_date - timedelta(days=364)
            daily = []
            for i in range(365):
                d = start_365 + timedelta(days=i)
                daily.append({
                    "date": d.isoformat(),
                    "tokens": int(day_totals.get(d, 0)),
                    "turns": int(day_turns.get(d, 0)),
                })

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
            "yesterday": yesterday,
            "last_30d": last_30d,
            "month": month,
            "lifetime": lifetime,
            "window_5h": window_5h,
            "peak_daily_tokens": peak_daily_tokens,
            "longest_task_ms": longest_task_ms,
            "current_streak": current_streak,
            "longest_streak": longest_streak,
            "daily": daily,
            "hourly": hourly,
            "models": models,
            "providers": providers,
            "estimated_turns": lifetime["estimated_turns"],
            "provider_reported_turns": lifetime["provider_reported_turns"],
            "has_estimated": lifetime["has_estimated"],
            "updated_at": ts_now,
        }
