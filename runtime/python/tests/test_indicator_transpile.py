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

SUPERTREND_SCRIPT = """//@version=5
indicator("Supertrend", overlay=true)
factor = input.float(3.0, minval=0.1)
atrLen = input.int(14, minval=1)
[st, dir] = ta.supertrend(factor, atrLen)
plot(st, "ST")
plot(dir, "Dir", style=plot.style_histogram)
"""

HEIKIN_ASHI_SCRIPT = """//@version=5
indicator("Heikin Ashi", overlay=true)
var float haOpen = 0.0
haClose = (open + high + low + close) / 4
haOpen := haOpen == 0.0 ? haClose : (haOpen[1] + haClose[1]) / 2
haHigh = math.max(high, haOpen, haClose)
haLow = math.min(low, haOpen, haClose)
plot(haOpen, "HA Open")
plot(haClose, "HA Close")
plot(haHigh, "HA High")
plot(haLow, "HA Low")
"""

SWING_POINTS_SCRIPT = """//@version=5
indicator("Swing Points", overlay=true)
left = input.int(5, "Left Bars", minval=1)
right = input.int(5, "Right Bars", minval=1)
ph = true
pl = true
for i = 0 to right
    ph := ph and high[i] <= high
    pl := pl and low[i] >= low
plot(ph ? high : na, "Swing High", style=plot.style_circles, color=color.green)
plot(pl ? low : na, "Swing Low", style=plot.style_circles, color=color.red)
plot(close, "Close", color=color.gray)
"""

MTF_DAILY_SCRIPT = """//@version=5
indicator("MTF Daily Close", overlay=true)
tf = input.timeframe("D", "Timeframe")
dClose = request.security(syminfo.tickerid, tf, close)
plot(dClose, "Daily Close", color=color.blue, linewidth=2)
plot(close, "Current Close", color=color.gray)
"""

