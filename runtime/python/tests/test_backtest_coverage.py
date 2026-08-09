from datetime import datetime, timezone

from tradepulse_runtime.backtest.coverage import find_gaps


def test_no_gaps_hourly():
    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    times = [base.replace(hour=h) for h in range(5)]
    assert find_gaps(times, "1h") == []


def test_detects_hour_gap():
    t0 = datetime(2025, 1, 1, 0, tzinfo=timezone.utc)
    t1 = datetime(2025, 1, 1, 1, tzinfo=timezone.utc)
    t3 = datetime(2025, 1, 1, 3, tzinfo=timezone.utc)
    gaps = find_gaps([t0, t1, t3], "1h")
    assert len(gaps) == 1
    assert "2025-01-01T02:00:00Z" in gaps[0]


def test_empty_window():
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    end = datetime(2025, 1, 2, tzinfo=timezone.utc)
    gaps = find_gaps([], "1d", start=start, end=end)
    assert len(gaps) == 1
