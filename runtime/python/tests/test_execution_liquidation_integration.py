"""Forced-liquidation scan against a real migrated database (V58/V59).

Skipped unless ``PG_DSN`` points at a database migrated with the Java Flyway
migrations (the Java contract test supplies a Testcontainers DSN).

  PG_DSN=postgresql://… pytest tests/test_execution_liquidation_integration.py -m integration -v

Positions are seeded with direct SQL to represent already-open margin/short
rows; ``run_liquidation_scan`` then exercises the real candidate query, candle
lookup, order insert and fill bookkeeping. Every case creates its own isolated
user/account/instrument with a random suffix and cleans up in ``finally``.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Iterator

import pytest

from tradepulse_runtime.execution_engine import db, matching
from tradepulse_runtime.execution_engine.liquidation import run_liquidation_scan

pytestmark = pytest.mark.integration

PG_DSN = os.environ.get("PG_DSN")
D = Decimal

_OPEN_TIME = datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc)


def _skip_no_dsn() -> None:
    if not PG_DSN:
        pytest.skip("PG_DSN unset — integration smoke skipped")


class _Fixture:
    """One isolated user/account/instrument set with idempotent cleanup."""

    def __init__(self, suffix: str) -> None:
        self.suffix = suffix
        self.instrument_id = f"BINANCE:SPOT:LIQ{suffix}"
        self.user_id: int | None = None
        self.account_id: int | None = None
        self.strategy_ids: list[int] = []
        self.allocation_ids: list[int] = []
        self.trade_task_ids: list[int] = []

    def seed(self, conn, *, cash: str = "900") -> None:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (public_id, email, password_hash, role, status)
                VALUES (%s::uuid, %s, %s, 'USER', 'ACTIVE')
                RETURNING id
                """,
                (
                    str(uuid.uuid4()),
                    f"liquidation-{self.suffix}@test.local",
                    "$2a$10$liquidationfixturehash0000000000000000000000000000",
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
                ) VALUES (%s, 'CRYPTO', 'BINANCE', %s, 'liquidation-test', 'LIQ', 'USDT',
                          'SPOT', 'ACTIVE', NOW(), NOW())
                """,
                (self.instrument_id, f"LIQ{self.suffix}"),
            )
        conn.commit()

    def _create_strategy(self, conn) -> int:
        assert self.user_id is not None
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
                    f"liq-strategy-{self.suffix}-{uuid.uuid4().hex[:8]}",
                    self.instrument_id,
                ),
            )
            strategy_id = int(cur.fetchone()["id"])
            self.strategy_ids.append(strategy_id)
        return strategy_id

    def allocation(self, conn) -> int:
        assert self.user_id is not None and self.account_id is not None
        strategy_id = self._create_strategy(conn)
        with conn.cursor() as cur:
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
        """Create a real trade task (own strategy + subscription) for the fixture."""
        assert self.user_id is not None and self.account_id is not None
        strategy_id = self._create_strategy(conn)
        with conn.cursor() as cur:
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
                    f"liq-task-{self.suffix}-{uuid.uuid4().hex[:8]}",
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
            cur.execute(
                "DELETE FROM candles WHERE instrument_id = %s", (self.instrument_id,)
            )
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
            cur.execute(
                "DELETE FROM instruments WHERE instrument_id = %s", (self.instrument_id,)
            )
        conn.commit()


@pytest.fixture()
def fx() -> Iterator[_Fixture]:
    _skip_no_dsn()
    fixture = _Fixture(uuid.uuid4().hex[:10].upper())
    conn = db.connect()
    db._reset_position_trade_task_schema_cache()
    try:
        fixture.seed(conn)
        yield fixture
    finally:
        conn.close()
        cleanup_conn = db.connect()
        try:
            fixture.cleanup(cleanup_conn)
        finally:
            cleanup_conn.close()
        db._reset_position_trade_task_schema_cache()


def _insert_position(
    conn,
    fx: _Fixture,
    *,
    direction: str,
    quantity: str,
    avg_price: str,
    leverage: int,
    margin: str,
    liquidation_price: Decimal | None,
    strategy_id: int | None = None,
    allocation_id: int | None = None,
    instrument_id: str | None = None,
    trade_task_id: int | None = None,
) -> int:
    with conn.cursor() as cur:
        columns = [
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
        values: list[object] = [
            fx.account_id,
            instrument_id or fx.instrument_id,
            allocation_id,
            D(quantity),
            D(avg_price),
            strategy_id,
            direction,
            leverage,
            D(margin),
            liquidation_price,
        ]
        if trade_task_id is not None:
            columns.append("trade_task_id")
            values.append(trade_task_id)
        placeholders = ", ".join("%s" for _ in columns)
        cur.execute(
            f"INSERT INTO positions ({', '.join(columns)}) "
            f"VALUES ({placeholders}) RETURNING id",
            values,
        )
        position_id_out = int(cur.fetchone()["id"])
    conn.commit()
    return position_id_out


def _insert_candle(
    conn,
    fx: _Fixture,
    *,
    low: str,
    high: str,
    close: str,
    instrument_id: str | None = None,
    open_time: datetime = _OPEN_TIME,
) -> None:
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO candles (
                instrument_id, venue, interval, open_time,
                open, high, low, close, volume, source, as_of
            ) VALUES (%s, 'BINANCE', '5m', %s, %s, %s, %s, %s, 0, 'TEST', %s)
            """,
            (
                instrument_id or fx.instrument_id,
                open_time,
                D(close),
                D(high),
                D(low),
                D(close),
                open_time,
            ),
        )
    conn.commit()


