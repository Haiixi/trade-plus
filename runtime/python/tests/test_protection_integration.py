"""持仓保护执行器集成测试（真实隔离 PostgreSQL + 本地回环替身）。

覆盖 R28-3/R28-4：正常全链路、部分成交 resize、重复轮询/重启幂等、
两腿都成交与超卖、单腿失败重试/耗尽、停用/平仓/撤单优先、与真实对账共存、
重试耗尽自动兜底（FULL_CLOSE / ALERT_ONLY / 内部接口不可用）、UNKNOWN
查证与回显关闭、REARM 新代次。

所有 HTTP 只走 127.0.0.1 回环假服务；凭据为仓库测试假值。
"""

from __future__ import annotations

import http.client
import json
import os
import threading
import time
import urllib.error
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import psycopg
import pytest
from psycopg.rows import dict_row

from support import load_fake_deepcoin
from support.fakes import FakeAdmissionServer, DEFAULT_TOKEN
import test_real_execution_integration as base
from tradepulse_runtime.execution_engine import (
    db,
    deepcoin,
    engine,
    protection,
    real_execution,
)

pytestmark = pytest.mark.integration

PG_DSN = os.environ.get("PG_DSN")
D = Decimal
MARKET_INSTRUMENT = base.MARKET_INSTRUMENT
DEEPCOIN_INST = base.DEEPCOIN_INST


def _skip_no_dsn() -> None:
    if not PG_DSN:
        pytest.skip("PG_DSN unset — protection integration skipped")


@pytest.fixture()
def stack(monkeypatch):
    _skip_no_dsn()
    fake_mod = load_fake_deepcoin()
    fake = fake_mod.FakeDeepcoinServer().start()
    admission = FakeAdmissionServer(
        token=base.ADMISSION_TOKEN, consume_handler=base._consume_via_pg
    ).start()
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_BASE_URL", fake.base_url)
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    monkeypatch.setenv("TRADEPULSE_PROTECTION_SCAN_ARMED", "true")
    monkeypatch.setenv("TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED", "true")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", admission.base_url)
    monkeypatch.setenv("TRADEPULSE_INTERNAL_TOKEN", base.ADMISSION_TOKEN)
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", "5")
    monkeypatch.setenv("TRADEPULSE_SECRETS_AES_KEY", base.AES_KEY)
    # 保护执行器测试默认零退避，便于每轮扫描推进一代；单测可再覆盖。
    monkeypatch.setenv("TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC", "0,0,0")
    monkeypatch.setattr(deepcoin, "MIN_INTERVAL_SEC", 0.0)
    monkeypatch.setattr(real_execution, "HTTP_TIMEOUT_SEC", 2.0)
    deepcoin.reset_throttle()
    try:
        yield base._Stack(fake, admission)
    finally:
        deepcoin.reset_throttle()
        admission.shutdown()
        fake.shutdown()


@pytest.fixture()
def fx(stack):
    _skip_no_dsn()
    suffix = uuid.uuid4().hex[:10].upper()
    fixture = base._Fixture(suffix)
    fixture.stack = stack
    seed_conn = db.connect()
    engine._reset_margin_schema_cache()
    db._reset_position_trade_task_schema_cache()
    protection._reset_protection_scan_cursor()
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
                if fixture.account_id is not None:
                    with cleanup_conn.cursor() as cur:
                        # 保护表引用 orders/trade_tasks（V72 RESTRICT），先子后父清理
                        cur.execute(
                            """
                            DELETE FROM protection_actions
                            WHERE protection_id IN (
                                SELECT id FROM position_protections
                                WHERE account_id = %s
                            )
                            """,
                            (fixture.account_id,),
                        )
                        cur.execute(
                            """
                            DELETE FROM protection_events
                            WHERE protection_id IN (
                                SELECT id FROM position_protections
                                WHERE account_id = %s
                            )
                            """,
                            (fixture.account_id,),
                        )
                        cur.execute(
                            """
                            DELETE FROM protection_legs
                            WHERE protection_id IN (
                                SELECT id FROM position_protections
                                WHERE account_id = %s
                            )
                            """,
                            (fixture.account_id,),
                        )
                        cur.execute(
                            """
                            DELETE FROM position_protections
                            WHERE account_id = %s
                            """,
                            (fixture.account_id,),
                        )
                    cleanup_conn.commit()
                fixture.cleanup(cleanup_conn)
            finally:
                cleanup_conn.close()
            protection._reset_protection_scan_cursor()
            engine._reset_margin_schema_cache()
            db._reset_position_trade_task_schema_cache()


# ---------------------------------------------------------------------------
# 测试辅助
# ---------------------------------------------------------------------------


def _seed_protection(
    conn,
    fx,
    entry_order_id: int,
    *,
    stop: str | None = "90000",
    tp: str | None = "110000",
    status: str = "PENDING",
    max_retries: int = 3,
    fallback_mode: str = "FULL_CLOSE",
    direction: str = "LONG",
    entry_price: str = "100000",
    planned_quantity: str = "0.003",
    contracts: str = "3",
    contract_value: str = "0.001",
    leverage: int = 5,
    trade_task_id: int | None = None,
    allocation_id: int | None = None,
) -> tuple[int, str]:
    task_id = trade_task_id or fx.trade_task_id
    if allocation_id is None:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT allocation_id FROM trade_tasks WHERE id = %s", (task_id,)
            )
            allocation_id = cur.fetchone()["allocation_id"]
    public_id = str(uuid.uuid4())
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO position_protections (
                public_id, account_id, trade_task_id, allocation_id,
                entry_order_id, connection_id, instrument_id, inst_id, venue,
                direction, entry_price, stop_price, take_profit_price,
                planned_quantity, contracts, contract_value, leverage, status,
                fallback_mode, retry_count, max_retries, created_at, updated_at
            ) VALUES (
                %s::uuid, %s, %s, %s,
                %s, %s, %s, %s, 'DEEPCOIN',
                %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, 0, %s, NOW(), NOW()
            )
            RETURNING id
            """,
            (
                public_id,
                fx.account_id,
                task_id,
                allocation_id,
                entry_order_id,
                fx.connection_id,
                MARKET_INSTRUMENT,
                DEEPCOIN_INST,
                direction,
                D(entry_price),
                D(stop) if stop is not None else None,
                D(tp) if tp is not None else None,
                D(planned_quantity),
                D(contracts),
                D(contract_value),
                leverage,
                status,
                fallback_mode,
                max_retries,
            ),
        )
        protection_id = int(cur.fetchone()["id"])
        cur.execute(
            """
            INSERT INTO protection_events (
                protection_id, event_type, detail, actor
            ) VALUES (%s, 'registered', %s::jsonb, 'SYSTEM')
            """,
            (protection_id, json.dumps({"direction": direction})),
        )
    conn.commit()
    return protection_id, public_id


def _protection(conn, protection_id: int) -> dict:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM position_protections WHERE id = %s",
            (int(protection_id),),
        )
        row = cur.fetchone()
    conn.commit()
    assert row is not None
    return dict(row)


def _legs(conn, protection_id: int) -> list[dict]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT * FROM protection_legs
            WHERE protection_id = %s ORDER BY id
            """,
            (int(protection_id),),
        )
        rows = [dict(r) for r in cur.fetchall()]
    conn.commit()
    return rows


def _latest_leg(legs: list[dict], leg_type: str) -> dict | None:
    typed = [l for l in legs if l["leg_type"] == leg_type]
    if not typed:
        return None
    return max(typed, key=lambda l: int(l["attempt_no"]))


def _events(conn, protection_id: int, event_type: str | None = None) -> list[dict]:
    with conn.cursor() as cur:
        if event_type is None:
            cur.execute(
                """
                SELECT * FROM protection_events
                WHERE protection_id = %s ORDER BY id
                """,
                (int(protection_id),),
            )
        else:
            cur.execute(
                """
                SELECT * FROM protection_events
                WHERE protection_id = %s AND event_type = %s
                ORDER BY id
                """,
                (int(protection_id), event_type),
            )
        rows = [dict(r) for r in cur.fetchall()]
    conn.commit()
    return rows


def _scan(fx, **kwargs) -> dict[str, int]:
    return protection.run_protection_scan(fx.conn, **kwargs)


def _concurrent_reconcile_and_scan_rounds(fx, rounds: int = 3) -> None:
    """真实并发：独立 psycopg 连接 + 屏障，同时跑保护扫描与真实执行对账。"""
    barrier = threading.Barrier(2)
    errors: list[tuple[str, object]] = []

    def reconcile_worker() -> None:
        conn = db.connect()
        try:
            barrier.wait(5.0)
            for _ in range(rounds):
                try:
                    real_execution.reconcile_real_intents(conn)
                except Exception as ex:  # noqa: BLE001
                    conn.rollback()
                    errors.append(("reconcile", repr(ex)))
        finally:
            conn.close()

    def protection_worker() -> None:
        conn = db.connect()
        try:
            barrier.wait(5.0)
            for _ in range(rounds):
                try:
                    counts = protection.run_protection_scan(conn)
                    if counts.get("errors"):
                        errors.append(("protection", counts))
                except Exception as ex:  # noqa: BLE001
                    conn.rollback()
                    errors.append(("protection", repr(ex)))
        finally:
            conn.close()

    threads = [
        threading.Thread(target=reconcile_worker, name="r29-reconcile"),
        threading.Thread(target=protection_worker, name="r29-protection"),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20.0)
        assert not thread.is_alive(), f"thread {thread.name} still alive"
    assert errors == []


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _entry_and_position(
    fx,
    stack,
    *,
    contracts: str = "3",
    base_qty: str = "0.003",
    fill_contracts: str = "3",
    fill_px: str = "100000",
    fee: str = "0.09",
    stop: str | None = "90000",
    tp: str | None = "110000",
    max_retries: int = 3,
    fallback_mode: str = "FULL_CLOSE",
    direction: str = "LONG",
):
    entry_order_id, entry_intent_id, entry_cl = fx.insert_order_intent(
        fx.conn,
        contracts=contracts,
        planned_base_qty=base_qty,
        direction=direction,
    )
    protection_id, protection_public_id = _seed_protection(
        fx.conn,
        fx,
        entry_order_id,
        stop=stop,
        tp=tp,
        planned_quantity=base_qty,
        contracts=contracts,
        max_retries=max_retries,
        fallback_mode=fallback_mode,
        direction=direction,
    )
    base._claim_and_process(fx.conn, entry_order_id)
    stack.fake.fill_order(entry_cl, fill_contracts, fill_px, fee)
    real_execution.reconcile_real_intents(fx.conn)
    positions = base._positions(fx.conn, fx.account_id)
    assert positions and D(str(positions[0]["quantity"])) == D(base_qty)
    return {
        "entry_order_id": entry_order_id,
        "entry_intent_id": entry_intent_id,
        "entry_cl": entry_cl,
        "protection_id": protection_id,
        "protection_public_id": protection_public_id,
    }


def _post_count(fake, path: str) -> int:
    return sum(
        1
        for item in fake.requests_seen
        if item["method"] == "POST" and item["path"] == path
    )


def _sum_task_position(cur, task_id: int, instrument_id: str = MARKET_INSTRUMENT) -> Decimal:
    cur.execute(
        """
        SELECT COALESCE(SUM(quantity), 0) AS qty
        FROM positions
        WHERE trade_task_id = %s
          AND instrument_id = %s
          AND quantity > 0
        """,
        (task_id, instrument_id),
    )
    return D(str(cur.fetchone()["qty"]))


def _insert_close_order_and_intent(conn, stack, p: dict) -> tuple[int, int, str, str]:
    """按既有真实平仓链路播种一张本任务全平单 + PENDING 意图（不提交事务）。"""
    with conn.cursor() as cur:
        qty = _sum_task_position(cur, p["trade_task_id"], p["instrument_id"])
        assert qty > 0
        cv = D(str(p.get("contract_value") or "0.001"))
        if p.get("contracts") is not None:
            contracts = int(D(str(p["contracts"])))
        else:
            contracts = int(qty / cv)
        cl_id = "TP" + uuid.uuid4().hex[:18].upper()
        direction = str(p["direction"]).upper()
        side = "SELL" if direction == "LONG" else "BUY"
        order_public_id = str(uuid.uuid4())
        cur.execute(
            """
            INSERT INTO orders (
                public_id, account_id, instrument_id, side, quantity, price,
                status, mode, strategy_id, allocation_id, client_order_id,
                connection_id, venue, direction, position_effect, leverage,
                order_type, trade_task_id, created_at, updated_at
            ) VALUES (
                %s::uuid, %s, %s, %s, %s, %s,
                'NEW', 'LIVE', NULL, %s, %s,
                %s, 'DEEPCOIN', %s, 'CLOSE', %s,
                'MARKET', %s, NOW(), NOW()
            )
            RETURNING id
            """,
            (
                order_public_id,
                p["account_id"],
                p["instrument_id"],
                side,
                qty,
                D(str(p.get("entry_price") or "100000")),
                p.get("allocation_id"),
                cl_id,
                p["connection_id"],
                direction,
                int(p["leverage"]),
                p["trade_task_id"],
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
                limit_price, spec_json, state
            ) VALUES (
                %s, %s, %s, %s,
                %s, %s, 'DEEPCOIN', %s,
                %s, %s, 'CLOSE', 'MARKET',
                %s, %s, %s, %s,
                NULL, %s::jsonb, 'PENDING'
            )
            RETURNING id
            """,
            (
                order_id,
                cl_id,
                p["account_id"],
                p["trade_task_id"],
                p.get("allocation_id"),
                p["connection_id"],
                p["inst_id"],
                p["instrument_id"],
                direction,
                int(p["leverage"]),
                D(contracts),
                cv,
                qty,
                json.dumps(base.SPEC),
            ),
        )
        intent_id = int(cur.fetchone()["id"])
        issued_at = datetime.now(timezone.utc)
        expires_at = issued_at + timedelta(seconds=30)
        token = uuid.uuid4().hex.upper()
        est_margin = D(contracts) * cv * D("100000") / D(str(int(p["leverage"])))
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
    fake = stack.fake
    with fake._lock:
        balances = [dict(row) for row in fake.balances]
        positions = [dict(row) for row in fake.positions]
        pending = [
            fake._public_order(order)
            for order in fake.orders.values()
            if order["state"] in ("live", "partially_filled")
        ]
    usdt = next(
        (row for row in balances if str(row.get("ccy") or "").upper() == "USDT"),
        None,
    )
    exchange_snapshot = {
        "equity": (usdt or {}).get("equity", "0"),
        "available": (usdt or {}).get("availBal", "0"),
        "positions": positions,
        "pendingOrders": pending,
    }
    stack.admission.set_response(
        order_id,
        {
            "allowed": True,
            "checks": [{"code": "REAL_SUBMIT_ARMED", "passed": True}],
            "snapshot": {
                "instId": p["inst_id"],
                "ctVal": str(cv),
                "contracts": contracts,
                "leverage": int(p["leverage"]),
            },
            "authorization": {
                "token": token,
                "expiresAt": expires_at.isoformat().replace("+00:00", "Z"),
                "gate": {"version": 2, "exchange": exchange_snapshot},
            },
        },
    )
    return order_id, intent_id, cl_id, order_public_id


def _handle_fallback_java_side(
    stack,
    p: dict,
    payload: dict,
    *,
    fail_codes: list[str] | None = None,
):
    """在测试里模拟真实 Java 处理器（C2/C5 语义与持久化）。"""
    conn = db.connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM position_protections WHERE public_id = %s::uuid",
                (p["public_id"],),
            )
            row = cur.fetchone()
        if row is None:
            conn.rollback()
            return {
                "applied": False,
                "code": "NOT_FOUND",
                "retryable": False,
                "statusBefore": None,
                "statusAfter": None,
                "orderPublicId": None,
            }
        current = dict(row)
        status_before = current["status"]
        idem = payload.get("idempotencyKey")
        action_row = None
        if idem:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT * FROM protection_actions
                    WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
                      AND idempotency_key = %s
                    """,
                    (current["id"], idem),
                )
                row_a = cur.fetchone()
                action_row = dict(row_a) if row_a is not None else None

        def _update_action(
            status: str,
            result: dict,
            *,
            error_code: str | None = None,
            applied: bool = False,
        ) -> None:
            if action_row is None:
                return
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE protection_actions
                    SET status = %s,
                        error_code = %s,
                        result = %s::jsonb,
                        applied_at = CASE WHEN %s THEN NOW() ELSE applied_at END
                    WHERE id = %s
                    """,
                    (
                        status,
                        error_code,
                        json.dumps(result, ensure_ascii=False, default=str),
                        applied,
                        action_row["id"],
                    ),
                )

        def _insert_event(event_type: str, detail: dict) -> None:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO protection_events (
                        protection_id, event_type, detail, actor
                    ) VALUES (%s, %s, %s::jsonb, 'SYSTEM')
                    """,
                    (
                        current["id"],
                        event_type,
                        json.dumps(detail, ensure_ascii=False, default=str),
                    ),
                )

        if fail_codes:
            code = fail_codes.pop(0)
            result = {
                "applied": False,
                "code": code,
                "retryable": False,
                "statusBefore": status_before,
                "statusAfter": "MANUAL_REVIEW",
                "orderPublicId": None,
                "outcome": "FAILED",
            }
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE position_protections
                    SET status = 'MANUAL_REVIEW',
                        last_error = 'FALLBACK_REJECTED',
                        last_detail = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (str(code)[:4000], current["id"]),
                )
            # Java recordAction 只对 APPLIED 行写 applied_at；FAILED 行不写。
            _update_action("FAILED", result, error_code=code, applied=False)
            _insert_event(
                "fallback_failed",
                {
                    "actionId": action_row["id"] if action_row else None,
                    "code": code,
                    "statusBefore": status_before,
                    "statusAfter": "MANUAL_REVIEW",
                },
            )
            conn.commit()
            return {
                "applied": False,
                "code": code,
                "retryable": False,
                "statusBefore": status_before,
                "statusAfter": "MANUAL_REVIEW",
                "orderPublicId": None,
            }

        if current.get("fallback_order_id") is not None:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT public_id FROM orders WHERE id = %s",
                    (current["fallback_order_id"],),
                )
                orow = cur.fetchone()
                cur.execute(
                    """
                    UPDATE position_protections
                    SET status = 'FALLBACK_CLOSE',
                        fallback_requested_at = COALESCE(fallback_requested_at, NOW()),
                        cancel_requested_at = COALESCE(cancel_requested_at, NOW()),
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (current["id"],),
                )
            order_public = str(orow["public_id"]) if orow else None
            result = {
                "applied": True,
                "code": "EXISTING_CLOSE",
                "retryable": False,
                "statusBefore": status_before,
                "statusAfter": "FALLBACK_CLOSE",
                "orderPublicId": order_public,
                "outcome": "EXISTING_CLOSE",
            }
            _update_action("APPLIED", result, applied=True)
            _insert_event(
                "fallback_existing_close",
                {
                    "actionId": action_row["id"] if action_row else None,
                    "outcome": "EXISTING_CLOSE",
                    "statusBefore": status_before,
                    "statusAfter": "FALLBACK_CLOSE",
                    "orderPublicId": order_public,
                },
            )
            conn.commit()
            return {
                "applied": True,
                "code": "EXISTING_CLOSE",
                "retryable": False,
                "statusBefore": status_before,
                "statusAfter": "FALLBACK_CLOSE",
                "orderPublicId": order_public,
            }

        with conn.cursor() as cur:
            qty = _sum_task_position(
                cur, current["trade_task_id"], current["instrument_id"]
            )
        if qty <= 0:
            result = {
                "applied": False,
                "code": "NO_POSITION",
                "retryable": False,
                "statusBefore": status_before,
                "statusAfter": status_before,
                "orderPublicId": None,
                "outcome": "NO_POSITION",
            }
            _update_action("REJECTED", result, error_code="NO_POSITION")
            _insert_event(
                "fallback_no_position",
                {
                    "actionId": action_row["id"] if action_row else None,
                    "outcome": "NO_POSITION",
                    "statusBefore": status_before,
                    "statusAfter": status_before,
                },
            )
            conn.commit()
            return {
                "applied": False,
                "code": "NO_POSITION",
                "retryable": False,
                "statusBefore": status_before,
                "statusAfter": status_before,
                "orderPublicId": None,
            }

        order_id, _intent_id, _cl_id, order_public_id = (
            _insert_close_order_and_intent(conn, stack, current)
        )
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE position_protections
                SET fallback_order_id = %s,
                    cancel_requested_at = COALESCE(cancel_requested_at, NOW()),
                    fallback_requested_at = COALESCE(fallback_requested_at, NOW()),
                    status = 'FALLBACK_CLOSE',
                    updated_at = NOW()
                WHERE id = %s
                """,
                (order_id, current["id"]),
            )
        result = {
            "applied": True,
            "code": "CLOSE_SUBMITTED",
            "retryable": False,
            "statusBefore": status_before,
            "statusAfter": "FALLBACK_CLOSE",
            "orderPublicId": order_public_id,
            "outcome": "CLOSE_SUBMITTED",
        }
        _update_action("APPLIED", result, applied=True)
        _insert_event(
            "fallback_submitted",
            {
                "actionId": action_row["id"] if action_row else None,
                "outcome": "CLOSE_SUBMITTED",
                "statusBefore": status_before,
                "statusAfter": "FALLBACK_CLOSE",
                "orderPublicId": order_public_id,
            },
        )
        conn.commit()
        return {
            "applied": True,
            "code": "CLOSE_SUBMITTED",
            "retryable": False,
            "statusBefore": status_before,
            "statusAfter": "FALLBACK_CLOSE",
            "orderPublicId": order_public_id,
        }
    finally:
        conn.close()


