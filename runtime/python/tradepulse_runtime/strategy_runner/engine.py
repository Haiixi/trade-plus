"""Process a single candle_updated event for all matching ACTIVE strategies."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

import psycopg

from tradepulse_runtime.analysis.trend_core import core_htf_interval, core_resample_bars
from tradepulse_runtime.indicator_compute import compute_series
from tradepulse_runtime.strategy_runner import db
from tradepulse_runtime.strategy_runner.executor import run_on_bar
from tradepulse_runtime.strategy_runner.registry import ActiveStrategy, StrategyRegistry

logger = logging.getLogger(__name__)


def _to_indicator_bars(bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """策略侧 bars（snake_case open_time）→ 指标契约 bars（camelCase openTime）。"""
    return [
        {
            "openTime": b.get("openTime") or b.get("open_time"),
            "open": b["open"],
            "high": b["high"],
            "low": b["low"],
            "close": b["close"],
            "volume": b["volume"],
        }
        for b in bars
    ]


def make_indicator_fn(
    indicator_rows: list[dict[str, Any]], bars: list[dict[str, Any]]
) -> Any:
    """
    Build the ctx["indicator"](name, params=None) callable for one strategy owner.

    Computes the owner's custom indicator over the event's bar window via
    compute_series (same in-process path as the chart compute channel), memoized
    per (name, params) within the event so several strategies sharing an
    indicator pay for it once. Raises KeyError for unknown names so the
    offending strategy (not the whole event) fails and auto-ERRORs.
    """
    by_name = {str(r["name"]): r for r in indicator_rows}
    memo: dict[tuple[str, tuple[tuple[str, Any], ...]], list[dict[str, Any]]] = {}
    indicator_bars = _to_indicator_bars(bars)

    def indicator(name: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        row = by_name.get(str(name))
        if row is None:
            raise KeyError(
                f"indicator {name!r} not found among {len(by_name)} ACTIVE custom indicators"
                + (f" (available: {', '.join(sorted(by_name))})" if by_name else "")
            )
        # META 参数缺省合并（图表通道由 Java resolveParams 做，这里对等）
        merged = {
            str(spec.get("key")): spec.get("default")
            for spec in (row.get("params_schema") or [])
            if spec.get("key") is not None and "default" in spec
        }
        merged.update(params or {})
        key = (str(name), tuple(sorted((k, repr(v)) for k, v in merged.items())))
        if key not in memo:
            series_keys = {
                str(s.get("key")) for s in (row.get("series") or []) if s.get("key")
            }
            memo[key] = compute_series(
                row["source_text"], indicator_bars, merged, None, series_keys
            )
        return memo[key]

    return indicator


def _parse_open_time(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _open_times_equal(a: str, b: datetime) -> bool:
    """Compare bar open_time string (from fetch_bars) with event open_time."""
    try:
        return _parse_open_time(a) == b.astimezone(timezone.utc)
    except ValueError:
        return a == b.isoformat()


def isolate_ctx(ctx: dict[str, Any]) -> dict[str, Any]:
    """Per-strategy ctx copy so one strategy cannot mutate another's view."""
    return {
        "instrument_id": ctx["instrument_id"],
        "interval": ctx["interval"],
        "bar": dict(ctx["bar"]),
        "bars": [dict(b) for b in ctx["bars"]],
        "params": dict(ctx.get("params") or {}),
        "htf_interval": ctx.get("htf_interval"),
        "htf_bars": [dict(b) for b in ctx.get("htf_bars") or []],
    }


