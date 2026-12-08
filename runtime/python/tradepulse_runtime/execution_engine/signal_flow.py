"""Signal → PAPER intention order (NEW) for execution_engine."""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from tradepulse_runtime.execution_engine import db, risk_api
from tradepulse_runtime.execution_engine.db import RiskStatesUnavailable
from tradepulse_runtime.execution_engine.signal_route import (
    ROUTE_LEGACY,
    signal_execution_route,
)

logger = logging.getLogger(__name__)

BOOK_ORDER_QTY = Decimal("1")

# Warn once when the risk_states table is missing (V31 migration not applied)
_RISK_TABLE_WARNED = False

# --- Risk-limit evaluation gate -------------------------------------------
# Signals without a matching order are re-swept every poll (~2s) for a full
# hour, so every blocked/unavailable verdict must be cached per client_order_id
# to avoid hammering the risk API thousands of times per signal.
_RISK_RECHECK_DEFAULT_SEC = 60.0
# client_order_id -> (monotonic time of the verdict, short reason)
_RISK_SKIP_CACHE: dict[str, tuple[float, str]] = {}
# category ("not_configured" / "unavailable") -> last error-log monotonic time;
# keeps the loud logger.error to one per recheck window, globally.
_RISK_ERROR_LOGGED: dict[str, float] = {}
# client_order_id -> monotonic time of the last kill-switch/cooldown info log.
# LOG THROTTLING ONLY: the risk-state DB check itself still runs on every
# sweep and the signal is still skipped every time, so a RESET recovers order
# placement on the very next round (blocked signals leave no order row and
# would otherwise re-log ~every poll for a full hour).
_RISK_BLOCK_LOGGED: dict[str, float] = {}
_RISK_CACHE_LIMIT = 4096


def _now() -> float:
    return time.monotonic()


def _risk_recheck_sec() -> float:
    raw = os.environ.get("TRADEPULSE_RISK_RECHECK_SEC", "").strip()
    if not raw:
        return _RISK_RECHECK_DEFAULT_SEC
    try:
        value = float(raw)
    except ValueError:
        return _RISK_RECHECK_DEFAULT_SEC
    return value if value >= 0 else _RISK_RECHECK_DEFAULT_SEC


def _failed_checks_summary(result: dict[str, Any]) -> str:
    """Failed checks as "code detail" strings, joined with "；"."""
    parts: list[str] = []
    for check in result.get("checks") or []:
        if isinstance(check, dict) and check.get("pass") is False:
            parts.append(f"{check.get('code')} {check.get('detail') or ''}".strip())
    return "；".join(parts)


def _not_configured_message() -> str:
    message = (
        "risk evaluation not configured: signal order placement is paused — "
        f"set {risk_api.TOKEN_ENV_VAR}"
    )
    current_base = risk_api.base_url()
    if current_base.rstrip("/") != risk_api.DEFAULT_BASE_URL.rstrip("/"):
        message += f" and {risk_api.BASE_URL_ENV_VAR} (current: {current_base})"
    return message


def _log_unavailable_once(category: str, message: str) -> None:
    """logger.error at most once per recheck window per category; else debug."""
    now = _now()
    last = _RISK_ERROR_LOGGED.get(category)
    if last is not None and (now - last) < _risk_recheck_sec():
        logger.debug("%s", message)
        return
    _RISK_ERROR_LOGGED[category] = now
    logger.error("%s", message)


def _log_risk_block_once(key: str, message: str) -> None:
    """Kill-switch/cooldown skip log: one info per signal per recheck window.

    Pure log throttling — the caller still performs the risk-state DB check on
    every sweep and skips identically; later sweeps within the window log
    debug instead of info.
    """
    now = _now()
    last = _RISK_BLOCK_LOGGED.get(key)
    if last is not None and (now - last) < _risk_recheck_sec():
        logger.debug("%s", message)
        return
    _RISK_BLOCK_LOGGED[key] = now
    logger.info("%s", message)