def _make_fallback_handler(protection_public_id: str, stack, calls: list, *, fail_codes: list[str] | None = None):
    failure_queue: list[str] = list(fail_codes or [])

    def handler(payload: dict) -> dict:
        calls.append(dict(payload))
        if str(payload.get("action")) != "FALLBACK_CLOSE":
            return {
                "applied": False,
                "code": "UNSUPPORTED_ACTION",
                "retryable": False,
                "statusBefore": None,
                "statusAfter": None,
                "orderPublicId": None,
            }
        conn = db.connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT * FROM position_protections
                    WHERE public_id = %s::uuid
                    """,
                    (protection_public_id,),
                )
                row = cur.fetchone()
        finally:
            if not conn.closed:
                try:
                    conn.rollback()
                except Exception:
                    pass
                conn.close()
        if row is None:
            return {
                "applied": False,
                "code": "NOT_FOUND",
                "retryable": False,
                "statusBefore": None,
                "statusAfter": None,
                "orderPublicId": None,
            }
        return _handle_fallback_java_side(
            stack,
            dict(row),
            payload,
            fail_codes=failure_queue if failure_queue else None,
        )

    handler.fail_codes = failure_queue  # type: ignore[attr-defined]
    return handler


# ---------------------------------------------------------------------------
# ① 正常全链路
# ---------------------------------------------------------------------------


def test_protection_full_chain_attach_tp_trigger_cancel_sl_book_and_close(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]

    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["attached"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHED"
    assert int(p["contracts"]) == 3
    assert D(str(p["contract_value"])) == D("0.001")
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2
    sl = _latest_leg(legs, "STOP_LOSS")
    tp = _latest_leg(legs, "TAKE_PROFIT")
    assert sl is not None and tp is not None
    assert sl["status"] == "OPEN" and tp["status"] == "OPEN"
    assert sl["side"] == "SELL" and sl["pos_side"] == "long"
    assert sl["attempt_no"] == 1 and tp["attempt_no"] == 1
    assert sl["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "STOP_LOSS", 1
    )
    assert tp["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "TAKE_PROFIT", 1
    )
    assert len(sl["client_order_id"]) == 14
    assert D(str(sl["contracts"])) == D("3")
    assert D(str(sl["base_quantity"])) == D("0.003")
    assert D(str(sl["trigger_price"])) == D("90000")
    assert D(str(tp["trigger_price"])) == D("110000")

    # 替身挂单列表恰 2 条且字段正确
    pending = stack.fake.trigger_pending(DEEPCOIN_INST)
    assert len(pending) == 2
    by_ord = {row["ordId"]: row for row in pending}
    assert set(by_ord) == {sl["venue_order_id"], tp["venue_order_id"]}
    sl_row = by_ord[sl["venue_order_id"]]
    assert sl_row["side"] == "sell" and sl_row["posSide"] == "long"
    assert sl_row["triggerPx"] == "90000" and sl_row["sz"] == "3"
    assert sl_row["clOrdId"] == sl["client_order_id"]
    tp_row = by_ord[tp["venue_order_id"]]
    assert tp_row["triggerPx"] == "110000" and tp_row["sz"] == "3"
    assert tp_row["clOrdId"] == tp["client_order_id"]

    # 本地 orders 行（非 NEW、PROTECTION、无 intent）
    assert sl["order_id"] is not None and tp["order_id"] is not None
    sl_order = base._fetch_order(fx.conn, sl["order_id"])
    tp_order = base._fetch_order(fx.conn, tp["order_id"])
    for order in (sl_order, tp_order):
        assert order["order_source"] == "PROTECTION"
        assert order["order_type"] == "MARKET"
        assert order["position_effect"] == "CLOSE"
        assert order["mode"] == "LIVE"
        assert order["status"] == "SUBMITTED"
        assert order["status"] != "NEW"
        assert order["auto_executed"] is False
        assert order["trade_task_id"] == fx.trade_task_id
        assert D(str(order["quantity"])) == D("0.003")
        with fx.conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS n FROM order_submit_intents WHERE order_id = %s",
                (order["id"],),
            )
            assert int(cur.fetchone()["n"]) == 0
    fx.conn.commit()
    assert D(str(sl_order["price"])) == D("90000")
    assert D(str(tp_order["price"])) == D("110000")

    event_types = [e["event_type"] for e in _events(fx.conn, pid)]
    for expected in (
        "attach_started",
        "leg_created",
        "leg_submitted",
        "leg_accepted",
        "attached",
    ):
        assert expected in event_types
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2

    # 触发止盈：替身生成同 ordId 市价成交并入历史
    triggered = stack.fake.tick("110000", DEEPCOIN_INST)
    assert len(triggered) == 1
    assert triggered[0]["ordId"] == tp["venue_order_id"]

    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    assert counts2["fills_booked"] == 1
    assert counts2["closed"] == 1
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "CLOSED"
    assert p2["closed_at"] is not None
    legs2 = _legs(fx.conn, pid)
    tp2 = _latest_leg(legs2, "TAKE_PROFIT")
    sl2 = _latest_leg(legs2, "STOP_LOSS")
    assert tp2["status"] == "FILLED"
    assert sl2["status"] == "CANCELLED"
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    assert stack.fake.trigger_history(DEEPCOIN_INST)[0]["triggerTime"] != "0"

    # 独立 Decimal 复算：开多 3 张 @100000 费 0.09；平 3 张 @110000 费 0.099
    entry_fee = D("0.09")
    close_fee = D("3") * D("0.001") * D("110000") * D("0.0003")
    assert close_fee == D("0.099")
    margin_release = D("60")
    realized_pnl = (D("110000") - D("100000")) * D("0.003")
    assert realized_pnl == D("30")
    expected_cash = (
        D("1000") - margin_release - entry_fee + margin_release + realized_pnl - close_fee
    )
    assert expected_cash == D("1029.811")
    assert base._positions(fx.conn, fx.account_id) == []
    assert base._cash(fx.conn, fx.account_id) == expected_cash

    fills = base._fills(fx.conn, tp["order_id"])
    assert len(fills) == 1
    fill = fills[0]
    assert D(str(fill["quantity"])) == D("0.003")
    assert D(str(fill["price"])) == D("110000")
    assert D(str(fill["fee"])) == close_fee
    assert D(str(fill["realized_pnl"])) == realized_pnl
    assert fill["position_effect"] == "CLOSE"
    assert fill["direction"] == "LONG"
    assert int(fill["leverage"]) == 5
    assert D(str(fill["contracts"])) == D("3")
    assert fill["venue"] == "DEEPCOIN"
    assert fill["fee_ccy"] == "USDT"
    close_fake_row = next(
        f for f in stack.fake.fills if f["ordId"] == tp["venue_order_id"]
    )
    assert fill["venue_trade_id"] == close_fake_row["tradeId"]

    tp_order2 = base._fetch_order(fx.conn, tp2["order_id"])
    assert tp_order2["status"] == "FILLED"
    assert D(str(tp_order2["price"])) == D("110000")
    sl_order2 = base._fetch_order(fx.conn, sl2["order_id"])
    assert sl_order2["status"] == "CANCELLED"

    event_types2 = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "leg_triggered" in event_types2
    assert "sibling_cancelled" in event_types2
    assert "fill_booked" in event_types2
    assert "closed" in event_types2
    # 本地账本与替身成交一致
    fake_fills = stack.fake.fills
    assert len(fake_fills) == 2  # 入场 + 止盈平仓
    close_fake = [f for f in fake_fills if f["ordId"] == tp["venue_order_id"]]
    assert len(close_fake) == 1
    assert D(close_fake[0]["fillPx"]) == D("110000")
    assert D(close_fake[0]["fillSz"]) == D("3")
    assert D(close_fake[0]["fee"]) == close_fee


# ---------------------------------------------------------------------------
# ② 部分成交后 resize
# ---------------------------------------------------------------------------


def test_protection_resize_after_partial_entry_then_additional_fill(fx, stack):
    entry_order_id, entry_intent_id, entry_cl = fx.insert_order_intent(
        fx.conn, contracts="2", planned_base_qty="0.002"
    )
    pid, _public_id = _seed_protection(
        fx.conn,
        fx,
        entry_order_id,
        planned_quantity="0.002",
        contracts="2",
    )
    base._claim_and_process(fx.conn, entry_order_id)
    stack.fake.fill_order(entry_cl, 1, "100000", "0.03")
    real_execution.reconcile_real_intents(fx.conn)
    assert D(str(base._positions(fx.conn, fx.account_id)[0]["quantity"])) == D("0.001")

    _scan(fx)
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHED"
    assert int(p["contracts"]) == 1
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2
    assert all(str(l["status"]) == "OPEN" for l in legs)
    assert all(D(str(l["contracts"])) == D("1") for l in legs)
    assert {
        row["sz"] for row in stack.fake.trigger_pending(DEEPCOIN_INST)
    } == {"1"}

    # 第二笔入场成交：持仓 1 张 -> 2 张，触发 resize（撤旧腿并新代次重挂）
    stack.fake.fill_order(entry_cl, 1, "101000", "0.0303")
    real_execution.reconcile_real_intents(fx.conn)
    positions = base._positions(fx.conn, fx.account_id)
    assert D(str(positions[0]["quantity"])) == D("0.002")

    counts = _scan(fx)
    assert counts["errors"] == 0
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "ATTACHED"
    assert int(p2["contracts"]) == 2
    legs2 = _legs(fx.conn, pid)
    assert len(legs2) == 4
    sl_old = [l for l in legs2 if l["leg_type"] == "STOP_LOSS" and l["attempt_no"] == 1][0]
    tp_old = [l for l in legs2 if l["leg_type"] == "TAKE_PROFIT" and l["attempt_no"] == 1][0]
    sl_new = _latest_leg(legs2, "STOP_LOSS")
    tp_new = _latest_leg(legs2, "TAKE_PROFIT")
    assert sl_old["status"] == "CANCELLED"
    assert tp_old["status"] == "CANCELLED"
    assert sl_new["attempt_no"] == 2 and tp_new["attempt_no"] == 2
    assert sl_new["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "STOP_LOSS", 2
    )
    assert tp_new["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "TAKE_PROFIT", 2
    )
    assert str(sl_new["status"]) == "OPEN" and str(tp_new["status"]) == "OPEN"
    assert D(str(sl_new["contracts"])) == D("2")
    assert D(str(sl_new["base_quantity"])) == D("0.002")
    pending = stack.fake.trigger_pending(DEEPCOIN_INST)
    assert len(pending) == 2
    assert {row["sz"] for row in pending} == {"2"}
    assert {row["ordId"] for row in pending} == {
        sl_new["venue_order_id"],
        tp_new["venue_order_id"],
    }
    event_types = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "resize_started" in event_types
    # 旧订单行 CANCELLED，新订单行 SUBMITTED
    assert base._fetch_order(fx.conn, sl_old["order_id"])["status"] == "CANCELLED"
    assert base._fetch_order(fx.conn, sl_new["order_id"])["status"] == "SUBMITTED"


# ---------------------------------------------------------------------------
# ③ 重复轮询 / 重启 / 重复入账
# ---------------------------------------------------------------------------


def test_protection_repeated_scans_and_restart_are_idempotent(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    _scan(fx)
    conn2 = db.connect()
    try:
        protection.run_protection_scan(conn2)
    finally:
        conn2.close()
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2
    tp = _latest_leg(legs, "TAKE_PROFIT")
    stack.fake.tick("110000", DEEPCOIN_INST)
    _scan(fx)
    _scan(fx)
    conn3 = db.connect()
    try:
        protection.run_protection_scan(conn3)
    finally:
        conn3.close()
    p = _protection(fx.conn, pid)
    assert p["status"] == "CLOSED"
    assert len(_legs(fx.conn, pid)) == 2
    assert len(base._fills(fx.conn, tp["order_id"])) == 1
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2
    # 同一成交再入账返回 DUPLICATE
    fill_row = stack.fake.fills[-1]
    assert db.apply_protection_fill(fx.conn, int(tp["id"]), fill_row) == "DUPLICATE"
    assert len(base._fills(fx.conn, tp["order_id"])) == 1
    assert base._positions(fx.conn, fx.account_id) == []


# ---------------------------------------------------------------------------
# ④ 两腿都成交与超卖
# ---------------------------------------------------------------------------


def test_protection_both_legs_fill_booked_without_oversell(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl = _latest_leg(legs, "STOP_LOSS")
    tp = _latest_leg(legs, "TAKE_PROFIT")
    # 两腿在扫描前各自部分成交 1 张（合计 2 张 <= 持仓 3 张）
    stack.fake.tick("110000", DEEPCOIN_INST, contracts=1)
    stack.fake.tick("90000", DEEPCOIN_INST, contracts=1)
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fills_booked"] == 2
    assert counts["oversell_detected"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "TRIGGERED"
    assert p["last_error"] is None
    leg_map = {int(l["id"]): l for l in _legs(fx.conn, pid)}
    # R29 F-49：部分成交后残余委托已撤并确认 -> 腿终态 CANCELLED（保留已入账成交）
    assert leg_map[int(sl["id"])]["status"] == "CANCELLED"
    assert leg_map[int(tp["id"])]["status"] == "CANCELLED"
    assert leg_map[int(sl["id"])]["error_code"] == "RESIDUAL_CANCELLED"
    assert leg_map[int(tp["id"])]["error_code"] == "RESIDUAL_CANCELLED"
    assert D(str(leg_map[int(sl["id"])]["filled_contracts"])) == D("1")
    assert D(str(leg_map[int(tp["id"])]["filled_contracts"])) == D("1")
    for leg_id in (sl["venue_order_id"], tp["venue_order_id"]):
        assert stack.fake.orders[leg_id]["state"] == "canceled"
    positions = base._positions(fx.conn, fx.account_id)
    assert len(positions) == 1
    assert D(str(positions[0]["quantity"])) == D("0.001")
    assert D(str(positions[0]["margin"])) == D("20")
    # 独立复算现金
    entry_fee = D("0.09")
    sl_fee = D("1") * D("0.001") * D("90000") * D("0.0003")
    tp_fee = D("1") * D("0.001") * D("110000") * D("0.0003")
    cash = D("1000") - D("60") - entry_fee
    # 止损平 1 张 @90000：释放 20，pnl -10，费 0.027
    cash += D("20") + (D("90000") - D("100000")) * D("0.001") - sl_fee
    # 止盈平 1 张 @110000：释放 20，pnl 10，费 0.033
    cash += D("20") + (D("110000") - D("100000")) * D("0.001") - tp_fee
    assert base._cash(fx.conn, fx.account_id) == cash
    assert len(base._fills(fx.conn, sl["order_id"])) == 1
    assert len(base._fills(fx.conn, tp["order_id"])) == 1
    event_types = [e["event_type"] for e in _events(fx.conn, pid)]
    assert event_types.count("fill_booked") == 2
    assert event_types.count("leg_residual_cancelled") == 2
    assert "oversell_detected" not in event_types
    assert "naked_detected" in event_types  # 残余 1 张无 OPEN 保护


def test_protection_oversell_detected_marks_manual_review(fx, stack):
    seed = _entry_and_position(fx, stack, contracts="1", base_qty="0.001", fill_contracts="1", fee="0.03")
    pid = seed["protection_id"]
    _scan(fx)
    # 两腿都全量成交 1 张，但任务持仓只有 1 张 -> 第二笔超卖
    stack.fake.tick("110000", DEEPCOIN_INST)
    stack.fake.tick("90000", DEEPCOIN_INST)
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["oversell_detected"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "OVERSELL_DETECTED"
    events = _events(fx.conn, pid, "oversell_detected")
    assert len(events) == 1
    detail = events[0]["detail"]
    assert "tradeId" in detail
    for key in ("fillQty", "positionRemaining", "excess"):
        assert key in detail
    assert D(str(detail["fillQty"])) == D("1")
    assert D(str(detail["positionRemaining"])) == D("0")
    assert D(str(detail["excess"])) == D("1")
    # F-63 真实断言：只入账一笔、成交总量 1 张、持仓不为负
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*) AS n, COALESCE(SUM(quantity), 0) AS qty,
                   COALESCE(SUM(contracts), 0) AS contracts
            FROM fills
            WHERE order_id IN (
                SELECT id FROM orders
                WHERE trade_task_id = %s
                  AND order_source = 'PROTECTION'
                  AND position_effect = 'CLOSE'
            )
            """,
            (fx.trade_task_id,),
        )
        fill_row = dict(cur.fetchone())
        cur.execute(
            """
            SELECT COALESCE(SUM(quantity), 0) AS qty
            FROM positions
            WHERE trade_task_id = %s
            """,
            (fx.trade_task_id,),
        )
        pos_qty = D(str(cur.fetchone()["qty"]))
    fx.conn.commit()
    assert int(fill_row["n"]) == 1
    assert D(str(fill_row["qty"])) == D("0.001")
    assert D(str(fill_row["contracts"])) == D("1")
    assert pos_qty == D("0")
    assert pos_qty >= D("0")
    assert base._positions(fx.conn, fx.account_id) == []
    assert stack.fake.fills[-1]["ordId"] in {
        l["venue_order_id"] for l in _legs(fx.conn, pid)
    }
    # 重复扫描不重复记账/不重复写 oversell_detected
    _scan(fx)
    assert len(_events(fx.conn, pid, "oversell_detected")) == 1
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM fills
            WHERE order_id IN (
                SELECT id FROM orders
                WHERE trade_task_id = %s AND order_source = 'PROTECTION'
            )
            """,
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 1
    fx.conn.commit()


# ---------------------------------------------------------------------------
# ⑤ 单腿失败 -> 重试 / 耗尽
# ---------------------------------------------------------------------------


def test_protection_retryable_failure_third_retry_succeeds_no_fallback(fx, stack):
    entry_order_id, _intent, entry_cl = fx.insert_order_intent(fx.conn)
    pid, _public_id = _seed_protection(fx.conn, fx, entry_order_id, max_retries=3)
    base._claim_and_process(fx.conn, entry_order_id)
    stack.fake.fill_order(entry_cl, 3, "100000", "0.09")
    real_execution.reconcile_real_intents(fx.conn)
    # 前三次止损挂单可重试拒绝 31，第 4 次（第 3 次重试）成功
    for attempt in (1, 2, 3):
        cid = protection.format_trigger_client_order_id(pid, "STOP_LOSS", attempt)
        stack.fake.set_trigger_behavior("reject:31", cid)
    # 额外保险：第 4 次显式 accept
    stack.fake.set_trigger_behavior(
        "accept", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 4)
    )
    for expected_retry in (1, 2, 3):
        counts = _scan(fx)
        assert counts["errors"] == 0
        p = _protection(fx.conn, pid)
        assert p["status"] == "RETRY_WAIT"
        assert int(p["retry_count"]) == expected_retry
    counts4 = _scan(fx)
    assert counts4["errors"] == 0
    p4 = _protection(fx.conn, pid)
    assert p4["status"] == "ATTACHED"
    assert int(p4["retry_count"]) == 3
    legs = _legs(fx.conn, pid)
    sl_legs = [l for l in legs if l["leg_type"] == "STOP_LOSS"]
    assert len(sl_legs) == 4
    assert [l["status"] for l in sl_legs[:3]] == ["REJECTED", "REJECTED", "REJECTED"]
    assert sl_legs[3]["status"] == "OPEN"
    assert sl_legs[3]["attempt_no"] == 4
    assert sl_legs[3]["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "STOP_LOSS", 4
    )
    # 未进入兜底
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM protection_actions WHERE protection_id = %s",
            (pid,),
        )
        assert int(cur.fetchone()["n"]) == 0
    fx.conn.commit()
    event_types = [e["event_type"] for e in _events(fx.conn, pid)]
    assert event_types.count("retry_scheduled") == 3
    assert "retry_exhausted" not in event_types
    assert "fallback_requested" not in event_types
    assert event_types.count("leg_rejected") == 3
    assert "attached" in event_types


def test_protection_retryable_then_exhausted_and_non_retryable_alert_only(fx, stack):
    # A) 可重试码 31，max_retries=1：两代失败后耗尽 -> ALERT_ONLY
    entry_order_id, _intent, entry_cl = fx.insert_order_intent(fx.conn)
    pid, _pub = _seed_protection(
        fx.conn,
        fx,
        entry_order_id,
        max_retries=1,
        fallback_mode="ALERT_ONLY",
    )
    base._claim_and_process(fx.conn, entry_order_id)
    stack.fake.fill_order(entry_cl, 3, "100000", "0.09")
    real_execution.reconcile_real_intents(fx.conn)
    stack.fake.set_trigger_behavior(
        "reject:31", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    stack.fake.set_trigger_behavior(
        "reject:31", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 2)
    )
    _scan(fx)
    assert _protection(fx.conn, pid)["status"] == "RETRY_WAIT"
    _scan(fx)
    p = _protection(fx.conn, pid)
    assert p["status"] == "ALERT_ONLY"
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2  # 两代 STOP_LOSS 都被拒绝；TP 从未创建
    assert all(l["status"] == "REJECTED" for l in legs)
    assert all(l["leg_type"] == "STOP_LOSS" for l in legs)
    event_types = [e["event_type"] for e in _events(fx.conn, pid)]
    assert event_types.count("retry_scheduled") == 1
    assert event_types.count("retry_exhausted") == 1
    assert "alert_only_accepted" in event_types

    # B) 不可重试码 44：立即耗尽，不重试
    entry2, _intent2, entry_cl2 = fx.insert_order_intent(
        fx.conn, contracts="1", planned_base_qty="0.001"
    )
    pid2, _pub2 = _seed_protection(
        fx.conn,
        fx,
        entry2,
        stop="90000",
        max_retries=3,
        fallback_mode="ALERT_ONLY",
        planned_quantity="0.001",
        contracts="1",
    )
    base._claim_and_process(fx.conn, entry2)
    stack.fake.fill_order(entry_cl2, 1, "100000", "0.03")
    real_execution.reconcile_real_intents(fx.conn)
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid2, "STOP_LOSS", 1)
    )
    _scan(fx)
    p2 = _protection(fx.conn, pid2)
    assert p2["status"] == "ALERT_ONLY"
    assert int(p2["retry_count"]) == 0
    legs2 = _legs(fx.conn, pid2)
    assert len(legs2) == 1 and legs2[0]["status"] == "REJECTED"
    assert legs2[0]["error_code"] == "44"
    events2 = _events(fx.conn, pid2)
    assert [e["event_type"] for e in events2].count("retry_scheduled") == 0
    assert [e["event_type"] for e in events2].count("retry_exhausted") == 1


# ---------------------------------------------------------------------------
# ⑥ 停用保持 / 既有平仓归零 / cancel_requested_at 优先撤腿
# ---------------------------------------------------------------------------


def test_protection_survives_disable_and_converges_after_existing_close_path(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    assert _protection(fx.conn, pid)["status"] == "ATTACHED"
    with fx.conn.cursor() as cur:
        cur.execute(
            "UPDATE trade_tasks SET enabled = FALSE WHERE id = %s",
            (fx.trade_task_id,),
        )
    fx.conn.commit()
    _scan(fx)
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHED"
    legs = _legs(fx.conn, pid)
    assert all(l["status"] == "OPEN" for l in legs)
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 2
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2

    # 既有真实平仓链路把本任务持仓平掉归零
    close_order, close_intent, close_cl = fx.insert_order_intent(
        fx.conn,
        direction="LONG",
        position_effect="CLOSE",
        contracts="3",
        planned_base_qty="0.003",
    )
    base._claim_and_process(fx.conn, close_order)
    stack.fake.fill_order(close_cl, 3, "110000", "0.099")
    real_execution.reconcile_real_intents(fx.conn)
    assert base._positions(fx.conn, fx.account_id) == []

    counts = _scan(fx)
    assert counts["errors"] == 0
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "CLOSED"
    legs2 = _legs(fx.conn, pid)
    assert all(l["status"] == "CANCELLED" for l in legs2)
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    for leg in legs2:
        assert base._fetch_order(fx.conn, leg["order_id"])["status"] == "CANCELLED"
    event_types = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "leg_cancelled" in event_types
    assert "closed" in event_types


def test_protection_cancel_latch_with_inflight_close_alerts_then_self_heals(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    assert _protection(fx.conn, pid)["status"] == "ATTACHED"
    # 构造在途全平单（非 PROTECTION/CLOSE/NEW），并模拟旧闩锁 set
    close_order_id, close_intent_id, _cl, _pub = _insert_close_order_and_intent(
        fx.conn, stack, _protection(fx.conn, pid)
    )
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET cancel_requested_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    # 在途平仓单存在：撤活腿但不重挂，且不得因闩锁静默裸仓告警
    assert p["cancel_requested_at"] is not None
    assert p["status"] == "ATTACHED"
    assert p["naked_since"] is not None
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2
    assert all(l["status"] == "CANCELLED" for l in legs)
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2
    event_types = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "naked_detected" in event_types
    assert "cancel_latch_cleared" not in event_types
    _scan(fx)
    assert len(_legs(fx.conn, pid)) == 2
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2

    # 在途平仓单终态（撤销）且持仓仍 >0 -> 闩锁自愈并重挂新代次
    with fx.conn.cursor() as cur:
        cur.execute(
            "UPDATE orders SET status = 'CANCELLED' WHERE id = %s",
            (close_order_id,),
        )
        cur.execute(
            "UPDATE order_submit_intents SET state = 'CANCELED' WHERE id = %s",
            (close_intent_id,),
        )
    fx.conn.commit()
    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    p2 = _protection(fx.conn, pid)
    assert p2["cancel_requested_at"] is None
    assert p2["status"] == "ATTACHED"
    legs2 = _legs(fx.conn, pid)
    assert len(legs2) == 4
    sl_new = _latest_leg(legs2, "STOP_LOSS")
    tp_new = _latest_leg(legs2, "TAKE_PROFIT")
    assert sl_new["attempt_no"] == 2 and sl_new["status"] == "OPEN"
    assert tp_new["attempt_no"] == 2 and tp_new["status"] == "OPEN"
    assert sl_new["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "STOP_LOSS", 2
    )
    assert tp_new["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "TAKE_PROFIT", 2
    )
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 4
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 2
    events2 = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "cancel_latch_cleared" in events2


# ---------------------------------------------------------------------------
# ⑦ 与 reconcile_real_intents 共存 / 同轮反复
# ---------------------------------------------------------------------------


def test_protection_coexists_with_reconcile_real_intents_repeatedly(fx, stack):
    """真实并发：保护扫描与 reconcile_real_intents 双线程双连接共存不重复。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _concurrent_reconcile_and_scan_rounds(fx, rounds=3)
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2
    assert all(l["status"] == "OPEN" for l in legs)
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 2

    stack.fake.tick("110000", DEEPCOIN_INST)
    _concurrent_reconcile_and_scan_rounds(fx, rounds=3)
    p = _protection(fx.conn, pid)
    assert p["status"] == "CLOSED"
    assert len(_legs(fx.conn, pid)) == 2
    assert base._positions(fx.conn, fx.account_id) == []
    tp_leg = _latest_leg(_legs(fx.conn, pid), "TAKE_PROFIT")
    assert len(base._fills(fx.conn, tp_leg["order_id"])) == 1
    # 保护腿没有占用 order_submit_intents（仅入场单一条）
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM order_submit_intents WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 1
    fx.conn.commit()


# ---------------------------------------------------------------------------
# R28-4: 重试耗尽 + FULL_CLOSE 自动兜底（D3 隔离）
# ---------------------------------------------------------------------------


