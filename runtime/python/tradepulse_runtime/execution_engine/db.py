"""PostgreSQL access for PAPER execution engine."""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping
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


# Worker claim lease: 会话级 advisory lock，只用于串行化同一 NEW 订单的
# Python worker 认领。命名空间独立于事务级桶门（``tradepulse:execution-bucket``），
# 且认领阶段绝不对 orders 取业务行锁，避免在取得桶门前持有订单行锁。
ORDER_CLAIM_LEASE_PREFIX = "tradepulse:execution-order-claim:v1:"
_ORDER_CLAIM_RELEASE_SQL = (
    "SELECT pg_advisory_unlock(hashtextextended(%s::text, 0)) AS released"
)


def order_claim_key(order_id: Any) -> str:
    """规范订单认领租约键：``tradepulse:execution-order-claim:v1:<orderId>``。"""
    if order_id is None or isinstance(order_id, bool):
        raise ValueError(f"order claim id invalid: {order_id!r}")
    try:
        parsed = int(order_id)
    except (TypeError, ValueError) as ex:
        raise ValueError(f"order claim id invalid: {order_id!r}") from ex
    if parsed <= 0:
        raise ValueError(f"order claim id must be positive: {order_id!r}")
    return f"{ORDER_CLAIM_LEASE_PREFIX}{parsed}"


def release_order_claim(conn: psycopg.Connection, order_id: int) -> bool:
    """释放会话级订单认领租约；未持有时返回 False，失败不抛异常。

    租约是会话级的（非事务级），commit/rollback 不会释放，必须显式调用本函数
    或关闭连接。释放失败不得中断 worker 循环。
    """
    try:
        key = order_claim_key(order_id)
    except ValueError:
        logger.warning("release order claim skipped invalid order_id=%r", order_id)
        return False
    try:
        with conn.cursor() as cur:
            cur.execute(_ORDER_CLAIM_RELEASE_SQL, (key,))
            row = cur.fetchone()
    except Exception:  # noqa: BLE001
        logger.warning(
            "release order claim failed order_id=%s", order_id, exc_info=True
        )
        return False
    if row is None:
        return False
    if isinstance(row, dict):
        return bool(row.get("released"))
    if isinstance(row, (tuple, list)):
        return bool(row[0]) if row else False
    try:
        return bool(row["released"])
    except (TypeError, KeyError, IndexError):
        return bool(row)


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
    order_id: int | None = None
    try:
        with conn.cursor() as cur:
            # Candidates are materialized (ordered, no locks) before the outer
            # filter evaluates pg_try_advisory_lock row by row; LIMIT 1 stops
            # at the first successful lease, so later candidates never get
            # locked and a held candidate is skipped for the next NEW order.
            cur.execute(
                f"""
                WITH candidates AS MATERIALIZED (
                    SELECT o.id
                    FROM orders o
                    WHERE o.status = 'NEW' AND o.mode IN ('PAPER', 'LIVE')
                      AND (
                        COALESCE(o.order_type, 'MARKET') <> 'LIMIT'
                        OR o.updated_at <= NOW() - INTERVAL '2 seconds'
                      ){extra_predicate}
                    ORDER BY o.id
                )
                SELECT c.id
                FROM candidates c
                WHERE pg_try_advisory_lock(
                    hashtextextended(%s::text || c.id::text, 0)
                )
                LIMIT 1
                """,
                (ORDER_CLAIM_LEASE_PREFIX,),
            )
            row = cur.fetchone()
            if row is None:
                conn.commit()
                return None
            order_id = int(row["id"])
            return _fetch_order(cur, order_id)
    except Exception:
        if order_id is not None:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            release_order_claim(conn, order_id)
        raise


