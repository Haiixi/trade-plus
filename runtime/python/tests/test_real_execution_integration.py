"""真实执行离线闭环集成测试（真实 PostgreSQL + 回环假 Deepcoin/准入服务）。

Skipped unless ``PG_DSN`` points at a database migrated with V1..V68.

``PG_DSN=postgresql://… pytest tests/test_real_execution_integration.py -m integration -v``

所有交易/账户/连接/订单数据使用隔离 fixture 并在 finally 清理；HTTP 全部走
127.0.0.1 回环假服务，绝不访问真实交易所或 Java 后端。
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import httpx
import pytest

from support import load_fake_deepcoin
from support.fakes import FakeAdmissionServer, DEFAULT_TOKEN
from tradepulse_runtime.execution_engine import (
    db,
    deepcoin,
    engine,
    liquidation,
    real_execution,
    secrets_crypto,
)
from tradepulse_runtime.execution_engine.matching import liquidation_price
from tradepulse_runtime.execution_engine.secrets_crypto import seal

pytestmark = pytest.mark.integration

PG_DSN = os.environ.get("PG_DSN")
D = Decimal
MARKET_INSTRUMENT = "BINANCE:SWAP:BTC-USDT"
DEEPCOIN_INST = "BTC-USDT-SWAP"
AES_KEY = base64.b64encode(b"0123456789abcdef0123456789abcdef").decode("ascii")
ADMISSION_TOKEN = DEFAULT_TOKEN

SPEC = {
    "ctVal": "0.001",
    "ctValCcy": "BTC",
    "lotSz": "1",
    "minSz": "1",
    "tickSz": "0.1",
    "maxMktSz": "200000",
    "maxLmtSz": "200000",
    "lever": "125",
    "state": "live",
    "quoteCcy": "USDT",
    "ctType": "linear",
}


def _skip_no_dsn() -> None:
    if not PG_DSN:
        pytest.skip("PG_DSN unset — integration smoke skipped")


def _client_order_id() -> str:
    return "TP" + uuid.uuid4().hex[:18].upper()


class _Stack:
    def __init__(self, fake, admission):
        self.fake = fake
        self.admission = admission


@pytest.fixture()
def stack(monkeypatch):
    _skip_no_dsn()
    fake_mod = load_fake_deepcoin()
    fake = fake_mod.FakeDeepcoinServer().start()
    admission = FakeAdmissionServer(token=ADMISSION_TOKEN).start()
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_BASE_URL", fake.base_url)
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", admission.base_url)
    monkeypatch.setenv("TRADEPULSE_INTERNAL_TOKEN", ADMISSION_TOKEN)
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", "2")
    monkeypatch.setenv("TRADEPULSE_SECRETS_AES_KEY", AES_KEY)
    monkeypatch.setattr(deepcoin, "MIN_INTERVAL_SEC", 0.0)
    monkeypatch.setattr(real_execution, "HTTP_TIMEOUT_SEC", 2.0)
    deepcoin.reset_throttle()
    try:
        yield _Stack(fake, admission)
    finally:
        deepcoin.reset_throttle()
        admission.shutdown()
        fake.shutdown()


class _Fixture:
    def __init__(self, suffix: str):
        self.suffix = suffix
        self.user_id: int | None = None
        self.account_id: int | None = None
        self.connection_id: int | None = None
        self.trade_task_id: int | None = None
        self.conn = None

    def seed(self, conn) -> None:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (public_id, email, password_hash, role, status)
                VALUES (%s::uuid, %s, %s, 'USER', 'ACTIVE')
                RETURNING id
                """,
                (
                    str(uuid.uuid4()),
                    f"r20-real-{self.suffix}@test.local",
                    "$2a$10$r20realintegrationfixturehash0000000000000000000000",
                ),
            )
            self.user_id = int(cur.fetchone()["id"])
            cur.execute(
                """
                INSERT INTO accounts (
                    public_id, user_id, mode, asset_class, currency, cash,
                    category, venue, status
                ) VALUES (
                    %s::uuid, %s, 'LIVE', 'CRYPTO', 'USDT', 1000,
                    'CRYPTO', 'DEEPCOIN', 'ACTIVE'
                )
                RETURNING id
                """,
                (str(uuid.uuid4()), self.user_id),
            )
            self.account_id = int(cur.fetchone()["id"])
            cur.execute(
                """
                INSERT INTO instruments (
                    instrument_id, asset_class, venue, symbol, name,
                    base_currency, quote_currency, product_type, status,
                    created_at, updated_at
                ) VALUES (%s, 'CRYPTO', 'BINANCE', 'BTC-USDT', 'BTCUSDT perpetual', 'BTC', 'USDT',
                          'SWAP', 'ACTIVE', NOW(), NOW())
                ON CONFLICT (instrument_id) DO NOTHING
                """,
                (MARKET_INSTRUMENT,),
            )
            cur.execute(
                """
                INSERT INTO exchange_connections (
                    public_id, user_id, venue, network, label, permissions,
                    status, account_id
                ) VALUES (
                    %s::uuid, %s, 'DEEPCOIN', 'MAINNET', 'r20-test', 'TRADE',
                    'ACTIVE', %s
                )
                RETURNING id
                """,
                (str(uuid.uuid4()), self.user_id, self.account_id),
            )
            self.connection_id = int(cur.fetchone()["id"])
            cur.execute(
                """
                INSERT INTO exchange_secrets (
                    connection_id, api_key_enc, api_secret_enc, passphrase_enc
                ) VALUES (%s, %s, %s, %s)
                """,
                (
                    self.connection_id,
                    seal("r20-test-key"),
                    seal("r20-test-secret-key"),
                    seal("r20-test-passphrase"),
                ),
            )
            self.trade_task_id = self._insert_trade_task(cur)
        conn.commit()

    def _insert_trade_task(self, cur) -> int:
        assert self.user_id is not None and self.account_id is not None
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
                f"r20-strategy-{self.suffix}-{uuid.uuid4().hex[:8]}",
                MARKET_INSTRUMENT,
            ),
        )
        strategy_id = int(cur.fetchone()["id"])
        cur.execute(
            """
            INSERT INTO strategy_subscriptions (
                public_id, strategy_id, user_id, instrument_id, interval, status
            ) VALUES (%s::uuid, %s, %s, %s, '1h', 'ACTIVE')
            RETURNING id
            """,
            (str(uuid.uuid4()), strategy_id, self.user_id, MARKET_INSTRUMENT),
        )
        subscription_id = int(cur.fetchone()["id"])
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
        cur.execute(
            """
            INSERT INTO trade_tasks (
                public_id, user_id, name, account_id, strategy_id,
                subscription_id, allocation_id, instrument_id, bar_interval,
                amount, enabled, execution_channel, execution_connection_id
            ) VALUES (
                %s::uuid, %s, %s, %s, %s, %s, %s, %s, '1h', 1000, TRUE, 'REAL', %s
            )
            RETURNING id
            """,
            (
                str(uuid.uuid4()),
                self.user_id,
                f"r20-task-{self.suffix}-{uuid.uuid4().hex[:8]}",
                self.account_id,
                strategy_id,
                subscription_id,
                allocation_id,
                MARKET_INSTRUMENT,
                self.connection_id,
            ),
        )
        return int(cur.fetchone()["id"])

    def add_trade_task(self, conn) -> int:
        with conn.cursor() as cur:
            task_id = self._insert_trade_task(cur)
        conn.commit()
        return task_id

    def insert_order_intent(
        self,
        conn,
        *,
        order_type: str = "MARKET",
        direction: str = "LONG",
        position_effect: str = "OPEN",
        contracts: str = "3",
        contract_value: str = "0.001",
        planned_base_qty: str = "0.003",
        limit_price: str | None = None,
        state: str = "PENDING",
        order_status: str | None = None,
        venue_order_id: str | None = None,
        trade_task_id: int | None = None,
        client_order_id: str | None = None,
        fake_order_id: str | None = None,
    ) -> tuple[int, int, str]:
        assert self.account_id is not None and self.connection_id is not None
        task_id = trade_task_id or self.trade_task_id
        assert task_id is not None
        side = (
            "BUY"
            if (direction == "LONG" and position_effect == "OPEN")
            or (direction == "SHORT" and position_effect == "CLOSE")
            else "SELL"
        )
        if order_status is None:
            order_status = {
                "PENDING": "NEW",
                "FILLED": "FILLED",
                "CANCELED": "CANCELLED",
                "REJECTED": "REJECTED",
            }.get(state, "SUBMITTED")
        cl_id = client_order_id or _client_order_id()
        price = D(limit_price) if limit_price is not None else D("100000")
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO orders (
                    public_id, account_id, instrument_id, side, quantity, price,
                    status, mode, strategy_id, allocation_id, client_order_id,
                    connection_id, venue, venue_order_id, direction, position_effect,
                    leverage, order_type, limit_price, trade_task_id,
                    created_at, updated_at
                ) VALUES (
                    %s::uuid, %s, %s, %s, %s, %s,
                    %s, 'LIVE', NULL, (SELECT allocation_id FROM trade_tasks WHERE id = %s),
                    %s, %s, 'DEEPCOIN', %s, %s, %s,
                    5, %s, %s, %s,
                    NOW() - INTERVAL '5 seconds', NOW() - INTERVAL '5 seconds'
                )
                RETURNING id
                """,
                (
                    str(uuid.uuid4()),
                    self.account_id,
                    MARKET_INSTRUMENT,
                    side,
                    D(planned_base_qty),
                    price,
                    order_status,
                    task_id,
                    f"order-{self.suffix}-{uuid.uuid4().hex[:12]}",
                    self.connection_id,
                    venue_order_id,
                    direction,
                    position_effect,
                    order_type,
                    D(limit_price) if limit_price is not None else None,
                    task_id,
                ),
            )
            order_id = int(cur.fetchone()["id"])
            cur.execute(
                """
                INSERT INTO order_submit_intents (
                    order_id, client_order_id, account_id, trade_task_id,
                    allocation_id, connection_id, venue, inst_id,
                    market_instrument_id, direction, position_effect, order_type,
                    leverage, contracts, contract_value, planned_base_qty,
                    limit_price, spec_json, state, venue_order_id
                ) VALUES (
                    %s, %s, %s, %s,
                    (SELECT allocation_id FROM trade_tasks WHERE id = %s), %s, 'DEEPCOIN', %s,
                    %s, %s, %s, %s,
                    5, %s, %s, %s,
                    %s, %s::jsonb, %s, %s
                )
                RETURNING id
                """,
                (
                    order_id,
                    cl_id,
                    self.account_id,
                    task_id,
                    task_id,
                    self.connection_id,
                    DEEPCOIN_INST,
                    MARKET_INSTRUMENT,
                    direction,
                    position_effect,
                    order_type,
                    D(contracts),
                    D(contract_value),
                    D(planned_base_qty),
                    D(limit_price) if limit_price is not None else None,
                    json.dumps(SPEC),
                    state,
                    venue_order_id,
                ),
            )
            intent_id = int(cur.fetchone()["id"])
        conn.commit()
        return order_id, intent_id, cl_id

    def cleanup(self, conn) -> None:
        with conn.cursor() as cur:
            if self.account_id is not None:
                cur.execute(
                    "DELETE FROM order_submit_intents WHERE account_id = %s",
                    (self.account_id,),
                )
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
                if self.user_id is not None:
                    cur.execute("DELETE FROM strategies WHERE user_id = %s", (self.user_id,))
                if self.connection_id is not None:
                    cur.execute(
                        "DELETE FROM exchange_secrets WHERE connection_id = %s",
                        (self.connection_id,),
                    )
                    cur.execute(
                        "DELETE FROM exchange_connections WHERE id = %s",
                        (self.connection_id,),
                    )
                cur.execute("DELETE FROM accounts WHERE id = %s", (self.account_id,))
            if self.user_id is not None:
                cur.execute("DELETE FROM users WHERE id = %s", (self.user_id,))
            cur.execute("DELETE FROM candles WHERE instrument_id = %s", (MARKET_INSTRUMENT,))
        conn.commit()


@pytest.fixture()
def fx(stack):
    _skip_no_dsn()
    suffix = uuid.uuid4().hex[:10].upper()
    fixture = _Fixture(suffix)
    seed_conn = db.connect()
    engine._reset_margin_schema_cache()
    db._reset_position_trade_task_schema_cache()
    try:
        fixture.seed(seed_conn)
        fixture.conn = db.connect()
        yield fixture
    finally:
        try:
            if fixture.conn is not None:
                fixture.conn.close()
        finally:
            seed_conn.close()
            cleanup_conn = db.connect()
            try:
                fixture.cleanup(cleanup_conn)
            finally:
                cleanup_conn.close()
            engine._reset_margin_schema_cache()
            db._reset_position_trade_task_schema_cache()


def _fetch_intent(conn, intent_id: int) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM order_submit_intents WHERE id = %s",
            (intent_id,),
        )
        return dict(cur.fetchone())


def _fetch_order(conn, order_id: int) -> dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute("SELECT * FROM orders WHERE id = %s", (int(order_id),))
        return dict(cur.fetchone())


def _fills(conn, order_id: int) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT quantity, price, fee, direction, position_effect, leverage,
                   venue, venue_trade_id, fee_ccy, contracts, realized_pnl
            FROM fills WHERE order_id = %s ORDER BY id
            """,
            (int(order_id),),
        )
        return [dict(row) for row in cur.fetchall()]