def test_protection_retry_exhausted_full_close_auto_fallback_only_this_task(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    # D3：同账户同标的另一交易任务持仓 2 张，不得被触碰
    with fx.conn.cursor() as cur:
        other_task_id = fx._insert_trade_task(cur)
        cur.execute(
            """
            INSERT INTO positions (
                account_id, instrument_id, allocation_id, quantity, avg_price,
                strategy_id, direction, leverage, margin, trade_task_id
            ) VALUES (
                %s, %s, (SELECT allocation_id FROM trade_tasks WHERE id = %s),
                0.002, 100000, NULL, 'LONG', 5, 40, %s
            )
            """,
            (
                fx.account_id,
                MARKET_INSTRUMENT,
                other_task_id,
                other_task_id,
            ),
        )
    fx.conn.commit()
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    calls: list[dict] = []
    stack.admission.protection_actions_handler = _make_fallback_handler(
        seed["protection_public_id"], stack, calls
    )

    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fallback_requested"] == 1
    assert counts["fallbacks_submitted"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "FALLBACK_CLOSE"
    assert p["fallback_order_id"] is not None
    assert p["cancel_requested_at"] is not None
    assert p["fallback_requested_at"] is not None
    close_order_id = int(p["fallback_order_id"])

    # protection_actions 恰一条 SYSTEM FALLBACK_CLOSE auto-fallback APPLIED
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT * FROM protection_actions
            WHERE protection_id = %s
            ORDER BY id
            """,
            (pid,),
        )
        actions = [dict(r) for r in cur.fetchall()]
    fx.conn.commit()
    assert len(actions) == 1
    action = actions[0]
    assert action["actor"] == "SYSTEM"
    assert action["action"] == "FALLBACK_CLOSE"
    assert action["idempotency_key"] == "auto-fallback-1"
    assert action["status"] == "APPLIED"
    assert action["result"]["orderPublicId"]
    assert len(calls) == 1
    assert len(stack.admission.protection_actions_seen) == 1
    assert stack.admission.protection_actions_seen[0]["payload"]["action"] == "FALLBACK_CLOSE"
    assert stack.admission.protection_actions_seen[0]["payload"]["idempotencyKey"] == "auto-fallback-1"
    events = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "fallback_requested" in events
    # C5：fallback_submitted 仅由 Java 侧写一次；Python 写 fallback_dispatch_outcome
    assert events.count("fallback_submitted") == 1
    assert events.count("fallback_dispatch_outcome") == 1
    assert "fallback_failed" not in events
    assert "retry_exhausted" in events
    outcome_evt = _events(fx.conn, pid, "fallback_dispatch_outcome")[0]
    assert outcome_evt["detail"]["applied"] is True
    assert outcome_evt["detail"]["code"] == "CLOSE_SUBMITTED"

    # 全平单与 intent 仅为本任务创建（按既有真实平仓链路）
    close_order = base._fetch_order(fx.conn, close_order_id)
    assert close_order["position_effect"] == "CLOSE"
    assert close_order["trade_task_id"] == fx.trade_task_id
    assert close_order["status"] == "NEW"
    assert D(str(close_order["quantity"])) == D("0.003")
    close_intent = base._fetch_intent(
        fx.conn,
        int(
            _query_one(
                fx.conn,
                "SELECT id FROM order_submit_intents WHERE order_id = %s",
                (close_order_id,),
            )["id"]
        ),
    )
    assert close_intent["state"] == "PENDING"
    assert close_intent["position_effect"] == "CLOSE"
    assert D(str(close_intent["contracts"])) == D("3")
    # 同账户另一任务持仓与订单完全不变
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT * FROM positions WHERE trade_task_id = %s ORDER BY id
            """,
            (other_task_id,),
        )
        other_positions = [dict(r) for r in cur.fetchall()]
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (other_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 0
        cur.execute(
            "SELECT COUNT(*) AS n FROM order_submit_intents WHERE trade_task_id = %s",
            (other_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 0
    fx.conn.commit()
    assert len(other_positions) == 1
    assert D(str(other_positions[0]["quantity"])) == D("0.002")
    assert D(str(other_positions[0]["margin"])) == D("40")

    # 重复扫描不得创建第二张全平单/重复调用动作接口
    _scan(fx)
    assert len(calls) == 1
    assert len(stack.admission.protection_actions_seen) == 1
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        # 1 张入场单 + 1 张全平单（止损腿被拒绝未建本地订单行）
        assert int(cur.fetchone()["n"]) == 2
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM order_submit_intents
            WHERE trade_task_id = %s
            """,
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 2
    fx.conn.commit()

    # 兜底在途超时 -> naked_alert（保持 FALLBACK_CLOSE）
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET fallback_requested_at = NOW() - INTERVAL '200 seconds'
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    _scan(fx)
    assert _protection(fx.conn, pid)["status"] == "FALLBACK_CLOSE"
    fallback_alerts = [
        e
        for e in _events(fx.conn, pid, "naked_alert")
        if (e["detail"] or {}).get("reason") == "FALLBACK_TIMEOUT"
    ]
    assert len(fallback_alerts) == 1
    assert len(calls) == 1

    # 既有提交器发出全平单 -> 替身成交 -> 账本入账 -> 持仓归零 -> CLOSED
    base._claim_and_process(fx.conn, close_order_id)
    sent = next(
        order
        for order in stack.fake.orders.values()
        if order["clOrdId"] == close_intent["client_order_id"]
    )
    assert sent["side"] == "sell" and sent["posSide"] == "long"
    assert sent["sz"] == "3"
    close_fee = D("3") * D("0.001") * D("110000") * D("0.0003")
    stack.fake.fill_order(close_intent["client_order_id"], 3, "110000", str(close_fee))
    real_execution.reconcile_real_intents(fx.conn)
    assert D(str(base._positions(fx.conn, fx.account_id)[0]["trade_task_id"])) == D(
        str(other_task_id)
    )
    # 只剩另一任务持仓
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT trade_task_id, quantity FROM positions WHERE account_id = %s",
            (fx.account_id,),
        )
        pos_rows = [dict(r) for r in cur.fetchall()]
    fx.conn.commit()
    assert len(pos_rows) == 1
    assert int(pos_rows[0]["trade_task_id"]) == other_task_id
    assert D(str(pos_rows[0]["quantity"])) == D("0.002")
    # 独立复算本任务平仓后现金：1000 - 60 - 0.09 + 60 + 30 - 0.099
    expected_cash = D("1000") - D("60") - D("0.09") + D("60") + D("30") - close_fee
    assert base._cash(fx.conn, fx.account_id) == expected_cash
    # 保护从未触发成交，实际替身成交=入场 1 + 平仓 1 = 2
    assert len(stack.fake.fills) == 2

    counts_final = _scan(fx)
    assert counts_final["closed"] == 1
    p_final = _protection(fx.conn, pid)
    assert p_final["status"] == "CLOSED"
    final_events = [e["event_type"] for e in _events(fx.conn, pid)]
    assert final_events.count("fallback_filled") == 1
    assert "closed" in final_events
    # 保护腿残余检查：止损腿被拒（无 OPEN），替身挂单为空
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    # 本地账本与替身一致：下单序列/成交数与本地 orders/fills 对齐
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM fills
            WHERE order_id IN (SELECT id FROM orders WHERE account_id = %s)
            """,
            (fx.account_id,),
        )
        assert int(cur.fetchone()["n"]) == 2
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM orders
            WHERE account_id = %s
            """,
            (fx.account_id,),
        )
        # 本地订单：入场单 + 全平单（另一任务/无归属无订单）
        assert int(cur.fetchone()["n"]) == 2
    fx.conn.commit()
    assert len(stack.fake.fills) == 2


def _query_one(conn, sql: str, params) -> dict:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
    conn.commit()
    assert row is not None
    return dict(row)


def test_protection_external_cancel_recovers_then_exhausts_to_fallback(fx, stack):
    seed = _entry_and_position(fx, stack, max_retries=1)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl1 = _latest_leg(legs, "STOP_LOSS")
    # 外部撤销止损腿 -> 可重试 -> 新一代次重挂成功
    stack.fake.cancel_trigger_order(sl1["venue_order_id"])
    _scan(fx)
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHED"
    assert int(p["retry_count"]) == 1
    legs2 = _legs(fx.conn, pid)
    sl1_now = [l for l in legs2 if int(l["id"]) == int(sl1["id"])][0]
    sl2 = _latest_leg(legs2, "STOP_LOSS")
    assert sl1_now["status"] == "CANCELLED"
    assert sl1_now["error_code"] == "CANCELLED_EXTERNALLY"
    assert sl2["attempt_no"] == 2 and sl2["status"] == "OPEN"
    assert sl2["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "STOP_LOSS", 2
    )
    events = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "leg_cancelled_externally" in events
    assert "retry_scheduled" in events

    # 再次外部撤腿 -> retry_count == max_retries -> 耗尽 -> 自动兜底
    stack.fake.cancel_trigger_order(sl2["venue_order_id"])
    calls: list[dict] = []
    stack.admission.protection_actions_handler = _make_fallback_handler(
        seed["protection_public_id"], stack, calls
    )
    _scan(fx)
    p3 = _protection(fx.conn, pid)
    assert p3["status"] == "FALLBACK_CLOSE"
    assert p3["fallback_order_id"] is not None
    assert len(calls) == 1
    assert "retry_exhausted" in [e["event_type"] for e in _events(fx.conn, pid)]
    assert "fallback_requested" in [e["event_type"] for e in _events(fx.conn, pid)]


# ---------------------------------------------------------------------------
# R28-4: ALERT_ONLY 不自动平仓 + 人工 FALLBACK_CLOSE
# ---------------------------------------------------------------------------


def test_protection_alert_only_no_auto_close_then_manual_fallback(fx, stack):
    seed = _entry_and_position(fx, stack, max_retries=0, fallback_mode="ALERT_ONLY")
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    calls: list[dict] = []
    stack.admission.protection_actions_handler = _make_fallback_handler(
        seed["protection_public_id"], stack, calls
    )
    _scan(fx)
    p = _protection(fx.conn, pid)
    assert p["status"] == "ALERT_ONLY"
    assert calls == []
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM protection_actions WHERE protection_id = %s",
            (pid,),
        )
        assert int(cur.fetchone()["n"]) == 0
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM orders
            WHERE trade_task_id = %s AND position_effect = 'CLOSE'
            """,
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 0
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM order_submit_intents
            WHERE trade_task_id = %s AND position_effect = 'CLOSE'
            """,
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 0
    fx.conn.commit()
    assert _post_count(stack.fake, "/deepcoin/trade/order") == 1  # 仅入场单

    # 人工 FALLBACK_CLOSE：测试里直接按 Java 处理器效果更新行并建全平单
    p_row = _protection(fx.conn, pid)
    close_order_id, close_intent_id, close_cl, close_public = (
        _insert_close_order_and_intent(fx.conn, stack, p_row)
    )
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'FALLBACK_CLOSE',
                fallback_order_id = %s,
                fallback_requested_at = NOW(),
                cancel_requested_at = NOW(),
                updated_at = NOW()
            WHERE id = %s
            """,
            (close_order_id, pid),
        )
    fx.conn.commit()
    base._claim_and_process(fx.conn, close_order_id)
    stack.fake.fill_order(close_cl, 3, "110000", "0.099")
    real_execution.reconcile_real_intents(fx.conn)
    assert base._positions(fx.conn, fx.account_id) == []
    counts = _scan(fx)
    assert counts["closed"] == 1
    p_final = _protection(fx.conn, pid)
    assert p_final["status"] == "CLOSED"
    final_events = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "fallback_filled" in final_events
    assert "closed" in final_events


# ---------------------------------------------------------------------------
# R28-4: UNKNOWN 不重发、查证收敛、回显关闭超期 MANUAL_REVIEW
# ---------------------------------------------------------------------------


def test_protection_unknown_echo_resolves_open_without_duplicate_create(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    sl_cl = protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    stack.fake.set_trigger_behavior("timeout", sl_cl)
    stack.fake.timeout_hold_sec = 0.25
    # 缩短保护执行器客户端超时
    import tradepulse_runtime.execution_engine.protection as protection_mod

    original_timeout = protection_mod.HTTP_TIMEOUT_SEC
    protection_mod.HTTP_TIMEOUT_SEC = 0.05
    try:
        counts = _scan(fx)
    finally:
        protection_mod.HTTP_TIMEOUT_SEC = original_timeout
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHING"
    legs = _legs(fx.conn, pid)
    assert len(legs) == 1
    sl_leg = legs[0]
    assert sl_leg["leg_type"] == "STOP_LOSS"
    assert sl_leg["status"] == "UNKNOWN"
    assert sl_leg["venue_order_id"] is None
    # 超时但替身已创建：保留 1 条挂单，且未重发
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 1
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1

    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    assert counts2["legs_reconciled"] == 1
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "ATTACHED"
    legs2 = _legs(fx.conn, pid)
    sl_now = [l for l in legs2 if l["leg_type"] == "STOP_LOSS"][0]
    tp_now = [l for l in legs2 if l["leg_type"] == "TAKE_PROFIT"][0]
    assert sl_now["status"] == "OPEN"
    assert sl_now["venue_order_id"] is not None
    assert sl_now["order_id"] is not None
    assert sl_now["client_order_id"] == sl_cl
    assert tp_now["status"] == "OPEN"
    assert len(legs2) == 2
    # 创建请求恰 2 次：止损 1 次（未重发）+ 止盈 1 次
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2
    events = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "leg_unknown" in events
    assert "leg_reconciled" in events
    assert "attached" in events


def test_protection_unknown_without_clordid_echo_stays_unknown_until_manual_review(
    fx, stack, monkeypatch
):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    sl_cl = protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    stack.fake.set_trigger_behavior("timeout", sl_cl)
    stack.fake.timeout_hold_sec = 0.25
    stack.fake.set_trigger_echo_client_order_id(False)
    monkeypatch.setattr(protection, "HTTP_TIMEOUT_SEC", 0.05)
    _scan(fx)
    legs = _legs(fx.conn, pid)
    assert len(legs) == 1 and legs[0]["status"] == "UNKNOWN"
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1
    # 挂单存在但响应不回显 clOrdId 且无 ordId 可比对 -> 保持 UNKNOWN
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET last_error = 'SUBMITTING_TIMEOUT', updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    monkeypatch.setenv(
        "TRADEPULSE_PROTECTION_UNKNOWN_MANUAL_REVIEW_AFTER_SEC", "0"
    )
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["manual_review"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "LEG_UNKNOWN_TIMEOUT"
    legs2 = _legs(fx.conn, pid)
    assert len(legs2) == 1
    assert legs2[0]["status"] == "UNKNOWN"
    assert legs2[0]["venue_order_id"] is None
    unresolved = [
        e
        for e in _events(fx.conn, pid, "leg_reconciled")
        if (e["detail"] or {}).get("unresolved") is True
    ]
    assert len(unresolved) == 1
    assert unresolved[0]["detail"]["previousError"] == "SUBMITTING_TIMEOUT"
    updated_at_before = p["updated_at"]
    # F-79：重复扫描不刷事件、不覆盖 last_error/不做无谓更新
    counts3 = _scan(fx)
    assert counts3["errors"] == 0
    assert counts3["legs_reconciled"] == 0
    assert counts3["manual_review"] == 0
    p_again = _protection(fx.conn, pid)
    assert p_again["last_error"] == "LEG_UNKNOWN_TIMEOUT"
    assert p_again["updated_at"] == updated_at_before
    unresolved_again = [
        e
        for e in _events(fx.conn, pid, "leg_reconciled")
        if (e["detail"] or {}).get("unresolved") is True
    ]
    assert len(unresolved_again) == 1
    # 零次重复创建
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1
    _scan(fx)
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1


def test_protection_unknown_proven_not_created_converges_without_resend(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    sl_cl = protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    # 先放一条无关触发挂单（回显 clOrdId、cTime 早于提交时刻）以满足唯一否定证据口径
    unrelated_cl = protection.format_trigger_client_order_id(pid, "TAKE_PROFIT", 999)
    unrelated_payload = deepcoin.build_trigger_order_payload(
        DEEPCOIN_INST,
        "sell",
        "long",
        1,
        "110000",
        client_order_id=unrelated_cl,
        tick_sz="0.1",
    )
    with stack.fake._lock:
        stack.fake._handle_trigger_place(unrelated_payload)
        unrelated_ord = stack.fake.trigger_orders_by_cl[unrelated_cl]
        stack.fake.trigger_orders[unrelated_ord]["cTime"] = 1700000000000
    stack.fake.set_trigger_behavior("disconnect", sl_cl)
    _scan(fx)
    legs = _legs(fx.conn, pid)
    assert len(legs) == 1 and legs[0]["status"] == "UNKNOWN"
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 1
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "PROVEN_NOT_CREATED"
    legs2 = _legs(fx.conn, pid)
    assert len(legs2) == 1
    assert legs2[0]["status"] == "REJECTED"
    assert legs2[0]["error_code"] == "PROVEN_NOT_CREATED"
    reconciled = [
        e
        for e in _events(fx.conn, pid, "leg_reconciled")
        if (e["detail"] or {}).get("outcome") == "proven_not_created"
    ]
    assert len(reconciled) == 1
    # 未自动新建下一代
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1
    _scan(fx)
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1


# ---------------------------------------------------------------------------
# R28-4: 内部接口不可用保持 FALLBACK_CLOSE 并重试
# ---------------------------------------------------------------------------


def test_protection_fallback_internal_unavailable_keeps_fallback_and_retries(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    stack.admission.protection_actions_fail_status = 500
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fallback_unavailable"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "FALLBACK_CLOSE"
    assert p["fallback_order_id"] is None
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT * FROM protection_actions
            WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
              AND idempotency_key = 'auto-fallback-1'
            """,
            (pid,),
        )
        action = dict(cur.fetchone())
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 1  # 仅入场单
        cur.execute(
            "SELECT COUNT(*) AS n FROM order_submit_intents WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 1
    fx.conn.commit()
    assert action["status"] == "PENDING"
    assert action["result"]["attempts"] == 1
    assert len(stack.admission.protection_actions_seen) == 1
    retry_events = _events(fx.conn, pid, "fallback_retry_scheduled")
    assert len(retry_events) == 1
    assert retry_events[0]["detail"]["attempts"] == 1

    # 内部接口恢复 -> 下一轮按退避重试（背退避 0）调用一次并建单
    calls: list[dict] = []
    stack.admission.protection_actions_fail_status = None
    stack.admission.protection_actions_handler = _make_fallback_handler(
        seed["protection_public_id"], stack, calls
    )
    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    assert counts2["fallbacks_submitted"] == 1
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "FALLBACK_CLOSE"
    assert p2["fallback_order_id"] is not None
    assert len(calls) == 1
    assert len(stack.admission.protection_actions_seen) == 2
    action2 = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
          AND idempotency_key = 'auto-fallback-1'
        """,
        (pid,),
    )
    assert action2["status"] == "APPLIED"
    outcome_events = _events(fx.conn, pid, "fallback_dispatch_outcome")
    assert len(outcome_events) == 1
    assert outcome_events[0]["detail"]["applied"] is True
    assert outcome_events[0]["detail"]["code"] == "CLOSE_SUBMITTED"
    assert len(_events(fx.conn, pid, "fallback_submitted")) == 1
    # 再扫描不重复调用/建单
    _scan(fx)
    assert len(calls) == 1
    assert len(stack.admission.protection_actions_seen) == 2
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 2  # 入场 + 全平
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM order_submit_intents
            WHERE trade_task_id = %s
            """,
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 2
    fx.conn.commit()


# ---------------------------------------------------------------------------
# R28-4: REARM 新代次（先处理未证实撤销旧腿）
# ---------------------------------------------------------------------------


def test_protection_rearm_new_generation_after_cancel_unknown_old_leg(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl_old = _latest_leg(legs, "STOP_LOSS")
    tp_old = _latest_leg(legs, "TAKE_PROFIT")
    old_events = _events(fx.conn, pid)
    # 外部撤掉旧止损腿；本地模拟撤单 UNKNOWN + 保护 MANUAL_REVIEW
    stack.fake.cancel_trigger_order(sl_old["venue_order_id"])
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCEL_UNKNOWN', last_error = 'TIMEOUT', updated_at = NOW()
            WHERE id = %s
            """,
            (sl_old["id"],),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'MANUAL_REVIEW', last_error = 'CANCEL_UNKNOWN',
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    # Java REARM 效果：protection_actions(REARM APPLIED) + 置回 ATTACHING
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                result, created_at, applied_at
            ) VALUES (
                %s::uuid, %s, 'REARM', 'USER', 'test rearm',
                'rearm-1', 'APPLIED', 'MANUAL_REVIEW', 'ATTACHING',
                %s::jsonb, NOW(), NOW()
            )
            """,
            (str(uuid.uuid4()), pid, json.dumps({"outcome": "REARMED"})),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'ATTACHING', retry_count = 0,
                next_retry_at = NOW(), last_error = NULL, updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    # 重新标记旧腿未决时间，使 REARM 动作晚于该时间（同真实 Java 时序）
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE protection_legs
            SET updated_at = NOW() - INTERVAL '1 second'
            WHERE id = %s
            """,
            (sl_old["id"],),
        )
    fx.conn.commit()
    posts_before = _post_count(stack.fake, "/deepcoin/trade/trigger-order")
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHED"
    assert int(p["retry_count"]) == 0
    legs2 = _legs(fx.conn, pid)
    sl_old_now = [l for l in legs2 if int(l["id"]) == int(sl_old["id"])][0]
    sl_new = _latest_leg(legs2, "STOP_LOSS")
    tp_now = _latest_leg(legs2, "TAKE_PROFIT")
    assert sl_old_now["status"] == "CANCELLED"
    assert sl_new["attempt_no"] == 2
    assert sl_new["status"] == "OPEN"
    assert sl_new["client_order_id"] != sl_old["client_order_id"]
    assert sl_new["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "STOP_LOSS", 2
    )
    assert tp_now["status"] == "OPEN"
    assert int(tp_now["id"]) == int(tp_old["id"])
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == posts_before + 1
    pending = stack.fake.trigger_pending(DEEPCOIN_INST)
    assert len(pending) == 2
    assert {row["ordId"] for row in pending} == {
        sl_new["venue_order_id"],
        tp_now["venue_order_id"],
    }
    # 事件顺序：先查证旧腿（leg_reconciled）再创建新代次（leg_created）
    new_events = _events(fx.conn, pid)
    new_part = new_events[len(old_events):]
    types = [e["event_type"] for e in new_part]
    assert "leg_reconciled" in types
    assert "leg_created" in types
    assert types.index("leg_reconciled") < types.index("leg_created")
    reconciled = [
        e for e in new_part if e["event_type"] == "leg_reconciled"
    ][0]
    assert reconciled["detail"]["outcome"] == "cancelled"


def test_protection_rearm_after_unknown_leg_resolution_creates_new_generation(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl_old = _latest_leg(legs, "STOP_LOSS")
    tp_old = _latest_leg(legs, "TAKE_PROFIT")
    # 旧止损腿被外部撤销，且本地处于 UNKNOWN（无 venue_order_id，未证实）
    stack.fake.cancel_trigger_order(sl_old["venue_order_id"])
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'UNKNOWN', venue_order_id = NULL,
                last_error = 'TIMEOUT', updated_at = NOW()
            WHERE id = %s
            """,
            (sl_old["id"],),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'MANUAL_REVIEW', last_error = 'LEG_UNKNOWN_TIMEOUT',
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    # Java REARM 动作（APPLIED）后置回 ATTACHING
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE protection_legs
            SET updated_at = NOW() - INTERVAL '1 second'
            WHERE id = %s
            """,
            (sl_old["id"],),
        )
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                result, created_at, applied_at
            ) VALUES (
                %s::uuid, %s, 'REARM', 'USER', 'test rearm',
                'rearm-unknown', 'APPLIED', 'MANUAL_REVIEW', 'ATTACHING',
                %s::jsonb, NOW(), NOW()
            )
            """,
            (str(uuid.uuid4()), pid, json.dumps({"outcome": "REARMED"})),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'ATTACHING', retry_count = 0,
                next_retry_at = NOW(), last_error = NULL, updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    posts_before = _post_count(stack.fake, "/deepcoin/trade/trigger-order")
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHED"
    legs2 = _legs(fx.conn, pid)
    sl_old_now = [l for l in legs2 if int(l["id"]) == int(sl_old["id"])][0]
    sl_new = _latest_leg(legs2, "STOP_LOSS")
    tp_now = _latest_leg(legs2, "TAKE_PROFIT")
    assert sl_old_now["status"] == "CANCELLED"
    assert sl_new["attempt_no"] == 2
    assert sl_new["status"] == "OPEN"
    assert sl_new["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "STOP_LOSS", 2
    )
    assert tp_now["status"] == "OPEN"
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == posts_before + 1
    reconciled = [
        e
        for e in _events(fx.conn, pid, "leg_reconciled")
        if (e["detail"] or {}).get("outcome") == "cancelled"
    ]
    assert len(reconciled) == 1


def test_protection_scan_rotates_cursor_across_protections(fx, stack, monkeypatch):
    """limit=1 时连续扫描轮转覆盖不同保护 id，并在末尾回绕，不重复饿死后续 id。"""
    _skip_no_dsn()
    protection._reset_protection_scan_cursor()
    try:
        pids = []
        for _ in range(3):
            order_id, _intent_id, _cl = fx.insert_order_intent(fx.conn)
            pid, _public_id = _seed_protection(fx.conn, fx, order_id)
            pids.append(pid)
        pids = sorted(pids)
        seen: list[int] = []
        original = protection._process_protection

        def spy(conn, protection_id, **kwargs):
            seen.append(int(protection_id))
            return original(conn, protection_id, **kwargs)

        monkeypatch.setattr(protection, "_process_protection", spy)
        for _ in range(4):
            counts = _scan(fx, limit=1, client=object())
            assert counts["processed"] == 1
            assert counts["errors"] == 0
        assert seen[:3] == pids
        assert len(set(seen[:3])) == 3
        assert seen[3] == pids[0]
    finally:
        protection._reset_protection_scan_cursor()


def test_protection_scan_not_armed_no_network_and_rows_unchanged(
    fx, stack, monkeypatch
):
    """未武装时扫描不发起任何交易所请求，保护/腿/事件状态完全不变。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    counts = _scan(fx)
    assert counts["attached"] == 1
    before_protection = _protection(fx.conn, pid)
    before_legs = _legs(fx.conn, pid)
    before_events = _events(fx.conn, pid)
    assert before_protection["status"] == "ATTACHED"
    assert len(before_legs) == 2

    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "false")
    stack.fake.clear_requests()
    actions_before = len(stack.admission.protection_actions_seen)

    class ExplodingClient:
        def __getattr__(self, name):
            raise AssertionError(f"unexpected exchange client access: {name}")

    counts = _scan(fx, client=ExplodingClient())
    assert counts["skipped_not_armed"] == 1
    assert counts["processed"] == 0
    assert counts["writes_blocked"] == 0
    assert stack.fake.requests_seen == []
    assert len(stack.admission.protection_actions_seen) == actions_before
    assert _protection(fx.conn, pid) == before_protection
    assert _legs(fx.conn, pid) == before_legs
    assert _events(fx.conn, pid) == before_events


# ---------------------------------------------------------------------------
# R29 返修：生命周期主路径（C1/C2/C3/C4/F-44..F-56）
# ---------------------------------------------------------------------------


def test_protection_partial_close_resizes_to_remaining_and_full_close_closes(fx, stack):
    """① 部分平仓 0.2/1.0 后剩余 0.8 仍受保护（resize），全平后撤腿并 CLOSED。"""
    with fx.conn.cursor() as cur:
        cur.execute(
            "UPDATE accounts SET cash = 100000 WHERE id = %s", (fx.account_id,)
        )
    fx.conn.commit()
    entry_order_id, _intent_id, entry_cl = fx.insert_order_intent(
        fx.conn, contracts="1000", planned_base_qty="1.0", contract_value="0.001"
    )
    pid, _pub = _seed_protection(
        fx.conn,
        fx,
        entry_order_id,
        planned_quantity="1.0",
        contracts="1000",
        contract_value="0.001",
    )
    base._claim_and_process(fx.conn, entry_order_id)
    stack.fake.fill_order(entry_cl, 1000, "100000", "30")
    real_execution.reconcile_real_intents(fx.conn)
    assert D(str(base._positions(fx.conn, fx.account_id)[0]["quantity"])) == D("1")
    _scan(fx)
    p0 = _protection(fx.conn, pid)
    assert p0["status"] == "ATTACHED" and int(p0["contracts"]) == 1000
    legs0 = _legs(fx.conn, pid)
    assert all(int(l["contracts"]) == 1000 for l in legs0)

    # 部分平仓 0.2（200 张，订单完整成交终态，剩余持仓 0.8）
    close_order_id, _close_intent, close_cl = fx.insert_order_intent(
        fx.conn,
        direction="LONG",
        position_effect="CLOSE",
        contracts="200",
        planned_base_qty="0.2",
        contract_value="0.001",
    )
    base._claim_and_process(fx.conn, close_order_id)
    stack.fake.fill_order(close_cl, 200, "110000", "6.6")
    real_execution.reconcile_real_intents(fx.conn)
    positions = base._positions(fx.conn, fx.account_id)
    assert len(positions) == 1
    assert D(str(positions[0]["quantity"])) == D("0.8")
    # 模拟旧 Java 误置闩锁：Python 必须自愈并恢复正常保护
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET cancel_requested_at = NOW() - INTERVAL '10 seconds',
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    counts = _scan(fx)
    assert counts["errors"] == 0
    p1 = _protection(fx.conn, pid)
    assert p1["cancel_requested_at"] is None
    assert p1["status"] == "ATTACHED"
    assert int(p1["contracts"]) == 800
    assert p1["naked_since"] is None
    assert p1["last_naked_alert_at"] is None
    legs1 = _legs(fx.conn, pid)
    assert len(legs1) == 4
    old_sl = [l for l in legs1 if l["leg_type"] == "STOP_LOSS" and l["attempt_no"] == 1][0]
    old_tp = [l for l in legs1 if l["leg_type"] == "TAKE_PROFIT" and l["attempt_no"] == 1][0]
    new_sl = _latest_leg(legs1, "STOP_LOSS")
    new_tp = _latest_leg(legs1, "TAKE_PROFIT")
    assert old_sl["status"] == "CANCELLED" and old_tp["status"] == "CANCELLED"
    assert new_sl["attempt_no"] == 2 and new_tp["attempt_no"] == 2
    assert new_sl["status"] == "OPEN" and new_tp["status"] == "OPEN"
    assert int(new_sl["contracts"]) == 800 and int(new_tp["contracts"]) == 800
    assert D(str(new_sl["base_quantity"])) == D("0.8")
    assert new_sl["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "STOP_LOSS", 2
    )
    assert new_tp["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "TAKE_PROFIT", 2
    )
    pending = stack.fake.trigger_pending(DEEPCOIN_INST)
    assert len(pending) == 2
    assert {row["sz"] for row in pending} == {"800"}
    assert {row["ordId"] for row in pending} == {
        new_sl["venue_order_id"],
        new_tp["venue_order_id"],
    }
    events1 = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "cancel_latch_cleared" in events1
    assert "resize_started" in events1
    assert "naked_detected" not in events1

    # 全平剩余 0.8 -> 撤腿并 CLOSED
    close2_order_id, _close2_intent, close2_cl = fx.insert_order_intent(
        fx.conn,
        direction="LONG",
        position_effect="CLOSE",
        contracts="800",
        planned_base_qty="0.8",
        contract_value="0.001",
    )
    base._claim_and_process(fx.conn, close2_order_id)
    stack.fake.fill_order(close2_cl, 800, "110000", "26.4")
    real_execution.reconcile_real_intents(fx.conn)
    assert base._positions(fx.conn, fx.account_id) == []
    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    assert counts2["closed"] == 1
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "CLOSED"
    legs2 = _legs(fx.conn, pid)
    assert all(l["status"] == "CANCELLED" for l in legs2)
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    assert "closed" in [e["event_type"] for e in _events(fx.conn, pid)]


def test_protection_rearm_clears_latch_and_old_fallback_refs_new_generation(fx, stack):
    """② REARM（Java 处理器效果：清闩锁/旧兜底引用、置 ATTACHING）后新代次 clOrdId。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHED"
    legs = _legs(fx.conn, pid)
    sl_old = _latest_leg(legs, "STOP_LOSS")
    tp_old = _latest_leg(legs, "TAKE_PROFIT")

    # 旧腿已在交易所侧撤销（模拟近端外部撤腿），并造一条已终态的历史兜底全平单
    assert stack.fake.cancel_trigger_order(sl_old["venue_order_id"]) is not None
    assert stack.fake.cancel_trigger_order(tp_old["venue_order_id"]) is not None
    old_close_order, old_close_intent, old_close_cl, _old_pub = (
        _insert_close_order_and_intent(fx.conn, stack, p)
    )
    with fx.conn.cursor() as cur:
        cur.execute(
            "UPDATE orders SET status = 'FILLED' WHERE id = %s",
            (old_close_order,),
        )
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = 'FILLED', filled_contracts = contracts, venue_order_id = %s
            WHERE id = %s
            """,
            ("venue-historical", old_close_intent),
        )
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED', cancelled_at = NOW(), updated_at = NOW()
            WHERE protection_id = %s
            """,
            (pid,),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'MANUAL_REVIEW',
                last_error = 'FALLBACK_REJECTED',
                cancel_requested_at = NOW(),
                fallback_order_id = %s,
                fallback_requested_at = NOW(),
                updated_at = NOW()
            WHERE id = %s
            """,
            (old_close_order, pid),
        )
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                created_at, applied_at
            ) VALUES (
                %s::uuid, %s, 'FALLBACK_CLOSE', 'SYSTEM', 'old cycle',
                'auto-fallback-1', 'FAILED', 'RETRY_EXHAUSTED', 'MANUAL_REVIEW',
                NOW(), NOW()
            )
            """,
            (str(uuid.uuid4()), pid),
        )
    fx.conn.commit()

    # Java REARM 处理器效果（同一事务清闩锁/旧兜底引用并重置）
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                result, created_at, applied_at
            ) VALUES (
                %s::uuid, %s, 'REARM', 'USER', 'test rearm',
                'rearm-r29', 'APPLIED', 'MANUAL_REVIEW', 'ATTACHING',
                %s::jsonb, NOW(), NOW()
            )
            """,
            (str(uuid.uuid4()), pid, json.dumps({"outcome": "REARMED"})),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'ATTACHING',
                retry_count = 0,
                next_retry_at = NOW(),
                last_error = NULL,
                last_detail = NULL,
                cancel_requested_at = NULL,
                fallback_order_id = NULL,
                fallback_requested_at = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    posts_before = _post_count(stack.fake, "/deepcoin/trade/trigger-order")
    counts = _scan(fx)
    assert counts["errors"] == 0
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "ATTACHED"
    assert int(p2["retry_count"]) == 0
    assert p2["cancel_requested_at"] is None
    assert p2["fallback_order_id"] is None
    assert p2["fallback_requested_at"] is None
    legs2 = _legs(fx.conn, pid)
    # 旧腿保留审计，不重发；新代次 clOrdId 挂上
    old_sl_now = [l for l in legs2 if int(l["id"]) == int(sl_old["id"])][0]
    old_tp_now = [l for l in legs2 if int(l["id"]) == int(tp_old["id"])][0]
    assert old_sl_now["status"] == "CANCELLED"
    assert old_tp_now["status"] == "CANCELLED"
    new_sl = _latest_leg(legs2, "STOP_LOSS")
    new_tp = _latest_leg(legs2, "TAKE_PROFIT")
    assert new_sl["attempt_no"] == 2 and new_sl["status"] == "OPEN"
    assert new_tp["attempt_no"] == 2 and new_tp["status"] == "OPEN"
    assert new_sl["client_order_id"] != sl_old["client_order_id"]
    assert new_tp["client_order_id"] != tp_old["client_order_id"]
    assert new_sl["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "STOP_LOSS", 2
    )
    assert new_tp["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "TAKE_PROFIT", 2
    )
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == posts_before + 2
    pending = stack.fake.trigger_pending(DEEPCOIN_INST)
    assert len(pending) == 2
    assert {row["ordId"] for row in pending} == {
        new_sl["venue_order_id"],
        new_tp["venue_order_id"],
    }