def claim_public_id(conn: psycopg.Connection, public_id: str) -> dict[str, Any] | None:
    """Claim a specific NEW order (smoke / tests) via session lease, no row lock."""
    order_id: int | None = None
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                WITH candidate AS MATERIALIZED (
                    SELECT o.id
                    FROM orders o
                    WHERE o.public_id = %s::uuid
                      AND o.status = 'NEW'
                      AND o.mode IN ('PAPER', 'LIVE')
                )
                SELECT c.id
                FROM candidate c
                WHERE pg_try_advisory_lock(
                    hashtextextended(%s::text || c.id::text, 0)
                )
                LIMIT 1
                """,
                (public_id, ORDER_CLAIM_LEASE_PREFIX),
            )
            row = cur.fetchone()
            if row is None:
                conn.commit()
                return None
            order_id = int(row["id"])
            return _fetch_order(cur, order_id)
    except Exception:
        if order_id is not None:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            release_order_claim(conn, order_id)
        raise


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
    through ``apply_perp_fill`` (which takes the transaction-level account and
    bucket advisory gates before any row lock); Java forces REAL task orders to
    venue DEEPCOIN and live spot orders to BINANCE/OKX. Real task positions are
    therefore never written here. F-42: this path still updates
    ``accounts.cash`` and shares the account cash scope with REAL booking, so
    after the metadata-only schema readiness check and before the first
    business SQL/write it takes the account-level advisory gate via
    ``lock_execution_accounts``; it is not a REAL bucket contributor and does
    not take a bucket gate.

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
    # F-42：schema readiness 仅查元数据；在任何业务 SQL/写入前取账户门。
    # 本路径不贡献 REAL 资金桶，故只取账户门，不取桶门。
    lock_execution_accounts(conn, [account_id])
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
    not F-34 bucket contributors. F-42: this path updates ``accounts.cash`` and
    shares the account cash scope with REAL booking, so after the metadata-only
    schema readiness check and before the first business SQL/write it takes the
    account-level advisory gate via ``lock_execution_accounts``; it remains a
    non-REAL-bucket path and does not take a bucket gate.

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
    # F-42：schema readiness 仅查元数据；在任何业务 SQL/写入前取账户门。
    # 本路径不贡献 REAL 资金桶，故只取账户门，不取桶门。
    lock_execution_accounts(conn, [account_id])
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


# ---------------------------------------------------------------------------
# F-34/F-42 资金桶与账户级串行门（跨 Java/Python 同一规范键空间）
# ---------------------------------------------------------------------------
#
# 账户规范键：``account_id``，用于串行化共享同一账户现金/分配总额口径的写者；
# 桶规范键：有效资金桶 ``(account_id, strategy_id)``。Java 与 Python 在进入任何
# 桶相关评估/写入事务时，必须先对去重、按全序排序后的键取得事务级 advisory
# gate，并持有到 commit/rollback：
#
#   SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))
#   -- 账户门参数严格为 tradepulse:execution-account:v1:<accountId>
#   -- 桶门参数严格为 tradepulse:execution-bucket:v1:<accountId>:<strategyId>
#
# 全局全序：先按 account_id 升序取得全部账户门，再按 (account_id, strategy_id)
# 升序取得全部桶门；桶门总是伴随同账户账户门先取。门必须先于
# intent/account/order/task/position 等任何业务行锁取得；门内只做短数据库读写，
# 禁止外部 HTTP/阻塞 I/O；门后必须从权威表重读意图/归属/持仓，若账户或桶键
# 集合变化则回滚失败关闭。事务级 advisory lock 随事务结束自动释放。
#
# Python 入口清单（均先/在首个业务行锁前取同一门，门后重读，门内无 HTTP）：
# - apply_perp_fill：unlocked 读取意图提示并校验 hint account_id → 统一门先取
#   hint/桶派生账户门（即使无桶键也取 hint 账户门）再取桶门 → FOR UPDATE 重读
#   意图并复核 account_id/桶键未变 → 去重/锁账户/订单/持仓/写入/commit；
#   BookingError 在新事务经 _mark_intent_booking_held 重新取门做条件 CAS。
# - update_submit_intent 与直接 UPDATE helper：reject_unsent_sending_intent、
#   mark_submit_prepared、mark_submit_started、reject_prepared_sending_intent、
#   escalate_unknown_to_manual_review、reject_manual_review_intent、
#   bind_manual_review_intent、mark_intent_cancel_sending（内部先取门再 UPDATE；
#   经 lock_execution_buckets 自动先取桶键派生账户门。空桶键的 legacy 意图不
#   贡献桶且不改账户现金/归属，直接返回不取门）。
# - real_execution.process_real_order block d：mark_submitted 前取门并持有到
#   commit；准入/交易所快照/下单 HTTP 均在无门阶段。
# - real_execution.resolve_manual_review_intent：unlocked 读与形状校验 →
#   bind 的只读 get_order HTTP（无门无行锁）→ 取门 → FOR UPDATE 重读复核 →
#   条件 CAS reject/bind + 订单更新 commit。
# - real_execution 对账/恢复/撤单/人工升级各写路径：所有意图写经上述 helper
#   或 update_submit_intent 取门，成交写经 apply_perp_fill 取门；外部 HTTP 均
#   在写 helper 之前/事务外完成，不跨门持有。
# - apply_fill / apply_margin_fill：legacy spot/PAPER/liquidation 非 REAL 桶
#   贡献路径（REAL 订单强制 DEEPCOIN 并由 apply_perp_fill 入账），不取桶门；
#   但它们会 UPDATE accounts.cash，与 REAL 入账共享账户现金口径，故在 schema
#   readiness 检查后、第一条业务 SQL/写入前调用 lock_execution_accounts 取账户门。
# - engine._execute_spot_paper_fill / _execute_margin_paper_fill / apply_live_fill
#   与 liquidation._liquidate_position：在 load_account_position /
#   load_margin_position 的 FOR UPDATE 行锁前先调用 lock_execution_accounts
#   取账户门（同事务内 apply_fill/apply_margin_fill 再次取同键幂等）。

ACCOUNT_GATE_PREFIX = "tradepulse:execution-account:v1:"
BUCKET_GATE_PREFIX = "tradepulse:execution-bucket:v1:"
_BUCKET_GATE_CURRENT_LOCK_TIMEOUT_SQL = (
    "SELECT current_setting('lock_timeout') AS previous_timeout"
)
_BUCKET_GATE_LOCK_TIMEOUT_SQL = "SET LOCAL lock_timeout = '3s'"
_BUCKET_GATE_RESTORE_LOCK_TIMEOUT_SQL = (
    "SELECT set_config('lock_timeout', %s, true)"
)
_BUCKET_GATE_LOCK_SQL = (
    "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))"
)

# 自动恢复路径允许写 BOOKING_HELD 的普通非人工非终态来源；绝不包含
# MANUAL_REVIEW / BOOKING_HELD / FILLED / CANCELED / REJECTED。
BOOKING_HELD_SOURCE_STATES = (
    "PENDING",
    "SENDING",
    "UNKNOWN",
    "OPEN",
    "PARTIAL",
    "CANCEL_PENDING",
    "CANCEL_SENDING",
)
# 人工终态/终态只允许条件 CAS 更新审计字段，绝不修改 state。
_BOOKING_HELD_AUDIT_ONLY_STATES = (
    "FILLED",
    "CANCELED",
    "REJECTED",
    "MANUAL_REVIEW",
    "BOOKING_HELD",
)


class BucketGateError(RuntimeError):
    """资金桶串行门取门/解析失败；失败关闭，调用方不得继续写入。"""


def _bucket_gate_id(value: Any, name: str) -> int:
    if value is None or isinstance(value, bool):
        raise BucketGateError(f"bucket gate {name} invalid: {value!r}")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as ex:
        raise BucketGateError(f"bucket gate {name} invalid: {value!r}") from ex
    if parsed <= 0:
        raise BucketGateError(f"bucket gate {name} must be positive: {value!r}")
    return parsed


def account_gate_key(account_id: Any) -> str:
    """生成与 Java 逐字一致的规范账户门键。"""
    account = _bucket_gate_id(account_id, "account_id")
    return f"{ACCOUNT_GATE_PREFIX}{account}"


def bucket_gate_key(account_id: Any, strategy_id: Any) -> str:
    """生成与 Java 逐字一致的规范桶门键。"""
    account = _bucket_gate_id(account_id, "account_id")
    strategy = _bucket_gate_id(strategy_id, "strategy_id")
    return f"{BUCKET_GATE_PREFIX}{account}:{strategy}"


def _normalize_bucket_gate_key(key: Any) -> tuple[int, int]:
    if isinstance(key, str):
        text = key.strip()
        if not text.startswith(BUCKET_GATE_PREFIX):
            raise BucketGateError(f"bucket gate key prefix invalid: {key!r}")
        body = text[len(BUCKET_GATE_PREFIX) :]
        parts = body.split(":")
        if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
            raise BucketGateError(f"bucket gate key format invalid: {key!r}")
        account = _bucket_gate_id(parts[0], "account_id")
        strategy = _bucket_gate_id(parts[1], "strategy_id")
        return account, strategy
    if isinstance(key, (tuple, list)) and len(key) == 2:
        return (
            _bucket_gate_id(key[0], "account_id"),
            _bucket_gate_id(key[1], "strategy_id"),
        )
    raise BucketGateError(f"bucket gate key invalid: {key!r}")


def _bucket_gate_previous_lock_timeout(cur: Any) -> str:
    """读取当前事务 lock_timeout 原值，兼容 dict 行与普通 tuple 行。"""
    cur.execute(_BUCKET_GATE_CURRENT_LOCK_TIMEOUT_SQL)
    row = cur.fetchone()
    if row is None:
        raise BucketGateError(
            "bucket gate lock_timeout current_setting returned no row"
        )
    if isinstance(row, dict):
        value = row.get("previous_timeout")
    elif isinstance(row, (tuple, list)):
        value = row[0] if row else None
    else:
        try:
            value = row["previous_timeout"]
        except (TypeError, KeyError, IndexError):
            value = None
    if value is None:
        raise BucketGateError(
            "bucket gate lock_timeout current_setting missing value"
        )
    return str(value)


def _normalize_account_gate_ids(account_ids: Any) -> set[int]:
    try:
        items = list(account_ids)
    except Exception as ex:
        raise BucketGateError(
            f"account gate account_ids invalid: {ex}"
        ) from ex
    return {_bucket_gate_id(item, "account_id") for item in items}


def _normalize_bucket_gate_keys(keys: Any) -> list[tuple[int, int]]:
    try:
        items = list(keys)
    except Exception as ex:
        raise BucketGateError(f"bucket gate keys invalid: {ex}") from ex
    return sorted(
        {_normalize_bucket_gate_key(item) for item in items},
        key=lambda pair: (pair[0], pair[1]),
    )


def _safe_gate_rollback(conn: Any) -> None:
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001
        pass


def _lock_execution_gates(
    conn: psycopg.Connection,
    account_ids: Any,
    bucket_keys: Any,
) -> tuple[tuple[int, ...], tuple[tuple[int, int], ...]]:
    """按全局全序取得账户门与桶门；返回归一化排序后的 (accounts, buckets)。

    全局顺序固定为：读取并设置 3s lock_timeout → 按 account_id 升序去重取全部
    账户门（显式账户与桶键涉及的账户取并集，保证桶门总伴随同账户账户门先取）
    → 按 ``(account_id, strategy_id)`` 升序去重取全部桶门 → 恢复原
    lock_timeout。空集合不执行任何 SQL；校验/取门异常先回滚再抛
    ``BucketGateError``，异常后不恢复 timeout。
    """
    try:
        normalized_accounts = _normalize_account_gate_ids(account_ids)
        normalized_buckets = _normalize_bucket_gate_keys(bucket_keys)
        normalized_accounts.update(
            account_id for account_id, _ in normalized_buckets
        )
        accounts = tuple(sorted(normalized_accounts))
    except Exception as ex:
        _safe_gate_rollback(conn)
        if isinstance(ex, BucketGateError):
            raise
        raise BucketGateError(f"bucket gate keys invalid: {ex}") from ex
    if not accounts and not normalized_buckets:
        return (), ()
    try:
        with conn.cursor() as cur:
            previous_lock_timeout = _bucket_gate_previous_lock_timeout(cur)
            cur.execute(_BUCKET_GATE_LOCK_TIMEOUT_SQL)
            for account_id in accounts:
                cur.execute(
                    _BUCKET_GATE_LOCK_SQL,
                    (account_gate_key(account_id),),
                )
            for account_id, strategy_id in normalized_buckets:
                cur.execute(
                    _BUCKET_GATE_LOCK_SQL,
                    (bucket_gate_key(account_id, strategy_id),),
                )
            cur.execute(
                _BUCKET_GATE_RESTORE_LOCK_TIMEOUT_SQL,
                (previous_lock_timeout,),
            )
    except BucketGateError:
        _safe_gate_rollback(conn)
        raise
    except psycopg.Error as ex:
        _safe_gate_rollback(conn)
        raise BucketGateError(
            f"bucket gate lock failed: {type(ex).__name__}"
        ) from ex
    except Exception as ex:
        _safe_gate_rollback(conn)
        raise BucketGateError(
            f"bucket gate lock failed: {type(ex).__name__}"
        ) from ex
    return accounts, tuple(normalized_buckets)


def lock_execution_buckets(
    conn: psycopg.Connection,
    keys: Any,
) -> tuple[tuple[int, int], ...]:
    """按全序取得事务级资金桶 advisory gate；返回去重排序后的规范键对。

    ``keys`` 的元素可以是 ``(account_id, strategy_id)`` 或规范键字符串。
    空集合不取门。自动派生这些桶键涉及的去重升序 account_id，先取同账户
    账户门再取桶门；取门期间临时设置 3s 事务级 lock_timeout，全部新门取得后
    在同一事务内恢复原值，不泄漏给后续业务行锁。取门超时/死锁/校验失败
    一律回滚并抛 ``BucketGateError``。
    """
    _, normalized_buckets = _lock_execution_gates(conn, (), keys)
    return normalized_buckets


def lock_execution_accounts(
    conn: psycopg.Connection,
    account_ids: Any,
) -> tuple[int, ...]:
    """按全序取得事务级账户 advisory gate；返回去重排序后的正整数账户元组。

    供无桶键但会改变账户现金/分配总额口径的入口显式取账户门。空集合不取门。
    取门期间临时设置 3s 事务级 lock_timeout，全部取得后在同一事务内恢复原值；
    校验/取门失败一律先回滚再抛 ``BucketGateError``。事务级 advisory lock 在同
    事务内重复请求同一账户键是幂等（可重入）的，调用方与写函数可各取一次。
    """
    accounts, _ = _lock_execution_gates(conn, account_ids, ())
    return accounts


def lock_execution_gates(
    conn: psycopg.Connection,
    account_ids: Any,
    bucket_keys: Any,
) -> tuple[tuple[int, ...], tuple[tuple[int, int], ...]]:
    """公有封装：按全序取得账户门→桶门（供保护执行器等写入路径复用）。"""
    return _lock_execution_gates(conn, account_ids, bucket_keys)


def resolve_protection_bucket_keys(
    conn: psycopg.Connection,
    protection_or_row: Any,
) -> tuple[tuple[int, int], ...]:
    """解析保护行相关的规范桶键集合（只读，不加行锁，与意图口径一致）。"""
    if isinstance(protection_or_row, dict):
        protection = protection_or_row
    else:
        protection_id = int(protection_or_row)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, account_id, allocation_id, trade_task_id
                FROM position_protections
                WHERE id = %s
                """,
                (protection_id,),
            )
            row = cur.fetchone()
        if row is None:
            return ()
        protection = dict(row)
    keys: set[tuple[int, int]] = set()
    protection_account_id = protection.get("account_id")
    effective_account_id = protection_account_id
    task: dict[str, Any] | None = None
    task_id: int | None = None
    trade_task_id = protection.get("trade_task_id")
    if trade_task_id is not None:
        task_id = _bucket_gate_id(trade_task_id, "trade_task_id")
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT allocation_id, account_id, strategy_id
                FROM trade_tasks
                WHERE id = %s
                """,
                (task_id,),
            )
            task_row = cur.fetchone()
        if task_row is None:
            raise BucketGateError(
                f"trade_tasks id={task_id} not found for bucket gate"
            )
        task = dict(task_row)
        task_account_id = task.get("account_id")
        task_strategy_id = task.get("strategy_id")
        if task_account_id is not None:
            effective_account_id = task_account_id
        elif protection_account_id is None:
            effective_account_id = None
        if effective_account_id is None or task_strategy_id is None:
            raise BucketGateError(
                f"trade_task id={task_id} missing account/strategy for bucket gate"
            )
        keys.add(
            (
                _bucket_gate_id(effective_account_id, "account_id"),
                _bucket_gate_id(task_strategy_id, "strategy_id"),
            )
        )
    allocation_id = protection.get("allocation_id")
    if allocation_id is not None:
        keys.add(
            _load_bucket_row_key(
                conn,
                allocation_id,
                source="protection",
                expected_account_id=effective_account_id,
            )
        )
    if task is not None:
        task_allocation_id = task.get("allocation_id")
        if task_allocation_id is not None:
            keys.add(
                _load_bucket_row_key(
                    conn,
                    task_allocation_id,
                    source=f"trade_task {task_id}",
                    expected_account_id=effective_account_id,
                )
            )
    return tuple(sorted(keys, key=lambda pair: (pair[0], pair[1])))


class ProtectionLegNotFound(RuntimeError):
    """保护腿不存在（apply_protection_fill 输入非法）。"""


def _load_bucket_row_key(
    conn: psycopg.Connection,
    allocation_id: Any,
    *,
    source: str,
    expected_account_id: Any = None,
) -> tuple[int, int]:
    allocation = _bucket_gate_id(allocation_id, "allocation_id")
    with conn.cursor() as cur:
        cur.execute(
            "SELECT account_id, strategy_id FROM strategy_allocations WHERE id = %s",
            (allocation,),
        )
        row = cur.fetchone()
    if row is None:
        raise BucketGateError(
            f"{source} allocation_id={allocation} not found in strategy_allocations"
        )
    if row.get("account_id") is None or row.get("strategy_id") is None:
        raise BucketGateError(
            f"strategy_allocations id={allocation} missing bucket identity"
        )
    owner_account_id = _bucket_gate_id(row["account_id"], "account_id")
    owner_strategy_id = _bucket_gate_id(row["strategy_id"], "strategy_id")
    if expected_account_id is not None:
        expected = _bucket_gate_id(expected_account_id, "account_id")
        if owner_account_id != expected:
            raise BucketGateError(
                f"{source} allocation_id={allocation} belongs to account "
                f"{owner_account_id}, expected {expected}"
            )
    return owner_account_id, owner_strategy_id


def resolve_intent_bucket_keys(
    conn: psycopg.Connection,
    intent_or_row: Any,
) -> tuple[tuple[int, int], ...]:
    """解析意图相关的规范桶键集合（只读，不加行锁）。

    - 显式 ``intent.allocation_id``：读取对应 ``strategy_allocations`` 行的
      ``(account_id, strategy_id)``；行缺失或账户归属与意图/任务账户不一致
      时失败关闭。
    - 另按 ``trade_task_id`` 解析任务归属：任务身份/回退键
      ``(task.account_id 或 intent.account_id, task.strategy_id)`` **始终**
      纳入（与 Java ``ExecutionBucketKeyResolver.resolveKeys`` 一致）；任务
      显式 ``allocation_id`` 另取对应桶行键（行缺失/账户不一致失败关闭）。
      任务行缺 account/strategy 无法形成规范键时失败关闭。
    - 意图既无 allocation 也无 trade_task_id：legacy 非桶贡献者，返回空元组。
    - 有效桶键与身份/显式桶键不同时全部纳入，去重并按
      ``(account_id, strategy_id)`` 全序返回，调用方同事务取得全部门键。
    """
    if isinstance(intent_or_row, dict):
        intent = intent_or_row
    else:
        intent_id = int(intent_or_row)
        if not submit_intent_table_exists(conn):
            return ()
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, account_id, allocation_id, trade_task_id
                FROM order_submit_intents
                WHERE id = %s
                """,
                (intent_id,),
            )
            row = cur.fetchone()
        if row is None:
            return ()
        intent = dict(row)

    keys: set[tuple[int, int]] = set()
    intent_account_id = intent.get("account_id")
    effective_account_id = intent_account_id
    task: dict[str, Any] | None = None
    task_id: int | None = None
    trade_task_id = intent.get("trade_task_id")
    if trade_task_id is not None:
        task_id = _bucket_gate_id(trade_task_id, "trade_task_id")
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT allocation_id, account_id, strategy_id
                FROM trade_tasks
                WHERE id = %s
                """,
                (task_id,),
            )
            task_row = cur.fetchone()
        if task_row is None:
            raise BucketGateError(
                f"trade_tasks id={task_id} not found for bucket gate"
            )
        task = dict(task_row)
        task_account_id = task.get("account_id")
        task_strategy_id = task.get("strategy_id")
        if task_account_id is not None:
            effective_account_id = task_account_id
        elif intent_account_id is None:
            effective_account_id = None
        if effective_account_id is None or task_strategy_id is None:
            raise BucketGateError(
                f"trade_task id={task_id} missing account/strategy for bucket gate"
            )
        keys.add(
            (
                _bucket_gate_id(effective_account_id, "account_id"),
                _bucket_gate_id(task_strategy_id, "strategy_id"),
            )
        )

    allocation_id = intent.get("allocation_id")
    if allocation_id is not None:
        keys.add(
            _load_bucket_row_key(
                conn,
                allocation_id,
                source="intent",
                expected_account_id=effective_account_id,
            )
        )
    if task is not None:
        task_allocation_id = task.get("allocation_id")
        if task_allocation_id is not None:
            keys.add(
                _load_bucket_row_key(
                    conn,
                    task_allocation_id,
                    source=f"trade_task {task_id}",
                    expected_account_id=effective_account_id,
                )
            )
    return tuple(sorted(keys, key=lambda pair: (pair[0], pair[1])))


def acquire_intent_bucket_gate(
    conn: psycopg.Connection, intent_id: int
) -> tuple[tuple[int, int], ...]:
    """在事务内先解析并取得意图规范桶门，门后重读核对键集合未变。

    非空桶键经 ``lock_execution_buckets`` 自动先取桶键派生的账户门再取桶门；
    表不存在/意图不存在/无贡献键（legacy 非桶贡献意图）时安全退化为空元组
    且不取门（不抛异常），因为此类调用只更新意图元数据，不改账户现金/桶归属。
    取门超时、解析失败或门后归属变化时回滚并抛 ``BucketGateError``（失败关闭）。
    调用方必须确保调用前未持有业务行锁；返回后门持有到事务 commit/rollback。
    """
    intent_id = int(intent_id)
    if not submit_intent_table_exists(conn):
        return ()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, account_id, allocation_id, trade_task_id
                FROM order_submit_intents
                WHERE id = %s
                """,
                (intent_id,),
            )
            row = cur.fetchone()
        if row is None:
            return ()
        keys = resolve_intent_bucket_keys(conn, dict(row))
        if not keys:
            return ()
        acquired = lock_execution_buckets(conn, keys)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, account_id, allocation_id, trade_task_id
                FROM order_submit_intents
                WHERE id = %s
                """,
                (intent_id,),
            )
            fresh_row = cur.fetchone()
        if fresh_row is None:
            raise BucketGateError(
                f"submit intent id={intent_id} disappeared during bucket gate"
            )
        fresh_keys = resolve_intent_bucket_keys(conn, dict(fresh_row))
        if fresh_keys != keys:
            raise BucketGateError(
                f"submit intent id={intent_id} bucket keys changed under gate: "
                f"{keys} -> {fresh_keys}"
            )
        return acquired
    except BucketGateError:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise
    except psycopg.Error as ex:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise BucketGateError(
            f"bucket gate acquisition failed: {type(ex).__name__}"
        ) from ex


def update_submit_intent(
    conn: psycopg.Connection,
    intent_id: int,
    *,
    expected_state: str | None = None,
    expected_states: tuple[str, ...] | list[str] | None = None,
    **fields: Any,
) -> bool:
    """条件更新意图字段；返回是否恰好更新 1 行（不 commit）。

    写前先取得意图规范桶门（表/意图/无贡献键时安全退化），门后重读并核对
    桶键未变。若写入 ``BOOKING_HELD``，强制要求明确允许来源状态集合的 CAS，
    绝不从人工终态/终态/已绑定结果降级。
    """
    unknown = set(fields) - _INTENT_UPDATABLE_COLUMNS
    if unknown:
        raise ValueError(f"unsupported submit intent fields: {sorted(unknown)}")
    if str(fields.get("state") or "").upper() == "BOOKING_HELD":
        sources: list[str] = []
        if expected_state is not None:
            sources.append(str(expected_state).upper())
        if expected_states is not None:
            sources.extend(str(state).upper() for state in expected_states)
        if not sources:
            raise ValueError(
                "state=BOOKING_HELD requires explicit expected_state/expected_states CAS"
            )
        disallowed = sorted(
            {state for state in sources if state not in BOOKING_HELD_SOURCE_STATES}
        )
        if disallowed:
            raise ValueError(
                "state=BOOKING_HELD cannot transition from disallowed states: "
                f"{disallowed}"
            )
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
    acquire_intent_bucket_gate(conn, intent_id)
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
    acquire_intent_bucket_gate(conn, intent_id)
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
    acquire_intent_bucket_gate(conn, intent_id)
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
    acquire_intent_bucket_gate(conn, intent_id)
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
    acquire_intent_bucket_gate(conn, intent_id)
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
    acquire_intent_bucket_gate(conn, intent_id)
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
    acquire_intent_bucket_gate(conn, intent_id)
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
    acquire_intent_bucket_gate(conn, intent_id)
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
    acquire_intent_bucket_gate(conn, intent_id)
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
) -> str:
    """BookingError 后置 BOOKING_HELD：门后条件 CAS，失败关闭不覆盖人工终态。

    调用方必须先回滚原入账事务（释放门与行锁）；本函数在新事务中自行取得
    意图规范桶门（非空桶键经 lock_execution_buckets 自动先取派生账户门；
    legacy 空桶键只改意图审计/状态，不改账户现金/桶归属，故不取门），绝不再
    使用回滚前缓存的 ``current_state``。所有写入
    ``BOOKING_HELD`` 的更新只允许来自普通非人工非终态集合
    ``BOOKING_HELD_SOURCE_STATES``；若最新状态是人工终态/终态，仅允许按明确
    状态条件 CAS 更新审计字段（``last_reason/last_detail/raw_last_response``），
    绝不改 ``state``。

    返回 ``"HELD"`` 表示已进入 BOOKING_HELD；``"HELD_CONFLICT"`` 表示未改状态
    （人工终态/终态/并发变化），调用方不得误报 APPLIED，也不得重复入账。
    """
    intent_id = int(intent_id)
    reason = (code or "")[:64]
    detail_text = ((detail or code or "")[:4000]) or None
    raw_json = (
        None
        if raw_fill is None
        else json.dumps(raw_fill, ensure_ascii=False, default=str)
    )
    acquire_intent_bucket_gate(conn, intent_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = %s,
                last_reason = %s,
                last_detail = %s,
                raw_last_response = %s::jsonb,
                updated_at = NOW()
            WHERE id = %s
              AND state = ANY(%s)
            """,
            (
                "BOOKING_HELD",
                reason,
                detail_text,
                raw_json,
                intent_id,
                list(BOOKING_HELD_SOURCE_STATES),
            ),
        )
        transitioned = cur.rowcount == 1
    if transitioned:
        conn.commit()
        return "HELD"

    # 未进入 BOOKING_HELD：门内读取最新状态（不是回滚前缓存），仅对人工终态/
    # 终态做条件审计字段 CAS；0 行或意外状态均回滚失败关闭。
    with conn.cursor() as cur:
        cur.execute(
            "SELECT state FROM order_submit_intents WHERE id = %s",
            (intent_id,),
        )
        row = cur.fetchone()
    if row is None:
        conn.rollback()
        return "HELD_CONFLICT"
    latest_state = str(row.get("state") or "").upper()
    if latest_state not in _BOOKING_HELD_AUDIT_ONLY_STATES:
        conn.rollback()
        return "HELD_CONFLICT"
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET last_reason = %s,
                last_detail = %s,
                raw_last_response = %s::jsonb,
                updated_at = NOW()
            WHERE id = %s AND state = %s
            """,
            (reason, detail_text, raw_json, intent_id, latest_state),
        )
        audited = cur.rowcount == 1
    if audited:
        conn.commit()
    else:
        conn.rollback()
    return "HELD_CONFLICT"


def _booking_decimal(value: Any, code: str) -> Decimal:
    if value is None or isinstance(value, bool):
        raise perp_ledger.BookingError(code)
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError) as ex:
        raise perp_ledger.BookingError(code, f"invalid decimal for {code}") from ex
    if not dec.is_finite():
        raise perp_ledger.BookingError(code, f"non-finite decimal for {code}")
    return dec


class _DuplicatePerpFill(Exception):
    """同一 (venue, venue_trade_id) 已在账本中（并发去重兜底）。"""


def _book_perp_fill_locked(
    cur: psycopg.Cursor,
    *,
    order_id: int,
    account_id: int,
    intent_like: Mapping[str, Any],
    fill: Mapping[str, Any],
    cash: Decimal,
    position: Any,
    pos_row: Any,
    strategy_id: Any,
    instrument_id: str,
    allocation_id: Any,
    trade_task_id: Any,
    trade_scoped: bool,
):
    """共用永续成交账务内核（调用方已取账户/桶门并锁账户、订单、持仓）。

    ``apply_perp_fill`` 与 ``apply_protection_fill`` 共用：``perp_ledger.parse_fill``
    + ``compute_perp_fill`` → 写 ``fills``（唯一 (venue, venue_trade_id)）→ 更新
    ``accounts.cash`` → 更新/删除/插入 ``positions`` → OPEN 时累加 ``orders.margin``。
    返回 ``perp_ledger.PerpBookResult``；重复成交抛 ``_DuplicatePerpFill``，
    校验/计算失败抛 ``perp_ledger.BookingError``（调用方负责回滚/收敛）。
    """
    result = perp_ledger.compute_perp_fill(
        intent=intent_like,
        fill=fill,
        cash=cash,
        position=position,
    )
    data = result.fill
    direction = str(intent_like.get("direction") or "").strip().upper()
    position_effect = str(intent_like.get("position_effect") or "").strip().upper()
    leverage = int(intent_like["leverage"])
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
            order_id,
            data.base_qty,
            data.price,
            data.fee,
            direction,
            position_effect,
            leverage,
            data.trade_id,
            data.fee_ccy,
            data.contracts,
            result.realized_pnl,
        ),
    )
    if cur.fetchone() is None:
        raise _DuplicatePerpFill()

    cur.execute(
        "UPDATE accounts SET cash = %s WHERE id = %s",
        (result.cash, account_id),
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
                account_id,
                instrument_id,
                allocation_id,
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

    if position_effect == "OPEN":
        cur.execute(
            """
            UPDATE orders
            SET margin = COALESCE(margin, 0) + %s,
                updated_at = NOW()
            WHERE id = %s
            """,
            (result.order_margin_add, order_id),
        )
    return result


def apply_perp_fill(
    conn: psycopg.Connection,
    intent_id: int,
    fill: dict[str, Any],
) -> str:
    """把一笔 Deepcoin 永续成交入账；返回 APPLIED / DUPLICATE / HELD / HELD_CONFLICT。

    每笔成交一个事务，门序严格为：
    1. 无锁 SELECT 读取意图提示，校验 hint ``account_id`` 为正整数并解析规范
       桶键；
    2. 统一门按全局全序取得事务级 advisory gate（``SET LOCAL
       lock_timeout='3s'``）：先取 hint 账户与桶键派生账户的去重升序账户门，
       再取去重升序的桶门；即使无桶键也取 hint 账户门，历史无 allocation/task
       的非贡献意图不取桶门；
    3. 门后 ``SELECT ... FOR UPDATE`` 重读最新意图，校验 ``account_id`` 未变并
       重新解析桶键，若账户或键集合变化则回滚抛 ``BucketGateError``（失败关闭）；
    4. 门内按 ``(venue, venue_trade_id)`` 去重、锁账户/订单/持仓、计算并写入
       成交/持仓/桶贡献，持有门直到 commit/rollback；
    5. 校验/计算失败回滚该笔，再在新事务取门按条件 CAS 置 BOOKING_HELD；
       若最新状态已人工终态/终态则保留状态，返回 ``HELD_CONFLICT``。
    """
    intent_id = int(intent_id)
    try:
        # 1) 门前 unlocked 读取意图提示并解析规范键（不持有任何行锁）。
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, account_id, allocation_id, trade_task_id
                FROM order_submit_intents
                WHERE id = %s
                """,
                (intent_id,),
            )
            hint_row = cur.fetchone()
        if hint_row is None:
            conn.rollback()
            raise IntentNotFound(f"submit intent id={intent_id} not found")
        hint = dict(hint_row)
        hint_account_id = _bucket_gate_id(hint.get("account_id"), "account_id")
        initial_keys = resolve_intent_bucket_keys(conn, hint)
        initial_accounts = {hint_account_id}
        initial_accounts.update(
            account_id for account_id, _ in initial_keys
        )
        # 2) 先门后读/先门后写：账户门全序先于桶门，即使无桶键也取 hint 账户门。
        _lock_execution_gates(conn, initial_accounts, initial_keys)

        # 3) 门后重读最新意图行（此时才取得第一个业务行锁）并核对账户/桶键未变。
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
        fresh_account_id = _bucket_gate_id(
            intent.get("account_id"), "account_id"
        )
        if fresh_account_id != hint_account_id:
            conn.rollback()
            raise BucketGateError(
                f"submit intent id={intent_id} account changed under gate: "
                f"{hint_account_id} -> {fresh_account_id}"
            )
        fresh_keys = resolve_intent_bucket_keys(conn, intent)
        if fresh_keys != initial_keys:
            conn.rollback()
            raise BucketGateError(
                f"submit intent id={intent_id} bucket keys changed under gate: "
                f"{initial_keys} -> {fresh_keys}"
            )

        with conn.cursor() as cur:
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

            # F-34/F-42：事务级账户门与桶门已在第一条业务行锁前按全序取得
            # 并持有到 commit/rollback；此处不再按旧锁序对桶行取 FOR UPDATE。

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
                result = _book_perp_fill_locked(
                    cur,
                    order_id=intent["order_id"],
                    account_id=intent["account_id"],
                    intent_like=intent,
                    fill=fill,
                    cash=cash,
                    position=position,
                    pos_row=pos_row,
                    strategy_id=strategy_id,
                    instrument_id=intent["market_instrument_id"],
                    allocation_id=intent["allocation_id"],
                    trade_task_id=trade_task_id,
                    trade_scoped=trade_scoped,
                )
            except perp_ledger.BookingError as ex:
                conn.rollback()
                # 新事务重新取门并条件 CAS；不再使用回滚前缓存的状态。
                return _mark_intent_booking_held(
                    conn,
                    intent_id,
                    ex.code,
                    ex.detail,
                    fill,
                )
            except _DuplicatePerpFill:
                conn.rollback()
                return "DUPLICATE"

            data = result.fill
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


