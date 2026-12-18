"""Process a single candle_updated event for all matching ACTIVE strategies."""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any

import psycopg

from tradepulse_runtime.analysis import core_namespace
from tradepulse_runtime.analysis.trend_core import core_htf_interval, core_resample_bars
from tradepulse_runtime.indicator_compute import compute_series
from tradepulse_runtime.strategy_runner import db
from tradepulse_runtime.strategy_runner.executor import (
    invalidate_live_state,
    run_on_bar_window,
)
from tradepulse_runtime.strategy_runner.registry import ActiveStrategy, StrategyRegistry

logger = logging.getLogger(__name__)


class IndicatorReferenceError(KeyError):
    """策略引用的自定义指标不可用（仍是 KeyError 子类，兼容既有隔离/测试）。"""

    def __init__(self, name: str, active_count: int) -> None:
        super().__init__(name)
        self.name = name
        self.active_count = active_count

    def __str__(self) -> str:
        # KeyError 默认 str 会给参数加引号，这里返回可读说明。
        return f"策略引用的指标「{self.name}」不可用；当前有效指标 {self.active_count} 个"

    def describe(self, statuses: dict[str, dict[str, Any]] | None) -> str:
        """按属主全部自定义指标状态补全原因（name → {"status", "last_error"}）。"""
        if statuses is None:
            message = f"策略引用的指标「{self.name}」不可用"
        else:
            row = statuses.get(self.name)
            if row is None:
                message = f"策略引用的指标「{self.name}」不存在（已删除或已改名）"
            else:
                status = str(row.get("status") or "")
                if status == "ERROR":
                    message = f"策略引用的指标「{self.name}」状态为 ERROR，不可用"
                    last_error = row.get("last_error")
                    if last_error:
                        message += f"（指标错误：{str(last_error)[:120]}）"
                elif status != "ACTIVE":
                    message = f"策略引用的指标「{self.name}」状态为 {status}，不可用"
                else:
                    message = f"策略引用的指标「{self.name}」不可用"
        return message + f"；当前有效指标 {self.active_count} 个"


# 区域快照与平台趋势+SMC策略使用同一窗口/参数，保证持久化区域与信号引用的区域一致。
ZONE_LOOKBACK = 240
ZONE_PIVOT_SIZE = 3
ZONE_ATR_PERIOD = 14
ZONE_MAX = 200
ZONE_SOURCE = "SMC"
_ZONE_CORE = core_namespace()


def _zone_public_id(instrument_id: str, interval: str, zone: dict[str, Any]) -> str:
    anchor = zone.get("anchor_time") or zone.get("anchorTime") or ""
    key = "%s|%s|%s|%s|%s" % (
        instrument_id,
        interval,
        zone.get("zone_type") or zone.get("type") or "SWING",
        anchor,
        ZONE_SOURCE,
    )
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "tradepulse:zone:" + key))


def _zone_row(
    instrument_id: str, interval: str, zone: dict[str, Any]
) -> dict[str, Any]:
    public_id = _zone_public_id(instrument_id, interval, zone)
    meta = dict(zone.get("meta") or {})
    meta["zoneKey"] = public_id
    meta["expiresIndex"] = zone.get("expires_index")
    return {
        "public_id": public_id,
        "instrument_id": instrument_id,
        "interval": interval,
        "zone_type": str(zone.get("zone_type") or zone.get("type") or "SWING").upper(),
        "direction": str(zone.get("direction") or "").upper(),
        "top": float(zone.get("top") or 0),
        "bottom": float(zone.get("bottom") or 0),
        "anchor_time": zone.get("anchor_time") or zone.get("anchorTime"),
        "confirmed_at": zone.get("confirmed_at") or zone.get("confirmedAt"),
        "status": str(zone.get("status") or "PROVISIONAL").upper(),
        "source": str(zone.get("source") or ZONE_SOURCE),
        "strength": float(zone.get("strength") or 0),
        "meta": meta,
        "anchor_index": zone.get("anchor_index"),
        "confirm_index": zone.get("confirm_index"),
        "expires_at": zone.get("expires_at"),
        "invalidated_at": zone.get("invalidated_at"),
    }


