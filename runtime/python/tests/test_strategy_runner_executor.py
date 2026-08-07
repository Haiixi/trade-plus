"""Unit tests for sandboxed on_bar execution (no DB)."""

import pytest

from tradepulse_runtime.strategy_runner.engine import isolate_ctx
from tradepulse_runtime.strategy_runner.executor import clear_module_cache, run_on_bar


@pytest.fixture(autouse=True)
def _clear_cache():
    clear_module_cache()
    yield
    clear_module_cache()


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


def test_timeout_toplevel_sleep_before_on_bar():
    """Top-level sleep/loop must be covered by the same timeout as on_bar."""
    src = "import time\ntime.sleep(5)\ndef on_bar(ctx):\n    return None\n"
    with pytest.raises(TimeoutError):
        run_on_bar(src, ctx_up_bar(), timeout=0.2)


def test_missing_on_bar_raises():
    with pytest.raises(ValueError):
        run_on_bar("x = 1\n", ctx_up_bar())


def test_ctx_isolation_copy():
    base = ctx_up_bar()
    isolated = isolate_ctx(base)
    isolated["bars"].append({"open_time": "mutated"})
    isolated["bar"]["close"] = "999"
    isolated["params"]["x"] = 1
    assert len(base["bars"]) == 1
    assert base["bar"]["close"] == "105"
    assert base["params"] == {}


def test_module_cache_keeps_state_across_bars():
    src = """
_n = 0
def on_bar(ctx):
    global _n
    _n += 1
    return {"side": "BUY", "strength": "0.5", "n": _n}
"""
    out1 = run_on_bar(src, ctx_up_bar(), strategy_id=42, timeout=1.0)
    out2 = run_on_bar(src, ctx_up_bar(), strategy_id=42, timeout=1.0)
    assert out1 is not None and out2 is not None
    assert out1["payload"]["n"] == 1
    assert out2["payload"]["n"] == 2
