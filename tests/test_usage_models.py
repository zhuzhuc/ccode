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