def _risk_gate(
    *,
    signal_id: Any,
    account_id: int,
    instrument_id: str,
    side: str,
    qty: Decimal,
    price: Decimal,
    coid: str,
    strategy_id: int | None = None,
    mode: str | None = None,
    interval: str | None = None,
) -> bool:
    """
    Risk-limit gate before order creation: True iff the order may be created.

    ``strategy_id`` / ``mode`` / ``interval`` are passed through to the risk
    API as context fields (client_order_id comes from ``coid``); they never
    change the gate's verdict or control flow.

    Fail-closed: an "allowed=false" verdict or any evaluation failure (missing
    token, transport error, timeout, bad response) blocks the order and leaves
    the signal untouched. Never raises — the drain loop must neither roll back
    nor retry early. Verdicts are cached per client_order_id for
    TRADEPULSE_RISK_RECHECK_SEC so a blocked signal costs at most one API call
    per window (the signal is re-swept every poll for an hour).
    """
    try:
        now = _now()
        if len(_RISK_SKIP_CACHE) > _RISK_CACHE_LIMIT:
            cutoff = now - _risk_recheck_sec()
            stale = [k for k, (t, _reason) in _RISK_SKIP_CACHE.items() if t < cutoff]
            for key in stale:
                del _RISK_SKIP_CACHE[key]
        cached = _RISK_SKIP_CACHE.get(coid)
        if cached is not None and (now - cached[0]) < _risk_recheck_sec():
            logger.debug(
                "skip signal id=%s: risk gate throttled client_order_id=%s (%s)",
                signal_id,
                coid,
                cached[1],
            )
            return False

        try:
            result = risk_api.evaluate_order(
                account_id=account_id,
                instrument_id=instrument_id,
                side=side,
                qty=qty,
                price=price,
                source="SIGNAL",
                client_order_id=coid,
                strategy_id=strategy_id,
                mode=mode,
                interval=interval,
            )
        except risk_api.RiskApiUnavailable as ex:
            reason = str(ex) or type(ex).__name__
            _RISK_SKIP_CACHE[coid] = (now, reason)
            if getattr(ex, "not_configured", False):
                _log_unavailable_once("not_configured", _not_configured_message())
            else:
                _log_unavailable_once(
                    "unavailable",
                    "risk evaluation unavailable (%s); signal order placement is "
                    "paused (risk API: %s)"
                    % (reason, risk_api.base_url()),
                )
            return False

        if result.get("allowed") is True:
            _RISK_SKIP_CACHE.pop(coid, None)
            return True

        summary = _failed_checks_summary(result) or "allowed=false"
        _RISK_SKIP_CACHE[coid] = (now, summary)
        logger.warning(
            "skip signal id=%s: blocked by risk limits client_order_id=%s: %s",
            signal_id,
            coid,
            summary,
        )
        return False
    except Exception:  # noqa: BLE001 — the gate itself must never break the flow
        logger.exception("risk gate crashed; blocking signal id=%s", signal_id)
        return False


def _risk_block_reason(conn: Any, account_id: int) -> str | None:
    """
    Why this account may not trade right now (kill-switch / cooldown), or None.

    Reads account-level risk state (risk_states, migration V31). A missing
    risk_states table (migration not applied) is treated as "not tripped",
    with a single warning instead of one per signal.
    """
    global _RISK_TABLE_WARNED
    try:
        state = db.load_risk_block(conn, int(account_id))
    except RiskStatesUnavailable:
        if not _RISK_TABLE_WARNED:
            _RISK_TABLE_WARNED = True
            logger.warning(
                "risk_states table missing (migration V31 not applied); "
                "kill-switch/cooldown checks are disabled"
            )
        return None
    if state is None:
        return None
    if state.get("kill_triggered_at") is not None:
        return f"kill-switch triggered at {state['kill_triggered_at']}"
    if state.get("cooldown_until") is not None:
        return f"cooldown until {state['cooldown_until']}"
    return None


