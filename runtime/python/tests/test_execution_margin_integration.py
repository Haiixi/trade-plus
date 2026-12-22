"""Margin/short execution against a real migrated database (V58/V59).

Skipped unless ``PG_DSN`` points at a database that has been migrated with the
Java Flyway migrations (the Java contract test supplies a Testcontainers DSN).

  PG_DSN=postgresql://… pytest tests/test_execution_margin_integration.py -m integration -v

Every case creates its own user/account/instruments with a random suffix and
cleans up in ``finally``; nothing is asserted against pre-existing rows.
"""

from __future__ import annotations

import os
import uuid
from decimal import Decimal
from typing import Iterator
from unittest.mock import patch

import pytest

from tradepulse_runtime.execution_engine import db, engine

pytestmark = pytest.mark.integration

PG_DSN = os.environ.get("PG_DSN")
D = Decimal


def _skip_no_dsn() -> None:
    if not PG_DSN:
        pytest.skip("PG_DSN unset — integration smoke skipped")


class _Fixture:
    """One isolated user/account/instrument set with idempotent cleanup."""

    def __init__(self, suffix: str) -> None:
        self.suffix = suffix
        self.instrument_id = f"BINANCE:SPOT:MGN{suffix}"
        self.user_id: int | None = None
        self.account_id: int | None = None
        self.strategy_ids: list[int] = []
        self.allocation_ids: list[int] = []
        self.trade_task_ids: list[int] = []
        self.order_ids: list[int] = []

    def seed(self, conn, *, cash: str = "1000") -> None:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (public_id, email, password_hash, role, status)
                VALUES (%s::uuid, %s, %s, 'USER', 'ACTIVE')
                RETURNING id
                """,
                (
                    str(uuid.uuid4()),
                    f"margin-{self.suffix}@test.local",
                    "$2a$10$marginintegrationfixturehash0000000000000000000000",
                ),
            )
            self.user_id = int(cur.fetchone()["id"])
            cur.execute(
                """
                INSERT INTO accounts (public_id, user_id, mode, asset_class, currency, cash)
                VALUES (%s::uuid, %s, 'PAPER', 'CRYPTO', 'USDT', %s)
                RETURNING id
                """,
                (str(uuid.uuid4()), self.user_id, D(cash)),
            )
            self.account_id = int(cur.fetchone()["id"])
            cur.execute(
                """
                INSERT INTO instruments (
                    instrument_id, asset_class, venue, symbol, name,
                    base_currency, quote_currency, product_type, status,
                    created_at, updated_at
                ) VALUES (%s, 'CRYPTO', 'BINANCE', %s, 'margin-test', 'MGN', 'USDT',
                          'SPOT', 'ACTIVE', NOW(), NOW())
                """,
                (self.instrument_id, f"MGN{self.suffix}"),
            )
        conn.commit()

    def allocation(self, conn) -> int:
        assert self.user_id is not None and self.account_id is not None
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO strategies (
                    public_id, user_id, name, asset_class, instrument_id, interval,
                    status, created_at, updated_at
                ) VALUES (%s::uuid, %s, %s, 'CRYPTO', %s, '1h', 'ACTIVE', NOW(), NOW())
                RETURNING id
                """,
                (
                    str(uuid.uuid4()),
                    self.user_id,
                    f"margin-strategy-{self.suffix}-{uuid.uuid4().hex[:8]}",
                    self.instrument_id,
                ),
            )
            strategy_id = int(cur.fetchone()["id"])
            self.strategy_ids.append(strategy_id)
            cur.execute(
                """
                INSERT INTO strategy_allocations (
                    public_id, user_id, account_id, strategy_id,
                    allocated_amount, status, origin
                ) VALUES (%s::uuid, %s, %s, %s, 1000, 'ACTIVE', 'MANUAL')
                RETURNING id
                """,
                (str(uuid.uuid4()), self.user_id, self.account_id, strategy_id),
            )
            allocation_id = int(cur.fetchone()["id"])
            self.allocation_ids.append(allocation_id)
        conn.commit()
        return allocation_id

    def trade_task(self, conn, allocation_id: int | None = None) -> int:
        """Create a real trade task plus its own strategy and subscription.

        ``uq_trade_tasks_subscription`` allows one task per subscription, so
        each task gets a distinct strategy/subscription row. Several tasks may
        still point at the same ``allocation_id`` (shared bucket).
        """
        assert self.user_id is not None and self.account_id is not None
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO strategies (
                    public_id, user_id, name, asset_class, instrument_id, interval,
                    status, created_at, updated_at
                ) VALUES (%s::uuid, %s, %s, 'CRYPTO', %s, '1h', 'ACTIVE', NOW(), NOW())
                RETURNING id
                """,
                (
                    str(uuid.uuid4()),
                    self.user_id,
                    f"margin-task-strategy-{self.suffix}-{uuid.uuid4().hex[:8]}",
                    self.instrument_id,
                ),
            )
            strategy_id = int(cur.fetchone()["id"])
            self.strategy_ids.append(strategy_id)
            cur.execute(
                """
                INSERT INTO strategy_subscriptions (
                    public_id, strategy_id, user_id, instrument_id, interval, status
                ) VALUES (%s::uuid, %s, %s, %s, '1h', 'ACTIVE')
                RETURNING id
                """,
                (str(uuid.uuid4()), strategy_id, self.user_id, self.instrument_id),
            )
            subscription_id = int(cur.fetchone()["id"])
            cur.execute(
                """
                INSERT INTO trade_tasks (
                    public_id, user_id, name, account_id, strategy_id,
                    subscription_id, allocation_id, instrument_id, bar_interval, amount
                ) VALUES (%s::uuid, %s, %s, %s, %s, %s, %s, %s, '1h', 1000)
                RETURNING id
                """,
                (
                    str(uuid.uuid4()),
                    self.user_id,
                    f"margin-task-{self.suffix}-{uuid.uuid4().hex[:8]}",
                    self.account_id,
                    strategy_id,
                    subscription_id,
                    allocation_id,
                    self.instrument_id,
                ),
            )
            trade_task_id = int(cur.fetchone()["id"])
            self.trade_task_ids.append(trade_task_id)
        conn.commit()
        return trade_task_id

    def cleanup(self, conn) -> None:
        with conn.cursor() as cur:
            if self.account_id is not None:
                cur.execute(
                    "DELETE FROM fills WHERE order_id IN (SELECT id FROM orders WHERE account_id = %s)",
                    (self.account_id,),
                )
                cur.execute("DELETE FROM orders WHERE account_id = %s", (self.account_id,))
                cur.execute("DELETE FROM positions WHERE account_id = %s", (self.account_id,))
                cur.execute("DELETE FROM trade_tasks WHERE account_id = %s", (self.account_id,))
                if self.user_id is not None:
                    cur.execute(
                        "DELETE FROM strategy_subscriptions WHERE user_id = %s",
                        (self.user_id,),
                    )
                cur.execute(
                    "DELETE FROM strategy_allocations WHERE account_id = %s",
                    (self.account_id,),
                )
                for strategy_id in self.strategy_ids:
                    cur.execute("DELETE FROM strategies WHERE id = %s", (strategy_id,))
                cur.execute("DELETE FROM accounts WHERE id = %s", (self.account_id,))
            if self.user_id is not None:
                cur.execute("DELETE FROM users WHERE id = %s", (self.user_id,))
            cur.execute("DELETE FROM instruments WHERE instrument_id = %s", (self.instrument_id,))
        conn.commit()


@pytest.fixture()
def fx() -> Iterator[_Fixture]:
    _skip_no_dsn()
    suffix = uuid.uuid4().hex[:10].upper()
    fixture = _Fixture(suffix)
    seed_conn = db.connect()
    engine._reset_margin_schema_cache()
    db._reset_position_trade_task_schema_cache()
    try:
        fixture.seed(seed_conn)
        yield fixture
    finally:
        seed_conn.close()
        cleanup_conn = db.connect()
        try:
            fixture.cleanup(cleanup_conn)
        finally:
            cleanup_conn.close()
        engine._reset_margin_schema_cache()
        db._reset_position_trade_task_schema_cache()


def _insert_order(
    conn,
    fx: _Fixture,
    *,
    side: str,
    qty: str,
    price: str,
    public_id: str | None = None,
    direction: str | None = None,
    position_effect: str | None = None,
    leverage: int | None = None,
    allocation_id: int | None = None,
    trade_task_id: int | None = None,
) -> str:
    public_id = public_id or str(uuid.uuid4())
    columns = [
        "public_id",
        "account_id",
        "instrument_id",
        "side",
        "quantity",
        "price",
        "status",
        "mode",
        "client_order_id",
        "allocation_id",
        "created_at",
        "updated_at",
    ]
    values: list[object] = [
        public_id,
        fx.account_id,
        fx.instrument_id,
        side,
        D(qty),
        D(price),
        "NEW",
        "PAPER",
        f"margin-{fx.suffix}-{uuid.uuid4().hex[:12]}",
        allocation_id,
    ]
    placeholders = ["%s::uuid", "%s", "%s", "%s", "%s", "%s", "%s", "%s", "%s", "%s", "NOW()", "NOW()"]
    if direction is not None:
        columns.append("direction")
        values.append(direction)
        placeholders.append("%s")
    if position_effect is not None:
        columns.append("position_effect")
        values.append(position_effect)
        placeholders.append("%s")
    if leverage is not None:
        columns.append("leverage")
        values.append(leverage)
        placeholders.append("%s")
    if trade_task_id is not None:
        columns.append("trade_task_id")
        values.append(trade_task_id)
        placeholders.append("%s")
    with conn.cursor() as cur:
        cur.execute(
            f"INSERT INTO orders ({', '.join(columns)}) "
            f"VALUES ({', '.join(placeholders)}) RETURNING id",
            values,
        )
        order_id = int(cur.fetchone()["id"])
    conn.commit()
    fx.order_ids.append(order_id)
    return public_id


def _process(conn, public_id: str) -> None:
    order = db.claim_public_id(conn, public_id)
    assert order is not None, "order was not claimable as NEW"
    try:
        engine.process_order(conn, order)
    finally:
        db.release_order_claim(conn, int(order["id"]))


def _account_cash(conn, account_id: int) -> Decimal:
    with conn.cursor() as cur:
        cur.execute("SELECT cash FROM accounts WHERE id = %s", (account_id,))
        return D(str(cur.fetchone()["cash"]))


def _positions(conn, fx: _Fixture, allocation_id: int | None = None) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT quantity, avg_price, direction, leverage, margin,
                   liquidation_price, trade_task_id
            FROM positions
            WHERE account_id = %s AND instrument_id = %s
              AND allocation_id IS NOT DISTINCT FROM %s::bigint
            ORDER BY id
            """,
            (fx.account_id, fx.instrument_id, allocation_id),
        )
        return [dict(row) for row in cur.fetchall()]