def _cash(conn, account_id: int) -> Decimal:
    with conn.cursor() as cur:
        cur.execute("SELECT cash FROM accounts WHERE id = %s", (account_id,))
        return D(str(cur.fetchone()["cash"]))


def _positions(conn, fx: _Fixture) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, instrument_id, direction, quantity, avg_price, leverage, margin,
                   liquidation_price, allocation_id, trade_task_id
            FROM positions
            WHERE account_id = %s
            ORDER BY id
            """,
            (fx.account_id,),
        )
        return [dict(row) for row in cur.fetchall()]


def _orders(conn, fx: _Fixture) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, status, order_source, position_effect, direction, side,
                   quantity, price, leverage, margin, client_order_id,
                   auto_executed, strategy_id, allocation_id, mode, trade_task_id
            FROM orders
            WHERE account_id = %s
            ORDER BY id
            """,
            (fx.account_id,),
        )
        return [dict(row) for row in cur.fetchall()]


def _fills(conn, order_id: int) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT quantity, price, direction, position_effect, leverage
            FROM fills
            WHERE order_id = %s
            ORDER BY id
            """,
            (order_id,),
        )
        return [dict(row) for row in cur.fetchall()]


# ---------------------------------------------------------------------------
# 1. 2x long: low touches the liquidation price
# ---------------------------------------------------------------------------


def test_long_2x_liquidated_at_liquidation_price(fx: _Fixture) -> None:
    liq_price = matching.liquidation_price(D("100"), "LONG", 2)
    assert liq_price == D("50.5")
    with db.connect() as conn:
        position_id = _insert_position(
            conn,
            fx,
            direction="LONG",
            quantity="2",
            avg_price="100",
            leverage=2,
            margin="100",
            liquidation_price=liq_price,
        )
        # Opening the 2x long (notional 200) at cash 900 left this balance.
        _insert_candle(conn, fx, low="50.5", high="101", close="60")

        before = _cash(conn, fx.account_id)
        assert before == D("900")
        assert run_liquidation_scan(conn) == 1

        assert _positions(conn, fx) == []
        orders = _orders(conn, fx)
        assert len(orders) == 1
        order = orders[0]
        assert order["status"] == "FILLED"
        assert order["order_source"] == "LIQUIDATION"
        assert order["position_effect"] == "CLOSE"
        assert order["direction"] == "LONG"
        assert order["side"] == "SELL"
        assert order["price"] == liq_price
        assert order["quantity"] == D("2")
        assert order["leverage"] == 2
        assert order["mode"] == "PAPER"
        assert order["auto_executed"] is False
        assert order["client_order_id"] == (
            f"liq:{position_id}:{int(_OPEN_TIME.timestamp() * 1000)}"
        )

        # Refund = released margin 100 + pnl (50.5 - 100) * 2 = 1 ≈ 0.5% of
        # the 200 notional; cash increases by exactly the refund.
        refund = D(str(order["margin"]))
        assert refund == D("1.0")
        assert abs(refund - D("200") * D("0.005")) < D("0.000000000000000001")
        assert _cash(conn, fx.account_id) == before + refund

        fills = _fills(conn, int(order["id"]))
        assert len(fills) == 1
        assert fills[0]["quantity"] == D("2")
        assert fills[0]["price"] == liq_price
        assert fills[0]["direction"] == "LONG"
        assert fills[0]["position_effect"] == "CLOSE"
        assert fills[0]["leverage"] == 2


# ---------------------------------------------------------------------------
# 2. 3x short: high touches the liquidation price
# ---------------------------------------------------------------------------


def test_short_3x_liquidated_when_high_touches(fx: _Fixture) -> None:
    liq_price = matching.liquidation_price(D("100"), "SHORT", 3)
    with db.connect() as conn:
        _insert_position(
            conn,
            fx,
            direction="SHORT",
            quantity="3",
            avg_price="100",
            leverage=3,
            margin="100",
            liquidation_price=liq_price,
        )
        _insert_candle(conn, fx, low="100", high="133", close="130")

        before = _cash(conn, fx.account_id)
        assert run_liquidation_scan(conn) == 1

        assert _positions(conn, fx) == []
        orders = _orders(conn, fx)
        assert len(orders) == 1
        order = orders[0]
        assert order["status"] == "FILLED"
        assert order["order_source"] == "LIQUIDATION"
        assert order["position_effect"] == "CLOSE"
        assert order["direction"] == "SHORT"
        assert order["side"] == "BUY"
        assert order["price"] == liq_price
        assert order["leverage"] == 3

        refund = D(str(order["margin"]))
        assert abs(refund - D("300") * D("0.005")) < D("0.000000000000001")
        assert _cash(conn, fx.account_id) == before + refund

        fills = _fills(conn, int(order["id"]))
        assert len(fills) == 1
        assert fills[0]["direction"] == "SHORT"
        assert fills[0]["leverage"] == 3


# ---------------------------------------------------------------------------
# 3. Candle does not touch the liquidation price: no writes
# ---------------------------------------------------------------------------


def test_untouched_candle_changes_nothing(fx: _Fixture) -> None:
    liq_price = matching.liquidation_price(D("100"), "LONG", 2)
    with db.connect() as conn:
        _insert_position(
            conn,
            fx,
            direction="LONG",
            quantity="2",
            avg_price="100",
            leverage=2,
            margin="100",
            liquidation_price=liq_price,
        )
        _insert_candle(conn, fx, low="60", high="105", close="70")

        before = _cash(conn, fx.account_id)
        assert run_liquidation_scan(conn) == 0

        positions = _positions(conn, fx)
        assert len(positions) == 1
        assert positions[0]["quantity"] == D("2")
        assert _cash(conn, fx.account_id) == before
        assert _orders(conn, fx) == []


# ---------------------------------------------------------------------------
# 4. 1x long never liquidates, even far below a stale liquidation price
# ---------------------------------------------------------------------------


def test_leverage_1_long_is_never_liquidated(fx: _Fixture) -> None:
    with db.connect() as conn:
        _insert_position(
            conn,
            fx,
            direction="LONG",
            quantity="2",
            avg_price="100",
            leverage=1,
            margin="200",
            liquidation_price=D("50"),
        )
        _insert_candle(conn, fx, low="1", high="105", close="2")

        before = _cash(conn, fx.account_id)
        assert run_liquidation_scan(conn) == 0

        positions = _positions(conn, fx)
        assert len(positions) == 1
        assert positions[0]["quantity"] == D("2")
        assert _cash(conn, fx.account_id) == before
        assert _orders(conn, fx) == []


# ---------------------------------------------------------------------------
# 5. A second scan on the same candle is a no-op
# ---------------------------------------------------------------------------


def test_same_position_is_liquidated_only_once(fx: _Fixture) -> None:
    liq_price = matching.liquidation_price(D("100"), "LONG", 2)
    with db.connect() as conn:
        _insert_position(
            conn,
            fx,
            direction="LONG",
            quantity="2",
            avg_price="100",
            leverage=2,
            margin="100",
            liquidation_price=liq_price,
        )
        _insert_candle(conn, fx, low="50", high="101", close="55")

        assert run_liquidation_scan(conn) == 1
        cash_after_first = _cash(conn, fx.account_id)
        orders_after_first = _orders(conn, fx)
        assert len(orders_after_first) == 1

        assert run_liquidation_scan(conn) == 0
        assert _cash(conn, fx.account_id) == cash_after_first
        assert _orders(conn, fx) == orders_after_first
        assert _positions(conn, fx) == []


# ---------------------------------------------------------------------------
# 6. An existing liquidation order for the same candle blocks a duplicate
# ---------------------------------------------------------------------------


def test_duplicate_client_order_id_blocks_second_liquidation(fx: _Fixture) -> None:
    liq_price = matching.liquidation_price(D("100"), "LONG", 2)
    with db.connect() as conn:
        position_id = _insert_position(
            conn,
            fx,
            direction="LONG",
            quantity="2",
            avg_price="100",
            leverage=2,
            margin="100",
            liquidation_price=liq_price,
        )
        _insert_candle(conn, fx, low="50", high="101", close="55")
        client_order_id = f"liq:{position_id}:{int(_OPEN_TIME.timestamp() * 1000)}"
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO orders (
                    public_id, account_id, instrument_id, side, quantity, price,
                    status, mode, direction, position_effect, leverage,
                    order_source, client_order_id, created_at, updated_at
                ) VALUES (%s::uuid, %s, %s, 'SELL', 2, %s, 'FILLED', 'PAPER',
                          'LONG', 'CLOSE', 2, 'LIQUIDATION', %s, NOW(), NOW())
                """,
                (str(uuid.uuid4()), fx.account_id, fx.instrument_id, liq_price, client_order_id),
            )
        conn.commit()

        before = _cash(conn, fx.account_id)
        assert run_liquidation_scan(conn) == 0

        positions = _positions(conn, fx)
        assert len(positions) == 1
        assert positions[0]["id"] == position_id
        assert _cash(conn, fx.account_id) == before
        orders = _orders(conn, fx)
        assert len(orders) == 1
        assert orders[0]["client_order_id"] == client_order_id