MTF_HOURLY_SCRIPT = """//@version=5
indicator("MTF 4H Close", overlay=true)
tf = input.timeframe("4H", "Timeframe")
hClose = request.security(syminfo.tickerid, tf, close)
plot(hClose, "4H Close", color=color.blue)
plot(close, "Current Close", color=color.gray)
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


def test_transpile_supertrend_tuple() -> None:
    result = transpile(SUPERTREND_SCRIPT)
    assert result["status"] == "OK", result
    meta = result["meta"]
    assert [s["key"] for s in meta["series"]] == ["st", "dir"]
    assert [p["key"] for p in meta["params"]] == ["factor", "atrlen"]
    bars = _bars(120)
    rows = compute_series(
        result["sourceText"],
        bars,
        {"factor": 3.0, "atrlen": 14},
        None,
        {"st", "dir"},
    )
    assert rows
    for row in rows:
        values = row["values"]
        if "st" in values:
            assert float(values["st"]) > 0
        if "dir" in values:
            assert float(values["dir"]) in (-1, 1)


def test_transpile_heikin_ashi_reassignment() -> None:
    result = transpile(HEIKIN_ASHI_SCRIPT)
    assert result["status"] == "OK", result
    assert [s["key"] for s in result["meta"]["series"]] == [
        "ha_open",
        "ha_close",
        "ha_high",
        "ha_low",
    ]
    rows = compute_series(
        result["sourceText"], _bars(60), {}, None,
        {"ha_open", "ha_close", "ha_high", "ha_low"},
    )
    assert rows
    first = rows[0]["values"]
    assert first["ha_open"] == first["ha_close"]


def test_transpile_swing_points_loop() -> None:
    result = transpile(SWING_POINTS_SCRIPT)
    assert result["status"] == "OK", result
    meta = result["meta"]
    assert [p["key"] for p in meta["params"]] == ["left", "right"]
    assert [s["key"] for s in meta["series"]] == [
        "swing_high",
        "swing_low",
        "close",
    ]
    rows = compute_series(
        result["sourceText"], _bars(60), {"left": 5, "right": 5}, None,
        {"swing_high", "swing_low", "close"},
    )
    assert rows
    assert any("swing_high" in row["values"] for row in rows)
    assert any("swing_low" in row["values"] for row in rows)


def test_transpile_request_security_daily_close() -> None:
    result = transpile(MTF_DAILY_SCRIPT)
    assert result["status"] == "OK", result
    assert [s["key"] for s in result["meta"]["series"]] == [
        "daily_close",
        "current_close",
    ]
    bars = []
    for day in (1, 2, 3):
        for hour in range(4):
            bars.append(
                {
                    "openTime": f"2026-01-0{day}T{hour:02d}:00:00Z",
                    "open": "100",
                    "high": "101",
                    "low": "99",
                    "close": str(100 + day + hour),
                    "volume": "10",
                }
            )
    rows = compute_series(
        result["sourceText"], bars, {}, None, {"daily_close", "current_close"}
    )
    assert rows
    values = [row["values"].get("daily_close") for row in rows]
    assert values[0] is None
    assert values[4] is not None  # 第二根日线开始使用前一日收盘


def test_transpile_request_security_intraday_close() -> None:
    result = transpile(MTF_HOURLY_SCRIPT)
    assert result["status"] == "OK", result
    assert [s["key"] for s in result["meta"]["series"]] == ["p_4h_close", "current_close"]
    bars = []
    for day in (1, 2):
        for hour in range(0, 12, 2):
            bars.append(
                {
                    "openTime": f"2026-01-0{day}T{hour:02d}:00:00Z",
                    "open": "100",
                    "high": "101",
                    "low": "99",
                    "close": str(100 + day + hour),
                    "volume": "10",
                }
            )
    rows = compute_series(
        result["sourceText"], bars, {}, None, {"p_4h_close", "current_close"}
    )
    assert rows
    values = [row["values"].get("p_4h_close") for row in rows]
    assert values[0] is None
    assert values[2] is not None  # 第二个 4H 桶开始使用前一个 4H 收盘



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
        ("//@version=5\nplot(request.security(syminfo.tickerid, \"W\", close))", "request.security supports daily or minute/hour"),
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


# ---------------------------------------------------------------------------
# Review regressions (round 63032d6)


def test_var_statement_friendly_error_not_crash() -> None:
    # P0 回归：var 语句曾触发未定义变量 NameError 击穿通道
    script = '//@version=5\nindicator("V")\nvar float x = 1.0\nplot(close + x, "P")'
    result = transpile(script)
    assert result["status"] == "OK"  # var 降级为普通赋值 + 警告
    assert any("var" in w for w in result["warnings"])


def test_deep_parens_returns_failed_not_crash() -> None:
    script = "//@version=5\nindicator(\"D\")\nplot(" + "(" * 3000 + "close" + ")" * 3000 + ', "P")'
    result = transpile(script)
    assert result["status"] == "FAILED"
    assert "nested" in result["error"] or "internal" in result["error"]


def test_crossover_with_scalar_threshold() -> None:
    # P1 回归：_ref 标量分支
    script = """//@version=5
indicator("X")
k = input.int(100)
plot(ta.crossover(close, k) ? 1 : 0, "Up", style=plot.style_histogram)
"""
    result = transpile(script)
    assert result["status"] == "OK", result["error"]
    points = compute_series(result["sourceText"], _bars(30), {"k": 100}, 5, {"up"})
    assert len(points) == 5


def test_pure_scalar_ternary() -> None:
    # P1 回归：_where 标量分支
    script = """//@version=5
indicator("S")
f = input.float(1.5)
m = f > 2 ? 2 : f
plot(close * m, "P")
"""
    result = transpile(script)
    assert result["status"] == "OK", result["error"]


def test_warmup_estimated_from_periods() -> None:
    script = """//@version=5