def handle_candle(
    conn: psycopg.Connection,
    registry: StrategyRegistry,
    instrument_id: str,
    interval: str,
    open_time: str | datetime,
    *,
    bars_window: int | None = None,
    runner_id: str | None = None,
    exec_timeout: float | None = None,
) -> int | None:
    """
    Run on_bar for each ACTIVE strategy on (instrument_id, interval).

    Returns:
        Number of non-FLAT signals collected (attempted inserts), or ``None``
        when the event was skipped (empty bars / open_time not in window) so
        callers must not advance their cursor.
    """
    window = bars_window if bars_window is not None else int(os.environ.get("BARS_WINDOW", "300"))
    runner = runner_id if runner_id is not None else os.environ.get("RUNNER_ID", "local")
    timeout = (
        exec_timeout
        if exec_timeout is not None
        else float(os.environ.get("EXEC_TIMEOUT", "2"))
    )
    event_ot = _parse_open_time(open_time)

    bars = db.fetch_bars(conn, instrument_id, interval, window)
    if not bars:
        logger.debug("skip candle: no bars for %s %s", instrument_id, interval)
        return None
    if not any(_open_times_equal(b["open_time"], event_ot) for b in bars):
        logger.debug(
            "skip candle: open_time %s not in window for %s %s",
            event_ot,
            instrument_id,
            interval,
        )
        return None

    current = next(b for b in bars if _open_times_equal(b["open_time"], event_ot))

    # Always re-read ACTIVE from DB so auto-ERROR stops scheduling immediately.
    db_rows = db.fetch_active_strategies(conn, instrument_id, interval)
    strategies = [
        ActiveStrategy(
            int(row["strategy_id"]),
            instrument_id,
            interval,
            row["source_text"],
            row.get("subscription_id"),
            row.get("subscription_public_id"),
            user_id=int(row["user_id"]),
        )
        for row in db_rows
    ]

    # 每个属主加载一次 ACTIVE 自定义指标；resolver 也按属主建一次，事件内共享 memo
    # （跨用户互不可见）
    indicator_rows_by_user: dict[int, list[dict[str, Any]]] = {
        uid: db.fetch_active_indicator_sources(conn, uid)
        for uid in {s.user_id for s in strategies if s.user_id is not None}
    }
    indicator_fns_by_user: dict[int, Any] = {
        uid: make_indicator_fn(rows, bars) for uid, rows in indicator_rows_by_user.items()
    }

    htf_interval = core_htf_interval(interval)
    base_ctx: dict[str, Any] = {
        "instrument_id": instrument_id,
        "interval": interval,
        "bar": current,
        "bars": bars,
        "params": {},
        "htf_interval": htf_interval,
        "htf_bars": core_resample_bars(bars, interval, htf_interval),
    }

    signal_rows: list[dict[str, Any]] = []
    notify_payloads: list[dict[str, Any]] = []

    for strat in strategies:
        strat_ctx = isolate_ctx(base_ctx)
        fn = indicator_fns_by_user.get(strat.user_id or -1)
        if fn is not None:
            strat_ctx["indicator"] = fn
        try:
            out = run_on_bar(
                strat.source_text,
                strat_ctx,
                strategy_id=strat.strategy_id,
                timeout=timeout,
            )
        except Exception as exc:  # noqa: BLE001 — isolate untrusted strategy failures
            logger.warning(
                "strategy %s on_bar failed: %s", strat.strategy_id, exc, exc_info=False
            )
            became_error = db.bump_error(
                conn, strat.strategy_id, f"{type(exc).__name__}: {exc}"
            )
            if became_error:
                registry.remove(strat.strategy_id)
                try:
                    db.notify_strategy_changed(conn, strat.strategy_id, "ERROR")
                except Exception as notify_exc:  # noqa: BLE001
                    logger.warning("strategy_changed notify failed: %s", notify_exc)
            continue

        # Successful on_bar (incl. FLAT) resets consecutive error_count.
        db.clear_error(conn, strat.strategy_id)

        if out is None:
            continue

        bar_time = _parse_open_time(current["open_time"])
        signal_rows.append(
            {
                "strategy_id": strat.strategy_id,
                "instrument_id": instrument_id,
                "interval": interval,
                "side": out["side"],
                "strength": out["strength"],
                "bar_time": bar_time,
                "payload": out["payload"],
                "runner_id": runner,
                "subscription_id": strat.subscription_id,
            }
        )
        notify_payloads.append(
            {
                "strategyId": strat.strategy_id,
                "instrumentId": instrument_id,
                "interval": interval,
                "side": out["side"],
                "barTime": bar_time.isoformat().replace("+00:00", "Z"),
            }
        )

    if signal_rows:
        db.insert_signals(conn, signal_rows)
        try:
            db.notify_signal_created(conn, notify_payloads)
        except Exception as exc:  # noqa: BLE001
            logger.warning("signal_created notify failed: %s", exc)

    return len(signal_rows)
