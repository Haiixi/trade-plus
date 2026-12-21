"""PostgreSQL access for PAPER execution engine."""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from tradepulse_runtime.execution_engine import matching, perp_ledger

logger = logging.getLogger(__name__)

_MARGIN_SCHEMA_COLUMNS = {
    ("orders", "direction"),
    ("orders", "position_effect"),
    ("orders", "leverage"),
    ("orders", "margin"),
    ("orders", "order_source"),
    ("positions", "direction"),
    ("positions", "leverage"),
    ("positions", "margin"),
    ("positions", "liquidation_price"),
    ("fills", "direction"),
}

# V66 持仓交易归属列：有列时按 5 键（含 trade_task_id）定位份额，无列时保持
# 旧 3/4 键口径。SQL 通过常量片段拼接复用同一套语句，不复制整段 SQL。
_TRADE_TASK_PREDICATE = "trade_task_id IS NOT DISTINCT FROM %s::bigint"
_SPOT_LONG_PREDICATE = "direction = 'LONG'"

_TRADE_TASK_SCHEMA_TTL_SEC = 60.0
_trade_task_schema_cache: dict[str, Any] = {
    "known": False,
    "ready": False,
    "checked_at": 0.0,
}


class TradeScopeSchemaNotReady(RuntimeError):
    """V66 ``positions.trade_task_id`` is not confirmed writable.

    Raised before the first write statement whenever a caller supplies a
    non-empty ``trade_task_id`` and the trade-scoped schema cannot be
    confirmed. Callers must never fall back to the legacy 4-key position
    write for a trade-attributed fill.
    """


def margin_schema_ready(conn: psycopg.Connection) -> bool:
    """True when every V58/V59 margin column exists.

    Callers cache the result (the engine re-probes every 60s while not ready),
    so the query only runs while the worker is starting before the migration.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name IN ('orders', 'positions', 'fills')
            """
        )
        present = {(row["table_name"], row["column_name"]) for row in cur.fetchall()}
    return _MARGIN_SCHEMA_COLUMNS.issubset(present)


def _trade_task_columns_present(conn: psycopg.Connection) -> tuple[bool, bool]:
    """Raw catalog probe for the V51/V66 trade attribution columns.

    Returns ``(orders_present, positions_present)``: ``orders.trade_task_id``
    carries an order's attribution (V51), ``positions.trade_task_id`` is the
    V66 position share key. One query lets callers decide both whether an order
    can be attributed and whether trade-scoped positions are writable.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT table_name
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name IN ('orders', 'positions')
              AND column_name = 'trade_task_id'
            """
        )
        tables = {str(row["table_name"]) for row in cur.fetchall()}
    return "orders" in tables, "positions" in tables


def _position_trade_task_column_exists(conn: psycopg.Connection) -> bool:
    """Raw probe: True when V66 ``positions.trade_task_id`` exists.

    Kept separate from ``_MARGIN_SCHEMA_COLUMNS`` so a V58/V59 database without
    V66 still takes the margin path (just with the legacy 4-key position key).
    """
    return _trade_task_columns_present(conn)[1]


def _reset_position_trade_task_schema_cache() -> None:
    """Drop the cached V66 column probe result (tests only)."""
    _trade_task_schema_cache["known"] = False
    _trade_task_schema_cache["ready"] = False
    _trade_task_schema_cache["checked_at"] = 0.0


def position_trade_task_schema_ready(conn: psycopg.Connection) -> bool:
    """Cached V66 column probe: once ready it stays ready; while absent the
    result is re-probed every 60s so a worker started before the migration
    switches to trade-scoped positions without a restart."""
    cache = _trade_task_schema_cache
    if cache["known"] and cache["ready"]:
        return True
    now = time.monotonic()
    if (
        cache["known"]
        and not cache["ready"]
        and now - cache["checked_at"] < _TRADE_TASK_SCHEMA_TTL_SEC
    ):
        return False

    try:
        ready = _position_trade_task_column_exists(conn)
    except Exception:  # noqa: BLE001
        logger.warning(
            "positions.trade_task_id schema probe failed; using legacy position key",
            exc_info=True,
        )
        cache.update(known=True, ready=False, checked_at=now)
        return False

    previous = cache["ready"] if cache["known"] else None
    cache.update(known=True, ready=ready, checked_at=now)
    if ready and previous is not True:
        logger.info(
            "positions.trade_task_id schema ready: switching to trade-scoped positions"
        )
    elif not ready and previous is not False:
        logger.info(
            "positions.trade_task_id schema not ready: using legacy position key "
            "(re-probe in %ss)",
            int(_TRADE_TASK_SCHEMA_TTL_SEC),
        )
    return ready


def _fresh_trade_task_schema_columns(
    conn: psycopg.Connection,
) -> tuple[bool, bool] | None:
    """Confirm V66 columns with a fresh catalog probe, bypassing the 60s TTL.

    A cached ready result stays ready. Any other state re-probes immediately
    and writes the result back to the cache (``known / ready / checked_at``).
    Returns ``(orders_present, positions_present)`` or None when the raw probe
    failed; a failed probe is cached as not-ready and never re-raised here.
    """
    cache = _trade_task_schema_cache
    if cache["known"] and cache["ready"]:
        return True, True
    now = time.monotonic()
    try:
        orders_present, positions_present = _trade_task_columns_present(conn)
    except Exception:  # noqa: BLE001
        logger.warning(
            "trade_task_id schema fresh probe failed; schema state unknown",
            exc_info=True,
        )
        cache.update(known=True, ready=False, checked_at=now)
        return None
    previous = cache["ready"] if cache["known"] else None
    cache.update(known=True, ready=positions_present, checked_at=now)
    if positions_present and previous is not True:
        logger.info(
            "positions.trade_task_id schema ready: switching to trade-scoped positions"
        )
    elif not positions_present and previous is not False:
        logger.info(
            "positions.trade_task_id schema not ready: using legacy position key "
            "(re-probe in %ss)",
            int(_TRADE_TASK_SCHEMA_TTL_SEC),
        )
    return orders_present, positions_present


def confirm_position_trade_task_schema(conn: psycopg.Connection) -> bool | None:
    """Fresh V66 readiness confirmation for trade-attributed paths.

    Returns True when ``positions.trade_task_id`` exists, False when the
    catalog confirms it is absent, and None when the raw probe failed. A
    cached ready result is reused; an unconfirmed cache bypasses the 60s TTL
    and probes immediately so a stale false negative cannot leak into a fill.
    """
    columns = _fresh_trade_task_schema_columns(conn)
    if columns is None:
        return None
    return columns[1]


def _require_trade_scope_schema(conn: psycopg.Connection) -> bool:
    """Require V66 writable for a trade-attributed call, or raise.

    Never degrades a non-empty ``trade_task_id`` to the legacy 4-key write:
    a stale not-ready cache, a confirmed-missing column or an unknown probe
    result all raise ``TradeScopeSchemaNotReady`` before the first statement.
    """
    cache = _trade_task_schema_cache
    if cache["known"] and cache["ready"]:
        return True
    if confirm_position_trade_task_schema(conn) is not True:
        raise TradeScopeSchemaNotReady(
            "positions.trade_task_id schema not confirmed; "
            "refusing legacy write for trade-attributed fill"
        )
    return True


