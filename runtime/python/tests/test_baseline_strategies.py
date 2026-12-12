"""B44/B45：纯趋势、纯 SMC 对照策略的可执行性与信号字段。"""

from __future__ import annotations

from pathlib import Path

from tradepulse_runtime.analysis import core_prelude

PLATFORM_DIR = (
    Path(__file__).resolve().parents[3]
    / "tradepulse-bootstrap"
    / "src"
    / "main"
    / "resources"
    / "platform-scripts"
)


def _script(name: str) -> str:
    return (PLATFORM_DIR / name).read_text(encoding="utf-8")


def _bars(closes: list[float]) -> list[dict[str, str]]:
    bars = []
    previous = closes[0]
    for index, close in enumerate(closes):
        high = max(previous, close) + 0.5
        low = min(previous, close) - 0.5
        bars.append(
            {
                "open_time": "2026-01-%02dT%02d:00:00Z"
                % (1 + index // 24, index % 24),
                "open": "%.4f" % previous,
                "high": "%.4f" % high,
                "low": "%.4f" % low,
                "close": "%.4f" % close,
                "volume": "1",
            }
        )
        previous = close
    return bars


def _run(source: str, bars: list[dict[str, str]], interval: str = "5m") -> list[dict]:
    namespace: dict = {}
    exec(core_prelude(), namespace)  # noqa: S102 — trusted core
    exec(source, namespace)  # noqa: S102 — strategy under test
    signals = []
    for index in range(30, len(bars)):
        window = bars[max(0, index - 240): index + 1]
        ctx = {
            "bar": bars[index],
            "bars": window,
            "interval": interval,
            "htf_interval": "15m",
            "params": {},
        }
        out = namespace["on_bar"](ctx)
        if out and out.get("side") in ("BUY", "SELL"):
            signals.append(out)
    return signals


def test_pure_trend_strategy_emits_atr_stop_signal() -> None:
    closes = [200 - index for index in range(80)] + [120 + index * 1.5 for index in range(80)]
    signals = _run(_script("pure_trend.py"), _bars(closes))
    assert signals
    signal = signals[-1]
    assert signal["strategy_role"] == "TREND"
    assert signal["stop_source"] == "ATR"
    assert signal["side"] in ("BUY", "SELL")
    stop = float(signal["stop"])
    target = float(signal["target"])
    entry = float(signal["trigger"]["level"])
    if signal["side"] == "BUY":
        assert stop < entry < target
    else:
        assert target < entry < stop


def _zone_prices() -> list[float]:
    closes = (
        [200 - i for i in range(12)]
        + [188 + i * 2 for i in range(10)]
        + [206 - i * 3 for i in range(10)]
        + [178 + i * 3 for i in range(16)]
        + [225 - i * 2 for i in range(12)]
        + [201, 214, 226]
    )
    return [float(value) for value in closes]


def test_pure_smc_strategy_emits_zone_stop_signal() -> None:
    signals = _run(_script("pure_smc.py"), _bars(_zone_prices()), interval="1h")
    assert signals
    signal = signals[-1]
    assert signal["strategy_role"] == "STRUCTURE"
    assert signal["stop_source"] == "ZONE"
    assert float(signal["zone_top"]) > float(signal["zone_bottom"]) > 0
    stop = float(signal["stop"])
    target = float(signal["target"])
    if signal["side"] == "BUY":
        assert stop < target
    else:
        assert stop > target