def apply_protection_fill(
    conn: psycopg.Connection,
    leg_id: int,
    fill: dict[str, Any],
) -> str:
    """把一笔保护触发单成交入账；返回 APPLIED / DUPLICATE / HELD / HELD_CONFLICT。

    与 ``apply_perp_fill`` 共用 ``_book_perp_fill_locked`` 账务内核与门序
    （账户门→桶门→业务行锁；只锁本保护所属任务持仓）。身份校验：tradeId 非空、
    ordId==leg.venue_order_id、响应带 clOrdId 时必须一致、side/posSide 与腿
    方向一致、fillSz 正整数且不超过剩余张数、feeCcy=USDT、fillPx>0。
    校验/计算失败时把 error_code/last_error 写入腿并返回 HELD（不写账本）；
    腿状态或并发插入冲突返回 HELD_CONFLICT/DUPLICATE。
    """
    leg_id = int(leg_id)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT l.id AS leg_id, l.protection_id, l.leg_type,
                       l.client_order_id, l.venue_order_id, l.contracts,
                       l.filled_contracts, l.base_quantity, l.side, l.pos_side,
                       l.status AS leg_status, l.order_id AS leg_order_id,
                       p.public_id AS protection_public_id, p.account_id,
                       p.trade_task_id, p.allocation_id AS protection_allocation_id,
                       p.instrument_id, p.inst_id, p.direction, p.leverage,
                       p.status AS protection_status, p.contract_value,
                       p.entry_order_id
                FROM protection_legs l
                JOIN position_protections p ON p.id = l.protection_id
                WHERE l.id = %s
                """,
                (leg_id,),
            )
            hint_row = cur.fetchone()
        if hint_row is None:
            conn.rollback()
            raise ProtectionLegNotFound(f"protection leg id={leg_id} not found")
        hint = dict(hint_row)
        hint_account_id = _bucket_gate_id(hint.get("account_id"), "account_id")
        initial_keys = resolve_protection_bucket_keys(conn, hint)
        initial_accounts = {hint_account_id}
        initial_accounts.update(account_id for account_id, _ in initial_keys)
        _lock_execution_gates(conn, initial_accounts, initial_keys)

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT l.*, l.status AS leg_status, l.order_id AS leg_order_id,
                       p.public_id AS protection_public_id, p.account_id,
                       p.trade_task_id, p.allocation_id AS protection_allocation_id,
                       p.instrument_id, p.inst_id, p.direction, p.leverage,
                       p.status AS protection_status, p.contract_value,
                       p.entry_order_id
                FROM protection_legs l
                JOIN position_protections p ON p.id = l.protection_id
                WHERE l.id = %s
                FOR UPDATE OF l, p
                """,
                (leg_id,),
            )
            row = cur.fetchone()
        if row is None:
            conn.rollback()
            raise ProtectionLegNotFound(f"protection leg id={leg_id} not found")
        fresh = dict(row)
        fresh_account_id = _bucket_gate_id(fresh.get("account_id"), "account_id")
        if fresh_account_id != hint_account_id:
            conn.rollback()
            raise BucketGateError(
                f"protection leg id={leg_id} account changed under gate: "
                f"{hint_account_id} -> {fresh_account_id}"
            )
        fresh_keys = resolve_protection_bucket_keys(conn, fresh)
        if fresh_keys != initial_keys:
            conn.rollback()
            raise BucketGateError(
                f"protection leg id={leg_id} bucket keys changed under gate: "
                f"{initial_keys} -> {fresh_keys}"
            )

        def _held(code: str, detail: str | None = None) -> str:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE protection_legs
                    SET error_code = %s,
                        last_error = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (str(code)[:64], (detail or code)[:4000], leg_id),
                )
            conn.commit()
            return "HELD"

        if not isinstance(fill, Mapping):
            return _held("FILL_INVALID", "fill is not an object")
        trade_id = str(fill.get("tradeId") or "").strip()
        if not trade_id:
            return _held("FILL_INVALID", "missing tradeId")
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT 1 FROM fills
                WHERE venue = 'DEEPCOIN' AND venue_trade_id = %s
                LIMIT 1
                """,
                (trade_id,),
            )
            if cur.fetchone() is not None:
                conn.rollback()
                return "DUPLICATE"
        leg_status = str(fresh.get("leg_status") or "").upper()
        if leg_status == "FILLED":
            conn.rollback()
            return "HELD_CONFLICT"
        if leg_status not in ("TRIGGERED",):
            conn.rollback()
            return "HELD_CONFLICT"
        if fresh.get("leg_order_id") is None:
            return _held("ORDER_MISSING", "leg has no local orders row")
        if fresh.get("venue_order_id") is None:
            return _held("ORD_ID_MISMATCH", "leg has no venue_order_id")

        direction = str(fresh.get("direction") or "").strip().upper()
        if direction not in ("LONG", "SHORT"):
            return _held("LEG_INVALID", f"unsupported direction {direction!r}")
        expected_combo = (
            ("sell", "long") if direction == "LONG" else ("buy", "short")
        )
        leg_side = str(fresh.get("side") or "").strip().upper()
        leg_pos_side = str(fresh.get("pos_side") or "").strip().lower()
        if (
            leg_side != expected_combo[0].upper()
            or leg_pos_side != expected_combo[1]
        ):
            return _held("LEG_INVALID", "leg side/posSide mismatch")

        ord_id = str(fill.get("ordId") or "")
        if ord_id != str(fresh.get("venue_order_id")):
            return _held(
                "ORD_ID_MISMATCH",
                f"ordId={ord_id!r} != {fresh.get('venue_order_id')!r}",
            )
        fill_cl = str(fill.get("clOrdId") or "")
        if fill_cl and fill_cl != str(fresh.get("client_order_id") or ""):
            return _held(
                "CL_ORD_ID_MISMATCH",
                f"clOrdId={fill_cl!r} != {fresh.get('client_order_id')!r}",
            )
        inst_id = str(fill.get("instId") or "")
        if inst_id and inst_id != str(fresh.get("inst_id") or ""):
            return _held(
                "INST_ID_MISMATCH",
                f"instId={inst_id!r} != {fresh.get('inst_id')!r}",
            )
        side_l = str(fill.get("side") or "").strip().lower()
        pos_side_l = str(fill.get("posSide") or "").strip().lower()
        if (side_l, pos_side_l) != expected_combo:
            return _held(
                "DIRECTION_MISMATCH",
                f"fill side/posSide={side_l}/{pos_side_l} != {expected_combo}",
            )

        contract_value = fresh.get("contract_value")
        if contract_value is None:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT spec_json->>'ctVal' AS ct_val
                    FROM order_submit_intents
                    WHERE order_id = %s
                    """,
                    (fresh.get("entry_order_id"),),
                )
                cv_row = cur.fetchone()
            if cv_row is not None and cv_row.get("ct_val"):
                contract_value = cv_row["ct_val"]
        if contract_value is None:
            return _held("CONTRACT_VALUE_UNAVAILABLE")
        try:
            contract_value_dec = _booking_decimal(contract_value, "LEG_INVALID")
        except perp_ledger.BookingError as ex:
            return _held(ex.code, ex.detail)

        normalized_fill = dict(fill)
        if not fill_cl:
            normalized_fill["clOrdId"] = str(fresh.get("client_order_id") or "")
        intent_like = {
            "client_order_id": str(fresh.get("client_order_id") or ""),
            "venue_order_id": str(fresh.get("venue_order_id") or ""),
            "direction": direction,
            "position_effect": "CLOSE",
            "leverage": int(fresh.get("leverage") or 0),
            "contracts": fresh.get("contracts"),
            "contract_value": contract_value_dec,
            "filled_contracts": fresh.get("filled_contracts") or 0,
        }

        with conn.cursor() as cur:
            trade_scoped = _require_trade_scope_schema(conn)
            cur.execute(
                "SELECT cash FROM accounts WHERE id = %s FOR UPDATE",
                (fresh["account_id"],),
            )
            acct = cur.fetchone()
            if acct is None:
                raise RuntimeError(
                    f"account id={fresh['account_id']} not found"
                )
            cash = Decimal(str(acct["cash"]))
            cur.execute(
                "SELECT strategy_id FROM orders WHERE id = %s FOR UPDATE",
                (fresh["leg_order_id"],),
            )
            order_row = cur.fetchone()
            strategy_id = order_row["strategy_id"] if order_row is not None else None
            cur.execute(
                """
                SELECT id, quantity, avg_price, direction, leverage, margin
                FROM positions
                WHERE account_id = %s
                  AND instrument_id = %s
                  AND allocation_id IS NOT DISTINCT FROM %s::bigint
                  AND direction = %s
                  AND trade_task_id IS NOT DISTINCT FROM %s::bigint
                FOR UPDATE
                """,
                (
                    fresh["account_id"],
                    fresh["instrument_id"],
                    fresh.get("protection_allocation_id"),
                    direction,
                    fresh.get("trade_task_id"),
                ),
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
                result = _book_perp_fill_locked(
                    cur,
                    order_id=int(fresh["leg_order_id"]),
                    account_id=fresh["account_id"],
                    intent_like=intent_like,
                    fill=normalized_fill,
                    cash=cash,
                    position=position,
                    pos_row=pos_row,
                    strategy_id=strategy_id,
                    instrument_id=str(fresh["instrument_id"]),
                    allocation_id=fresh.get("protection_allocation_id"),
                    trade_task_id=fresh.get("trade_task_id"),
                    trade_scoped=trade_scoped,
                )
            except perp_ledger.BookingError as ex:
                return _held(ex.code, ex.detail)
            except _DuplicatePerpFill:
                conn.rollback()
                return "DUPLICATE"

            data = result.fill
            totals = perp_ledger.merge_intent_totals(
                filled_contracts=fresh.get("filled_contracts") or 0,
                avg_fill_px=fresh.get("avg_fill_px"),
                fee_total=fresh.get("fee_total") or 0,
                realized_pnl=fresh.get("realized_pnl") or 0,
                add_contracts=data.contracts,
                fill_px=data.price,
                add_fee=data.fee,
                add_realized_pnl=result.realized_pnl,
            )
            fully_filled = totals.filled_contracts >= Decimal(
                str(fresh.get("contracts"))
            )
            cur.execute(
                """
                UPDATE protection_legs
                SET filled_contracts = %s,
                    avg_fill_px = %s,
                    fee_total = %s,
                    fee_ccy = 'USDT',
                    realized_pnl = %s,
                    status = CASE WHEN %s THEN 'FILLED' ELSE status END,
                    filled_at = CASE WHEN %s THEN COALESCE(filled_at, NOW()) ELSE filled_at END,
                    error_code = NULL,
                    last_error = NULL,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (
                    totals.filled_contracts,
                    totals.avg_fill_px,
                    totals.fee_total,
                    totals.realized_pnl,
                    fully_filled,
                    fully_filled,
                    leg_id,
                ),
            )
            cur.execute(
                """
                UPDATE orders
                SET status = %s,
                    price = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (
                    "FILLED" if fully_filled else "SUBMITTED",
                    totals.avg_fill_px,
                    fresh["leg_order_id"],
                ),
            )
            cur.execute(
                """
                INSERT INTO protection_events (
                    protection_id, leg_id, event_type, detail, actor
                ) VALUES (%s, %s, 'fill_booked', %s::jsonb, 'SYSTEM')
                """,
                (
                    fresh["protection_id"],
                    leg_id,
                    json.dumps(
                        {
                            "tradeId": data.trade_id,
                            "ordersId": int(fresh["leg_order_id"]),
                            "contracts": str(data.contracts),
                            "baseQty": str(data.base_qty),
                            "price": str(data.price),
                            "fee": str(data.fee),
                            "feeCcy": data.fee_ccy,
                            "realizedPnl": str(result.realized_pnl),
                            "filledContracts": str(totals.filled_contracts),
                            "legStatus": "FILLED" if fully_filled else "TRIGGERED",
                        },
                        ensure_ascii=False,
                        default=str,
                    ),
                ),
            )
        conn.commit()
        return "APPLIED"
    except ProtectionLegNotFound:
        raise
    except Exception:
        conn.rollback()
        raise
