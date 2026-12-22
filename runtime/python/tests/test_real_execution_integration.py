"""真实执行离线闭环集成测试（真实 PostgreSQL + 回环假 Deepcoin/准入服务）。

Skipped unless ``PG_DSN`` points at a database migrated with V1..V70.

``PG_DSN=postgresql://… pytest tests/test_real_execution_integration.py -m integration -v``

所有交易/账户/连接/订单数据使用隔离 fixture 并在 finally 清理；HTTP 全部走
127.0.0.1 回环假服务，绝不访问真实交易所或 Java 后端。
"""

from __future__ import annotations

import base64
import json
import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import httpx
import psycopg
import pytest
from psycopg import sql
from psycopg.rows import dict_row

from support import load_fake_deepcoin
from support.fakes import FakeAdmissionServer, DEFAULT_TOKEN
from tradepulse_runtime.execution_engine import (
    admission_api,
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
    admission = FakeAdmissionServer(
        token=ADMISSION_TOKEN, consume_handler=_consume_via_pg
    ).start()
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_BASE_URL", fake.base_url)
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", admission.base_url)
    monkeypatch.setenv("TRADEPULSE_INTERNAL_TOKEN", ADMISSION_TOKEN)
    # 必须大于假 consume 的 3s lock_timeout，锁冲突才会以 BUSY 而不是 HTTP 超时暴露。
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", "5")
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
        self.stack: _Stack | None = None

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
                    status, account_id, last_verified_at
                ) VALUES (
                    %s::uuid, %s, 'DEEPCOIN', 'MAINNET', 'r20-test', 'TRADE',
                    'ACTIVE', %s, NOW()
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
            # 发单前门禁复核需要最新行情（1h、与假交易所默认价一致）。
            cur.execute(
                """
                INSERT INTO candles (
                    instrument_id, venue, interval, open_time,
                    open, high, low, close, volume, source, as_of
                ) VALUES (
                    %s, 'BINANCE', '1h', NOW() - INTERVAL '60 seconds',
                    100000, 100000, 100000, 100000, 0, 'TEST', NOW()
                )
                ON CONFLICT (instrument_id, venue, interval, open_time) DO NOTHING
                """,
                (MARKET_INSTRUMENT,),
            )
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
        # 签发与 Java RealExecutionPermitService 同形的短期授权与 gate 快照。
        issued_at = datetime.now(timezone.utc)
        expires_at = issued_at + timedelta(seconds=30)
        token = uuid.uuid4().hex.upper()
        est_margin = D(contracts) * D(contract_value) * D("100000") / D("5")
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE order_submit_intents
                SET admission_token = %s,
                    admission_issued_at = %s,
                    admission_expires_at = %s,
                    est_margin = %s,
                    ref_price = 100000
                WHERE id = %s
                """,
                (token, issued_at, expires_at, est_margin, intent_id),
            )
        exchange_snapshot = {
            "equity": "100000",
            "available": "100000",
            "positions": [],
            "pendingOrders": [],
        }
        if self.stack is not None:
            fake = self.stack.fake
            with fake._lock:
                balances = [dict(row) for row in fake.balances]
                positions = [dict(row) for row in fake.positions]
                pending = [
                    fake._public_order(order)
                    for order in fake.orders.values()
                    if order["state"] in ("live", "partially_filled")
                ]
            usdt = next(
                (
                    row
                    for row in balances
                    if str(row.get("ccy") or "").upper() == "USDT"
                ),
                None,
            )
            if usdt is not None:
                exchange_snapshot = {
                    "equity": usdt.get("equity", "0"),
                    "available": usdt.get("availBal", "0"),
                    "positions": positions,
                    "pendingOrders": pending,
                }
        # Python 仅使用 gate.exchange 做交易所快照容差比对；其余门禁由 Java
        # consume 在数据库内按 gate v2 快照完成。
        gate = {"version": 2, "exchange": exchange_snapshot}
        if self.stack is not None:
            self.stack.admission.set_response(
                order_id,
                {
                    "allowed": True,
                    "checks": [{"code": "REAL_SUBMIT_ARMED", "passed": True}],
                    "snapshot": {
                        "instId": DEEPCOIN_INST,
                        "ctVal": contract_value,
                        "contracts": contracts,
                        "leverage": 5,
                    },
                    "authorization": {
                        "token": token,
                        "expiresAt": expires_at.isoformat().replace("+00:00", "Z"),
                        "gate": gate,
                    },
                },
            )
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
    fixture.stack = stack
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
    try:
        engine.process_order(conn, claimed)
    finally:
        db.release_order_claim(conn, int(claimed["id"]))
    return claimed


def _count_requests(fake, method: str, path: str) -> int:
    return sum(
        1
        for item in fake.requests_seen
        if item["method"] == method and item["path"] == path
    )


def _pg_connect():
    assert PG_DSN
    return psycopg.connect(PG_DSN, row_factory=dict_row)


def _consume_via_pg(order_id: int, token: str) -> dict[str, Any]:
    """集成假准入 consume：与真实 Java 一致先取规范桶 advisory gate，再锁行/CAS。"""
    conn = _pg_connect()
    try:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, account_id, market_instrument_id,
                           allocation_id, trade_task_id
                    FROM order_submit_intents
                    WHERE order_id = %s
                    """,
                    (int(order_id),),
                )
                row = cur.fetchone()
                if row is None:
                    conn.rollback()
                    return {
                        "allowed": False,
                        "code": "ADMISSION_PERMIT_INVALID",
                        "messageZh": "submit intent missing",
                    }
                intent_id = int(row["id"])
                # 与 Java consume 一致：先按规范桶键取得事务级 advisory gate，
                # 再锁 accounts/positions 行并 CAS 意图；冲突全部按 BUSY 失败关闭。
                cur.execute("SET LOCAL lock_timeout = '3s'")
                keys = db.resolve_intent_bucket_keys(conn, dict(row))
                db.lock_execution_buckets(conn, keys)
                cur.execute(
                    "SELECT id FROM accounts WHERE id = %s FOR SHARE",
                    (int(row["account_id"]),),
                )
                cur.execute(
                    """
                    SELECT id FROM positions
                    WHERE account_id = %s
                      AND instrument_id = %s
                      AND quantity > 0
                    FOR SHARE
                    """,
                    (int(row["account_id"]), str(row["market_instrument_id"])),
                )
                cur.execute(
                    """
                    UPDATE order_submit_intents
                    SET state = 'SENDING',
                        send_attempts = send_attempts + 1,
                        last_submitted_at = NOW(),
                        admission_consumed_at = NOW(),
                        updated_at = NOW()
                    WHERE id = %s
                      AND state = 'PENDING'
                      AND admission_token = %s
                      AND admission_consumed_at IS NULL
                      AND admission_revoked_at IS NULL
                    """,
                    (intent_id, str(token)),
                )
                if cur.rowcount == 1:
                    conn.commit()
                    return {"allowed": True}
                cur.execute(
                    """
                    SELECT state, admission_token, admission_consumed_at,
                           admission_revoked_at
                    FROM order_submit_intents
                    WHERE id = %s
                    """,
                    (intent_id,),
                )
                info = dict(cur.fetchone() or {})
            conn.commit()
            if info.get("admission_revoked_at") is not None:
                code = "ADMISSION_PERMIT_REVOKED"
            elif info.get("admission_consumed_at") is not None:
                code = "ADMISSION_PERMIT_CONSUMED"
            else:
                code = "ADMISSION_PERMIT_INVALID"
            return {"allowed": False, "code": code, "messageZh": "consume CAS rowcount=0"}
        except (
            db.BucketGateError,
            psycopg.errors.LockNotAvailable,
            psycopg.errors.DeadlockDetected,
        ):
            conn.rollback()
            return {
                "allowed": False,
                "code": "ADMISSION_CONSUME_BUSY",
                "messageZh": "consume lock wait timeout or deadlock; retry",
            }
    finally:
        if not conn.closed:
            conn.close()


def _backend_pid(conn) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT pg_backend_pid() AS pid")
        return int(cur.fetchone()["pid"])


def _wait_for_pg_lock_wait(
    observer_conn,
    *,
    pid: int | None = None,
    query_like: str | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """轮询 pg_stat_activity 直到目标后端处于 Lock 等待（不依赖长 sleep）。"""
    clauses = ["wait_event_type = 'Lock'"]
    params: list[Any] = []
    if pid is not None:
        clauses.append("pid = %s")
        params.append(int(pid))
    if query_like is not None:
        clauses.append("query ILIKE %s")
        params.append(query_like)
    query = (
        "SELECT pid, state, wait_event_type, wait_event, query "
        "FROM pg_stat_activity WHERE " + " AND ".join(clauses)
    )
    deadline = time.monotonic() + timeout
    last: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        with observer_conn.cursor() as cur:
            cur.execute(query, params)
            row = cur.fetchone()
        observer_conn.commit()
        last = dict(row) if row is not None else None
        if last is not None and last.get("wait_event_type") == "Lock":
            return last
        time.sleep(0.02)
    raise AssertionError(
        f"no backend entered Lock wait within {timeout}s "
        f"(pid={pid}, query_like={query_like!r}, last={last})"
    )


def _runtime_role_statements(script: str, password: str) -> list[str]:
    """把 psql 角色脚本转换为可逐语句执行的 SQL（psql 元命令按语义跳过）。"""
    escaped = password.replace("'", "''")
    text = script.replace(":'executor_password'", f"'{escaped}'")
    text = text.replace("\\gexec", ";")
    kept: list[str] = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("\\") or stripped.startswith("--"):
            continue
        kept.append(line)
    text = "\n".join(kept)
    statements: list[str] = []
    buf: list[str] = []
    in_quote = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "'":
            if in_quote and i + 1 < len(text) and text[i + 1] == "'":
                buf.append("''")
                i += 2
                continue
            in_quote = not in_quote
            buf.append(ch)
        elif ch == ";" and not in_quote:
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def _install_runtime_executor_role(password: str) -> None:
    script_path = (
        Path(__file__).resolve().parents[3]
        / "tradepulse-bootstrap"
        / "scripts"
        / "create_runtime_executor_role.sql"
    )
    statements = _runtime_role_statements(
        script_path.read_text(encoding="utf-8"), password
    )
    conn = psycopg.connect(PG_DSN, autocommit=True)
    try:
        with conn.cursor() as cur:
            for stmt in statements:
                try:
                    cur.execute(stmt)
                    if cur.description is not None:
                        rows = cur.fetchall()
                        for row in rows:
                            dynamic = row[0] if row else None
                            if isinstance(dynamic, str) and dynamic.strip():
                                try:
                                    cur.execute(dynamic)
                                except psycopg.Error:
                                    pass
                except psycopg.Error:
                    # 脚本写死 GRANT CONNECT ON DATABASE tradepulse；隔离库下逐语句容错。
                    continue
            cur.execute("SELECT current_database() AS db")
            dbname = str(cur.fetchone()[0])
            cur.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO runtime_executor").format(
                    sql.Identifier(dbname)
                )
            )
            cur.execute(
                sql.SQL("ALTER ROLE runtime_executor WITH LOGIN PASSWORD {}").format(
                    sql.Literal(password)
                )
            )
            cur.execute(
                "SELECT rolcanlogin FROM pg_roles WHERE rolname = 'runtime_executor'"
            )
            row = cur.fetchone()
            assert row is not None and row[0] is True
    finally:
        conn.close()


def _runtime_executor_dsn(password: str) -> str:
    assert PG_DSN
    parts = urlsplit(PG_DSN)
    host = parts.hostname or "127.0.0.1"
    port = parts.port or 5432
    netloc = f"runtime_executor:{quote(password, safe='')}@{host}:{port}"
    return urlunsplit(("postgresql", netloc, parts.path, "", ""))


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