def _order_row(conn, order_id: int) -> dict:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT status, reject_reason, direction, position_effect, leverage,
                   margin, trade_task_id
            FROM orders WHERE id = %s
            """,
            (order_id,),
        )
        return dict(cur.fetchone())


def _order_id(conn, public_id: str) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM orders WHERE public_id = %s::uuid", (public_id,))
        return int(cur.fetchone()["id"])


def _rows_by_task(rows: list[dict]) -> dict[int | None, dict]:
    assert len({row["trade_task_id"] for row in rows}) == len(rows), (
        "expected at most one position row per trade_task_id"
    )
    return {row["trade_task_id"]: row for row in rows}


def _fills(conn, order_id: int) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT quantity, price, direction, position_effect, leverage
            FROM fills WHERE order_id = %s ORDER BY id
            """,
            (order_id,),
        )
        return [dict(row) for row in cur.fetchall()]


# ---------------------------------------------------------------------------
# 1. Legacy-format orders on a migrated database
# ---------------------------------------------------------------------------


def test_legacy_buy_then_sell_keeps_spot_cash_flows(fx: _Fixture) -> None:
    with db.connect() as conn:
        buy_pid = _insert_order(conn, fx, side="BUY", qty="2", price="100")
        _process(conn, buy_pid)

        assert _account_cash(conn, fx.account_id) == D("1000") - D("200")
        rows = _positions(conn, fx)
        assert len(rows) == 1
        assert rows[0]["quantity"] == D("2")
        assert rows[0]["avg_price"] == D("100")
        assert rows[0]["direction"] == "LONG"
        assert rows[0]["leverage"] == 1
        assert rows[0]["margin"] == D("200")

        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM orders WHERE public_id = %s::uuid", (buy_pid,)
            )
            buy_id = int(cur.fetchone()["id"])
        buy_order = _order_row(conn, buy_id)
        assert buy_order["status"] == "FILLED"
        assert buy_order["position_effect"] == "OPEN"
        assert buy_order["margin"] == D("200")
        buy_fill = _fills(conn, buy_id)
        assert len(buy_fill) == 1
        assert buy_fill[0]["direction"] == "LONG"
        assert buy_fill[0]["position_effect"] == "OPEN"
        assert buy_fill[0]["leverage"] == 1

        sell_pid = _insert_order(conn, fx, side="SELL", qty="2", price="130")
        _process(conn, sell_pid)

        # Spot-caliber close: full notional back + 2 * 30 profit.
        assert _account_cash(conn, fx.account_id) == D("1060")
        assert _positions(conn, fx) == []

        with conn.cursor() as cur:
            cur.execute("SELECT id FROM orders WHERE public_id = %s::uuid", (sell_pid,))
            sell_id = int(cur.fetchone()["id"])
        sell_order = _order_row(conn, sell_id)
        assert sell_order["status"] == "FILLED"
        assert sell_order["position_effect"] == "CLOSE"
        # Closing fills never rewrite the order margin column.
        assert sell_order["margin"] is None
        sell_fill = _fills(conn, sell_id)
        assert sell_fill[0]["direction"] == "LONG"
        assert sell_fill[0]["position_effect"] == "CLOSE"


