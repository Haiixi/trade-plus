from decimal import Decimal

from tradepulse_runtime.backtest.state import BacktestState


def test_buy_then_mark_updates_equity():
    s = BacktestState(Decimal("1000"))
    s.apply_signal("BUY", Decimal("100"))
    assert s.qty == Decimal("10")
    assert s.cash == Decimal("0")
    s.mark(Decimal("110"))
    assert s.equity == Decimal("1100")
    assert s.pnl == Decimal("100")
    assert s.trade_count == 1


def test_sell_realizes_cash():
    s = BacktestState(Decimal("1000"))
    s.apply_signal("BUY", Decimal("100"))
    s.apply_signal("SELL", Decimal("120"))
    assert s.qty == Decimal("0")
    assert s.cash == Decimal("1200")
    s.mark(Decimal("120"))
    assert s.equity == Decimal("1200")
    assert s.trade_count == 2


def test_drawdown():
    s = BacktestState(Decimal("1000"))
    s.apply_signal("BUY", Decimal("100"))
    s.mark(Decimal("150"))
    assert s.peak_equity == Decimal("1500")
    s.mark(Decimal("120"))
    # peak 1500 → 1200 = 20% drawdown
    assert s.max_drawdown == Decimal("0.2")