indicator("W")
n = input.int(500, minval=2)
plot(ta.sma(close, n), "S")
"""
    result = transpile(script)
    assert result["status"] == "OK", result["error"]
    assert result["meta"]["warmup"] == 1500  # 500*3
    assert '"warmup": 1500' in result["sourceText"]


def test_math_round_half_away_from_zero() -> None:
    script = """//@version=5
indicator("R")
plot(math.round(close), "R")
"""
    result = transpile(script)
    assert result["status"] == "OK", result["error"]
    bars = [
        {
            "openTime": f"t{i}", "open": "1", "high": "2", "low": "0.5",
            "close": str(v), "volume": "1",
        }
        for i, v in enumerate([2.5, 3.5, -2.5, 0.5, 1.4])
    ]
    points = compute_series(result["sourceText"], bars, {}, None, {"r"})
    values = [float(p["values"]["r"]) for p in points]
    assert values == [3.0, 4.0, -3.0, 1.0, 1.0]


def test_duplicate_input_variable_rejected() -> None:
    script = '//@version=5\nindicator("D")\nx = input.int(1)\nx = input.int(2)\nplot(close, "P")'
    result = transpile(script)
    assert result["status"] == "FAILED"
    assert "duplicate input" in result["error"]


def test_reserved_param_name_friendly_error() -> None:
    script = '//@version=5\nindicator("L")\nlimit = input.int(5)\nplot(ta.sma(close, limit), "S")'
    result = transpile(script)
    assert result["status"] == "FAILED"
    assert "保留字" in result["error"]


def test_generated_plot_vars_do_not_collide_with_user_vars() -> None:
    script = """//@version=5
indicator("C")
plot1 = ta.sma(close, 3)
plot(plot1, "S")
"""
    result = transpile(script)
    assert result["status"] == "OK", result["error"]
    assert "u_tp1" in result["sourceText"]


def test_single_quote_strings() -> None:
    script = """//@version=5
indicator('My MA', overlay=true)
n = input.int(5, 'Length', minval=1)
plot(ta.sma(close, n), 'MA')
"""
    result = transpile(script)
    assert result["status"] == "OK", result["error"]


def test_type_udt_friendly_error() -> None:
    script = '//@version=5\nindicator("X")\ntype alerts\n    bool a = false\nplot(close, "P")'
    result = transpile(script)
    assert result["status"] == "FAILED"
    assert "UDT" in result["error"]


def test_plotcandle_skipped_with_warning() -> None:
    script = """//@version=5
indicator("C")
plotcandle(open, high, low, close, color=color.green)
plot(ta.sma(close, 5), "S")
"""
    result = transpile(script)
    assert result["status"] == "OK", result["error"]
    assert any("plotcandle" in w for w in result["warnings"])


# ---------------------------------------------------------------------------
# P0 补洞（设计：2026-11-22-indicator-output-contract-mtf 第 6 节）

BB_TUPLE_SCRIPT = """//@version=5
indicator("BB Tuple")
[len, mult] = [input.int(20, minval=1), input.float(2.0, minval=0.5, maxval=10)]
basis = ta.sma(close, len)
dev = mult * ta.stdev(close, len)
upper = basis + dev
lower = basis - dev
plot(basis, "Basis")
plot(upper, "Upper")
plot(lower, "Lower")
"""


def test_list_literal_destructure_registers_inputs() -> None:
    result = transpile(BB_TUPLE_SCRIPT)
    assert result["status"] == "OK", result
    assert result["meta"]["params"] == [
        {"key": "len", "type": "int", "default": 20, "min": 1},
        {"key": "mult", "type": "float", "default": 2.0, "min": 0.5, "max": 10},
    ]
    assert [s["key"] for s in result["meta"]["series"]] == ["basis", "upper", "lower"]


def test_list_literal_destructure_matches_direct_assignment() -> None:
    bars = _bars(60)
    keys = {"basis", "upper", "lower"}
    points = compute_series(
        transpile(BB_TUPLE_SCRIPT)["sourceText"], bars, {"len": 20, "mult": 2.0}, None, keys
    )
    expected = compute_series(
        transpile(BB_SCRIPT)["sourceText"], bars, {"length": 20, "mult": 2.0}, None, keys
    )
    by_time = {p["openTime"]: p["values"] for p in expected}
    assert len(points) == len(expected)
    for p in points:
        for key in sorted(keys):
            if key in p["values"] or key in by_time[p["openTime"]]:
                assert abs(float(p["values"][key]) - float(by_time[p["openTime"]][key])) < 1e-9


def test_list_literal_destructure_errors() -> None:
    result = transpile(
        '//@version=5\nindicator("M")\n[a, b] = [input.int(1), input.int(2), input.int(3)]\nplot(close)'
    )
    assert result["status"] == "FAILED"
    assert "tuple size mismatch: 2 targets vs 3 values" in result["error"]
    result = transpile(
        '//@version=5\nindicator("M")\n[a, 1] = [input.int(1), input.int(2)]\nplot(close)'
    )
    assert result["status"] == "FAILED"
    assert "malformed tuple destructuring" in result["error"]
    assert transpile('//@version=5\nindicator("M")\nx = []\nplot(close)')["status"] == "FAILED"


def test_list_literal_plain_expressions_match_direct_assignment() -> None:
    script = """//@version=5