def test_protection_stop_trigger_single_scan_books_and_closes(fx, stack):
    """③ STOP 触发成交 -> 一轮执行器 -> fills/positions/accounts/orders 更新 + CLOSED。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl = _latest_leg(legs, "STOP_LOSS")
    tp = _latest_leg(legs, "TAKE_PROFIT")
    triggered = stack.fake.tick("90000", DEEPCOIN_INST)
    assert len(triggered) == 1 and triggered[0]["ordId"] == sl["venue_order_id"]

    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fills_booked"] == 1
    assert counts["closed"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "CLOSED"
    assert p["closed_at"] is not None
    legs2 = _legs(fx.conn, pid)
    sl2 = _latest_leg(legs2, "STOP_LOSS")
    tp2 = _latest_leg(legs2, "TAKE_PROFIT")
    assert sl2["status"] == "FILLED"
    assert tp2["status"] == "CANCELLED"
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    assert base._positions(fx.conn, fx.account_id) == []
    fills = base._fills(fx.conn, sl2["order_id"])
    assert len(fills) == 1
    assert D(str(fills[0]["quantity"])) == D("0.003")
    assert D(str(fills[0]["price"])) == D("90000")
    assert base._fetch_order(fx.conn, sl2["order_id"])["status"] == "FILLED"
    assert base._fetch_order(fx.conn, tp2["order_id"])["status"] == "CANCELLED"
    # 现金独立复算：入场 1000-60-0.09；止损平 3 张 @90000 释放 60、pnl -30、费 0.081
    expected_cash = (
        D("1000")
        - D("60")
        - D("0.09")
        + D("60")
        + (D("90000") - D("100000")) * D("0.003")
        - D("3") * D("0.001") * D("90000") * D("0.0003")
    )
    assert base._cash(fx.conn, fx.account_id) == expected_cash
    # F-46/F-92：真实成交与资金桶（strategy_allocations）归属一致，平仓后桶内持仓归零。
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT sa.id, sa.allocated_amount, sa.status
            FROM trade_tasks t
            JOIN strategy_allocations sa ON sa.id = t.allocation_id
            WHERE t.id = %s
            """,
            (fx.trade_task_id,),
        )
        allocation = cur.fetchone()
        assert allocation is not None
        allocation_id = int(allocation["id"])
        assert D(str(allocation["allocated_amount"])) == D("1000")
        assert allocation["status"] == "ACTIVE"
        cur.execute(
            """
            SELECT o.id, o.allocation_id, f.quantity
            FROM orders o
            JOIN fills f ON f.order_id = o.id
            WHERE o.id IN (%s, %s)
            ORDER BY o.id
            """,
            (int(sl2["order_id"]), int(tp2["order_id"])),
        )
        filled_orders = [dict(r) for r in cur.fetchall()]
        assert len(filled_orders) == 1
        assert int(filled_orders[0]["allocation_id"]) == allocation_id
        assert D(str(filled_orders[0]["quantity"])) == D("0.003")
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM positions
            WHERE allocation_id = %s AND quantity > 0
            """,
            (allocation_id,),
        )
        assert int(cur.fetchone()["n"]) == 0
    fx.conn.commit()


def test_protection_zero_position_triggered_fill_marks_oversell_not_closed(fx, stack):
    """③/④ 持仓已被其他路径平到 0、保护腿随后触发 -> 显式超卖处置、不假 CLOSED。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    assert _protection(fx.conn, pid)["status"] == "ATTACHED"
    # 其他路径已把本任务本地持仓归零（未经过保护执行器）
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE positions
            SET quantity = 0, margin = 0
            WHERE trade_task_id = %s AND instrument_id = %s
            """,
            (fx.trade_task_id, MARKET_INSTRUMENT),
        )
    fx.conn.commit()
    stack.fake.tick("110000", DEEPCOIN_INST)
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["oversell_detected"] == 1
    assert counts["closed"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "OVERSELL_DETECTED"
    assert p["closed_at"] is None
    events = _events(fx.conn, pid, "oversell_detected")
    assert len(events) == 1
    detail = events[0]["detail"]
    assert D(str(detail["fillQty"])) == D("3")
    assert D(str(detail["positionRemaining"])) == D("0")
    assert D(str(detail["excess"])) == D("3")
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT COALESCE(SUM(quantity), 0) AS qty FROM positions
            WHERE trade_task_id = %s
            """,
            (fx.trade_task_id,),
        )
        assert D(str(cur.fetchone()["qty"])) >= D("0")
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM fills
            WHERE order_id IN (
                SELECT id FROM orders
                WHERE trade_task_id = %s AND order_source = 'PROTECTION'
            )
            """,
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 0
    fx.conn.commit()


def test_protection_partial_fill_cancels_residual_before_terminal(fx, stack):
    """④ 部分成交后残余委托被撤并确认；腿保留已入账部分并收敛终态。"""
    seed = _entry_and_position(
        fx,
        stack,
        contracts="2",
        base_qty="0.002",
        fill_contracts="2",
        fee="0.06",
    )
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    tp = _latest_leg(legs, "TAKE_PROFIT")
    sl = _latest_leg(legs, "STOP_LOSS")
    stack.fake.tick("110000", DEEPCOIN_INST, contracts=1)
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fills_booked"] == 1
    assert counts["closed"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "TRIGGERED"
    assert p["last_error"] is None
    legs2 = _legs(fx.conn, pid)
    tp2 = [l for l in legs2 if int(l["id"]) == int(tp["id"])][0]
    sl2 = [l for l in legs2 if int(l["id"]) == int(sl["id"])][0]
    assert tp2["status"] == "CANCELLED"
    assert tp2["error_code"] == "RESIDUAL_CANCELLED"
    assert D(str(tp2["filled_contracts"])) == D("1")
    assert sl2["status"] == "CANCELLED"
    # 残余市价委托（同 ordId）已撤
    assert stack.fake.orders[tp["venue_order_id"]]["state"] == "canceled"
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    # 只入账 1 张，剩余持仓 1 张
    fills = base._fills(fx.conn, tp2["order_id"])
    assert len(fills) == 1
    assert D(str(fills[0]["contracts"])) == D("1")
    assert D(str(fills[0]["quantity"])) == D("0.001")
    positions = base._positions(fx.conn, fx.account_id)
    assert len(positions) == 1
    assert D(str(positions[0]["quantity"])) == D("0.001")
    events = [e["event_type"] for e in _events(fx.conn, pid)]
    assert events.count("leg_residual_cancelled") == 1
    assert "oversell_detected" not in events


def test_protection_oversell_partial_excess_books_nothing_and_keeps_position(fx, stack):
    """④/F-49 单笔成交超过当前持仓：按 min() 校验超出部分不入账、持仓不变、MANUAL_REVIEW。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    # 用真实平仓单减掉 2 张（剩 1 张），但保护尚未 resize，腿仍为 3 张
    close_order_id, _close_intent, close_cl = fx.insert_order_intent(
        fx.conn,
        direction="LONG",
        position_effect="CLOSE",
        contracts="2",
        planned_base_qty="0.002",
    )
    base._claim_and_process(fx.conn, close_order_id)
    stack.fake.fill_order(close_cl, 2, "110000", "0.066")
    real_execution.reconcile_real_intents(fx.conn)
    positions = base._positions(fx.conn, fx.account_id)
    assert len(positions) == 1
    assert D(str(positions[0]["quantity"])) == D("0.001")
    # 止盈腿按 3 张全成（成交数量 3 > 当前持仓 1）
    stack.fake.tick("110000", DEEPCOIN_INST)
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["oversell_detected"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "OVERSELL_DETECTED"
    events = _events(fx.conn, pid, "oversell_detected")
    assert len(events) == 1
    detail = events[0]["detail"]
    assert D(str(detail["fillQty"])) == D("3")
    assert D(str(detail["positionRemaining"])) == D("1")
    assert D(str(detail["excess"])) == D("2")
    # 整笔超出校验不通过 -> 不入账，持仓仍为 1 张
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM fills
            WHERE order_id IN (
                SELECT id FROM orders
                WHERE trade_task_id = %s AND order_source = 'PROTECTION'
            )
            """,
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 0
    fx.conn.commit()
    positions2 = base._positions(fx.conn, fx.account_id)
    assert len(positions2) == 1
    assert D(str(positions2[0]["quantity"])) == D("0.001")


def test_protection_unknown_empty_lists_stays_unknown_and_manual_confirm_allows_new_gen(
    fx, stack, monkeypatch
):
    """⑤/F-51：空列表不推断未创建；超期 MANUAL_REVIEW；Java 人工确认后才开新代次。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    sl_cl = protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    stack.fake.set_trigger_behavior("disconnect", sl_cl)
    _scan(fx)
    legs = _legs(fx.conn, pid)
    assert len(legs) == 1 and legs[0]["status"] == "UNKNOWN"
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1

    monkeypatch.setenv(
        "TRADEPULSE_PROTECTION_UNKNOWN_MANUAL_REVIEW_AFTER_SEC", "0"
    )
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "LEG_UNKNOWN_TIMEOUT"
    legs2 = _legs(fx.conn, pid)
    assert len(legs2) == 1
    assert legs2[0]["status"] == "UNKNOWN"  # 绝不自动置 REJECTED
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1
    unresolved = [
        e
        for e in _events(fx.conn, pid, "leg_reconciled")
        if (e["detail"] or {}).get("unresolved") is True
    ]
    assert len(unresolved) >= 1

    # Java REARM + acknowledgeUnknownLegs=true 效果
    old_leg_id = int(legs2[0]["id"])
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'REJECTED',
                error_code = 'MANUAL_CONFIRMED_NOT_CREATED',
                last_error = 'MANUAL_CONFIRMED_NOT_CREATED',
                updated_at = NOW()
            WHERE id = %s
            """,
            (old_leg_id,),
        )
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                result, created_at, applied_at
            ) VALUES (
                %s::uuid, %s, 'REARM', 'USER', 'ack unknown',
                'rearm-ack-unknown', 'APPLIED', 'MANUAL_REVIEW', 'ATTACHING',
                %s::jsonb, NOW(), NOW()
            )
            """,
            (str(uuid.uuid4()), pid, json.dumps({"outcome": "REARMED"})),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'ATTACHING',
                retry_count = 0,
                next_retry_at = NOW(),
                last_error = NULL,
                last_detail = NULL,
                cancel_requested_at = NULL,
                fallback_order_id = NULL,
                fallback_requested_at = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "ATTACHED"
    legs3 = _legs(fx.conn, pid)
    old_now = [l for l in legs3 if int(l["id"]) == old_leg_id][0]
    assert old_now["status"] == "REJECTED"
    assert old_now["error_code"] == "MANUAL_CONFIRMED_NOT_CREATED"
    new_sl = _latest_leg(legs3, "STOP_LOSS")
    new_tp = _latest_leg(legs3, "TAKE_PROFIT")
    assert new_sl["attempt_no"] == 2 and new_sl["status"] == "OPEN"
    assert new_tp["attempt_no"] == 1 and new_tp["status"] == "OPEN"
    assert new_sl["client_order_id"] == protection.format_trigger_client_order_id(
        pid, "STOP_LOSS", 2
    )
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 2


def test_protection_triggered_unresolved_zero_position_blocks_closed_and_alerts(
    fx, stack
):
    """⑤/F-53：存在未收敛 TRIGGERED 腿时不得假 CLOSED，转 MANUAL_REVIEW 并告警。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    tp = _latest_leg(legs, "TAKE_PROFIT")
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE positions SET quantity = 0, margin = 0
            WHERE trade_task_id = %s AND instrument_id = %s
            """,
            (fx.trade_task_id, MARKET_INSTRUMENT),
        )
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'TRIGGERED', triggered_at = COALESCE(triggered_at, NOW()),
                updated_at = NOW()
            WHERE id = %s
            """,
            (tp["id"],),
        )
    fx.conn.commit()
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["closed"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "LEGS_UNRESOLVED_ON_ZERO"
    legs2 = _legs(fx.conn, pid)
    tp2 = [l for l in legs2 if int(l["id"]) == int(tp["id"])][0]
    assert tp2["status"] == "TRIGGERED"
    alerts = _events(fx.conn, pid, "naked_alert")
    assert any(
        (e["detail"] or {}).get("reason") == "LEGS_UNRESOLVED_ON_ZERO"
        for e in alerts
    )
    assert not any(e["event_type"] == "closed" for e in _events(fx.conn, pid))


def test_protection_manual_confirmed_cancelled_leg_allows_new_generation(fx, stack):
    """⑤ CANCEL_UNKNOWN 经 Java 人工确认 CANCELLED 后视为终态并允许新代次。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl_old = _latest_leg(legs, "STOP_LOSS")
    tp_old = _latest_leg(legs, "TAKE_PROFIT")
    stack.fake.cancel_trigger_order(sl_old["venue_order_id"])
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCEL_UNKNOWN', last_error = 'TIMEOUT',
                updated_at = NOW()
            WHERE id = %s
            """,
            (sl_old["id"],),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'MANUAL_REVIEW', last_error = 'CANCEL_UNKNOWN',
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    # Java MARK_RESOLVED/REARM + acknowledgeUnknownLegs=true 效果
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED',
                error_code = 'MANUAL_CONFIRMED_CANCELLED',
                last_error = 'MANUAL_CONFIRMED_CANCELLED',
                cancelled_at = COALESCE(cancelled_at, NOW()),
                updated_at = NOW()
            WHERE id = %s
            """,
            (sl_old["id"],),
        )
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                result, created_at, applied_at
            ) VALUES (
                %s::uuid, %s, 'REARM', 'USER', 'ack cancel unknown',
                'rearm-ack-cancel', 'APPLIED', 'MANUAL_REVIEW', 'ATTACHING',
                %s::jsonb, NOW(), NOW()
            )
            """,
            (str(uuid.uuid4()), pid, json.dumps({"outcome": "REARMED"})),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'ATTACHING',
                retry_count = 0,
                next_retry_at = NOW(),
                last_error = NULL,
                last_detail = NULL,
                cancel_requested_at = NULL,
                fallback_order_id = NULL,
                fallback_requested_at = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    posts_before = _post_count(stack.fake, "/deepcoin/trade/trigger-order")
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHED"
    legs2 = _legs(fx.conn, pid)
    sl_now = [l for l in legs2 if int(l["id"]) == int(sl_old["id"])][0]
    assert sl_now["status"] == "CANCELLED"
    assert sl_now["error_code"] == "MANUAL_CONFIRMED_CANCELLED"
    new_sl = _latest_leg(legs2, "STOP_LOSS")
    tp_now = _latest_leg(legs2, "TAKE_PROFIT")
    assert new_sl["attempt_no"] == 2 and new_sl["status"] == "OPEN"
    assert tp_now["status"] == "OPEN" and int(tp_now["id"]) == int(tp_old["id"])
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == posts_before + 1
    pending = stack.fake.trigger_pending(DEEPCOIN_INST)
    assert {row["ordId"] for row in pending} == {
        new_sl["venue_order_id"],
        tp_now["venue_order_id"],
    }


def test_protection_concurrent_scans_create_single_generation_per_leg(fx, stack):
    """⑥/F-47：真实双线程双连接并发挂腿，每腿只 1 条腿记录/1 张触发单。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    entered = threading.Event()
    release = threading.Event()
    original_place = stack.fake._handle_trigger_place

    def blocking_place(payload):
        entered.set()
        assert release.wait(5.0), "test latch was not released"
        return original_place(payload)

    stack.fake._handle_trigger_place = blocking_place
    results: dict[str, dict[str, int]] = {}

    def worker(name: str) -> None:
        conn = db.connect()
        try:
            results[name] = protection.run_protection_scan(conn)
        finally:
            conn.close()

    thread_a = threading.Thread(target=worker, args=("a",), name="r29-scan-a")
    thread_b = threading.Thread(target=worker, args=("b",), name="r29-scan-b")
    try:
        thread_a.start()
        assert entered.wait(5.0), "scan A did not reach place_trigger_order"
        thread_b.start()
        thread_b.join(timeout=5.0)
        assert not thread_b.is_alive()
        release.set()
        thread_a.join(timeout=10.0)
        assert not thread_a.is_alive()
    finally:
        release.set()
        stack.fake._handle_trigger_place = original_place
    assert results["a"]["errors"] == 0
    assert results["a"]["processed"] == 1
    assert results["a"]["attached"] == 1
    assert results["b"]["errors"] == 0
    assert results["b"]["skipped_locked"] == 1
    assert results["b"]["processed"] == 0
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2
    assert {l["leg_type"] for l in legs} == {"STOP_LOSS", "TAKE_PROFIT"}
    assert [int(l["attempt_no"]) for l in legs] == [1, 1]
    assert all(l["status"] == "OPEN" for l in legs)
    assert len({l["client_order_id"] for l in legs}) == 2
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2
    pending = stack.fake.trigger_pending(DEEPCOIN_INST)
    assert len(pending) == 2
    assert {row["ordId"] for row in pending} == {
        l["venue_order_id"] for l in legs
    }
    # 成交去重：触发止盈后仅入账一次
    stack.fake.tick("110000", DEEPCOIN_INST)
    counts2 = _scan(fx)
    assert counts2["fills_booked"] == 1
    _scan(fx)
    tp = _latest_leg(_legs(fx.conn, pid), "TAKE_PROFIT")
    assert len(base._fills(fx.conn, tp["order_id"])) == 1
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2


def test_protection_retry_exhausted_cancels_open_tp_before_fallback_full_close(
    fx, stack
):
    """⑦/F-48：TP 仍 OPEN、STOP 重试耗尽 -> 派发全平前 TP 已撤并确认，最终无超卖。"""
    seed = _entry_and_position(fx, stack, max_retries=3)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl1 = _latest_leg(legs, "STOP_LOSS")
    tp1 = _latest_leg(legs, "TAKE_PROFIT")
    assert tp1["status"] == "OPEN"
    stack.fake.cancel_trigger_order(sl1["venue_order_id"])
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 2)
    )
    calls: list[dict] = []
    stack.admission.protection_actions_handler = _make_fallback_handler(
        seed["protection_public_id"], stack, calls
    )
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fallback_requested"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "FALLBACK_CLOSE"
    assert p["fallback_order_id"] is not None
    legs2 = _legs(fx.conn, pid)
    tp_now = [l for l in legs2 if int(l["id"]) == int(tp1["id"])][0]
    sl2 = _latest_leg(legs2, "STOP_LOSS")
    assert sl2["attempt_no"] == 2 and sl2["status"] == "REJECTED"
    assert tp_now["status"] == "CANCELLED"
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    # 事件顺序：先撤 TP，再 fallback_requested，再 dispatch outcome
    events = _events(fx.conn, pid)
    types = [e["event_type"] for e in events]
    first_leg_cancelled = next(
        i
        for i, e in enumerate(events)
        if e["event_type"] == "leg_cancelled"
        and int(e["leg_id"] or 0) == int(tp1["id"])
    )
    fallback_requested_idx = types.index("fallback_requested")
    outcome_idx = types.index("fallback_dispatch_outcome")
    assert first_leg_cancelled < fallback_requested_idx < outcome_idx
    assert len(calls) == 1

    close_order_id = int(p["fallback_order_id"])
    close_intent = _query_one(
        fx.conn,
        "SELECT * FROM order_submit_intents WHERE order_id = %s",
        (close_order_id,),
    )
    base._claim_and_process(fx.conn, close_order_id)
    stack.fake.fill_order(
        close_intent["client_order_id"], 3, "110000", "0.099"
    )
    real_execution.reconcile_real_intents(fx.conn)
    assert base._positions(fx.conn, fx.account_id) == []
    counts_final = _scan(fx)
    assert counts_final["errors"] == 0
    assert _protection(fx.conn, pid)["status"] == "CLOSED"
    final_types = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "fallback_filled" in final_types
    assert "closed" in final_types
    assert "oversell_detected" not in final_types
    # 替身成交仅入场 1 + 全平 1；无反向仓/保护腿触发成交
    assert len(stack.fake.fills) == 2
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COALESCE(SUM(quantity), 0) AS qty FROM positions WHERE account_id = %s",
            (fx.account_id,),
        )
        assert D(str(cur.fetchone()["qty"])) == D("0")
    fx.conn.commit()


def test_protection_fallback_failed_then_rearm_uses_new_cycle_key(fx, stack):
    """⑧/F-52：首次明确失败 -> FAILED+MANUAL_REVIEW -> REARM -> 新键再次派发成功。"""
    seed = _entry_and_position(fx, stack, max_retries=3)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    calls: list[dict] = []
    stack.admission.protection_actions_handler = _make_fallback_handler(
        seed["protection_public_id"],
        stack,
        calls,
        fail_codes=["FALLBACK_REJECTED_TEST"],
    )
    counts1 = _scan(fx)
    assert counts1["errors"] == 0
    p1 = _protection(fx.conn, pid)
    assert p1["status"] == "MANUAL_REVIEW"
    assert p1["last_error"] == "FALLBACK_REJECTED"
    assert p1["fallback_order_id"] is None
    assert len(calls) == 1
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT * FROM protection_actions
            WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
            ORDER BY id
            """,
            (pid,),
        )
        actions1 = [dict(r) for r in cur.fetchall()]
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 1  # 仅入场单，无全平单
    fx.conn.commit()
    assert len(actions1) == 1
    assert actions1[0]["idempotency_key"] == "auto-fallback-1"
    assert actions1[0]["status"] == "FAILED"
    assert actions1[0]["applied_at"] is None
    events1 = [e["event_type"] for e in _events(fx.conn, pid)]
    assert events1.count("fallback_failed") == 1  # Java 侧事件
    outcome1 = _events(fx.conn, pid, "fallback_dispatch_outcome")
    assert len(outcome1) == 1
    assert outcome1[0]["detail"]["applied"] is False
    assert outcome1[0]["detail"]["code"] == "FALLBACK_REJECTED_TEST"

    # Java REARM：清闩锁/旧兜底引用、置 ATTACHING、retry_count=0
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                result, created_at, applied_at
            ) VALUES (
                %s::uuid, %s, 'REARM', 'USER', 'retry after failure',
                'rearm-r29-failed', 'APPLIED', 'MANUAL_REVIEW', 'ATTACHING',
                %s::jsonb, NOW(), NOW()
            )
            """,
            (str(uuid.uuid4()), pid, json.dumps({"outcome": "REARMED"})),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'ATTACHING',
                retry_count = 0,
                next_retry_at = NOW(),
                last_error = NULL,
                last_detail = NULL,
                cancel_requested_at = NULL,
                fallback_order_id = NULL,
                fallback_requested_at = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 2)
    )
    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    assert counts2["fallback_requested"] == 1
    assert counts2["fallbacks_submitted"] == 1
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "FALLBACK_CLOSE"
    assert p2["fallback_order_id"] is not None
    assert len(calls) == 2
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT * FROM protection_actions
            WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
            ORDER BY id
            """,
            (pid,),
        )
        actions2 = [dict(r) for r in cur.fetchall()]
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        orders_n = int(cur.fetchone()["n"])
    fx.conn.commit()
    assert len(actions2) == 2
    assert [a["idempotency_key"] for a in actions2] == [
        "auto-fallback-1",
        "auto-fallback-2",
    ]
    assert [a["status"] for a in actions2] == ["FAILED", "APPLIED"]
    assert orders_n == 2  # 入场 + 新周期一张全平单
    # 同周期重复调用不得产生第二张全平单/重复调用
    _scan(fx)
    assert len(calls) == 2
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 2
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM protection_legs
            WHERE protection_id = %s AND status = 'TRIGGERED'
            """,
            (pid,),
        )
        assert int(cur.fetchone()["n"]) == 0
    fx.conn.commit()

    # 第二周期全平单成交后归零 CLOSED
    close_order_id = int(p2["fallback_order_id"])
    close_intent = _query_one(
        fx.conn,
        "SELECT * FROM order_submit_intents WHERE order_id = %s",
        (close_order_id,),
    )
    base._claim_and_process(fx.conn, close_order_id)
    stack.fake.fill_order(close_intent["client_order_id"], 3, "110000", "0.099")
    real_execution.reconcile_real_intents(fx.conn)
    counts3 = _scan(fx)
    assert counts3["errors"] == 0
    assert _protection(fx.conn, pid)["status"] == "CLOSED"
    final_types = [e["event_type"] for e in _events(fx.conn, pid)]
    assert final_types.count("fallback_filled") == 1
    assert "closed" in final_types


