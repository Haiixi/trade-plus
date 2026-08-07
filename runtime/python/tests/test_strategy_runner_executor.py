"""Unit tests for sandboxed on_bar execution (no DB)."""

import pytest

from tradepulse_runtime.strategy_runner.executor import run_on_bar


def ctx_up_bar() -> dict:
    bar = {
        "open_time": "2026-08-07T00:00:00Z",
        "open": "100",
        "high": "110",
        "low": "99",
        "close": "105",
        "volume": "1",
    }
    return {
        "instrument_id": "BINANCE:SPOT:BTCUSDT",
        "interval": "1h",
        "bar": bar,
        "bars": [bar],
        "params": {},
    }


def test_up_bar_returns_buy():
    src = '''
def on_bar(ctx):
    b = ctx["bar"]
    if float(b["close"]) > float(b["open"]):
        return {"side": "BUY", "strength": "1.0", "reason": "up-bar"}
    return {"side": "FLAT"}
'''
    out = run_on_bar(src, ctx_up_bar())
    assert out is not None
    assert out["side"] == "BUY"
    assert float(out["strength"]) == 1.0
    assert out["payload"]["reason"] == "up-bar"


def test_invalid_return_is_flat():
    src = "def on_bar(ctx):\n    return 123\n"
    assert run_on_bar(src, ctx_up_bar()) is None  # FLAT → None


def test_timeout_raises():
    src = "import time\ndef on_bar(ctx):\n    time.sleep(5)\n    return None\n"
    with pytest.raises(TimeoutError):
        run_on_bar(src, ctx_up_bar(), timeout=0.2)


def test_missing_on_bar_raises():
    with pytest.raises(ValueError):
        run_on_bar("x = 1\n", ctx_up_bar())