# ---------------------------------------------------------------------------
# 2. Short 2x open
# ---------------------------------------------------------------------------


def test_short_open_2x_books_margin_and_liquidation_price(fx: _Fixture) -> None:
    with db.connect() as conn:
        pid = _insert_order(
            conn,
            fx,
            side="SELL",
            qty="2",
            price="100",
            direction="SHORT",
            position_effect="OPEN",
            leverage=2,
        )
        _process(conn, pid)

        assert _account_cash(conn, fx.account_id) == D("900")
        rows = _positions(conn, fx)
        assert len(rows) == 1
        assert rows[0]["quantity"] == D("2")
        assert rows[0]["avg_price"] == D("100")
        assert rows[0]["direction"] == "SHORT"
        assert rows[0]["leverage"] == 2
        assert rows[0]["margin"] == D("100")
        assert rows[0]["liquidation_price"] == D("149.500000000000000000")

        with conn.cursor() as cur:
            cur.execute("SELECT id FROM orders WHERE public_id = %s::uuid", (pid,))
            order_id = int(cur.fetchone()["id"])
        order = _order_row(conn, order_id)
        assert order["status"] == "FILLED"
        assert order["direction"] == "SHORT"
        assert order["leverage"] == 2
        assert order["margin"] == D("100")
        fills = _fills(conn, order_id)
        assert fills == [
            {
                "quantity": D("2.000000000000000000"),
                "price": D("100.000000000000000000"),
                "direction": "SHORT",
                "position_effect": "OPEN",
                "leverage": 2,
            }
        ]


# ---------------------------------------------------------------------------
# 3. Short close
# ---------------------------------------------------------------------------


def test_short_close_returns_margin_plus_pnl_and_deletes_row(fx: _Fixture) -> None:
    with db.connect() as conn:
        open_pid = _insert_order(
            conn,
            fx,
            side="SELL",
            qty="2",
            price="100",
            direction="SHORT",
            position_effect="OPEN",
            leverage=2,
        )
        _process(conn, open_pid)
        assert _account_cash(conn, fx.account_id) == D("900")

        close_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="2",
            price="90",
            direction="SHORT",
            position_effect="CLOSE",
            leverage=2,
        )
        _process(conn, close_pid)

        # Released margin 100 + short pnl (100-90)*2 = 20.
        assert _account_cash(conn, fx.account_id) == D("1020")
        assert _positions(conn, fx) == []


# ---------------------------------------------------------------------------
# 4. Deleting a bucket-less position must not touch bucket positions
# ---------------------------------------------------------------------------


def test_spot_apply_fill_bucketless_delete_is_scoped(fx: _Fixture) -> None:
    """Direct regression for the pre-migration spot delete (db.apply_fill).

    Before the fix the bucket-less branch deleted every row for the
    account+instrument, wiping other buckets' positions.
    """
    with db.connect() as conn:
        bucket = fx.allocation(conn)
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO positions (
                    account_id, instrument_id, allocation_id,
                    quantity, avg_price, direction, leverage, margin, liquidation_price
                ) VALUES (%s, %s, %s, 1, 100, 'LONG', 1, 100, 50.5)
                """,
                (fx.account_id, fx.instrument_id, bucket),
            )
        conn.commit()

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO orders (
                    public_id, account_id, instrument_id, side, quantity, price,
                    status, mode, client_order_id, created_at, updated_at
                ) VALUES (%s::uuid, %s, %s, 'SELL', 1, 100, 'NEW', 'PAPER',
                          %s, NOW(), NOW())
                RETURNING id
                """,
                (
                    str(uuid.uuid4()),
                    fx.account_id,
                    fx.instrument_id,
                    f"margin-spot-{fx.suffix}-{uuid.uuid4().hex[:8]}",
                ),
            )
            order_id = int(cur.fetchone()["id"])

        db.apply_fill(
            conn,
            order_id,
            fx.account_id,
            fx.instrument_id,
            D("1"),
            D("100"),
            D("100"),
            D("0"),
            D("0"),
            allocation_id=None,
        )
        conn.commit()

        # No bucket-less row existed; the bucket row must still be there.
        rows = _positions(conn, fx, bucket)
        assert len(rows) == 1
        assert rows[0]["quantity"] == D("1")


def test_bucketless_close_does_not_delete_bucket_positions(fx: _Fixture) -> None:
    with db.connect() as conn:
        bucket_a = fx.allocation(conn)
        bucket_b = fx.allocation(conn)
        with conn.cursor() as cur:
            for allocation_id in (bucket_a, bucket_b):
                cur.execute(
                    """
                    INSERT INTO positions (
                        account_id, instrument_id, allocation_id,
                        quantity, avg_price, direction, leverage, margin, liquidation_price
                    ) VALUES (%s, %s, %s, 1, 100, 'LONG', 1, 100, 50.5)
                    """,
                    (fx.account_id, fx.instrument_id, allocation_id),
                )
            cur.execute(
                """
                INSERT INTO positions (
                    account_id, instrument_id, allocation_id,
                    quantity, avg_price, direction, leverage, margin, liquidation_price
                ) VALUES (%s, %s, NULL, 1, 100, 'LONG', 1, 100, 50.5)
                """,
                (fx.account_id, fx.instrument_id),
            )
        conn.commit()

        pid = _insert_order(conn, fx, side="SELL", qty="1", price="100")
        _process(conn, pid)

        # Bucket-less row closed; both bucket rows survive untouched.
        assert _positions(conn, fx) == []
        rows_a = _positions(conn, fx, bucket_a)
        rows_b = _positions(conn, fx, bucket_b)
        assert len(rows_a) == 1 and rows_a[0]["quantity"] == D("1")
        assert len(rows_b) == 1 and rows_b[0]["quantity"] == D("1")


# ---------------------------------------------------------------------------
# 5. Long and short coexist in the same bucket
# ---------------------------------------------------------------------------


def test_same_bucket_long_and_short_are_independent(fx: _Fixture) -> None:
    with db.connect() as conn:
        bucket = fx.allocation(conn)

        long_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="1",
            price="100",
            direction="LONG",
            position_effect="OPEN",
            leverage=1,
            allocation_id=bucket,
        )
        _process(conn, long_pid)

        short_pid = _insert_order(
            conn,
            fx,
            side="SELL",
            qty="1",
            price="100",
            direction="SHORT",
            position_effect="OPEN",
            leverage=1,
            allocation_id=bucket,
        )
        _process(conn, short_pid)

        rows = _positions(conn, fx, bucket)
        assert len(rows) == 2
        by_direction = {row["direction"]: row for row in rows}
        assert by_direction["LONG"]["quantity"] == D("1")
        assert by_direction["SHORT"]["quantity"] == D("1")
        assert _account_cash(conn, fx.account_id) == D("800")

        long_close = _insert_order(
            conn,
            fx,
            side="SELL",
            qty="1",
            price="100",
            direction="LONG",
            position_effect="CLOSE",
            leverage=1,
            allocation_id=bucket,
        )
        _process(conn, long_close)

        rows = _positions(conn, fx, bucket)
        assert len(rows) == 1
        assert rows[0]["direction"] == "SHORT"
        assert rows[0]["quantity"] == D("1")
        assert _account_cash(conn, fx.account_id) == D("900")