def iso_z(bar_time: datetime) -> str:
    """UTC ISO-8601 with ``Z``, second precision (fits orders.client_order_id VARCHAR(64))."""
    if bar_time.tzinfo is None:
        bar_time = bar_time.replace(tzinfo=timezone.utc)
    return bar_time.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def make_client_order_id(strategy_public_id: str | UUID, bar_time: datetime) -> str:
    return f"sig:{strategy_public_id}:{iso_z(bar_time)}"


# Alias used by tests / brief
client_order_id = make_client_order_id


def parse_execution_json(raw: Any) -> dict[str, Any]:
    """Normalize strategies.execution_json to a dict. Invalid → empty (treated as OFF)."""
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8")
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def parse_qty(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    try:
        qty = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError, AttributeError):
        return None
    if qty <= 0:
        return None
    return qty


def handle_signal(conn: Any, signal_row: dict[str, Any]) -> None:
    """
    Build a NEW PAPER/LIVE order from a signal, or skip with a log.

    Idempotent via ``client_order_id`` UNIQUE + ON CONFLICT DO NOTHING.
    """
    if signal_execution_route() != ROUTE_LEGACY:
        # 需求 §15.3 / D7：默认路由 plan 下，「信号 → 仓位计算 → 计划 → 自动执行」
        # 的下单链路在 Java 后端实现（按信号游标轮询，复用仓位计算器与 autoExecute）。
        # 这里在任何数据库读取之前直接返回：不建单、不调风控 API，避免同一信号在
        # 旧链路（sig: 固定数量单）与新链路（plan- 计算数量单）各出一笔单。
        # legacy 仅为回滚 / 兼容旧行为保留。
        logger.info(
            "skip signal id=%s: signal execution route=plan "
            "(ordering handled by backend plan chain)",
            signal_row.get("id"),
        )
        return

    strategy_id = signal_row.get("strategy_id")
    if strategy_id is None:
        logger.info("skip signal id=%s: no strategy_id", signal_row.get("id"))
        return

    strategy = db.load_strategy(conn, int(strategy_id))
    if strategy is None:
        logger.info("skip signal id=%s: strategy %s not found", signal_row.get("id"), strategy_id)
        return
    if str(strategy["status"]).upper() != "ACTIVE":
        logger.info(
            "skip signal id=%s: strategy %s status=%s",
            signal_row.get("id"),
            strategy_id,
            strategy["status"],
        )
        return

    subscription = None
    subscription_id = signal_row.get("subscription_id")
    if subscription_id is not None:
        subscription = db.load_subscription(conn, int(subscription_id))
        if subscription is None:
            logger.info(
                "skip signal id=%s: subscription %s not found",
                signal_row.get("id"),
                subscription_id,
            )
            return
        exec_cfg = parse_execution_json(subscription.get("execution_json"))
    else:
        exec_cfg = parse_execution_json(strategy.get("execution_json"))
    mode = str(exec_cfg.get("mode") or "OFF").upper()
    if mode == "OFF":
        logger.info("skip signal id=%s: execution mode OFF", signal_row.get("id"))
        return
    if mode == "LIVE":
        live_on = _live_trading_enabled()
        if not live_on:
            logger.info(
                "skip signal id=%s: LIVE mode gated (set TRADEPULSE_LIVE_TRADING=1)",
                signal_row.get("id"),
            )
            return
    elif mode != "PAPER":
        logger.info("skip signal id=%s: unsupported mode=%s", signal_row.get("id"), mode)
        return

    account_public_id = exec_cfg.get("accountPublicId")
    qty = parse_qty(exec_cfg.get("qty"))
    if not account_public_id or qty is None:
        logger.info(
            "skip signal id=%s: bad PAPER config accountPublicId=%r qty=%r",
            signal_row.get("id"),
            account_public_id,
            exec_cfg.get("qty"),
        )
        return

    account = db.load_account_by_public_id(conn, str(account_public_id))
    if account is None:
        logger.info(
            "skip signal id=%s: account %s not found",
            signal_row.get("id"),
            account_public_id,
        )
        return
    if int(account["user_id"]) != int(strategy["user_id"]):
        logger.info(
            "skip signal id=%s: account owner mismatch strategy_user=%s account_user=%s",
            signal_row.get("id"),
            strategy["user_id"],
            account["user_id"],
        )
        return
    if str(account["asset_class"]) != str(strategy["asset_class"]):
        logger.info(
            "skip signal id=%s: assetClass mismatch strategy=%s account=%s",
            signal_row.get("id"),
            strategy["asset_class"],
            account["asset_class"],
        )
        return
    if mode == "LIVE":
        if str(account.get("asset_class", "")).upper() != "CRYPTO":
            logger.info(
                "skip signal id=%s: LIVE requires CRYPTO account (got %s)",
                signal_row.get("id"),
                account.get("asset_class"),
            )
            return
    elif str(account.get("mode", "")).upper() != "PAPER":
        logger.info(
            "skip signal id=%s: account mode=%s (need PAPER)",
            signal_row.get("id"),
            account.get("mode"),
        )
        return

    # client_order_id only depends on the strategy/subscription publicId and
    # bar_time (both available here), so compute it before the risk gates:
    # the kill-switch skip log is throttled per client_order_id below.
    bar_time = signal_row["bar_time"]
    coid_key = (
        subscription["public_id"]
        if subscription is not None
        else strategy["public_id"]
    )
    coid = (
        make_client_order_id(coid_key, bar_time)
        if isinstance(bar_time, datetime)
        else None
    )

    reason = _risk_block_reason(conn, int(account["id"]))
    if reason is not None:
        _log_risk_block_once(
            coid or f"{coid_key}",
            "skip signal id=%s: account %s risk-blocked (%s)"
            % (signal_row.get("id"), account["id"], reason),
        )
        return

    connection_id = None
    if mode == "LIVE":
        connection_public_id = exec_cfg.get("connectionPublicId")
        if not connection_public_id:
            logger.info(
                "skip signal id=%s: LIVE missing connectionPublicId",
                signal_row.get("id"),
            )
            return
        connection = db.load_connection_by_public_id(conn, str(connection_public_id))
        if connection is None:
            logger.info(
                "skip signal id=%s: connection %s not found",
                signal_row.get("id"),
                connection_public_id,
            )
            return
        if int(connection["user_id"]) != int(strategy["user_id"]):
            logger.info(
                "skip signal id=%s: connection owner mismatch",
                signal_row.get("id"),
            )
            return
        if str(connection.get("status", "")).upper() != "ACTIVE":
            logger.info(
                "skip signal id=%s: connection status=%s (need ACTIVE)",
                signal_row.get("id"),
                connection.get("status"),
            )
            return
        connection_id = int(connection["id"])

    instrument_id = str(signal_row["instrument_id"])
    interval = str(signal_row["interval"])
    bar_time = signal_row["bar_time"]
    if not isinstance(bar_time, datetime):
        logger.info("skip signal id=%s: bad bar_time=%r", signal_row.get("id"), bar_time)
        return

    close = db.load_candle_close(conn, instrument_id, interval, bar_time)
    if close is None:
        logger.info(
            "skip signal id=%s: missing candle close %s %s %s",
            signal_row.get("id"),
            instrument_id,
            interval,
            iso_z(bar_time),
        )
        return

    side = str(signal_row["side"]).upper()
    if side not in ("BUY", "SELL"):
        logger.info("skip signal id=%s: unsupported side=%s", signal_row.get("id"), side)
        return

    if not _risk_gate(
        signal_id=signal_row.get("id"),
        account_id=int(account["id"]),
        instrument_id=instrument_id,
        side=side,
        qty=qty,
        price=close,
        coid=coid,
        strategy_id=strategy["id"],
        mode=mode,
        interval=interval,
    ):
        return
    inserted = db.insert_signal_order(
        conn,
        account_id=int(account["id"]),
        instrument_id=instrument_id,
        side=side,
        quantity=qty,
        price=close,
        strategy_id=int(strategy_id),
        client_order_id=coid,
        mode=mode,
        connection_id=connection_id,
    )
    if inserted:
        logger.info(
            "signal id=%s → order NEW %s client_order_id=%s qty=%s price=%s",
            signal_row.get("id"),
            mode,
            coid,
            qty,
            close,
        )
    else:
        logger.debug(
            "signal id=%s: order already exists client_order_id=%s",
            signal_row.get("id"),
            coid,
        )