def _positions(conn, account_id: int) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT instrument_id, allocation_id, trade_task_id, direction,
                   quantity, avg_price, leverage, margin
            FROM positions WHERE account_id = %s ORDER BY id
            """,
            (account_id,),
        )
        return [dict(row) for row in cur.fetchall()]


def _cash(conn, account_id: int) -> Decimal:
    with conn.cursor() as cur:
        cur.execute("SELECT cash FROM accounts WHERE id = %s", (account_id,))
        return D(str(cur.fetchone()["cash"]))


def _claim_and_process(conn, order_id: int) -> dict[str, Any]:
    claimed = db.claim_one(conn, "r20-test-runner")
    assert claimed is not None, "order was not claimable as NEW"
    assert int(claimed["id"]) == int(order_id)
    engine.process_order(conn, claimed)
    return claimed


def _count_requests(fake, method: str, path: str) -> int:
    return sum(
        1
        for item in fake.requests_seen
        if item["method"] == method and item["path"] == path
    )


# ---------------------------------------------------------------------------
# 1. 受理未成 -> 查询 -> 部分成交 -> 最终成交
# ---------------------------------------------------------------------------


def test_market_open_accepted_then_partial_then_filled(fx: _Fixture, stack: _Stack):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    _claim_and_process(conn, order_id)

    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "OPEN"
    assert intent["send_attempts"] == 1
    assert intent["venue_order_id"] is not None
    order = _fetch_order(conn, order_id)
    assert order["status"] == "SUBMITTED"
    assert order["venue_order_id"] == intent["venue_order_id"]
    assert order["venue"] == "DEEPCOIN"
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 1
    assert len(stack.fake.orders) == 1
    sent = next(iter(stack.fake.orders.values()))
    assert sent["clOrdId"] == cl_id
    assert sent["sz"] == "3"
    assert sent["tdMode"] == "cross"
    assert sent["mrgPosition"] == "merge"

    # 已受理未成交：对账保持 OPEN，无成交入账
    real_execution.reconcile_real_intents(conn)
    assert _fetch_intent(conn, intent_id)["state"] == "OPEN"
    assert _fills(conn, order_id) == []
    assert _positions(conn, fx.account_id) == []
    assert _cash(conn, fx.account_id) == D("1000")

    # 部分成交 1 张 @100000，费 0.03
    stack.fake.fill_order(cl_id, 1, "100000", "0.03")
    real_execution.reconcile_real_intents(conn)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "PARTIAL"
    assert D(str(intent["filled_contracts"])) == D("1")
    assert D(str(intent["avg_fill_px"])) == D("100000")
    assert D(str(intent["fee_total"])) == D("0.03")
    assert intent["fee_ccy"] == "USDT"
    fills = _fills(conn, order_id)
    assert len(fills) == 1
    assert fills[0]["quantity"] == D("0.001")
    assert fills[0]["price"] == D("100000")
    assert fills[0]["fee"] == D("0.03")
    assert fills[0]["fee_ccy"] == "USDT"
    assert fills[0]["contracts"] == D("1")
    assert fills[0]["venue"] == "DEEPCOIN"
    assert fills[0]["venue_trade_id"] == "1"
    assert fills[0]["direction"] == "LONG"
    assert fills[0]["position_effect"] == "OPEN"
    assert fills[0]["leverage"] == 5
    assert fills[0]["realized_pnl"] == D("0")
    positions = _positions(conn, fx.account_id)
    assert len(positions) == 1
    assert positions[0]["instrument_id"] == MARKET_INSTRUMENT
    assert positions[0]["direction"] == "LONG"
    assert positions[0]["quantity"] == D("0.001")
    assert positions[0]["avg_price"] == D("100000")
    assert positions[0]["leverage"] == 5
    assert positions[0]["margin"] == D("20")
    assert positions[0]["trade_task_id"] == fx.trade_task_id
    assert _cash(conn, fx.account_id) == D("1000") - D("20") - D("0.03")
    order = _fetch_order(conn, order_id)
    assert order["status"] == "SUBMITTED"
    assert order["margin"] == D("20")

    # 最终成交剩余 2 张 @110000，费 0.066
    stack.fake.fill_order(cl_id, 2, "110000", "0.066")
    real_execution.reconcile_real_intents(conn)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "FILLED"
    assert D(str(intent["filled_contracts"])) == D("3")
    assert D(str(intent["avg_fill_px"])) == D("106666.666666666666666666")
    assert D(str(intent["fee_total"])) == D("0.096")
    assert D(str(intent["realized_pnl"])) == D("0")
    fills = _fills(conn, order_id)
    assert len(fills) == 2
    assert [row["venue_trade_id"] for row in fills] == ["1", "2"]
    assert [row["contracts"] for row in fills] == [D("1"), D("2")]
    positions = _positions(conn, fx.account_id)
    assert len(positions) == 1
    assert positions[0]["quantity"] == D("0.003")
    assert positions[0]["avg_price"] == D("106666.666666666666666666")
    assert positions[0]["margin"] == D("64")
    assert _cash(conn, fx.account_id) == D("935.904")
    order = _fetch_order(conn, order_id)
    assert order["status"] == "FILLED"
    assert order["reject_reason"] is None
    assert order["margin"] == D("64")
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 1


def test_open_then_partial_close_and_full_close_accounting(fx: _Fixture, stack: _Stack):
    """规格 §5.4 数值例子走真实数据库：开多 3 张 -> 平 1 张 -> 平 2 张。"""
    conn = fx.conn
    open_order, open_intent, cl_open = fx.insert_order_intent(conn)
    _claim_and_process(conn, open_order)
    stack.fake.fill_order(cl_open, 3, "100000", "0.09")
    real_execution.reconcile_real_intents(conn)
    assert _fetch_intent(conn, open_intent)["state"] == "FILLED"
    assert _positions(conn, fx.account_id)[0]["quantity"] == D("0.003")
    assert _positions(conn, fx.account_id)[0]["margin"] == D("60")
    assert _cash(conn, fx.account_id) == D("939.91")

    # 部分平多 1 张 @110000，费 0.033
    close1_order, close1_intent, cl1 = fx.insert_order_intent(
        conn,
        direction="LONG",
        position_effect="CLOSE",
        contracts="1",
        planned_base_qty="0.001",
    )
    _claim_and_process(conn, close1_order)
    stack.fake.fill_order(cl1, 1, "110000", "0.033")
    real_execution.reconcile_real_intents(conn)
    intent1 = _fetch_intent(conn, close1_intent)
    assert intent1["state"] == "FILLED"
    assert D(str(intent1["realized_pnl"])) == D("10")
    positions = _positions(conn, fx.account_id)
    assert len(positions) == 1
    assert positions[0]["quantity"] == D("0.002")
    assert positions[0]["margin"] == D("40")
    assert _cash(conn, fx.account_id) == D("939.91") + D("20") + D("10") - D("0.033")
    close_fills = _fills(conn, close1_order)
    assert len(close_fills) == 1
    assert close_fills[0]["position_effect"] == "CLOSE"
    assert close_fills[0]["realized_pnl"] == D("10")
    # 平仓单不改写 orders.margin
    assert _fetch_order(conn, close1_order)["margin"] is None

    # 平多剩余 2 张 @110000，费 0.066
    close2_order, close2_intent, cl2 = fx.insert_order_intent(
        conn,
        direction="LONG",
        position_effect="CLOSE",
        contracts="2",
        planned_base_qty="0.002",
    )
    _claim_and_process(conn, close2_order)
    stack.fake.fill_order(cl2, 2, "110000", "0.066")
    real_execution.reconcile_real_intents(conn)
    intent2 = _fetch_intent(conn, close2_intent)
    assert intent2["state"] == "FILLED"
    assert D(str(intent2["realized_pnl"])) == D("20")
    assert _positions(conn, fx.account_id) == []
    assert _cash(conn, fx.account_id) == D("1029.811")  # 1000 + 30 - 0.189
    assert len(_fills(conn, close2_order)) == 1


def test_limit_order_submits_rounded_px_and_rests_open(fx: _Fixture, stack: _Stack):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn, order_type="LIMIT", limit_price="100000.15"
    )
    _claim_and_process(conn, order_id)
    sent = next(iter(stack.fake.orders.values()))
    assert sent["ordType"] == "limit"
    # 开多买入向下取整，不改善价格
    assert sent["px"] == "100000.1"
    assert _fetch_intent(conn, intent_id)["state"] == "OPEN"
    assert _fetch_order(conn, order_id)["status"] == "SUBMITTED"


# ---------------------------------------------------------------------------
# 2. 明确拒绝
# ---------------------------------------------------------------------------


def test_explicit_reject_marks_order_and_intent(fx: _Fixture, stack: _Stack):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    stack.fake.set_order_behavior("reject", cl_id)
    _claim_and_process(conn, order_id)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "VENUE_REJECTED:51008"
    assert intent["last_detail"] == "Insufficient balance"
    assert intent["venue_order_id"] is None
    order = _fetch_order(conn, order_id)
    assert order["status"] == "REJECTED"
    assert order["reject_reason"] == "VENUE_REJECTED:51008:Insufficient balance"
    assert _fills(conn, order_id) == []
    assert _positions(conn, fx.account_id) == []
    assert stack.fake.orders == {}
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 1


# ---------------------------------------------------------------------------
# 3. 超时 / 断连保持 UNKNOWN 且不重发；新连接恢复
# ---------------------------------------------------------------------------


def test_timeout_keeps_unknown_never_resends_and_recovers_on_new_connection(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    stack.fake.set_order_behavior("timeout", cl_id)
    stack.fake.timeout_hold_sec = 0.3
    monkeypatch.setattr(real_execution, "HTTP_TIMEOUT_SEC", 0.1)
    _claim_and_process(conn, order_id)

    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "UNKNOWN"
    assert intent["venue_order_id"] is None
    assert intent["send_attempts"] == 1
    order = _fetch_order(conn, order_id)
    assert order["status"] == "SUBMITTED"
    assert len(stack.fake.orders) == 1
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 1
    # SUBMITTED 不会被 claim_one 再次认领 -> 不会重发第二张单
    assert db.claim_one(conn, "r20-test-runner-2") is None

    # 新进程/新连接恢复：只读查询找到 clOrdId 并绑定 ordId，不重复下单
    monkeypatch.setattr(real_execution, "HTTP_TIMEOUT_SEC", 2.0)
    with db.connect() as conn2:
        assert real_execution.reconcile_real_intents(conn2) >= 1
        recovered = _fetch_intent(conn2, intent_id)
        assert recovered["state"] == "OPEN"
        assert recovered["venue_order_id"] is not None
        assert _fetch_order(conn2, order_id)["venue_order_id"] == recovered["venue_order_id"]
        assert len(stack.fake.orders) == 1
        assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 1

        # 恢复后继续完成成交
        stack.fake.fill_order(cl_id, 3, "100000", "0.09")
        real_execution.reconcile_real_intents(conn2)
        final = _fetch_intent(conn2, intent_id)
        assert final["state"] == "FILLED"
        assert len(_fills(conn2, order_id)) == 1
        assert _positions(conn2, fx.account_id)[0]["quantity"] == D("0.003")


def test_disconnect_unknown_stays_unknown_without_resend(
    fx: _Fixture, stack: _Stack
):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    stack.fake.set_order_behavior("disconnect", cl_id)
    _claim_and_process(conn, order_id)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "UNKNOWN"
    assert intent["send_attempts"] == 1
    assert stack.fake.orders == {}
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 1

    # 三个查询接口各查一次都找不到：保持 UNKNOWN，不伪造终态，不重发
    for _ in range(3):
        real_execution.reconcile_real_intents(conn)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "UNKNOWN"
    assert intent["venue_order_id"] is None
    assert intent["raw_last_response"]["unknown_search_attempted"] == [
        "list_pending",
        "list_fills",
        "list_history",
    ]
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 1
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/v2/orders-pending") == 1
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/fills") == 1
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/orders-history") == 1
    assert _fetch_order(conn, order_id)["status"] == "SUBMITTED"


# ---------------------------------------------------------------------------
# 4. 重复成交推送不重复入账
# ---------------------------------------------------------------------------


def test_duplicate_fill_push_does_not_double_book(fx: _Fixture, stack: _Stack):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    _claim_and_process(conn, order_id)
    stack.fake.fill_order(cl_id, 3, "100000", "0.09")
    real_execution.reconcile_real_intents(conn)
    assert _fetch_intent(conn, intent_id)["state"] == "FILLED"
    assert len(_fills(conn, order_id)) == 1
    cash_after = _cash(conn, fx.account_id)
    positions_after = _positions(conn, fx.account_id)
    assert cash_after == D("939.91")
    assert positions_after[0]["quantity"] == D("0.003")
    assert positions_after[0]["margin"] == D("60")

    # 重复轮询：list_fills 再返回同一 tradeId -> 不重复入账
    real_execution.reconcile_real_intents(conn)
    real_execution.reconcile_real_intents(conn)
    assert len(_fills(conn, order_id)) == 1
    assert _cash(conn, fx.account_id) == cash_after
    assert _positions(conn, fx.account_id) == positions_after
    intent = _fetch_intent(conn, intent_id)
    assert D(str(intent["filled_contracts"])) == D("3")
    assert D(str(intent["fee_total"])) == D("0.09")

    # 直接重复推送同一成交回执：DB 层唯一索引/去重返回 DUPLICATE
    raw_fill = dict(stack.fake.fills[0])
    assert db.apply_perp_fill(conn, intent_id, raw_fill) == "DUPLICATE"
    assert len(_fills(conn, order_id)) == 1
    assert _cash(conn, fx.account_id) == cash_after


# ---------------------------------------------------------------------------
# 5. 挂单 / 部分成交撤单
# ---------------------------------------------------------------------------


def test_cancel_open_order_sends_once_and_marks_canceled(
    fx: _Fixture, stack: _Stack
):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    _claim_and_process(conn, order_id)
    intent = _fetch_intent(conn, intent_id)
    ord_id = intent["venue_order_id"]
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = 'CANCEL_PENDING', cancel_requested_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (intent_id,),
        )
    conn.commit()

    real_execution.reconcile_real_intents(conn)
    assert _fetch_intent(conn, intent_id)["state"] == "CANCEL_SENDING"
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/cancel-order") == 1
    assert stack.fake.orders[ord_id]["state"] == "canceled"

    real_execution.reconcile_real_intents(conn)
    assert _fetch_intent(conn, intent_id)["state"] == "CANCELED"
    assert _fetch_order(conn, order_id)["status"] == "CANCELLED"
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/cancel-order") == 1
    assert _fills(conn, order_id) == []
    assert _positions(conn, fx.account_id) == []


def test_partial_fill_then_cancel_preserves_filled_part(
    fx: _Fixture, stack: _Stack
):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    _claim_and_process(conn, order_id)
    stack.fake.fill_order(cl_id, 1, "100000", "0.03")
    real_execution.reconcile_real_intents(conn)
    assert _fetch_intent(conn, intent_id)["state"] == "PARTIAL"
    assert len(_fills(conn, order_id)) == 1

    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = 'CANCEL_PENDING', cancel_requested_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (intent_id,),
        )
    conn.commit()
    real_execution.reconcile_real_intents(conn)
    assert _fetch_intent(conn, intent_id)["state"] == "CANCEL_SENDING"
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/cancel-order") == 1

    real_execution.reconcile_real_intents(conn)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "CANCELED"
    assert D(str(intent["filled_contracts"])) == D("1")
    assert _fetch_order(conn, order_id)["status"] == "CANCELLED"
    fills = _fills(conn, order_id)
    assert len(fills) == 1
    assert fills[0]["contracts"] == D("1")
    positions = _positions(conn, fx.account_id)
    assert len(positions) == 1
    assert positions[0]["quantity"] == D("0.001")
    assert positions[0]["margin"] == D("20")
    assert _cash(conn, fx.account_id) == D("979.97")
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/cancel-order") == 1


def test_cancel_timeout_keeps_cancel_sending_without_resend(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    _claim_and_process(conn, order_id)
    ord_id = _fetch_intent(conn, intent_id)["venue_order_id"]
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE order_submit_intents SET state = 'CANCEL_PENDING' WHERE id = %s",
            (intent_id,),
        )
    conn.commit()
    stack.fake.set_cancel_behavior("timeout", ord_id)
    stack.fake.timeout_hold_sec = 0.3
    monkeypatch.setattr(real_execution, "HTTP_TIMEOUT_SEC", 0.1)
    real_execution.reconcile_real_intents(conn)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "CANCEL_SENDING"
    assert intent["last_reason"] == "CANCEL_SEND_UNKNOWN"
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/cancel-order") == 1
    assert stack.fake.orders[ord_id]["state"] == "live"

    # 第二轮只查询，不再重发撤单
    monkeypatch.setattr(real_execution, "HTTP_TIMEOUT_SEC", 2.0)
    real_execution.reconcile_real_intents(conn)
    assert _fetch_intent(conn, intent_id)["state"] == "CANCEL_SENDING"
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/cancel-order") == 1

    # 交易所侧最终取消（模拟用户/外部操作）后查询确认
    stack.fake.cancel_order(ord_id)
    real_execution.reconcile_real_intents(conn)
    assert _fetch_intent(conn, intent_id)["state"] == "CANCELED"
    assert _fetch_order(conn, order_id)["status"] == "CANCELLED"
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/cancel-order") == 1


# ---------------------------------------------------------------------------
# 6. 准入拒绝 / D3 冲突 / 开关关闭 / 停用：零外写
# ---------------------------------------------------------------------------


def test_d3_conflict_zero_exchange_requests(fx: _Fixture, stack: _Stack):
    conn = fx.conn
    task2 = fx.add_trade_task(conn)
    # 同账户同合约上另一交易的非终态意图
    fx.insert_order_intent(
        conn,
        trade_task_id=task2,
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id="other-1",
    )
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    _claim_and_process(conn, order_id)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "D3_TRADE_OCCUPIED"
    order = _fetch_order(conn, order_id)
    assert order["status"] == "REJECTED"
    assert order["reject_reason"] == "D3_TRADE_OCCUPIED"
    assert stack.fake.requests_seen == []
    assert stack.fake.orders == {}


def test_switch_off_zero_exchange_requests(fx: _Fixture, stack: _Stack, monkeypatch):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "false")
    _claim_and_process(conn, order_id)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "DEEPCOIN_SUBMIT_DISABLED"
    assert _fetch_order(conn, order_id)["reject_reason"] == "DEEPCOIN_SUBMIT_DISABLED"
    assert stack.fake.requests_seen == []
    assert stack.fake.orders == {}
    # Java 准入虽允许，Python 本地守卫仍必须挡住
    assert len(stack.admission.requests_seen) == 1


def test_disabled_task_does_not_send_new_order(fx: _Fixture, stack: _Stack):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE trade_tasks SET enabled = FALSE WHERE id = %s",
            (fx.trade_task_id,),
        )
    conn.commit()
    _claim_and_process(conn, order_id)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "TASK_DISABLED"
    assert _fetch_order(conn, order_id)["reject_reason"] == "TASK_DISABLED"
    assert stack.fake.requests_seen == []


def test_admission_denied_zero_exchange_requests(fx: _Fixture, stack: _Stack):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    stack.admission.deny(
        order_id,
        code="RISK_KILL_SWITCH",
        message_zh="风控总开关已触发",
    )
    _claim_and_process(conn, order_id)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "RISK_KILL_SWITCH"
    order = _fetch_order(conn, order_id)
    assert order["status"] == "REJECTED"
    assert order["reject_reason"] == "ADMISSION_DENIED:RISK_KILL_SWITCH"
    assert stack.fake.requests_seen == []


# ---------------------------------------------------------------------------
# 7. 账务 BOOKING_HELD（真实 SQL 唯一索引与回执保留）
# ---------------------------------------------------------------------------


def test_close_fill_without_local_position_marks_booking_held(
    fx: _Fixture, stack: _Stack
):
    """CLOSE 意图但本地无持仓：对账收到成交后置 BOOKING_HELD，零账务写入。"""
    conn = fx.conn
    cl_id = _client_order_id()
    creds = deepcoin.DeepcoinCredentials(
        "r20-test-key", "r20-test-secret-key", "r20-test-passphrase"
    )
    payload = deepcoin.build_order_payload(
        market_instrument_id=MARKET_INSTRUMENT,
        direction="LONG",
        position_effect="CLOSE",
        order_type="MARKET",
        contracts=3,
        cl_ord_id=cl_id,
    )
    with httpx.Client(timeout=2.0) as http:
        client = deepcoin.DeepcoinClient(
            http, base_url=stack.fake.base_url, creds=creds
        )
        placed = client.place_order(payload)
    assert isinstance(placed, deepcoin.Accepted)

    order_id, intent_id, _ = fx.insert_order_intent(
        conn,
        direction="LONG",
        position_effect="CLOSE",
        contracts="3",
        planned_base_qty="0.003",
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id=placed.venue_order_id,
        client_order_id=cl_id,
    )
    assert _positions(conn, fx.account_id) == []
    assert _fills(conn, order_id) == []
    assert _cash(conn, fx.account_id) == D("1000")

    stack.fake.fill_order(cl_id, 3, "110000", "0.099")
    real_execution.reconcile_real_intents(conn)

    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "BOOKING_HELD"
    assert intent["last_reason"] == "POSITION_MISSING"
    assert intent["raw_last_response"] is not None
    assert intent["raw_last_response"]["fillSz"] == "3"
    assert _fills(conn, order_id) == []
    assert _cash(conn, fx.account_id) == D("1000")
    assert _positions(conn, fx.account_id) == []


def test_apply_perp_fill_books_held_for_non_usdt_and_overfill(fx: _Fixture):
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn, state="OPEN", order_status="SUBMITTED", venue_order_id="ord-held"
    )
    raw_bad_fee = {
        "tradeId": "t-bad-fee",
        "ordId": "ord-held",
        "clOrdId": cl_id,
        "fillPx": "100000",
        "fillSz": "1",
        "feeCcy": "BTC",
        "fee": "0.000001",
        "side": "buy",
        "posSide": "long",
    }
    assert db.apply_perp_fill(conn, intent_id, raw_bad_fee) == "HELD"
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "BOOKING_HELD"
    assert intent["last_reason"] == "FEE_CCY_UNSUPPORTED"
    assert "feeCcy" in intent["last_detail"]
    assert intent["raw_last_response"] is not None
    assert intent["raw_last_response"]["feeCcy"] == "BTC"
    assert _fills(conn, order_id) == []
    assert _positions(conn, fx.account_id) == []

    order2_id, intent2_id, cl2 = fx.insert_order_intent(
        conn, state="OPEN", order_status="SUBMITTED", venue_order_id="ord-over"
    )
    raw_overfill = {
        "tradeId": "t-over",
        "ordId": "ord-over",
        "clOrdId": cl2,
        "fillPx": "100000",
        "fillSz": "5",
        "feeCcy": "USDT",
        "fee": "0.09",
        "side": "buy",
        "posSide": "long",
    }
    assert db.apply_perp_fill(conn, intent2_id, raw_overfill) == "HELD"
    intent2 = _fetch_intent(conn, intent2_id)
    assert intent2["state"] == "BOOKING_HELD"
    assert intent2["last_reason"] == "OVERFILL"
    assert intent2["raw_last_response"]["fillSz"] == "5"
    assert _fills(conn, order2_id) == []


# ---------------------------------------------------------------------------
# 8. 旧路径隔离（真实数据库）
# ---------------------------------------------------------------------------


def test_list_submitted_live_orders_excludes_deepcoin_in_db(fx: _Fixture):
    conn = fx.conn
    deep_order_id, _intent_id, _cl = fx.insert_order_intent(
        conn, state="OPEN", order_status="SUBMITTED", venue_order_id="deep-1"
    )
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO orders (
                public_id, account_id, instrument_id, side, quantity, price,
                status, mode, client_order_id, connection_id, venue, venue_order_id,
                direction, order_type, created_at, updated_at
            ) VALUES (
                %s::uuid, %s, %s, 'BUY', 0.003, 100000,
                'SUBMITTED', 'LIVE', %s, %s, 'BINANCE', 'bin-1',
                'LONG', 'MARKET', NOW(), NOW()
            )
            RETURNING id
            """,
            (
                str(uuid.uuid4()),
                fx.account_id,
                MARKET_INSTRUMENT,
                f"bin-{fx.suffix}-{uuid.uuid4().hex[:8]}",
                fx.connection_id,
            ),
        )
        binance_order_id = int(cur.fetchone()["id"])
    conn.commit()
    rows = db.list_submitted_live_orders(conn, limit=200)
    ids = {int(row["id"]) for row in rows}
    assert deep_order_id not in ids
    assert binance_order_id in ids


