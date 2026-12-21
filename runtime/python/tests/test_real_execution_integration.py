"""真实执行离线闭环集成测试（真实 PostgreSQL + 回环假 Deepcoin/准入服务）。

Skipped unless ``PG_DSN`` points at a database migrated with V1..V68.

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
    engine.process_order(conn, claimed)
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
    """集成假准入 consume：模拟 Java 的 FOR SHARE 锁序并在同一事务内 CAS。"""
    conn = _pg_connect()
    try:
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, account_id, market_instrument_id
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
                # 与 Java consume 一致：先拿门禁读锁，再 CAS 意图。若 Python 在
                # claim 事务内仍持有 accounts/positions 行锁，这里会等到锁超时。
                cur.execute("SET LOCAL lock_timeout = '3s'")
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
        except (psycopg.errors.LockNotAvailable, psycopg.errors.DeadlockDetected):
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