# ---------------------------------------------------------------------------
# 7. LIVE accounts are never liquidated by this worker
# ---------------------------------------------------------------------------


def test_live_account_position_is_not_scanned(fx: _Fixture) -> None:
    liq_price = matching.liquidation_price(D("100"), "LONG", 2)
    with db.connect() as conn:
        # Turn the fixture account into a LIVE crypto account; every other
        # test gets its own fixture, so this only affects this case.
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE accounts
                SET mode = 'LIVE', category = 'CRYPTO', venue = 'BINANCE'
                WHERE id = %s
                """,
                (fx.account_id,),
            )
        conn.commit()
        _insert_position(
            conn,
            fx,
            direction="LONG",
            quantity="2",
            avg_price="100",
            leverage=2,
            margin="100",
            liquidation_price=liq_price,
        )
        _insert_candle(conn, fx, low="1", high="101", close="2")

        before = _cash(conn, fx.account_id)
        assert run_liquidation_scan(conn) == 0

        positions = _positions(conn, fx)
        assert len(positions) == 1
        assert _cash(conn, fx.account_id) == before
        assert _orders(conn, fx) == []


# ---------------------------------------------------------------------------
# 8. One broken position does not block another position's liquidation
# ---------------------------------------------------------------------------


def test_broken_position_does_not_block_other_liquidations(fx: _Fixture) -> None:
    good_instrument = fx.instrument_id
    bad_instrument = f"BINANCE:SPOT:BAD{fx.suffix}"
    liq_price = matching.liquidation_price(D("100"), "LONG", 2)
    with db.connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO instruments (
                    instrument_id, asset_class, venue, symbol, name,
                    base_currency, quote_currency, product_type, status,
                    created_at, updated_at
                ) VALUES (%s, 'CRYPTO', 'BINANCE', %s, 'bad-test', 'BAD', 'USDT',
                          'SPOT', 'ACTIVE', NOW(), NOW())
                """,
                (bad_instrument, f"BAD{fx.suffix}"),
            )
        conn.commit()
        try:
            # Invalid data: a 0 liquidation price triggers (low 0) but makes
            # apply_close reject the fill ("price must be positive").
            _insert_position(
                conn,
                fx,
                direction="LONG",
                quantity="1",
                avg_price="100",
                leverage=2,
                margin="50",
                liquidation_price=D("0"),
                instrument_id=bad_instrument,
            )
            _insert_position(
                conn,
                fx,
                direction="LONG",
                quantity="2",
                avg_price="100",
                leverage=2,
                margin="100",
                liquidation_price=liq_price,
            )
            _insert_candle(
                conn, fx, low="0", high="100", close="50", instrument_id=bad_instrument
            )
            _insert_candle(conn, fx, low="50", high="101", close="55")

            assert run_liquidation_scan(conn) == 1

            positions = _positions(conn, fx)
            assert len(positions) == 1
            assert positions[0]["instrument_id"] == bad_instrument

            orders = _orders(conn, fx)
            assert len(orders) == 1
            assert orders[0]["order_source"] == "LIQUIDATION"
            assert orders[0]["status"] == "FILLED"
        finally:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM candles WHERE instrument_id = %s", (bad_instrument,))
                cur.execute(
                    "DELETE FROM positions WHERE account_id = %s AND instrument_id = %s",
                    (fx.account_id, bad_instrument),
                )
                cur.execute(
                    "DELETE FROM instruments WHERE instrument_id = %s", (bad_instrument,)
                )
            conn.commit()


