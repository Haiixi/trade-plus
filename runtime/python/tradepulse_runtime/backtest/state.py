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
        self.signal_count = 0
        self.skipped_signals = 0
        self.closed_pnls: list[Decimal] = []
        self.r_multiples: list[Decimal] = []
        self.peak_equity = Decimal(cash)
        self._initial_cash = Decimal(cash)
        self._entry_stop_distance: Decimal | None = None

    def apply_signal(self, side: str, price: Decimal, stop: Decimal | None = None) -> None:
        price = Decimal(price)
        if price <= 0:
            return
        side = side.upper()
        self.signal_count += 1
        if side == "BUY":
            if self.qty > 0:
                self.skipped_signals += 1
                return
            if self.cash <= 0:
                self.skipped_signals += 1
                return
            qty = self.cash / price
            self.qty = qty
            self.avg_price = price
            self.cash = Decimal("0")
            self.trade_count += 1
            if stop is not None:
                distance = abs(price - Decimal(stop))
                self._entry_stop_distance = distance if distance > 0 else None
            else:
                self._entry_stop_distance = None
        elif side == "SELL":
            if self.qty <= 0:
                self.skipped_signals += 1
                return
            self.cash = self.qty * price
            pnl = (price - self.avg_price) * self.qty
            self.closed_pnls.append(pnl)
            if self._entry_stop_distance is not None:
                self.r_multiples.append(
                    (price - self.avg_price) / self._entry_stop_distance
                )
            self.qty = Decimal("0")
            self.trade_count += 1
            # 全仓翻转模型：每笔 SELL 平掉上一笔 BUY，平仓价高于开仓均价记一次盈利
            self.closed_trades += 1
            if price > self.avg_price:
                self.win_count += 1
            self.avg_price = Decimal("0")
            self._entry_stop_distance = None

    @property
    def win_rate(self) -> Decimal:
        if self.closed_trades <= 0:
            return Decimal("0")
        return Decimal(self.win_count) / Decimal(self.closed_trades)

    @property
    def average_r(self) -> Decimal:
        if not self.r_multiples:
            return Decimal("0")
        return sum(self.r_multiples, Decimal("0")) / Decimal(len(self.r_multiples))

    @property
    def expectancy(self) -> Decimal:
        if not self.closed_pnls:
            return Decimal("0")
        return sum(self.closed_pnls, Decimal("0")) / Decimal(len(self.closed_pnls))

    @property
    def total_r(self) -> Decimal:
        return sum(self.r_multiples, Decimal("0"))

    @property
    def profit_factor(self) -> Decimal | None:
        gross_profit = sum((p for p in self.closed_pnls if p > 0), Decimal("0"))
        gross_loss = -sum((p for p in self.closed_pnls if p < 0), Decimal("0"))
        if gross_loss <= 0:
            return None
        return gross_profit / gross_loss

    @property
    def rejection_rate(self) -> Decimal:
        if self.signal_count <= 0:
            return Decimal("0")
        return Decimal(self.skipped_signals) / Decimal(self.signal_count)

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