def _signal_zone_id(
    payload: dict[str, Any],
    zone_ids: dict[tuple[str, str], str],
    instrument_id: str,
    interval: str,
) -> str | None:
    zone_type = str(payload.get("zone_type") or "").upper()
    anchor = payload.get("zone_anchor_time") or payload.get("zoneAnchorTime")
    if not zone_type or not anchor:
        return None
    found = zone_ids.get((zone_type, str(anchor)))
    if found is not None:
        return found
    return _zone_public_id(
        instrument_id,
        interval,
        {"zone_type": zone_type, "anchor_time": anchor},
    )


def _attach_zone_payload(
    payload: dict[str, Any], zone_public_id: str | None
) -> dict[str, Any]:
    """把持久化区域 UUID 注入信号 payload（B17）：zone_id / zone_key / thesis.zone.zoneKey。"""
    if zone_public_id is None:
        return payload
    payload["zone_id"] = zone_public_id
    # 图表/前端统一用持久化 UUID 关联 zones；策略侧自然键保留在 zone_natural_key。
    payload.setdefault("zone_natural_key", payload.get("zone_key"))
    payload["zone_key"] = zone_public_id
    thesis = payload.get("thesis")
    if isinstance(thesis, dict):
        thesis_zone = thesis.get("zone")
        if isinstance(thesis_zone, dict):
            thesis_zone["zoneKey"] = zone_public_id
    return payload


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
            raise IndicatorReferenceError(str(name), len(by_name))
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
        "tick_size": ctx.get("tick_size"),
        "tickSize": ctx.get("tickSize"),
    }


