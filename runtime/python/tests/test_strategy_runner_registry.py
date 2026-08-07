"""Unit tests for StrategyRegistry eviction."""

from tradepulse_runtime.strategy_runner.registry import ActiveStrategy, StrategyRegistry


def test_registry_remove_evicts_strategy():
    reg = StrategyRegistry()
    a = ActiveStrategy(1, "I1", "1d", "src-a")
    b = ActiveStrategy(2, "I1", "1d", "src-b")
    c = ActiveStrategy(3, "I2", "1h", "src-c")
    reg._all = [a, b, c]
    reg._by_key = {("I1", "1d"): [a, b], ("I2", "1h"): [c]}

    reg.remove(2)

    assert [s.strategy_id for s in reg.all_active()] == [1, 3]
    assert [s.strategy_id for s in reg.for_instrument("I1", "1d")] == [1]
    assert reg.active_keys() == [("I1", "1d"), ("I2", "1h")]

    reg.remove(3)
    assert [s.strategy_id for s in reg.all_active()] == [1]
    assert ("I2", "1h") not in reg.active_keys()