def test_close_order_send_sending_to_open_with_one_post(fx: _Fixture, stack: _Stack):
    """平仓单发单全链路：consume 行锁无冲突，SENDING→OPEN，恰好 1 次 POST。"""
    conn = fx.conn
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO positions (
                account_id, instrument_id, allocation_id, quantity, avg_price,
                strategy_id, direction, leverage, margin, trade_task_id
            ) VALUES (
                %s, %s, (SELECT allocation_id FROM trade_tasks WHERE id = %s),
                0.003, 100000, NULL, 'LONG', 5, 60, %s
            )
            """,
            (fx.account_id, MARKET_INSTRUMENT, fx.trade_task_id, fx.trade_task_id),
        )
    conn.commit()
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn,
        direction="LONG",
        position_effect="CLOSE",
        contracts="1",
        planned_base_qty="0.001",
    )
    _claim_and_process(conn, order_id)

    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "OPEN"
    assert intent["send_attempts"] == 1
    assert intent["admission_consumed_at"] is not None
    assert intent["admission_revoked_at"] is None
    order = _fetch_order(conn, order_id)
    assert order["status"] == "SUBMITTED"
    assert order["reject_reason"] is None
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 1
    sent = next(iter(stack.fake.orders.values()))
    assert sent["clOrdId"] == cl_id
    assert sent["side"] == "sell"
    assert sent["posSide"] == "long"
    consume_seen = [
        item
        for item in stack.admission.consume_requests_seen
        if item["orderId"] == order_id
    ]
    assert len(consume_seen) == 1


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
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/v2/orders-pending") == 1

    # 第 1 轮 reconcile：三阶段查询各一次都找不到 -> 保持 UNKNOWN 并安排退避
    real_execution.reconcile_real_intents(conn)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "UNKNOWN"
    assert intent["venue_order_id"] is None
    raw = intent["raw_last_response"]
    assert raw["unknown_search_attempted"] == [
        "list_pending",
        "list_fills",
        "list_history",
    ]
    assert raw["unknown_attempts"] == 1
    next_retry = datetime.fromisoformat(
        str(raw["unknown_next_retry_at"]).replace("Z", "+00:00")
    )
    assert next_retry > datetime.now(timezone.utc)
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 1
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/v2/orders-pending") == 2
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/fills") == 1
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/orders-history") == 1

    # 未到退避时间：紧接着再 reconcile 两次都不查询、不改状态
    real_execution.reconcile_real_intents(conn)
    real_execution.reconcile_real_intents(conn)
    assert _fetch_intent(conn, intent_id)["state"] == "UNKNOWN"
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 1
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/v2/orders-pending") == 2
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/fills") == 1
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/orders-history") == 1

    # 5 秒退避到期后再次三阶段查询：仍找不到 -> attempts=2，继续有界退避，永不重发
    real_execution.reconcile_real_intents(
        conn, now=datetime.now(timezone.utc) + timedelta(seconds=6)
    )
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "UNKNOWN"
    assert intent["raw_last_response"]["unknown_attempts"] == 2
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 1
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/v2/orders-pending") == 3
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/fills") == 2
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/orders-history") == 2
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


@pytest.mark.parametrize("allocation_mode", ["explicit", "null_fallback"])
def test_apply_perp_fill_waits_for_bucket_lock_and_books_cross_contract_pg(
    fx: _Fixture, allocation_mode
):
    """F-34：apply_perp_fill 在第一条业务行锁前等待规范桶 advisory gate
    （显式 allocation 或 task allocation NULL 回退同账户同策略桶），跨合约共享
    同桶；持门期间阻塞且不占 intent/account/order 行锁，释放后重读并入账不重复。"""
    conn = fx.conn
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM strategy_allocations WHERE account_id = %s",
            (fx.account_id,),
        )
        bucket_id = int(cur.fetchone()["id"])
        cur.execute(
            "SELECT strategy_id FROM trade_tasks WHERE id = %s",
            (fx.trade_task_id,),
        )
        task_strategy_id = int(cur.fetchone()["strategy_id"])
    conn.commit()

    eth_instrument = "BINANCE:SWAP:ETH-USDT"
    cl_id = _client_order_id()
    ord_id = f"ord-lock-{fx.suffix}"
    order_id, intent_id, _ = fx.insert_order_intent(
        conn,
        contracts="3",
        planned_base_qty="0.003",
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id=ord_id,
        client_order_id=cl_id,
    )
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE order_submit_intents SET market_instrument_id = %s, "
            "inst_id = 'ETH-USDT-SWAP' WHERE id = %s",
            (eth_instrument, intent_id),
        )
        cur.execute(
            "UPDATE orders SET instrument_id = %s WHERE id = %s",
            (eth_instrument, order_id),
        )
        if allocation_mode == "null_fallback":
            cur.execute(
                "UPDATE trade_tasks SET allocation_id = NULL WHERE id = %s",
                (fx.trade_task_id,),
            )
            cur.execute(
                "UPDATE order_submit_intents SET allocation_id = NULL WHERE id = %s",
                (intent_id,),
            )
            cur.execute(
                "UPDATE orders SET allocation_id = NULL WHERE id = %s",
                (order_id,),
            )
            existing_allocation = None
        else:
            existing_allocation = bucket_id
        cur.execute(
            """
            INSERT INTO positions (
                account_id, instrument_id, allocation_id, quantity, avg_price,
                strategy_id, direction, leverage, margin, trade_task_id
            ) VALUES (
                %s, %s, %s, 0.001, 100000, %s, 'LONG', 5, 20, %s
            )
            """,
            (
                fx.account_id,
                MARKET_INSTRUMENT,
                existing_allocation,
                task_strategy_id,
                fx.trade_task_id,
            ),
        )
    conn.commit()

    fill = {
        "tradeId": f"{fx.suffix}-lock-fill",
        "ordId": ord_id,
        "clOrdId": cl_id,
        "fillPx": "100000",
        "fillSz": "3",
        "feeCcy": "USDT",
        "fee": "0.09",
        "side": "buy",
        "posSide": "long",
        "instId": "ETH-USDT-SWAP",
    }
    blocker_conn = _pg_connect()
    worker_conn = _pg_connect()
    thread: threading.Thread | None = None
    try:
        worker_pid = _backend_pid(worker_conn)
        with worker_conn.cursor() as cur:
            # 防止任何异常情况下测试无限等待锁。
            cur.execute("SET statement_timeout = '15s'")
        worker_conn.commit()
        started = threading.Event()
        done = threading.Event()
        outcome: dict[str, Any] = {}

        def run_apply() -> None:
            started.set()
            try:
                outcome["result"] = db.apply_perp_fill(worker_conn, intent_id, fill)
            except BaseException as ex:  # noqa: BLE001
                outcome["error"] = ex
            finally:
                done.set()

        thread = threading.Thread(target=run_apply, daemon=True)
        held_keys = db.lock_execution_buckets(
            blocker_conn, [(fx.account_id, task_strategy_id)]
        )
        assert held_keys == ((fx.account_id, task_strategy_id),)
        thread.start()
        assert started.wait(timeout=5.0)
        _wait_for_pg_lock_wait(
            fx.conn,
            pid=worker_pid,
            query_like="%pg_advisory_xact_lock%",
            timeout=5.0,
        )
        assert not done.is_set()
        assert thread.is_alive()
        # 门先于首个业务行锁：worker 等待 advisory gate 时仍可 NOWAIT 独占
        # intent/account/order 行，证明这些行锁尚未取得。
        with fx.conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM order_submit_intents WHERE id = %s FOR UPDATE NOWAIT",
                (intent_id,),
            )
            assert int(cur.fetchone()["id"]) == intent_id
            cur.execute(
                "SELECT id FROM accounts WHERE id = %s FOR UPDATE NOWAIT",
                (fx.account_id,),
            )
            assert int(cur.fetchone()["id"]) == fx.account_id
            cur.execute(
                "SELECT id FROM orders WHERE id = %s FOR UPDATE NOWAIT",
                (order_id,),
            )
            assert int(cur.fetchone()["id"]) == order_id
        fx.conn.rollback()

        blocker_conn.rollback()
        assert done.wait(timeout=10.0)
        thread.join(timeout=5.0)
        assert not thread.is_alive()
        assert "error" not in outcome, outcome.get("error")
        assert outcome["result"] == "APPLIED"
    finally:
        # 先释放桶锁，再等待 worker 线程结束；即使断言/异常提前退出也不永久持锁。
        if not blocker_conn.closed:
            try:
                blocker_conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            blocker_conn.close()
        if thread is not None:
            thread.join(timeout=5.0)
        if not worker_conn.closed:
            try:
                worker_conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            worker_conn.close()

    intent = _fetch_intent(conn, intent_id)
    assert D(str(intent["filled_contracts"])) == D("3")
    assert D(str(intent["fee_total"])) == D("0.09")
    assert intent["fee_ccy"] == "USDT"
    fills = _fills(conn, order_id)
    assert len(fills) == 1
    assert fills[0]["venue_trade_id"] == fill["tradeId"]
    assert fills[0]["contracts"] == D("3")
    expected_allocation = bucket_id if allocation_mode == "explicit" else None
    positions = _positions(conn, fx.account_id)
    assert len(positions) == 2
    by_instrument = {row["instrument_id"]: row for row in positions}
    assert set(by_instrument) == {MARKET_INSTRUMENT, eth_instrument}
    assert by_instrument[MARKET_INSTRUMENT]["allocation_id"] == expected_allocation
    assert by_instrument[MARKET_INSTRUMENT]["quantity"] == D("0.001")
    assert by_instrument[eth_instrument]["allocation_id"] == expected_allocation
    assert by_instrument[eth_instrument]["trade_task_id"] == fx.trade_task_id
    assert by_instrument[eth_instrument]["direction"] == "LONG"
    assert by_instrument[eth_instrument]["quantity"] == D("0.003")
    assert by_instrument[eth_instrument]["margin"] == D("60")
    assert _cash(conn, fx.account_id) == D("1000") - D("60") - D("0.09")

    # 同一 tradeId 重复推送：唯一索引/去重返回 DUPLICATE，不重复建仓。
    assert db.apply_perp_fill(conn, intent_id, fill) == "DUPLICATE"
    assert len(_fills(conn, order_id)) == 1
    assert len(_positions(conn, fx.account_id)) == 2


def test_apply_perp_fill_without_allocation_or_task_skips_bucket_lock_pg(
    fx: _Fixture,
):
    """意图无 allocation_id 且无 trade_task_id：不属 F-34 贡献者，不锁桶也能入账。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn,
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id="ord-no-bucket",
    )
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE order_submit_intents SET allocation_id = NULL, trade_task_id = NULL "
            "WHERE id = %s",
            (intent_id,),
        )
        cur.execute(
            "UPDATE orders SET allocation_id = NULL, trade_task_id = NULL WHERE id = %s",
            (order_id,),
        )
    conn.commit()
    fill = {
        "tradeId": f"{fx.suffix}-no-bucket-fill",
        "ordId": "ord-no-bucket",
        "clOrdId": cl_id,
        "fillPx": "100000",
        "fillSz": "1",
        "feeCcy": "USDT",
        "fee": "0.03",
        "side": "buy",
        "posSide": "long",
    }
    assert db.apply_perp_fill(conn, intent_id, fill) == "APPLIED"
    positions = _positions(conn, fx.account_id)
    assert len(positions) == 1
    assert positions[0]["allocation_id"] is None
    assert positions[0]["trade_task_id"] is None
    assert positions[0]["quantity"] == D("0.001")
    assert _fills(conn, order_id)[0]["contracts"] == D("1")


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
        # 先移除 fixture 为发单门禁种下的 1h 最新 K 线，避免强平扫描取到它。
        cur.execute(
            "DELETE FROM candles WHERE instrument_id = %s",
            (MARKET_INSTRUMENT,),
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


# ---------------------------------------------------------------------------
# 9. 真实 PostgreSQL 确定性并发 / 持久化（R21 F-22 / F-25 证明）
# ---------------------------------------------------------------------------


def test_consume_waits_for_intent_row_lock_then_rejects_revoked_intent(
    fx: _Fixture, stack: _Stack
):
    """连接 B 持意图行锁并撤销+CANCELED 未提交；A 的 consume CAS 阻塞后拒绝。

    第 22 轮新协议：consume 拒绝只做意图 CAS；CAS 0 行（意图已被撤销为
    CANCELED）时回滚认领、不把订单写成 REJECTED。下一轮认领按意图真实状态
    把订单映射为 CANCELLED，订单与意图保持一致且零外写。
    """
    conn = fx.conn
    order_id, intent_id, _cl_id = fx.insert_order_intent(conn)
    conn_b = _pg_connect()
    pool = ThreadPoolExecutor(max_workers=1)
    future_a = None
    try:
        with conn_b.cursor() as cur:
            cur.execute(
                "SELECT id FROM order_submit_intents WHERE id = %s FOR UPDATE",
                (intent_id,),
            )
            assert cur.fetchone() is not None
            cur.execute(
                """
                UPDATE order_submit_intents
                SET admission_revoked_at = NOW(),
                    admission_revoked_reason = 'TASK_DISABLED',
                    state = 'CANCELED',
                    updated_at = NOW()
                WHERE id = %s AND state = 'PENDING'
                """,
                (intent_id,),
            )
            assert cur.rowcount == 1

        a_ready = threading.Event()

        def run_a() -> None:
            conn_a = _pg_connect()
            try:
                a_ready.set()
                _claim_and_process(conn_a, order_id)
            finally:
                if not conn_a.closed:
                    try:
                        conn_a.rollback()
                    except Exception:  # noqa: BLE001
                        pass
                    conn_a.close()

        future_a = pool.submit(run_a)
        assert a_ready.wait(timeout=5.0)
        _wait_for_pg_lock_wait(
            conn,
            query_like="%UPDATE order_submit_intents%",
            timeout=5.0,
        )
        with pytest.raises(FutureTimeoutError):
            future_a.result(timeout=1.0)

        conn_b.commit()
        future_a.result(timeout=10.0)
    finally:
        if not conn_b.closed:
            try:
                conn_b.rollback()
            except Exception:  # noqa: BLE001
                pass
            conn_b.close()
        pool.shutdown(wait=True)

    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "CANCELED"
    assert intent["send_attempts"] == 0
    assert intent["admission_consumed_at"] is None
    order = _fetch_order(conn, order_id)
    # 本轮不得写订单为 REJECTED；订单保持 NEW，留待下一轮按意图状态处理。
    assert order["status"] == "NEW"
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 0
    assert stack.fake.orders == {}

    # 下一轮认领：意图已是 CANCELED，订单映射为 CANCELLED，仍零外写。
    _claim_and_process(conn, order_id)
    assert _fetch_intent(conn, intent_id)["state"] == "CANCELED"
    final_order = _fetch_order(conn, order_id)
    assert final_order["status"] == "CANCELLED"
    assert final_order["reject_reason"] is None
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 0
    assert stack.fake.orders == {}


def test_consume_cas_sending_prevents_java_disable_cas(fx: _Fixture, stack: _Stack):
    """线程 A 先完成 consume CAS（SENDING）；B 的停用 CAS 只能影响 0 行。"""
    conn = fx.conn
    order_id, intent_id, _cl_id = fx.insert_order_intent(conn)
    token = str(_fetch_intent(conn, intent_id)["admission_token"])
    pool = ThreadPoolExecutor(max_workers=2)
    try:
        future_a = pool.submit(admission_api.consume_order, order_id, token)
        result_a = future_a.result(timeout=10.0)
        assert result_a.allowed is True

        def run_b() -> int:
            conn_b = _pg_connect()
            try:
                with conn_b.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE order_submit_intents
                        SET state = 'CANCELED',
                            admission_revoked_at = NOW(),
                            admission_revoked_reason = 'TASK_DISABLED',
                            updated_at = NOW()
                        WHERE id = %s AND state = 'PENDING'
                        """,
                        (intent_id,),
                    )
                    affected = cur.rowcount
                conn_b.commit()
                return int(affected)
            finally:
                if not conn_b.closed:
                    try:
                        conn_b.rollback()
                    except Exception:  # noqa: BLE001
                        pass
                    conn_b.close()

        future_b = pool.submit(run_b)
        assert future_b.result(timeout=10.0) == 0
    finally:
        pool.shutdown(wait=True)

    current = _fetch_intent(conn, intent_id)
    assert current["state"] == "SENDING"
    assert current["send_attempts"] == 1
    assert current["admission_consumed_at"] is not None
    assert current["admission_revoked_at"] is None
    assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 0


def test_runtime_executor_role_can_claim_process_and_reconcile(
    fx: _Fixture, stack: _Stack, caplog
):
    """回归护栏：runtime_executor 最小权限角色必须能完成发单与对账。"""
    caplog.set_level(logging.INFO)
    password = uuid.uuid4().hex
    _install_runtime_executor_role(password)
    executor_conn = psycopg.connect(
        _runtime_executor_dsn(password), row_factory=dict_row
    )
    try:
        with executor_conn.cursor() as cur:
            cur.execute("SELECT current_user AS role")
            assert cur.fetchone()["role"] == "runtime_executor"
        executor_conn.commit()

        order_id, intent_id, cl_id = fx.insert_order_intent(fx.conn)
        _claim_and_process(executor_conn, order_id)
        intent = _fetch_intent(fx.conn, intent_id)
        assert intent["state"] == "OPEN"
        assert intent["send_attempts"] == 1
        assert _fetch_order(fx.conn, order_id)["status"] == "SUBMITTED"
        assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 1

        real_execution.reconcile_real_intents(executor_conn)
        assert _fetch_intent(fx.conn, intent_id)["state"] == "OPEN"

        stack.fake.fill_order(cl_id, 3, "100000", "0.09")
        real_execution.reconcile_real_intents(executor_conn)
        final = _fetch_intent(fx.conn, intent_id)
        assert final["state"] == "FILLED"
        assert D(str(final["filled_contracts"])) == D("3")
        assert len(_fills(fx.conn, order_id)) == 1
        positions = _positions(fx.conn, fx.account_id)
        assert len(positions) == 1
        assert positions[0]["quantity"] == D("0.003")

        # 平仓单也由最小权限角色完成完整发送与成交入账，且无行锁冲突。
        close_order_id, close_intent_id, close_cl_id = fx.insert_order_intent(
            fx.conn,
            direction="LONG",
            position_effect="CLOSE",
            contracts="1",
            planned_base_qty="0.001",
        )
        _claim_and_process(executor_conn, close_order_id)
        close_intent = _fetch_intent(fx.conn, close_intent_id)
        assert close_intent["state"] == "OPEN"
        assert close_intent["send_attempts"] == 1
        assert close_intent["admission_consumed_at"] is not None
        assert _fetch_order(fx.conn, close_order_id)["status"] == "SUBMITTED"
        assert _count_requests(stack.fake, "POST", "/deepcoin/trade/order") == 2

        stack.fake.fill_order(close_cl_id, 1, "110000", "0.033")
        real_execution.reconcile_real_intents(executor_conn)
        closed = _fetch_intent(fx.conn, close_intent_id)
        assert closed["state"] == "FILLED"
        assert D(str(closed["realized_pnl"])) == D("10")
        assert len(_fills(fx.conn, close_order_id)) == 1
        positions = _positions(fx.conn, fx.account_id)
        assert len(positions) == 1
        assert positions[0]["quantity"] == D("0.002")
        assert "permission denied" not in caplog.text.lower()
    finally:
        if not executor_conn.closed:
            try:
                executor_conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            executor_conn.close()


def test_terminal_intent_late_fill_booked_once_pg(fx: _Fixture, stack: _Stack):
    """FILLED 终态意图收到新 tradeId 迟到成交：只入账一次，重复轮询/推送不重复。"""
    conn = fx.conn
    venue_order_id = f"ord-late-{fx.suffix}"
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn,
        contracts="3",
        planned_base_qty="0.003",
        state="FILLED",
        order_status="FILLED",
        venue_order_id=venue_order_id,
    )
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET created_at = NOW() - INTERVAL '10 seconds',
                updated_at = NOW() - INTERVAL '5 seconds'
            WHERE id = %s
            """,
            (intent_id,),
        )
    conn.commit()
    raw_fill = {
        "instType": "SWAP",
        "instId": DEEPCOIN_INST,
        "tradeId": f"late-{fx.suffix}",
        "ordId": venue_order_id,
        "clOrdId": cl_id,
        "billId": f"B-late-{fx.suffix}",
        "tag": "",
        "fillPx": "100000",
        "fillSz": "3",
        "side": "buy",
        "posSide": "long",
        "execType": "T",
        "feeCcy": "USDT",
        "fee": "0.09",
        "ts": int(time.time() * 1000),
    }
    with stack.fake._lock:
        stack.fake.fills.append(dict(raw_fill))

    real_execution.reconcile_real_intents(conn)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "FILLED"
    assert D(str(intent["filled_contracts"])) == D("3")
    assert len(_fills(conn, order_id)) == 1
    positions_after = _positions(conn, fx.account_id)
    assert len(positions_after) == 1
    assert positions_after[0]["quantity"] == D("0.003")
    assert positions_after[0]["margin"] == D("60")
    cash_after = _cash(conn, fx.account_id)
    assert cash_after == D("939.91")

    # 再次对账：同一 tradeId 重复拉取 -> 不重复入账
    real_execution.reconcile_real_intents(conn)
    assert len(_fills(conn, order_id)) == 1
    assert _positions(conn, fx.account_id) == positions_after
    assert _cash(conn, fx.account_id) == cash_after
    assert _fetch_intent(conn, intent_id)["state"] == "FILLED"

    # 直接重复推送同一成交回执：唯一索引/去重拦截
    assert db.apply_perp_fill(conn, intent_id, raw_fill) == "DUPLICATE"
    assert len(_fills(conn, order_id)) == 1
    assert _positions(conn, fx.account_id) == positions_after
    assert _cash(conn, fx.account_id) == cash_after


def test_unknown_recovers_with_over_100_fills_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """UNKNOWN 恢复遇到 >100 成交；目标 ordId 只在第一页之后出现，仍需完整分页。"""
    conn = fx.conn
    cl_id = _client_order_id()
    order_id, intent_id, _ = fx.insert_order_intent(
        conn,
        contracts="101",
        planned_base_qty="0.101",
        state="UNKNOWN",
        order_status="SUBMITTED",
        client_order_id=cl_id,
    )
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET created_at = NOW() - INTERVAL '10 seconds',
                updated_at = NOW() - INTERVAL '10 seconds',
                raw_last_response = %s::jsonb
            WHERE id = %s
            """,
            (
                json.dumps(
                    {
                        "unknown_reason": "DISCONNECT",
                        "unknown_search_attempted": [],
                        "unknown_attempts": 0,
                    }
                ),
                intent_id,
            ),
        )
        cur.execute(
            "UPDATE accounts SET cash = 100000 WHERE id = %s",
            (fx.account_id,),
        )
    conn.commit()

    target_ord_id = f"ord-{fx.suffix}-target"
    base_ts = int(time.time() * 1000) - 8000
    injected: list[dict[str, Any]] = []
    # 前 100 笔是其它订单的成交（ts 最早），占满假服务第一页。
    for i in range(100):
        injected.append(
            {
                "instType": "SWAP",
                "instId": DEEPCOIN_INST,
                "tradeId": f"{fx.suffix}-other-{i}",
                "ordId": f"other-{fx.suffix}-{i}",
                "clOrdId": f"TPOTHER{i:018d}"[:20],
                "billId": f"B-other-{i}",
                "tag": "",
                "fillPx": "100000",
                "fillSz": "1",
                "side": "buy",
                "posSide": "long",
                "execType": "T",
                "feeCcy": "USDT",
                "fee": "0.03",
                "ts": base_ts + i * 10,
            }
        )
    # 目标订单 101 笔成交，ts 晚于前 100 笔，因此 ordId 不出现在第一页。
    for i in range(101):
        injected.append(
            {
                "instType": "SWAP",
                "instId": DEEPCOIN_INST,
                "tradeId": f"{fx.suffix}-target-{i}",
                "ordId": target_ord_id,
                "clOrdId": cl_id,
                "billId": f"B-target-{i}",
                "tag": "",
                "fillPx": "100000",
                "fillSz": "1",
                "side": "buy",
                "posSide": "long",
                "execType": "T",
                "feeCcy": "USDT",
                "fee": "0.03",
                "ts": base_ts + 1000 + i * 10,
            }
        )
    with stack.fake._lock:
        stack.fake.fills.extend(injected)
        # 交易所侧持有该订单行，供命中 ordId 后的绑定查询（get_order）核对身份。
        stack.fake.orders[target_ord_id] = {
            "instId": DEEPCOIN_INST,
            "ordId": target_ord_id,
            "clOrdId": cl_id,
            "side": "buy",
            "posSide": "long",
            "ordType": "market",
            "tdMode": "cross",
            "mrgPosition": "merge",
            "sz": "101",
            "px": "0",
            "_px_dec": None,
            "state": "filled",
            "accFillSz": "101",
            "avgPx": "100000",
            "fillPx": "100000",
            "fillSz": "101",
            "tradeId": f"{fx.suffix}-target-100",
            "feeCcy": "USDT",
            "fee": "3.03",
            "fillTime": str(base_ts + 2000),
            "cTime": base_ts + 1000,
            "uTime": base_ts + 2000,
        }

    # 证明 101 笔成交逐笔入账期间意图不会进入 FILLED，全部入账后才收敛终态。
    original_apply = db.apply_perp_fill
    observed_states: list[str] = []

    def spy_apply(conn_, intent_id_, fill_):
        result = original_apply(conn_, intent_id_, fill_)
        if result == "APPLIED":
            with conn_.cursor() as cur:
                cur.execute(
                    "SELECT state FROM order_submit_intents WHERE id = %s",
                    (intent_id_,),
                )
                observed_states.append(str(cur.fetchone()["state"]))
            conn_.commit()
        return result

    monkeypatch.setattr(real_execution.db, "apply_perp_fill", spy_apply)
    # 第 22 轮：每轮最多 UNKNOWN_SCAN_PAGE_BUDGET=4 个页请求。
    # 第 1 轮：pending 1 页 + fills 3 页（预算耗尽，保存窗口栈，未命中）；
    # 第 2 轮：fills 命中页即止并绑定 ordId（入账命中页成交，状态 PARTIAL）；
    # 第 3 轮：按 ordId 精确拉取完整成交补齐，全部入账后才置 FILLED。
    rounds = 0
    while rounds < 10:
        real_execution.reconcile_real_intents(conn)
        rounds += 1
        if _fetch_intent(conn, intent_id)["state"] == "FILLED":
            break
    assert rounds == 3
    assert len(observed_states) == 101
    assert set(observed_states) <= {"UNKNOWN", "PARTIAL"}
    assert "FILLED" not in observed_states
    assert observed_states.count("UNKNOWN") > 0
    assert observed_states.count("PARTIAL") > 0
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "FILLED"
    assert intent["venue_order_id"] == target_ord_id
    assert D(str(intent["filled_contracts"])) == D("101")
    assert D(str(intent["contracts"])) == D("101")
    fills = _fills(conn, order_id)
    assert len(fills) == 101
    assert {row["venue_trade_id"] for row in fills} == {
        f"{fx.suffix}-target-{i}" for i in range(101)
    }
    assert all(row["contracts"] == D("1") for row in fills)
    positions = _positions(conn, fx.account_id)
    assert len(positions) == 1
    assert positions[0]["quantity"] == D("0.101")
    assert positions[0]["margin"] == D("2020")
    assert _cash(conn, fx.account_id) == D("97976.97")
    assert _fetch_order(conn, order_id)["status"] == "FILLED"
    # 真实发生了跨页/递归窗口拉取，而不是一次 100 行截断。
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/fills") >= 2


# ---------------------------------------------------------------------------
# 10. 第 22 轮：F-32 consume 不确定结果可恢复（真实 PostgreSQL 故障注入）
# ---------------------------------------------------------------------------


def _short_consume_timeout(monkeypatch, seconds: float = 0.4) -> None:
    """缩短测试用 consume HTTP 超时（生产默认 5 秒不变），让超时注入快速可复跑。"""
    monkeypatch.setattr(admission_api, "CONSUME_MIN_TIMEOUT_SEC", seconds)
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", str(seconds))


def _post_count(stack: _Stack) -> int:
    return _count_requests(stack.fake, "POST", "/deepcoin/trade/order")


def test_consume_timeout_java_commits_under_lock_python_continues_send_once(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """(a) handler 持意图行锁睡过客户端超时后 CAS 提交：Python CAS 等待后
    0 行 → 同一认领内「继续发送」，恰好 1 次 POST，无 UNKNOWN。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    token = str(_fetch_intent(conn, intent_id)["admission_token"])
    _short_consume_timeout(monkeypatch, 0.4)
    locked = threading.Event()
    handler_result: dict[str, Any] = {}

    def slow_locked_consume(oid: int, tok: str) -> dict[str, Any]:
        handler_conn = _pg_connect()
        try:
            with handler_conn.cursor() as cur:
                cur.execute("SET LOCAL lock_timeout = '10s'")
                cur.execute(
                    "SELECT id FROM order_submit_intents WHERE order_id = %s FOR UPDATE",
                    (int(oid),),
                )
                row = cur.fetchone()
                if row is None:
                    handler_conn.rollback()
                    return {
                        "allowed": False,
                        "code": "ADMISSION_PERMIT_INVALID",
                        "messageZh": "intent missing",
                    }
                intent_row_id = int(row["id"])
                locked.set()
                # 持有意图行锁睡过客户端 consume 超时，再提交 CAS SENDING。
                time.sleep(0.9)
                cur.execute(
                    """
                    UPDATE order_submit_intents
                    SET state = 'SENDING',
                        send_attempts = send_attempts + 1,
                        last_submitted_at = NOW(),
                        admission_consumed_at = NOW(),
                        updated_at = NOW()
                    WHERE id = %s
                      AND state = 'PENDING'
                      AND admission_token = %s
                      AND admission_consumed_at IS NULL
                      AND admission_revoked_at IS NULL
                    """,
                    (intent_row_id, str(tok)),
                )
                if cur.rowcount == 1:
                    handler_conn.commit()
                    handler_result["result"] = {"allowed": True}
                else:
                    handler_conn.rollback()
                    handler_result["result"] = {
                        "allowed": False,
                        "code": "ADMISSION_PERMIT_INVALID",
                        "messageZh": "late CAS rowcount=0",
                    }
        finally:
            if not handler_conn.closed:
                handler_conn.close()
        return handler_result["result"]

    stack.admission.consume_handler = slow_locked_consume
    _claim_and_process(conn, order_id)

    assert locked.is_set()
    assert handler_result.get("result") == {"allowed": True}
    intent = _fetch_intent(conn, intent_id)
    order = _fetch_order(conn, order_id)
    assert intent["state"] == "OPEN"
    assert intent["send_attempts"] == 1
    assert intent["admission_consumed_at"] is not None
    assert intent["venue_order_id"] is not None
    assert order["status"] == "SUBMITTED"
    assert order["venue_order_id"] == intent["venue_order_id"]
    assert _post_count(stack) == 1
    assert len(stack.fake.orders) == 1
    assert next(iter(stack.fake.orders.values()))["clOrdId"] == cl_id
    assert intent["state"] != "UNKNOWN"


