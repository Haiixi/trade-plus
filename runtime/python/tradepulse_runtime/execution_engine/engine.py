"""Process a single claimed PAPER or LIVE order."""

from __future__ import annotations

import logging
import time
from decimal import Decimal
from typing import Any

from tradepulse_runtime.execution_engine import (
    db,
    live_broker,
    matching,
    real_execution,
    secrets_crypto,
)
from tradepulse_runtime.execution_engine import risk as risk_mod

logger = logging.getLogger(__name__)

# V58/V59 保证金表结构的进程内缓存：确认就绪后一直有效；未就绪时每 60 秒
# 重新探测一次，这样后端跑完迁移后引擎无需重启即可切到保证金路径。
_SCHEMA_READY_TTL_SEC = 60.0
_schema_cache: dict[str, Any] = {
    "known": False,
    "ready": False,
    "checked_at": 0.0,
}

# 带交易归属的 PAPER 订单因 V66 未确认而等待时，按订单限频记一条日志，
# 避免同一订单在每次 claim 后重复刷屏；确认可写后该订单正常成交。
_trade_scope_wait_logged: set[int] = set()


def _reset_trade_scope_wait_log() -> None:
    """Drop the per-order wait log markers (tests only)."""
    _trade_scope_wait_logged.clear()


def _reset_margin_schema_cache() -> None:
    """Drop the cached probe result (tests only)."""
    _schema_cache["known"] = False
    _schema_cache["ready"] = False
    _schema_cache["checked_at"] = 0.0


def _margin_schema_ready(conn: Any) -> bool:
    if _schema_cache["known"] and _schema_cache["ready"]:
        return True
    now = time.monotonic()
    if (
        _schema_cache["known"]
        and not _schema_cache["ready"]
        and now - _schema_cache["checked_at"] < _SCHEMA_READY_TTL_SEC
    ):
        return False

    ready = db.margin_schema_ready(conn)
    previous = _schema_cache["ready"] if _schema_cache["known"] else None
    _schema_cache.update(known=True, ready=ready, checked_at=now)
    if ready and previous is not True:
        logger.info("margin schema ready: switching PAPER matching to margin path")
    elif not ready and previous is not False:
        logger.info(
            "margin schema not ready: PAPER matching stays on spot path (re-probe in %ss)",
            int(_SCHEMA_READY_TTL_SEC),
        )
    return ready


def _probe_margin_schema(conn: Any) -> bool:
    """Probe with the cache; probe errors mean "not ready" (spot path)."""
    try:
        return _margin_schema_ready(conn)
    except Exception:  # noqa: BLE001
        # A probe we cannot run must not break the pre-migration spot path;
        # the result is cached as not-ready and re-probed after the TTL.
        logger.warning("margin schema probe failed; treating schema as not ready", exc_info=True)
        _schema_cache.update(known=True, ready=False, checked_at=time.monotonic())
        return False


def process_order(conn: Any, order: dict[str, Any]) -> None:
    mode = str(order.get("mode") or "PAPER").upper()
    order_type = str(order.get("order_type") or "MARKET").upper()
    venue = str(order.get("venue") or "").upper()
    if venue == "DEEPCOIN":
        # 第 20 轮（AC-6）：Deepcoin 永续走真实执行路径（含 LIMIT；由真实路径
        # 自己校验限价/规格/开关）。原「LIMIT+LIVE 一律拒绝」只对非 DEEPCOIN 保留。
        real_execution.process_real_order(conn, order)
        return
    if order_type == "LIMIT" and mode == "LIVE":
        db.reject_order(conn, int(order["id"]), "LIMIT_LIVE_NOT_ENABLED")
        conn.commit()
        logger.info("order %s REJECTED: LIMIT_LIVE_NOT_ENABLED", order["id"])
        return
    if mode == "LIVE":
        process_live_order(conn, order)
        return
    _process_paper_order(conn, order)


def _match_side(
    side: str,
    cash: Decimal,
    pos_qty: Decimal,
    pos_avg: Decimal,
    qty: Decimal,
    price: Decimal,
    asset_class: str,
) -> matching.MatchResult:
    if side == "BUY":
        return matching.apply_buy(
            cash, pos_qty, pos_avg, qty, price, asset_class=asset_class
        )
    if side == "SELL":
        return matching.apply_sell(
            cash, pos_qty, pos_avg, qty, price, asset_class=asset_class
        )
    return None, f"unsupported side: {side}"


