"""AC-04 probes: the transpiled indicator must follow the source, not a fixed template.

Three sources differ only in their signal expression — crossover up, crossunder
down, and crossover up AND a price condition. Each is transpiled, run over the
same bars, and compared per bar against an expectation derived independently in
this file (plain float SMA + crossing detection). If the transpiler collapsed
them onto one template, or dropped the direction/filter/conditional branch,
these assertions would fail.

Also pins the diagnostics contract: an unknown key expression must be rejected
with its source line **and column**, and must never raise an internal error.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tradepulse_runtime.indicator_compute import compute_series
from tradepulse_runtime.indicator_transpile import transpile

CLOSES = [
    10.0, 10.5, 11.0, 10.6, 10.2, 10.0, 10.4, 11.0, 11.4,
    11.0, 10.5, 10.2, 10.6, 11.2, 11.6, 11.1, 10.7, 10.3, 10.9, 11.5,
]

SOURCE = """//@version=5
indicator("cross probe", overlay=false)
fast = ta.sma(close, 3)
slow = ta.sma(close, 5)
sig = {expr} ? 1 : 0
plot(sig, "sig")
"""


def _bars():
    start = datetime(2026, 3, 2, 1, 0, tzinfo=timezone.utc)
    bars = []
    for i, close in enumerate(CLOSES):
        t = (start + timedelta(minutes=5 * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        # 每 7 根做一根阴线（open > close），其余为阳线：价格过滤必须真的筛掉
        # 落在阴线上的交叉根，否则说明条件分支被忽略。
        open_ = close + 0.15 if i % 7 == 0 else close - 0.15
        bars.append(
            {
                "openTime": t,
                "open": repr(open_),
                "high": repr(max(open_, close) + 0.2),
                "low": repr(min(open_, close) - 0.25),
                "close": repr(close),
                "volume": "100",
            }
        )
    return bars


def _run(expression: str) -> list[int]:
    result = transpile(SOURCE.format(expr=expression))
    assert result["status"] == "OK", result["error"]
    points = compute_series(
        result["sourceText"], _bars(), {}, None, {"sig"}
    )
    by_time = {p["openTime"]: p["values"].get("sig") for p in points}
    out: list[int] = []
    for bar in _bars():
        raw = by_time.get(bar["openTime"])
        out.append(int(float(raw)) if raw not in (None, "") else 0)
    return out


def _sma(values: list[float], n: int) -> list[float | None]:
    out: list[float | None] = []
    total = 0.0
    for i, v in enumerate(values):
        total += v
        if i >= n:
            total -= values[i - n]
        out.append(total / n if i + 1 >= n else None)
    return out


def _crossings(fast: list[float | None], slow: list[float | None]):
    """Independent crossing detection: (up_bars, down_bars)."""
    up, down = [], []
    for i in range(1, len(fast)):
        pf, ps, cf, cs = fast[i - 1], slow[i - 1], fast[i], slow[i]
        if None in (pf, ps, cf, cs):
            continue
        if pf <= ps and cf > cs:
            up.append(i)
        if pf >= ps and cf < cs:
            down.append(i)
    return up, down


@pytest.fixture(scope="module")
def expectation():
    fast = _sma(CLOSES, 3)
    slow = _sma(CLOSES, 5)
    up, down = _crossings(fast, slow)
    return {"up": up, "down": down}


def test_crossover_up_and_down_produce_different_per_bar_signals(expectation) -> None:
    up_sig = _run("ta.crossover(fast, slow)")
    down_sig = _run("ta.crossunder(fast, slow)")

    assert [i for i, v in enumerate(up_sig) if v == 1] == expectation["up"], up_sig
    assert [i for i, v in enumerate(down_sig) if v == 1] == expectation["down"], down_sig
    # 方向必须真的不同：既有交叉根不同，也不会互相包含
    assert up_sig != down_sig
    assert set(expectation["up"]).isdisjoint(expectation["down"])
    assert len(expectation["up"]) >= 2 and len(expectation["down"]) >= 2


def test_price_condition_narrows_the_signal(expectation) -> None:
    plain = _run("ta.crossover(fast, slow)")
    filtered = _run("ta.crossover(fast, slow) and close > open")

    plain_bars = {i for i, v in enumerate(plain) if v == 1}
    filtered_bars = {i for i, v in enumerate(filtered) if v == 1}
    # 过滤只能收窄，且必须真的收窄（否则说明条件分支被忽略）
    assert filtered_bars <= plain_bars
    assert filtered_bars < plain_bars
    # 被保留的根必须满足价格条件本身
    for i in filtered_bars:
        bar = _bars()[i]
        assert float(bar["close"]) > float(bar["open"]), i


def test_conditional_branch_is_emitted_not_folded() -> None:
    # 三元分支的两侧必须都被保留：同一根 bar 上输出 1/2 取决于条件
    both = _run("ta.crossover(fast, slow) ? 2 : (ta.crossunder(fast, slow) ? 1 : 0)")
    up = _run("ta.crossover(fast, slow)")
    down = _run("ta.crossunder(fast, slow)")
    for i, v in enumerate(both):
        want = 2 if up[i] == 1 else (1 if down[i] == 1 else 0)
        assert v == want, (i, v, want)


@pytest.mark.parametrize(
    "source, needle, line, column",
    [
        (
            '//@version=5\nindicator("t")\nx = ta.sma(close, 14)\ny = mystery_value + 1\nplot(x)\n',
            "unknown identifier 'mystery_value'",
            4,
            5,
        ),
        (
            '//@version=5\nindicator("t")\nx = ta.sma(close, 14)\nz = ta.nope(close)\nplot(x)\n',
            "unsupported function ta.nope",
            4,
            5,
        ),
        (
            '//@version=5\nindicator("t")\nx = ta.sma(close, 14) & 2\nplot(x)\n',
            "unexpected character '&'",
            3,
            23,
        ),
        (
            '//@version=5\nindicator("t")\nx = ta.sma(close, 14)\n'
            'q = request.security("B", "W", close)\nplot(x)\n',
            "request.security supports daily or minute/hour",
            4,
            5,
        ),
    ],
)
def test_unknown_expression_is_rejected_with_line_and_column(
    source: str, needle: str, line: int, column: int
) -> None:
    result = transpile(source)
    assert result["status"] == "FAILED", result
    error = result["error"]
    assert "internal" not in error, error
    assert needle in error, error
    assert f"line {line}, column {column}" in error, error