def test_consume_timeout_python_cas_wins_late_java_commit_rejected(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """(b) handler 持锁前睡 → Python 原子拒绝 CAS 先赢：订单与意图一起
    REJECTED、0 POST；迟到的 Java consume 提交被拒。"""
    conn = fx.conn
    order_id, intent_id, _cl_id = fx.insert_order_intent(conn)
    token = str(_fetch_intent(conn, intent_id)["admission_token"])
    _short_consume_timeout(monkeypatch, 0.4)
    done = threading.Event()
    late_result: dict[str, Any] = {}

    def delayed_consume(oid: int, tok: str) -> dict[str, Any]:
        # 尚未持锁先睡过客户端超时：Python 的原子拒绝 CAS 会先提交。
        time.sleep(0.9)
        result = _consume_via_pg(oid, tok)
        late_result["result"] = result
        done.set()
        return result

    stack.admission.consume_handler = delayed_consume
    _claim_and_process(conn, order_id)
    assert done.wait(timeout=5.0)
    assert late_result["result"]["allowed"] is False

    intent = _fetch_intent(conn, intent_id)
    order = _fetch_order(conn, order_id)
    assert order["status"] == "REJECTED"
    assert order["reject_reason"] == "ADMISSION_CONSUME_UNAVAILABLE"
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "ADMISSION_CONSUME_UNAVAILABLE"
    assert intent["send_attempts"] == 0
    assert intent["admission_consumed_at"] is None
    assert _post_count(stack) == 0
    assert stack.fake.orders == {}


def test_consume_response_lost_after_commit_sends_once(
    fx: _Fixture, stack: _Stack
):
    """响应丢失但 Java 已提交：Python 重读见已消费 SENDING，只发送 1 次。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    token = str(_fetch_intent(conn, intent_id)["admission_token"])

    def commit_then_drop(oid: int, tok: str) -> dict[str, Any]:
        result = _consume_via_pg(oid, tok)
        assert result["allowed"] is True
        raise RuntimeError("simulate response lost after commit")

    stack.admission.consume_handler = commit_then_drop
    _claim_and_process(conn, order_id)

    intent = _fetch_intent(conn, intent_id)
    order = _fetch_order(conn, order_id)
    assert intent["state"] == "OPEN"
    assert intent["send_attempts"] == 1
    assert intent["admission_consumed_at"] is not None
    assert intent["venue_order_id"] is not None
    assert order["status"] == "SUBMITTED"
    assert _post_count(stack) == 1
    assert len(stack.fake.orders) == 1
    assert next(iter(stack.fake.orders.values()))["clOrdId"] == cl_id
    assert token  # 测试令牌仅用于断言链路存在
    assert intent["state"] != "UNKNOWN"


def test_consume_timeout_java_not_executed_rejects_both_zero_post(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """超时且 Java 未执行/未提交：原子拒绝成功，REJECTED/REJECTED、0 POST。"""
    conn = fx.conn
    order_id, intent_id, _cl_id = fx.insert_order_intent(conn)
    _short_consume_timeout(monkeypatch, 0.4)
    done = threading.Event()

    def not_executed(oid: int, tok: str) -> dict[str, Any]:
        time.sleep(0.9)
        done.set()
        return {"allowed": False, "code": "NOT_EXECUTED", "messageZh": "测试未执行"}

    stack.admission.consume_handler = not_executed
    _claim_and_process(conn, order_id)
    assert done.wait(timeout=5.0)

    order = _fetch_order(conn, order_id)
    intent = _fetch_intent(conn, intent_id)
    assert order["status"] == "REJECTED"
    assert order["reject_reason"] == "ADMISSION_CONSUME_UNAVAILABLE"
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "ADMISSION_CONSUME_UNAVAILABLE"
    assert intent["send_attempts"] == 0
    assert intent["admission_consumed_at"] is None
    assert _post_count(stack) == 0
    assert stack.fake.orders == {}


def test_timeout_retry_same_token_and_reprocess_do_not_change_terminal(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """超时后重试同一令牌 / 重新走准入：被拒或不变更终态，无重复外写。"""
    conn = fx.conn
    order_id, intent_id, _cl_id = fx.insert_order_intent(conn)
    token = str(_fetch_intent(conn, intent_id)["admission_token"])
    _short_consume_timeout(monkeypatch, 0.4)
    done = threading.Event()

    def not_executed(oid: int, tok: str) -> dict[str, Any]:
        time.sleep(0.9)
        done.set()
        return {"allowed": False, "code": "NOT_EXECUTED", "messageZh": "测试未执行"}

    stack.admission.consume_handler = not_executed
    _claim_and_process(conn, order_id)
    assert done.wait(timeout=5.0)
    assert _fetch_order(conn, order_id)["status"] == "REJECTED"
    assert _fetch_intent(conn, intent_id)["state"] == "REJECTED"

    # 重试同一令牌（迟到/重复 Java consume）：被拒，不改变终态。
    stack.admission.consume_handler = _consume_via_pg
    retried = admission_api.consume_order(order_id, token)
    assert retried.allowed is False
    assert retried.code in (
        "ADMISSION_PERMIT_INVALID",
        "ADMISSION_PERMIT_CONSUMED",
    )
    # 重新走准入 + 处理同一订单：不重发，终态保持 REJECTED。
    assert db.claim_one(conn, "r22-retry-runner") is None
    real_execution.process_real_order(conn, _fetch_order(conn, order_id))
    assert _fetch_order(conn, order_id)["status"] == "REJECTED"
    assert _fetch_intent(conn, intent_id)["state"] == "REJECTED"
    assert _post_count(stack) == 0


def test_late_java_consume_after_python_continue_send_rejected(
    fx: _Fixture, stack: _Stack
):
    """Python 继续发送后迟到的重复 consume：被拒，状态不变且仍只 1 次 POST。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    token = str(_fetch_intent(conn, intent_id)["admission_token"])
    calls = {"n": 0}

    def drop_first_after_commit(oid: int, tok: str) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            result = _consume_via_pg(oid, tok)
            assert result["allowed"] is True
            raise RuntimeError("drop first response after commit")
        return _consume_via_pg(oid, tok)

    stack.admission.consume_handler = drop_first_after_commit
    _claim_and_process(conn, order_id)
    assert _fetch_intent(conn, intent_id)["state"] == "OPEN"
    assert _fetch_order(conn, order_id)["status"] == "SUBMITTED"
    assert _post_count(stack) == 1
    assert next(iter(stack.fake.orders.values()))["clOrdId"] == cl_id

    # 迟到的 Java consume 请求随后到达：被拒，终态/外写均不变。
    late = admission_api.consume_order(order_id, token)
    assert late.allowed is False
    assert late.code in (
        "ADMISSION_PERMIT_INVALID",
        "ADMISSION_PERMIT_CONSUMED",
    )
    assert _fetch_intent(conn, intent_id)["state"] == "OPEN"
    assert _fetch_order(conn, order_id)["status"] == "SUBMITTED"
    assert _post_count(stack) == 1
    # 再次声明同一订单也不重发。
    real_execution.process_real_order(conn, _fetch_order(conn, order_id))
    assert _fetch_intent(conn, intent_id)["state"] == "OPEN"
    assert _post_count(stack) == 1


def test_late_commit_never_sent_next_claim_converges_rejected(
    fx: _Fixture, stack: _Stack
):
    """迟到提交但从未发送：意图 SENDING/已消费、订单仍 NEW → 下一次
    process_real_order 本地收敛 REJECTED/REJECTED，0 POST，从不进入 UNKNOWN。"""
    conn = fx.conn
    order_id, intent_id, _cl_id = fx.insert_order_intent(conn)
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = 'SENDING',
                send_attempts = 1,
                admission_consumed_at = NOW(),
                last_submitted_at = NOW(),
                updated_at = NOW()
            WHERE id = %s
            """,
            (intent_id,),
        )
    conn.commit()
    assert _fetch_order(conn, order_id)["status"] == "NEW"
    assert _fetch_intent(conn, intent_id)["state"] == "SENDING"

    _claim_and_process(conn, order_id)

    order = _fetch_order(conn, order_id)
    intent = _fetch_intent(conn, intent_id)
    assert order["status"] == "REJECTED"
    assert order["reject_reason"] == "PERMIT_CONSUMED_NOT_SENT"
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "PERMIT_CONSUMED_NOT_SENT"
    assert intent["venue_order_id"] is None
    assert intent["send_attempts"] == 1
    assert intent["admission_consumed_at"] is not None
    assert intent["state"] != "UNKNOWN"
    assert _post_count(stack) == 0
    assert stack.fake.requests_seen == []
    # 对账不会把该意图带向 UNKNOWN。
    real_execution.reconcile_real_intents(conn)
    assert _fetch_intent(conn, intent_id)["state"] == "REJECTED"


def test_extreme_concurrent_consume_and_processing_exactly_one_send_attempt(
    fx: _Fixture, stack: _Stack
):
    """多个线程用同一令牌并发 consume + 并发处理：恰好一次 SENDING、POST ≤ 1。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    token = str(_fetch_intent(conn, intent_id)["admission_token"])
    allowed_responses: list[str] = []
    lock = threading.Lock()

    def counting_consume(oid: int, tok: str) -> dict[str, Any]:
        response = _consume_via_pg(oid, tok)
        if response.get("allowed") is True:
            with lock:
                allowed_responses.append(str(tok))
        return response

    stack.admission.consume_handler = counting_consume
    workers = 6
    barrier = threading.Barrier(workers)
    errors: list[BaseException] = []

    def worker(idx: int) -> None:
        conn_t = _pg_connect()
        claimed: dict[str, Any] | None = None
        try:
            barrier.wait(timeout=5.0)
            try:
                claimed = db.claim_one(conn_t, f"r22-conc-{idx}")
            except BaseException as ex:  # noqa: BLE001
                with lock:
                    errors.append(ex)
                return
            if claimed is not None and int(claimed["id"]) == int(order_id):
                try:
                    engine.process_order(conn_t, claimed)
                except BaseException as ex:  # noqa: BLE001
                    conn_t.rollback()
                    with lock:
                        errors.append(ex)
            else:
                try:
                    admission_api.consume_order(order_id, token)
                except BaseException as ex:  # noqa: BLE001
                    with lock:
                        errors.append(ex)
        finally:
            if not conn_t.closed:
                if claimed is not None:
                    try:
                        db.release_order_claim(conn_t, int(claimed["id"]))
                    except Exception:  # noqa: BLE001
                        pass
                try:
                    conn_t.rollback()
                except Exception:  # noqa: BLE001
                    pass
                conn_t.close()

    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        futures = [pool.submit(worker, i) for i in range(workers)]
        for future in futures:
            future.result(timeout=30.0)
    finally:
        pool.shutdown(wait=True)

    assert errors == []
    intent = _fetch_intent(conn, intent_id)
    order = _fetch_order(conn, order_id)
    posts = _post_count(stack)
    assert len(allowed_responses) == 1
    assert intent["send_attempts"] == 1
    assert intent["admission_consumed_at"] is not None
    assert intent["state"] != "UNKNOWN"
    assert posts <= 1
    if intent["state"] == "OPEN":
        assert order["status"] == "SUBMITTED"
        assert posts == 1
        assert intent["venue_order_id"] is not None
        assert next(iter(stack.fake.orders.values()))["clOrdId"] == cl_id
    else:
        assert intent["state"] == "REJECTED"
        assert order["status"] == "REJECTED"
        assert posts == 0
        assert intent["last_reason"] == "PERMIT_CONSUMED_NOT_SENT"
        assert order["reject_reason"] == "PERMIT_CONSUMED_NOT_SENT"


def test_permit_expired_before_send_converges_rejected_zero_post(
    fx: _Fixture, stack: _Stack
):
    """consume 后、发送前许可已过期：不发送、本地收敛 REJECTED/REJECTED、0 POST。"""
    conn = fx.conn
    order_id, intent_id, _cl_id = fx.insert_order_intent(conn)

    def consume_then_expire(oid: int, tok: str) -> dict[str, Any]:
        result = _consume_via_pg(oid, tok)
        if result.get("allowed") is True:
            exp_conn = _pg_connect()
            try:
                with exp_conn.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE order_submit_intents
                        SET admission_expires_at = NOW() - INTERVAL '5 seconds',
                            updated_at = NOW()
                        WHERE order_id = %s
                        """,
                        (int(oid),),
                    )
                exp_conn.commit()
            finally:
                if not exp_conn.closed:
                    exp_conn.close()
        return result

    stack.admission.consume_handler = consume_then_expire
    _claim_and_process(conn, order_id)

    order = _fetch_order(conn, order_id)
    intent = _fetch_intent(conn, intent_id)
    assert order["status"] == "REJECTED"
    assert order["reject_reason"] == "ADMISSION_PERMIT_EXPIRED"
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "ADMISSION_PERMIT_EXPIRED"
    assert intent["send_attempts"] == 1
    assert intent["admission_consumed_at"] is not None
    assert intent["venue_order_id"] is None
    assert intent["state"] != "UNKNOWN"
    assert _post_count(stack) == 0
    assert stack.fake.orders == {}


def test_admission_issue_busy_rolls_back_keeps_new_pending_and_retries(
    fx: _Fixture, stack: _Stack
):
    """准入返回 ADMISSION_ISSUE_BUSY：回滚认领、订单保持 NEW、不拒绝，可重试。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    original = dict(stack.admission.responses_by_order_id[order_id])
    stack.admission.deny(
        order_id,
        code="ADMISSION_ISSUE_BUSY",
        message_zh="签发阶段行锁冲突，请重试",
    )
    _claim_and_process(conn, order_id)

    order = _fetch_order(conn, order_id)
    intent = _fetch_intent(conn, intent_id)
    assert order["status"] == "NEW"
    assert order["reject_reason"] is None
    assert intent["state"] == "PENDING"
    assert intent["last_reason"] is None
    assert intent["send_attempts"] == 0
    assert intent["admission_consumed_at"] is None
    assert stack.fake.requests_seen == []
    assert stack.admission.consume_requests_seen == []

    # 行锁冲突消失后重试同一订单：正常受理，恰好 1 次 POST。
    stack.admission.set_response(order_id, original)
    _claim_and_process(conn, order_id)
    assert _fetch_order(conn, order_id)["status"] == "SUBMITTED"
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "OPEN"
    assert intent["send_attempts"] == 1
    assert _post_count(stack) == 1
    assert next(iter(stack.fake.orders.values()))["clOrdId"] == cl_id


# ---------------------------------------------------------------------------
# 11. 第 22 轮：F-33 可续扫预算、无重扫、退避与对账轮转
# ---------------------------------------------------------------------------


def _history_order_row(
    ord_id: str,
    cl_ord_id: str,
    *,
    c_time: int,
    state: str = "filled",
    contracts: str = "3",
) -> dict[str, Any]:
    return {
        "instId": DEEPCOIN_INST,
        "ordId": ord_id,
        "clOrdId": cl_ord_id,
        "side": "buy",
        "posSide": "long",
        "ordType": "market",
        "tdMode": "cross",
        "mrgPosition": "merge",
        "sz": str(contracts),
        "px": "0",
        "_px_dec": None,
        "state": state,
        "accFillSz": "0" if state == "canceled" else str(contracts),
        "avgPx": "100000",
        "fillPx": "100000" if state != "canceled" else "",
        "fillSz": "0",
        "tradeId": "",
        "feeCcy": "USDT",
        "fee": "0",
        "fillTime": "",
        "cTime": int(c_time),
        "uTime": int(c_time),
    }


def test_unknown_scan_big_history_budgeted_resumable_no_rescan(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """大历史：2400 条其它成交 + 250 条历史订单 + 目标订单。每轮 ≤ 4 页，
    恢复完成总请求数等于所需页数（65），不从头重扫。"""
    created_at = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    now = created_at + timedelta(seconds=10)
    created_ms = int(created_at.timestamp() * 1000)
    now_ms = int(now.timestamp() * 1000)
    conn = fx.conn
    cl_id = _client_order_id()
    order_id, intent_id, _ = fx.insert_order_intent(
        conn,
        contracts="3",
        planned_base_qty="0.003",
        state="UNKNOWN",
        order_status="SUBMITTED",
        client_order_id=cl_id,
    )
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET created_at = %s,
                updated_at = %s,
                raw_last_response = %s::jsonb
            WHERE id = %s
            """,
            (
                created_at,
                created_at,
                json.dumps(
                    {
                        "unknown_reason": "DISCONNECT",
                        "unknown_search_attempted": [],
                        "unknown_attempts": 0,
                    }
                ),
                intent_id,
            ),
        )
    conn.commit()

    fills: list[dict[str, Any]] = []
    # 2400 条其它成交，ts 从 created_ms+1 起每 4ms 一条（确定性、不落入同毫秒）。
    for i in range(2400):
        fills.append(
            {
                "instType": "SWAP",
                "instId": DEEPCOIN_INST,
                "tradeId": f"{fx.suffix}-big-fill-{i}",
                "ordId": f"other-ord-{i}",
                "clOrdId": f"TPOTHER{i:018d}"[:20],
                "billId": f"B-big-{i}",
                "tag": "",
                "fillPx": "100000",
                "fillSz": "1",
                "side": "buy",
                "posSide": "long",
                "execType": "T",
                "feeCcy": "USDT",
                "fee": "0.03",
                "ts": created_ms + 1 + i * 4,
            }
        )
    history_orders: dict[str, dict[str, Any]] = {}
    # 250 条比目标更新的历史订单（ordId 更大、cTime 晚于意图创建时间）。
    for i in range(1, 251):
        ord_id = str(9000 + i)
        history_orders[ord_id] = _history_order_row(
            ord_id,
            f"TPHIST{i:018d}"[:20],
            c_time=created_ms + 2000 + i * 10,
            state="filled",
        )
    target_ord_id = "8000"
    history_orders[target_ord_id] = _history_order_row(
        target_ord_id,
        cl_id,
        c_time=created_ms + 1,
        state="canceled",
    )
    with stack.fake._lock:
        stack.fake.fills.extend(fills)
        stack.fake.orders.update(history_orders)
        stack.fake.orders_by_cl[cl_id] = target_ord_id

    # 记录页级原语调用以证明无重扫（同一游标/窗口不重复请求）。
    pending_indexes: list[int] = []
    fills_windows: list[tuple[int, int]] = []
    history_cursors: list[str | None] = []
    original_pending_page = deepcoin.DeepcoinClient.pending_page
    original_fills_page = deepcoin.DeepcoinClient.fills_window_page
    original_history_page = deepcoin.DeepcoinClient.history_page

    def spy_pending(self, inst_id=None, index=1):
        pending_indexes.append(int(index))
        return original_pending_page(self, inst_id, index)

    def spy_fills(self, inst_id, ord_id, begin_ms, end_ms):
        fills_windows.append((int(begin_ms), int(end_ms)))
        return original_fills_page(self, inst_id, ord_id, begin_ms, end_ms)

    def spy_history(self, inst_id, after=None):
        history_cursors.append(after)
        return original_history_page(self, inst_id, after)

    monkeypatch.setattr(deepcoin.DeepcoinClient, "pending_page", spy_pending)
    monkeypatch.setattr(deepcoin.DeepcoinClient, "fills_window_page", spy_fills)
    monkeypatch.setattr(deepcoin.DeepcoinClient, "history_page", spy_history)
    monkeypatch.delenv("TRADEPULSE_UNKNOWN_SCAN_PAGE_BUDGET", raising=False)
    real_execution._reset_reconcile_rotation()

    per_round_requests: list[int] = []
    rounds = 0
    while rounds < 40:
        before = len(stack.fake.requests_seen)
        real_execution.reconcile_real_intents(conn, now=now)
        rounds += 1
        per_round_requests.append(len(stack.fake.requests_seen) - before)
        if _fetch_intent(conn, intent_id)["state"] == "CANCELED":
            break

    intent = _fetch_intent(conn, intent_id)
    order = _fetch_order(conn, order_id)
    assert intent["state"] == "CANCELED"
    assert order["status"] == "CANCELLED"

    # 预算：每轮 ≤ 4 页；总页数 = pending 1 + fills 61 + history 3 = 65，
    # 17 轮完成（16 轮满额 4 页 + 1 轮 1 页）。
    assert rounds == 17
    assert max(per_round_requests) <= 4
    assert all(count <= 4 for count in per_round_requests)
    total_requests = sum(per_round_requests)
    assert total_requests == 65
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/v2/orders-pending") == 1
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/fills") == 61
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/orders-history") == 3

    # 无重扫：pending 只请求 index=1 一页；fills 窗口集合无重复；history
    # 游标依次 None -> 9151 -> 9051（单调推进，不回到起点）。
    assert pending_indexes == [1]
    assert len(fills_windows) == 61
    assert len(set(fills_windows)) == 61
    assert history_cursors == [None, "9151", "9051"]


def test_reconcile_rotation_bounded_per_round_and_processes_later_intents(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """多个 UNKNOWN 意图：每轮意图预算与页预算有界；靠后的意图在后续轮次得到处理。"""
    conn = fx.conn
    created_at = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    ids: list[tuple[int, int, str]] = []
    for idx in range(3):
        cl_id = _client_order_id()
        order_id, intent_id, _ = fx.insert_order_intent(
            conn,
            contracts="3",
            planned_base_qty="0.003",
            state="UNKNOWN",
            order_status="SUBMITTED",
            client_order_id=cl_id,
        )
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE order_submit_intents
                SET created_at = %s,
                    updated_at = %s,
                    raw_last_response = %s::jsonb
                WHERE id = %s
                """,
                (
                    created_at,
                    created_at,
                    json.dumps(
                        {
                            "unknown_reason": "DISCONNECT",
                            "unknown_search_attempted": [],
                            "unknown_attempts": 0,
                        }
                    ),
                    intent_id,
                ),
            )
        conn.commit()
        ids.append((order_id, intent_id, cl_id))

    monkeypatch.setenv("TRADEPULSE_REAL_RECONCILE_INTENT_LIMIT", "1")
    monkeypatch.delenv("TRADEPULSE_UNKNOWN_SCAN_PAGE_BUDGET", raising=False)
    real_execution._reset_reconcile_rotation()
    now = created_at + timedelta(seconds=10)
    ordered = sorted(intent_id for _oid, intent_id, _cl in ids)

    def _attempts(intent_id: int) -> int:
        raw = _fetch_intent(conn, intent_id)["raw_last_response"] or {}
        return int(raw.get("unknown_attempts") or 0)

    advanced_round: list[list[int]] = []
    try:
        for _ in range(3):
            before_attempts = {iid: _attempts(iid) for iid in ordered}
            before = len(stack.fake.requests_seen)
            real_execution.reconcile_real_intents(conn, now=now)
            removed = len(stack.fake.requests_seen) - before
            assert removed == 3  # 1 意图 * (pending 1 + fills 1 + history 1) ≤ 4
            assert removed <= 4
            advanced = [
                iid for iid in ordered if _attempts(iid) > before_attempts[iid]
            ]
            advanced_round.append(advanced)
    finally:
        real_execution._reset_reconcile_rotation()

    # 轮转起点生效：每轮只处理 1 个意图，依次为 id 最小者、随后靠后的意图。
    assert advanced_round == [[ordered[0]], [ordered[1]], [ordered[2]]]


# ---------------------------------------------------------------------------
# 12. 第 23 轮：F-37 两阶段提交/人工处置与 F-35 唯一计量/history/延迟
# ---------------------------------------------------------------------------


def _fill_row_for_test(
    *,
    ord_id: str,
    cl_ord_id: str,
    trade_id: str,
    ts: int,
    fill_sz: str = "1",
    fill_px: str = "100000",
    fee: str = "0.03",
    side: str = "buy",
    pos_side: str = "long",
    fee_ccy: str = "USDT",
    inst_id: str = DEEPCOIN_INST,
) -> dict[str, Any]:
    return {
        "instType": "SWAP",
        "instId": inst_id,
        "tradeId": trade_id,
        "ordId": ord_id,
        "clOrdId": cl_ord_id,
        "billId": f"B-{trade_id}",
        "tag": "",
        "fillPx": fill_px,
        "fillSz": fill_sz,
        "side": side,
        "posSide": pos_side,
        "execType": "T",
        "feeCcy": fee_ccy,
        "fee": fee,
        "ts": int(ts),
    }


def _set_raw_unknown(
    conn,
    intent_id: int,
    raw: dict[str, Any],
    *,
    created_at: datetime | None = None,
    submit_started_at: datetime | None = None,
) -> None:
    with conn.cursor() as cur:
        if created_at is None and submit_started_at is None:
            cur.execute(
                "UPDATE order_submit_intents SET raw_last_response = %s::jsonb, "
                "updated_at = updated_at WHERE id = %s",
                (json.dumps(raw), intent_id),
            )
        else:
            cur.execute(
                """
                UPDATE order_submit_intents
                SET raw_last_response = %s::jsonb,
                    created_at = COALESCE(%s::timestamptz, created_at),
                    submit_started_at = COALESCE(%s::timestamptz, submit_started_at),
                    updated_at = updated_at
                WHERE id = %s
                """,
                (
                    json.dumps(raw),
                    created_at,
                    submit_started_at,
                    intent_id,
                ),
            )
    conn.commit()


def test_r23_prepared_commit_crash_before_start_converges_rejected_zero_post_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """mark_submitted + prepared 已提交、start/POST 前崩溃：重启 reconcile
    60s 后本地收敛 orders REJECTED/intent REJECTED (SUBMIT_NOT_STARTED)，0 POST。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    original_start = real_execution.db.mark_submit_started

    def crash_before_start(conn_, intent_id_):
        raise RuntimeError("simulated crash after prepared commit before start CAS")

    monkeypatch.setattr(real_execution.db, "mark_submit_started", crash_before_start)
    with pytest.raises(RuntimeError, match="simulated crash"):
        _claim_and_process(conn, order_id)
    conn.rollback()

    intent = _fetch_intent(conn, intent_id)
    order = _fetch_order(conn, order_id)
    assert intent["state"] == "SENDING"
    assert intent["submit_prepared_at"] is not None
    assert intent["submit_started_at"] is None
    assert intent["send_attempts"] == 1
    assert order["status"] == "SUBMITTED"
    assert _post_count(stack) == 0
    assert stack.fake.orders == {}
    prepared_at = intent["submit_prepared_at"]

    # 未满 60s：保持 SENDING，不发送、不拒绝。
    assert real_execution.reconcile_real_intents(
        conn, now=prepared_at + timedelta(seconds=30)
    ) == 0
    assert _fetch_intent(conn, intent_id)["state"] == "SENDING"

    # 模拟重启：新连接推进到 60s 之后，本地原子收敛。
    with db.connect() as conn2:
        assert real_execution.reconcile_real_intents(
            conn2, now=prepared_at + timedelta(seconds=61)
        ) == 1
        intent2 = _fetch_intent(conn2, intent_id)
        order2 = _fetch_order(conn2, order_id)
        assert intent2["state"] == "REJECTED"
        assert intent2["last_reason"] == "SUBMIT_NOT_STARTED"
        assert intent2["last_detail"]
        assert intent2["venue_order_id"] is None
        assert intent2["send_attempts"] == 1
        assert order2["status"] == "REJECTED"
        assert order2["reject_reason"] == "SUBMIT_NOT_STARTED"
        assert _post_count(stack) == 0
        assert stack.fake.orders == {}
        assert real_execution.reconcile_real_intents(
            conn2, now=prepared_at + timedelta(seconds=120)
        ) == 0
        # 迟到的 sender 即使现在尝试 start CAS 也失败（已 REJECTED），不会 POST。
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(real_execution.db, "mark_submit_started", original_start)
            assert db.mark_submit_started(conn2, intent_id) is False
        conn2.rollback()
        assert _post_count(stack) == 0
        assert stack.fake.orders == {}


def test_r23_start_crash_before_post_escalates_manual_review_and_not_submitted_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """submit_started CAS 已提交、POST 前崩溃：UNKNOWN + started_at，0 POST；
    期限后 MANUAL_REVIEW（订单仍 SUBMITTED、证据含 clOrdId/scan），人工
    not_submitted 后 REJECTED/REJECTED，总 POST 恰好 0。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)

    def crash_before_post(*args, **kwargs):
        raise RuntimeError("simulated crash after submit_started commit before POST")

    monkeypatch.setattr(real_execution, "_place_once", crash_before_post)
    with pytest.raises(RuntimeError, match="simulated crash"):
        _claim_and_process(conn, order_id)
    conn.rollback()

    intent = _fetch_intent(conn, intent_id)
    order = _fetch_order(conn, order_id)
    assert intent["state"] == "UNKNOWN"
    assert intent["submit_prepared_at"] is not None
    assert intent["submit_started_at"] is not None
    assert intent["last_reason"] == "SUBMIT_IN_FLIGHT"
    assert intent["send_attempts"] == 1
    assert order["status"] == "SUBMITTED"
    assert _post_count(stack) == 0
    assert stack.fake.orders == {}
    started_at = intent["submit_started_at"]

    monkeypatch.setenv("TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC", "60")
    with db.connect() as conn2:
        assert real_execution.reconcile_real_intents(
            conn2, now=started_at + timedelta(seconds=61)
        ) == 1
        intent2 = _fetch_intent(conn2, intent_id)
        order2 = _fetch_order(conn2, order_id)
        assert intent2["state"] == "MANUAL_REVIEW"
        assert intent2["last_reason"] == "SUBMIT_UNCERTAIN_MANUAL_REVIEW"
        assert order2["status"] == "SUBMITTED"
        raw = intent2["raw_last_response"]
        review = raw["manual_review"]
        assert review["reason"] == "SUBMIT_UNCERTAIN"
        assert review["clOrdId"] == cl_id
        assert review["instId"] == DEEPCOIN_INST
        assert review["submit_started_at"] is not None
        assert review["send_attempts"] == 1
        assert review["exchange_match_found"] is False
        assert review["next_actions"] == [
            "verify_exchange_order_by_cl_ord_id",
            "resolve_manual_review_intent(decision='not_submitted')",
            "resolve_manual_review_intent(decision='bind', venue_order_id=...)",
        ]
        scan = review["unknown_scan"]
        assert scan["stage"] == "pending"
        assert "windows" in scan and "history" in scan
        assert scan["rows_scanned"] == 0
        assert scan["read_failures"] == 0
        assert "last_read_failure" in scan

        # MANUAL_REVIEW 不被自动对账带出/再处理。
        listed_ids = {
            int(row["id"]) for row in db.list_reconcile_intents(conn2, limit=100)
        }
        assert intent_id not in listed_ids
        before_requests = len(stack.fake.requests_seen)
        assert real_execution.reconcile_real_intents(
            conn2, now=started_at + timedelta(seconds=120)
        ) == 0
        assert len(stack.fake.requests_seen) == before_requests
        assert _fetch_intent(conn2, intent_id)["state"] == "MANUAL_REVIEW"

        # 确定性人工动作：not_submitted -> REJECTED/REJECTED，0 POST。
        assert (
            real_execution.resolve_manual_review_intent(
                conn2,
                intent_id,
                decision="not_submitted",
                detail="operator verified no order on exchange",
            )
            == "REJECTED"
        )
        intent3 = _fetch_intent(conn2, intent_id)
        order3 = _fetch_order(conn2, order_id)
        assert intent3["state"] == "REJECTED"
        assert intent3["last_reason"] == "MANUAL_REVIEW_NOT_SUBMITTED"
        assert intent3["last_detail"] == "operator verified no order on exchange"
        assert intent3["venue_order_id"] is None
        assert order3["status"] == "REJECTED"
        assert order3["reject_reason"] == "MANUAL_REVIEW_NOT_SUBMITTED"
        assert intent3["send_attempts"] == 1
        assert _post_count(stack) == 0
        assert stack.fake.orders == {}
        assert real_execution.reconcile_real_intents(
            conn2, now=started_at + timedelta(seconds=180)
        ) == 0


