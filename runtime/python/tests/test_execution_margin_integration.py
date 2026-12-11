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

    def cleanup(self, conn) -> None:
        with conn.cursor() as cur:
            if self.account_id is not None:
                cur.execute(
                    "DELETE FROM fills WHERE order_id IN (SELECT id FROM orders WHERE account_id = %s)",
                    (self.account_id,),
                )
                cur.execute("DELETE FROM orders WHERE account_id = %s", (self.account_id,))
                cur.execute("DELETE FROM positions WHERE account_id = %s", (self.account_id,))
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
    engine.process_order(conn, order)


def _account_cash(conn, account_id: int) -> Decimal:
    with conn.cursor() as cur:
        cur.execute("SELECT cash FROM accounts WHERE id = %s", (account_id,))
        return D(str(cur.fetchone()["cash"]))


def _positions(conn, fx: _Fixture, allocation_id: int | None = None) -> list[dict]:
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


def _order_row(conn, order_id: int) -> dict:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT status, reject_reason, direction, position_effect, leverage, margin
            FROM orders WHERE id = %s
            """,
            (order_id,),
        )
        return dict(cur.fetchone())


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