def load_margin_fields(conn: psycopg.Connection, order_id: int) -> dict[str, Any]:
    """Read the V58 order columns separately from _ORDER_COLUMNS.

    Only valid after ``margin_schema_ready`` returns True; keeping these out of
    the shared column list lets ``claim_one`` run against pre-migration schemas.
    ``trade_task_id`` (V51) rides along here for V66 position attribution.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT direction, position_effect, leverage, margin, order_source,
                   trade_task_id
            FROM orders
            WHERE id = %s
            """,
            (order_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise RuntimeError(f"order id={order_id} not found")
        return dict(row)


def load_order_trade_task_id(
    conn: psycopg.Connection, order_id: int
) -> int | None:
    """The order's V51 ``trade_task_id`` for the pre-margin spot path.

    The order's real attribution is read whenever ``orders.trade_task_id``
    exists, even before V66 is confirmed, so an attributed order is never
    mistaken for a legacy unattributed one. Returns None only when the catalog
    confirms ``orders.trade_task_id`` itself is absent. When the catalog probe
    fails (attribution unknown) raises ``TradeScopeSchemaNotReady`` so callers
    wait instead of falling back to the legacy 4-key write.
    """
    cache = _trade_task_schema_cache
    if cache["known"] and cache["ready"]:
        orders_present = True
    else:
        columns = _fresh_trade_task_schema_columns(conn)
        if columns is None:
            raise TradeScopeSchemaNotReady(
                "orders.trade_task_id schema probe failed; "
                "refusing to assume an unattributed order"
            )
        orders_present = columns[0]
    if not orders_present:
        return None
    with conn.cursor() as cur:
        cur.execute(
            "SELECT trade_task_id FROM orders WHERE id = %s",
            (order_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise RuntimeError(f"order id={order_id} not found")
        value = row["trade_task_id"]
        return int(value) if value is not None else None

_ORDER_COLUMNS = """
    o.id,
    o.public_id,
    o.account_id,
    o.instrument_id,
    o.side,
    o.quantity,
    o.price,
    o.order_type,
    o.limit_price,
    o.status,
    o.mode,
    o.strategy_id,
      o.allocation_id,
    o.client_order_id,
    o.connection_id,
    o.venue_order_id,
    o.venue,
    o.reject_reason,
    o.created_at,
    o.updated_at,
    a.asset_class AS account_asset_class,
    i.asset_class AS instrument_asset_class
"""


def connect(dsn: str | None = None) -> psycopg.Connection:
    dsn = dsn or os.environ["PG_DSN"]
    return psycopg.connect(dsn, row_factory=dict_row)


def _fetch_order(cur: psycopg.Cursor, order_id: int) -> dict[str, Any]:
    cur.execute(
        f"""
        SELECT {_ORDER_COLUMNS}
        FROM orders o
        JOIN accounts a ON a.id = o.account_id
        JOIN instruments i ON i.instrument_id = o.instrument_id
        WHERE o.id = %s
        """,
        (order_id,),
    )
    row = cur.fetchone()
    if row is None:
        raise RuntimeError(f"order id={order_id} not found")
    return dict(row)


def claim_one(conn: psycopg.Connection, runner_id: str) -> dict[str, Any] | None:
    del runner_id  # reserved for logging / future heartbeat columns
    restrict_attributed_paper = False
    cache = _trade_task_schema_cache
    if not (cache["known"] and cache["ready"]):
        # V66 was not confirmed ready: re-probe without waiting for the TTL so
        # the worker stops claiming attributed PAPER orders precisely when the
        # schema becomes writable. A failed probe propagates to the main loop.
        columns = _fresh_trade_task_schema_columns(conn)
        if columns is None:
            raise TradeScopeSchemaNotReady(
                "trade_task_id schema probe failed during claim; retry later"
            )
        orders_present, positions_present = columns
        if not positions_present and orders_present:
            # V51 exists but V66 does not: keep attributed PAPER orders NEW so
            # they are never processed by the legacy 4-key path, while legacy
            # unattributed PAPER orders and LIVE orders keep flowing.
            restrict_attributed_paper = True
    extra_predicate = (
        "\n              AND (o.mode <> 'PAPER' OR o.trade_task_id IS NULL)"
        if restrict_attributed_paper
        else ""
    )
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT o.id
            FROM orders o
            WHERE o.status = 'NEW' AND o.mode IN ('PAPER', 'LIVE')
              AND (
                COALESCE(o.order_type, 'MARKET') <> 'LIMIT'
                OR o.updated_at <= NOW() - INTERVAL '2 seconds'
              ){extra_predicate}
            ORDER BY o.id
            FOR UPDATE SKIP LOCKED
            LIMIT 1
            """
        )
        row = cur.fetchone()
        if row is None:
            conn.commit()
            return None
        return _fetch_order(cur, int(row["id"]))


def claim_public_id(conn: psycopg.Connection, public_id: str) -> dict[str, Any] | None:
    """Claim a specific NEW order (smoke / tests)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT o.id
            FROM orders o
            WHERE o.public_id = %s::uuid
              AND o.status = 'NEW'
              AND o.mode IN ('PAPER', 'LIVE')
            FOR UPDATE
            """,
            (public_id,),
        )
        row = cur.fetchone()
        if row is None:
            conn.commit()
            return None
        return _fetch_order(cur, int(row["id"]))


def load_account_position(
    conn: psycopg.Connection,
    account_id: int,
    instrument_id: str,
    allocation_id: int | None = None,
    trade_task_id: int | None = None,
) -> tuple[Decimal, Decimal, Decimal]:
    """Lock account and optional bucket position; return (cash, qty, avg_price).

    Once V66 ``positions.trade_task_id`` exists the spot path is scoped to the
    order's trade task (and LONG only), so it can never read or later rewrite
    another trade's share. Pre-V66 schemas keep the legacy bucket-level lookup.
    A non-empty ``trade_task_id`` requires a fresh V66 confirmation first and
    raises ``TradeScopeSchemaNotReady`` before any statement when unconfirmed.
    """
    if trade_task_id is not None:
        trade_scoped = _require_trade_scope_schema(conn)
    else:
        trade_scoped = position_trade_task_schema_ready(conn)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT cash FROM accounts WHERE id = %s FOR UPDATE",
            (account_id,),
        )
        acct = cur.fetchone()
        if acct is None:
            raise RuntimeError(f"account id={account_id} not found")
        cash = Decimal(str(acct["cash"]))
        scope_sql = (
            f"\n              AND {_SPOT_LONG_PREDICATE}"
            f"\n              AND {_TRADE_TASK_PREDICATE}"
            if trade_scoped
            else ""
        )
        params: list[Any] = [account_id, instrument_id, allocation_id]
        if trade_scoped:
            params.append(trade_task_id)
        cur.execute(
            f"""
            SELECT quantity, avg_price
            FROM positions
            WHERE account_id = %s
              AND instrument_id = %s
              AND allocation_id IS NOT DISTINCT FROM %s::bigint{scope_sql}
            FOR UPDATE
            """,
            params,
        )
        pos = cur.fetchone()
        if pos is None:
            return cash, Decimal("0"), Decimal("0")
        return (
            cash,
            Decimal(str(pos["quantity"])),
            Decimal(str(pos["avg_price"])),
        )


def load_margin_position(
    conn: psycopg.Connection,
    account_id: int,
    instrument_id: str,
    allocation_id: int | None,
    direction: str,
    trade_task_id: int | None = None,
    *,
    for_update: bool = True,
) -> tuple[Decimal, matching.PositionState]:
    """Load account and matching-direction position; return (cash, position).

    Locks both rows with ``FOR UPDATE`` by default. Read-only preflight callers
    (e.g. real-execution local guards before Java consume) pass
    ``for_update=False`` so the claim transaction holds no account/position row
    locks while Java's consume transaction takes its own ``FOR SHARE`` locks.

    The position key is (account, instrument, bucket-or-NULL, direction,
    trade_task_id) once V66 exists; pre-V66 keeps the legacy 4-key form.
    A missing row yields a zero position (quantity 0, margin 0). A non-empty
    ``trade_task_id`` requires a fresh V66 confirmation first and raises
    ``TradeScopeSchemaNotReady`` before any statement when unconfirmed.
    """
    if trade_task_id is not None:
        trade_scoped = _require_trade_scope_schema(conn)
    else:
        trade_scoped = position_trade_task_schema_ready(conn)
    lock_sql = " FOR UPDATE" if for_update else ""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT cash FROM accounts WHERE id = %s" + lock_sql,
            (account_id,),
        )
        acct = cur.fetchone()
        if acct is None:
            raise RuntimeError(f"account id={account_id} not found")
        cash = Decimal(str(acct["cash"]))
        scope_sql = f"\n              AND {_TRADE_TASK_PREDICATE}" if trade_scoped else ""
        params: list[Any] = [account_id, instrument_id, allocation_id, direction]
        if trade_scoped:
            params.append(trade_task_id)
        cur.execute(
            f"""
            SELECT quantity, avg_price, direction, leverage, margin
            FROM positions
            WHERE account_id = %s
              AND instrument_id = %s
              AND allocation_id IS NOT DISTINCT FROM %s::bigint
              AND direction = %s{scope_sql}{lock_sql}
            """,
            params,
        )
        pos = cur.fetchone()
        if pos is None:
            return cash, matching.PositionState(
                Decimal("0"), Decimal("0"), direction=direction, leverage=1
            )
        return cash, matching.PositionState(
            Decimal(str(pos["quantity"])),
            Decimal(str(pos["avg_price"])),
            direction=str(pos["direction"]),
            leverage=int(pos["leverage"]),
            margin=Decimal(str(pos["margin"])),
        )


def reject_order(conn: psycopg.Connection, order_id: int, reason: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE orders
            SET status = 'REJECTED',
                reject_reason = %s,
                updated_at = NOW()
            WHERE id = %s AND status IN ('NEW', 'SUBMITTED')
            """,
            (reason[:4000], order_id),
        )


def find_submitted_live_order_by_venue_order_id(
    conn: psycopg.Connection, venue_order_id: str
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT {_ORDER_COLUMNS}
            FROM orders o
            JOIN accounts a ON a.id = o.account_id
            JOIN instruments i ON i.instrument_id = o.instrument_id
            WHERE o.mode = 'LIVE'
              AND o.status = 'SUBMITTED'
              AND o.venue_order_id = %s
              AND UPPER(COALESCE(o.venue, '')) <> 'DEEPCOIN'
            ORDER BY o.id
            LIMIT 1
            """,
            (str(venue_order_id),),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def list_submitted_live_orders(
    conn: psycopg.Connection, limit: int = 50
) -> list[dict[str, Any]]:
    capped = max(1, min(int(limit), 200))
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT {_ORDER_COLUMNS}
            FROM orders o
            JOIN accounts a ON a.id = o.account_id
            JOIN instruments i ON i.instrument_id = o.instrument_id
            WHERE o.mode = 'LIVE'
              AND o.status = 'SUBMITTED'
              AND o.venue_order_id IS NOT NULL
              AND UPPER(COALESCE(o.venue, '')) <> 'DEEPCOIN'
            ORDER BY o.id
            LIMIT %s
            """,
            (capped,),
        )
        return [dict(row) for row in cur.fetchall()]


def set_venue_order_id(
    conn: psycopg.Connection,
    order_id: int,
    venue_order_id: str,
    venue: str | None = "BINANCE",
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE orders
            SET venue_order_id = %s,
                venue = COALESCE(%s, venue),
                updated_at = NOW()
            WHERE id = %s AND status = 'SUBMITTED'
            """,
            (venue_order_id, venue, order_id),
        )


def revert_to_new(conn: psycopg.Connection, order_id: int) -> None:
    """Release a claimed LIMIT back to NEW so the next claim can retry."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE orders
            SET status = 'NEW',
                updated_at = NOW()
            WHERE id = %s AND status IN ('NEW', 'SUBMITTED')
            """,
            (order_id,),
        )


def load_latest_candle_close(
    conn: psycopg.Connection, instrument_id: str
) -> Decimal | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT close
            FROM candles
            WHERE instrument_id = %s
            ORDER BY open_time DESC, as_of DESC
            LIMIT 1
            """,
            (instrument_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        return Decimal(str(row["close"]))


def list_liquidation_candidates(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """PAPER positions eligible for forced liquidation.

    按设计文档的规划假设（用户尚未确认）：逐仓；只有杠杆大于 1 或方向为
    SHORT 的持仓参与扫描；实盘账户的真实持仓不归本引擎强平。1 倍多头即使
    存量行带有 liquidation_price 也不参与。V66 起每行带回 trade_task_id，
    强平按该归属平自己的份额；列不存在时按 NULL 份额处理。
    """
    cache = _trade_task_schema_cache
    if cache["known"] and cache["ready"]:
        trade_scoped = True
    else:
        columns = _fresh_trade_task_schema_columns(conn)
        if columns is None:
            raise TradeScopeSchemaNotReady(
                "positions.trade_task_id schema probe failed during liquidation scan"
            )
        # False here is a confirmed missing column: scan legacy rows as NULL.
        trade_scoped = columns[1]
    trade_task_col = "p.trade_task_id" if trade_scoped else "NULL::bigint AS trade_task_id"
    with conn.cursor() as cur:
        # V67 的 trade_tasks.execution_channel 用 to_jsonb 读取，未迁移时该键为空，
        # 无需额外探测语句也能显式排除 REAL 持仓（由 PAPER 强平扫描路径侧兜底）。
        if trade_scoped:
            join_task = "LEFT JOIN trade_tasks t ON t.id = p.trade_task_id"
            real_filter = (
                "\n              AND (p.trade_task_id IS NULL "
                "OR COALESCE(to_jsonb(t) ->> 'execution_channel', '') <> 'REAL')"
            )
        else:
            join_task = ""
            real_filter = ""
        cur.execute(
            f"""
            SELECT
                p.id AS position_id,
                p.account_id,
                p.instrument_id,
                p.allocation_id,
                p.direction,
                p.quantity,
                p.leverage,
                p.liquidation_price,
                p.strategy_id,
                {trade_task_col},
                a.mode AS account_mode,
                a.asset_class AS account_asset_class,
                i.asset_class AS instrument_asset_class
            FROM positions p
            JOIN accounts a ON a.id = p.account_id
            LEFT JOIN instruments i ON i.instrument_id = p.instrument_id
            {join_task}
            WHERE a.mode = 'PAPER'
              AND (p.leverage > 1 OR p.direction = 'SHORT')
              AND p.liquidation_price IS NOT NULL
              AND p.quantity > 0{real_filter}
            ORDER BY p.id
            """
        )
        return [dict(row) for row in cur.fetchall()]


def load_latest_candle_high_low(
    conn: psycopg.Connection, instrument_id: str
) -> dict[str, Any] | None:
    """Latest candle's open_time/high/low for liquidation triggers.

    Same ordering as ``load_latest_candle_close`` (open_time DESC, as_of DESC)
    so limit-order triggers and liquidation share one price source. Returns None
    when the instrument has no candle yet.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT open_time, high, low
            FROM candles
            WHERE instrument_id = %s
            ORDER BY open_time DESC, as_of DESC
            LIMIT 1
            """,
            (instrument_id,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        return {
            "open_time": row["open_time"],
            "high": None if row["high"] is None else Decimal(str(row["high"])),
            "low": None if row["low"] is None else Decimal(str(row["low"])),
        }


def insert_liquidation_order(
    conn: psycopg.Connection,
    *,
    public_id: str,
    account_id: int,
    instrument_id: str,
    side: str,
    quantity: Decimal,
    price: Decimal,
    direction: str,
    position_effect: str,
    leverage: int,
    order_source: str,
    client_order_id: str,
    status: str = "NEW",
    mode: str = "PAPER",
    auto_executed: bool = False,
    strategy_id: int | None = None,
    allocation_id: int | None = None,
    trade_task_id: int | None = None,
) -> int | None:
    """Insert a forced-liquidation order; None when its idempotency key exists.

    The returned row is left in ``NEW`` for ``apply_margin_fill`` to flip to
    ``FILLED`` in the same transaction. On pre-V66 schemas the order's
    ``trade_task_id`` (V51, nullable) is omitted so the insert stays valid.
    A non-empty ``trade_task_id`` requires a fresh V66 confirmation first and
    raises ``TradeScopeSchemaNotReady`` before the insert when unconfirmed.
    """
    if trade_task_id is not None:
        trade_scoped = _require_trade_scope_schema(conn)
    else:
        trade_scoped = position_trade_task_schema_ready(conn)
    with conn.cursor() as cur:
        columns = [
            "public_id",
            "account_id",
            "instrument_id",
            "side",
            "quantity",
            "price",
            "status",
            "mode",
            "auto_executed",
            "strategy_id",
            "allocation_id",
            "direction",
            "position_effect",
            "leverage",
            "order_source",
            "client_order_id",
            "created_at",
            "updated_at",
        ]
        values: list[Any] = [
            public_id,
            account_id,
            instrument_id,
            side,
            quantity,
            price,
            status,
            mode,
            auto_executed,
            strategy_id,
            allocation_id,
            direction,
            position_effect,
            leverage,
            order_source,
            client_order_id,
        ]
        placeholders = [
            "%s::uuid", "%s", "%s", "%s", "%s", "%s",
            "%s", "%s", "%s", "%s", "%s", "%s", "%s", "%s", "%s", "%s",
            "NOW()", "NOW()",
        ]
        if trade_scoped:
            columns.append("trade_task_id")
            values.append(trade_task_id)
            placeholders.append("%s")
        cur.execute(
            f"""
            INSERT INTO orders ({', '.join(columns)})
            VALUES ({', '.join(placeholders)})
            ON CONFLICT (client_order_id) DO NOTHING
            RETURNING id
            """,
            values,
        )
        row = cur.fetchone()
        return int(row["id"]) if row is not None else None


def set_order_margin(
    conn: psycopg.Connection, order_id: int, margin: Decimal
) -> None:
    """Write an order's margin column (liquidation orders store refunded cash)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE orders
            SET margin = %s,
                updated_at = NOW()
            WHERE id = %s
            """,
            (margin, order_id),
        )


def mark_submitted(conn: psycopg.Connection, order_id: int) -> bool:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE orders
            SET status = 'SUBMITTED',
                updated_at = NOW()
            WHERE id = %s AND status = 'NEW'
            """,
            (order_id,),
        )
        return cur.rowcount > 0


def apply_fill(
    conn: psycopg.Connection,
    order_id: int,
    account_id: int,
    instrument_id: str,
    fill_qty: Decimal,
    fill_price: Decimal,
    cash: Decimal,
    position_qty: Decimal,
    position_avg: Decimal,
    strategy_id: int | None = None,
    allocation_id: int | None = None,
    venue_order_id: str | None = None,
    venue: str | None = None,
    *,
    trade_task_id: int | None = None,
) -> None:
    """Persist one spot fill (cash, position row, order, fill record).

    F-34 audit: legacy spot/PAPER/LIVE path only. DEEPCOIN REAL task orders
    are routed by ``engine.process_order`` to ``real_execution`` and booked
    through ``apply_perp_fill`` (which takes the bucket-level lock); Java
    forces REAL task orders to venue DEEPCOIN and live spot orders to
    BINANCE/OKX. Real task positions are therefore never written here.

    Once V66 exists the position write is scoped to the order's trade task and
    direction LONG, so a legacy/spot fill can only touch its own share (never
    another trade's or a SHORT row). Pre-V66 schemas keep the legacy bucket
    shape. ``trade_task_id`` is keyword-only with a default to keep the LIVE
    fill call site (``engine.apply_live_fill``) unchanged. A non-empty
    ``trade_task_id`` requires a fresh V66 confirmation first and raises
    ``TradeScopeSchemaNotReady`` before the first write when unconfirmed.
    """
    if trade_task_id is not None:
        trade_scoped = _require_trade_scope_schema(conn)
    else:
        trade_scoped = position_trade_task_schema_ready(conn)
    if trade_scoped:
        scope_sql = (
            f"account_id = %s\n"
            f"                  AND instrument_id = %s\n"
            f"                  AND allocation_id IS NOT DISTINCT FROM %s::bigint\n"
            f"                  AND {_SPOT_LONG_PREDICATE}\n"
            f"                  AND {_TRADE_TASK_PREDICATE}"
        )
        scope_params: list[Any] = [account_id, instrument_id, allocation_id, trade_task_id]
    elif allocation_id is not None:
        scope_sql = "allocation_id = %s AND instrument_id = %s"
        scope_params = [allocation_id, instrument_id]
    else:
        scope_sql = "account_id = %s AND instrument_id = %s AND allocation_id IS NULL"
        scope_params = [account_id, instrument_id]

    with conn.cursor() as cur:
        cur.execute(
            "UPDATE accounts SET cash = %s WHERE id = %s",
            (cash, account_id),
        )
        if position_qty > 0:
            cur.execute(
                f"""
                UPDATE positions
                SET quantity = %s, avg_price = %s, strategy_id = %s
                WHERE {scope_sql}
                """,
                [position_qty, position_avg, strategy_id, *scope_params],
            )
            if cur.rowcount == 0:
                insert_columns = ["account_id", "instrument_id"]
                insert_values: list[Any] = [account_id, instrument_id]
                if trade_scoped or allocation_id is not None:
                    insert_columns.append("allocation_id")
                    insert_values.append(allocation_id)
                insert_columns += ["quantity", "avg_price", "strategy_id"]
                insert_values += [position_qty, position_avg, strategy_id]
                if trade_scoped:
                    insert_columns += ["direction", "trade_task_id"]
                    insert_values += ["LONG", trade_task_id]
                insert_placeholders = ", ".join("%s" for _ in insert_columns)
                cur.execute(
                    f"""
                    INSERT INTO positions ({', '.join(insert_columns)})
                    VALUES ({insert_placeholders})
                    """,
                    insert_values,
                )
        else:
            cur.execute(
                f"DELETE FROM positions WHERE {scope_sql}",
                scope_params,
            )
        cur.execute(
            """
            UPDATE orders
            SET status = 'FILLED',
                reject_reason = NULL,
                venue_order_id = COALESCE(%s, venue_order_id),
                venue = COALESCE(%s, venue),
                updated_at = NOW()
            WHERE id = %s AND status IN ('NEW', 'SUBMITTED')
            """,
            (venue_order_id, venue, order_id),
        )
        cur.execute(
            """
            INSERT INTO fills (order_id, quantity, price, fee)
            VALUES (%s, %s, %s, 0)
            """,
            (order_id, fill_qty, fill_price),
        )


def apply_margin_fill(
    conn: psycopg.Connection,
    order_id: int,
    account_id: int,
    instrument_id: str,
    fill_qty: Decimal,
    fill_price: Decimal,
    cash: Decimal,
    position: matching.PositionState,
    *,
    direction: str,
    position_effect: str,
    leverage: int,
    order_margin: Decimal | None = None,
    strategy_id: int | None = None,
    allocation_id: int | None = None,
    venue_order_id: str | None = None,
    venue: str | None = None,
    trade_task_id: int | None = None,
) -> None:
    """Persist one margin fill (cash, position row, order, fill record).

    F-34 audit: legacy non-DEEPCOIN margin path (PAPER/liquidation and
    non-DEEPCOIN venue orders). REAL task orders are forced to venue DEEPCOIN
    and booked through ``real_execution`` → ``apply_perp_fill``; liquidation
    explicitly excludes REAL task positions. SHADOW/PAPER task positions are
    not F-34 bucket contributors.

    The position key is (account, instrument, bucket-or-NULL, direction,
    trade_task_id) once V66 exists, so longs/shorts and different trades of
    the same instrument/bucket each stay independent rows; pre-V66 keeps the
    legacy 4-key form. ``order_margin`` is written only for opening fills;
    closing fills keep the order's existing value (which stays NULL for a
    close-only order). A non-empty ``trade_task_id`` requires a fresh V66
    confirmation first and raises ``TradeScopeSchemaNotReady`` before the
    first write when unconfirmed.
    """
    if trade_task_id is not None:
        trade_scoped = _require_trade_scope_schema(conn)
    else:
        trade_scoped = position_trade_task_schema_ready(conn)
    scope_sql = f"\n                  AND {_TRADE_TASK_PREDICATE}" if trade_scoped else ""
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE accounts SET cash = %s WHERE id = %s",
            (cash, account_id),
        )
        if position.quantity > 0:
            update_params: list[Any] = [
                position.quantity,
                position.avg_price,
                strategy_id,
                position.direction,
                position.leverage,
                position.margin,
                matching.liquidation_price(
                    position.avg_price, position.direction, position.leverage
                ),
                account_id,
                instrument_id,
                allocation_id,
                position.direction,
            ]
            if trade_scoped:
                update_params.append(trade_task_id)
            cur.execute(
                f"""
                UPDATE positions
                SET quantity = %s,
                    avg_price = %s,
                    strategy_id = %s,
                    direction = %s,
                    leverage = %s,
                    margin = %s,
                    liquidation_price = %s
                WHERE account_id = %s
                  AND instrument_id = %s
                  AND allocation_id IS NOT DISTINCT FROM %s::bigint
                  AND direction = %s{scope_sql}
                """,
                update_params,
            )
            if cur.rowcount == 0:
                insert_columns = [
                    "account_id",
                    "instrument_id",
                    "allocation_id",
                    "quantity",
                    "avg_price",
                    "strategy_id",
                    "direction",
                    "leverage",
                    "margin",
                    "liquidation_price",
                ]
                insert_values: list[Any] = [
                    account_id,
                    instrument_id,
                    allocation_id,
                    position.quantity,
                    position.avg_price,
                    strategy_id,
                    position.direction,
                    position.leverage,
                    position.margin,
                    matching.liquidation_price(
                        position.avg_price, position.direction, position.leverage
                    ),
                ]
                if trade_scoped:
                    insert_columns.append("trade_task_id")
                    insert_values.append(trade_task_id)
                insert_placeholders = ", ".join("%s" for _ in insert_columns)
                cur.execute(
                    f"""
                    INSERT INTO positions ({', '.join(insert_columns)})
                    VALUES ({insert_placeholders})
                    """,
                    insert_values,
                )
        else:
            delete_params: list[Any] = [
                account_id,
                instrument_id,
                allocation_id,
                position.direction,
            ]
            if trade_scoped:
                delete_params.append(trade_task_id)
            cur.execute(
                f"""
                DELETE FROM positions
                WHERE account_id = %s
                  AND instrument_id = %s
                  AND allocation_id IS NOT DISTINCT FROM %s::bigint
                  AND direction = %s{scope_sql}
                """,
                delete_params,
            )

        cur.execute(
            """
            UPDATE orders
            SET status = 'FILLED',
                reject_reason = NULL,
                position_effect = COALESCE(position_effect, %s),
                margin = CASE WHEN %s THEN %s ELSE margin END,
                venue_order_id = COALESCE(%s, venue_order_id),
                venue = COALESCE(%s, venue),
                updated_at = NOW()
            WHERE id = %s AND status IN ('NEW', 'SUBMITTED')
            """,
            (
                position_effect,
                position_effect == "OPEN",
                order_margin,
                venue_order_id,
                venue,
                order_id,
            ),
        )
        cur.execute(
            """
            INSERT INTO fills (order_id, quantity, price, fee, direction, position_effect, leverage)
            VALUES (%s, %s, %s, 0, %s, %s, %s)
            """,
            (order_id, fill_qty, fill_price, direction, position_effect, leverage),
        )


def list_recent_unprocessed_book_signals(
    conn: psycopg.Connection,
    *,
    lookback: str = "1 hour",
) -> list[dict[str, Any]]:
    """
    Recent fusion signals for execution-subscribed books without a matching order.

    Idempotency: UNIQUE ``client_order_id`` = ``sig:{book.public_id}:{bar_time}``.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                s.id,
                s.strategy_id,
                s.book_id,
                s.instrument_id,
                s.interval,
                s.side,
                s.bar_time,
                s.created_at,
                b.public_id AS book_public_id
            FROM signals s
            JOIN strategy_books b ON b.id = s.book_id
            WHERE s.book_id IS NOT NULL
              AND s.strategy_id IS NULL
              AND b.execution_enabled = TRUE
              AND s.created_at > NOW() - (%s)::interval
              AND NOT EXISTS (
                SELECT 1
                FROM orders o
                WHERE o.client_order_id = (
                    'sig:' || b.public_id::text || ':' ||
                    to_char(s.bar_time AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"')
                )
              )
            ORDER BY s.id
            """,
            (lookback,),
        )
        return [dict(row) for row in cur.fetchall()]


def load_book(conn: psycopg.Connection, book_id: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                id,
                public_id,
                user_id,
                asset_class,
                execution_enabled,
                account_id,
                execution_mode,
                connection_id
            FROM strategy_books
            WHERE id = %s
            """,
            (book_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_account(conn: psycopg.Connection, account_id: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, public_id, user_id, mode, asset_class, currency, cash
            FROM accounts
            WHERE id = %s
            """,
            (account_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


class RiskStatesUnavailable(RuntimeError):
    """risk_states table does not exist (migration V31 not applied)."""


_RISK_TABLE_OK = False  # cached once the probe confirms the table exists


def _risk_states_table_exists(conn: psycopg.Connection) -> bool:
    """
    Probe ``public.risk_states`` via ``to_regclass``.

    ``to_regclass`` returns NULL (never raises) for a missing relation, so
    the probe does not abort the caller's transaction the way a failed
    SELECT against the table would. Only a confirmed-existing table is
    cached (per process): a missing table is re-probed on every call, so a
    worker that started before the V31 migration picks the check up as soon
    as the table appears.
    """
    global _RISK_TABLE_OK
    if not _RISK_TABLE_OK:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('public.risk_states') AS reg")
            row = cur.fetchone()
        _RISK_TABLE_OK = row is not None and row["reg"] is not None
    return _RISK_TABLE_OK


def load_risk_block(conn: psycopg.Connection, account_id: int) -> dict[str, Any] | None:
    """
    Account risk state when trading is blocked (risk_states, migration V31).

    Returns the row if the account is kill-switched (``kill_triggered_at``
    set) or in cooldown (``cooldown_until`` in the future, compared against
    the database clock via NOW()), else None.

    Raises RiskStatesUnavailable when the risk_states table does not exist
    yet (migration V31 not applied). Existence is probed with ``to_regclass``
    and only a confirmed-existing table is cached, so no query against the
    table ever fails and the caller's transaction is left untouched.
    """
    if not _risk_states_table_exists(conn):
        raise RiskStatesUnavailable(
            "risk_states table missing (migration V31 not applied)"
        )
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT kill_triggered_at, cooldown_until
            FROM risk_states
            WHERE account_id = %s
              AND (
                kill_triggered_at IS NOT NULL
                OR cooldown_until > NOW()
              )
            """,
            (account_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_connection(conn: psycopg.Connection, connection_id: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, public_id, user_id, venue, network, status
            FROM exchange_connections
            WHERE id = %s
            """,
            (connection_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def list_recent_unprocessed_signals(
    conn: psycopg.Connection,
    *,
    lookback: str = "1 hour",
) -> list[dict[str, Any]]:
    """
    Recent strategy signals that do not yet have a matching ``client_order_id`` order.

    MVP: no cursor table; idempotency still relies on UNIQUE ``client_order_id``.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                s.id,
                s.strategy_id,
                s.subscription_id,
                s.instrument_id,
                s.interval,
                s.side,
                s.bar_time,
                s.created_at,
                st.public_id AS strategy_public_id,
                sub.public_id AS subscription_public_id
            FROM signals s
            JOIN strategies st ON st.id = s.strategy_id
            LEFT JOIN strategy_subscriptions sub ON sub.id = s.subscription_id
            WHERE s.strategy_id IS NOT NULL
              AND s.created_at > NOW() - (%s)::interval
              AND NOT EXISTS (
                SELECT 1
                FROM orders o
                WHERE o.client_order_id = (
                    'sig:' || COALESCE(sub.public_id, st.public_id)::text || ':' ||
                    to_char(s.bar_time AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"')
                )
              )
            ORDER BY s.id
            """,
            (lookback,),
        )
        return [dict(row) for row in cur.fetchall()]


def load_subscription(
    conn: psycopg.Connection, subscription_id: int
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                id,
                public_id,
                strategy_id,
                user_id,
                instrument_id,
                interval,
                status,
                execution_json
            FROM strategy_subscriptions
            WHERE id = %s
            """,
            (subscription_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_strategy(conn: psycopg.Connection, strategy_id: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                id,
                public_id,
                user_id,
                asset_class,
                instrument_id,
                interval,
                status,
                execution_json
            FROM strategies
            WHERE id = %s
            """,
            (strategy_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_account_by_public_id(
    conn: psycopg.Connection, public_id: str
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, public_id, user_id, mode, asset_class, currency, cash
            FROM accounts
            WHERE public_id = %s::uuid
            """,
            (public_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_connection_by_public_id(
    conn: psycopg.Connection, public_id: str
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, public_id, user_id, venue, network, status
            FROM exchange_connections
            WHERE public_id = %s::uuid
            """,
            (public_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_connection_secret(
    conn: psycopg.Connection, connection_id: int
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT c.venue, c.network, s.api_key_enc, s.api_secret_enc, s.passphrase_enc
            FROM exchange_connections c
            JOIN exchange_secrets s ON s.connection_id = c.id
            WHERE c.id = %s
            """,
            (connection_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None


def load_candle_close(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
    open_time: datetime,
) -> Decimal | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT close
            FROM candles
            WHERE instrument_id = %s
              AND interval = %s
              AND open_time = %s
            ORDER BY as_of DESC
            LIMIT 1
            """,
            (instrument_id, interval, open_time),
        )
        row = cur.fetchone()
        if row is None:
            return None
        return Decimal(str(row["close"]))


def insert_signal_order(
    conn: psycopg.Connection,
    *,
    account_id: int,
    instrument_id: str,
    side: str,
    quantity: Decimal,
    price: Decimal,
    strategy_id: int | None = None,
    book_id: int | None = None,
    client_order_id: str,
    mode: str = "PAPER",
    connection_id: int | None = None,
) -> bool:
    """
    INSERT NEW PAPER/LIVE order. Returns True if a row was inserted.

    ON CONFLICT (client_order_id) DO NOTHING for idempotency.
    """
    public_id = str(uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO orders (
                public_id,
                account_id,
                instrument_id,
                side,
                quantity,
                price,
                status,
                mode,
                strategy_id,
                book_id,
                client_order_id,
                connection_id,
                created_at,
                updated_at
            ) VALUES (
                %s::uuid, %s, %s, %s, %s, %s,
                'NEW', %s, %s, %s, %s, %s, NOW(), NOW()
            )
            ON CONFLICT (client_order_id) DO NOTHING
            RETURNING id, public_id
            """,
            (
                public_id,
                account_id,
                instrument_id,
                side,
                quantity,
                price,
                mode,
                strategy_id,
                book_id,
                client_order_id,
                connection_id,
            ),
        )
        row = cur.fetchone()
        if row is None:
            conn.commit()
            return False
        try:
            cur.execute(
                "SELECT pg_notify('order_created', %s)",
                (json.dumps({"publicId": str(row["public_id"])}),),
            )
        except Exception:  # noqa: BLE001
            # Optional notify; order insert already succeeded
            pass
    conn.commit()
    return True


# ---------------------------------------------------------------------------
# 第 20 轮（AC-6）：真实执行提交意图、订单状态同步与永续成交入账
# ---------------------------------------------------------------------------

_UNSET = object()

_SUBMIT_INTENT_COLUMNS = """
    id,
    order_id,
    client_order_id,
    account_id,
    trade_task_id,
    allocation_id,
    connection_id,
    venue,
    inst_id,
    market_instrument_id,
    direction,
    position_effect,
    order_type,
    leverage,
    contracts,
    contract_value,
    planned_base_qty,
    limit_price,
    ref_price,
    est_margin,
    spec_json,
    state,
    venue_order_id,
    filled_contracts,
    avg_fill_px,
    fee_total,
    fee_ccy,
    realized_pnl,
    send_attempts,
    last_submitted_at,
    submit_prepared_at,
    submit_started_at,
    cancel_requested_at,
    cancel_sent_at,
    last_reason,
    last_detail,
    raw_last_response,
    admission_token,
    admission_issued_at,
    admission_expires_at,
    admission_consumed_at,
    admission_revoked_at,
    admission_revoked_reason,
    admission_snapshot,
    created_at,
    updated_at
"""

_INTENT_UPDATABLE_COLUMNS = frozenset(
    {
        "state",
        "venue_order_id",
        "filled_contracts",
        "avg_fill_px",
        "fee_total",
        "fee_ccy",
        "realized_pnl",
        "send_attempts",
        "last_submitted_at",
        "submit_prepared_at",
        "submit_started_at",
        "cancel_requested_at",
        "cancel_sent_at",
        "last_reason",
        "last_detail",
        "raw_last_response",
    }
)

_INTENT_NON_TERMINAL = (
    "SENDING",
    "UNKNOWN",
    "OPEN",
    "PARTIAL",
    "CANCEL_PENDING",
    "CANCEL_SENDING",
    "BOOKING_HELD",
)


class IntentNotFound(RuntimeError):
    """order_submit_intents row does not exist for the requested id/order."""


def submit_intent_table_exists(conn: psycopg.Connection) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.order_submit_intents') AS reg")
        row = cur.fetchone()
    return row is not None and row["reg"] is not None


def load_submit_intent(
    conn: psycopg.Connection, order_id: int, *, for_update: bool = False
) -> dict[str, Any] | None:
    """按 orders.id 读取意图（可选行锁）；表未迁移时返回 None。"""
    if not submit_intent_table_exists(conn):
        return None
    lock = " FOR UPDATE" if for_update else ""
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {_SUBMIT_INTENT_COLUMNS} FROM order_submit_intents WHERE order_id = %s{lock}",
            (order_id,),
        )
        row = cur.fetchone()
        return dict(row) if row is not None else None


def load_submit_intent_by_id(
    conn: psycopg.Connection, intent_id: int, *, for_update: bool = False
) -> dict[str, Any] | None:
    if not submit_intent_table_exists(conn):
        return None
    lock = " FOR UPDATE" if for_update else ""
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT {_SUBMIT_INTENT_COLUMNS} FROM order_submit_intents WHERE id = %s{lock}",
            (intent_id,),
        )
        row = cur.fetchone()
        return dict(row) if row is not None else None


def list_reconcile_intents(
    conn: psycopg.Connection,
    limit: int = 50,
    *,
    after_id: int | None = None,
) -> list[dict[str, Any]]:
    """非终态意图 + 近 24 小时进入终态（可能仍有未入账成交）的意图。

    ``after_id`` 为轮转游标：只返回 ``id > after_id`` 的意图，便于调用方
    按轮转起点限制每轮预算而不饿死靠后的意图。
    """
    if not submit_intent_table_exists(conn):
        return []
    capped = max(1, min(int(limit), 200))
    params: list[Any] = []
    cursor_clause = ""
    if after_id is not None:
        cursor_clause = "\n               AND id > %s"
        params.append(int(after_id))
    params.append(capped)
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT {_SUBMIT_INTENT_COLUMNS}
            FROM order_submit_intents
            WHERE (state IN ('SENDING', 'UNKNOWN', 'OPEN', 'PARTIAL',
                             'CANCEL_PENDING', 'CANCEL_SENDING', 'BOOKING_HELD')
                   OR (state IN ('FILLED', 'CANCELED')
                       AND updated_at >= NOW() - INTERVAL '24 hours')){cursor_clause}
            ORDER BY id
            LIMIT %s
            """,
            params,
        )
        return [dict(row) for row in cur.fetchall()]


def update_submit_intent(
    conn: psycopg.Connection,
    intent_id: int,
    *,
    expected_state: str | None = None,
    expected_states: tuple[str, ...] | list[str] | None = None,
    **fields: Any,
) -> bool:
    """条件更新意图字段；返回是否恰好更新 1 行（不 commit）。"""
    unknown = set(fields) - _INTENT_UPDATABLE_COLUMNS
    if unknown:
        raise ValueError(f"unsupported submit intent fields: {sorted(unknown)}")
    sets: list[str] = []
    params: list[Any] = []
    for name, value in fields.items():
        if name == "raw_last_response":
            sets.append("raw_last_response = %s::jsonb")
            params.append(
                None if value is None else json.dumps(value, ensure_ascii=False, default=str)
            )
        else:
            sets.append(f"{name} = %s")
            params.append(value)
    if not sets:
        return False
    sets.append("updated_at = NOW()")
    where = ["id = %s"]
    params.append(intent_id)
    if expected_state is not None:
        where.append("state = %s")
        params.append(expected_state)
    if expected_states is not None:
        where.append("state = ANY(%s)")
        params.append(list(expected_states))
    with conn.cursor() as cur:
        cur.execute(
            f"""
            UPDATE order_submit_intents
            SET {', '.join(sets)}
            WHERE {' AND '.join(where)}
            """,
            params,
        )
        return cur.rowcount == 1


def reject_unsent_sending_intent(
    conn: psycopg.Connection,
    intent_id: int,
    reason: str,
    detail: str | None = None,
) -> bool:
    """本地收敛：已消费但从未发送的 SENDING 意图 CAS 为 REJECTED。

    只允许 ``state='SENDING' AND venue_order_id IS NULL`` 的行被收敛，影响
    恰好 1 行才算成功；调用方在同一事务内把订单一起置为 REJECTED（零外写，
    不进入 SENDING 超时 -> UNKNOWN）。
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = 'REJECTED',
                last_reason = %s,
                last_detail = %s,
                updated_at = NOW()
            WHERE id = %s
              AND state = 'SENDING'
              AND venue_order_id IS NULL
            """,
            (reason[:64], (detail or "")[:4000] or None, int(intent_id)),
        )
        return cur.rowcount == 1


def mark_submit_prepared(conn: psycopg.Connection, intent_id: int) -> bool:
    """本地准备提交标记：SENDING 且从未准备/开始 -> 写 ``submit_prepared_at``。

    与 ``mark_submit_started`` / ``reject_prepared_sending_intent`` 在同一意图
    行上互斥；调用方不 commit，失败时回滚且绝不发外部 POST。
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET submit_prepared_at = NOW(),
                updated_at = NOW()
            WHERE id = %s
              AND state = 'SENDING'
              AND venue_order_id IS NULL
              AND submit_prepared_at IS NULL
              AND submit_started_at IS NULL
            """,
            (int(intent_id),),
        )
        return cur.rowcount == 1


def mark_submit_started(conn: psycopg.Connection, intent_id: int) -> bool:
    """外部 POST 即将开始的唯一 CAS：SENDING（已准备）-> UNKNOWN。

    ``submit_started_at`` 一旦写入即表示交易所可能已受理；此后永不重发，
    只允许只读恢复或期限后转人工处置。调用方不 commit。
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = 'UNKNOWN',
                submit_started_at = NOW(),
                last_reason = 'SUBMIT_IN_FLIGHT',
                last_detail = 'external POST about to start; never resend',
                updated_at = NOW()
            WHERE id = %s
              AND state = 'SENDING'
              AND venue_order_id IS NULL
              AND submit_prepared_at IS NOT NULL
              AND submit_started_at IS NULL
            """,
            (int(intent_id),),
        )
        return cur.rowcount == 1


def reject_prepared_sending_intent(
    conn: psycopg.Connection,
    intent_id: int,
    reason: str,
    detail: str | None = None,
) -> bool:
    """本地准备但从未开始外部 POST 的 SENDING 意图 CAS 为 REJECTED。

    只有 ``submit_prepared_at IS NOT NULL AND submit_started_at IS NULL`` 的
    新路径允许本地收敛；旧版/未准备 SENDING 仍走既有 SENDING 超时语义。
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = 'REJECTED',
                last_reason = %s,
                last_detail = %s,
                updated_at = NOW()
            WHERE id = %s
              AND state = 'SENDING'
              AND venue_order_id IS NULL
              AND submit_prepared_at IS NOT NULL
              AND submit_started_at IS NULL
            """,
            (reason[:64], (detail or "")[:4000] or None, int(intent_id)),
        )
        return cur.rowcount == 1


def escalate_unknown_to_manual_review(
    conn: psycopg.Connection,
    intent_id: int,
    reason: str,
    detail: str | None,
    raw: Any,
) -> bool:
    """UNKNOWN 超过人工处置期限后的确定性终态 CAS：UNKNOWN -> MANUAL_REVIEW。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = 'MANUAL_REVIEW',
                last_reason = %s,
                last_detail = %s,
                raw_last_response = %s::jsonb,
                updated_at = NOW()
            WHERE id = %s
              AND state = 'UNKNOWN'
            """,
            (
                reason[:64],
                (detail or "")[:4000] or None,
                None if raw is None else json.dumps(raw, ensure_ascii=False, default=str),
                int(intent_id),
            ),
        )
        return cur.rowcount == 1


def reject_manual_review_intent(
    conn: psycopg.Connection,
    intent_id: int,
    reason: str,
    detail: str | None = None,
) -> bool:
    """人工确认未提交：MANUAL_REVIEW 且无绑定/无成交 -> REJECTED 的 CAS。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = 'REJECTED',
                last_reason = %s,
                last_detail = %s,
                updated_at = NOW()
            WHERE id = %s
              AND state = 'MANUAL_REVIEW'
              AND venue_order_id IS NULL
              AND filled_contracts = 0
            """,
            (reason[:64], (detail or "")[:4000] or None, int(intent_id)),
        )
        return cur.rowcount == 1


def bind_manual_review_intent(
    conn: psycopg.Connection,
    intent_id: int,
    venue_order_id: str,
    raw: Any,
) -> bool:
    """人工绑定交易所订单：MANUAL_REVIEW 无绑定 -> OPEN + ordId 的 CAS。

    唯一约束冲突不在此吞掉，向上抛给调用方回滚并失败。调用方不 commit。
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = 'OPEN',
                venue_order_id = %s,
                last_reason = NULL,
                last_detail = NULL,
                raw_last_response = %s::jsonb,
                updated_at = NOW()
            WHERE id = %s
              AND state = 'MANUAL_REVIEW'
              AND venue_order_id IS NULL
            """,
            (
                str(venue_order_id),
                None if raw is None else json.dumps(raw, ensure_ascii=False, default=str),
                int(intent_id),
            ),
        )
        return cur.rowcount == 1


def mark_intent_cancel_sending(conn: psycopg.Connection, intent_id: int) -> bool:
    """CANCEL_PENDING -> CANCEL_SENDING 的 CAS：影响 1 行才发唯一一次撤单。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = 'CANCEL_SENDING',
                cancel_sent_at = NOW(),
                updated_at = NOW()
            WHERE id = %s AND state = 'CANCEL_PENDING'
            """,
            (intent_id,),
        )
        return cur.rowcount == 1


def set_order_status(
    conn: psycopg.Connection,
    order_id: int,
    status: str,
    *,
    reject_reason: Any = _UNSET,
) -> bool:
    sets = ["status = %s", "updated_at = NOW()"]
    params: list[Any] = [status]
    if reject_reason is not _UNSET:
        sets.append("reject_reason = %s")
        params.append(reject_reason)
    params.append(order_id)
    with conn.cursor() as cur:
        cur.execute(
            f"UPDATE orders SET {', '.join(sets)} WHERE id = %s",
            params,
        )
        return cur.rowcount > 0


def set_order_venue_binding(
    conn: psycopg.Connection,
    order_id: int,
    venue_order_id: str,
    venue: str = "DEEPCOIN",
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE orders
            SET venue_order_id = %s,
                venue = COALESCE(%s, venue),
                updated_at = NOW()
            WHERE id = %s
            """,
            (venue_order_id, venue, order_id),
        )


def load_trade_task(
    conn: psycopg.Connection, trade_task_id: int
) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, user_id, account_id, enabled, suspended_reason, archived,
                   execution_channel, execution_connection_id
            FROM trade_tasks
            WHERE id = %s
            """,
            (trade_task_id,),
        )
        row = cur.fetchone()
        return dict(row) if row is not None else None


def real_intent_conflict(
    conn: psycopg.Connection,
    *,
    account_id: int,
    inst_id: str,
    trade_task_id: int | None,
    exclude_intent_id: int,
) -> str | None:
    """返回开盘前的 D3/未知单冲突码（D3_TRADE_OCCUPIED / UNKNOWN_ORDER_PENDING）。"""
    if not submit_intent_table_exists(conn):
        return None
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT 1
            FROM order_submit_intents
            WHERE account_id = %s
              AND inst_id = %s
              AND state NOT IN ('FILLED', 'CANCELED', 'REJECTED')
              AND id <> %s
              AND trade_task_id IS DISTINCT FROM %s::bigint
            LIMIT 1
            """,
            (account_id, inst_id, exclude_intent_id, trade_task_id),
        )
        if cur.fetchone() is not None:
            return "D3_TRADE_OCCUPIED"
        cur.execute(
            """
            SELECT 1
            FROM order_submit_intents
            WHERE account_id = %s
              AND inst_id = %s
              AND id <> %s
              AND trade_task_id IS NOT DISTINCT FROM %s::bigint
              AND state IN ('SENDING', 'UNKNOWN', 'MANUAL_REVIEW', 'BOOKING_HELD')
            LIMIT 1
            """,
            (account_id, inst_id, exclude_intent_id, trade_task_id),
        )
        if cur.fetchone() is not None:
            return "UNKNOWN_ORDER_PENDING"
    return None


def _mark_intent_booking_held(
    conn: psycopg.Connection,
    intent_id: int,
    code: str,
    detail: str,
    raw_fill: Any,
    *,
    current_state: str = "",
) -> None:
    terminal = str(current_state or "").upper() in ("FILLED", "CANCELED", "REJECTED")
    if terminal:
        # 终态不可被迟到成交入账异常降级；保留告警原因与原始回执。
        update_submit_intent(
            conn,
            intent_id,
            last_reason=code[:64],
            last_detail=(detail or code)[:4000],
            raw_last_response=raw_fill,
            expected_state=str(current_state),
        )
    else:
        update_submit_intent(
            conn,
            intent_id,
            state="BOOKING_HELD",
            last_reason=code[:64],
            last_detail=(detail or code)[:4000],
            raw_last_response=raw_fill,
        )
    conn.commit()


def _lock_intent_bucket(
    cur: psycopg.Cursor,
    intent: dict[str, Any],
) -> None:
    """F-34：按统一归属规则锁住本意图计入的资金桶行（不存在则无行可锁）。

    桶解析与 Java issue/consume 一致：显式 ``intent.allocation_id`` 优先；
    否则按 ``trade_task_id`` 读取任务的 ``allocation_id``；任务无
    ``allocation_id`` 时按 ``(task.account_id, task.strategy_id)`` 回退同桶
    （调用方已按 intents → accounts → orders → strategy_allocations → positions
    的固定锁序进入本函数）。无 allocation 且无任务归属的意图不是 F-34
    贡献者，不锁桶。
    """
    allocation_id = intent.get("allocation_id")
    if allocation_id is not None:
        cur.execute(
            "SELECT id FROM strategy_allocations WHERE id = %s FOR UPDATE",
            (int(allocation_id),),
        )
        cur.fetchone()
        return
    trade_task_id = intent.get("trade_task_id")
    if trade_task_id is None:
        return
    cur.execute(
        """
        SELECT allocation_id, strategy_id, account_id
        FROM trade_tasks
        WHERE id = %s
        """,
        (int(trade_task_id),),
    )
    task = cur.fetchone()
    if task is None:
        return
    task_allocation_id = task.get("allocation_id")
    if task_allocation_id is not None:
        cur.execute(
            "SELECT id FROM strategy_allocations WHERE id = %s FOR UPDATE",
            (int(task_allocation_id),),
        )
        cur.fetchone()
        return
    strategy_id = task.get("strategy_id")
    if strategy_id is None:
        return
    account_id = task.get("account_id")
    if account_id is None:
        account_id = intent.get("account_id")
    if account_id is None:
        return
    cur.execute(
        """
        SELECT id
        FROM strategy_allocations
        WHERE account_id = %s AND strategy_id = %s
        FOR UPDATE
        """,
        (int(account_id), int(strategy_id)),
    )
    cur.fetchone()


def apply_perp_fill(
    conn: psycopg.Connection,
    intent_id: int,
    fill: dict[str, Any],
) -> str:
    """把一笔 Deepcoin 永续成交入账；返回 APPLIED / DUPLICATE / HELD。

    每笔成交一个事务：先锁意图行，再按 (venue, venue_trade_id) 去重；重复推送
    直接回滚跳过。校验/计算失败回滚该笔并置意图为 BOOKING_HELD（保留原始回执）。
    """
    intent_id = int(intent_id)
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT {_SUBMIT_INTENT_COLUMNS} FROM order_submit_intents WHERE id = %s FOR UPDATE",
                (intent_id,),
            )
            row = cur.fetchone()
            if row is None:
                conn.rollback()
                raise IntentNotFound(f"submit intent id={intent_id} not found")
            intent = dict(row)

            trade_id = ""
            if isinstance(fill, dict):
                trade_id = str(fill.get("tradeId") or "").strip()
            if trade_id:
                cur.execute(
                    """
                    SELECT 1
                    FROM fills
                    WHERE venue = 'DEEPCOIN' AND venue_trade_id = %s
                    LIMIT 1
                    """,
                    (trade_id,),
                )
                if cur.fetchone() is not None:
                    conn.rollback()
                    return "DUPLICATE"

            trade_task_id = (
                None if intent.get("trade_task_id") is None else int(intent["trade_task_id"])
            )
            if trade_task_id is not None:
                trade_scoped = _require_trade_scope_schema(conn)
            else:
                trade_scoped = position_trade_task_schema_ready(conn)

            cur.execute(
                "SELECT cash FROM accounts WHERE id = %s FOR UPDATE",
                (intent["account_id"],),
            )
            acct = cur.fetchone()
            if acct is None:
                raise RuntimeError(f"account id={intent['account_id']} not found")
            cash = Decimal(str(acct["cash"]))

            cur.execute(
                "SELECT strategy_id FROM orders WHERE id = %s FOR UPDATE",
                (intent["order_id"],),
            )
            order_row = cur.fetchone()
            strategy_id = order_row["strategy_id"] if order_row is not None else None

            # F-34：桶级写者串行化，锁序 intents → accounts → orders →
            # strategy_allocations → positions；与 Java issue/consume 的
            # strategy_allocations FOR SHARE 冲突，防止旧快照新增贡献者。
            _lock_intent_bucket(cur, intent)

            pos_params: list[Any] = [
                intent["account_id"],
                intent["market_instrument_id"],
                intent["allocation_id"],
                intent["direction"],
            ]
            pos_scope = ""
            if trade_scoped:
                pos_scope = " AND trade_task_id IS NOT DISTINCT FROM %s::bigint"
                pos_params.append(trade_task_id)
            cur.execute(
                f"""
                SELECT id, quantity, avg_price, direction, leverage, margin
                FROM positions
                WHERE account_id = %s
                  AND instrument_id = %s
                  AND allocation_id IS NOT DISTINCT FROM %s::bigint
                  AND direction = %s{pos_scope}
                FOR UPDATE
                """,
                pos_params,
            )
            pos_row = cur.fetchone()
            position = None
            if pos_row is not None:
                position = perp_ledger.PerpPosition(
                    quantity=Decimal(str(pos_row["quantity"])),
                    avg_price=Decimal(str(pos_row["avg_price"])),
                    direction=str(pos_row["direction"]),
                    leverage=int(pos_row["leverage"]),
                    margin=Decimal(str(pos_row["margin"])),
                )

            try:
                result = perp_ledger.compute_perp_fill(
                    intent=intent,
                    fill=fill,
                    cash=cash,
                    position=position,
                )
            except perp_ledger.BookingError as ex:
                conn.rollback()
                _mark_intent_booking_held(
                    conn,
                    intent_id,
                    ex.code,
                    ex.detail,
                    fill,
                    current_state=str(intent.get("state") or ""),
                )
                return "HELD"

            data = result.fill
            cur.execute(
                """
                INSERT INTO fills (
                    order_id, quantity, price, fee,
                    direction, position_effect, leverage,
                    venue, venue_trade_id, fee_ccy, contracts, realized_pnl
                ) VALUES (
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    'DEEPCOIN', %s, %s, %s, %s
                )
                ON CONFLICT (venue, venue_trade_id) WHERE venue_trade_id IS NOT NULL
                DO NOTHING
                RETURNING id
                """,
                (
                    intent["order_id"],
                    data.base_qty,
                    data.price,
                    data.fee,
                    intent["direction"],
                    intent["position_effect"],
                    int(intent["leverage"]),
                    data.trade_id,
                    data.fee_ccy,
                    data.contracts,
                    result.realized_pnl,
                ),
            )
            if cur.fetchone() is None:
                conn.rollback()
                return "DUPLICATE"

            cur.execute(
                "UPDATE accounts SET cash = %s WHERE id = %s",
                (result.cash, intent["account_id"]),
            )
            if result.position is None:
                if pos_row is not None:
                    cur.execute("DELETE FROM positions WHERE id = %s", (pos_row["id"],))
            else:
                new_pos = result.position
                liq_price = matching.liquidation_price(
                    new_pos.avg_price, new_pos.direction, new_pos.leverage
                )
                if pos_row is not None:
                    cur.execute(
                        """
                        UPDATE positions
                        SET quantity = %s,
                            avg_price = %s,
                            strategy_id = %s,
                            direction = %s,
                            leverage = %s,
                            margin = %s,
                            liquidation_price = %s
                        WHERE id = %s
                        """,
                        (
                            new_pos.quantity,
                            new_pos.avg_price,
                            strategy_id,
                            new_pos.direction,
                            new_pos.leverage,
                            new_pos.margin,
                            liq_price,
                            pos_row["id"],
                        ),
                    )
                else:
                    insert_columns = [
                        "account_id",
                        "instrument_id",
                        "allocation_id",
                        "quantity",
                        "avg_price",
                        "strategy_id",
                        "direction",
                        "leverage",
                        "margin",
                        "liquidation_price",
                    ]
                    insert_values: list[Any] = [
                        intent["account_id"],
                        intent["market_instrument_id"],
                        intent["allocation_id"],
                        new_pos.quantity,
                        new_pos.avg_price,
                        strategy_id,
                        new_pos.direction,
                        new_pos.leverage,
                        new_pos.margin,
                        liq_price,
                    ]
                    if trade_scoped:
                        insert_columns.append("trade_task_id")
                        insert_values.append(trade_task_id)
                    placeholders = ", ".join("%s" for _ in insert_columns)
                    cur.execute(
                        f"INSERT INTO positions ({', '.join(insert_columns)}) "
                        f"VALUES ({placeholders})",
                        insert_values,
                    )

            if str(intent.get("position_effect") or "").upper() == "OPEN":
                cur.execute(
                    """
                    UPDATE orders
                    SET margin = COALESCE(margin, 0) + %s,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (result.order_margin_add, intent["order_id"]),
                )

            totals = perp_ledger.merge_intent_totals(
                filled_contracts=intent.get("filled_contracts") or 0,
                avg_fill_px=intent.get("avg_fill_px"),
                fee_total=intent.get("fee_total") or 0,
                realized_pnl=intent.get("realized_pnl") or 0,
                add_contracts=data.contracts,
                fill_px=data.price,
                add_fee=data.fee,
                add_realized_pnl=result.realized_pnl,
            )
            cur.execute(
                """
                UPDATE order_submit_intents
                SET filled_contracts = %s,
                    avg_fill_px = %s,
                    fee_total = %s,
                    fee_ccy = 'USDT',
                    realized_pnl = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (
                    totals.filled_contracts,
                    totals.avg_fill_px,
                    totals.fee_total,
                    totals.realized_pnl,
                    intent_id,
                ),
            )
        conn.commit()
        return "APPLIED"
    except IntentNotFound:
        raise
    except Exception:
        conn.rollback()
        raise