def test_r23_post_timeout_accepted_then_filled_recovers_once_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """POST 丢响应但交易所已受理并成交：UNKNOWN 只读 fills 恢复绑定 ordId，
    订单/意图 FILLED、账务一致、总 POST 1、成交不重复。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    stack.fake.set_order_behavior("timeout", cl_id)
    stack.fake.timeout_hold_sec = 0.3
    monkeypatch.setattr(real_execution, "HTTP_TIMEOUT_SEC", 0.1)
    _claim_and_process(conn, order_id)

    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "UNKNOWN"
    assert intent["submit_started_at"] is not None
    assert intent["send_attempts"] == 1
    assert _post_count(stack) == 1
    assert len(stack.fake.orders) == 1
    assert _fetch_order(conn, order_id)["status"] == "SUBMITTED"

    # 交易所已受理并全部成交（响应丢失后成交）。
    stack.fake.fill_order(cl_id, 3, "100000", "0.09")
    with db.connect() as conn2:
        assert real_execution.reconcile_real_intents(conn2) >= 1
        recovered = _fetch_intent(conn2, intent_id)
        assert recovered["state"] == "FILLED"
        assert recovered["venue_order_id"] is not None
        assert D(str(recovered["filled_contracts"])) == D("3")
        assert recovered["send_attempts"] == 1
        order = _fetch_order(conn2, order_id)
        assert order["status"] == "FILLED"
        assert order["venue_order_id"] == recovered["venue_order_id"]
        fills = _fills(conn2, order_id)
        assert len(fills) == 1
        assert fills[0]["contracts"] == D("3")
        assert len(_positions(conn2, fx.account_id)) == 1
        assert _positions(conn2, fx.account_id)[0]["quantity"] == D("0.003")
        assert _positions(conn2, fx.account_id)[0]["margin"] == D("60")
        assert _cash(conn2, fx.account_id) == D("939.91")
        # 再次对账不重复入账、不重复 POST。
        real_execution.reconcile_real_intents(conn2)
        assert len(_fills(conn2, order_id)) == 1
        assert _post_count(stack) == 1
        assert _fetch_intent(conn2, intent_id)["state"] == "FILLED"


def test_r23_post_disconnect_unaccepted_manual_review_blocks_new_open_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """POST 丢响应且交易所未受理：UNKNOWN -> 期限后 MANUAL_REVIEW -> 人工
    not_submitted 后 REJECTED/REJECTED，总 POST 恰好 1；MANUAL_REVIEW 阻挡新开仓。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    stack.fake.set_order_behavior("disconnect", cl_id)
    _claim_and_process(conn, order_id)

    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "UNKNOWN"
    assert intent["submit_started_at"] is not None
    assert intent["send_attempts"] == 1
    assert stack.fake.orders == {}
    assert _post_count(stack) == 1
    started_at = intent["submit_started_at"]

    monkeypatch.setenv("TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC", "60")
    with db.connect() as conn2:
        assert real_execution.reconcile_real_intents(
            conn2, now=started_at + timedelta(seconds=61)
        ) == 1
        manual = _fetch_intent(conn2, intent_id)
        assert manual["state"] == "MANUAL_REVIEW"
        assert manual["raw_last_response"]["manual_review"]["reason"] == "SUBMIT_UNCERTAIN"
        assert _fetch_order(conn2, order_id)["status"] == "SUBMITTED"
        assert _post_count(stack) == 1
        # 截止期限在扫描前触发：没有新的交易所读取请求。
        assert all(
            not (item["method"] == "GET" and item["path"] == "/deepcoin/trade/fills")
            for item in stack.fake.requests_seen
        )

        # 同账户/同合约/同交易的新开仓意图被 MANUAL_REVIEW 阻挡，零新增 POST。
        new_order_id, new_intent_id, _ = fx.insert_order_intent(conn2)
        _claim_and_process(conn2, new_order_id)
        new_order = _fetch_order(conn2, new_order_id)
        new_intent = _fetch_intent(conn2, new_intent_id)
        assert new_order["status"] == "REJECTED"
        assert new_order["reject_reason"] == "UNKNOWN_ORDER_PENDING"
        assert new_intent["state"] == "REJECTED"
        assert new_intent["last_reason"] == "UNKNOWN_ORDER_PENDING"
        assert _post_count(stack) == 1

        # MANUAL_REVIEW 仍在，人工确认未提交后闭环。
        assert (
            real_execution.resolve_manual_review_intent(
                conn2, intent_id, decision="not_submitted"
            )
            == "REJECTED"
        )
        final = _fetch_intent(conn2, intent_id)
        order = _fetch_order(conn2, order_id)
        assert final["state"] == "REJECTED"
        assert final["last_reason"] == "MANUAL_REVIEW_NOT_SUBMITTED"
        assert order["status"] == "REJECTED"
        assert order["reject_reason"] == "MANUAL_REVIEW_NOT_SUBMITTED"
        assert final["send_attempts"] == 1
        assert _post_count(stack) == 1
        assert stack.fake.orders == {}