# ---------------------------------------------------------------------------
# 9. V66 trade-scoped shares: liquidation only closes its own trade's share
# ---------------------------------------------------------------------------


def _seed_two_trade_shares(fx: _Fixture):
    conn = db.connect()
    bucket = fx.allocation(conn)
    task_a = fx.trade_task(conn, bucket)
    task_b = fx.trade_task(conn, bucket)
    liq_a = matching.liquidation_price(D("120"), "LONG", 2)
    liq_b = matching.liquidation_price(D("100"), "LONG", 2)
    pos_a = _insert_position(
        conn,
        fx,
        direction="LONG",
        quantity="2",
        avg_price="120",
        leverage=2,
        margin="120",
        liquidation_price=liq_a,
        allocation_id=bucket,
        trade_task_id=task_a,
    )
    pos_b = _insert_position(
        conn,
        fx,
        direction="LONG",
        quantity="2",
        avg_price="100",
        leverage=2,
        margin="100",
        liquidation_price=liq_b,
        allocation_id=bucket,
        trade_task_id=task_b,
    )
    return conn, bucket, task_a, task_b, liq_a, liq_b, pos_a, pos_b


def test_liquidation_of_one_trade_only_closes_its_share_and_attributes_order(
    fx: _Fixture,
) -> None:
    """When only A's 2x LONG triggers, only A is closed; B's share is untouched
    and the liquidation order carries A's trade_task_id."""
    conn, bucket, task_a, task_b, liq_a, _liq_b, pos_a, pos_b = _seed_two_trade_shares(fx)
    try:
        # A liq at 60.6 triggers on low 60; B liq at 50.5 does not (low 60 > 50.5).
        _insert_candle(conn, fx, low="60", high="121", close="70")
        before = _cash(conn, fx.account_id)
        assert run_liquidation_scan(conn) == 1

        positions = _positions(conn, fx)
        assert len(positions) == 1
        assert positions[0]["id"] == pos_b
        assert positions[0]["trade_task_id"] == task_b
        assert positions[0]["quantity"] == D("2")
        assert positions[0]["avg_price"] == D("100")
        assert positions[0]["margin"] == D("100")
        assert positions[0]["liquidation_price"] == _liq_b

        orders = _orders(conn, fx)
        assert len(orders) == 1
        order = orders[0]
        assert order["order_source"] == "LIQUIDATION"
        assert order["status"] == "FILLED"
        assert order["position_effect"] == "CLOSE"
        assert order["direction"] == "LONG"
        assert order["side"] == "SELL"
        assert order["trade_task_id"] == task_a
        assert order["allocation_id"] == bucket
        assert order["price"] == liq_a
        assert order["quantity"] == D("2")
        assert order["client_order_id"] == (
            f"liq:{pos_a}:{int(_OPEN_TIME.timestamp() * 1000)}"
        )

        # Refund = released margin 120 + pnl (60.6 - 120) * 2 = 1.2.
        refund = D(str(order["margin"]))
        assert refund == D("1.2")
        assert _cash(conn, fx.account_id) == before + refund

        fills = _fills(conn, int(order["id"]))
        assert len(fills) == 1
        assert fills[0]["quantity"] == D("2")
        assert fills[0]["price"] == liq_a
        assert fills[0]["direction"] == "LONG"
        assert fills[0]["position_effect"] == "CLOSE"
    finally:
        conn.close()


