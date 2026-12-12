"""B42：纯趋势 / 纯 SMC / 趋势+SMC 三组对照 harness（Python 侧）。

不依赖 Java 平台 seeder：直接对同一段 K 线执行三个策略源，复用
``BacktestState`` 的指标（胜率、平均 R、期望、最大回撤、拒单率）。
B 侧后续把本报告接入回测任务/前端即可。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Iterable

from tradepulse_runtime.analysis.trend_core import core_htf_interval, core_resample_bars
from tradepulse_runtime.backtest.state import BacktestState
from tradepulse_runtime.strategy_runner.executor import clear_module_cache, run_on_bar

_MAX_WINDOW = 300


def _slim_bar(bar: dict[str, Any]) -> dict[str, str]:
    return {
        "open_time": bar.get("open_time") or bar.get("openTime"),
        "open": str(bar["open"]),
        "high": str(bar["high"]),
        "low": str(bar["low"]),
        "close": str(bar["close"]),
        "volume": str(bar.get("volume", "0")),
    }


def run_one(
    source: str,
    bars: Iterable[dict[str, Any]],
    *,
    interval: str,
    initial_cash: Decimal = Decimal("10000"),
    strategy_id: int = 1,
) -> dict[str, float | int]:
    """执行单个策略并返回对照指标。"""
    clear_module_cache()
    state = BacktestState(initial_cash)
    window: list[dict[str, str]] = []
    htf_interval = core_htf_interval(interval)
    for raw in bars:
        slim = _slim_bar(raw)
        window.append(slim)
        if len(window) > _MAX_WINDOW:
            del window[: len(window) - _MAX_WINDOW]
        ctx = {
            "bar": slim,
            "bars": list(window),
            "instrument_id": "COMPARE",
            "interval": interval,
            "params": {},
            "htf_interval": htf_interval,
            "htf_bars": core_resample_bars(window, interval, htf_interval),
        }
        sig = run_on_bar(source, ctx, strategy_id=strategy_id)
        if sig is not None:
            payload = sig.get("payload") or {}
            state.apply_signal(sig["side"], Decimal(slim["close"]), payload.get("stop"))
        state.mark(Decimal(slim["close"]))
    return {
        "signalCount": state.signal_count,
        "tradeCount": state.trade_count,
        "closedTrades": state.closed_trades,
        "winRate": float(state.win_rate),
        "averageR": float(state.average_r),
        "expectancy": float(state.expectancy),
        "maxDrawdown": float(state.max_drawdown),
        "rejectionRate": float(state.rejection_rate),
        "pnl": float(state.pnl),
        "equity": float(state.equity),
    }


def compare(
    sources: dict[str, str],
    bars: Iterable[dict[str, Any]],
    *,
    interval: str,
    initial_cash: Decimal = Decimal("10000"),
) -> dict[str, Any]:
    """三组对照：``{bars, interval, strategies}``。"""
    bar_list = list(bars)
    result: dict[str, Any] = {
        "bars": len(bar_list),
        "interval": interval,
        "strategies": {},
    }
    for index, (name, source) in enumerate(sources.items(), start=1):
        result["strategies"][name] = run_one(
            source,
            bar_list,
            interval=interval,
            initial_cash=initial_cash,
            strategy_id=index,
        )
    return result
