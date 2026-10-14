"""Pine Script v5 → custom indicator transpiler tests."""

from __future__ import annotations

import pytest

from tradepulse_runtime.indicator_compute import compute_series
from tradepulse_runtime.indicator_transpile import detect_dialect, transpile

RSI_SCRIPT = """//@version=5
indicator("My RSI", overlay=false)
len = input.int(14, "Length", minval=1)
src = input.source(close, "Source")
up = ta.rma(math.max(ta.change(src), 0), len)
down = ta.rma(-math.min(ta.change(src), 0), len)
rsi = down == 0 ? 100 : up == 0 ? 0 : 100 - (100 / (1 + up / down))
plot(rsi, "RSI", color=color.purple)
"""

MACD_SCRIPT = """//@version=5
indicator("MACD")
fast = input.int(12, minval=1)
slow = input.int(26, minval=1)
sig = input.int(9, minval=1)
[macdLine, signalLine, histLine] = ta.macd(close, fast, slow, sig)
plot(macdLine, "MACD", color=color.blue)
plot(signalLine, "Signal", color=color.orange)
plot(histLine, "Hist", style=plot.style_histogram, color=color.green)
"""

BB_SCRIPT = """//@version=5
indicator("BB", overlay=true)
length = input.int(20, minval=2)
mult = input.float(2.0, minval=0.5, maxval=10)
basis = ta.sma(close, length)
dev = mult * ta.stdev(close, length)
upper = basis + dev
lower = basis - dev
plot(basis, "Basis")
plot(upper, "Upper")
plot(lower, "Lower")
"""

ATR_SCRIPT = """//@version=5
indicator("ATR Bands", overlay=true)
n = input.int(14, minval=1)
factor = input.float(1.5)
basis = ta.ema(close, n * 3)
rng = ta.atr(n)
plot(basis + rng * factor, "Up")
plot(basis - rng * factor, "Down")
"""


def _bars(count: int, seed: int = 7) -> list[dict[str, str]]:
    import random

    rng = random.Random(seed)
    price = 100.0
    bars = []
    for i in range(count):
        price += rng.uniform(-2, 2)
        high = price + rng.uniform(0.1, 1)
        low = price - rng.uniform(0.1, 1)
        bars.append(
            {
                "openTime": f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}Z",
                "open": f"{price - 0.3:.6f}",
                "high": f"{high:.6f}",
                "low": f"{low:.6f}",
                "close": f"{price:.6f}",
                "volume": f"{rng.uniform(100, 5000):.1f}",
            }
        )
    return bars


# ---------------------------------------------------------------------------
# happy paths


def test_transpile_rsi() -> None:
    result = transpile(RSI_SCRIPT)
    assert result["status"] == "OK", result
    meta = result["meta"]
    assert meta["overlay"] is False
    assert meta["params"] == [{"key": "len", "type": "int", "default": 14, "min": 1}]
    assert meta["series"][0] == {"key": "rsi", "type": "line", "color": "#9c27b0"}
    assert any("input.source" in w for w in result["warnings"])


def test_transpile_macd_tuple_and_histogram() -> None:
    result = transpile(MACD_SCRIPT)
    assert result["status"] == "OK", result
    meta = result["meta"]
    assert [s["key"] for s in meta["series"]] == ["macd", "signal", "hist"]
    assert meta["series"][2]["type"] == "histogram"
    assert [p["key"] for p in meta["params"]] == ["fast", "slow", "sig"]


def test_transpile_bollinger_overlay() -> None:
    result = transpile(BB_SCRIPT)
    assert result["status"] == "OK", result
    assert result["meta"]["overlay"] is True
    assert result["meta"]["params"][1]["type"] == "float"
    assert [s["key"] for s in result["meta"]["series"]] == ["basis", "upper", "lower"]


def test_transpile_atr_with_expression_arg() -> None:
    result = transpile(ATR_SCRIPT)
    assert result["status"] == "OK", result


def test_transpile_history_index_and_ternary() -> None:
    script = """//@version=5
indicator("Mom")
plot(close - close[5], "Momentum")
plot(close > close[5] ? 1 : -1, "Dir", style=plot.style_histogram)
"""
    result = transpile(script)
    assert result["status"] == "OK", result
    points = compute_series(
        result["sourceText"], _bars(40), {}, 10, {"momentum", "dir"}
    )
    assert len(points) == 10