def test_protection_fallback_no_position_local_positive_marks_view_mismatch(fx, stack):
    """⑨/C2：本地持仓 >0 但 Java 返回 NO_POSITION -> MANUAL_REVIEW + POSITION_VIEW_MISMATCH。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    stack.admission.protection_actions_response = {
        "applied": False,
        "code": "NO_POSITION",
        "retryable": False,
        "statusBefore": "RETRY_EXHAUSTED",
        "statusAfter": "RETRY_EXHAUSTED",
        "orderPublicId": None,
    }
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "POSITION_VIEW_MISMATCH"
    assert p["fallback_order_id"] is None
    actions = _query_one(
        fx.conn,
        """
        SELECT status FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        """,
        (pid,),
    )
    assert actions["status"] == "REJECTED"
    outcome_events = _events(fx.conn, pid, "fallback_dispatch_outcome")
    assert len(outcome_events) == 1
    assert outcome_events[0]["detail"]["applied"] is False
    assert outcome_events[0]["detail"]["code"] == "NO_POSITION"
    assert _events(fx.conn, pid, "fallback_filled") == []
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 0
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 1  # 仅入场单
    fx.conn.commit()


def test_protection_fallback_no_position_local_zero_closes_without_fallback_filled(
    fx, stack
):
    """⑨/C2：本地持仓 <=0 + NO_POSITION -> 不记 APPLIED、无 fallback_filled、正常 CLOSED。"""
    entry_order_id, _intent, _cl = fx.insert_order_intent(fx.conn)
    pid, _pub = _seed_protection(
        fx.conn, fx, entry_order_id, status="FALLBACK_CLOSE"
    )
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET fallback_requested_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after, created_at
            ) VALUES (
                %s::uuid, %s, 'FALLBACK_CLOSE', 'SYSTEM', 'RETRY_EXHAUSTED',
                'auto-fallback-1', 'PENDING', 'RETRY_EXHAUSTED', 'FALLBACK_CLOSE', NOW()
            )
            """,
            (str(uuid.uuid4()), pid),
        )
    fx.conn.commit()
    stack.admission.protection_actions_response = {
        "applied": False,
        "code": "NO_POSITION",
        "retryable": False,
        "statusBefore": "FALLBACK_CLOSE",
        "statusAfter": "FALLBACK_CLOSE",
        "orderPublicId": None,
    }
    counts = protection._empty_counts()
    protection._dispatch_fallback_action(
        fx.conn, pid, now=_now_utc(), counts=counts
    )
    p = _protection(fx.conn, pid)
    assert p["status"] == "FALLBACK_CLOSE"  # 不记 APPLIED / 不改保护状态
    action = _query_one(
        fx.conn,
        """
        SELECT status FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        """,
        (pid,),
    )
    assert action["status"] == "REJECTED"
    outcome_events = _events(fx.conn, pid, "fallback_dispatch_outcome")
    assert len(outcome_events) == 1
    assert outcome_events[0]["detail"]["applied"] is False
    assert outcome_events[0]["detail"]["code"] == "NO_POSITION"

    protection._handle_zero_position(
        fx.conn,
        protection._load_protection(fx.conn, pid),
        now=_now_utc(),
        client=None,
        counts=protection._empty_counts(),
    )
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "CLOSED"
    event_types = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "fallback_filled" not in event_types
    assert "closed" in event_types
    assert "fallback_failed" not in event_types
    closed_events = _events(fx.conn, pid, "closed")
    assert len(closed_events) == 1
    assert closed_events[0]["detail"]["positionClosedBy"] == "OTHER"


def test_protection_fallback_partial_close_in_flight_retryable_keeps_pending(
    fx, stack
):
    """⑨/C2：PARTIAL_CLOSE_IN_FLIGHT (retryable=true) -> PENDING 退避、不建单，随后可成功。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    stack.admission.protection_actions_response = {
        "applied": False,
        "code": "PARTIAL_CLOSE_IN_FLIGHT",
        "retryable": True,
        "statusBefore": "RETRY_EXHAUSTED",
        "statusAfter": "RETRY_EXHAUSTED",
        "orderPublicId": None,
    }
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fallback_retry_scheduled"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "FALLBACK_CLOSE"
    assert p["fallback_order_id"] is None
    action = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        """,
        (pid,),
    )
    assert action["status"] == "PENDING"
    assert int(action["result"]["attempts"]) == 1
    assert action["result"]["lastCode"] == "PARTIAL_CLOSE_IN_FLIGHT"
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 1  # 未建全平单
    fx.conn.commit()
    retry_events = _events(fx.conn, pid, "fallback_retry_scheduled")
    assert len(retry_events) == 1
    assert retry_events[0]["detail"]["code"] == "PARTIAL_CLOSE_IN_FLIGHT"
    assert retry_events[0]["detail"]["retryable"] is True
    assert len(stack.admission.protection_actions_seen) == 1

    # 冲突解除：恢复 Java 处理器，下一轮退避（0）后派发成功
    calls: list[dict] = []
    stack.admission.protection_actions_response = None
    stack.admission.protection_actions_handler = _make_fallback_handler(
        seed["protection_public_id"], stack, calls
    )
    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    assert counts2["fallbacks_submitted"] == 1
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "FALLBACK_CLOSE"
    assert p2["fallback_order_id"] is not None
    assert len(calls) == 1
    assert len(stack.admission.protection_actions_seen) == 2
    action2 = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        """,
        (pid,),
    )
    assert action2["status"] == "APPLIED"
    outcome_events = _events(fx.conn, pid, "fallback_dispatch_outcome")
    assert len(outcome_events) == 1
    assert outcome_events[0]["detail"]["applied"] is True


def test_protection_fallback_existing_close_requires_applied_true_and_sets_order(
    fx, stack
):
    """⑨/C2：EXISTING_CLOSE 需 applied=true 才记 APPLIED/回填 fallback_order_id。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    p0 = _protection(fx.conn, pid)
    existing_order_id, _existing_intent, _cl, existing_pub = (
        _insert_close_order_and_intent(fx.conn, stack, p0)
    )
    fx.conn.commit()
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    stack.admission.protection_actions_response = {
        "applied": True,
        "code": "EXISTING_CLOSE",
        "retryable": False,
        "statusBefore": "RETRY_EXHAUSTED",
        "statusAfter": "FALLBACK_CLOSE",
        "orderPublicId": existing_pub,
    }
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "FALLBACK_CLOSE"
    assert int(p["fallback_order_id"]) == int(existing_order_id)
    action = _query_one(
        fx.conn,
        """
        SELECT status FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        """,
        (pid,),
    )
    assert action["status"] == "APPLIED"
    outcome_events = _events(fx.conn, pid, "fallback_dispatch_outcome")
    assert len(outcome_events) == 1
    assert outcome_events[0]["detail"]["applied"] is True
    assert outcome_events[0]["detail"]["code"] == "EXISTING_CLOSE"
    assert outcome_events[0]["detail"]["ordersId"] == int(existing_order_id)
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 2  # 入场 + 既有全平单，未新建
    fx.conn.commit()


def test_protection_fallback_existing_close_with_applied_false_not_applied(fx, stack):
    """⑨/C2：code=EXISTING_CLOSE 但 applied=false 不得记 APPLIED。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    stack.admission.protection_actions_response = {
        "applied": False,
        "code": "EXISTING_CLOSE",
        "retryable": False,
        "statusBefore": "RETRY_EXHAUSTED",
        "statusAfter": "RETRY_EXHAUSTED",
        "orderPublicId": None,
    }
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "FALLBACK_REJECTED"
    assert p["fallback_order_id"] is None
    action = _query_one(
        fx.conn,
        """
        SELECT status, applied_at FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        """,
        (pid,),
    )
    assert action["status"] == "FAILED"
    assert action["applied_at"] is None
    outcome_events = _events(fx.conn, pid, "fallback_dispatch_outcome")
    assert len(outcome_events) == 1
    assert outcome_events[0]["detail"]["applied"] is False
    assert outcome_events[0]["detail"]["code"] == "EXISTING_CLOSE"


@pytest.mark.parametrize("http_status", [401, 404, 409, 200])
def test_protection_fallback_http_4xx_permanent_failure_no_retry(fx, stack, http_status):
    """⑩/F-56：HTTP 4xx 或 200 响应体不合约 -> FAILED + MANUAL_REVIEW + fallback_dispatch_failed，不再退避。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    stack.admission.protection_actions_fail_status = http_status
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fallback_dispatch_failed"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "FALLBACK_REJECTED"
    assert p["fallback_order_id"] is None
    action = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        """,
        (pid,),
    )
    assert action["status"] == "FAILED"
    assert action["error_code"] == f"HTTP_{http_status}"
    assert action["applied_at"] is None
    events = _events(fx.conn, pid, "fallback_dispatch_failed")
    assert len(events) == 1
    assert events[0]["detail"]["httpStatus"] == http_status
    assert events[0]["detail"]["code"] == f"HTTP_{http_status}"
    alerts = _events(fx.conn, pid, "naked_alert")
    assert any(
        (e["detail"] or {}).get("reason") == "FALLBACK_DISPATCH_FAILED"
        for e in alerts
    )
    assert _events(fx.conn, pid, "fallback_retry_scheduled") == []
    assert len(stack.admission.protection_actions_seen) == 1
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 1
    fx.conn.commit()
    # 再次扫描不得重试（永久失败）
    _scan(fx)
    assert len(stack.admission.protection_actions_seen) == 1
    assert len(_events(fx.conn, pid, "fallback_dispatch_failed")) == 1


def test_protection_auto_fallback_switch_off_marks_manual_review_and_alerts(
    fx, stack, monkeypatch
):
    """⑪/F-59：自动兜底开关关闭 -> 重试耗尽 MANUAL_REVIEW + fallback_disabled，不派发。"""
    monkeypatch.setenv("TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED", "false")
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    calls: list[dict] = []
    stack.admission.protection_actions_handler = _make_fallback_handler(
        seed["protection_public_id"], stack, calls
    )
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fallback_disabled"] == 1
    assert counts["naked_alerts"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED"
    assert p["naked_since"] is not None
    assert calls == []
    assert stack.admission.protection_actions_seen == []
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM protection_actions
            WHERE protection_id = %s
            """,
            (pid,),
        )
        assert int(cur.fetchone()["n"]) == 0
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM orders
            WHERE trade_task_id = %s AND position_effect = 'CLOSE'
            """,
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 0
        cur.execute(
            """
            UPDATE position_protections
            SET last_naked_alert_at = NOW() - INTERVAL '10 seconds'
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    events = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "fallback_disabled" in events
    assert "naked_detected" in events
    assert "fallback_requested" not in events
    alerts = _events(fx.conn, pid, "naked_alert")
    assert any(
        (e["detail"] or {}).get("reason")
        == "RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED"
        for e in alerts
    )
    # 周期告警仍按 NAKED_ALERT_SEC 节流并可再次发出
    monkeypatch.setenv("TRADEPULSE_PROTECTION_NAKED_ALERT_SEC", "0")
    _scan(fx)
    alerts2 = _events(fx.conn, pid, "naked_alert")
    assert len(alerts2) >= 2


def test_protection_scan_switch_off_skips_entire_round(fx, stack, monkeypatch):
    """⑪/F-59：保护扫描总开关关闭 -> 整轮跳过（计数 skipped_scan_disabled，零 IO/零状态变化）。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    assert _protection(fx.conn, pid)["status"] == "ATTACHED"
    before_protection = _protection(fx.conn, pid)
    before_legs = _legs(fx.conn, pid)
    before_events = _events(fx.conn, pid)
    stack.fake.clear_requests()
    actions_before = len(stack.admission.protection_actions_seen)
    monkeypatch.setenv("TRADEPULSE_PROTECTION_SCAN_ARMED", "false")
    counts = _scan(fx)
    assert counts["skipped_scan_disabled"] == 1
    assert counts["processed"] == 0
    assert counts["errors"] == 0
    assert stack.fake.requests_seen == []
    assert len(stack.admission.protection_actions_seen) == actions_before
    assert _protection(fx.conn, pid) == before_protection
    assert _legs(fx.conn, pid) == before_legs
    assert _events(fx.conn, pid) == before_events


def test_protection_runtime_executor_role_minimal_privileges(fx, stack):
    """⑫/F-61/C7：runtime_executor 最小权限角色可跑完整保护场景且越权被拒。"""
    password = uuid.uuid4().hex
    base._install_runtime_executor_role(password)
    executor_conn = psycopg.connect(
        base._runtime_executor_dsn(password), row_factory=dict_row
    )
    try:
        with executor_conn.cursor() as cur:
            cur.execute("SELECT current_user AS role")
            assert cur.fetchone()["role"] == "runtime_executor"
        executor_conn.commit()

        # 场景 1：挂腿 + 撤腿 + 成交入账 + CLOSED（全部以最小权限角色执行）
        entry_order_id, _intent_id, entry_cl = fx.insert_order_intent(fx.conn)
        pid, _pub = _seed_protection(fx.conn, fx, entry_order_id)
        base._claim_and_process(fx.conn, entry_order_id)
        stack.fake.fill_order(entry_cl, 3, "100000", "0.09")
        real_execution.reconcile_real_intents(fx.conn)
        counts = protection.run_protection_scan(executor_conn)
        assert counts["errors"] == 0
        assert counts["attached"] == 1
        assert _protection(fx.conn, pid)["status"] == "ATTACHED"
        legs = _legs(fx.conn, pid)
        assert len(legs) == 2 and all(l["status"] == "OPEN" for l in legs)
        stack.fake.tick("110000", DEEPCOIN_INST)
        counts2 = protection.run_protection_scan(executor_conn)
        assert counts2["errors"] == 0
        assert counts2["closed"] == 1
        assert _protection(fx.conn, pid)["status"] == "CLOSED"
        assert base._positions(fx.conn, fx.account_id) == []
        tp = _latest_leg(_legs(fx.conn, pid), "TAKE_PROFIT")
        assert len(base._fills(fx.conn, tp["order_id"])) == 1

        # 场景 2：重试耗尽 -> 兜底动作行写入（INSERT protection_actions + UPDATE + 事件）
        entry2, _intent2, entry2_cl = fx.insert_order_intent(fx.conn)
        pid2, _pub2 = _seed_protection(fx.conn, fx, entry2)
        base._claim_and_process(fx.conn, entry2)
        stack.fake.fill_order(entry2_cl, 3, "100000", "0.09")
        real_execution.reconcile_real_intents(fx.conn)
        stack.fake.set_trigger_behavior(
            "reject:44",
            protection.format_trigger_client_order_id(pid2, "STOP_LOSS", 1),
        )
        calls: list[dict] = []
        stack.admission.protection_actions_handler = _make_fallback_handler(
            _pub2, stack, calls
        )
        counts3 = protection.run_protection_scan(executor_conn)
        assert counts3["errors"] == 0
        assert counts3["fallback_requested"] == 1
        assert _protection(fx.conn, pid2)["status"] == "FALLBACK_CLOSE"
        action = _query_one(
            fx.conn,
            """
            SELECT status, idempotency_key FROM protection_actions
            WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
            """,
            (pid2,),
        )
        assert action["status"] == "APPLIED"
        assert action["idempotency_key"] == "auto-fallback-1"

        # 越权断言：角色不得 UPDATE protection_events、不得 DELETE 保护表行
        for statement, params in (
            ("UPDATE protection_events SET reason = reason WHERE protection_id = %s", (pid,)),
            ("DELETE FROM protection_legs WHERE protection_id = %s", (pid,)),
            ("DELETE FROM position_protections WHERE id = %s", (pid,)),
            ("DELETE FROM protection_actions WHERE protection_id = %s", (pid,)),
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with executor_conn.cursor() as cur:
                    cur.execute(statement, params)
            executor_conn.rollback()
        with executor_conn.cursor() as cur:
            cur.execute(
                """
                SELECT has_table_privilege(current_user, 'protection_events', 'UPDATE') AS ev_upd,
                       has_table_privilege(current_user, 'protection_events', 'DELETE') AS ev_del,
                       has_table_privilege(current_user, 'position_protections', 'DELETE') AS pp_del,
                       has_table_privilege(current_user, 'position_protections', 'INSERT') AS pp_ins,
                       has_table_privilege(current_user, 'protection_legs', 'DELETE') AS pl_del,
                       has_table_privilege(current_user, 'protection_actions', 'DELETE') AS pa_del
                """
            )
            row = cur.fetchone()
        executor_conn.commit()
        assert row["ev_upd"] is False
        assert row["ev_del"] is False
        assert row["pp_del"] is False
        assert row["pp_ins"] is False
        assert row["pl_del"] is False
        assert row["pa_del"] is False
    finally:
        if not executor_conn.closed:
            try:
                executor_conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            executor_conn.close()


def test_protection_transition_closed_refuses_non_terminal_legs(fx, stack):
    """⑤/F-53：_transition_closed 在仍有非终态腿时拒绝假收敛。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    counts = protection._empty_counts()
    assert protection._transition_closed(
        fx.conn, pid, now=_now_utc(), counts=counts
    ) is False
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHED"
    assert counts["closed"] == 0
    assert any(l["status"] == "OPEN" for l in _legs(fx.conn, pid))


def test_protection_closed_with_live_legs_and_position_escalates_not_cancels(
    fx, stack, monkeypatch
):
    """⑤/F-69：历史 CLOSED 带正持仓与活腿不得静默撤腿/清告警（原
    ``test_protection_closed_cleanup_cancels_live_legs`` 固化了错误状态）。"""
    monkeypatch.setenv("TRADEPULSE_PROTECTION_NAKED_ALERT_SEC", "10")
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 2
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE positions
            SET quantity = 0.001, margin = margin / 3
            WHERE trade_task_id = %s AND instrument_id = %s
            """,
            (fx.trade_task_id, MARKET_INSTRUMENT),
        )
        cur.execute(
            "UPDATE position_protections SET status = 'CLOSED', closed_at = NOW() WHERE id = %s",
            (pid,),
        )
    fx.conn.commit()
    posts_before = _post_count(stack.fake, "/deepcoin/trade/trigger-order")
    t0 = _now_utc()
    counts = _scan(fx, now=t0)
    assert counts["errors"] == 0
    assert counts["closed"] == 0
    assert counts["manual_review"] == 1
    assert counts["naked_alerts"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "TERMINAL_LEGS_UNRESOLVED"
    assert p["closed_at"] is None
    assert p["naked_since"] is not None
    assert p["last_naked_alert_at"] is not None
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2
    assert all(l["status"] == "OPEN" for l in legs)
    # 活腿未被静默撤掉，也未新增下单请求。
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 2
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == posts_before
    events = _events(fx.conn, pid)
    reopened = [
        e
        for e in events
        if e["event_type"] == "leg_reconciled"
        and (e["detail"] or {}).get("outcome") == "terminal_legs_unresolved"
    ]
    assert len(reopened) == 1
    detail = reopened[0]["detail"]
    assert detail["previousStatus"] == "CLOSED"
    assert detail["reopenedFrom"] == "CLOSED"
    assert detail["blockers"] == ["OPEN"]
    assert sorted(detail["legIds"]) == sorted(int(l["id"]) for l in legs)
    assert detail["fillsBooked"] == 0
    alerts = [
        e
        for e in events
        if e["event_type"] == "naked_alert"
        and (e["detail"] or {}).get("reason") == "TERMINAL_LEGS_UNRESOLVED"
    ]
    assert len(alerts) == 1

    # F-82：CLOSED→升级 MANUAL_REVIEW 后 naked_since 未被清；下一轮越过告警节流
    # 仍应发裸仓告警（若曾被清掉只会写 naked_detected，不会发 naked_alert）。
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED', cancelled_at = NOW(), updated_at = NOW()
            WHERE protection_id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    counts2 = _scan(fx, now=t0 + timedelta(seconds=20))
    assert counts2["errors"] == 0
    assert counts2["naked_alerts"] == 1
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "MANUAL_REVIEW"
    assert p2["naked_since"] is not None
    assert p2["last_naked_alert_at"] is not None
    assert p2["last_naked_alert_at"] > p["last_naked_alert_at"]
    alerts2 = _events(fx.conn, pid, "naked_alert")
    assert len(alerts2) == 2
    assert any((e["detail"] or {}).get("reasons") for e in alerts2)


def test_protection_closed_cleanup_converts_submitting_and_escalates_unresolved(
    fx, stack,
):
    """⑤/F-53/C4：CLOSED 残留 SUBMITTING->UNKNOWN 无法核实时转人工并告警，不静默假收敛。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl = _latest_leg(legs, "STOP_LOSS")
    tp = _latest_leg(legs, "TAKE_PROFIT")
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'CLOSED', closed_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED', cancelled_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (int(tp["id"]),),
        )
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'SUBMITTING',
                submitted_at = NOW() - INTERVAL '60 seconds',
                updated_at = NOW() - INTERVAL '60 seconds'
            WHERE id = %s
            """,
            (int(sl["id"]),),
        )
    fx.conn.commit()
    # 替身侧不再有该触发单的挂单/历史：转 UNKNOWN 后查证保持 INCONCLUSIVE。
    with stack.fake._lock:
        stack.fake.trigger_orders.clear()
        stack.fake.trigger_orders_by_cl.clear()
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["legs_unknown"] == 1
    assert counts["manual_review"] == 1
    assert counts["naked_alerts"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "TERMINAL_LEGS_UNRESOLVED"
    assert p["closed_at"] is None
    sl_now = [l for l in _legs(fx.conn, pid) if int(l["id"]) == int(sl["id"])][0]
    assert sl_now["status"] == "UNKNOWN"
    event_types = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "leg_unknown" in event_types
    unresolved = [
        e
        for e in _events(fx.conn, pid, "leg_reconciled")
        if (e["detail"] or {}).get("outcome") == "terminal_legs_unresolved"
    ]
    assert len(unresolved) == 1
    alerts = _events(fx.conn, pid, "naked_alert")
    assert any(
        (e["detail"] or {}).get("reason") == "TERMINAL_LEGS_UNRESOLVED"
        for e in alerts
    )


# ---------------------------------------------------------------------------
# R29 返工（第 2 次）：重试事件节流 / 兜底后续失败审计 / 异常态超大活腿 / FAILED applied_at
# ---------------------------------------------------------------------------


def test_protection_fallback_retry_event_is_throttled(fx, stack, monkeypatch):
    """返工 1：fallback_retry_scheduled 按首重试/变化/节流窗口写事件，结果每次更新。"""
    monkeypatch.setenv("TRADEPULSE_PROTECTION_NAKED_ALERT_SEC", "300")
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    code_box = {"code": "RATE_LIMITED"}
    seen: list[dict] = []

    def retryable_handler(payload: dict) -> dict:
        seen.append(dict(payload))
        return {
            "applied": False,
            "code": code_box["code"],
            "retryable": True,
            "statusBefore": "RETRY_EXHAUSTED",
            "statusAfter": "FALLBACK_CLOSE",
            "orderPublicId": None,
        }

    stack.admission.protection_actions_handler = retryable_handler
    t0 = _now_utc()
    counts1 = _scan(fx, now=t0)
    assert counts1["errors"] == 0
    assert counts1["fallback_retry_scheduled"] == 1

    def action_row() -> dict:
        return _query_one(
            fx.conn,
            """
            SELECT * FROM protection_actions
            WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
            ORDER BY id DESC LIMIT 1
            """,
            (pid,),
        )

    a1 = action_row()
    assert int(a1["result"]["attempts"]) == 1
    assert len(_events(fx.conn, pid, "fallback_retry_scheduled")) == 1
    assert len(seen) == 1

    # 节流窗口内再推进两次：结果 attempts 每次更新，但事件不重复写。
    counts2 = _scan(fx, now=t0 + timedelta(seconds=10))
    counts3 = _scan(fx, now=t0 + timedelta(seconds=20))
    assert counts2["errors"] == 0 and counts3["errors"] == 0
    assert counts2["fallback_retry_scheduled"] == 0
    assert counts3["fallback_retry_scheduled"] == 0
    a3 = action_row()
    assert int(a3["result"]["attempts"]) == 3
    assert a3["result"]["lastCode"] == "RATE_LIMITED"
    assert len(_events(fx.conn, pid, "fallback_retry_scheduled")) == 1
    assert len(seen) == 3

    # 越过 naked_alert_sec 节流窗口：再写一条（第 4 次尝试）。
    t4 = t0 + timedelta(seconds=321)
    counts4 = _scan(fx, now=t4)
    assert counts4["errors"] == 0
    assert counts4["fallback_retry_scheduled"] == 1
    assert len(seen) == 4
    a4 = action_row()
    assert int(a4["result"]["attempts"]) == 4
    events4 = _events(fx.conn, pid, "fallback_retry_scheduled")
    assert len(events4) == 2
    assert int(events4[-1]["detail"]["attempts"]) == 4

    # code 在节流窗口内变化：立即再写一条（第 5 次尝试）。
    code_box["code"] = "PARTIAL_CLOSE_IN_FLIGHT"
    counts5 = _scan(fx, now=t4 + timedelta(seconds=10))
    assert counts5["errors"] == 0
    assert counts5["fallback_retry_scheduled"] == 1
    assert len(seen) == 5
    events5 = _events(fx.conn, pid, "fallback_retry_scheduled")
    assert len(events5) == 3
    assert events5[-1]["detail"]["code"] == "PARTIAL_CLOSE_IN_FLIGHT"
    assert int(events5[-1]["detail"]["attempts"]) == 5
    a5 = action_row()
    assert a5["result"]["lastCode"] == "PARTIAL_CLOSE_IN_FLIGHT"
    assert int(a5["result"]["attempts"]) == 5


@pytest.mark.parametrize("intent_state", ["REJECTED", "CANCELED"])
def test_protection_fallback_close_failed_is_independent_of_dispatch_outcome(
    fx, stack, intent_state,
):
    """返工 2：平仓 intent 后续被拒/撤写 fallback_close_failed，不反转 dispatch outcome。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    calls: list[dict] = []
    stack.admission.protection_actions_handler = _make_fallback_handler(
        seed["protection_public_id"], stack, calls
    )
    counts1 = _scan(fx)
    assert counts1["errors"] == 0
    p1 = _protection(fx.conn, pid)
    assert p1["status"] == "FALLBACK_CLOSE"
    close_order_id = int(p1["fallback_order_id"])
    intent_row = _query_one(
        fx.conn,
        "SELECT id FROM order_submit_intents WHERE order_id = %s",
        (close_order_id,),
    )
    order_row = _query_one(
        fx.conn,
        "SELECT public_id FROM orders WHERE id = %s",
        (close_order_id,),
    )
    outcomes1 = _events(fx.conn, pid, "fallback_dispatch_outcome")
    assert len(outcomes1) == 1
    assert outcomes1[0]["detail"]["applied"] is True
    assert outcomes1[0]["detail"]["code"] == "CLOSE_SUBMITTED"

    with fx.conn.cursor() as cur:
        cur.execute(
            "UPDATE order_submit_intents SET state = %s WHERE id = %s",
            (intent_state, int(intent_row["id"])),
        )
    fx.conn.commit()
    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "MANUAL_REVIEW"
    assert p2["last_error"] == "FALLBACK_REJECTED"
    failed_events = _events(fx.conn, pid, "fallback_close_failed")
    assert len(failed_events) == 1
    detail = failed_events[0]["detail"]
    assert int(detail["intentId"]) == int(intent_row["id"])
    assert detail["intentState"] == intent_state
    assert int(detail["fallbackOrderId"]) == close_order_id
    assert detail["fallbackOrderIdPublicId"] == str(order_row["public_id"])
    # 同一动作的 fallback_dispatch_outcome 只描述 Java 调用结果，不出现 true -> false 反转。
    outcomes2 = _events(fx.conn, pid, "fallback_dispatch_outcome")
    assert len(outcomes2) == 1
    assert outcomes2[0]["detail"]["applied"] is True
    applied_values = [bool((e["detail"] or {}).get("applied")) for e in outcomes2]
    assert applied_values == [True]
    assert not any(
        (e["detail"] or {}).get("applied") is False for e in outcomes2
    )