# ---------------------------------------------------------------------------
# 6. Insufficient margin rejection leaves account and positions untouched
# ---------------------------------------------------------------------------


def test_insufficient_margin_rejects_without_writes(fx: _Fixture) -> None:
    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO accounts (public_id, user_id, mode, asset_class, currency, cash)
                VALUES (%s::uuid, %s, 'PAPER', 'CRYPTO', 'USDT', 50)
                RETURNING id
                """,
                (str(uuid.uuid4()), fx.user_id),
            )
            poor_account_id = int(cur.fetchone()["id"])
        conn.commit()

        pid = _insert_order(
            conn,
            fx,
            side="SELL",
            qty="2",
            price="100",
            direction="SHORT",
            position_effect="OPEN",
            leverage=2,
        )
        # Point the order at the under-funded account.
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE orders SET account_id = %s WHERE public_id = %s::uuid",
                (poor_account_id, pid),
            )
        conn.commit()

        try:
            _process(conn, pid)

            with conn.cursor() as cur:
                cur.execute(
                    "SELECT cash FROM accounts WHERE id = %s", (poor_account_id,)
                )
                assert D(str(cur.fetchone()["cash"])) == D("50")
                cur.execute(
                    "SELECT COUNT(*) AS n FROM positions WHERE account_id = %s",
                    (poor_account_id,),
                )
                assert int(cur.fetchone()["n"]) == 0
                cur.execute("SELECT id FROM orders WHERE public_id = %s::uuid", (pid,))
                order_id = int(cur.fetchone()["id"])
            order = _order_row(conn, order_id)
            assert order["status"] == "REJECTED"
            assert order["reject_reason"] == "insufficient margin"
            assert _fills(conn, order_id) == []
        finally:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM orders WHERE account_id = %s", (poor_account_id,)
                )
                cur.execute("DELETE FROM accounts WHERE id = %s", (poor_account_id,))
            conn.commit()


# ---------------------------------------------------------------------------
# 7. V66 trade-scoped position shares (AC-4 / D3 "本交易")
# ---------------------------------------------------------------------------


class _NestedCommitConnection:
    """Wrap a connection so bookkeeping commits stay inside the test transaction.

    The unmigrated-schema test needs to DROP COLUMN inside a transaction while
    ``engine.process_order`` calls ``conn.commit()`` after every fill. Each
    commit releases and re-creates a savepoint instead of committing the outer
    transaction, so the final outer ROLLBACK also undoes the DDL.
    """

    _SAVEPOINT = "r17_unmigrated_sp"

    def __init__(self, conn) -> None:
        self._conn = conn
        with self._conn.cursor() as cur:
            cur.execute(f"SAVEPOINT {self._SAVEPOINT}")

    def cursor(self, *args, **kwargs):
        return self._conn.cursor(*args, **kwargs)

    def commit(self) -> None:
        with self._conn.cursor() as cur:
            cur.execute(f"RELEASE SAVEPOINT {self._SAVEPOINT}")
            cur.execute(f"SAVEPOINT {self._SAVEPOINT}")

    def rollback(self) -> None:
        with self._conn.cursor() as cur:
            cur.execute(f"ROLLBACK TO SAVEPOINT {self._SAVEPOINT}")
            cur.execute(f"RELEASE SAVEPOINT {self._SAVEPOINT}")
            cur.execute(f"SAVEPOINT {self._SAVEPOINT}")


def test_two_trades_same_bucket_keep_separate_shares_through_partial_and_full_close(
    fx: _Fixture,
) -> None:
    """Two LONG trades in one shared bucket persist as two trade-attributed rows.

    Partial close of A only shrinks A (quantity, margin, realized PnL), B stays
    byte-for-byte unchanged; full close of A deletes only A's row; order
    write-backs never overwrite the trade attribution.
    """
    with db.connect() as conn:
        bucket = fx.allocation(conn)
        task_a = fx.trade_task(conn, bucket)
        task_b = fx.trade_task(conn, bucket)

        open_a_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="4",
            price="100",
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        _process(conn, open_a_pid)
        open_b_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="2",
            price="120",
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=task_b,
        )
        _process(conn, open_b_pid)

        # A margin 400/2=200, B margin 240/2=120.
        assert _account_cash(conn, fx.account_id) == D("680")
        rows = _positions(conn, fx, bucket)
        assert len(rows) == 2
        by_task = _rows_by_task(rows)
        assert set(by_task) == {task_a, task_b}
        pos_a = by_task[task_a]
        pos_b = by_task[task_b]
        assert pos_a["quantity"] == D("4")
        assert pos_a["avg_price"] == D("100")
        assert pos_a["margin"] == D("200")
        assert pos_a["direction"] == "LONG"
        assert pos_a["leverage"] == 2
        assert pos_a["liquidation_price"] == D("50.500000000000000000")
        assert pos_b["quantity"] == D("2")
        assert pos_b["avg_price"] == D("120")
        assert pos_b["margin"] == D("120")
        assert pos_b["liquidation_price"] == D("60.600000000000000000")
        b_snapshot = dict(pos_b)

        open_a_id = _order_id(conn, open_a_pid)
        open_b_id = _order_id(conn, open_b_pid)
        assert _order_row(conn, open_a_id)["trade_task_id"] == task_a
        assert _order_row(conn, open_b_id)["trade_task_id"] == task_b
        assert _order_row(conn, open_a_id)["status"] == "FILLED"
        assert _order_row(conn, open_b_id)["status"] == "FILLED"

        # Partial close A: 1 of 4 -> released 200/4 = 50, pnl (110-100)*1 = 10.
        close_a1_pid = _insert_order(
            conn,
            fx,
            side="SELL",
            qty="1",
            price="110",
            direction="LONG",
            position_effect="CLOSE",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        _process(conn, close_a1_pid)
        assert _account_cash(conn, fx.account_id) == D("740")

        rows = _positions(conn, fx, bucket)
        assert len(rows) == 2
        by_task = _rows_by_task(rows)
        assert by_task[task_a]["quantity"] == D("3")
        assert by_task[task_a]["avg_price"] == D("100")
        assert by_task[task_a]["margin"] == D("150")
        assert by_task[task_a]["liquidation_price"] == D("50.500000000000000000")
        assert by_task[task_b] == b_snapshot

        close_a1_id = _order_id(conn, close_a1_pid)
        assert _order_row(conn, close_a1_id)["trade_task_id"] == task_a
        assert _order_row(conn, close_a1_id)["status"] == "FILLED"
        assert _order_row(conn, close_a1_id)["position_effect"] == "CLOSE"
        assert _order_row(conn, close_a1_id)["margin"] is None

        # Full close A: 3 @ 90 -> released 150, pnl (90-100)*3 = -30.
        close_a2_pid = _insert_order(
            conn,
            fx,
            side="SELL",
            qty="3",
            price="90",
            direction="LONG",
            position_effect="CLOSE",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        _process(conn, close_a2_pid)
        assert _account_cash(conn, fx.account_id) == D("860")

        rows = _positions(conn, fx, bucket)
        assert len(rows) == 1
        assert rows[0]["trade_task_id"] == task_b
        assert rows[0] == b_snapshot

        close_a2_id = _order_id(conn, close_a2_pid)
        assert _order_row(conn, close_a2_id)["trade_task_id"] == task_a
        assert _order_row(conn, close_a2_id)["status"] == "FILLED"
        for order_id, expected_task in (
            (open_a_id, task_a),
            (open_b_id, task_b),
            (close_a1_id, task_a),
            (close_a2_id, task_a),
        ):
            row = _order_row(conn, order_id)
            assert row["trade_task_id"] == expected_task
            assert row["status"] == "FILLED"
            fills = _fills(conn, order_id)
            assert len(fills) == 1


def test_same_trade_add_position_keeps_weighted_cost_on_its_share(
    fx: _Fixture,
) -> None:
    """Two opens for the same trade and bucket add into one weighted-cost share."""
    with db.connect() as conn:
        bucket = fx.allocation(conn)
        task_a = fx.trade_task(conn, bucket)

        first_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="2",
            price="100",
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        _process(conn, first_pid)
        second_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="2",
            price="120",
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        _process(conn, second_pid)

        # Margins 100 + 120; weighted avg (200 + 240) / 4 = 110.
        assert _account_cash(conn, fx.account_id) == D("780")
        rows = _positions(conn, fx, bucket)
        assert len(rows) == 1
        row = rows[0]
        assert row["trade_task_id"] == task_a
        assert row["quantity"] == D("4")
        assert row["avg_price"] == D("110")
        assert row["margin"] == D("220")
        assert row["leverage"] == 2
        assert row["direction"] == "LONG"
        assert row["liquidation_price"] == D("55.550000000000000000")
        for pid in (first_pid, second_pid):
            order_id = _order_id(conn, pid)
            order = _order_row(conn, order_id)
            assert order["status"] == "FILLED"
            assert order["trade_task_id"] == task_a
            expected_open_margin = D("120") if pid == second_pid else D("100")
            assert order["margin"] == expected_open_margin


def test_close_attributed_to_trade_without_share_is_rejected(
    fx: _Fixture,
) -> None:
    """A close order for trade A cannot close trade B's share in the same bucket."""
    with db.connect() as conn:
        bucket = fx.allocation(conn)
        task_a = fx.trade_task(conn, bucket)
        task_b = fx.trade_task(conn, bucket)

        open_b_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="2",
            price="100",
            direction="LONG",
            position_effect="OPEN",
            leverage=1,
            allocation_id=bucket,
            trade_task_id=task_b,
        )
        _process(conn, open_b_pid)
        assert _account_cash(conn, fx.account_id) == D("800")

        close_a_pid = _insert_order(
            conn,
            fx,
            side="SELL",
            qty="1",
            price="100",
            direction="LONG",
            position_effect="CLOSE",
            leverage=1,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        _process(conn, close_a_pid)

        close_a_id = _order_id(conn, close_a_pid)
        order = _order_row(conn, close_a_id)
        assert order["status"] == "REJECTED"
        assert order["reject_reason"] == "insufficient position"
        assert order["trade_task_id"] == task_a
        assert _fills(conn, close_a_id) == []
        assert _account_cash(conn, fx.account_id) == D("800")

        rows = _positions(conn, fx, bucket)
        assert len(rows) == 1
        assert rows[0]["trade_task_id"] == task_b
        assert rows[0]["quantity"] == D("2")
        assert rows[0]["avg_price"] == D("100")
        assert rows[0]["margin"] == D("200")


def test_null_trade_task_close_only_touches_null_share(fx: _Fixture) -> None:
    """A legacy order without trade attribution only sees the NULL share."""
    with db.connect() as conn:
        bucket = fx.allocation(conn)
        task_a = fx.trade_task(conn, bucket)

        open_a_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="1",
            price="100",
            direction="LONG",
            position_effect="OPEN",
            leverage=1,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        _process(conn, open_a_pid)
        open_null_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="2",
            price="80",
            direction="LONG",
            position_effect="OPEN",
            leverage=1,
            allocation_id=bucket,
            trade_task_id=None,
        )
        _process(conn, open_null_pid)
        assert _account_cash(conn, fx.account_id) == D("740")

        rows = _positions(conn, fx, bucket)
        by_task = _rows_by_task(rows)
        assert set(by_task) == {task_a, None}
        a_snapshot = dict(by_task[task_a])
        assert by_task[None]["quantity"] == D("2")
        assert by_task[None]["avg_price"] == D("80")
        assert by_task[None]["margin"] == D("160")

        # Partial close on the NULL share: released 160/2 = 80, pnl 10.
        close_null1_pid = _insert_order(
            conn,
            fx,
            side="SELL",
            qty="1",
            price="90",
            direction="LONG",
            position_effect="CLOSE",
            leverage=1,
            allocation_id=bucket,
            trade_task_id=None,
        )
        _process(conn, close_null1_pid)
        assert _account_cash(conn, fx.account_id) == D("830")
        rows = _positions(conn, fx, bucket)
        by_task = _rows_by_task(rows)
        assert by_task[task_a] == a_snapshot
        assert by_task[None]["quantity"] == D("1")
        assert by_task[None]["margin"] == D("80")
        assert by_task[None]["avg_price"] == D("80")

        # Full close deletes only the NULL share.
        close_null2_pid = _insert_order(
            conn,
            fx,
            side="SELL",
            qty="1",
            price="90",
            direction="LONG",
            position_effect="CLOSE",
            leverage=1,
            allocation_id=bucket,
            trade_task_id=None,
        )
        _process(conn, close_null2_pid)
        assert _account_cash(conn, fx.account_id) == D("920")
        rows = _positions(conn, fx, bucket)
        assert len(rows) == 1
        assert rows[0] == a_snapshot

        # No NULL share left: a further NULL close is rejected even though A exists.
        close_null3_pid = _insert_order(
            conn,
            fx,
            side="SELL",
            qty="1",
            price="90",
            direction="LONG",
            position_effect="CLOSE",
            leverage=1,
            allocation_id=bucket,
            trade_task_id=None,
        )
        _process(conn, close_null3_pid)
        close_null3_id = _order_id(conn, close_null3_pid)
        order = _order_row(conn, close_null3_id)
        assert order["status"] == "REJECTED"
        assert order["reject_reason"] == "insufficient position"
        assert order["trade_task_id"] is None
        assert _fills(conn, close_null3_id) == []
        assert _account_cash(conn, fx.account_id) == D("920")
        rows = _positions(conn, fx, bucket)
        assert len(rows) == 1
        assert rows[0] == a_snapshot