def _execute_spot_paper_fill(
    conn: Any,
    order: dict[str, Any],
    *,
    order_id: int,
    account_id: int,
    instrument_id: str,
    side: str,
    qty: Decimal,
    price: Decimal,
    asset_class: str,
    allocation_id: int | None,
    trade_task_id: int | None = None,
) -> None:
    """Pre-V58 compatibility path: unchanged spot bookkeeping.

    The position delete scope bug (unqualified account+instrument delete) is
    fixed inside ``db.apply_fill``; everything else matches the old flow.
    When V66 ``positions.trade_task_id`` exists the spot load/write is scoped
    to the order's trade task, so it cannot touch other trades' shares.

    F-42: take the account-level advisory gate before ``load_account_position``
    acquires FOR UPDATE row locks on accounts/positions; ``db.apply_fill``
    re-enters the same account gate later in this transaction (idempotent).
    """
    db.lock_execution_accounts(conn, [account_id])
    cash, pos_qty, pos_avg = db.load_account_position(
        conn,
        account_id,
        instrument_id,
        allocation_id,
        trade_task_id=trade_task_id,
    )
    new_state, reason = _match_side(
        side, cash, pos_qty, pos_avg, qty, price, asset_class
    )
    if reason:
        db.reject_order(conn, order_id, reason)
        conn.commit()
        logger.info("order %s REJECTED: %s", order_id, reason)
        return

    assert new_state is not None
    raw_strategy_id = order.get("strategy_id")
    fill_strategy_id = int(raw_strategy_id) if raw_strategy_id is not None else None
    db.apply_fill(
        conn,
        order_id,
        account_id,
        instrument_id,
        qty,
        price,
        new_state.cash,
        new_state.position.quantity,
        new_state.position.avg_price,
        strategy_id=fill_strategy_id,
        allocation_id=allocation_id,
        trade_task_id=trade_task_id,
    )
    conn.commit()
    logger.info(
        "order %s FILLED %s %s @ %s cash=%s",
        order_id,
        side,
        qty,
        price,
        new_state.cash,
    )


def _execute_margin_paper_fill(
    conn: Any,
    order: dict[str, Any],
    *,
    order_id: int,
    account_id: int,
    instrument_id: str,
    side: str,
    qty: Decimal,
    price: Decimal,
    asset_class: str,
    allocation_id: int | None,
) -> None:
    """V58/V59 margin path: direction/effect semantics + isolated margin.

    F-42: take the account-level advisory gate before the first business SQL
    and before ``load_margin_position`` row locks; ``db.apply_margin_fill``
    re-enters the same account gate later in this transaction (idempotent).
    """
    db.lock_execution_accounts(conn, [account_id])
    fields = db.load_margin_fields(conn, order_id)
    intent, reason = matching.resolve_intent(
        side,
        fields.get("direction"),
        fields.get("position_effect"),
        fields.get("leverage"),
        asset_class,
    )
    if reason or intent is None:
        db.reject_order(conn, order_id, reason or "side does not match direction")
        conn.commit()
        logger.info("order %s REJECTED: %s", order_id, reason)
        return

    _, direction, position_effect, leverage = intent
    raw_trade_task_id = fields.get("trade_task_id")
    fill_trade_task_id = (
        int(raw_trade_task_id) if raw_trade_task_id is not None else None
    )
    cash, position = db.load_margin_position(
        conn,
        account_id,
        instrument_id,
        allocation_id,
        direction,
        trade_task_id=fill_trade_task_id,
    )
    if position_effect == "OPEN":
        new_state, reason = matching.apply_open(
            cash, position, direction, leverage, qty, price, asset_class=asset_class
        )
    else:
        new_state, reason = matching.apply_close(
            cash, position, direction, qty, price, asset_class=asset_class
        )
    if reason:
        db.reject_order(conn, order_id, reason)
        conn.commit()
        logger.info("order %s REJECTED: %s", order_id, reason)
        return

    assert new_state is not None
    order_margin: Decimal | None = None
    if position_effect == "OPEN":
        order_margin = new_state.position.margin - matching.position_margin(position)
    raw_strategy_id = order.get("strategy_id")
    fill_strategy_id = int(raw_strategy_id) if raw_strategy_id is not None else None
    db.apply_margin_fill(
        conn,
        order_id,
        account_id,
        instrument_id,
        qty,
        price,
        new_state.cash,
        new_state.position,
        direction=direction,
        position_effect=position_effect,
        leverage=leverage,
        order_margin=order_margin,
        strategy_id=fill_strategy_id,
        allocation_id=allocation_id,
        trade_task_id=fill_trade_task_id,
    )
    conn.commit()
    logger.info(
        "order %s FILLED %s %s %s @ %s leverage=%s margin=%s cash=%s",
        order_id,
        position_effect,
        direction,
        qty,
        price,
        leverage,
        new_state.position.margin,
        new_state.cash,
    )


