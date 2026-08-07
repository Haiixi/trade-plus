"""Unit tests for on_bar return-value normalization (no DB)."""

from tradepulse_runtime.strategy_runner.sdk import normalize_signal


def test_normalize_buy_keeps_side_and_clamps_strength():
    out = normalize_signal({"side": "BUY", "strength": "1.5", "reason": "up-bar"})
    assert out is not None
    assert out["side"] == "BUY"
    assert float(out["strength"]) == 1.0
    assert out["payload"] == {"reason": "up-bar"}


def test_normalize_flat_is_none():
    assert normalize_signal({"side": "FLAT"}) is None


def test_normalize_invalid_is_none():
    assert normalize_signal(123) is None
    assert normalize_signal({"side": "HOLD"}) is None
    assert normalize_signal(None) is None
    assert normalize_signal({"strength": "1"}) is None


def test_normalize_sell_default_strength():
    out = normalize_signal({"side": "SELL"})
    assert out is not None
    assert out["side"] == "SELL"
    assert float(out["strength"]) == 0.0
    assert out["payload"] == {}
