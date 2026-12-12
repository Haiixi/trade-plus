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


def test_win_rate_counts_closed_round_trips():
    s = BacktestState(Decimal("1000"))
    # 第一轮：100 买 120 卖 → 盈利
    s.apply_signal("BUY", Decimal("100"))
    s.apply_signal("SELL", Decimal("120"))
    # 第二轮：1200 买 1100 卖 → 亏损
    s.apply_signal("BUY", Decimal("1200"))
    s.apply_signal("SELL", Decimal("1100"))
    assert s.trade_count == 4
    assert s.closed_trades == 2
    assert s.win_count == 1


def test_open_position_not_counted_as_closed():
    s = BacktestState(Decimal("1000"))
    s.apply_signal("BUY", Decimal("100"))
    assert s.closed_trades == 0
    assert s.win_count == 0
    # 持仓中的 SELL 前重复 BUY 不开新仓
    s.apply_signal("BUY", Decimal("90"))
    assert s.trade_count == 1


def test_metrics_average_r_expectancy_and_rejection_rate():
    s = BacktestState(Decimal("1000"))
    s.apply_signal("BUY", Decimal("100"), Decimal("90"))
    s.apply_signal("SELL", Decimal("120"))
    # 空仓 SELL：计入信号但被跳过
    s.apply_signal("SELL", Decimal("120"))
    s.apply_signal("BUY", Decimal("100"), Decimal("95"))
    s.apply_signal("SELL", Decimal("95"))

    assert s.signal_count == 5
    assert s.skipped_signals == 1
    assert s.rejection_rate == Decimal("0.2")
    assert s.closed_trades == 2
    assert s.win_rate == Decimal("0.5")
    # 第一笔 +200（2R），第二笔 -60（-1R）
    assert s.expectancy == Decimal("70")
    assert s.average_r == Decimal("0.5")