def _positions_without_trade_task(
    conn, fx: _Fixture, allocation_id: int | None = None
) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT quantity, avg_price, direction, leverage, margin, liquidation_price
            FROM positions
            WHERE account_id = %s AND instrument_id = %s
              AND allocation_id IS NOT DISTINCT FROM %s::bigint
            ORDER BY id
            """,
            (fx.account_id, fx.instrument_id, allocation_id),
        )
        return [dict(row) for row in cur.fetchall()]


def test_unmigrated_schema_drops_trade_task_column_and_falls_back(
    fx: _Fixture,
) -> None:
    """Before V66, attributed orders wait; legacy unattributed orders still use
    the 4-key shape.

    The DROP COLUMN runs inside an outer transaction (wrapped commits become
    savepoints). The attributed order is committed before that transaction so
    it survives the rollback that restores the column. During the window, the
    attributed order is blocked before any write (order stays NEW,
    cash/positions/fills untouched) while legacy orders without trade
    attribution still fill under the old 4-key merge. After the outer rollback
    restores the column, retrying the same attributed order writes only that
    trade's share.
    """
    setup = db.connect()
    try:
        bucket = fx.allocation(setup)
        task_a = fx.trade_task(setup, bucket)
        open_a_pid = _insert_order(
            setup,
            fx,
            side="BUY",
            qty="2",
            price="100",
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        open_a_id = _order_id(setup, open_a_pid)
    finally:
        setup.close()

    conn = db.connect()
    try:
        wrapped = _NestedCommitConnection(conn)
        with wrapped.cursor() as cur:
            cur.execute("ALTER TABLE positions DROP COLUMN trade_task_id")
        # Re-anchor the savepoint after the DDL so a blocked-order rollback
        # (ROLLBACK TO SAVEPOINT) keeps the column dropped for the whole test.
        wrapped.commit()
        db._reset_position_trade_task_schema_cache()
        # V59 margin schema is still complete; only the V66 column is absent.
        assert db.margin_schema_ready(wrapped) is True
        assert db.position_trade_task_schema_ready(wrapped) is False

        cash_before = _account_cash(wrapped, fx.account_id)
        _process(wrapped, open_a_pid)

        # Blocked before any write: no cash, position, fill or status change.
        assert _account_cash(wrapped, fx.account_id) == cash_before
        assert _positions_without_trade_task(wrapped, fx, bucket) == []
        open_a_order = _order_row(wrapped, open_a_id)
        assert open_a_order["status"] == "NEW"
        assert open_a_order["trade_task_id"] == task_a
        assert open_a_order["reject_reason"] is None
        assert _fills(wrapped, open_a_id) == []

        # Legacy unattributed orders keep the old 4-key merge: two opens from
        # different unattributed orders merge into one row.
        legacy_1_pid = _insert_order(
            wrapped,
            fx,
            side="BUY",
            qty="2",
            price="100",
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=None,
        )
        # claim_one skips the attributed PAPER order (lower id, still NEW) and
        # claims the unattributed legacy order instead.
        claimed = db.claim_one(wrapped, "integration-runner")
        assert claimed is not None
        assert str(claimed["public_id"]) == legacy_1_pid
        assert int(claimed["id"]) == _order_id(wrapped, legacy_1_pid)
        db.release_order_claim(wrapped, int(claimed["id"]))
        _process(wrapped, legacy_1_pid)
        legacy_2_pid = _insert_order(
            wrapped,
            fx,
            side="BUY",
            qty="2",
            price="120",
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=None,
        )
        _process(wrapped, legacy_2_pid)
        rows = _positions_without_trade_task(wrapped, fx, bucket)
        assert len(rows) == 1
        assert rows[0]["quantity"] == D("4")
        assert rows[0]["avg_price"] == D("110")
        assert rows[0]["margin"] == D("220")
        assert _order_row(wrapped, _order_id(wrapped, legacy_1_pid))["status"] == "FILLED"
        assert _order_row(wrapped, _order_id(wrapped, legacy_2_pid))["status"] == "FILLED"
        # Legacy margins 100 + 120 were deducted from 1000.
        assert _account_cash(wrapped, fx.account_id) == D("780")

        # A legacy close also keeps the old 4-key path (qty 4 -> 3, margin 220 -> 165).
        legacy_close_pid = _insert_order(
            wrapped,
            fx,
            side="SELL",
            qty="1",
            price="110",
            direction="LONG",
            position_effect="CLOSE",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=None,
        )
        _process(wrapped, legacy_close_pid)
        rows = _positions_without_trade_task(wrapped, fx, bucket)
        assert len(rows) == 1
        assert rows[0]["quantity"] == D("3")
        assert rows[0]["margin"] == D("165")
        assert (
            _order_row(wrapped, _order_id(wrapped, legacy_close_pid))["status"]
            == "FILLED"
        )

        candidates = db.list_liquidation_candidates(wrapped)
        own = [c for c in candidates if c["account_id"] == fx.account_id]
        assert len(own) == 1
        assert own[0]["trade_task_id"] is None
    finally:
        conn.rollback()
        db._reset_position_trade_task_schema_cache()

    try:
        assert db.position_trade_task_schema_ready(conn) is True
        # The attributed order survived the rollback as NEW; retrying it now
        # writes only its own trade share.
        _process(conn, open_a_pid)

        assert _account_cash(conn, fx.account_id) == D("900")
        rows = _positions(conn, fx, bucket)
        assert len(rows) == 1
        assert rows[0]["trade_task_id"] == task_a
        assert rows[0]["quantity"] == D("2")
        assert rows[0]["avg_price"] == D("100")
        assert rows[0]["margin"] == D("100")
        retry_order = _order_row(conn, open_a_id)
        assert retry_order["status"] == "FILLED"
        assert retry_order["trade_task_id"] == task_a
        assert len(_fills(conn, open_a_id)) == 1
    finally:
        conn.close()
        db._reset_position_trade_task_schema_cache()


def test_stale_not_ready_cache_reconfirms_and_attributes_new_share_to_trade(
    fx: _Fixture,
) -> None:
    """A cached False inside the TTL window must not fall back to the 4-key write.

    The probe cache is primed as not-ready by running the probe while the V66
    column is dropped in a transaction that is rolled back (restoring the
    column). Inside the TTL window an attributed order fills: the fresh
    confirmation sees the restored column and writes a separate share for A;
    B's quantity/cost/margin remain untouched and no NULL row appears.
    """
    with db.connect() as conn:
        bucket = fx.allocation(conn)
        task_a = fx.trade_task(conn, bucket)
        task_b = fx.trade_task(conn, bucket)

        open_b_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="2",
            price="120",
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=task_b,
        )
        _process(conn, open_b_pid)
        rows = _positions(conn, fx, bucket)
        assert len(rows) == 1
        b_before = dict(rows[0])
        assert b_before["trade_task_id"] == task_b
        assert _account_cash(conn, fx.account_id) == D("880")

        # Drop the column in a rolled-back transaction on the same connection
        # (a second connection would block on the open read transaction).
        with conn.cursor() as cur:
            cur.execute("ALTER TABLE positions DROP COLUMN trade_task_id")
        db._reset_position_trade_task_schema_cache()
        assert db.position_trade_task_schema_ready(conn) is False
        conn.rollback()

        # Column is restored, but the TTL cache still holds the false negative.
        assert db._trade_task_schema_cache["known"] is True
        assert db._trade_task_schema_cache["ready"] is False
        assert db.position_trade_task_schema_ready(conn) is False

        open_a_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="4",
            price="100",
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        _process(conn, open_a_pid)

        rows = _positions(conn, fx, bucket)
        assert len(rows) == 2
        by_task = _rows_by_task(rows)
        assert set(by_task) == {task_a, task_b}
        assert None not in by_task
        assert by_task[task_b] == b_before
        pos_a = by_task[task_a]
        assert pos_a["quantity"] == D("4")
        assert pos_a["avg_price"] == D("100")
        assert pos_a["margin"] == D("200")
        assert pos_a["direction"] == "LONG"
        assert pos_a["leverage"] == 2
        assert _account_cash(conn, fx.account_id) == D("680")

        open_a_id = _order_id(conn, open_a_pid)
        order_a = _order_row(conn, open_a_id)
        assert order_a["status"] == "FILLED"
        assert order_a["trade_task_id"] == task_a
        assert len(_fills(conn, open_a_id)) == 1


def test_catalog_probe_error_blocks_attributed_fill_then_retry_succeeds(
    fx: _Fixture,
) -> None:
    """A raw catalog-probe failure never degrades an attributed fill to 4-key.

    Only ``_trade_task_columns_present`` (the raw catalog query) is stubbed to
    raise; every other SQL statement is real. The failed attempt leaves no
    partial bookkeeping and keeps the order NEW; removing the stub lets the
    next claim retry successfully and attribute A's share.
    """
    with db.connect() as conn:
        bucket = fx.allocation(conn)
        task_a = fx.trade_task(conn, bucket)
        task_b = fx.trade_task(conn, bucket)

        open_b_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="2",
            price="120",
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=task_b,
        )
        _process(conn, open_b_pid)
        b_before = dict(_rows_by_task(_positions(conn, fx, bucket))[task_b])
        assert _account_cash(conn, fx.account_id) == D("880")

        open_a_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="4",
            price="100",
            direction="LONG",
            position_effect="OPEN",
            leverage=2,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        open_a_id = _order_id(conn, open_a_pid)
        cash_before = _account_cash(conn, fx.account_id)
        db._reset_position_trade_task_schema_cache()

        with patch(
            "tradepulse_runtime.execution_engine.db._trade_task_columns_present",
            side_effect=RuntimeError("catalog unavailable"),
        ) as probe:
            _process(conn, open_a_pid)

        probe.assert_called_once()
        assert _account_cash(conn, fx.account_id) == cash_before
        rows = _positions(conn, fx, bucket)
        assert len(rows) == 1
        assert rows[0] == b_before
        order = _order_row(conn, open_a_id)
        assert order["status"] == "NEW"
        assert order["reject_reason"] is None
        assert order["trade_task_id"] == task_a
        assert _fills(conn, open_a_id) == []
        assert db._trade_task_schema_cache["known"] is True
        assert db._trade_task_schema_cache["ready"] is False

        # Without the stub the next pass re-confirms immediately (no TTL wait).
        _process(conn, open_a_pid)
        rows = _positions(conn, fx, bucket)
        assert len(rows) == 2
        by_task = _rows_by_task(rows)
        assert by_task[task_b] == b_before
        pos_a = by_task[task_a]
        assert pos_a["quantity"] == D("4")
        assert pos_a["avg_price"] == D("100")
        assert pos_a["margin"] == D("200")
        assert _account_cash(conn, fx.account_id) == D("680")
        order = _order_row(conn, open_a_id)
        assert order["status"] == "FILLED"
        assert order["trade_task_id"] == task_a
        assert len(_fills(conn, open_a_id)) == 1


def test_spot_path_blocks_attributed_order_before_v66_confirmed(
    fx: _Fixture,
) -> None:
    """The spot (no-leverage) path also refuses attributed fills before V66.

    Forcing the pre-V58 spot dispatch on a schema whose V66 column is absent
    must block the attributed order before any write; after the outer rollback
    restores the column, retrying writes only A's share.
    """
    conn = db.connect()
    try:
        wrapped = _NestedCommitConnection(conn)
        bucket = fx.allocation(wrapped)
        task_a = fx.trade_task(wrapped, bucket)

        with wrapped.cursor() as cur:
            cur.execute("ALTER TABLE positions DROP COLUMN trade_task_id")
        # Keep the dropped column across the blocked order's savepoint rollback.
        wrapped.commit()
        db._reset_position_trade_task_schema_cache()
        engine._reset_margin_schema_cache()

        spot_pid = _insert_order(
            wrapped,
            fx,
            side="BUY",
            qty="2",
            price="100",
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        spot_id = _order_id(wrapped, spot_pid)
        cash_before = _account_cash(wrapped, fx.account_id)
        with patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=False,
        ):
            _process(wrapped, spot_pid)

        assert _account_cash(wrapped, fx.account_id) == cash_before
        assert _positions_without_trade_task(wrapped, fx, bucket) == []
        order = _order_row(wrapped, spot_id)
        assert order["status"] == "NEW"
        assert order["trade_task_id"] == task_a
        assert order["reject_reason"] is None
        assert _fills(wrapped, spot_id) == []
    finally:
        conn.rollback()
        db._reset_position_trade_task_schema_cache()
        engine._reset_margin_schema_cache()

    try:
        assert db.position_trade_task_schema_ready(conn) is True
        db._reset_position_trade_task_schema_cache()
        engine._reset_margin_schema_cache()
        bucket = fx.allocation(conn)
        task_a = fx.trade_task(conn, bucket)
        retry_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="2",
            price="100",
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        with patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=False,
        ):
            _process(conn, retry_pid)

        rows = _positions(conn, fx, bucket)
        assert len(rows) == 1
        assert rows[0]["trade_task_id"] == task_a
        assert rows[0]["quantity"] == D("2")
        assert rows[0]["avg_price"] == D("100")
        assert rows[0]["direction"] == "LONG"
        assert _account_cash(conn, fx.account_id) == D("800")
        retry_id = _order_id(conn, retry_pid)
        order = _order_row(conn, retry_id)
        assert order["status"] == "FILLED"
        assert order["trade_task_id"] == task_a
        assert len(_fills(conn, retry_id)) == 1
    finally:
        conn.close()
        db._reset_position_trade_task_schema_cache()
        engine._reset_margin_schema_cache()


def test_spot_position_statements_are_scoped_to_long_and_trade_share(
    fx: _Fixture,
) -> None:
    """Spot load/apply (NULL attribution) cannot read or rewrite A/B shares.

    A and B hold LONG shares in the bucket, plus a bucket-scoped SHORT row.
    A legacy spot fill with no trade task sees a zero LONG position, inserts
    its own NULL LONG share, and its update/delete affect only that row.
    """
    with db.connect() as conn:
        bucket = fx.allocation(conn)
        task_a = fx.trade_task(conn, bucket)
        task_b = fx.trade_task(conn, bucket)

        open_a_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="1",
            price="100",
            direction="LONG",
            position_effect="OPEN",
            leverage=1,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        _process(conn, open_a_pid)
        open_b_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="2",
            price="90",
            direction="LONG",
            position_effect="OPEN",
            leverage=1,
            allocation_id=bucket,
            trade_task_id=task_b,
        )
        _process(conn, open_b_pid)
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO positions (
                    account_id, instrument_id, allocation_id,
                    quantity, avg_price, direction, leverage, margin,
                    liquidation_price, trade_task_id
                ) VALUES (%s, %s, %s, 1, 50, 'SHORT', 1, 50, 49.75, NULL)
                """,
                (fx.account_id, fx.instrument_id, bucket),
            )
        conn.commit()

        rows_before = _positions(conn, fx, bucket)
        by_task = _rows_by_task(rows_before)
        a_before = dict(by_task[task_a])
        b_before = dict(by_task[task_b])
        shorts_before = [r for r in rows_before if r["direction"] == "SHORT"]
        assert len(shorts_before) == 1
        short_before = dict(shorts_before[0])

        # Spot load keyed to trade_task_id=None sees no share (A and B are LONG
        # rows for other trades; the NULL row is SHORT).
        cash, qty, avg = db.load_account_position(
            conn, fx.account_id, fx.instrument_id, bucket, trade_task_id=None
        )
        assert qty == D("0")
        assert avg == D("0")
        assert cash == _account_cash(conn, fx.account_id)
        # The same spot key does find its own trade's share when attributed.
        _, a_qty, a_avg = db.load_account_position(
            conn, fx.account_id, fx.instrument_id, bucket, trade_task_id=task_a
        )
        assert (a_qty, a_avg) == (D("1"), D("100"))

        spot_open_pid = _insert_order(
            conn, fx, side="BUY", qty="3", price="80", allocation_id=bucket
        )
        spot_open_id = _order_id(conn, spot_open_pid)
        before_cash = _account_cash(conn, fx.account_id)
        db.apply_fill(
            conn,
            spot_open_id,
            fx.account_id,
            fx.instrument_id,
            D("3"),
            D("80"),
            before_cash - D("240"),
            D("3"),
            D("80"),
            allocation_id=bucket,
            trade_task_id=None,
        )
        conn.commit()

        rows = _positions(conn, fx, bucket)
        assert len(rows) == 4
        by_task_direction = {(r["trade_task_id"], r["direction"]): r for r in rows}
        assert by_task_direction[(task_a, "LONG")] == a_before
        assert by_task_direction[(task_b, "LONG")] == b_before
        assert by_task_direction[(None, "SHORT")] == short_before
        spot_row = by_task_direction[(None, "LONG")]
        assert spot_row["quantity"] == D("3")
        assert spot_row["avg_price"] == D("80")

        # Update via the spot path rewrites only the NULL LONG row.
        db.apply_fill(
            conn,
            spot_open_id,
            fx.account_id,
            fx.instrument_id,
            D("3"),
            D("80"),
            before_cash - D("240"),
            D("5"),
            D("80"),
            allocation_id=bucket,
            trade_task_id=None,
        )
        conn.commit()
        rows = _positions(conn, fx, bucket)
        by_task_direction = {(r["trade_task_id"], r["direction"]): r for r in rows}
        assert by_task_direction[(task_a, "LONG")] == a_before
        assert by_task_direction[(task_b, "LONG")] == b_before
        assert by_task_direction[(None, "SHORT")] == short_before
        assert by_task_direction[(None, "LONG")]["quantity"] == D("5")

        # Close via the spot path deletes only the NULL LONG row; A/B and the
        # bucket's SHORT row survive untouched.
        db.apply_fill(
            conn,
            spot_open_id,
            fx.account_id,
            fx.instrument_id,
            D("5"),
            D("80"),
            before_cash,
            D("0"),
            D("0"),
            allocation_id=bucket,
            trade_task_id=None,
        )
        conn.commit()
        rows = _positions(conn, fx, bucket)
        assert len(rows) == 3
        by_task_direction = {(r["trade_task_id"], r["direction"]): r for r in rows}
        assert by_task_direction[(task_a, "LONG")] == a_before
        assert by_task_direction[(task_b, "LONG")] == b_before
        assert by_task_direction[(None, "SHORT")] == short_before