def _record_evaluation(
    conn: psycopg.Connection,
    strategy_id: int,
    instrument_id: str,
    interval: str,
    open_time: datetime,
    result: str,
) -> None:
    """Best-effort 记录按策略评估事实；失败只告警，不影响评估/信号主路径。"""
    try:
        db.record_strategy_evaluation(
            conn, strategy_id, instrument_id, interval, open_time, result
        )
    except Exception as exc:  # noqa: BLE001 — diagnostic fact is best-effort
        logger.warning(
            "record_strategy_evaluation failed for strategy %s %s %s %s %s: %s",
            strategy_id,
            instrument_id,
            interval,
            open_time,
            result,
            exc,
        )
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001 — rollback is best-effort too
            pass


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

    bars = db.fetch_bars(conn, instrument_id, interval, window, up_to=event_ot)
    if not bars:
        logger.debug("skip candle: no bars for %s %s", instrument_id, interval)
        return None
    event_index = next(
        (i for i, b in enumerate(bars) if _open_times_equal(b["open_time"], event_ot)),
        None,
    )
    if event_index is None:
        logger.debug(
            "skip candle: open_time %s not in window for %s %s",
            event_ot,
            instrument_id,
            interval,
        )
        return None
    # 本地截断保证事件即末根：不依赖调用方遵守 up_to。事件之后的 bar 对本次
    # 决策属于未来数据，绝不能进入指标、区域、HTF 或 warmup 重放。
    bars = bars[: event_index + 1]
    current = bars[-1]
    # 前驱为截断后窗口的倒数第二根。up_to 只是取数优化，不是唯一防线：
    # 若调用方忽略 up_to 返回了未来 bar，上面的截断仍让事件成为末根。
    # 增量快路径只在策略已处理过同一前驱时成立；未知则重建。
    previous_open_time = bars[-2]["open_time"] if len(bars) >= 2 else None
    tick_size_text = db.tick_size_text(db.fetch_instrument_tick_size(conn, instrument_id))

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

    # 区域快照（B06-B16）：与平台策略同窗口/同参数；同一段 K 线重跑幂等。
    zone_ids: dict[tuple[str, str], str] = {}
    if strategies:
        zone_bars = bars[-ZONE_LOOKBACK:]
        zones = _ZONE_CORE["core_build_zones"](
            zone_bars, interval, ZONE_PIVOT_SIZE, ZONE_ATR_PERIOD, ZONE_MAX,
            tick_size=tick_size_text,
        )
        zone_rows = []
        for zone in zones:
            row = _zone_row(instrument_id, interval, zone)
            zone_rows.append(row)
            zone_ids[(row["zone_type"], str(row["anchor_time"]))] = row["public_id"]
        db.upsert_zones(conn, zone_rows)
        db.expire_stale_zones(conn, instrument_id, interval, event_ot)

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
        "tick_size": tick_size_text,
        "tickSize": tick_size_text,
    }

    signal_rows: list[dict[str, Any]] = []
    notify_payloads: list[dict[str, Any]] = []

    def _warmup_ctxs(strat: ActiveStrategy, owner_indicator_rows: list[dict[str, Any]]):
        """Lazy as-of ctx for every bar before the event (rebuild-only; no future data)."""
        for end in range(1, len(bars)):
            prefix = [dict(b) for b in bars[:end]]
            ctx: dict[str, Any] = {
                "instrument_id": instrument_id,
                "interval": interval,
                "bar": dict(prefix[-1]),
                "bars": prefix,
                "params": {},
                "htf_interval": htf_interval,
                "htf_bars": core_resample_bars(prefix, interval, htf_interval),
                "tick_size": tick_size_text,
                "tickSize": tick_size_text,
            }
            # 注入规则与事件 ctx 一致：属主存在指标行才注入（空列表也注入以便 KeyError 隔离）。
            if (strat.user_id or -1) in indicator_rows_by_user:
                ctx["indicator"] = make_indicator_fn(owner_indicator_rows, prefix)
            yield ctx

    for strat in strategies:
        strat_ctx = isolate_ctx(base_ctx)
        owner_indicator_rows = indicator_rows_by_user.get(strat.user_id or -1, [])
        fn = indicator_fns_by_user.get(strat.user_id or -1)
        if fn is not None:
            strat_ctx["indicator"] = fn
        try:
            out = run_on_bar_window(
                strat.source_text,
                strat_ctx,
                lambda strat=strat, rows=owner_indicator_rows: _warmup_ctxs(strat, rows),
                strategy_id=strat.strategy_id,
                timeout=timeout,
                previous_open_time=previous_open_time,
            )
        except Exception as exc:  # noqa: BLE001 — isolate untrusted strategy failures
            event_suffix = (
                f"（K 线 {event_ot.isoformat()} 的 {interval} 收盘事件，"
                f"标的 {instrument_id}）"
            )
            if isinstance(exc, IndicatorReferenceError):
                try:
                    statuses = db.fetch_indicator_statuses(conn, strat.user_id)
                except Exception:  # noqa: BLE001 — 说明查询失败不影响记错
                    statuses = None
                detail = exc.describe(statuses)
            else:
                detail = f"{type(exc).__name__}: {exc}"
            message = detail + event_suffix
            logger.warning(
                "strategy %s on_bar failed: %s",
                strat.strategy_id,
                message,
                exc_info=False,
            )
            became_error = db.bump_error(conn, strat.strategy_id, message)
            _record_evaluation(
                conn, strat.strategy_id, instrument_id, interval, event_ot, "ERROR"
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
        _record_evaluation(
            conn, strat.strategy_id, instrument_id, interval, event_ot, "SUCCESS"
        )

        if out is None:
            continue

        bar_time = _parse_open_time(current["open_time"])
        payload = dict(out["payload"])
        zone_public_id = _signal_zone_id(payload, zone_ids, instrument_id, interval)
        payload = _attach_zone_payload(payload, zone_public_id)
        signal_rows.append(
            {
                "strategy_id": strat.strategy_id,
                "instrument_id": instrument_id,
                "interval": interval,
                "side": out["side"],
                "strength": out["strength"],
                "bar_time": bar_time,
                "payload": payload,
                "runner_id": runner,
                "subscription_id": strat.subscription_id,
                "zone_public_id": zone_public_id,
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
        try:
            db.insert_signals(conn, signal_rows)
        except Exception:
            # on_bar 已推进活状态，但这一批信号没落库：把本事件产出了信号行的
            # 策略活状态标脏，重试同一事件时重建并重算，而不是命中同时间早退。
            for strategy_id in {row["strategy_id"] for row in signal_rows}:
                invalidate_live_state(strategy_id, instrument_id, interval)
            raise
        try:
            db.notify_signal_created(conn, notify_payloads)
        except Exception as exc:  # noqa: BLE001
            logger.warning("signal_created notify failed: %s", exc)

    return len(signal_rows)