def test_liquidation_when_both_trades_trigger_closes_each_share_separately(
    fx: _Fixture,
) -> None:
    """Both shares trigger: each trade gets its own liquidation order attributed
    to its own trade_task_id and both rows are deleted."""
    conn, _bucket, task_a, task_b, liq_a, liq_b, pos_a, pos_b = _seed_two_trade_shares(fx)
    try:
        _insert_candle(conn, fx, low="40", high="121", close="60")
        before = _cash(conn, fx.account_id)
        assert run_liquidation_scan(conn) == 2

        assert _positions(conn, fx) == []
        orders = _orders(conn, fx)
        assert len(orders) == 2
        assert all(o["status"] == "FILLED" for o in orders)
        assert all(o["order_source"] == "LIQUIDATION" for o in orders)
        by_task = {o["trade_task_id"]: o for o in orders}
        assert set(by_task) == {task_a, task_b}

        order_a = by_task[task_a]
        order_b = by_task[task_b]
        assert order_a["client_order_id"] == (
            f"liq:{pos_a}:{int(_OPEN_TIME.timestamp() * 1000)}"
        )
        assert order_b["client_order_id"] == (
            f"liq:{pos_b}:{int(_OPEN_TIME.timestamp() * 1000)}"
        )
        assert order_a["price"] == liq_a
        assert order_b["price"] == liq_b
        assert order_a["quantity"] == D("2")
        assert order_b["quantity"] == D("2")
        assert order_a["side"] == "SELL"
        assert order_b["side"] == "SELL"

        # Refunds: A 120 + (liq_a-120)*2 = 1.2; B 100 + (liq_b-100)*2 = 1.0.
        refund_a = D(str(order_a["margin"]))
        refund_b = D(str(order_b["margin"]))
        assert refund_a == D("1.2")
        assert refund_b == D("1.0")
        assert _cash(conn, fx.account_id) == before + refund_a + refund_b
    finally:
        conn.close()