def test_spot_engine_path_without_trade_task_does_not_rewrite_trade_shares(
    fx: _Fixture,
) -> None:
    """The engine's spot dispatch (pre-V58 path) leaves trade-owned LONG shares alone.

    A and B own LONG shares in one bucket. A legacy spot order without trade
    attribution takes the spot path and must only create/close the NULL share.
    """
    with db.connect() as conn:
        bucket = fx.allocation(conn)
        task_a = fx.trade_task(conn, bucket)
        task_b = fx.trade_task(conn, bucket)

        open_a_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="1",
            price="100",
            direction="LONG",
            position_effect="OPEN",
            leverage=1,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        _process(conn, open_a_pid)
        open_b_pid = _insert_order(
            conn,
            fx,
            side="BUY",
            qty="2",
            price="90",
            direction="LONG",
            position_effect="OPEN",
            leverage=1,
            allocation_id=bucket,
            trade_task_id=task_b,
        )
        _process(conn, open_b_pid)
        rows = _rows_by_task(_positions(conn, fx, bucket))
        a_before = dict(rows[task_a])
        b_before = dict(rows[task_b])

        spot_buy_pid = _insert_order(
            conn, fx, side="BUY", qty="3", price="80", allocation_id=bucket
        )
        spot_sell_pid = _insert_order(
            conn, fx, side="SELL", qty="3", price="85", allocation_id=bucket
        )
        # Force the engine's pre-V58 spot path on the migrated database.
        with patch(
            "tradepulse_runtime.execution_engine.db.margin_schema_ready",
            return_value=False,
        ):
            _process(conn, spot_buy_pid)

            rows = _positions(conn, fx, bucket)
            assert len(rows) == 3
            by_task = _rows_by_task(rows)
            assert by_task[task_a] == a_before
            assert by_task[task_b] == b_before
            assert by_task[None]["quantity"] == D("3")
            assert by_task[None]["avg_price"] == D("80")

            _process(conn, spot_sell_pid)

        rows = _positions(conn, fx, bucket)
        assert len(rows) == 2
        by_task = _rows_by_task(rows)
        assert by_task[task_a] == a_before
        assert by_task[task_b] == b_before
        assert _order_row(conn, _order_id(conn, spot_buy_pid))["status"] == "FILLED"
        assert _order_row(conn, _order_id(conn, spot_sell_pid))["status"] == "FILLED"