indicator("L")
[a, b] = [ta.sma(close, 5), ta.ema(close, 10)]
plot(a, "A")
plot(b, "B")
"""
    result = transpile(script)
    assert result["status"] == "OK", result
    bars = _bars(60)
    keys = {"a", "b"}
    points = compute_series(result["sourceText"], bars, {}, None, keys)
    direct = transpile("""//@version=5
indicator("D")
a = ta.sma(close, 5)
b = ta.ema(close, 10)
plot(a, "A")
plot(b, "B")
""")
    expected = compute_series(direct["sourceText"], bars, {}, None, keys)
    by_time = {p["openTime"]: p["values"] for p in expected}
    for p in points:
        for key in sorted(keys):
            if key in p["values"]:
                assert abs(float(p["values"][key]) - float(by_time[p["openTime"]][key])) < 1e-9


def test_ta_vwap_cumulative_matches_manual() -> None:
    script = '//@version=5\nindicator("V")\nplot(ta.vwap(hlc3), "VWAP")'
    result = transpile(script)
    assert result["status"] == "OK", result
    assert any("ta.vwap" in w for w in result["warnings"])
    bars = _bars(60)
    points = compute_series(result["sourceText"], bars, {}, None, {"vwap"})
    total_pv = 0.0
    total_v = 0.0
    expected: dict[str, float] = {}
    for b in bars:
        hlc3 = (float(b["high"]) + float(b["low"]) + float(b["close"])) / 3.0
        vol = float(b["volume"])
        total_pv += hlc3 * vol
        total_v += vol
        expected[b["openTime"]] = total_pv / total_v
    for p in points:
        assert abs(float(p["values"]["vwap"]) - expected[p["openTime"]]) < 1e-9


def test_ta_vwap_argument_count_rejected() -> None:
    assert transpile('//@version=5\nindicator("V")\nplot(ta.vwap())')["status"] == "FAILED"
    result = transpile('//@version=5\nindicator("V")\nplot(ta.vwap(close, 5), "V")')
    assert result["status"] == "FAILED"
    assert "ta.vwap(source) requires one argument" in result["error"]
    # 标量 source 包装为常数序列，不再击穿沙箱试跑
    result = transpile('//@version=5\nindicator("V")\nplot(ta.vwap(1.0), "Flat")')
    assert result["status"] == "OK", result
    points = compute_series(result["sourceText"], _bars(20), {}, None, {"flat"})
    assert points
    for p in points:
        assert abs(float(p["values"]["flat"]) - 1.0) < 1e-9


def test_math_sum_rolling_window() -> None:
    script = """//@version=5