def handle_book_signal(conn: Any, signal_row: dict[str, Any]) -> None:
    """
    Build a NEW PAPER/LIVE order from a fusion (book) signal, or skip.

    Idempotent via ``client_order_id`` UNIQUE + ON CONFLICT DO NOTHING.
    """
    if signal_execution_route() != ROUTE_LEGACY:
        # 需求 §15.3 / D7：默认路由 plan 下，融合（book）信号的下单同样由后端
        # 计划链路处理；在任何数据库读取之前直接返回，避免与旧链路重复建单。
        # legacy 仅为回滚 / 兼容旧行为保留。
        logger.info(
            "skip book signal id=%s: signal execution route=plan "
            "(ordering handled by backend plan chain)",
            signal_row.get("id"),
        )
        return

    book_id = signal_row.get("book_id")
    if book_id is None:
        logger.info("skip book signal id=%s: no book_id", signal_row.get("id"))
        return

    book = db.load_book(conn, int(book_id))
    if book is None:
        logger.info("skip book signal id=%s: book %s not found", signal_row.get("id"), book_id)
        return
    if not book.get("execution_enabled"):
        logger.info("skip book signal id=%s: execution_enabled=false", signal_row.get("id"))
        return

    account_id = book.get("account_id")
    if account_id is None:
        logger.info("skip book signal id=%s: book has no account_id", signal_row.get("id"))
        return

    mode = str(book.get("execution_mode") or "PAPER").upper()
    if mode == "LIVE":
        if not _live_trading_enabled():
            logger.info(
                "skip book signal id=%s: LIVE mode gated (set TRADEPULSE_LIVE_TRADING=1)",
                signal_row.get("id"),
            )
            return
    elif mode != "PAPER":
        logger.info("skip book signal id=%s: unsupported mode=%s", signal_row.get("id"), mode)
        return

    account = db.load_account(conn, int(account_id))
    if account is None:
        logger.info(
            "skip book signal id=%s: account %s not found",
            signal_row.get("id"),
            account_id,
        )
        return
    if int(account["user_id"]) != int(book["user_id"]):
        logger.info(
            "skip book signal id=%s: account owner mismatch book_user=%s account_user=%s",
            signal_row.get("id"),
            book["user_id"],
            account["user_id"],
        )
        return
    if str(account["asset_class"]) != str(book["asset_class"]):
        logger.info(
            "skip book signal id=%s: assetClass mismatch book=%s account=%s",
            signal_row.get("id"),
            book["asset_class"],
            account["asset_class"],
        )
        return
    if mode == "LIVE":
        if str(account.get("asset_class", "")).upper() != "CRYPTO":
            logger.info(
                "skip book signal id=%s: LIVE requires CRYPTO account (got %s)",
                signal_row.get("id"),
                account.get("asset_class"),
            )
            return
    elif str(account.get("mode", "")).upper() != "PAPER":
        logger.info(
            "skip book signal id=%s: account mode=%s (need PAPER)",
            signal_row.get("id"),
            account.get("mode"),
        )
        return

    # client_order_id only depends on the book publicId and bar_time (both
    # available here), so compute it before the risk gates: the kill-switch
    # skip log is throttled per client_order_id below.
    bar_time = signal_row["bar_time"]
    coid = (
        make_client_order_id(book["public_id"], bar_time)
        if isinstance(bar_time, datetime)
        else None
    )

    reason = _risk_block_reason(conn, int(account["id"]))
    if reason is not None:
        _log_risk_block_once(
            coid or f"{book['public_id']}",
            "skip book signal id=%s: account %s risk-blocked (%s)"
            % (signal_row.get("id"), account["id"], reason),
        )
        return

    connection_id = None
    if mode == "LIVE":
        raw_connection_id = book.get("connection_id")
        if raw_connection_id is None:
            logger.info("skip book signal id=%s: LIVE missing connection_id", signal_row.get("id"))
            return
        connection = db.load_connection(conn, int(raw_connection_id))
        if connection is None:
            logger.info(
                "skip book signal id=%s: connection %s not found",
                signal_row.get("id"),
                raw_connection_id,
            )
            return
        if int(connection["user_id"]) != int(book["user_id"]):
            logger.info("skip book signal id=%s: connection owner mismatch", signal_row.get("id"))
            return
        if str(connection.get("status", "")).upper() != "ACTIVE":
            logger.info(
                "skip book signal id=%s: connection status=%s (need ACTIVE)",
                signal_row.get("id"),
                connection.get("status"),
            )
            return
        connection_id = int(connection["id"])

    instrument_id = str(signal_row["instrument_id"])
    interval = str(signal_row["interval"])
    bar_time = signal_row["bar_time"]
    if not isinstance(bar_time, datetime):
        logger.info("skip book signal id=%s: bad bar_time=%r", signal_row.get("id"), bar_time)
        return

    close = db.load_candle_close(conn, instrument_id, interval, bar_time)
    if close is None:
        logger.info(
            "skip book signal id=%s: missing candle close %s %s %s",
            signal_row.get("id"),
            instrument_id,
            interval,
            iso_z(bar_time),
        )
        return

    side = str(signal_row["side"]).upper()
    if side not in ("BUY", "SELL"):
        logger.info("skip book signal id=%s: unsupported side=%s", signal_row.get("id"), side)
        return

    if not _risk_gate(
        signal_id=signal_row.get("id"),
        account_id=int(account["id"]),
        instrument_id=instrument_id,
        side=side,
        qty=BOOK_ORDER_QTY,
        price=close,
        coid=coid,
        strategy_id=None,
        mode=mode,
        interval=interval,
    ):
        return
    inserted = db.insert_signal_order(
        conn,
        account_id=int(account["id"]),
        instrument_id=instrument_id,
        side=side,
        quantity=BOOK_ORDER_QTY,
        price=close,
        strategy_id=None,
        book_id=int(book_id),
        client_order_id=coid,
        mode=mode,
        connection_id=connection_id,
    )
    if inserted:
        logger.info(
            "book signal id=%s → order NEW %s client_order_id=%s qty=%s price=%s",
            signal_row.get("id"),
            mode,
            coid,
            BOOK_ORDER_QTY,
            close,
        )
    else:
        logger.debug(
            "book signal id=%s: order already exists client_order_id=%s",
            signal_row.get("id"),
            coid,
        )


