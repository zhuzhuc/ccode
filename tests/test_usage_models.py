from datetime import datetime

from ccode.usage_tracker import UsageTracker


def test_monthly_models_and_hourly_boundaries(tmp_path):
    tracker = UsageTracker(tmp_path / "usage.db")
    now = datetime(2026, 12, 12, 15, 30).timestamp()
    for provider, age in [('a', 5), ('b', 1900), ('a', 60)]:
        tracker.record(provider=provider, model="same", prompt_tokens=100,
                       completion_tokens=20, cached_tokens=40, duration_ms=age, ts=now-age)
    summary = tracker.summary(now)
    assert summary["hourly"][-2:] == [120, 240]
    assert summary["models"][0] == dict(provider="a", model="same", input_tokens=200,
                                        output_tokens=40, cached_tokens=80, avg_duration_ms=32)
    assert summary["models"][1]["provider"] == "b"


def test_quotio_dashboard_metrics_streaks_peak_and_heatmap(tmp_path):
    tracker = UsageTracker(tmp_path / "usage_dash.db")
    day0 = datetime(2026, 12, 14, 12, 0).timestamp()
    # Active today, yesterday, and 2 days ago (3-day current streak), plus an older 4-day streak
    events = [
        (0, 500, 100, 200, 4200),
        (1, 2000, 500, 1000, 12500),   # peak day = 2500
        (2, 300, 50, 0, 1800),
        # gap at day 3
        (4, 100, 20, 0, 900),
        (5, 100, 20, 0, 900),
        (6, 100, 20, 0, 900),
        (7, 100, 20, 0, 900),
    ]
    for days_ago, inp, out, cache, dur in events:
        tracker.record(provider="antigravity", model="gemini-4", prompt_tokens=inp,
                       completion_tokens=out, cached_tokens=cache, duration_ms=dur,
                       ts=day0 - days_ago * 86400)
    s = tracker.summary(day0)
    assert s["today"]["total_tokens"] == 600
    assert s["yesterday"]["total_tokens"] == 2500
    assert s["peak_daily_tokens"] == 2500
    assert s["longest_task_ms"] == 12500
    assert s["current_streak"] == 3
    assert s["longest_streak"] == 4
    assert s["lifetime"]["total_tokens"] == 600 + 2500 + 350 + 480
    assert len(s["daily"]) == 365
    assert s["daily"][-1]["date"] == "2026-12-14" and s["daily"][-1]["tokens"] == 600
    assert s["daily"][-2]["date"] == "2026-12-13" and s["daily"][-2]["tokens"] == 2500