def test_r23_accepted_crash_before_persist_recovers_via_scan_once_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """收到 Accepted 后、持久化前崩溃：状态 UNKNOWN + started_at；重启后
    只读扫描绑定 ordId -> OPEN -> 成交 FILLED，总 POST 1、成交不重复。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)

    def crash_before_persist(conn_, order_id_, intent_id_, result):
        raise RuntimeError("simulated crash after Accepted before persist")

    monkeypatch.setattr(
        real_execution, "_persist_place_result", crash_before_persist
    )
    with pytest.raises(RuntimeError, match="simulated crash"):
        _claim_and_process(conn, order_id)
    conn.rollback()

    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "UNKNOWN"
    assert intent["venue_order_id"] is None
    assert intent["submit_started_at"] is not None
    assert intent["send_attempts"] == 1
    assert _post_count(stack) == 1
    assert len(stack.fake.orders) == 1
    exchange_ord_id = next(iter(stack.fake.orders))
    assert _fetch_order(conn, order_id)["status"] == "SUBMITTED"

    with db.connect() as conn2:
        assert real_execution.reconcile_real_intents(conn2) >= 1
        recovered = _fetch_intent(conn2, intent_id)
        assert recovered["state"] == "OPEN"
        assert recovered["venue_order_id"] == exchange_ord_id
        assert recovered["send_attempts"] == 1
        assert _fetch_order(conn2, order_id)["venue_order_id"] == exchange_ord_id
        assert _post_count(stack) == 1

        stack.fake.fill_order(cl_id, 3, "100000", "0.09")
        real_execution.reconcile_real_intents(conn2)
        final = _fetch_intent(conn2, intent_id)
        assert final["state"] == "FILLED"
        assert D(str(final["filled_contracts"])) == D("3")
        assert _fetch_order(conn2, order_id)["status"] == "FILLED"
        assert len(_fills(conn2, order_id)) == 1
        assert _post_count(stack) == 1
        # 再次对账不重复入账/不重发。
        real_execution.reconcile_real_intents(conn2)
        assert len(_fills(conn2, order_id)) == 1
        assert _post_count(stack) == 1


def test_r23_accepted_crash_after_persist_syncs_fill_once_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """收到 Accepted 且已持久化 OPEN 后崩溃：重启按既有 OPEN 同步成交，
    无重复 POST/成交。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    original_persist = real_execution._persist_place_result

    def persist_then_crash(conn_, order_id_, intent_id_, result):
        original_persist(conn_, order_id_, intent_id_, result)
        raise RuntimeError("simulated crash after Accepted persisted")

    monkeypatch.setattr(real_execution, "_persist_place_result", persist_then_crash)
    with pytest.raises(RuntimeError, match="simulated crash"):
        _claim_and_process(conn, order_id)
    conn.rollback()

    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "OPEN"
    assert intent["venue_order_id"] is not None
    assert intent["submit_started_at"] is not None
    assert intent["send_attempts"] == 1
    assert _post_count(stack) == 1
    order = _fetch_order(conn, order_id)
    assert order["status"] == "SUBMITTED"
    assert order["venue_order_id"] == intent["venue_order_id"]

    stack.fake.fill_order(cl_id, 3, "100000", "0.09")
    with db.connect() as conn2:
        real_execution.reconcile_real_intents(conn2)
        final = _fetch_intent(conn2, intent_id)
        assert final["state"] == "FILLED"
        assert D(str(final["filled_contracts"])) == D("3")
        assert _fetch_order(conn2, order_id)["status"] == "FILLED"
        assert len(_fills(conn2, order_id)) == 1
        assert final["send_attempts"] == 1
        assert _post_count(stack) == 1
        real_execution.reconcile_real_intents(conn2)
        assert len(_fills(conn2, order_id)) == 1
        assert _post_count(stack) == 1


def test_r23_manual_review_bind_success_reconcile_fills_no_new_post_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """MANUAL_REVIEW 人工 bind：校验交易所订单身份后绑 ordId -> OPEN，
    后续 reconcile 吸收成交到 FILLED，零新增 POST。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(conn)
    stack.fake.set_order_behavior("timeout", cl_id)
    stack.fake.timeout_hold_sec = 0.3
    monkeypatch.setattr(real_execution, "HTTP_TIMEOUT_SEC", 0.1)
    _claim_and_process(conn, order_id)
    assert _post_count(stack) == 1
    exchange_order = next(iter(stack.fake.orders.values()))
    exchange_ord_id = str(exchange_order["ordId"])
    started_at = _fetch_intent(conn, intent_id)["submit_started_at"]

    monkeypatch.setenv("TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC", "60")
    with db.connect() as conn2:
        assert real_execution.reconcile_real_intents(
            conn2, now=started_at + timedelta(seconds=61)
        ) == 1
        manual = _fetch_intent(conn2, intent_id)
        assert manual["state"] == "MANUAL_REVIEW"
        assert manual["venue_order_id"] is None
        assert _fetch_order(conn2, order_id)["status"] == "SUBMITTED"

        assert (
            real_execution.resolve_manual_review_intent(
                conn2,
                intent_id,
                decision="bind",
                venue_order_id=exchange_ord_id,
            )
            == "OPEN"
        )
        bound = _fetch_intent(conn2, intent_id)
        order = _fetch_order(conn2, order_id)
        assert bound["state"] == "OPEN"
        assert bound["venue_order_id"] == exchange_ord_id
        assert bound["last_reason"] is None
        assert bound["last_detail"] is None
        assert order["venue_order_id"] == exchange_ord_id
        assert order["venue"] == "DEEPCOIN"
        assert order["status"] == "SUBMITTED"
        assert _post_count(stack) == 1

        # 后续正常 reconcile 吸收成交到终态，不重发 POST、不重复入账。
        stack.fake.fill_order(cl_id, 3, "100000", "0.09")
        real_execution.reconcile_real_intents(conn2)
        final = _fetch_intent(conn2, intent_id)
        assert final["state"] == "FILLED"
        assert D(str(final["filled_contracts"])) == D("3")
        assert _fetch_order(conn2, order_id)["status"] == "FILLED"
        fills = _fills(conn2, order_id)
        assert len(fills) == 1
        assert fills[0]["contracts"] == D("3")
        assert _cash(conn2, fx.account_id) == D("939.91")
        assert _positions(conn2, fx.account_id)[0]["quantity"] == D("0.003")
        assert _post_count(stack) == 1
        assert final["send_attempts"] == 1


def test_r23_manual_review_actions_failures_conflicts_and_exclusion_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """人工处置失败路径：错误状态/参数/身份/读失败/唯一冲突；人工终态被
    reconcile 排除且阻挡新开仓。"""
    conn = fx.conn
    # 1) not_submitted 成功
    order1, intent1, cl1 = fx.insert_order_intent(
        conn, state="MANUAL_REVIEW", client_order_id=_client_order_id()
    )
    assert _fetch_order(conn, order1)["status"] == "SUBMITTED"
    # 2) 错状态（OPEN）
    order2, intent2, _ = fx.insert_order_intent(
        conn, state="OPEN", venue_order_id="EXIST-OPEN", client_order_id=_client_order_id()
    )
    # 3) 身份不匹配
    order3, intent3, cl3 = fx.insert_order_intent(
        conn, state="MANUAL_REVIEW", client_order_id=_client_order_id()
    )
    # 4) 读失败 / 无行
    order4, intent4, cl4 = fx.insert_order_intent(
        conn, state="MANUAL_REVIEW", client_order_id=_client_order_id()
    )
    # 5) 唯一冲突：另一个已绑定意图占用 ordId，当前 MANUAL_REVIEW 绑定同一 ordId
    conflict_ord = "UNIQUE-CONFLICT-ORD"
    order5a, intent5a, _ = fx.insert_order_intent(
        conn, state="OPEN", venue_order_id=conflict_ord, client_order_id=_client_order_id()
    )
    order5b, intent5b, cl5b = fx.insert_order_intent(
        conn, state="MANUAL_REVIEW", client_order_id=_client_order_id()
    )
    # 6) 已有成交不能 not_submitted
    order6, intent6, _ = fx.insert_order_intent(
        conn, state="MANUAL_REVIEW", client_order_id=_client_order_id()
    )
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE order_submit_intents SET filled_contracts = 1 WHERE id = %s",
            (intent6,),
        )
    conn.commit()

    # MANUAL_REVIEW 不被 list_reconcile_intents 带出，也不被 reconcile 自动处理。
    listed = {int(row["id"]) for row in db.list_reconcile_intents(conn, limit=200)}
    for mid in (intent1, intent3, intent4, intent5b, intent6):
        assert mid not in listed
    before_requests = len(stack.fake.requests_seen)
    real_execution.reconcile_real_intents(conn)
    # 只可能有 OPEN 的 order2 同步读取；MANUAL_REVIEW 行不产生请求。
    for item in stack.fake.requests_seen[before_requests:]:
        assert item["path"] not in (
            "/deepcoin/trade/v2/orders-pending",
            "/deepcoin/trade/fills",
            "/deepcoin/trade/orders-history",
        )

    # 错误 decision / 错误状态 / 缺 ordId -> ValueError
    with pytest.raises(ValueError):
        real_execution.resolve_manual_review_intent(
            conn, intent1, decision="whatever"
        )
    with pytest.raises(ValueError):
        real_execution.resolve_manual_review_intent(
            conn, intent2, decision="not_submitted"
        )
    with pytest.raises(ValueError):
        real_execution.resolve_manual_review_intent(
            conn, intent1, decision="bind"
        )
    # not_submitted 要求无绑定且无已入账成交
    with pytest.raises(ValueError):
        real_execution.resolve_manual_review_intent(
            conn, intent6, decision="not_submitted"
        )
    assert _fetch_intent(conn, intent6)["state"] == "MANUAL_REVIEW"

    # 交易所无该 ordId -> RuntimeError，状态不变
    with pytest.raises(RuntimeError):
        real_execution.resolve_manual_review_intent(
            conn, intent1, decision="bind", venue_order_id="NO-SUCH-ORD"
        )
    assert _fetch_intent(conn, intent1)["state"] == "MANUAL_REVIEW"
    assert _fetch_intent(conn, intent1)["venue_order_id"] is None

    # 身份不匹配：交易所返回同 ordId 但 clOrdId 不同
    wrong_row = _history_order_row(
        "IDENTITY-BAD",
        "TPWRONG000000000001",
        c_time=int(time.time() * 1000),
        state="live",
    )
    with stack.fake._lock:
        stack.fake.orders["IDENTITY-BAD"] = wrong_row
    with pytest.raises(RuntimeError):
        real_execution.resolve_manual_review_intent(
            conn, intent3, decision="bind", venue_order_id="IDENTITY-BAD"
        )
    assert _fetch_intent(conn, intent3)["state"] == "MANUAL_REVIEW"
    assert _fetch_intent(conn, intent3)["venue_order_id"] is None

    # get_order ReadFailed -> RuntimeError
    original_get_order = deepcoin.DeepcoinClient.get_order
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            deepcoin.DeepcoinClient,
            "get_order",
            lambda self, inst_id, ord_id: deepcoin.ReadFailed("TIMEOUT"),
        )
        with pytest.raises(RuntimeError):
            real_execution.resolve_manual_review_intent(
                conn, intent4, decision="bind", venue_order_id="ANY"
            )
    assert _fetch_intent(conn, intent4)["state"] == "MANUAL_REVIEW"
    assert deepcoin.DeepcoinClient.get_order is original_get_order

    # 唯一约束冲突：交易所返回合法身份但 ordId 已被另一意图占用
    conflict_row = _history_order_row(
        conflict_ord,
        cl5b,
        c_time=int(time.time() * 1000),
        state="live",
        contracts="3",
    )
    with stack.fake._lock:
        stack.fake.orders[conflict_ord] = conflict_row
    with pytest.raises(RuntimeError):
        real_execution.resolve_manual_review_intent(
            conn, intent5b, decision="bind", venue_order_id=conflict_ord
        )
    conn.rollback()
    assert _fetch_intent(conn, intent5b)["state"] == "MANUAL_REVIEW"
    assert _fetch_intent(conn, intent5b)["venue_order_id"] is None
    assert _fetch_order(conn, order5b)["venue_order_id"] is None

    # 人工 not_submitted 成功闭环
    assert (
        real_execution.resolve_manual_review_intent(
            conn, intent1, decision="not_submitted", detail="manual checked"
        )
        == "REJECTED"
    )
    assert _fetch_intent(conn, intent1)["state"] == "REJECTED"
    assert _fetch_intent(conn, intent1)["last_reason"] == "MANUAL_REVIEW_NOT_SUBMITTED"
    assert _fetch_order(conn, order1)["status"] == "REJECTED"
    assert _post_count(stack) == 0

    # MANUAL_REVIEW 阻挡新开仓：同任务待核对 -> UNKNOWN_ORDER_PENDING；
    # 其它任务看到同账户/同合约占用 -> D3_TRADE_OCCUPIED。
    assert (
        db.real_intent_conflict(
            conn,
            account_id=fx.account_id,
            inst_id=DEEPCOIN_INST,
            trade_task_id=fx.trade_task_id,
            exclude_intent_id=intent3,
        )
        == "UNKNOWN_ORDER_PENDING"
    )
    assert (
        db.real_intent_conflict(
            conn,
            account_id=fx.account_id,
            inst_id=DEEPCOIN_INST,
            trade_task_id=fx.trade_task_id + 1000,
            exclude_intent_id=intent3,
        )
        == "D3_TRADE_OCCUPIED"
    )
    assert _post_count(stack) == 0


def test_r23_legacy_scan_version_resets_rows_scanned_and_recovers_pg(
    fx: _Fixture, stack: _Stack
):
    """旧持久化 scan（无 scan_version、rows_scanned=100001）不应再误触
    PAGINATION_INCOMPLETE；清零计数后继续扫描并在 history 找到目标。"""
    conn = fx.conn
    created_at = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    now = created_at + timedelta(seconds=10)
    created_ms = int(created_at.timestamp() * 1000)
    now_ms = int(now.timestamp() * 1000)
    cl_id = _client_order_id()
    order_id, intent_id, _ = fx.insert_order_intent(
        conn,
        state="UNKNOWN",
        order_status="SUBMITTED",
        client_order_id=cl_id,
    )
    _set_raw_unknown(
        conn,
        intent_id,
        {
            "unknown_reason": "DISCONNECT",
            "unknown_search_attempted": [],
            "unknown_attempts": 0,
            "unknown_scan": {
                "stage": "fills",
                "fills_windows": [[created_ms, now_ms]],
                "history_after": None,
                "history_pages": 0,
                "rows_scanned": 100001,
                "read_failures": 0,
            },
        },
        created_at=created_at,
    )
    target_ord = "LEGACY-TARGET"
    with stack.fake._lock:
        stack.fake.orders[target_ord] = _history_order_row(
            target_ord,
            cl_id,
            c_time=now_ms - 1000,
            state="canceled",
            contracts="3",
        )
        stack.fake.orders_by_cl[cl_id] = target_ord
    real_execution._reset_reconcile_rotation()
    assert real_execution.reconcile_real_intents(conn, now=now) == 1
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "CANCELED"
    assert intent["venue_order_id"] == target_ord
    assert _fetch_order(conn, order_id)["status"] == "CANCELLED"
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/fills") == 1
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/orders-history") == 1
    assert _post_count(stack) == 0


def test_r23_duplicate_parent_fills_not_counted_toward_limit_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """满页父窗重复行不计 rows_scanned；叶子唯一 tradeId 才计数，不误报
    PAGINATION_INCOMPLETE。"""
    conn = fx.conn
    created_at = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    now = created_at + timedelta(seconds=10)
    created_ms = int(created_at.timestamp() * 1000)
    now_ms = int(now.timestamp() * 1000)
    mid = (created_ms + now_ms) // 2
    cl_id = _client_order_id()
    order_id, intent_id, _ = fx.insert_order_intent(
        conn,
        state="UNKNOWN",
        order_status="SUBMITTED",
        client_order_id=cl_id,
    )
    _set_raw_unknown(
        conn,
        intent_id,
        {
            "unknown_reason": "DISCONNECT",
            "unknown_search_attempted": [],
            "unknown_attempts": 0,
        },
        created_at=created_at,
    )
    # 150 行：左 75 + 右 75，仅 3 个重复 tradeId；旧实现父页计 100 > 25 失败。
    fills: list[dict[str, Any]] = []
    for i in range(75):
        fills.append(
            _fill_row_for_test(
                ord_id=f"dup-left-{i}",
                cl_ord_id=f"TPOTHER{i:018d}"[:20],
                trade_id=f"dup-{i % 3}",
                ts=created_ms + 1 + i * 50,
            )
        )
    for i in range(75):
        fills.append(
            _fill_row_for_test(
                ord_id=f"dup-right-{i}",
                cl_ord_id=f"TPOTHERR{i:017d}"[:20],
                trade_id=f"dup-{i % 3}",
                ts=mid + 1 + i * 50,
            )
        )
    with stack.fake._lock:
        stack.fake.fills.extend(fills)
    monkeypatch.setattr(deepcoin, "MAX_FILL_ROWS", 25)
    monkeypatch.setenv("TRADEPULSE_UNKNOWN_SCAN_PAGE_BUDGET", "10")
    saved_scans: list[dict[str, Any]] = []
    original_save = real_execution._save_unknown_scan

    def spy_save(conn_, intent_, raw_, scan_):
        saved_scans.append(json.loads(json.dumps(scan_)))
        return original_save(conn_, intent_, raw_, scan_)

    monkeypatch.setattr(real_execution, "_save_unknown_scan", spy_save)
    real_execution._reset_reconcile_rotation()
    real_execution.reconcile_real_intents(conn, now=now)
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "UNKNOWN"
    raw = intent["raw_last_response"]
    assert raw["unknown_attempts"] == 1
    assert "unknown_scan" not in raw
    assert saved_scans, "fills scan should persist progress"
    assert max(scan["rows_scanned"] for scan in saved_scans) == 6  # 每叶 3 个唯一 tradeId
    assert all(scan["scan_version"] == 2 for scan in saved_scans)
    # 父页 1 + 2 叶子 + pending 1 + history 1 = 5 页请求，无 PAGINATION_INCOMPLETE。
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/fills") == 3
    assert _post_count(stack) == 0


def test_r23_fills_cross_page_boundary_both_target_fills_booked_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """跨页/跨窗边界 ts=mid 与 ts=mid+1 的目标成交都不丢不重，最终 FILLED。"""
    conn = fx.conn
    created_at = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    now = created_at + timedelta(seconds=10)
    created_ms = int(created_at.timestamp() * 1000)
    now_ms = int(now.timestamp() * 1000)
    mid = (created_ms + now_ms) // 2
    cl_id = _client_order_id()
    order_id, intent_id, _ = fx.insert_order_intent(
        conn,
        contracts="2",
        planned_base_qty="0.002",
        state="UNKNOWN",
        order_status="SUBMITTED",
        client_order_id=cl_id,
    )
    _set_raw_unknown(
        conn,
        intent_id,
        {
            "unknown_reason": "DISCONNECT",
            "unknown_search_attempted": [],
            "unknown_attempts": 0,
        },
        created_at=created_at,
    )
    target_ord = "BOUNDARY-ORD"
    exchange_order = _history_order_row(
        target_ord,
        cl_id,
        c_time=mid,
        state="filled",
        contracts="2",
    )
    fills: list[dict[str, Any]] = []
    # 120 条其它成交全部位于 mid 之前，使根页前 100 行看不到目标；
    # 目标成交恰好位于 mid 与 mid+1 两个相邻时间窗边界。
    for i in range(120):
        fills.append(
            _fill_row_for_test(
                ord_id=f"bother-{i}",
                cl_ord_id=f"TPBO{i:018d}"[:20],
                trade_id=f"bother-{i}",
                ts=created_ms + 1 + i * 20,
            )
        )
    fills.append(
        _fill_row_for_test(
            ord_id=target_ord,
            cl_ord_id=cl_id,
            trade_id=f"{fx.suffix}-boundary-mid",
            ts=mid,
        )
    )
    fills.append(
        _fill_row_for_test(
            ord_id=target_ord,
            cl_ord_id=cl_id,
            trade_id=f"{fx.suffix}-boundary-mid1",
            ts=mid + 1,
        )
    )
    with stack.fake._lock:
        stack.fake.fills.extend(fills)
        stack.fake.orders[target_ord] = exchange_order
        stack.fake.orders_by_cl[cl_id] = target_ord
    monkeypatch.setenv("TRADEPULSE_UNKNOWN_SCAN_PAGE_BUDGET", "12")
    real_execution._reset_reconcile_rotation()
    real_execution.reconcile_real_intents(conn, now=now)
    intent = _fetch_intent(conn, intent_id)
    # 首轮命中叶子页（mid 边界）后绑定并可能只入账该页成交；后续同步补齐 mid+1。
    if intent["state"] != "FILLED":
        real_execution.reconcile_real_intents(conn, now=now)
        intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "FILLED"
    assert intent["venue_order_id"] == target_ord
    assert D(str(intent["filled_contracts"])) == D("2")
    order = _fetch_order(conn, order_id)
    assert order["status"] == "FILLED"
    assert order["venue_order_id"] == target_ord
    fills_booked = _fills(conn, order_id)
    assert {row["venue_trade_id"] for row in fills_booked} == {
        f"{fx.suffix}-boundary-mid",
        f"{fx.suffix}-boundary-mid1",
    }
    assert len(fills_booked) == 2
    assert all(row["contracts"] == D("1") for row in fills_booked)
    assert _post_count(stack) == 0


def test_r23_large_fills_budgeted_resumable_bounded_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """350 个唯一成交跨多页/窗口拆分：每轮 <=4 页、可续扫不重扫、唯一计数准确。"""
    conn = fx.conn
    created_at = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    now = created_at + timedelta(seconds=10)
    created_ms = int(created_at.timestamp() * 1000)
    now_ms = int(now.timestamp() * 1000)
    cl_id = _client_order_id()
    order_id, intent_id, _ = fx.insert_order_intent(
        conn,
        state="UNKNOWN",
        order_status="SUBMITTED",
        client_order_id=cl_id,
    )
    _set_raw_unknown(
        conn,
        intent_id,
        {
            "unknown_reason": "DISCONNECT",
            "unknown_search_attempted": [],
            "unknown_attempts": 0,
        },
        created_at=created_at,
    )
    span = max(1, (now_ms - created_ms - 2) // 400)
    fills = [
        _fill_row_for_test(
            ord_id=f"big-other-{i}",
            cl_ord_id=f"TPBIG{i:018d}"[:20],
            trade_id=f"{fx.suffix}-bigfill-{i}",
            ts=created_ms + 1 + i * span,
        )
        for i in range(350)
    ]
    with stack.fake._lock:
        stack.fake.fills.extend(fills)
    monkeypatch.delenv("TRADEPULSE_UNKNOWN_SCAN_PAGE_BUDGET", raising=False)
    saved_scans: list[dict[str, Any]] = []
    original_save = real_execution._save_unknown_scan

    def spy_save(conn_, intent_, raw_, scan_):
        saved_scans.append(json.loads(json.dumps(scan_)))
        return original_save(conn_, intent_, raw_, scan_)

    monkeypatch.setattr(real_execution, "_save_unknown_scan", spy_save)
    real_execution._reset_reconcile_rotation()
    per_round: list[int] = []
    rounds = 0
    while rounds < 30:
        before = len(stack.fake.requests_seen)
        real_execution.reconcile_real_intents(conn, now=now)
        rounds += 1
        per_round.append(len(stack.fake.requests_seen) - before)
        intent = _fetch_intent(conn, intent_id)
        raw = intent["raw_last_response"] or {}
        if raw.get("unknown_attempts") == 1:
            break
    intent = _fetch_intent(conn, intent_id)
    raw = intent["raw_last_response"]
    assert intent["state"] == "UNKNOWN"
    assert raw.get("unknown_attempts") == 1
    assert "unknown_scan" not in raw
    assert all(count <= 4 for count in per_round)
    assert max(per_round) == 4
    assert rounds >= 2
    assert max(scan["rows_scanned"] for scan in saved_scans) == 350
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/fills") >= 3
    assert _post_count(stack) == 0


@pytest.mark.parametrize("bad_kind", ["zero", "unparsable", "unsorted", "skew"])
def test_r23_history_bad_c_time_or_skew_continues_to_next_page_pg(
    fx: _Fixture, stack: _Stack, bad_kind
):
    """history 首屏 cTime 为 0/非数字/乱序/时钟偏差：早停已移除，cTime
    不决定停止，一律按 after 游标继续到下一页找到目标订单。"""
    conn = fx.conn
    created_at = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    now = created_at + timedelta(seconds=10)
    created_ms = int(created_at.timestamp() * 1000)
    cl_id = _client_order_id()
    order_id, intent_id, _ = fx.insert_order_intent(
        conn,
        state="UNKNOWN",
        order_status="SUBMITTED",
        client_order_id=cl_id,
    )
    _set_raw_unknown(
        conn,
        intent_id,
        {
            "unknown_reason": "DISCONNECT",
            "unknown_search_attempted": [],
            "unknown_attempts": 0,
        },
        created_at=created_at,
    )
    with stack.fake._lock:
        for idx in range(100):
            ord_id = str(2100 - idx)
            row = _history_order_row(
                ord_id,
                f"TPHIST{idx:018d}"[:20],
                c_time=created_ms - 1_000_000 - idx * 10,
                state="filled",
                contracts="3",
            )
            if bad_kind == "zero" and idx == 0:
                row["cTime"] = 0
            elif bad_kind == "unparsable" and idx == 0:
                row["cTime"] = "not-a-time"
            elif bad_kind == "unsorted" and idx == 0:
                row["cTime"] = created_ms - 1_000_000
            elif bad_kind == "unsorted" and idx == 1:
                row["cTime"] = created_ms - 500_000  # 比上一行更新（乱序）
            elif bad_kind == "skew":
                # 新→旧有序，但最老值仅在 created_at 前 ~100s（<300s 余量）
                row["cTime"] = created_ms - 100_000 - idx * 10
            stack.fake.orders[ord_id] = row
        target_ord = "1500"
        stack.fake.orders[target_ord] = _history_order_row(
            target_ord,
            cl_id,
            c_time=created_ms + 1,
            state="canceled",
            contracts="3",
        )
        stack.fake.orders_by_cl[cl_id] = target_ord
    real_execution._reset_reconcile_rotation()
    assert real_execution.reconcile_real_intents(conn, now=now) == 1
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "CANCELED"
    assert intent["venue_order_id"] == target_ord
    assert _fetch_order(conn, order_id)["status"] == "CANCELLED"
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/orders-history") == 2
    assert _post_count(stack) == 0


def test_r24_history_old_ordered_full_page_continues_and_recovers_target_pg(
    fx: _Fixture, stack: _Stack
):
    """第一页满页、旧且 cTime 新→旧有序的无关订单：不得早停，必须按
    after=第一页最后 ordId 请求第二页并绑定目标 1500（确定性回归 F-38）。"""
    conn = fx.conn
    created_at = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    now = created_at + timedelta(seconds=10)
    created_ms = int(created_at.timestamp() * 1000)
    cl_id = _client_order_id()
    order_id, intent_id, _ = fx.insert_order_intent(
        conn,
        state="UNKNOWN",
        order_status="SUBMITTED",
        client_order_id=cl_id,
    )
    _set_raw_unknown(
        conn,
        intent_id,
        {
            "unknown_reason": "DISCONNECT",
            "unknown_search_attempted": [],
            "unknown_attempts": 0,
        },
        created_at=created_at,
    )
    with stack.fake._lock:
        for idx in range(100):
            ord_id = str(2100 - idx)
            stack.fake.orders[ord_id] = _history_order_row(
                ord_id,
                f"TPHIST{idx:018d}"[:20],
                c_time=created_ms - 1_000_000 - idx * 10,
                state="filled",
                contracts="3",
            )
        stack.fake.orders["1500"] = _history_order_row(
            "1500",
            cl_id,
            c_time=created_ms + 1,
            state="canceled",
            contracts="3",
        )
        stack.fake.orders_by_cl[cl_id] = "1500"
    real_execution._reset_reconcile_rotation()
    assert real_execution.reconcile_real_intents(conn, now=now) == 1
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "CANCELED"
    assert intent["venue_order_id"] == "1500"
    order = _fetch_order(conn, order_id)
    assert order["status"] == "CANCELLED"
    assert order["venue_order_id"] == "1500"
    assert _count_requests(stack.fake, "GET", "/deepcoin/trade/orders-history") == 2
    assert _post_count(stack) == 0


def test_r23_unknown_read_failures_backoff_then_deadline_manual_review_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """持续 ReadFailed：退避阶梯有界；到人工处置期限即使退避未到期也先转
    MANUAL_REVIEW；人工 not_submitted 闭环。"""
    conn = fx.conn
    cl_id = _client_order_id()
    order_id, intent_id, _ = fx.insert_order_intent(
        conn,
        state="UNKNOWN",
        order_status="SUBMITTED",
        client_order_id=cl_id,
    )
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET created_at = NOW() - INTERVAL '10 seconds',
                submit_started_at = NOW() - INTERVAL '10 seconds',
                last_submitted_at = NOW() - INTERVAL '10 seconds',
                updated_at = NOW() - INTERVAL '10 seconds',
                raw_last_response = %s::jsonb
            WHERE id = %s
            """,
            (
                json.dumps(
                    {
                        "unknown_reason": "TIMEOUT",
                        "unknown_search_attempted": [],
                        "unknown_attempts": 0,
                    }
                ),
                intent_id,
            ),
        )
    conn.commit()
    base = _fetch_intent(conn, intent_id)["submit_started_at"]
    assert base is not None
    monkeypatch.setenv("TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC", "20")
    page_calls = {"n": 0}

    def always_fail(self, inst_id=None, index=1):
        page_calls["n"] += 1
        return deepcoin.ReadFailed("TIMEOUT")

    monkeypatch.setattr(deepcoin.DeepcoinClient, "pending_page", always_fail)
    real_execution._reset_reconcile_rotation()

    # 第 1 次失败：+5s -> next_retry +10s
    real_execution.reconcile_real_intents(conn, now=base + timedelta(seconds=5))
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "UNKNOWN"
    assert page_calls["n"] == 1
    scan = intent["raw_last_response"]["unknown_scan"]
    assert scan["read_failures"] == 1
    assert scan["last_read_failure"] == "TIMEOUT"
    assert intent["raw_last_response"]["unknown_next_retry_at"] == (
        deepcoin.iso_timestamp(base + timedelta(seconds=10))
    )

    # 退避未到期：零请求
    real_execution.reconcile_real_intents(conn, now=base + timedelta(seconds=8))
    assert page_calls["n"] == 1

    # 第 2 次失败：+11s -> next_retry +26s
    real_execution.reconcile_real_intents(conn, now=base + timedelta(seconds=11))
    intent = _fetch_intent(conn, intent_id)
    assert page_calls["n"] == 2
    scan = intent["raw_last_response"]["unknown_scan"]
    assert scan["read_failures"] == 2
    assert intent["raw_last_response"]["unknown_next_retry_at"] == (
        deepcoin.iso_timestamp(base + timedelta(seconds=26))
    )

    # +20s：达到期限 20s，且 +20s < next_retry(+26s)。期限优先，读失败计数不再增加。
    started = time.monotonic()
    assert real_execution.reconcile_real_intents(
        conn, now=base + timedelta(seconds=20)
    ) == 1
    elapsed = time.monotonic() - started
    intent = _fetch_intent(conn, intent_id)
    assert page_calls["n"] == 2  # 未再发起读请求
    assert intent["state"] == "MANUAL_REVIEW"
    assert intent["last_reason"] == "SUBMIT_UNCERTAIN_MANUAL_REVIEW"
    review = intent["raw_last_response"]["manual_review"]
    assert review["reason"] == "SUBMIT_UNCERTAIN"
    assert review["clOrdId"] == cl_id
    assert review["unknown_scan"]["read_failures"] == 2
    assert review["unknown_scan"]["last_read_failure"] == "TIMEOUT"
    assert review["exchange_match_found"] is False
    assert _fetch_order(conn, order_id)["status"] == "SUBMITTED"
    assert elapsed < 1.0
    assert (
        real_execution.resolve_manual_review_intent(
            conn, intent_id, decision="not_submitted"
        )
        == "REJECTED"
    )
    assert _fetch_intent(conn, intent_id)["state"] == "REJECTED"
    assert _fetch_order(conn, order_id)["status"] == "REJECTED"
    assert _post_count(stack) == 0