def test_liquidation_of_null_attributed_share_keeps_other_trades_intact(
    fx: _Fixture,
) -> None:
    """A pre-V66 / unattributed row (trade_task_id NULL) liquidates only itself."""
    with db.connect() as conn:
        bucket = fx.allocation(conn)
        task_a = fx.trade_task(conn, bucket)
        liq_a = matching.liquidation_price(D("120"), "LONG", 2)
        liq_null = matching.liquidation_price(D("100"), "LONG", 2)
        _insert_position(
            conn,
            fx,
            direction="LONG",
            quantity="2",
            avg_price="120",
            leverage=2,
            margin="120",
            liquidation_price=liq_a,
            allocation_id=bucket,
            trade_task_id=task_a,
        )
        null_pos_id = _insert_position(
            conn,
            fx,
            direction="LONG",
            quantity="2",
            avg_price="100",
            leverage=2,
            margin="100",
            liquidation_price=liq_null,
            allocation_id=bucket,
            trade_task_id=None,
        )
        _insert_candle(conn, fx, low="45", high="121", close="60")
        assert run_liquidation_scan(conn) == 2

        assert _positions(conn, fx) == []
        orders = _orders(conn, fx)
        assert len(orders) == 2
        by_task = {o["trade_task_id"]: o for o in orders}
        assert set(by_task) == {task_a, None}
        assert by_task[None]["client_order_id"] == (
            f"liq:{null_pos_id}:{int(_OPEN_TIME.timestamp() * 1000)}"
        )
    conn.close()
