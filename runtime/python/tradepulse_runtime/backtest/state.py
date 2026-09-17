"""In-memory backtest ledger (fee=0, full-position flip on BUY/SELL)."""

from __future__ import annotations

from decimal import Decimal


class BacktestState:
    def __init__(self, cash: Decimal) -> None:
        self.cash = Decimal(cash)
        self.qty = Decimal("0")
        self.avg_price = Decimal("0")
        self.equity = Decimal(cash)
        self.pnl = Decimal("0")
        self.max_drawdown = Decimal("0")
        self.trade_count = 0
        self.win_count = 0
        self.closed_trades = 0
        self.peak_equity = Decimal(cash)
        self._initial_cash = Decimal(cash)

    def apply_signal(self, side: str, price: Decimal) -> None:
        price = Decimal(price)
        if price <= 0:
            return
        side = side.upper()
        if side == "BUY":
            if self.qty > 0:
                return
            if self.cash <= 0:
                return
            qty = self.cash / price
            self.qty = qty
            self.avg_price = price
            self.cash = Decimal("0")
            self.trade_count += 1
        elif side == "SELL":
            if self.qty <= 0:
                return
            self.cash = self.qty * price
            self.qty = Decimal("0")
            self.trade_count += 1
            # 全仓翻转模型：每笔 SELL 平掉上一笔 BUY，平仓价高于开仓均价记一次盈利
            self.closed_trades += 1
            if price > self.avg_price:
                self.win_count += 1
            self.avg_price = Decimal("0")

    def mark(self, price: Decimal) -> None:
        price = Decimal(price)
        self.equity = self.cash + self.qty * price
        self.pnl = self.equity - self._initial_cash
        if self.equity > self.peak_equity:
            self.peak_equity = self.equity
        if self.peak_equity > 0:
            dd = (self.peak_equity - self.equity) / self.peak_equity
            if dd > self.max_drawdown:
                self.max_drawdown = dd