def test_r23_reconcile_round_latency_bounded_slow_full_pages_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """真实 DB + 慢满页客户端：单轮请求/耗时受 limit、页预算与时间预算约束；
    打印实测数字供验收记录。"""
    conn = fx.conn
    created_at = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    now = created_at + timedelta(seconds=10)
    intent_ids: list[int] = []
    for _ in range(5):
        oid, iid, _ = fx.insert_order_intent(
            conn,
            state="UNKNOWN",
            order_status="SUBMITTED",
            client_order_id=_client_order_id(),
        )
        _set_raw_unknown(
            conn,
            iid,
            {"unknown_reason": "TIMEOUT", "unknown_search_attempted": []},
            created_at=created_at,
        )
        intent_ids.append(iid)
    calls = {"n": 0}
    delay = 0.01

    def slow_pending(self, inst_id=None, index=1):
        calls["n"] += 1
        time.sleep(delay)
        rows = [
            {
                "ordId": f"p{index}-{i}",
                "clOrdId": f"OTHER{index}{i:012d}"[:20],
            }
            for i in range(deepcoin.PAGE_LIMIT)
        ]
        return deepcoin.PageResult(rows=rows, full=True)

    monkeypatch.setattr(deepcoin.DeepcoinClient, "pending_page", slow_pending)
    monkeypatch.delenv("TRADEPULSE_UNKNOWN_SCAN_PAGE_BUDGET", raising=False)
    real_execution._reset_reconcile_rotation()
    started = time.monotonic()
    real_execution.reconcile_real_intents(
        conn, limit=4, time_budget_sec=0.015, now=now
    )
    elapsed = time.monotonic() - started
    # 每意图 4 页 * 0.01s = 0.04s > 0.015s 预算 → 只开始 1 个意图。
    assert calls["n"] == 4
    assert elapsed >= delay * 4 * 0.8
    assert elapsed < 1.5
    assert real_execution._reconcile_cursor_id == min(intent_ids)
    # 第二轮预算充足：最多处理 limit=4 个意图，每意图 <=4 页。
    calls["n"] = 0
    started = time.monotonic()
    real_execution.reconcile_real_intents(
        conn, limit=4, time_budget_sec=10.0, now=now
    )
    elapsed2 = time.monotonic() - started
    assert calls["n"] <= 4 * 4
    assert elapsed2 < 2.0
    print(
        f"r23 reconcile latency (real PG): single-intent budget round="
        f"{elapsed:.4f}s calls=4; limit=4 round={elapsed2:.4f}s calls={calls['n']}"
    )
    real_execution._reset_reconcile_rotation()


# ---------------------------------------------------------------------------
# 13. 第 25 轮：F-34 桶级 advisory gate 与 F-40 BOOKING_HELD 条件 CAS
# ---------------------------------------------------------------------------


def _fixture_bucket_key(fx: _Fixture) -> tuple[int, int]:
    conn = fx.conn
    with conn.cursor() as cur:
        cur.execute(
            "SELECT strategy_id FROM trade_tasks WHERE id = %s",
            (fx.trade_task_id,),
        )
        row = cur.fetchone()
    assert row is not None
    conn.commit()
    return int(fx.account_id), int(row["strategy_id"])


def _fixture_allocation_id(fx: _Fixture) -> int:
    conn = fx.conn
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM strategy_allocations WHERE account_id = %s ORDER BY id LIMIT 1",
            (fx.account_id,),
        )
        row = cur.fetchone()
    assert row is not None
    conn.commit()
    return int(row["id"])


def _assert_waits_on_bucket_gate(
    fx: _Fixture,
    operation,
    *,
    gate_keys: list[tuple[int, int]] | None = None,
    while_blocked=None,
    timeout: float = 5.0,
):
    """持门阻塞：确定性证明操作在取得 advisory gate 前等待（非固定延时）。"""
    keys = gate_keys if gate_keys is not None else [_fixture_bucket_key(fx)]
    blocker = _pg_connect()
    worker = _pg_connect()
    started = threading.Event()
    done = threading.Event()
    outcome: dict[str, Any] = {}
    thread: threading.Thread | None = None
    try:
        with worker.cursor() as cur:
            cur.execute("SET statement_timeout = '15s'")
        worker.commit()
        worker_pid = _backend_pid(worker)
        held = db.lock_execution_buckets(blocker, keys)
        assert held == tuple(sorted(set(keys)))

        def run_operation() -> None:
            started.set()
            try:
                outcome["result"] = operation(worker)
            except BaseException as ex:  # noqa: BLE001
                outcome["error"] = ex
            finally:
                done.set()

        thread = threading.Thread(target=run_operation, daemon=True)
        thread.start()
        assert started.wait(timeout=5.0)
        _wait_for_pg_lock_wait(
            fx.conn,
            pid=worker_pid,
            query_like="%pg_advisory_xact_lock%",
            timeout=timeout,
        )
        assert not done.is_set()
        assert thread.is_alive()
        extra = (
            while_blocked(blocker, worker_pid)
            if while_blocked is not None
            else None
        )
        if not blocker.closed:
            blocker.rollback()
        assert done.wait(timeout=10.0)
        thread.join(timeout=5.0)
        assert not thread.is_alive()
        if "error" in outcome:
            raise outcome["error"]
        return outcome.get("result"), extra
    finally:
        if not blocker.closed:
            try:
                blocker.rollback()
            except Exception:  # noqa: BLE001
                pass
        if thread is not None:
            thread.join(timeout=5.0)
        for conn in (blocker, worker):
            if not conn.closed:
                try:
                    conn.rollback()
                except Exception:  # noqa: BLE001
                    pass
                conn.close()