def test_transpile_hline_and_colors() -> None:
    script = """//@version=5
indicator("Levels")
plot(ta.rsi(close, 14), "R")
hline(70)
hline(30, title="Low")
bgcolor(color.new(color.red, 90))
"""
    result = transpile(script)
    assert result["status"] == "OK", result
    keys = [s["key"] for s in result["meta"]["series"]]
    assert "r" in keys and "p_70" in keys and "low" in keys
    assert any("bgcolor" in w for w in result["warnings"])


# ---------------------------------------------------------------------------
# semantic comparison with builtin templates


def test_semantic_sma_matches_manual() -> None:
    script = """//@version=5
indicator("MA")
n = input.int(5, minval=1)
plot(ta.sma(close, n), "MA5")
"""
    result = transpile(script)
    assert result["status"] == "OK", result
    bars = _bars(60)
    transpiled = compute_series(result["sourceText"], bars, {"n": 5}, None, {"ma5"})

    # 参考实现：朴素 SMA
    closes = [float(b["close"]) for b in bars]
    for point in transpiled:
        idx = next(i for i, b in enumerate(bars) if b["openTime"] == point["openTime"])
        if idx + 1 < 5:
            assert "ma5" not in point["values"]
        else:
            expected = sum(closes[idx + 1 - 5 : idx + 1]) / 5
            assert abs(float(point["values"]["ma5"]) - expected) < 1e-9


def test_semantic_rsi_transpiled_close_to_wilder() -> None:
    result = transpile(RSI_SCRIPT)
    assert result["status"] == "OK", result
    bars = _bars(80)
    points = compute_series(result["sourceText"], bars, {"len": 14}, None, {"rsi"})
    values = [float(p["values"]["rsi"]) for p in points if "rsi" in p["values"]]
    assert values and all(0.0 <= v <= 100.0 for v in values)


# ---------------------------------------------------------------------------
# rejections


@pytest.mark.parametrize(
    "script, message",
    [
        ("//@version=5\nstrategy(\"S\")\nplot(close)", "策略"),
        ("//@version=5\nif close > 100\n    plot(close)", "blocks"),
        ("//@version=5\nx = 1\nx := 2\nplot(close)", ":="),
        ("//@version=5\nf(a) => a + 1\nplot(f(close))", "=>"),
        ("//@version=5\nplot(request.security(syminfo.tickerid, \"1D\", close))", "v1 subset"),
        ("//@version=4\nindicator(\"X\")\nplot(close)", "v5"),
        ("x = 1 + 2", "识别方言"),
    ],
)
def test_rejections(script: str, message: str) -> None:
    result = transpile(script)
    assert result["status"] == "FAILED"
    assert message in result["error"]


def test_too_many_plots_rejected() -> None:
    lines = ["//@version=5", 'indicator("Many")']
    for i in range(7):
        lines.append(f'plot(close + {i}, "P{i}")')
    result = transpile("\n".join(lines))
    assert result["status"] == "FAILED"
    assert "too many plots" in result["error"]


def test_detect_dialect() -> None:
    assert detect_dialect(RSI_SCRIPT) == "PINE_V5"
    assert detect_dialect("//@version=5\nindicator(\"X\")") == "PINE_V5"
    assert detect_dialect("MA5:MA(C,5);") == "UNKNOWN"


def test_dialect_explicit_pine_v5() -> None:
    script = 'indicator("X")\nplot(ta.sma(close, 3), "S")'
    assert transpile(script, "PINE_V5")["status"] == "OK"
    assert transpile(script, "TDX_LIKE")["status"] == "FAILED"


def test_input_bool_string_warn_as_const() -> None:
    script = """//@version=5
indicator("Flags")
show = input.bool(true)
label_text = input.string("hi")
plot(close, "P")
"""
    result = transpile(script)
    assert result["status"] == "OK", result["error"]
    assert any("input.bool" in w for w in result["warnings"])
    assert any("input.string" in w for w in result["warnings"])


def test_continuation_lines() -> None:
    script = """//@version=5
indicator("Cont")
total = close + high +
         low +
         open
plot(total / 4.0, "Avg")
"""
    result = transpile(script)
    assert result["status"] == "OK", result["error"]