def drain_book_signals(conn: Any, *, lookback: str = "1 hour") -> int:
    """Sweep recent fusion signals for subscribed books; return handled count."""
    if signal_execution_route() != ROUTE_LEGACY:
        # plan 路由下融合信号下单由后端计划链路处理：handle_book_signal 全部
        # 短路，这里也不再每轮空扫「未处理融合信号」。
        return 0
    pending = db.list_recent_unprocessed_book_signals(conn, lookback=lookback)
    for sig in pending:
        try:
            handle_book_signal(conn, sig)
        except Exception:  # noqa: BLE001
            logger.exception("handle_book_signal failed for signal id=%s", sig.get("id"))
            conn.rollback()
    return len(pending)


def _live_trading_enabled() -> bool:
    return os.environ.get("TRADEPULSE_LIVE_TRADING", "").strip() in ("1", "true", "TRUE")


def drain_signals(conn: Any, *, lookback: str = "1 hour") -> int:
    """Sweep recent signals without a matching order; return handled count."""
    if signal_execution_route() != ROUTE_LEGACY:
        # plan 路由下信号下单由后端计划链路处理：handle_signal 全部短路，
        # 这里也不再每轮空扫「未处理信号」（OFF 的信号同样会被反复扫到）。
        return 0
    pending = db.list_recent_unprocessed_signals(conn, lookback=lookback)
    for sig in pending:
        try:
            handle_signal(conn, sig)
        except Exception:  # noqa: BLE001
            logger.exception("handle_signal failed for signal id=%s", sig.get("id"))
            conn.rollback()
    return len(pending)