def _seed_oversized_review_case(fx, stack, review_status: str):
    """建 10 张保护腿 + 部分平仓到 8 张，仅保留 TP OPEN，保护置异常态。"""
    seed = _entry_and_position(
        fx,
        stack,
        contracts="10",
        base_qty="0.010",
        fill_contracts="10",
        fee="0.3",
    )
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl = _latest_leg(legs, "STOP_LOSS")
    tp = _latest_leg(legs, "TAKE_PROFIT")
    close_order_id, _close_intent, close_cl = fx.insert_order_intent(
        fx.conn,
        direction="LONG",
        position_effect="CLOSE",
        contracts="2",
        planned_base_qty="0.002",
        contract_value="0.001",
    )
    base._claim_and_process(fx.conn, close_order_id)
    stack.fake.fill_order(close_cl, 2, "100000", "0.06")
    real_execution.reconcile_real_intents(fx.conn)
    positions = base._positions(fx.conn, fx.account_id)
    assert len(positions) == 1
    assert D(str(positions[0]["quantity"])) == D("0.008")
    assert stack.fake.cancel_trigger_order(sl["venue_order_id"]) is not None
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED', cancelled_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (int(sl["id"]),),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = %s, last_error = 'TEST_REVIEW',
                naked_since = NULL, last_naked_alert_at = NULL, updated_at = NOW()
            WHERE id = %s
            """,
            (review_status, pid),
        )
    fx.conn.commit()
    return seed, pid, sl, tp, len(stack.fake.fills)


@pytest.mark.parametrize("review_status", ["MANUAL_REVIEW", "ALERT_ONLY"])
def test_protection_review_status_cancels_oversized_open_legs(
    fx, stack, review_status,
):
    """返工 3①②：MANUAL_REVIEW/ALERT_ONLY 下只缩不放，撤超大 OPEN 腿且不新建腿。"""
    seed, pid, sl, tp, fills_before = _seed_oversized_review_case(
        fx, stack, review_status
    )
    stack.fake.clear_requests()
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == review_status
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2  # 不自动创建新腿
    tp_now = [l for l in legs if int(l["id"]) == int(tp["id"])][0]
    assert tp_now["status"] == "CANCELLED"
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 0
    assert _post_count(stack.fake, "/deepcoin/trade/cancel-trigger-order") == 1
    assert len(stack.fake.fills) == fills_before  # 无成交
    cancelled_events = [
        e
        for e in _events(fx.conn, pid, "leg_cancelled")
        if e["leg_id"] is not None and int(e["leg_id"]) == int(tp["id"])
    ]
    assert len(cancelled_events) == 1
    detail = cancelled_events[0]["detail"]
    assert detail["reason"] == "OVERSIZED"
    assert int(detail["legId"]) == int(tp["id"])
    assert str(detail["legContracts"]) == "10"
    assert str(detail["desiredContracts"]) == "8"
    naked_events = _events(fx.conn, pid, "naked_detected")
    assert naked_events
    reasons = naked_events[-1]["detail"]["reasons"]
    assert any(
        reason in ("TAKE_PROFIT_MISSING", "TAKE_PROFIT_CANCELLED")
        for reason in reasons
    )


def test_protection_review_status_does_not_cancel_smaller_legs(fx, stack):
    """返工 3③：异常态下活腿 8 张、持仓 10 张（放大方向），腿保持 OPEN 不动。"""
    seed = _entry_and_position(
        fx,
        stack,
        contracts="10",
        base_qty="0.010",
        fill_contracts="10",
        fee="0.3",
    )
    pid = seed["protection_id"]
    _scan(fx)
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE protection_legs
            SET contracts = 8, base_quantity = 0.008, updated_at = NOW()
            WHERE protection_id = %s
            """,
            (pid,),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'MANUAL_REVIEW', last_error = 'TEST_REVIEW',
                naked_since = NULL, last_naked_alert_at = NULL, updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    stack.fake.clear_requests()
    counts = _scan(fx)
    assert counts["errors"] == 0
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2
    assert all(l["status"] == "OPEN" for l in legs)
    assert all(int(l["contracts"]) == 8 for l in legs)
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 2
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 0
    assert _post_count(stack.fake, "/deepcoin/trade/cancel-trigger-order") == 0
    events = _events(fx.conn, pid)
    assert not any(
        e["event_type"] in ("leg_cancel_requested", "leg_cancelled")
        for e in events
    )


def test_protection_review_status_oversized_cancel_unknown_marks_manual_review(
    fx, stack,
):
    """返工 3④：异常态撤超大活腿返回 Unknown -> OVERSIZED_CANCEL_UNKNOWN 且不新建腿。"""
    seed, pid, sl, tp, fills_before = _seed_oversized_review_case(
        fx, stack, "MANUAL_REVIEW"
    )
    stack.fake.set_trigger_cancel_behavior("http500", tp["venue_order_id"])
    stack.fake.clear_requests()
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "OVERSIZED_CANCEL_UNKNOWN"
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2
    tp_now = [l for l in legs if int(l["id"]) == int(tp["id"])][0]
    assert tp_now["status"] == "CANCEL_UNKNOWN"
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 0
    assert _post_count(stack.fake, "/deepcoin/trade/cancel-trigger-order") == 1
    assert len(stack.fake.fills) == fills_before


def _close_position_via_real_path(
    fx, stack, *, contracts: str = "3", base_qty: str = "0.003"
) -> int:
    """用真实入账路径（CLOSE 订单 -> 替身成交 -> reconcile）把持仓平到零。"""
    close_order_id, _close_intent, close_cl = fx.insert_order_intent(
        fx.conn,
        direction="LONG",
        position_effect="CLOSE",
        contracts=contracts,
        planned_base_qty=base_qty,
        contract_value="0.001",
    )
    base._claim_and_process(fx.conn, close_order_id)
    stack.fake.fill_order(close_cl, contracts, "100000", "0.09")
    real_execution.reconcile_real_intents(fx.conn)
    assert base._positions(fx.conn, fx.account_id) == []
    return close_order_id


def test_protection_zero_position_cancels_pending_system_fallback_action(fx, stack):
    """返工 5：零持仓无 blockers 时本地终结 PENDING 自动兜底动作，不调用 Java。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    stack.admission.protection_actions_fail_status = 500
    counts1 = _scan(fx)
    assert counts1["errors"] == 0
    assert counts1["fallback_requested"] == 1
    p1 = _protection(fx.conn, pid)
    assert p1["status"] == "FALLBACK_CLOSE"
    assert p1["fallback_order_id"] is None
    action1 = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s
          AND actor = 'SYSTEM'
          AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert action1["status"] == "PENDING"
    assert action1["idempotency_key"] == "auto-fallback-1"
    assert action1["applied_at"] is None
    result_before = dict(action1["result"] or {})
    assert int(result_before["attempts"]) == 1
    assert result_before["lastCode"] is None
    # 兜底前 live 腿已撤销/拒绝，当前无活腿，确保零持仓路径不会被 blockers 截断。
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []

    _close_position_via_real_path(fx, stack)
    assert _protection(fx.conn, pid)["status"] == "FALLBACK_CLOSE"
    seen_before_scan = len(stack.admission.protection_actions_seen)
    assert seen_before_scan == 1  # 仅首次 5xx 派发调用
    outcomes_before = _events(fx.conn, pid, "fallback_dispatch_outcome")
    assert outcomes_before == []

    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    # 该轮扫描零 Java 保护动作 HTTP 调用
    assert len(stack.admission.protection_actions_seen) == seen_before_scan
    action2 = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s
          AND actor = 'SYSTEM'
          AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert int(action2["id"]) == int(action1["id"])
    assert action2["status"] == "REJECTED"
    assert action2["error_code"] == "POSITION_ZERO"
    assert action2["applied_at"] is None
    result_after = action2["result"]
    assert result_after["applied"] is False
    assert result_after["code"] == "POSITION_ZERO"
    assert result_after["cancelledAt"]
    # 原 result 键保留
    for key, value in result_before.items():
        assert result_after[key] == value
    cancelled_events = _events(fx.conn, pid, "fallback_close_cancelled")
    assert len(cancelled_events) == 1
    detail = cancelled_events[0]["detail"]
    assert int(detail["actionId"]) == int(action1["id"])
    assert detail["idempotencyKey"] == "auto-fallback-1"
    assert detail["reason"] == "POSITION_ZERO"
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "CLOSED"
    event_types = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "closed" in event_types
    assert _events(fx.conn, pid, "fallback_filled") == []
    assert len(_events(fx.conn, pid, "fallback_dispatch_outcome")) == len(
        outcomes_before
    )


def test_protection_zero_position_does_not_touch_applied_fallback_action(fx, stack):
    """返工 5：零持仓收敛不改写 ACTION=APPLIED 的兜底动作，不写取消事件。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    calls: list[dict] = []
    stack.admission.protection_actions_handler = _make_fallback_handler(
        seed["protection_public_id"], stack, calls
    )
    counts1 = _scan(fx)
    assert counts1["errors"] == 0
    p1 = _protection(fx.conn, pid)
    assert p1["status"] == "FALLBACK_CLOSE"
    action1 = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s
          AND actor = 'SYSTEM'
          AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert action1["status"] == "APPLIED"
    assert action1["applied_at"] is not None

    # APPLIED 时兜底单本身是 NEW；用既有真实链路处理并成交它，把持仓平到零。
    fallback_order_id = int(p1["fallback_order_id"])
    fallback_intent = _query_one(
        fx.conn,
        "SELECT * FROM order_submit_intents WHERE order_id = %s",
        (fallback_order_id,),
    )
    base._claim_and_process(fx.conn, fallback_order_id)
    stack.fake.fill_order(fallback_intent["client_order_id"], 3, "100000", "0.09")
    real_execution.reconcile_real_intents(fx.conn)
    assert base._positions(fx.conn, fx.account_id) == []
    assert _protection(fx.conn, pid)["status"] == "FALLBACK_CLOSE"
    seen_before_scan = len(stack.admission.protection_actions_seen)
    outcomes_before = len(_events(fx.conn, pid, "fallback_dispatch_outcome"))
    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    action2 = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s
          AND actor = 'SYSTEM'
          AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert int(action2["id"]) == int(action1["id"])
    assert action2["status"] == "APPLIED"
    assert action2["error_code"] == action1["error_code"]
    assert action2["applied_at"] == action1["applied_at"]
    assert action2["result"] == action1["result"]
    assert _events(fx.conn, pid, "fallback_close_cancelled") == []
    assert len(stack.admission.protection_actions_seen) == seen_before_scan
    assert len(_events(fx.conn, pid, "fallback_dispatch_outcome")) == outcomes_before
    assert _protection(fx.conn, pid)["status"] == "CLOSED"
    assert "closed" in [e["event_type"] for e in _events(fx.conn, pid)]


def test_protection_zero_position_does_not_touch_failed_fallback_action(fx, stack):
    """返工 5：零持仓收敛不改写 ACTION=FAILED 的兜底动作，不写取消事件。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44", protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    )
    calls: list[dict] = []
    stack.admission.protection_actions_handler = _make_fallback_handler(
        seed["protection_public_id"],
        stack,
        calls,
        fail_codes=["FAILED_ZERO_TEST"],
    )
    counts1 = _scan(fx)
    assert counts1["errors"] == 0
    p1 = _protection(fx.conn, pid)
    assert p1["status"] == "MANUAL_REVIEW"
    action1 = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s
          AND actor = 'SYSTEM'
          AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert action1["status"] == "FAILED"
    assert action1["error_code"] == "FAILED_ZERO_TEST"
    assert action1["applied_at"] is None

    _close_position_via_real_path(fx, stack)
    assert _protection(fx.conn, pid)["status"] == "MANUAL_REVIEW"
    seen_before_scan = len(stack.admission.protection_actions_seen)
    outcomes_before = len(_events(fx.conn, pid, "fallback_dispatch_outcome"))
    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    action2 = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s
          AND actor = 'SYSTEM'
          AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert int(action2["id"]) == int(action1["id"])
    assert action2["status"] == "FAILED"
    assert action2["error_code"] == action1["error_code"]
    assert action2["applied_at"] is None
    assert action2["result"] == action1["result"]
    assert _events(fx.conn, pid, "fallback_close_cancelled") == []
    assert len(stack.admission.protection_actions_seen) == seen_before_scan
    assert len(_events(fx.conn, pid, "fallback_dispatch_outcome")) == outcomes_before
    # FAILED 下保护既有 MANUAL_REVIEW 语义（零持仓无 blockers 不改写动作）。
    assert _protection(fx.conn, pid)["status"] == "MANUAL_REVIEW"


# ---------------------------------------------------------------------------
# R30 F-68：零持仓 + 在途 APPLIED 兜底单
# ---------------------------------------------------------------------------


def _zero_task_position(fx) -> None:
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE positions
            SET quantity = 0, margin = 0
            WHERE trade_task_id = %s AND instrument_id = %s
            """,
            (fx.trade_task_id, MARKET_INSTRUMENT),
        )
    fx.conn.commit()


def _seed_fallback_close_applied(fx, stack):
    """种下 FALLBACK_CLOSE + 当前周期 APPLIED 动作 + 在途兜底全平单（不成交）。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    p = _protection(fx.conn, pid)
    order_id, intent_id, _cl, order_pub = _insert_close_order_and_intent(
        fx.conn, stack, p
    )
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'FALLBACK_CLOSE',
                fallback_order_id = %s,
                fallback_requested_at = NOW(),
                cancel_requested_at = NOW(),
                updated_at = NOW()
            WHERE id = %s
            """,
            (order_id, pid),
        )
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                result, created_at, applied_at
            ) VALUES (
                %s::uuid, %s, 'FALLBACK_CLOSE', 'SYSTEM', 'RETRY_EXHAUSTED',
                'auto-fallback-1', 'APPLIED', 'RETRY_EXHAUSTED', 'FALLBACK_CLOSE',
                %s::jsonb, NOW(), NOW()
            )
            """,
            (
                str(uuid.uuid4()),
                pid,
                json.dumps(
                    {
                        "applied": True,
                        "code": "CLOSE_SUBMITTED",
                        "retryable": False,
                        "orderPublicId": order_pub,
                        "outcome": "CLOSE_SUBMITTED",
                    }
                ),
            ),
        )
    fx.conn.commit()
    return seed, pid, order_id, intent_id


@pytest.mark.parametrize("terminal_intent_state", ["CANCELED", "REJECTED"])
def test_protection_zero_position_in_flight_applied_fallback_keeps_fallback_then_terminal(
    fx, stack, terminal_intent_state
):
    """F-68：在途 APPLIED 兜底单 + 持仓归零不得 CLOSED/发 fallback_filled；
    节流告警；随后 intent CANCELED/REJECTED -> MANUAL_REVIEW/FALLBACK_REJECTED。"""
    seed, pid, order_id, intent_id = _seed_fallback_close_applied(fx, stack)
    _zero_task_position(fx)
    t0 = _now_utc()
    counts1 = _scan(fx, now=t0)
    assert counts1["errors"] == 0
    assert counts1["closed"] == 0
    assert counts1["fallback_filled"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "FALLBACK_CLOSE"
    assert p["closed_at"] is None
    alerts = [
        e
        for e in _events(fx.conn, pid, "naked_alert")
        if (e["detail"] or {}).get("reason") == "FALLBACK_IN_FLIGHT_ON_ZERO"
    ]
    assert len(alerts) == 1
    assert int(alerts[0]["detail"]["fallbackOrderId"]) == order_id
    assert alerts[0]["detail"]["intentState"] == "PENDING"
    assert alerts[0]["detail"]["actionId"] is not None

    # 重复扫描告警条数不增长（节流）
    counts2 = _scan(fx, now=t0 + timedelta(seconds=1))
    assert counts2["errors"] == 0
    assert counts2["naked_alerts"] == 0
    alerts = [
        e
        for e in _events(fx.conn, pid, "naked_alert")
        if (e["detail"] or {}).get("reason") == "FALLBACK_IN_FLIGHT_ON_ZERO"
    ]
    assert len(alerts) == 1

    with fx.conn.cursor() as cur:
        cur.execute(
            "UPDATE order_submit_intents SET state = %s WHERE id = %s",
            (terminal_intent_state, int(intent_id)),
        )
    fx.conn.commit()
    counts3 = _scan(fx, now=t0 + timedelta(seconds=2))
    assert counts3["errors"] == 0
    assert counts3["fallback_failed"] == 1
    assert counts3["fallback_filled"] == 0
    p3 = _protection(fx.conn, pid)
    assert p3["status"] == "MANUAL_REVIEW"
    assert p3["last_error"] == "FALLBACK_REJECTED"
    assert p3["closed_at"] is None
    assert _events(fx.conn, pid, "fallback_filled") == []
    assert not any(e["event_type"] == "closed" for e in _events(fx.conn, pid))


def test_protection_zero_position_in_flight_applied_fallback_then_filled_marks_manual_review(
    fx, stack
):
    """F-68：持仓先归零、兜底单随后 FILLED(filled>0) -> MANUAL_REVIEW/
    FALLBACK_FILLED_ON_ZERO + fallback_filled_on_zero + naked_alert，不发 fallback_filled。"""
    seed, pid, order_id, intent_id = _seed_fallback_close_applied(fx, stack)
    _zero_task_position(fx)
    t0 = _now_utc()
    _scan(fx, now=t0)
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET state = 'FILLED', filled_contracts = 3
            WHERE id = %s
            """,
            (int(intent_id),),
        )
        cur.execute(
            "UPDATE orders SET status = 'FILLED' WHERE id = %s", (order_id,)
        )
    fx.conn.commit()
    counts = _scan(fx, now=t0 + timedelta(seconds=1))
    assert counts["errors"] == 0
    assert counts["closed"] == 0
    assert counts["fallback_filled"] == 0
    assert counts["manual_review"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "FALLBACK_FILLED_ON_ZERO"
    assert p["closed_at"] is None
    assert _events(fx.conn, pid, "fallback_filled") == []
    ffz = _events(fx.conn, pid, "fallback_filled_on_zero")
    assert len(ffz) == 1
    detail = ffz[0]["detail"]
    assert int(detail["fallbackOrderId"]) == order_id
    assert detail["intentState"] == "FILLED"
    assert D(str(detail["filledContracts"])) == D("3")
    alerts = [
        e
        for e in _events(fx.conn, pid, "naked_alert")
        if (e["detail"] or {}).get("reason") == "FALLBACK_FILLED_ON_ZERO"
    ]
    assert len(alerts) == 1
    assert not any(e["event_type"] == "closed" for e in _events(fx.conn, pid))


def test_protection_zero_position_fallback_close_without_fill_evidence_closes_other(
    fx, stack
):
    """F-68：无当前周期成交证据的 FALLBACK_CLOSE + 零持仓 -> 正常 CLOSED，
    fallback_filled=0，closed 事件 detail 写 positionClosedBy=OTHER。"""
    entry_order_id, _intent, _cl = fx.insert_order_intent(fx.conn)
    pid, _pub = _seed_protection(
        fx.conn, fx, entry_order_id, status="FALLBACK_CLOSE"
    )
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET fallback_requested_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["closed"] == 1
    assert counts["fallback_filled"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "CLOSED"
    assert p["closed_at"] is not None
    assert _events(fx.conn, pid, "fallback_filled") == []
    closed_events = _events(fx.conn, pid, "closed")
    assert len(closed_events) == 1
    assert closed_events[0]["detail"]["positionClosedBy"] == "OTHER"


# ---------------------------------------------------------------------------
# R30 F-69：CLOSED 分支监控/入账/不误报
# ---------------------------------------------------------------------------


def test_protection_closed_triggered_fill_is_booked_via_monitor(fx, stack):
    """F-69/F-46：CLOSED 保护的 TRIGGERED 腿有成交必须经 _book_collected_fills
    入账（fills 真实 SQL 断言），腿终态且持仓归零后保持 CLOSED。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl = _latest_leg(legs, "STOP_LOSS")
    tp = _latest_leg(legs, "TAKE_PROFIT")
    with fx.conn.cursor() as cur:
        cur.execute(
            "UPDATE position_protections SET status = 'CLOSED', closed_at = NOW() WHERE id = %s",
            (pid,),
        )
    fx.conn.commit()
    triggered = stack.fake.tick("90000", DEEPCOIN_INST)
    assert len(triggered) == 1 and triggered[0]["ordId"] == sl["venue_order_id"]
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fills_booked"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "CLOSED"
    assert base._positions(fx.conn, fx.account_id) == []
    legs2 = _legs(fx.conn, pid)
    sl2 = [l for l in legs2 if int(l["id"]) == int(sl["id"])][0]
    tp2 = [l for l in legs2 if int(l["id"]) == int(tp["id"])][0]
    assert sl2["status"] == "FILLED"
    assert tp2["status"] == "CANCELLED"
    fills = base._fills(fx.conn, sl2["order_id"])
    assert len(fills) == 1
    assert D(str(fills[0]["quantity"])) == D("0.003")
    assert D(str(fills[0]["price"])) == D("90000")
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    assert not any(
        (e["detail"] or {}).get("outcome")
        in ("terminal_legs_unresolved", "closed_with_open_position")
        for e in _events(fx.conn, pid, "leg_reconciled")
    )


def test_protection_closed_with_newer_active_protection_row_does_not_raise_alert(
    fx, stack
):
    """F-69：同任务同标的同方向存在更新的非终态保护行时保持 CLOSED 不误报。"""
    seed = _entry_and_position(fx, stack)
    old_pid = seed["protection_id"]
    _scan(fx)
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED', cancelled_at = NOW(), updated_at = NOW()
            WHERE protection_id = %s
            """,
            (old_pid,),
        )
        cur.execute(
            "UPDATE position_protections SET status = 'CLOSED', closed_at = NOW() WHERE id = %s",
            (old_pid,),
        )
    fx.conn.commit()
    old_closed_at = _protection(fx.conn, old_pid)["closed_at"]
    entry2, _intent2, _cl2 = fx.insert_order_intent(fx.conn)
    new_pid, _pub2 = _seed_protection(
        fx.conn, fx, entry2, status="MANUAL_REVIEW"
    )
    assert new_pid > old_pid
    fx.conn.commit()
    old_events_before = _events(fx.conn, old_pid)
    counts = _scan(fx)
    assert counts["errors"] == 0
    p_old = _protection(fx.conn, old_pid)
    assert p_old["status"] == "CLOSED"
    assert p_old["closed_at"] == old_closed_at
    assert _events(fx.conn, old_pid) == old_events_before
    assert _events(fx.conn, old_pid, "naked_alert") == []
    assert _protection(fx.conn, new_pid)["status"] == "MANUAL_REVIEW"


@pytest.mark.parametrize("terminal_status", ["CLOSED", "VOIDED"])
def test_protection_terminal_with_position_and_all_legs_terminal_reopens_closed_with_open_position(
    fx, stack, terminal_status
):
    """F-69：历史 CLOSED/VOIDED 腿全终态但仍有正持仓且无其它保护行 ->
    MANUAL_REVIEW/CLOSED_WITH_OPEN_POSITION + 裸仓告警，重开清 closed_at、不清告警字段。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED', cancelled_at = NOW(), updated_at = NOW()
            WHERE protection_id = %s
            """,
            (pid,),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = %s, closed_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (terminal_status, pid),
        )
    fx.conn.commit()
    before = _protection(fx.conn, pid)
    assert before["closed_at"] is not None
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["manual_review"] == 1
    assert counts["naked_alerts"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "CLOSED_WITH_OPEN_POSITION"
    assert p["closed_at"] is None
    assert p["naked_since"] is not None
    assert p["last_naked_alert_at"] is not None
    reopened = [
        e
        for e in _events(fx.conn, pid, "leg_reconciled")
        if (e["detail"] or {}).get("outcome") == "closed_with_open_position"
    ]
    assert len(reopened) == 1
    detail = reopened[0]["detail"]
    assert detail["previousStatus"] == terminal_status
    assert detail["reopenedFrom"] == terminal_status
    assert detail["closedAt"] is not None
    assert detail["positionQuantity"] != "0"
    assert detail["blockers"] == []
    alerts = [
        e
        for e in _events(fx.conn, pid, "naked_alert")
        if (e["detail"] or {}).get("reason") == "CLOSED_WITH_OPEN_POSITION"
    ]
    assert len(alerts) == 1
    # 再扫一轮不重复升级/不重复告警（仍在节流窗口内）
    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    assert _protection(fx.conn, pid)["status"] == "MANUAL_REVIEW"
    assert len(_events(fx.conn, pid, "naked_alert")) == 1


# ---------------------------------------------------------------------------
# R31 F-93/F-69：终态（CLOSED/VOIDED）+ 零持仓不得静默清理/吞成交
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("terminal_status", ["CLOSED", "VOIDED"])
def test_protection_terminal_zero_position_live_leg_reopens_not_cancels(
    fx, stack, terminal_status
):
    """R31 F-93：CLOSED/VOIDED + 零持仓 + OPEN 活腿：不静默撤腿，显式重开
    MANUAL_REVIEW/TERMINAL_LEGS_UNRESOLVED + 裸仓告警。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 2
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE positions
            SET quantity = 0, margin = 0
            WHERE trade_task_id = %s AND instrument_id = %s
            """,
            (fx.trade_task_id, MARKET_INSTRUMENT),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = %s, closed_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (terminal_status, pid),
        )
    fx.conn.commit()
    stack.fake.clear_requests()
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["closed"] == 0
    assert counts["legs_cancelled"] == 0
    assert counts["manual_review"] == 1
    assert counts["naked_alerts"] == 1
    assert _post_count(stack.fake, "/deepcoin/trade/cancel-trigger-order") == 0
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "TERMINAL_LEGS_UNRESOLVED"
    assert p["closed_at"] is None
    assert p["naked_since"] is not None
    assert p["last_naked_alert_at"] is not None
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2
    assert all(l["status"] == "OPEN" for l in legs)
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 2
    reopened = [
        e
        for e in _events(fx.conn, pid, "leg_reconciled")
        if (e["detail"] or {}).get("outcome") == "terminal_legs_unresolved"
    ]
    assert len(reopened) == 1
    detail = reopened[0]["detail"]
    assert detail["previousStatus"] == terminal_status
    assert detail["reopenedFrom"] == terminal_status
    assert detail["blockers"] == ["OPEN"]
    assert detail["positionQuantity"] == "0"
    assert detail["fillsBooked"] == 0
    alerts = [
        e
        for e in _events(fx.conn, pid, "naked_alert")
        if (e["detail"] or {}).get("reason") == "TERMINAL_LEGS_UNRESOLVED"
    ]
    assert len(alerts) == 1