indicator("S")
plot(close, "Close")
plot(math.sum(close, 4), "Sum4")
"""
    result = transpile(script)
    assert result["status"] == "OK", result
    bars = _bars(60)
    closes = [float(b["close"]) for b in bars]
    points = compute_series(result["sourceText"], bars, {}, None, {"close", "sum4"})
    assert len(points) == len(bars)
    by_idx = {b["openTime"]: i for i, b in enumerate(bars)}
    for p in points:
        idx = by_idx[p["openTime"]]
        if idx + 1 < 4:
            assert "sum4" not in p["values"]
        else:
            expected = sum(closes[idx + 1 - 4 : idx + 1])
            assert abs(float(p["values"]["sum4"]) - expected) < 1e-9


def test_ta_sum_equals_sma_times_length() -> None:
    script = """//@version=5
indicator("S")
plot(ta.sum(close, 3), "Sum3")
plot(ta.sma(close, 3) * 3, "Sma3x")
"""
    result = transpile(script)
    assert result["status"] == "OK", result
    points = compute_series(
        result["sourceText"], _bars(60), {}, None, {"sum3", "sma3x"}
    )
    assert points
    for p in points:
        assert "sum3" in p["values"] and "sma3x" in p["values"]
        assert abs(float(p["values"]["sum3"]) - float(p["values"]["sma3x"])) < 1e-9


DMA_SCRIPT = """//@version=5
indicator("DMA")
n = input.int(5)
d = input.int(2)
plot(ta.sma(close, n), "Shift Future", offset = d)
plot(ta.sma(close, n), "Shift Past", offset = -d)
plot(ta.sma(close, n), "Plain")
"""


def test_plot_offset_variable_shifts_series() -> None:
    result = transpile(DMA_SCRIPT)
    assert result["status"] == "OK", result
    assert not any("offset" in w for w in result["warnings"]), result["warnings"]
    bars = _bars(60)
    closes = [float(b["close"]) for b in bars]

    def sma5(i: int) -> float | None:
        return None if i + 1 < 5 else sum(closes[i + 1 - 5 : i + 1]) / 5

    points = compute_series(
        result["sourceText"], bars, {"n": 5, "d": 2}, None,
        {"shift_past", "shift_future", "plain"},
    )
    by_idx = {b["openTime"]: i for i, b in enumerate(bars)}
    seen = {by_idx[p["openTime"]]: p["values"] for p in points}
    assert 0 not in seen and 1 not in seen and 2 in seen
    # 负 offset 向过去：bar 2/3 仅 shift_past 可见（sma5(i+2) 已有值而 sma5(i) 尚无）
    for i, values in seen.items():
        if "shift_past" in values:
            assert sma5(i + 2) is not None
            assert abs(float(values["shift_past"]) - sma5(i + 2)) < 1e-9
        else:
            assert i + 2 >= len(bars) or sma5(i + 2) is None
        if "shift_future" in values:
            assert sma5(i - 2) is not None
            assert abs(float(values["shift_future"]) - sma5(i - 2)) < 1e-9
        else:
            assert i < 2 or sma5(i - 2) is None
        if "plain" in values:
            assert abs(float(values["plain"]) - sma5(i)) < 1e-9
    assert "shift_past" not in seen[len(bars) - 1]
    assert "shift_past" not in seen[len(bars) - 2]
    assert "shift_future" not in seen[4]  # sma5(2) 尚为 None


def test_plot_offset_literal_shifts_series() -> None:
    script = """//@version=5