def test_apply_perp_fill_gate_post_reread_uses_latest_position_pg(fx: _Fixture):
    """门先于 intent/account/order/position 行锁；等待门期间另一事务提交
    新持仓，释放门后必须重读最新持仓并累加保证金（新开+增仓数值断言）。"""
    conn = fx.conn
    bucket_key = _fixture_bucket_key(fx)
    bucket_id = _fixture_allocation_id(fx)
    task_strategy_id = bucket_key[1]
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn,
        contracts="3",
        planned_base_qty="0.003",
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id="ord-reread-pos",
    )
    fill = {
        "tradeId": f"{fx.suffix}-reread-pos",
        "ordId": "ord-reread-pos",
        "clOrdId": cl_id,
        "fillPx": "100000",
        "fillSz": "3",
        "feeCcy": "USDT",
        "fee": "0.09",
        "side": "buy",
        "posSide": "long",
        "instId": DEEPCOIN_INST,
    }

    def commit_competing_position(_blocker, _pid) -> None:
        # 与 worker 同桶的新持仓在 worker 等门期间提交；worker 无障碍写入说明
        # 它尚未持有 intent/account/order/position 业务行锁。
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO positions (
                    account_id, instrument_id, allocation_id, quantity,
                    avg_price, strategy_id, direction, leverage, margin,
                    trade_task_id
                ) VALUES (%s, %s, %s, 0.001, 100000, %s, 'LONG', 5, 20, %s)
                """,
                (
                    fx.account_id,
                    MARKET_INSTRUMENT,
                    bucket_id,
                    task_strategy_id,
                    fx.trade_task_id,
                ),
            )
        conn.commit()

    result, _ = _assert_waits_on_bucket_gate(
        fx,
        lambda worker: db.apply_perp_fill(worker, intent_id, fill),
        while_blocked=commit_competing_position,
    )
    assert result == "APPLIED"
    positions = _positions(conn, fx.account_id)
    assert len(positions) == 1
    assert positions[0]["quantity"] == D("0.004")
    assert positions[0]["margin"] == D("80")
    assert _cash(conn, fx.account_id) == D("939.91")
    assert len(_fills(conn, order_id)) == 1


def test_apply_perp_fill_gate_post_reread_close_removes_latest_margin_pg(
    fx: _Fixture,
):
    """CLOSE 成交在等门期间的持仓 margin 变化必须门后重读：按最新 margin
    释放并删除持仓（桶贡献移除）。"""
    conn = fx.conn
    bucket_key = _fixture_bucket_key(fx)
    bucket_id = _fixture_allocation_id(fx)
    task_strategy_id = bucket_key[1]
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn,
        direction="LONG",
        position_effect="CLOSE",
        contracts="3",
        planned_base_qty="0.003",
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id="ord-reread-close",
    )
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO positions (
                account_id, instrument_id, allocation_id, quantity, avg_price,
                strategy_id, direction, leverage, margin, trade_task_id
            ) VALUES (%s, %s, %s, 0.003, 100000, %s, 'LONG', 5, 60, %s)
            """,
            (
                fx.account_id,
                MARKET_INSTRUMENT,
                bucket_id,
                task_strategy_id,
                fx.trade_task_id,
            ),
        )
    conn.commit()
    fill = {
        "tradeId": f"{fx.suffix}-reread-close",
        "ordId": "ord-reread-close",
        "clOrdId": cl_id,
        "fillPx": "110000",
        "fillSz": "3",
        "feeCcy": "USDT",
        "fee": "0.099",
        "side": "sell",
        "posSide": "long",
        "instId": DEEPCOIN_INST,
    }

    def reduce_position(_blocker, _pid) -> None:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE positions SET margin = 30 WHERE account_id = %s AND instrument_id = %s",
                (fx.account_id, MARKET_INSTRUMENT),
            )
            assert cur.rowcount == 1
        conn.commit()

    result, _ = _assert_waits_on_bucket_gate(
        fx,
        lambda worker: db.apply_perp_fill(worker, intent_id, fill),
        while_blocked=reduce_position,
    )
    assert result == "APPLIED"
    assert _positions(conn, fx.account_id) == []
    assert _cash(conn, fx.account_id) == D("1059.901")
    intent = _fetch_intent(conn, intent_id)
    assert D(str(intent["realized_pnl"])) == D("30")
    assert D(str(intent["fee_total"])) == D("0.099")
    assert len(_fills(conn, order_id)) == 1


def test_apply_perp_fill_null_fallback_without_bucket_row_still_takes_gate_pg(
    fx: _Fixture,
):
    """任务 allocation_id 为 NULL 且桶行不存在时仍按 (account,strategy) 规范
    键取门，不凭空创建桶行。"""
    conn = fx.conn
    bucket_key = _fixture_bucket_key(fx)
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE trade_tasks SET allocation_id = NULL WHERE id = %s",
            (fx.trade_task_id,),
        )
    conn.commit()
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn,
        contracts="3",
        planned_base_qty="0.003",
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id="ord-nobucketrow",
    )
    with conn.cursor() as cur:
        cur.execute(
            "DELETE FROM strategy_allocations WHERE account_id = %s",
            (fx.account_id,),
        )
        cur.execute(
            "SELECT COUNT(*) AS n FROM strategy_allocations WHERE account_id = %s",
            (fx.account_id,),
        )
        assert int(cur.fetchone()["n"]) == 0
    conn.commit()
    fill = {
        "tradeId": f"{fx.suffix}-nobucketrow",
        "ordId": "ord-nobucketrow",
        "clOrdId": cl_id,
        "fillPx": "100000",
        "fillSz": "3",
        "feeCcy": "USDT",
        "fee": "0.09",
        "side": "buy",
        "posSide": "long",
        "instId": DEEPCOIN_INST,
    }
    result, _ = _assert_waits_on_bucket_gate(
        fx,
        lambda worker: db.apply_perp_fill(worker, intent_id, fill),
        gate_keys=[bucket_key],
    )
    assert result == "APPLIED"
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM strategy_allocations WHERE account_id = %s",
            (fx.account_id,),
        )
        assert int(cur.fetchone()["n"]) == 0
    conn.commit()
    positions = _positions(conn, fx.account_id)
    assert len(positions) == 1
    assert positions[0]["allocation_id"] is None
    assert positions[0]["trade_task_id"] == fx.trade_task_id
    assert positions[0]["margin"] == D("60")
    assert len(_fills(conn, order_id)) == 1


def test_apply_perp_fill_multi_bucket_keys_sorted_and_gated_pg(fx: _Fixture):
    """任务显式 allocation 指向与任务身份键不同的桶，且意图显式 allocation
    另指第三个桶时：身份键 + 全部显式桶键都纳入、去重并按 (account, strategy)
    全序取门。"""
    conn = fx.conn
    task1_key = _fixture_bucket_key(fx)
    bucket1 = _fixture_allocation_id(fx)
    new_buckets: list[tuple[int, int]] = []
    for _ in range(2):
        extra_task_id = fx.add_trade_task(conn)
        with conn.cursor() as cur:
            cur.execute(
                "SELECT strategy_id FROM trade_tasks WHERE id = %s",
                (extra_task_id,),
            )
            strategy_id = int(cur.fetchone()["strategy_id"])
            cur.execute(
                "SELECT id FROM strategy_allocations WHERE account_id = %s AND strategy_id = %s",
                (fx.account_id, strategy_id),
            )
            allocation_id = int(cur.fetchone()["id"])
        conn.commit()
        new_buckets.append((strategy_id, allocation_id))
    (strategy2, bucket2), (strategy3, bucket3) = new_buckets
    assert len({bucket1, bucket2, bucket3}) == 3
    # 任务自身显式 allocation 指向同账户另一策略桶 bucket2（与任务身份键
    # strategy1 不同），证明身份键不会因为有任务显式桶而被省略。
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE trade_tasks SET allocation_id = %s WHERE id = %s",
            (bucket2, fx.trade_task_id),
        )
    conn.commit()
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn,
        contracts="3",
        planned_base_qty="0.003",
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id="ord-multikey",
    )
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE order_submit_intents SET allocation_id = %s WHERE id = %s",
            (bucket3, intent_id),
        )
    conn.commit()
    expected_keys = tuple(
        sorted(
            {
                task1_key,
                (int(fx.account_id), strategy2),
                (int(fx.account_id), strategy3),
            }
        )
    )
    assert len(expected_keys) == 3
    assert task1_key in expected_keys
    assert (int(fx.account_id), strategy2) in expected_keys
    assert (int(fx.account_id), strategy3) in expected_keys
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, account_id, allocation_id, trade_task_id
            FROM order_submit_intents WHERE id = %s
            """,
            (intent_id,),
        )
        intent_row = dict(cur.fetchone())
    assert intent_row["allocation_id"] == bucket3
    assert db.resolve_intent_bucket_keys(conn, intent_row) == expected_keys
    conn.commit()
    probe_conn = _pg_connect()
    try:
        assert (
            db.lock_execution_buckets(
                probe_conn, list(reversed(expected_keys))
            )
            == expected_keys
        )
        probe_conn.rollback()
    finally:
        if not probe_conn.closed:
            probe_conn.rollback()
            probe_conn.close()
    fill = {
        "tradeId": f"{fx.suffix}-multikey",
        "ordId": "ord-multikey",
        "clOrdId": cl_id,
        "fillPx": "100000",
        "fillSz": "3",
        "feeCcy": "USDT",
        "fee": "0.09",
        "side": "buy",
        "posSide": "long",
        "instId": DEEPCOIN_INST,
    }
    # 只持最大键：worker 必须先取得较小键再等待大键，最终三键齐全。
    result, _ = _assert_waits_on_bucket_gate(
        fx,
        lambda worker: db.apply_perp_fill(worker, intent_id, fill),
        gate_keys=[expected_keys[-1]],
    )
    assert result == "APPLIED"
    positions = _positions(conn, fx.account_id)
    assert len(positions) == 1
    assert positions[0]["allocation_id"] == bucket3
    assert positions[0]["margin"] == D("60")
    assert len(_fills(conn, order_id)) == 1


def test_resolve_intent_bucket_keys_fails_closed_for_missing_or_cross_account_allocation_pg(
    fx: _Fixture,
):
    """显式 allocation 行不存在或跨账户归属不一致时解析/取门均失败关闭。"""
    conn = fx.conn
    with conn.cursor() as cur:
        cur.execute(
            "SELECT allocation_id FROM trade_tasks WHERE id = %s",
            (fx.trade_task_id,),
        )
        original_task_allocation = int(cur.fetchone()["allocation_id"])
    conn.commit()
    _order_id, intent_id, _cl_id = fx.insert_order_intent(
        conn,
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id="ord-fail-closed",
    )

    # 1) 显式 allocation 行不存在。
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE order_submit_intents SET allocation_id = %s WHERE id = %s",
            (999_999_999_999, intent_id),
        )
    conn.commit()
    with pytest.raises(
        db.BucketGateError, match="not found in strategy_allocations"
    ):
        db.resolve_intent_bucket_keys(conn, intent_id)
    conn.rollback()
    with pytest.raises(
        db.BucketGateError, match="not found in strategy_allocations"
    ):
        db.acquire_intent_bucket_gate(conn, intent_id)
    conn.rollback()

    other_account_id: int | None = None
    other_strategy_id: int | None = None
    other_allocation_id: int | None = None
    try:
        # 2) 跨账户显式桶：意图/任务账户为 fx.account_id，桶行属于另一账户。
        with conn.cursor() as cur:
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
                (str(uuid.uuid4()), fx.user_id),
            )
            other_account_id = int(cur.fetchone()["id"])
            cur.execute(
                """
                INSERT INTO strategies (
                    public_id, user_id, name, asset_class, instrument_id, interval,
                    status, created_at, updated_at
                ) VALUES (
                    %s::uuid, %s, %s, 'CRYPTO', %s, '1h', 'ACTIVE', NOW(), NOW()
                )
                RETURNING id
                """,
                (
                    str(uuid.uuid4()),
                    fx.user_id,
                    f"r25-other-strategy-{fx.suffix}-{uuid.uuid4().hex[:8]}",
                    MARKET_INSTRUMENT,
                ),
            )
            other_strategy_id = int(cur.fetchone()["id"])
            cur.execute(
                """
                INSERT INTO strategy_allocations (
                    public_id, user_id, account_id, strategy_id,
                    allocated_amount, status, origin
                ) VALUES (
                    %s::uuid, %s, %s, %s, 1000, 'ACTIVE', 'MANUAL'
                )
                RETURNING id
                """,
                (
                    str(uuid.uuid4()),
                    fx.user_id,
                    other_account_id,
                    other_strategy_id,
                ),
            )
            other_allocation_id = int(cur.fetchone()["id"])
            cur.execute(
                "UPDATE order_submit_intents SET allocation_id = %s WHERE id = %s",
                (other_allocation_id, intent_id),
            )
        conn.commit()

        with pytest.raises(db.BucketGateError, match="belongs to account"):
            db.resolve_intent_bucket_keys(conn, intent_id)
        conn.rollback()
        with pytest.raises(db.BucketGateError, match="belongs to account"):
            db.acquire_intent_bucket_gate(conn, intent_id)
        conn.rollback()

        # 3) task.allocation_id 指向跨账户桶同样失败关闭。
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE order_submit_intents SET allocation_id = %s WHERE id = %s",
                (original_task_allocation, intent_id),
            )
            cur.execute(
                "UPDATE trade_tasks SET allocation_id = %s WHERE id = %s",
                (other_allocation_id, fx.trade_task_id),
            )
        conn.commit()
        with pytest.raises(db.BucketGateError, match="trade_task .* belongs to account"):
            db.resolve_intent_bucket_keys(conn, intent_id)
        conn.rollback()
        with pytest.raises(db.BucketGateError, match="trade_task .* belongs to account"):
            db.acquire_intent_bucket_gate(conn, intent_id)
        conn.rollback()
    finally:
        if not conn.closed:
            try:
                conn.rollback()
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE trade_tasks SET allocation_id = %s WHERE id = %s",
                        (original_task_allocation, fx.trade_task_id),
                    )
                    cur.execute(
                        "UPDATE order_submit_intents SET allocation_id = %s WHERE id = %s",
                        (original_task_allocation, intent_id),
                    )
                    if other_allocation_id is not None:
                        cur.execute(
                            "DELETE FROM strategy_allocations WHERE id = %s",
                            (other_allocation_id,),
                        )
                    if other_strategy_id is not None:
                        cur.execute(
                            "DELETE FROM strategies WHERE id = %s",
                            (other_strategy_id,),
                        )
                    if other_account_id is not None:
                        cur.execute(
                            "DELETE FROM accounts WHERE id = %s",
                            (other_account_id,),
                        )
                conn.commit()
            except Exception:  # noqa: BLE001
                conn.rollback()
                raise


def test_two_concurrent_apply_perp_fill_writers_same_bucket_sum_margin_pg(
    fx: _Fixture,
):
    """同桶两个真实成交写者并发：由 gate 串行，最终持仓 margin 与未终结
    OPEN 意图 est_margin 数值准确，无丢更新/死锁。"""
    conn = fx.conn
    bucket_id = _fixture_allocation_id(fx)
    order_a, intent_a, cl_a = fx.insert_order_intent(
        conn,
        contracts="3",
        planned_base_qty="0.003",
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id="ord-writer-a",
    )
    order_b, intent_b, cl_b = fx.insert_order_intent(
        conn,
        contracts="2",
        planned_base_qty="0.002",
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id="ord-writer-b",
    )
    fill_a = {
        "tradeId": f"{fx.suffix}-writer-a",
        "ordId": "ord-writer-a",
        "clOrdId": cl_a,
        "fillPx": "100000",
        "fillSz": "3",
        "feeCcy": "USDT",
        "fee": "0.09",
        "side": "buy",
        "posSide": "long",
        "instId": DEEPCOIN_INST,
    }
    fill_b = {
        "tradeId": f"{fx.suffix}-writer-b",
        "ordId": "ord-writer-b",
        "clOrdId": cl_b,
        "fillPx": "100000",
        "fillSz": "2",
        "feeCcy": "USDT",
        "fee": "0.06",
        "side": "buy",
        "posSide": "long",
        "instId": DEEPCOIN_INST,
    }
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def worker(intent_id: int, fill: dict[str, Any]) -> str:
        c = _pg_connect()
        try:
            with c.cursor() as cur:
                cur.execute("SET statement_timeout = '15s'")
            c.commit()
            barrier.wait(timeout=5.0)
            return db.apply_perp_fill(c, intent_id, fill)
        except BaseException as ex:  # noqa: BLE001
            errors.append(ex)
            raise
        finally:
            if not c.closed:
                try:
                    c.rollback()
                except Exception:  # noqa: BLE001
                    pass
                c.close()

    pool = ThreadPoolExecutor(max_workers=2)
    try:
        futures = [
            pool.submit(worker, intent_a, fill_a),
            pool.submit(worker, intent_b, fill_b),
        ]
        results = [future.result(timeout=20.0) for future in futures]
    finally:
        pool.shutdown(wait=True)
    assert errors == []
    assert results == ["APPLIED", "APPLIED"]
    positions = _positions(conn, fx.account_id)
    assert len(positions) == 1
    assert positions[0]["quantity"] == D("0.005")
    assert positions[0]["margin"] == D("100")
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT COALESCE(SUM(margin), 0) AS total
            FROM positions WHERE account_id = %s AND allocation_id = %s
            """,
            (fx.account_id, bucket_id),
        )
        position_margin = D(str(cur.fetchone()["total"]))
        cur.execute(
            """
            SELECT COALESCE(SUM(est_margin), 0) AS total
            FROM order_submit_intents
            WHERE account_id = %s
              AND allocation_id = %s
              AND position_effect = 'OPEN'
              AND state NOT IN ('FILLED', 'CANCELED', 'REJECTED', 'MANUAL_REVIEW')
            """,
            (fx.account_id, bucket_id),
        )
        est_margin = D(str(cur.fetchone()["total"]))
        cur.execute(
            "SELECT id, margin FROM orders WHERE id IN (%s, %s) ORDER BY id",
            (order_a, order_b),
        )
        order_margins = {int(row["id"]): D(str(row["margin"])) for row in cur.fetchall()}
    conn.commit()
    assert position_margin == D("100")
    assert est_margin == D("100")
    assert position_margin + est_margin == D("200")
    assert order_margins[order_a] == D("60")
    assert order_margins[order_b] == D("40")
    assert _cash(conn, fx.account_id) == D("899.85")
    assert len(_fills(conn, order_a)) == 1
    assert len(_fills(conn, order_b)) == 1