@pytest.mark.parametrize("terminal_status", ["CLOSED", "VOIDED"])
def test_protection_terminal_zero_position_triggered_fill_reopens_oversell(
    fx, stack, terminal_status
):
    """R31 F-93：CLOSED/VOIDED + 零持仓 + TRIGGERED 成交超卖：显式重开
    MANUAL_REVIEW/OVERSELL_DETECTED、写 oversell_detected + naked_alert，不吞成交/超卖。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl = _latest_leg(legs, "STOP_LOSS")
    tp = _latest_leg(legs, "TAKE_PROFIT")
    triggered = stack.fake.tick("90000", DEEPCOIN_INST)
    assert len(triggered) == 1 and triggered[0]["ordId"] == sl["venue_order_id"]
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE positions
            SET quantity = 0, margin = 0
            WHERE trade_task_id = %s AND instrument_id = %s
            """,
            (fx.trade_task_id, MARKET_INSTRUMENT),
        )
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED', cancelled_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (int(tp["id"]),),
        )
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'TRIGGERED',
                triggered_at = COALESCE(triggered_at, NOW()),
                updated_at = NOW()
            WHERE id = %s
            """,
            (int(sl["id"]),),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = %s, closed_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (terminal_status, pid),
        )
    fx.conn.commit()
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fills_booked"] == 0
    assert counts["oversell_detected"] == 1
    assert counts["manual_review"] == 1
    assert counts["manual_review_skipped"] == 0
    assert counts["naked_alerts"] == 1
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "OVERSELL_DETECTED"
    assert p["closed_at"] is None
    assert p["naked_since"] is not None
    assert p["last_naked_alert_at"] is not None
    legs2 = _legs(fx.conn, pid)
    sl2 = [l for l in legs2 if int(l["id"]) == int(sl["id"])][0]
    tp2 = [l for l in legs2 if int(l["id"]) == int(tp["id"])][0]
    assert sl2["status"] == "TRIGGERED"
    assert tp2["status"] == "CANCELLED"
    oversell = _events(fx.conn, pid, "oversell_detected")
    assert len(oversell) == 1
    detail = oversell[0]["detail"]
    assert int(detail["legId"]) == int(sl["id"])
    assert D(str(detail["fillQty"])) == D("3")
    assert D(str(detail["positionRemaining"])) == D("0")
    assert D(str(detail["excess"])) == D("3")
    assert detail["previousStatus"] == terminal_status
    assert detail["reopenedFrom"] == terminal_status
    alerts = [
        e
        for e in _events(fx.conn, pid, "naked_alert")
        if (e["detail"] or {}).get("reason") == "OVERSELL_DETECTED"
    ]
    assert len(alerts) == 1


# ---------------------------------------------------------------------------
# R30 F-71：REARM 后不复活旧周期 APPLIED 兜底动作
# ---------------------------------------------------------------------------


def test_protection_rearm_new_cycle_ignores_old_applied_fallback_order(
    fx, stack
):
    """F-71：旧周期 APPLIED 终态 -> REARM -> 新周期兜底指向新单，不因旧单终态误转人工。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44",
        protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1),
    )
    calls: list[dict] = []
    stack.admission.protection_actions_handler = _make_fallback_handler(
        seed["protection_public_id"], stack, calls
    )
    counts1 = _scan(fx)
    assert counts1["errors"] == 0
    assert counts1["fallbacks_submitted"] == 1
    p1 = _protection(fx.conn, pid)
    assert p1["status"] == "FALLBACK_CLOSE"
    old_order = int(p1["fallback_order_id"])
    first_action = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert first_action["idempotency_key"] == "auto-fallback-1"
    assert first_action["status"] == "APPLIED"
    assert len(calls) == 1

    # 旧兜底单终态（CANCELED）：_monitor_fallback -> MANUAL_REVIEW/FALLBACK_REJECTED
    with fx.conn.cursor() as cur:
        cur.execute(
            "UPDATE order_submit_intents SET state = 'CANCELED' WHERE order_id = %s",
            (old_order,),
        )
        cur.execute(
            "UPDATE orders SET status = 'CANCELLED' WHERE id = %s",
            (old_order,),
        )
    fx.conn.commit()
    counts_fail = _scan(fx)
    assert counts_fail["errors"] == 0
    p_fail = _protection(fx.conn, pid)
    assert p_fail["status"] == "MANUAL_REVIEW"
    assert p_fail["last_error"] == "FALLBACK_REJECTED"

    # 真实 Java REARM 落库等效：APPLIED REARM 动作行 + 保护字段重置
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                result, created_at, applied_at
            ) VALUES (
                %s::uuid, %s, 'REARM', 'USER', 'test rearm',
                'rearm-r30-f71', 'APPLIED', 'MANUAL_REVIEW', 'ATTACHING',
                %s::jsonb, NOW(), NOW()
            )
            """,
            (str(uuid.uuid4()), pid, json.dumps({"outcome": "REARMED"})),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'ATTACHING',
                retry_count = 0,
                next_retry_at = NOW(),
                last_error = NULL,
                last_detail = NULL,
                cancel_requested_at = NULL,
                fallback_order_id = NULL,
                fallback_requested_at = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    p_rearm = _protection(fx.conn, pid)
    # REARM 后尚未派发新兜底：_resolve_fallback_order_id 返回 None 且不回填旧单
    assert protection._resolve_fallback_order_id(fx.conn, p_rearm) is None
    assert _protection(fx.conn, pid)["fallback_order_id"] is None

    # 新周期再次兜底
    stack.fake.set_trigger_behavior(
        "reject:44",
        protection.format_trigger_client_order_id(pid, "STOP_LOSS", 2),
    )
    trigger_posts_before = _post_count(stack.fake, "/deepcoin/trade/trigger-order")
    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    assert counts2["fallback_requested"] == 1
    assert counts2["fallbacks_submitted"] == 1
    p2 = _protection(fx.conn, pid)
    assert p2["status"] == "FALLBACK_CLOSE"
    new_order = int(p2["fallback_order_id"])
    assert new_order != old_order
    assert len(calls) == 2
    assert (
        _post_count(stack.fake, "/deepcoin/trade/trigger-order")
        == trigger_posts_before + 1
    )
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            SELECT * FROM protection_actions
            WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
            ORDER BY id
            """,
            (pid,),
        )
        actions = [dict(r) for r in cur.fetchall()]
    assert [a["idempotency_key"] for a in actions] == [
        "auto-fallback-1",
        "auto-fallback-2",
    ]
    assert [a["status"] for a in actions] == ["APPLIED", "APPLIED"]
    # 新周期 intent 仍 PENDING：再扫不因旧单 CANCELED 误转 MANUAL_REVIEW
    counts3 = _scan(fx)
    assert counts3["errors"] == 0
    p3 = _protection(fx.conn, pid)
    assert p3["status"] == "FALLBACK_CLOSE"
    assert int(p3["fallback_order_id"]) == new_order
    assert len(calls) == 2


def test_protection_half_rearm_without_action_row_does_not_backfill_old_fallback(
    fx, stack
):
    """F-71 二次校验：只改字段不写 REARM 动作行 / fallback_requested_at 为空
    都不回填旧周期 APPLIED 兜底单。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    p = _protection(fx.conn, pid)
    order_id, _intent_id, _cl, order_pub = _insert_close_order_and_intent(
        fx.conn, stack, p
    )
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'FALLBACK_CLOSE',
                fallback_order_id = %s,
                fallback_requested_at = NOW(),
                updated_at = NOW()
            WHERE id = %s
            """,
            (order_id, pid),
        )
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                result, created_at, applied_at
            ) VALUES (
                %s::uuid, %s, 'FALLBACK_CLOSE', 'SYSTEM', 'RETRY_EXHAUSTED',
                'auto-fallback-1', 'APPLIED', 'RETRY_EXHAUSTED', 'FALLBACK_CLOSE',
                %s::jsonb, NOW(), NOW()
            )
            """,
            (
                str(uuid.uuid4()),
                pid,
                json.dumps({"applied": True, "orderPublicId": order_pub}),
            ),
        )
    fx.conn.commit()
    assert (
        protection._resolve_fallback_order_id(fx.conn, _protection(fx.conn, pid))
        == order_id
    )

    # 半截 REARM A：清 fallback_order_id 并把 fallback_requested_at 推后，无 REARM 行
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET fallback_order_id = NULL,
                fallback_requested_at = NOW() + INTERVAL '1 minute',
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    assert (
        protection._resolve_fallback_order_id(fx.conn, _protection(fx.conn, pid))
        is None
    )
    assert _protection(fx.conn, pid)["fallback_order_id"] is None

    # 半截 REARM B：fallback_requested_at 为空
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET fallback_order_id = NULL,
                fallback_requested_at = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    assert (
        protection._resolve_fallback_order_id(fx.conn, _protection(fx.conn, pid))
        is None
    )
    assert _protection(fx.conn, pid)["fallback_order_id"] is None

    # 补 REARM 行但 fallback_requested_at 为空：仍无当前周期证据
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                result, created_at, applied_at
            ) VALUES (
                %s::uuid, %s, 'REARM', 'USER', 'half rearm',
                'rearm-half', 'APPLIED', 'MANUAL_REVIEW', 'ATTACHING',
                %s::jsonb, NOW(), NOW()
            )
            """,
            (str(uuid.uuid4()), pid, json.dumps({"outcome": "REARMED"})),
        )
    fx.conn.commit()
    assert (
        protection._resolve_fallback_order_id(fx.conn, _protection(fx.conn, pid))
        is None
    )
    assert _protection(fx.conn, pid)["fallback_order_id"] is None


# ---------------------------------------------------------------------------
# R30 F-70：撤单被拒后的复核（只有明确证据才收敛）
# ---------------------------------------------------------------------------


def _setup_cancel_reject_case(fx, stack):
    """挂腿后置 cancel_requested_at 并有在途平仓单，使下一轮进入撤活腿路径。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl = _latest_leg(legs, "STOP_LOSS")
    tp = _latest_leg(legs, "TAKE_PROFIT")
    p = _protection(fx.conn, pid)
    _insert_close_order_and_intent(fx.conn, stack, p)
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET cancel_requested_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    stack.fake.set_trigger_cancel_behavior("reject:51400")
    return seed, pid, sl, tp


def test_protection_cancel_reject_empty_lists_keeps_cancel_unknown(fx, stack):
    """F-70：撤单被拒后复核遇空列表不得判 CANCELLED，保持 CANCEL_UNKNOWN。"""
    seed, pid, sl, tp = _setup_cancel_reject_case(fx, stack)
    with stack.fake._lock:
        stack.fake.trigger_orders.clear()
        stack.fake.trigger_orders_by_cl.clear()
    posts_before = _post_count(stack.fake, "/deepcoin/trade/trigger-order")
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["legs_cancelled"] == 0
    legs2 = _legs(fx.conn, pid)
    assert len(legs2) == 2
    assert all(l["status"] == "CANCEL_UNKNOWN" for l in legs2)
    p = _protection(fx.conn, pid)
    assert p["status"] != "CLOSED"
    assert p["closed_at"] is None
    assert (
        _post_count(stack.fake, "/deepcoin/trade/trigger-order")
        == posts_before
    )


def test_protection_cancel_reject_without_clordid_echo_keeps_cancel_unknown(
    fx, stack
):
    """F-70：挂单行不回显 clOrdId 且目标腿不在其中 -> 否定证据不完整，保持未决。"""
    seed, pid, sl, tp = _setup_cancel_reject_case(fx, stack)
    with stack.fake._lock:
        stack.fake.trigger_orders.pop(str(sl["venue_order_id"]), None)
        stack.fake.trigger_orders_by_cl.pop(str(sl["client_order_id"]), None)
        stack.fake.trigger_echo_client_order_id = False
    posts_before = _post_count(stack.fake, "/deepcoin/trade/trigger-order")
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["legs_cancelled"] == 0
    legs2 = _legs(fx.conn, pid)
    sl_now = [l for l in legs2 if int(l["id"]) == int(sl["id"])][0]
    tp_now = [l for l in legs2 if int(l["id"]) == int(tp["id"])][0]
    assert sl_now["status"] == "CANCEL_UNKNOWN"
    assert tp_now["status"] == "OPEN"  # 对应挂单仍按 ordId 匹配 -> 明确 OPEN
    p = _protection(fx.conn, pid)
    assert p["status"] != "CLOSED"
    assert p["closed_at"] is None
    assert (
        _post_count(stack.fake, "/deepcoin/trade/trigger-order")
        == posts_before
    )


def test_protection_cancel_reject_window_not_covering_keeps_cancel_unknown(
    fx, stack
):
    """F-70：查询窗口未覆盖提交时刻（cTime 晚于 submitted_at）-> 保持未决。"""
    seed, pid, sl, tp = _setup_cancel_reject_case(fx, stack)
    with stack.fake._lock:
        stack.fake.trigger_orders.pop(str(sl["venue_order_id"]), None)
        stack.fake.trigger_orders_by_cl.pop(str(sl["client_order_id"]), None)
        tp_trig = stack.fake.trigger_orders.get(str(tp["venue_order_id"]))
        assert tp_trig is not None
        tp_trig["cTime"] = int(time.time() * 1000) + 60_000
    posts_before = _post_count(stack.fake, "/deepcoin/trade/trigger-order")
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["legs_cancelled"] == 0
    legs2 = _legs(fx.conn, pid)
    sl_now = [l for l in legs2 if int(l["id"]) == int(sl["id"])][0]
    tp_now = [l for l in legs2 if int(l["id"]) == int(tp["id"])][0]
    assert sl_now["status"] == "CANCEL_UNKNOWN"
    assert tp_now["status"] == "OPEN"
    p = _protection(fx.conn, pid)
    assert p["status"] != "CLOSED"
    assert p["closed_at"] is None
    assert (
        _post_count(stack.fake, "/deepcoin/trade/trigger-order")
        == posts_before
    )


def test_protection_cancel_reject_confirmed_cancelled_marks_cancelled(fx, stack):
    """F-70：历史回显匹配且 triggerTime=0（明确已撤）-> 腿 CANCELLED。"""
    seed, pid, sl, tp = _setup_cancel_reject_case(fx, stack)
    assert stack.fake.cancel_trigger_order(sl["venue_order_id"]) is not None
    posts_before = _post_count(stack.fake, "/deepcoin/trade/trigger-order")
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["legs_cancelled"] == 1
    legs2 = _legs(fx.conn, pid)
    sl_now = [l for l in legs2 if int(l["id"]) == int(sl["id"])][0]
    tp_now = [l for l in legs2 if int(l["id"]) == int(tp["id"])][0]
    assert sl_now["status"] == "CANCELLED"
    assert tp_now["status"] == "OPEN"
    confirmed = [
        e
        for e in _events(fx.conn, pid, "leg_cancelled")
        if int(e["leg_id"] or 0) == int(sl["id"])
    ]
    assert len(confirmed) == 1
    assert (
        confirmed[0]["detail"]["reason"]
        == "CANCEL_REJECTED_CONFIRMED_TERMINAL"
    )
    p = _protection(fx.conn, pid)
    assert p["status"] != "CLOSED"
    assert (
        _post_count(stack.fake, "/deepcoin/trade/trigger-order")
        == posts_before
    )


# ---------------------------------------------------------------------------
# R30 F-77：兜底可重试冲突上限/等待型不计入
# ---------------------------------------------------------------------------


def _sequence_retryable_handler(codes: list[str]):
    queue = list(codes)
    seen: list[dict] = []

    def handler(payload: dict) -> dict:
        seen.append(dict(payload))
        code = queue.pop(0) if len(queue) > 1 else queue[0]
        return {
            "applied": False,
            "code": code,
            "retryable": True,
            "statusBefore": "FALLBACK_CLOSE",
            "statusAfter": "FALLBACK_CLOSE",
            "orderPublicId": None,
        }

    handler.seen = seen  # type: ignore[attr-defined]
    return handler


def test_protection_fallback_conflict_retry_limit_escalates(
    fx, stack, monkeypatch
):
    """F-77：连续 VENUE_POSITION_MISMATCH 达阈值 -> FAILED + MANUAL_REVIEW + 事件/告警各 1。"""
    monkeypatch.setenv(
        "TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT", "3"
    )
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44",
        protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1),
    )
    handler = _sequence_retryable_handler(["VENUE_POSITION_MISMATCH"] * 6)
    stack.admission.protection_actions_handler = handler
    counts1 = _scan(fx)
    assert counts1["errors"] == 0
    assert len(handler.seen) == 1
    p1 = _protection(fx.conn, pid)
    assert p1["status"] == "FALLBACK_CLOSE"
    action1 = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert action1["status"] == "PENDING"
    assert int(action1["result"]["attempts"]) == 1
    assert int(action1["result"]["consecutiveConflicts"]) == 1

    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    assert len(handler.seen) == 2
    assert _protection(fx.conn, pid)["status"] == "FALLBACK_CLOSE"

    counts3 = _scan(fx)
    assert counts3["errors"] == 0
    assert counts3["fallback_retry_exhausted"] == 1
    assert counts3["manual_review"] == 1
    assert counts3["naked_alerts"] == 1
    assert len(handler.seen) == 3
    p3 = _protection(fx.conn, pid)
    assert p3["status"] == "MANUAL_REVIEW"
    assert p3["last_error"] == "FALLBACK_RETRY_LIMIT"
    action3 = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert action3["status"] == "FAILED"
    assert action3["error_code"] == "RETRYABLE_CONFLICT_LIMIT"
    assert action3["applied_at"] is None
    assert int(action3["result"]["attempts"]) == 3
    assert action3["result"]["lastCode"] == "VENUE_POSITION_MISMATCH"
    assert int(action3["result"]["consecutiveConflicts"]) == 3
    exhausted = _events(fx.conn, pid, "fallback_retry_exhausted")
    assert len(exhausted) == 1
    assert exhausted[0]["detail"]["lastCode"] == "VENUE_POSITION_MISMATCH"
    assert int(exhausted[0]["detail"]["attempts"]) == 3
    alerts = [
        e
        for e in _events(fx.conn, pid, "naked_alert")
        if (e["detail"] or {}).get("reason") == "FALLBACK_RETRY_LIMIT"
    ]
    assert len(alerts) == 1
    assert int(alerts[0]["detail"]["attempts"]) == 3

    # 此后不再派发，也不新建订单（仅入场单）
    _scan(fx)
    _scan(fx)
    assert len(handler.seen) == 3
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 1
    fx.conn.commit()


def test_protection_fallback_waiting_code_resets_conflict_counter(
    fx, stack, monkeypatch
):
    """F-77：N-1 次冲突后出现等待型结果 -> 连续冲突计数归零、不升级。"""
    monkeypatch.setenv(
        "TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT", "3"
    )
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44",
        protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1),
    )
    handler = _sequence_retryable_handler(
        [
            "VENUE_POSITION_MISMATCH",
            "VENUE_POSITION_MISMATCH",
            "PARTIAL_CLOSE_IN_FLIGHT",
            "VENUE_POSITION_MISMATCH",
            "VENUE_POSITION_MISMATCH",
            "VENUE_POSITION_MISMATCH",
        ]
    )
    stack.admission.protection_actions_handler = handler
    for expected in range(1, 6):
        counts = _scan(fx)
        assert counts["errors"] == 0
        assert len(handler.seen) == expected
    p = _protection(fx.conn, pid)
    assert p["status"] == "FALLBACK_CLOSE"
    action = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert action["status"] == "PENDING"
    assert int(action["result"]["attempts"]) == 5
    assert int(action["result"]["consecutiveConflicts"]) == 2
    assert _events(fx.conn, pid, "fallback_retry_exhausted") == []
    assert not any(
        (e["detail"] or {}).get("reason") == "FALLBACK_RETRY_LIMIT"
        for e in _events(fx.conn, pid, "naked_alert")
    )


def test_protection_fallback_waiting_code_repeatedly_never_escalates(
    fx, stack, monkeypatch
):
    """F-77：连续等待型 PARTIAL_CLOSE_IN_FLIGHT 不计入冲突阈值、不升级。"""
    monkeypatch.setenv(
        "TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT", "2"
    )
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44",
        protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1),
    )
    handler = _sequence_retryable_handler(["PARTIAL_CLOSE_IN_FLIGHT"] * 5)
    stack.admission.protection_actions_handler = handler
    for expected in range(1, 5):
        counts = _scan(fx)
        assert counts["errors"] == 0
        assert len(handler.seen) == expected
    p = _protection(fx.conn, pid)
    assert p["status"] == "FALLBACK_CLOSE"
    action = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert action["status"] == "PENDING"
    assert int(action["result"]["attempts"]) == 4
    assert int(action["result"]["consecutiveConflicts"]) == 0
    assert _events(fx.conn, pid, "fallback_retry_exhausted") == []
    assert _events(fx.conn, pid, "fallback_retry_scheduled") != []


# ---------------------------------------------------------------------------
# R30 F-80 / F-84：事故键去重与并发状态守卫
# ---------------------------------------------------------------------------


def test_manual_review_records_new_incident_per_event_key(fx, stack):
    """F-80：同一错误码、不同腿集合/不同成交各有独立事件；同键不重复。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    legs = _legs(fx.conn, pid)
    sl = _latest_leg(legs, "STOP_LOSS")
    tp = _latest_leg(legs, "TAKE_PROFIT")
    now = _now_utc()

    counts = protection._empty_counts()
    assert protection._set_manual_review(
        fx.conn,
        pid,
        now=now,
        error="OVERSELL_DETECTED",
        detail=f"legId={sl['id']} tradeId=trade-a",
        counts=counts,
        event_type="oversell_detected",
        event_detail={"legId": int(sl["id"]), "tradeId": "trade-a", "excess": "1"},
        leg_id=int(sl["id"]),
        observed_status="ATTACHED",
    ) is True
    assert len(_events(fx.conn, pid, "oversell_detected")) == 1
    assert counts["manual_review"] == 1

    # 同事故键重复：不重复写事件
    assert protection._set_manual_review(
        fx.conn,
        pid,
        now=now,
        error="OVERSELL_DETECTED",
        detail=f"legId={sl['id']} tradeId=trade-a",
        counts=counts,
        event_type="oversell_detected",
        event_detail={"legId": int(sl["id"]), "tradeId": "trade-a", "excess": "1"},
        leg_id=int(sl["id"]),
        observed_status="MANUAL_REVIEW",
    ) is False
    assert len(_events(fx.conn, pid, "oversell_detected")) == 1

    # 同错码、不同成交 -> 新事故事件
    assert protection._set_manual_review(
        fx.conn,
        pid,
        now=now,
        error="OVERSELL_DETECTED",
        detail=f"legId={sl['id']} tradeId=trade-b",
        counts=counts,
        event_type="oversell_detected",
        event_detail={"legId": int(sl["id"]), "tradeId": "trade-b", "excess": "1"},
        leg_id=int(sl["id"]),
        observed_status="MANUAL_REVIEW",
    ) is False
    assert len(_events(fx.conn, pid, "oversell_detected")) == 2

    # 同错码、不同腿集合 -> 新事故事件
    assert protection._set_manual_review(
        fx.conn,
        pid,
        now=now,
        error="OVERSELL_DETECTED",
        detail=f"legId={tp['id']} tradeId=trade-b",
        counts=counts,
        event_type="oversell_detected",
        event_detail={"legId": int(tp["id"]), "tradeId": "trade-b", "excess": "1"},
        leg_id=int(tp["id"]),
        observed_status="MANUAL_REVIEW",
    ) is False
    events = _events(fx.conn, pid, "oversell_detected")
    assert len(events) == 3
    assert {e["leg_id"] for e in events} == {int(sl["id"]), int(tp["id"])}