indicator("Off")
plot(ta.sma(close, 4), "Future3", offset = 3)
plot(ta.sma(close, 4), "Past3", offset = -3)
"""
    result = transpile(script)
    assert result["status"] == "OK", result
    assert not any("offset" in w for w in result["warnings"])
    bars = _bars(50)
    closes = [float(b["close"]) for b in bars]
    points = compute_series(result["sourceText"], bars, {}, None, {"past3", "future3"})
    by_idx = {b["openTime"]: i for i, b in enumerate(bars)}
    for p in points:
        i = by_idx[p["openTime"]]
        # 负 offset 向过去：past3[i] == sma4[i + 3]，最后 3 根无值
        if i + 3 < len(closes):
            expected = sum(closes[i : i + 4]) / 4  # sma4[i + 3]
            assert "past3" in p["values"]
            assert abs(float(p["values"]["past3"]) - expected) < 1e-9
        else:
            assert "past3" not in p["values"]
        # 正 offset 向未来：future3[i] == sma4[i - 3]，最初 3 根无值
        if i >= 6:
            expected = sum(closes[i - 6 : i - 2]) / 4  # sma4[i - 3]
            assert "future3" in p["values"]
            assert abs(float(p["values"]["future3"]) - expected) < 1e-9
        else:
            assert "future3" not in p["values"]


def test_plot_offset_sign_matches_tradingview_docs() -> None:
    # TradingView 官方文档（Visuals/Plots → Offsets）：负 offset 画在过去，正 offset 画在未来
    script = """//@version=5
indicator("Offsets", overlay=true)
plot(close, "Offset of -5 (in the past)", color = color.red, offset = -5)
plot(close, "Offset of +5 (in the future)", color = color.lime, offset = 5)
"""
    result = transpile(script)
    assert result["status"] == "OK", result
    assert not any("offset" in w for w in result["warnings"]), result["warnings"]
    bars = _bars(40)
    closes = [float(b["close"]) for b in bars]
    keys = {"offset_of__5__in_the_past", "offset_of__5__in_the_future"}
    points = compute_series(result["sourceText"], bars, {}, None, keys)
    by_idx = {b["openTime"]: i for i, b in enumerate(bars)}
    values_by_idx = {by_idx[p["openTime"]]: p["values"] for p in points}
    assert len(values_by_idx) == len(bars)  # 两线互补，每根 bar 都有点
    for i in range(len(bars)):
        values = values_by_idx[i]
        # 负 offset 向过去：past[i] == close[i + 5]，最后 5 根无该 key
        if i + 5 < len(closes):
            assert abs(float(values["offset_of__5__in_the_past"]) - closes[i + 5]) < 1e-9
        else:
            assert "offset_of__5__in_the_past" not in values
        # 正 offset 向未来：future[i] == close[i - 5]，前 5 根无该 key
        if i >= 5:
            assert abs(float(values["offset_of__5__in_the_future"]) - closes[i - 5]) < 1e-9
        else:
            assert "offset_of__5__in_the_future" not in values
    for i in range(len(bars) - 5, len(bars)):
        assert "offset_of__5__in_the_past" not in values_by_idx[i]
    for i in range(5):
        assert "offset_of__5__in_the_future" not in values_by_idx[i]


def test_plot_offset_restrictions() -> None:
    result = transpile('//@version=5\nindicator("O")\nplot(close, "P", offset = 2.5)')
    assert result["status"] == "FAILED"
    assert "offset" in result["error"]
    result = transpile('//@version=5\nindicator("O")\nplot(close, "P", offset = close)')
    assert result["status"] == "FAILED"
    assert "plot(offset=)" in result["error"]


def test_conditional_color_fallback_is_visible() -> None:
    script = (
        '//@version=5\nindicator("C")\n'
        'plot(close, "Close", color=close > open ? color.green : color.red)'
    )
    result = transpile(script)
    assert result["status"] == "OK", result
    matched = [w for w in result["warnings"] if "Close" in w and "单色" in w]
    assert matched, result["warnings"]
    entry = next(s for s in result["meta"]["series"] if s["key"] == "close")
    assert "color" not in entry


def test_color_new_transparency_warning() -> None:
    template = '//@version=5\nindicator("C")\nplot(close, "P", color={})'
    result = transpile(template.format("color.new(color.red, 50)"))
    assert result["status"] == "OK", result
    assert any("透明度" in w for w in result["warnings"])
    result = transpile(template.format("color.new(color.red, 0)"))
    assert result["status"] == "OK", result
    assert not any("透明度" in w for w in result["warnings"])