def test_liquidation_scan_excludes_real_trade_task_position(fx: _Fixture):
    conn = fx.conn
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE accounts SET mode = 'PAPER' WHERE id = %s",
            (fx.account_id,),
        )
        liq = liquidation_price(D("100"), "LONG", 2)
        cur.execute(
            """
            INSERT INTO positions (
                account_id, instrument_id, allocation_id, quantity, avg_price,
                strategy_id, direction, leverage, margin, liquidation_price,
                trade_task_id
            ) VALUES (
                %s, %s, (SELECT allocation_id FROM trade_tasks WHERE id = %s),
                1, 100, NULL, 'LONG', 2, 50, %s, %s
            )
            """,
            (fx.account_id, MARKET_INSTRUMENT, fx.trade_task_id, liq, fx.trade_task_id),
        )
        cur.execute(
            """
            INSERT INTO positions (
                account_id, instrument_id, allocation_id, quantity, avg_price,
                strategy_id, direction, leverage, margin, liquidation_price,
                trade_task_id
            ) VALUES (
                %s, %s, NULL, 1, 100, NULL, 'LONG', 2, 50, %s, NULL
            )
            """,
            (fx.account_id, MARKET_INSTRUMENT, liq),
        )
        cur.execute(
            """
            INSERT INTO candles (
                instrument_id, venue, interval, open_time,
                open, high, low, close, volume, source, as_of
            ) VALUES (%s, 'BINANCE', '5m', %s, 80, 101, 40, 60, 0, 'TEST', %s)
            """,
            (
                MARKET_INSTRUMENT,
                datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc),
                datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc),
            ),
        )
    conn.commit()
    db._reset_position_trade_task_schema_cache()
    assert liquidation.run_liquidation_scan(conn) == 1
    positions = _positions(conn, fx.account_id)
    # REAL 持仓保留；只有 NULL 归属的对照持仓被强平
    assert len(positions) == 1
    assert positions[0]["trade_task_id"] == fx.trade_task_id
    assert positions[0]["quantity"] == D("1")
    with conn.cursor() as cur:
        cur.execute(
            "SELECT order_source, trade_task_id FROM orders WHERE account_id = %s",
            (fx.account_id,),
        )
        orders = [dict(row) for row in cur.fetchall()]
    assert len(orders) == 1
    assert orders[0]["order_source"] == "LIQUIDATION"
    assert orders[0]["trade_task_id"] is None