def test_set_manual_review_state_guard_skips_concurrent_rearm(fx, stack):
    """F-84/R31：A 持旧快照写回遇 B 的 REARM（ATTACHING）不覆盖；ATTACHING 即使
    读到最新快照也不可覆盖；同轮 updated_at 变化不自失效；合法源状态新快照可正常升级。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    assert _protection(fx.conn, pid)["status"] == "ATTACHED"

    # 对照：先取快照，再更新 updated_at（如写告警字段），仍能升级（不按 updated_at 校验）
    snapshot = _protection(fx.conn, pid)
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET last_naked_alert_at = NOW(), updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    counts1 = protection._empty_counts()
    assert protection._set_manual_review(
        fx.conn,
        pid,
        now=_now_utc(),
        error="ESCALATE_CONTROL",
        detail="control",
        counts=counts1,
        observed_status=snapshot["status"],
    ) is True
    p1 = _protection(fx.conn, pid)
    assert p1["status"] == "MANUAL_REVIEW"
    assert p1["last_error"] == "ESCALATE_CONTROL"

    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'RETRY_EXHAUSTED', last_error = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()

    conn_a = db.connect()
    conn_b = db.connect()
    try:
        # 连接 A 持旧快照（等效跨 HTTP 调用期间 B 已迁移状态）
        old_snapshot = _protection(conn_a, pid)
        assert old_snapshot["status"] == "RETRY_EXHAUSTED"
        # 连接 B：与 Java REARM 落库等效（REARM APPLIED 动作 + ATTACHING + 清闩锁）
        with conn_b.cursor() as cur:
            cur.execute(
                """
                INSERT INTO protection_actions (
                    public_id, protection_id, action, actor, reason,
                    idempotency_key, status, status_before, status_after,
                    result, created_at, applied_at
                ) VALUES (
                    %s::uuid, %s, 'REARM', 'USER', 'concurrent rearm',
                    'rearm-r30-f84', 'APPLIED', 'MN_FAKE', 'ATTACHING',
                    %s::jsonb, NOW(), NOW()
                )
                """,
                (str(uuid.uuid4()), pid, json.dumps({"outcome": "REARMED"})),
            )
            cur.execute(
                """
                UPDATE position_protections
                SET status = 'ATTACHING',
                    retry_count = 0,
                    next_retry_at = NOW(),
                    last_error = NULL,
                    last_detail = NULL,
                    cancel_requested_at = NULL,
                    fallback_order_id = NULL,
                    fallback_requested_at = NULL,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (pid,),
            )
        conn_b.commit()

        # 连接 A 持旧快照写回：状态守卫拒绝，不覆盖 ATTACHING
        counts2 = protection._empty_counts()
        assert protection._set_manual_review(
            conn_a,
            pid,
            now=_now_utc(),
            error="ESCALATE_STALE",
            detail="stale snapshot",
            counts=counts2,
            observed_status=old_snapshot["status"],
        ) is False
        p_after = _protection(fx.conn, pid)
        assert p_after["status"] == "ATTACHING"
        assert p_after["last_error"] is None
        assert counts2["manual_review"] == 0
        skipped = _events(fx.conn, pid, "manual_review_skipped_state_changed")
        assert len(skipped) == 1
        detail = skipped[0]["detail"]
        assert detail["observedStatus"] == "RETRY_EXHAUSTED"
        assert detail["freshStatus"] == "ATTACHING"
        assert detail["error"] == "ESCALATE_STALE"

        # R31 F-84 新契约：ATTACHING 属并发 REARM 新周期，即使调用方读到最新
        # ATTACHING 快照也不得覆盖；写 skipped 事件且状态保持。
        conn_a.rollback()
        fresh_snapshot = _protection(conn_a, pid)
        assert fresh_snapshot["status"] == "ATTACHING"
        counts3 = protection._empty_counts()
        assert protection._set_manual_review(
            conn_a,
            pid,
            now=_now_utc(),
            error="ESCALATE_ATTACHING",
            detail="attaching source not allowed",
            counts=counts3,
            observed_status=fresh_snapshot["status"],
        ) is False
        p_attaching = _protection(fx.conn, pid)
        assert p_attaching["status"] == "ATTACHING"
        assert p_attaching["last_error"] is None
        assert counts3["manual_review"] == 0
        assert counts3["manual_review_skipped"] == 1
        skipped2 = _events(fx.conn, pid, "manual_review_skipped_state_changed")
        assert len(skipped2) == 2
        detail2 = skipped2[-1]["detail"]
        assert detail2["observedStatus"] == "ATTACHING"
        assert detail2["freshStatus"] == "ATTACHING"
        assert detail2["error"] == "ESCALATE_ATTACHING"

        # 同一连接用合法源状态（ATTACHED）的新快照仍可正常升级（证明守卫不失效）
        with fx.conn.cursor() as cur:
            cur.execute(
                "UPDATE position_protections SET status = 'ATTACHED' WHERE id = %s",
                (pid,),
            )
        fx.conn.commit()
        conn_a.rollback()
        attached_snapshot = _protection(conn_a, pid)
        assert attached_snapshot["status"] == "ATTACHED"
        counts4 = protection._empty_counts()
        assert protection._set_manual_review(
            conn_a,
            pid,
            now=_now_utc(),
            error="ESCALATE_FRESH",
            detail="fresh snapshot",
            counts=counts4,
            observed_status=attached_snapshot["status"],
        ) is True
        p_fresh = _protection(fx.conn, pid)
        assert p_fresh["status"] == "MANUAL_REVIEW"
        assert p_fresh["last_error"] == "ESCALATE_FRESH"
    finally:
        conn_a.close()
        conn_b.close()


def test_set_manual_review_without_observed_status_fails_closed(fx, stack):
    """R31 F-84：未传调用开头快照时 fail-closed：不写 MANUAL_REVIEW，仅写
    manual_review_skipped_state_changed 诊断事件。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    assert _protection(fx.conn, pid)["status"] == "ATTACHED"
    counts = protection._empty_counts()
    assert protection._set_manual_review(
        fx.conn,
        pid,
        now=_now_utc(),
        error="MISSING_OBSERVED_STATUS",
        detail="caller snapshot missing",
        counts=counts,
    ) is False
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHED"
    assert p["last_error"] is None
    assert counts["manual_review"] == 0
    assert counts["manual_review_skipped"] == 1
    skipped = _events(fx.conn, pid, "manual_review_skipped_state_changed")
    assert len(skipped) == 1
    detail = skipped[0]["detail"]
    assert detail["error"] == "MISSING_OBSERVED_STATUS"
    assert detail["observedStatus"] is None
    assert detail["freshStatus"] == "ATTACHED"


def _simulate_concurrent_rearm(
    conn, protection_id: int, *, status_before: str, idempotency_key: str
) -> None:
    """独立连接模拟 Java REARM APPLIED 落库（置 ATTACHING、清错误/闩锁）。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                result, created_at, applied_at
            ) VALUES (
                %s::uuid, %s, 'REARM', 'USER', 'concurrent rearm',
                %s, 'APPLIED', %s, 'ATTACHING',
                %s::jsonb, NOW(), NOW()
            )
            """,
            (
                str(uuid.uuid4()),
                int(protection_id),
                idempotency_key,
                status_before,
                json.dumps({"outcome": "REARMED"}),
            ),
        )
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'ATTACHING',
                retry_count = 0,
                next_retry_at = NOW(),
                last_error = NULL,
                last_detail = NULL,
                cancel_requested_at = NULL,
                fallback_order_id = NULL,
                fallback_requested_at = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (int(protection_id),),
        )
    conn.commit()


def test_attach_missing_legs_spec_unavailable_marks_manual_review(fx, stack):
    """R32 F-94：正常同周期 PENDING->ATTACHING 扫描中 tickSz 缺失时，
    INSTRUMENT_SPEC_UNAVAILABLE 必须升级 MANUAL_REVIEW，不得滞留 ATTACHING。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT spec_json FROM order_submit_intents WHERE order_id = %s",
            (int(seed["entry_order_id"]),),
        )
        spec = cur.fetchone()["spec_json"]
    if isinstance(spec, str):
        spec = json.loads(spec)
    spec = dict(spec)
    spec.pop("tickSz", None)
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents
            SET spec_json = %s::jsonb
            WHERE order_id = %s
            """,
            (json.dumps(spec), int(seed["entry_order_id"])),
        )
    fx.conn.commit()
    with stack.fake._lock:
        for item in stack.fake.instruments:
            if str(item.get("instId")) == DEEPCOIN_INST:
                item.pop("tickSz", None)

    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "INSTRUMENT_SPEC_UNAVAILABLE"
    assert counts["manual_review"] == 1
    assert counts["manual_review_skipped"] == 0
    assert _events(fx.conn, pid, "manual_review_skipped_state_changed") == []
    reconciled = _events(fx.conn, pid, "leg_reconciled")
    assert any(
        e["detail"].get("error") == "INSTRUMENT_SPEC_UNAVAILABLE"
        for e in reconciled
    )


def test_maybe_resize_cancel_unknown_during_attaching_marks_manual_review(
    fx, stack,
):
    """R32 F-94：保护状态 ATTACHING 且 OPEN 腿张数与持仓换算不一致时，
    resize 撤单结果未知必须升级 MANUAL_REVIEW(RESIZE_CANCEL_UNKNOWN)。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    assert _protection(fx.conn, pid)["status"] == "ATTACHED"
    legs = _legs(fx.conn, pid)
    sl = _latest_leg(legs, "STOP_LOSS")
    tp = _latest_leg(legs, "TAKE_PROFIT")
    assert sl is not None and tp is not None

    # 部分平仓 1 张（持仓 3 -> 2），使既有 OPEN 腿 3 张与 desired_contracts=2
    # 不一致，并把保护置为 ATTACHING 模拟同周期重挂状态。
    close_order_id, _close_intent, close_cl = fx.insert_order_intent(
        fx.conn,
        direction="LONG",
        position_effect="CLOSE",
        contracts="1",
        planned_base_qty="0.001",
        contract_value="0.001",
    )
    base._claim_and_process(fx.conn, close_order_id)
    stack.fake.fill_order(close_cl, 1, "100000", "0.03")
    real_execution.reconcile_real_intents(fx.conn)
    positions = base._positions(fx.conn, fx.account_id)
    assert len(positions) == 1
    assert D(str(positions[0]["quantity"])) == D("0.002")
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'ATTACHING',
                last_error = NULL,
                last_detail = NULL,
                naked_since = NULL,
                last_naked_alert_at = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    stack.fake.set_trigger_cancel_behavior("http500", sl["venue_order_id"])

    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "RESIZE_CANCEL_UNKNOWN"
    assert counts["manual_review"] == 1
    assert counts["manual_review_skipped"] == 0
    legs_after = _legs(fx.conn, pid)
    sl_now = [l for l in legs_after if int(l["id"]) == int(sl["id"])][0]
    assert sl_now["status"] == "CANCEL_UNKNOWN"
    assert _events(fx.conn, pid, "manual_review_skipped_state_changed") == []


def test_attach_missing_legs_spec_unavailable_skips_concurrent_rearm(
    fx, stack
):
    """R32 F-94：REARM 前已开始的旧扫描携带旧周期令牌进入
    _attach_missing_legs 的 INSTRUMENT_SPEC_UNAVAILABLE 调用点，不得覆盖
    REARM 开启的新周期 ATTACHING。

    新契约：ATTACHING 仅在调用方周期令牌等于锁内当前周期令牌时允许升级；
    旧令牌写回跳过并写 skipped 事件。（REARM 后新周期自身的正常挂腿失败属于
    合法同周期升级，见 test_attach_missing_legs_spec_unavailable_marks_manual_review。）
    """
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET status = 'RETRY_EXHAUSTED', last_error = NULL, last_detail = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()

    conn_a = db.connect()
    conn_b = db.connect()
    try:
        # 旧扫描在 REARM 之前捕获周期令牌（无 APPLIED REARM -> 0）
        with conn_a.cursor() as cur:
            old_token = protection._current_cycle_rearm_floor_id(cur, pid)
        conn_a.commit()
        assert old_token == 0

        # 连接 B 完成 Java REARM 落库（RETRY_EXHAUSTED -> ATTACHING），开启新周期
        _simulate_concurrent_rearm(
            conn_b,
            pid,
            status_before="RETRY_EXHAUSTED",
            idempotency_key=f"rearm-r32-attach-{pid}",
        )
        with conn_a.cursor() as cur:
            new_token = protection._current_cycle_rearm_floor_id(cur, pid)
        conn_a.commit()
        assert new_token > old_token
        assert _protection(fx.conn, pid)["status"] == "ATTACHING"
        assert _protection(fx.conn, pid)["last_error"] is None

        # 旧扫描（旧令牌）在 REARM 之后才进入 INSTRUMENT_SPEC_UNAVAILABLE 调用点
        counts = protection._empty_counts()
        protection._attach_missing_legs(
            conn_a,
            pid,
            desired_contracts=3,
            contract_value=D("0.001"),
            spec={"tick_sz": None, "contract_value": D("0.001")},
            now=_now_utc(),
            client=None,
            counts=counts,
            cycle_token=old_token,
        )
    finally:
        conn_a.close()
        conn_b.close()

    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHING"
    assert p["last_error"] is None
    assert counts["manual_review"] == 0
    assert counts["manual_review_skipped"] == 1
    skipped = _events(fx.conn, pid, "manual_review_skipped_state_changed")
    assert len(skipped) == 1
    detail = skipped[0]["detail"]
    assert detail["error"] == "INSTRUMENT_SPEC_UNAVAILABLE"
    assert detail["observedStatus"] == "ATTACHING"
    assert detail["freshStatus"] == "ATTACHING"


def test_cancel_oversized_unknown_skips_concurrent_rearm_during_http_window(
    fx, stack, monkeypatch
):
    """R31 F-84：_cancel_oversized_legs_in_review 在 _cancel_leg 撤单 HTTP 窗口
    期间遇并发 REARM（ATTACHING）时旧快照写回被跳过，不覆盖新周期。"""
    seed, pid, sl, tp, fills_before = _seed_oversized_review_case(
        fx, stack, "ALERT_ONLY"
    )
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE position_protections
            SET last_error = NULL, last_detail = NULL,
                naked_since = NULL, last_naked_alert_at = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (pid,),
        )
    fx.conn.commit()
    stack.fake.set_trigger_cancel_behavior("http500", tp["venue_order_id"])
    conn_a = db.connect()
    conn_b = db.connect()
    original_cancel = deepcoin.DeepcoinClient.cancel_trigger_order
    window = {"hit": False}

    def cancel_with_concurrent_rearm(self, inst_id, ord_id):
        if not window["hit"] and str(ord_id) == str(tp["venue_order_id"]):
            window["hit"] = True
            # 撤单请求已在途：连接 B 模拟 Java REARM 落库为 ATTACHING
            _simulate_concurrent_rearm(
                conn_b,
                pid,
                status_before="ALERT_ONLY",
                idempotency_key=f"rearm-r31-oversized-{pid}",
            )
        return original_cancel(self, inst_id, ord_id)

    monkeypatch.setattr(
        deepcoin.DeepcoinClient,
        "cancel_trigger_order",
        cancel_with_concurrent_rearm,
    )
    http = httpx.Client(timeout=2.0)
    try:
        client = deepcoin.DeepcoinClient(
            http,
            base_url=stack.fake.base_url,
            creds=deepcoin.DeepcoinCredentials(
                "test-key", "test-secret", "test-pass"
            ),
        )
        legs = protection._load_legs(conn_a, pid)
        conn_a.commit()
        counts = protection._empty_counts()
        protection._cancel_oversized_legs_in_review(
            conn_a,
            pid,
            legs,
            desired_contracts=8,
            now=_now_utc(),
            client=client,
            counts=counts,
        )
    finally:
        http.close()
        conn_a.close()
        conn_b.close()

    assert window["hit"] is True
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHING"
    assert p["last_error"] is None
    assert counts["manual_review"] == 0
    assert counts["manual_review_skipped"] == 1
    tp_now = [l for l in _legs(fx.conn, pid) if int(l["id"]) == int(tp["id"])][0]
    assert tp_now["status"] == "CANCEL_UNKNOWN"
    skipped = _events(fx.conn, pid, "manual_review_skipped_state_changed")
    assert len(skipped) == 1
    detail = skipped[0]["detail"]
    assert detail["error"] == "OVERSIZED_CANCEL_UNKNOWN"
    assert detail["observedStatus"] == "ALERT_ONLY"
    assert detail["freshStatus"] == "ATTACHING"


# ---------------------------------------------------------------------------
# R30 F-81 / F-85：兜底请求传输异常与 429 Retry-After 处理
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc_factory, expected_category, expected_class",
    [
        (
            lambda: TimeoutError(
                f"read timed out token={base.ADMISSION_TOKEN}"
            ),
            "TRANSPORT_TIMEOUTERROR",
            "TimeoutError",
        ),
        (
            lambda: ConnectionResetError(
                f"connection reset https://user:{base.ADMISSION_TOKEN}@host"
            ),
            "TRANSPORT_CONNECTIONRESETERROR",
            "ConnectionResetError",
        ),
        (
            lambda: http.client.RemoteDisconnected("remote closed"),
            "TRANSPORT_REMOTEPROTOCOLERROR",
            "RemoteDisconnected",
        ),
        (
            lambda: http.client.IncompleteRead(b"partial"),
            "TRANSPORT_REMOTEPROTOCOLERROR",
            "IncompleteRead",
        ),
        (
            lambda: http.client.BadStatusLine("bad status"),
            "TRANSPORT_REMOTEPROTOCOLERROR",
            "BadStatusLine",
        ),
    ],
    ids=[
        "timeout",
        "reset",
        "remote_disconnected",
        "incomplete_read",
        "bad_status",
    ],
)
def test_protection_fallback_transport_timeout_or_disconnect_keeps_pending(
    fx, stack, monkeypatch, exc_factory, expected_category, expected_class
):
    """F-85：read timeout/连接中断与 5xx 同语义：动作保持 PENDING，不重复下单。

    同时校验 R30/F-85 诊断格式：分类码 + 异常类名 + 脱敏摘要，不含令牌/URL 凭据。
    """
    import tradepulse_runtime.execution_engine.admission_api as admission_mod

    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44",
        protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1),
    )

    def raise_transport(*args, **kwargs):
        raise exc_factory()

    monkeypatch.setattr(
        admission_mod, "_post_protection_action", raise_transport
    )
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fallback_unavailable"] == 1
    assert counts["fallback_failed"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "FALLBACK_CLOSE"
    action = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert action["status"] == "PENDING"
    assert action["applied_at"] is None
    assert int(action["result"]["attempts"]) == 1
    last_error = str(action["result"]["lastError"])
    assert last_error.startswith(f"{expected_category}: {expected_class}")
    assert expected_class in last_error
    assert base.ADMISSION_TOKEN not in last_error
    retry_events = _events(fx.conn, pid, "fallback_retry_scheduled")
    assert len(retry_events) == 1
    retry_detail = retry_events[0]["detail"] or {}
    assert expected_class in str(retry_detail.get("reason") or "")
    assert "TRANSPORT" in str(retry_detail.get("reason") or "")
    assert base.ADMISSION_TOKEN not in json.dumps(retry_detail)
    assert _events(fx.conn, pid, "fallback_dispatch_failed") == []
    assert _events(fx.conn, pid, "fallback_dispatch_outcome") == []
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 1  # 仅入场单
    fx.conn.commit()

    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    assert counts2["fallback_unavailable"] == 1
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 1
    fx.conn.commit()
    assert len(stack.admission.protection_actions_seen) == 0


def test_protection_fallback_config_error_is_permanent_failure(fx, stack, monkeypatch):
    """F-81：配置类 URLError（URL/scheme 非法）-> 永久失败 FAILED + MANUAL_REVIEW
    + fallback_dispatch_failed/naked_alert；诊断不含内部令牌。"""
    import tradepulse_runtime.execution_engine.admission_api as admission_mod

    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44",
        protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1),
    )
    secret = base.ADMISSION_TOKEN

    def raise_config(*args, **kwargs):
        raise urllib.error.URLError(
            ValueError(f"unknown url type: ftp://{secret}@example")
        )

    monkeypatch.setattr(
        admission_mod, "_post_protection_action", raise_config
    )
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["fallback_dispatch_failed"] == 1
    assert counts["naked_alerts"] == 1
    assert counts["fallback_failed"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "FALLBACK_REJECTED"
    assert secret not in str(p["last_detail"] or "")
    action = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert action["status"] == "FAILED"
    assert action["error_code"] == "CONFIG_ERROR"
    assert action["applied_at"] is None
    events = _events(fx.conn, pid, "fallback_dispatch_failed")
    assert len(events) == 1
    assert "CONFIG" in events[0]["detail"]["reason"]
    assert secret not in json.dumps(events[0]["detail"])
    assert secret not in str(events[0]["reason"] or "")
    alerts = [
        e
        for e in _events(fx.conn, pid, "naked_alert")
        if (e["detail"] or {}).get("reason") == "FALLBACK_DISPATCH_FAILED"
    ]
    assert len(alerts) == 1
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS n FROM orders WHERE trade_task_id = %s",
            (fx.trade_task_id,),
        )
        assert int(cur.fetchone()["n"]) == 1
    fx.conn.commit()


def test_protection_fallback_429_uses_retry_after_and_waits(fx, stack, monkeypatch):
    """F-81：429 带 Retry-After -> unavailable + retry_after_sec，按该延迟退避。"""
    import tradepulse_runtime.execution_engine.admission_api as admission_mod

    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    stack.fake.set_trigger_behavior(
        "reject:44",
        protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1),
    )
    calls: list[dict] = []

    def response_429(*args, **kwargs):
        calls.append({"args": args, "kwargs": kwargs})
        return httpx.Response(
            429,
            headers={"Retry-After": "2"},
            json={
                "code": "RATE_LIMITED",
                "applied": False,
                "retryable": False,
            },
        )

    monkeypatch.setattr(
        admission_mod, "_post_protection_action", response_429
    )
    t0 = _now_utc()
    counts1 = _scan(fx, now=t0)
    assert counts1["errors"] == 0
    assert counts1["fallback_unavailable"] == 1
    assert len(calls) == 1
    p1 = _protection(fx.conn, pid)
    assert p1["status"] == "FALLBACK_CLOSE"
    action1 = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert action1["status"] == "PENDING"
    assert int(action1["result"]["attempts"]) == 1
    assert action1["result"]["lastCode"] == "RATE_LIMITED"
    assert float(action1["result"]["retryAfterSec"]) == 2.0
    next_at = datetime.fromisoformat(action1["result"]["nextRetryAt"])
    assert abs((next_at - (t0 + timedelta(seconds=2))).total_seconds()) < 1.0

    # 未到 nextRetryAt 不派发
    counts2 = _scan(fx, now=t0 + timedelta(seconds=1))
    assert counts2["errors"] == 0
    assert len(calls) == 1
    # 到点后再次尝试，仍按 Retry-After 退避
    counts3 = _scan(fx, now=t0 + timedelta(seconds=3))
    assert counts3["errors"] == 0
    assert len(calls) == 2
    action3 = _query_one(
        fx.conn,
        """
        SELECT * FROM protection_actions
        WHERE protection_id = %s AND action = 'FALLBACK_CLOSE'
        ORDER BY id DESC LIMIT 1
        """,
        (pid,),
    )
    assert action3["status"] == "PENDING"
    assert int(action3["result"]["attempts"]) == 2
    assert _protection(fx.conn, pid)["status"] == "FALLBACK_CLOSE"


# ---------------------------------------------------------------------------
# R30-7：UNKNOWN 六场景经真实 PG + 替身走完整路径
# ---------------------------------------------------------------------------


def test_protection_unknown_pagination_incomplete_keeps_unknown_no_resend(
    fx, stack, monkeypatch
):
    """R30-7/F-92：分页未尽 -> 保持 UNKNOWN、不下新单、不 CLOSED、不可 REARM。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    sl_cl = protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    stack.fake.set_trigger_behavior("timeout", sl_cl)
    stack.fake.timeout_hold_sec = 0.25
    monkeypatch.setattr(protection, "HTTP_TIMEOUT_SEC", 0.05)
    _scan(fx)
    legs = _legs(fx.conn, pid)
    assert len(legs) == 1 and legs[0]["status"] == "UNKNOWN"
    assert stack.fake.trigger_pending(DEEPCOIN_INST)
    posts_before = _post_count(stack.fake, "/deepcoin/trade/trigger-order")
    assert posts_before == 1
    # 分页未尽：limit=1 且最多 1 页；页满仍有下一页 -> PAGINATION_INCOMPLETE
    monkeypatch.setattr(deepcoin, "PAGE_LIMIT", 1)
    monkeypatch.setattr(deepcoin, "MAX_PENDING_PAGES", 1)
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHING"
    assert p["closed_at"] is None
    legs2 = _legs(fx.conn, pid)
    assert len(legs2) == 1
    assert legs2[0]["status"] == "UNKNOWN"
    assert legs2[0]["venue_order_id"] is None
    assert (
        _post_count(stack.fake, "/deepcoin/trade/trigger-order") == posts_before
    )
    assert not any(e["event_type"] == "closed" for e in _events(fx.conn, pid))
    # 状态不可 REARM 且存在 UNKNOWN 腿（Java canRearm 需 REARMABLE + 无未知腿）
    assert p["status"] not in ("MANUAL_REVIEW", "ALERT_ONLY", "RETRY_EXHAUSTED")
    assert legs2[0]["status"] in ("SUBMITTING", "UNKNOWN", "CANCEL_UNKNOWN")


def test_protection_unknown_read_failure_keeps_unknown_no_resend(
    fx, stack, monkeypatch
):
    """R30-7/F-92：挂单/历史查询失败 -> 保持 UNKNOWN、不下新单、不 CLOSED。"""
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    sl_cl = protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    stack.fake.set_trigger_behavior("disconnect", sl_cl)
    _scan(fx)
    legs = _legs(fx.conn, pid)
    assert len(legs) == 1 and legs[0]["status"] == "UNKNOWN"
    posts_before = _post_count(stack.fake, "/deepcoin/trade/trigger-order")
    assert posts_before == 1
    monkeypatch.setattr(
        deepcoin.DeepcoinClient,
        "list_trigger_pending",
        lambda self, inst_id: deepcoin.ReadFailed("HTTP_500"),
    )
    monkeypatch.setattr(
        deepcoin.DeepcoinClient,
        "list_trigger_history",
        lambda self, inst_id: deepcoin.ReadFailed("HTTP_500"),
    )
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "ATTACHING"
    assert p["closed_at"] is None
    legs2 = _legs(fx.conn, pid)
    assert len(legs2) == 1
    assert legs2[0]["status"] == "UNKNOWN"
    assert legs2[0]["venue_order_id"] is None
    assert (
        _post_count(stack.fake, "/deepcoin/trade/trigger-order") == posts_before
    )
    assert not any(e["event_type"] == "closed" for e in _events(fx.conn, pid))
    assert p["status"] not in ("MANUAL_REVIEW", "ALERT_ONLY", "RETRY_EXHAUSTED")


def test_protection_unknown_creation_rejected_marks_rejected_and_rearmable(
    fx, stack, monkeypatch
):
    """R30-7/F-92：创建时确定业务拒绝 -> 腿 REJECTED（不进入 UNKNOWN），
    不重发、不自动兜底时可 REARM。"""
    monkeypatch.setenv("TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED", "false")
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    sl_cl = protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    stack.fake.set_trigger_behavior("reject:51000", sl_cl)
    counts = _scan(fx)
    assert counts["errors"] == 0
    assert counts["legs_rejected"] == 1
    assert counts["legs_unknown"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED"
    assert p["closed_at"] is None
    legs = _legs(fx.conn, pid)
    assert len(legs) == 1
    assert legs[0]["status"] == "REJECTED"
    assert legs[0]["error_code"] == "51000"
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1
    assert _events(fx.conn, pid, "fallback_filled") == []
    assert not any(e["event_type"] == "closed" for e in _events(fx.conn, pid))
    counts2 = _scan(fx)
    assert counts2["errors"] == 0
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1
    p2 = _protection(fx.conn, pid)
    assert p2["status"] in ("MANUAL_REVIEW", "ALERT_ONLY", "RETRY_EXHAUSTED")
    assert all(
        str(l["status"]).upper() not in ("SUBMITTING", "UNKNOWN", "CANCEL_UNKNOWN")
        for l in _legs(fx.conn, pid)
    )