def test_java_decision_waits_for_python_gate_and_uses_committed_occupancy_pg(
    fx: _Fixture, monkeypatch
):
    """Python 写者持门提交后 Java 语义决定者才进门：基于新占用重算并拒绝，
    不使用门前的旧占用（旧实现无此门会按旧占用放行）。"""
    conn = fx.conn
    bucket_key = _fixture_bucket_key(fx)
    bucket_id = _fixture_allocation_id(fx)
    with conn.cursor() as cur:
        cur.execute(
            "UPDATE strategy_allocations SET allocated_amount = 90 WHERE id = %s",
            (bucket_id,),
        )
    conn.commit()
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn,
        contracts="3",
        planned_base_qty="0.003",
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id="ord-java-decide",
    )
    fill = {
        "tradeId": f"{fx.suffix}-java-decide",
        "ordId": "ord-java-decide",
        "clOrdId": cl_id,
        "fillPx": "100000",
        "fillSz": "3",
        "feeCcy": "USDT",
        "fee": "0.09",
        "side": "buy",
        "posSide": "long",
        "instId": DEEPCOIN_INST,
    }
    original_compute = db.perp_ledger.compute_perp_fill
    writer_in_gate = threading.Event()
    release_writer = threading.Event()

    def paused_compute(**kwargs):
        writer_in_gate.set()
        assert release_writer.wait(timeout=10.0)
        return original_compute(**kwargs)

    monkeypatch.setattr(db.perp_ledger, "compute_perp_fill", paused_compute)
    writer_conn = _pg_connect()
    decider_conn = _pg_connect()
    writer_done = threading.Event()
    decider_done = threading.Event()
    writer_outcome: dict[str, Any] = {}
    decider_outcome: dict[str, Any] = {}
    writer_thread: threading.Thread | None = None
    decider_thread: threading.Thread | None = None
    try:
        with writer_conn.cursor() as cur:
            cur.execute("SET statement_timeout = '15s'")
        writer_conn.commit()
        with decider_conn.cursor() as cur:
            cur.execute("SET statement_timeout = '15s'")
        decider_conn.commit()
        decider_pid = _backend_pid(decider_conn)

        def run_writer() -> None:
            try:
                writer_outcome["result"] = db.apply_perp_fill(
                    writer_conn, intent_id, fill
                )
            except BaseException as ex:  # noqa: BLE001
                writer_outcome["error"] = ex
            finally:
                writer_done.set()

        writer_thread = threading.Thread(target=run_writer, daemon=True)
        writer_thread.start()
        assert writer_in_gate.wait(timeout=5.0)

        def run_decider() -> None:
            try:
                db.lock_execution_buckets(decider_conn, [bucket_key])
                with decider_conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT
                          COALESCE((
                            SELECT SUM(margin) FROM positions
                            WHERE account_id = %s AND allocation_id = %s
                          ), 0)
                          + COALESCE((
                            SELECT SUM(est_margin) FROM order_submit_intents
                            WHERE account_id = %s AND allocation_id = %s
                              AND position_effect = 'OPEN'
                              AND state NOT IN
                                ('FILLED', 'CANCELED', 'REJECTED', 'MANUAL_REVIEW')
                          ), 0) AS used
                        """,
                        (fx.account_id, bucket_id, fx.account_id, bucket_id),
                    )
                    used = D(str(cur.fetchone()["used"]))
                prospective = D("20")
                decider_outcome["used"] = used
                decider_outcome["decision"] = (
                    "REJECT" if used + prospective > D("90") else "ALLOW"
                )
                decider_conn.commit()
            except BaseException as ex:  # noqa: BLE001
                decider_outcome["error"] = ex
            finally:
                decider_done.set()

        decider_thread = threading.Thread(target=run_decider, daemon=True)
        decider_thread.start()
        _wait_for_pg_lock_wait(
            fx.conn,
            pid=decider_pid,
            query_like="%pg_advisory_xact_lock%",
            timeout=5.0,
        )
        assert not decider_done.is_set()
        release_writer.set()
        assert writer_done.wait(timeout=10.0)
        writer_thread.join(timeout=5.0)
        assert "error" not in writer_outcome, writer_outcome.get("error")
        assert writer_outcome["result"] == "APPLIED"
        assert decider_done.wait(timeout=10.0)
        decider_thread.join(timeout=5.0)
        assert "error" not in decider_outcome, decider_outcome.get("error")
        assert decider_outcome["used"] == D("120")
        assert decider_outcome["decision"] == "REJECT"
    finally:
        release_writer.set()
        for c in (writer_conn, decider_conn):
            if not c.closed:
                try:
                    c.rollback()
                except Exception:  # noqa: BLE001
                    pass
                c.close()
        for t in (writer_thread, decider_thread):
            if t is not None:
                t.join(timeout=5.0)


@pytest.mark.parametrize(
    "target_state,expect_result,expect_state",
    [
        ("MANUAL_REVIEW", "HELD_CONFLICT", "MANUAL_REVIEW"),
        ("REJECTED", "HELD_CONFLICT", "REJECTED"),
        ("FILLED", "HELD_CONFLICT", "FILLED"),
        ("CANCELED", "HELD_CONFLICT", "CANCELED"),
        (None, "HELD", "BOOKING_HELD"),
    ],
)
def test_booking_held_cas_race_preserves_manual_and_terminal_states_pg(
    fx: _Fixture,
    stack: _Stack,
    monkeypatch,
    target_state,
    expect_result,
    expect_state,
):
    """F-40：BookingError 回滚后、_mark_intent_booking_held 写入前另一事务推进
    人工/终态，新实现条件 CAS 0 行/仅条件审计，绝不覆盖；普通非终态仍进入
    BOOKING_HELD 并保留原始回执。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn,
        state="OPEN",
        order_status="SUBMITTED",
        venue_order_id="ord-f40",
    )
    fill = {
        "tradeId": f"{fx.suffix}-f40",
        "ordId": "ord-f40",
        "clOrdId": cl_id,
        "fillPx": "100000",
        "fillSz": "3",
        "feeCcy": "BTC",
        "fee": "0.000001",
        "side": "buy",
        "posSide": "long",
        "instId": DEEPCOIN_INST,
    }
    original_mark = db._mark_intent_booking_held
    paused = threading.Event()
    release = threading.Event()

    def paused_mark(conn_, intent_id_, code_, detail_, raw_fill_, **kwargs):
        paused.set()
        assert release.wait(timeout=10.0)
        return original_mark(conn_, intent_id_, code_, detail_, raw_fill_, **kwargs)

    monkeypatch.setattr(db, "_mark_intent_booking_held", paused_mark)
    worker_conn = _pg_connect()
    done = threading.Event()
    outcome: dict[str, Any] = {}
    thread: threading.Thread | None = None
    try:
        with worker_conn.cursor() as cur:
            cur.execute("SET statement_timeout = '15s'")
        worker_conn.commit()

        def run_apply() -> None:
            try:
                outcome["result"] = db.apply_perp_fill(worker_conn, intent_id, fill)
            except BaseException as ex:  # noqa: BLE001
                outcome["error"] = ex
            finally:
                done.set()

        thread = threading.Thread(target=run_apply, daemon=True)
        thread.start()
        assert paused.wait(timeout=5.0)
        # 此时 apply_perp_fill 已回滚原事务（无锁/无门），另一事务提交人工终态。
        if target_state is not None:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE order_submit_intents
                    SET state = %s,
                        last_reason = 'CONCURRENT_EVENT',
                        last_detail = 'concurrent advancement',
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (target_state, intent_id),
                )
                assert cur.rowcount == 1
            conn.commit()
        release.set()
        assert done.wait(timeout=10.0)
        thread.join(timeout=5.0)
        assert not thread.is_alive()
        assert "error" not in outcome, outcome.get("error")
    finally:
        release.set()
        if not worker_conn.closed:
            try:
                worker_conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            worker_conn.close()
        if thread is not None:
            thread.join(timeout=5.0)

    # 先断言落库的最终状态与原始审计字段，再做 result 断言：旧实现覆盖
    # MANUAL_REVIEW/REJECTED/FILLED/CANCELED 时这里直接暴露状态被改成
    # BOOKING_HELD，而不是只看到 HELD vs HELD_CONFLICT。
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == expect_state
    assert intent["last_reason"] == "FEE_CCY_UNSUPPORTED"
    assert "feeCcy" in (intent["last_detail"] or "")
    raw = intent["raw_last_response"]
    assert raw is not None and raw.get("feeCcy") == "BTC"
    assert int(raw.get("fillSz")) == 3
    assert outcome.get("result") == expect_result
    assert _fills(conn, order_id) == []
    assert _positions(conn, fx.account_id) == []
    assert _cash(conn, fx.account_id) == D("1000")
    assert _post_count(stack) == 0


@pytest.mark.parametrize(
    "entry",
    [
        "update_submit_intent",
        "reject_unsent_sending_intent",
        "mark_submit_prepared",
        "mark_submit_started",
        "reject_prepared_sending_intent",
        "escalate_unknown_to_manual_review",
        "reject_manual_review_intent",
        "bind_manual_review_intent",
        "mark_intent_cancel_sending",
        "resolve_not_submitted",
        "resolve_bind",
    ],
)
def test_intent_write_entries_wait_on_bucket_gate_pg(
    fx: _Fixture, stack: _Stack, monkeypatch, entry
):
    """代表性 Python 写入口全部在第一个 UPDATE/行锁前等待规范桶 gate；
    持门释放后完成门后重读与 CAS。"""
    conn = fx.conn
    order_id = intent_id = cl_id = None

    def commit_helper(worker, changed):
        if changed:
            worker.commit()
        else:
            worker.rollback()
        return changed

    if entry == "update_submit_intent":
        order_id, intent_id, cl_id = fx.insert_order_intent(
            conn,
            state="OPEN",
            order_status="SUBMITTED",
            venue_order_id="ord-gate-update",
        )

        def operation(worker):
            return commit_helper(
                worker,
                db.update_submit_intent(
                    worker,
                    intent_id,
                    state="PARTIAL",
                    last_reason="GATE_TEST",
                    expected_state="OPEN",
                ),
            )
    elif entry == "reject_unsent_sending_intent":
        order_id, intent_id, cl_id = fx.insert_order_intent(
            conn, state="SENDING", order_status="SUBMITTED"
        )

        def operation(worker):
            return commit_helper(
                worker,
                db.reject_unsent_sending_intent(
                    worker, intent_id, "GATE_CONVERGE", "detail"
                ),
            )
    elif entry == "mark_submit_prepared":
        order_id, intent_id, cl_id = fx.insert_order_intent(
            conn, state="SENDING", order_status="SUBMITTED"
        )

        def operation(worker):
            return commit_helper(
                worker, db.mark_submit_prepared(worker, intent_id)
            )
    elif entry == "mark_submit_started":
        order_id, intent_id, cl_id = fx.insert_order_intent(
            conn, state="SENDING", order_status="SUBMITTED"
        )
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE order_submit_intents SET submit_prepared_at = NOW() WHERE id = %s",
                (intent_id,),
            )
        conn.commit()

        def operation(worker):
            return commit_helper(
                worker, db.mark_submit_started(worker, intent_id)
            )
    elif entry == "reject_prepared_sending_intent":
        order_id, intent_id, cl_id = fx.insert_order_intent(
            conn, state="SENDING", order_status="SUBMITTED"
        )
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE order_submit_intents SET submit_prepared_at = NOW() WHERE id = %s",
                (intent_id,),
            )
        conn.commit()

        def operation(worker):
            return commit_helper(
                worker,
                db.reject_prepared_sending_intent(
                    worker, intent_id, "GATE_NOT_STARTED", "detail"
                ),
            )
    elif entry == "escalate_unknown_to_manual_review":
        order_id, intent_id, cl_id = fx.insert_order_intent(
            conn, state="UNKNOWN", order_status="SUBMITTED"
        )

        def operation(worker):
            return commit_helper(
                worker,
                db.escalate_unknown_to_manual_review(
                    worker, intent_id, "GATE_MANUAL", "detail", {"gate": True}
                ),
            )
    elif entry == "reject_manual_review_intent":
        order_id, intent_id, cl_id = fx.insert_order_intent(
            conn, state="MANUAL_REVIEW", order_status="SUBMITTED"
        )

        def operation(worker):
            return commit_helper(
                worker,
                db.reject_manual_review_intent(
                    worker, intent_id, "GATE_REJECT", "detail"
                ),
            )
    elif entry == "bind_manual_review_intent":
        order_id, intent_id, cl_id = fx.insert_order_intent(
            conn, state="MANUAL_REVIEW", order_status="SUBMITTED"
        )
        ord_id = f"bind-gate-{fx.suffix}"

        def operation(worker):
            return commit_helper(
                worker,
                db.bind_manual_review_intent(
                    worker, intent_id, ord_id, {"ordId": ord_id}
                ),
            )
    elif entry == "mark_intent_cancel_sending":
        order_id, intent_id, cl_id = fx.insert_order_intent(
            conn,
            state="CANCEL_PENDING",
            order_status="SUBMITTED",
            venue_order_id="ord-gate-cancel",
        )

        def operation(worker):
            return commit_helper(
                worker, db.mark_intent_cancel_sending(worker, intent_id)
            )
    elif entry in ("resolve_not_submitted", "resolve_bind"):
        order_id, intent_id, cl_id = fx.insert_order_intent(
            conn, state="MANUAL_REVIEW", order_status="SUBMITTED"
        )
        if entry == "resolve_not_submitted":
            operation = lambda worker: real_execution.resolve_manual_review_intent(
                worker, intent_id, decision="not_submitted", detail="gate resolve"
            )
        else:
            ord_id = f"bind-resolve-{fx.suffix}"
            row = _history_order_row(
                ord_id,
                cl_id,
                c_time=int(time.time() * 1000),
                state="live",
                contracts="3",
            )
            monkeypatch.setattr(
                deepcoin.DeepcoinClient,
                "get_order",
                lambda self, inst_id, ord_arg: deepcoin.ReadResult([row]),
            )
            operation = lambda worker: real_execution.resolve_manual_review_intent(
                worker,
                intent_id,
                decision="bind",
                venue_order_id=ord_id,
            )
    else:  # pragma: no cover
        raise AssertionError(entry)

    result, _ = _assert_waits_on_bucket_gate(fx, operation)
    intent = _fetch_intent(conn, intent_id)
    if entry == "update_submit_intent":
        assert result is True
        assert intent["state"] == "PARTIAL"
        assert intent["last_reason"] == "GATE_TEST"
    elif entry == "reject_unsent_sending_intent":
        assert result is True
        assert intent["state"] == "REJECTED"
        assert intent["last_reason"] == "GATE_CONVERGE"
    elif entry == "mark_submit_prepared":
        assert result is True
        assert intent["submit_prepared_at"] is not None
    elif entry == "mark_submit_started":
        assert result is True
        assert intent["state"] == "UNKNOWN"
        assert intent["submit_started_at"] is not None
    elif entry == "reject_prepared_sending_intent":
        assert result is True
        assert intent["state"] == "REJECTED"
        assert intent["last_reason"] == "GATE_NOT_STARTED"
    elif entry == "escalate_unknown_to_manual_review":
        assert result is True
        assert intent["state"] == "MANUAL_REVIEW"
        assert intent["last_reason"] == "GATE_MANUAL"
    elif entry == "reject_manual_review_intent":
        assert result is True
        assert intent["state"] == "REJECTED"
        assert intent["last_reason"] == "GATE_REJECT"
    elif entry == "bind_manual_review_intent":
        assert result is True
        assert intent["state"] == "OPEN"
        assert intent["venue_order_id"] == f"bind-gate-{fx.suffix}"
    elif entry == "mark_intent_cancel_sending":
        assert result is True
        assert intent["state"] == "CANCEL_SENDING"
        assert intent["cancel_sent_at"] is not None
    elif entry == "resolve_not_submitted":
        assert result == "REJECTED"
        assert intent["state"] == "REJECTED"
        assert _fetch_order(conn, order_id)["status"] == "REJECTED"
    elif entry == "resolve_bind":
        assert result == "OPEN"
        assert intent["state"] == "OPEN"
        assert intent["venue_order_id"] == f"bind-resolve-{fx.suffix}"
    assert _post_count(stack) == 0


def test_resolve_manual_review_bind_http_runs_outside_gate_and_locks_pg(
    fx: _Fixture, stack: _Stack, monkeypatch
):
    """bind 的只读交易所 get_order 必须在无门/无行锁阶段完成：回调内从
    另一连接可立即取得同桶 gate 并 FOR UPDATE NOWAIT 意图/订单。"""
    conn = fx.conn
    bucket_key = _fixture_bucket_key(fx)
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn, state="MANUAL_REVIEW", order_status="SUBMITTED"
    )
    ord_id = f"bind-http-{fx.suffix}"
    row = _history_order_row(
        ord_id,
        cl_id,
        c_time=int(time.time() * 1000),
        state="live",
        contracts="3",
    )
    probes: list[str] = []

    def fake_get_order(self, inst_id, ord_arg):
        assert ord_arg == ord_id
        probe_conn = _pg_connect()
        try:
            with probe_conn.cursor() as cur:
                cur.execute("SET LOCAL lock_timeout = '200ms'")
                cur.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s::text, 0))",
                    (db.bucket_gate_key(*bucket_key),),
                )
                cur.execute(
                    "SELECT id FROM order_submit_intents WHERE id = %s FOR UPDATE NOWAIT",
                    (int(intent_id),),
                )
                assert int(cur.fetchone()["id"]) == int(intent_id)
                cur.execute(
                    "SELECT id FROM orders WHERE id = %s FOR UPDATE NOWAIT",
                    (int(order_id),),
                )
                assert int(cur.fetchone()["id"]) == int(order_id)
            probes.append("free")
        finally:
            if not probe_conn.closed:
                probe_conn.rollback()
                probe_conn.close()
        return deepcoin.ReadResult([row])

    monkeypatch.setattr(deepcoin.DeepcoinClient, "get_order", fake_get_order)
    result = real_execution.resolve_manual_review_intent(
        conn,
        intent_id,
        decision="bind",
        venue_order_id=ord_id,
    )
    assert result == "OPEN"
    assert probes == ["free"]
    intent = _fetch_intent(conn, intent_id)
    assert intent["state"] == "OPEN"
    assert intent["venue_order_id"] == ord_id
    assert _post_count(stack) == 0


def test_process_real_order_converge_waits_on_bucket_gate_pg(
    fx: _Fixture, stack: _Stack
):
    """process_real_order 本地收敛路径（SENDING/未发送）在写意图前取门等待。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn, state="SENDING", order_status="NEW"
    )

    def operation(worker) -> str:
        claimed = db.claim_one(worker, "r25-converge")
        assert claimed is not None and int(claimed["id"]) == int(order_id)
        try:
            engine.process_order(worker, claimed)
        finally:
            db.release_order_claim(worker, int(claimed["id"]))
        return "DONE"

    result, _ = _assert_waits_on_bucket_gate(fx, operation)
    assert result == "DONE"
    intent = _fetch_intent(conn, intent_id)
    order = _fetch_order(conn, order_id)
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "PERMIT_CONSUMED_NOT_SENT"
    assert order["status"] == "REJECTED"
    assert order["reject_reason"] == "PERMIT_CONSUMED_NOT_SENT"
    assert _post_count(stack) == 0


def test_process_real_order_reject_waits_on_bucket_gate_pg(
    fx: _Fixture, stack: _Stack
):
    """process_real_order 准入拒绝路径在写意图/订单前等待规范桶 gate。"""
    conn = fx.conn
    order_id, intent_id, cl_id = fx.insert_order_intent(
        conn, state="PENDING", order_status="NEW"
    )
    stack.admission.deny(order_id, "RISK_LIMIT_BREACH", "测试准入拒绝")

    def operation(worker) -> str:
        claimed = db.claim_one(worker, "r25-reject")
        assert claimed is not None and int(claimed["id"]) == int(order_id)
        try:
            engine.process_order(worker, claimed)
        finally:
            db.release_order_claim(worker, int(claimed["id"]))
        return "DONE"

    result, _ = _assert_waits_on_bucket_gate(fx, operation)
    assert result == "DONE"
    intent = _fetch_intent(conn, intent_id)
    order = _fetch_order(conn, order_id)
    assert intent["state"] == "REJECTED"
    assert intent["last_reason"] == "RISK_LIMIT_BREACH"
    assert order["status"] == "REJECTED"
    assert order["reject_reason"] == "ADMISSION_DENIED:RISK_LIMIT_BREACH"
    assert _post_count(stack) == 0
    assert stack.fake.requests_seen == []


def test_claim_one_session_lease_blocks_other_connection_without_order_row_lock_pg(
    fx: _Fixture,
):
    """claim_one 用会话级 advisory 租约而非 orders 行锁串行化同一 NEW 订单。

    连接1 认领后：订单仍 NEW 且无 orders 行锁（第三方连接可 FOR UPDATE
    NOWAIT）；连接2 claim 返回 None；插入更高 id 的 NEW 订单后被占候选被
    跳过；连接1 显式 release 后连接2 可重新认领原订单。
    """
    conn = fx.conn
    order_a_id, _intent_a_id, _cl_a = fx.insert_order_intent(conn)
    conn.commit()
    conn1 = _pg_connect()
    conn2 = _pg_connect()
    probe = _pg_connect()
    claimed_b: dict[str, Any] | None = None
    claimed_again: dict[str, Any] | None = None
    try:
        claimed_a = db.claim_one(conn1, "lease-test-1")
        assert claimed_a is not None
        assert int(claimed_a["id"]) == int(order_a_id)
        assert db.order_claim_key(order_a_id) == (
            f"tradepulse:execution-order-claim:v1:{int(order_a_id)}"
        )

        # 会话租约不是行锁：另一连接可立即 NOWAIT 取得 orders 行锁。
        with probe.cursor() as cur:
            cur.execute(
                "SELECT status FROM orders WHERE id = %s FOR UPDATE NOWAIT",
                (int(order_a_id),),
            )
            assert cur.fetchone()["status"] == "NEW"
        probe.rollback()

        # 会话租约挡住连接2：订单仍 NEW，但本次 claim 返回 None 并 commit。
        assert db.claim_one(conn2, "lease-test-2") is None
        assert _fetch_order(conn, order_a_id)["status"] == "NEW"

        # 被占用的候选被跳过，下一张 NEW 订单可被连接2 认领。
        order_b_id, _intent_b_id, _cl_b = fx.insert_order_intent(conn)
        conn.commit()
        claimed_b = db.claim_one(conn2, "lease-test-2")
        assert claimed_b is not None
        assert int(claimed_b["id"]) == int(order_b_id)
        assert int(claimed_b["id"]) != int(order_a_id)
        assert db.release_order_claim(conn2, int(claimed_b["id"])) is True
        claimed_b = None

        # 显式释放连接1 的租约后，原订单可被另一连接重新认领。
        assert db.release_order_claim(conn1, int(order_a_id)) is True
        conn2.rollback()
        claimed_again = db.claim_one(conn2, "lease-test-2")
        assert claimed_again is not None
        assert int(claimed_again["id"]) == int(order_a_id)
        assert db.release_order_claim(conn2, int(claimed_again["id"])) is True
        claimed_again = None
    finally:
        if claimed_b is not None and not conn2.closed:
            db.release_order_claim(conn2, int(claimed_b["id"]))
        if claimed_again is not None and not conn2.closed:
            db.release_order_claim(conn2, int(claimed_again["id"]))
        for c in (conn1, conn2, probe):
            if not c.closed:
                try:
                    c.rollback()
                except Exception:  # noqa: BLE001
                    pass
                c.close()
