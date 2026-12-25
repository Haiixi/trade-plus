"""B42：三组对照 harness 的确定性与指标结构。"""

from __future__ import annotations

import math
from pathlib import Path

from tradepulse_runtime.backtest.compare import compare

PLATFORM_DIR = (
    Path(__file__).resolve().parents[3]
    / "tradepulse-bootstrap"
    / "src"
    / "main"
    / "resources"
    / "platform-scripts"
)


def _source(name: str) -> str:
    return (PLATFORM_DIR / name).read_text(encoding="utf-8")


def _bars(count: int = 320) -> list[dict[str, str]]:
    bars = []
    previous = 100.0
    for index in range(count):
        close = 100.0 + 5.0 * math.sin(index / 9.0) + index * 0.06
        high = max(previous, close) + 0.5
        low = min(previous, close) - 0.5
        bars.append(
            {
                "open_time": "2026-01-%02dT%02d:00:00Z"
                % (1 + index // 24, index % 24),
                "open": "%.6f" % previous,
                "high": "%.6f" % high,
                "low": "%.6f" % low,
                "close": "%.6f" % close,
                "volume": "10",
            }
        )
        previous = close
    return bars


def test_three_way_comparison_returns_metrics() -> None:
    report = compare(
        {
            "pure_trend": _source("pure_trend.py"),
            "pure_smc": _source("pure_smc.py"),
            "trend_smc": _source("trend_smc_combo.py"),
        },
        _bars(),
        interval="1h",
    )
    assert report["bars"] == 320
    assert report["interval"] == "1h"
    assert set(report["strategies"]) == {"pure_trend", "pure_smc", "trend_smc"}
    for name, metrics in report["strategies"].items():
        assert metrics["signalCount"] >= metrics["closedTrades"] >= 0, name
        assert 0.0 <= metrics["winRate"] <= 1.0, name
        assert 0.0 <= metrics["rejectionRate"] <= 1.0, name
        assert metrics["maxDrawdown"] >= 0.0, name
        assert metrics["equity"] > 0, name
    assert any(
        metrics["signalCount"] > 0 for metrics in report["strategies"].values()
    )


def test_comparison_is_deterministic() -> None:
    sources = {
        "pure_trend": _source("pure_trend.py"),
        "pure_smc": _source("pure_smc.py"),
    }
    first = compare(sources, _bars(), interval="1h")
    second = compare(sources, _bars(), interval="1h")
    assert first == second