def _process_paper_order(conn: Any, order: dict[str, Any]) -> None:
    order_id = int(order["id"])
    account_id = int(order["account_id"])
    instrument_id = str(order["instrument_id"])
    side = str(order["side"]).upper()
    qty = Decimal(str(order["quantity"]))
    order_type = str(order.get("order_type") or "MARKET").upper()
    asset_class = str(
        order.get("instrument_asset_class") or order.get("account_asset_class")
    )
    allocation_id = order.get("allocation_id")

    try:
        if order_type == "LIMIT":
            raw_limit = order.get("limit_price")
            if raw_limit is None:
                db.reject_order(conn, order_id, "limit_price is required")
                conn.commit()
                logger.info("order %s REJECTED: limit_price is required", order_id)
                return
            limit_price = Decimal(str(raw_limit))
            close = db.load_latest_candle_close(conn, instrument_id)
            if close is None or not matching.limit_should_fill(side, close, limit_price):
                db.revert_to_new(conn, order_id)
                conn.commit()
                logger.info(
                    "order %s LIMIT not triggered close=%s limit=%s",
                    order_id,
                    close,
                    limit_price,
                )
                return
            price = close
        else:
            price = Decimal(str(order["price"]))

        if _probe_margin_schema(conn):
            _execute_margin_paper_fill(
                conn,
                order,
                order_id=order_id,
                account_id=account_id,
                instrument_id=instrument_id,
                side=side,
                qty=qty,
                price=price,
                asset_class=asset_class,
                allocation_id=allocation_id,
            )
        else:
            # F-42: take the account gate before load_order_trade_task_id /
            # load_account_position business SQL and row locks; the inner
            # helper and db.apply_fill re-enter the same account gate.
            db.lock_execution_accounts(conn, [account_id])
            _execute_spot_paper_fill(
                conn,
                order,
                order_id=order_id,
                account_id=account_id,
                instrument_id=instrument_id,
                side=side,
                qty=qty,
                price=price,
                asset_class=asset_class,
                allocation_id=allocation_id,
                trade_task_id=db.load_order_trade_task_id(conn, order_id),
            )
    except db.TradeScopeSchemaNotReady:
        # V66 未确认可写：带交易归属的成交绝不回退旧四键。回滚本次事务，
        # 订单保持 NEW 等待下一次认领；确认可写后重试只写本交易份额。
        conn.rollback()
        if order_id not in _trade_scope_wait_logged:
            _trade_scope_wait_logged.add(order_id)
            logger.warning(
                "order %s waiting: positions.trade_task_id schema not confirmed; "
                "order stays NEW for retry",
                order_id,
            )
        return
    except Exception:
        conn.rollback()
        raise


def apply_live_fill(
    conn: Any,
    order: dict[str, Any],
    fill: live_broker.MarketFill,
    *,
    venue: str = "BINANCE",
) -> None:
    order_id = int(order["id"])
    account_id = int(order["account_id"])
    instrument_id = str(order["instrument_id"])
    side = str(order["side"]).upper()
    asset_class = str(
        order.get("instrument_asset_class") or order.get("account_asset_class") or "CRYPTO"
    )
    allocation_id = order.get("allocation_id")
    trade_task_id = order.get("trade_task_id")
    # F-42: LIVE spot fills also update accounts.cash; take the account gate
    # before the first business SQL / load_account_position FOR UPDATE lock.
    # db.apply_fill re-enters the same account gate later (idempotent).
    db.lock_execution_accounts(conn, [account_id])
    if trade_task_id is None:
        trade_task_id = db.load_order_trade_task_id(conn, order_id)
    cash, pos_qty, pos_avg = db.load_account_position(
        conn,
        account_id,
        instrument_id,
        allocation_id,
        trade_task_id=trade_task_id,
    )
    new_state, reason = _match_side(
        side, cash, pos_qty, pos_avg, fill.fill_qty, fill.fill_price, asset_class
    )
    if reason or new_state is None:
        logger.warning(
            "order %s live fill bookkeeping warning: %s; applying exchange fill anyway",
            order_id,
            reason,
        )
        if side == "BUY":
            cost = fill.fill_qty * fill.fill_price
            new_cash = cash - cost
            if pos_qty > 0:
                new_qty = pos_qty + fill.fill_qty
                new_avg = (pos_qty * pos_avg + fill.fill_qty * fill.fill_price) / new_qty
            else:
                new_qty = fill.fill_qty
                new_avg = fill.fill_price
        else:
            new_cash = cash + fill.fill_qty * fill.fill_price
            new_qty = pos_qty - fill.fill_qty
            new_avg = pos_avg if new_qty > 0 else Decimal("0")
        new_state = matching.MatchState(
            new_cash, matching.PositionState(new_qty, new_avg)
        )

    raw_strategy_id = order.get("strategy_id")
    fill_strategy_id = int(raw_strategy_id) if raw_strategy_id is not None else None
    db.apply_fill(
        conn,
        order_id,
        account_id,
        instrument_id,
        fill.fill_qty,
        fill.fill_price,
        new_state.cash,
        new_state.position.quantity,
        new_state.position.avg_price,
        strategy_id=fill_strategy_id,
        allocation_id=allocation_id,
        venue_order_id=fill.venue_order_id,
        venue=venue,
        trade_task_id=trade_task_id,
    )
    conn.commit()
    logger.info(
        "order %s FILLED LIVE %s %s @ %s venue_order_id=%s cash=%s",
        order_id,
        side,
        fill.fill_qty,
        fill.fill_price,
        fill.venue_order_id,
        new_state.cash,
    )


def process_live_order(conn: Any, order: dict[str, Any]) -> None:
    order_id = int(order["id"])
    instrument_id = str(order["instrument_id"])
    side = str(order["side"]).upper()
    qty = Decimal(str(order["quantity"]))
    connection_id = order.get("connection_id")

    try:
        if not live_broker.live_trading_enabled():
            db.reject_order(conn, order_id, "LIVE_TRADING_DISABLED")
            conn.commit()
            logger.info("order %s REJECTED: LIVE_TRADING_DISABLED", order_id)
            return
        parts = instrument_id.split(":")
        if len(parts) != 3 or parts[1].upper() != "SPOT":
            db.reject_order(conn, order_id, "LIVE_SPOT_ONLY")
            conn.commit()
            logger.info("order %s REJECTED: LIVE_SPOT_ONLY instrument=%s", order_id, instrument_id)
            return
        reason = risk_mod.check_live_risk(
            conn,
            account_id=int(order["account_id"]),
            instrument_id=instrument_id,
            side=side,
            quantity=qty,
            price=Decimal(str(order.get("price") or "0")),
        )
        if reason:
            db.reject_order(conn, order_id, reason)
            conn.commit()
            logger.info("order %s REJECTED: %s", order_id, reason)
            return
        if connection_id is None:
            db.reject_order(conn, order_id, "missing connection_id")
            conn.commit()
            logger.info("order %s REJECTED: missing connection_id", order_id)
            return

        secret_row = db.load_connection_secret(conn, int(connection_id))
        if secret_row is None:
            db.reject_order(conn, order_id, "connection secrets not found")
            conn.commit()
            logger.info("order %s REJECTED: connection secrets not found", order_id)
            return

        network = str(secret_row.get("network") or "")
        venue = str(secret_row.get("venue") or "")
        venue_u = venue.upper()
        if venue_u.startswith("OKX") and not secret_row.get("passphrase_enc"):
            db.reject_order(conn, order_id, "OKX_PASSPHRASE_MISSING")
            conn.commit()
            logger.info("order %s REJECTED: OKX_PASSPHRASE_MISSING", order_id)
            return
        needs_mainnet_gate = network.upper() == "MAINNET" and venue_u != "OKX_DEMO"
        if needs_mainnet_gate and not live_broker.allow_mainnet():
            db.reject_order(conn, order_id, "MAINNET_NOT_ALLOWED")
            conn.commit()
            logger.info("order %s REJECTED: MAINNET_NOT_ALLOWED", order_id)
            return

        if not db.mark_submitted(conn, order_id):
            conn.commit()
            logger.info("order %s not marked SUBMITTED (status changed)", order_id)
            return
        conn.commit()

        try:
            api_key = secrets_crypto.open(str(secret_row["api_key_enc"]))
            api_secret = secrets_crypto.open(str(secret_row["api_secret_enc"]))
            passphrase = None
            if venue_u.startswith("OKX"):
                passphrase = secrets_crypto.open(str(secret_row["passphrase_enc"]))
        except secrets_crypto.CryptoError as ex:
            db.reject_order(conn, order_id, f"decrypt failed: {ex}")
            conn.commit()
            logger.info("order %s REJECTED: decrypt failed", order_id)
            return

        try:
            fill = live_broker.place_market_order(
                venue=venue,
                network=network,
                api_key=api_key,
                api_secret=api_secret,
                passphrase=passphrase,
                instrument_id=instrument_id,
                side=side,
                quantity=qty,
            )
        except live_broker.LiveBrokerError as ex:
            db.reject_order(conn, order_id, ex.reason)
            conn.commit()
            logger.info("order %s REJECTED: %s", order_id, ex.reason)
            return

        order_venue = live_broker.live_order_venue(venue)
        db.set_venue_order_id(conn, order_id, fill.venue_order_id, order_venue)
        conn.commit()
        apply_live_fill(conn, order, fill, venue=order_venue)
    except Exception:
        conn.rollback()
        raise
