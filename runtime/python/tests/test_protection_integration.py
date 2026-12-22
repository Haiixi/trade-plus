"""持仓保护执行器集成测试（真实隔离 PostgreSQL + 本地回环替身）。

覆盖 R28-3/R28-4：正常全链路、部分成交 resize、重复轮询/重启幂等、
两腿都成交与超卖、单腿失败重试/耗尽、停用/平仓/撤单优先、与真实对账共存、
重试耗尽自动兜底（FULL_CLOSE / ALERT_ONLY / 内部接口不可用）、UNKNOWN
查证与回显关闭、REARM 新代次。

所有 HTTP 只走 127.0.0.1 回环假服务；凭据为仓库测试假值。
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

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
                        # 保护表引用 orders/trade_tasks，先于 base cleanup 清理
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


def _make_fallback_handler(protection_public_id: str, stack, calls: list):
    def handler(payload: dict) -> dict:
        calls.append(dict(payload))
        if str(payload.get("action")) != "FALLBACK_CLOSE":
            return {
                "applied": False,
                "code": "UNSUPPORTED_ACTION",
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
            if row is None:
                conn.rollback()
                return {
                    "applied": False,
                    "code": "NOT_FOUND",
                    "statusBefore": None,
                    "statusAfter": None,
                    "orderPublicId": None,
                }
            p = dict(row)
            if p.get("fallback_order_id") is not None:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT public_id FROM orders WHERE id = %s",
                        (p["fallback_order_id"],),
                    )
                    orow = cur.fetchone()
                conn.commit()
                return {
                    "applied": True,
                    "code": None,
                    "statusBefore": p["status"],
                    "statusAfter": "FALLBACK_CLOSE",
                    "orderPublicId": str(orow["public_id"]) if orow else None,
                }
            with conn.cursor() as cur:
                qty = _sum_task_position(
                    cur, p["trade_task_id"], p["instrument_id"]
                )
            if qty <= 0:
                conn.rollback()
                return {
                    "applied": False,
                    "code": "NO_POSITION",
                    "statusBefore": p["status"],
                    "statusAfter": "MANUAL_REVIEW",
                    "orderPublicId": None,
                }
            order_id, _intent_id, _cl_id, order_public_id = (
                _insert_close_order_and_intent(conn, stack, p)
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
                    (order_id, p["id"]),
                )
            conn.commit()
            return {
                "applied": True,
                "code": None,
                "statusBefore": p["status"],
                "statusAfter": "FALLBACK_CLOSE",
                "orderPublicId": order_public_id,
            }
        finally:
            conn.close()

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
    assert leg_map[int(sl["id"])]["status"] == "TRIGGERED"
    assert leg_map[int(tp["id"])]["status"] == "TRIGGERED"
    assert D(str(leg_map[int(sl["id"])]["filled_contracts"])) == D("1")
    assert D(str(leg_map[int(tp["id"])]["filled_contracts"])) == D("1")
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
    assert "tradeId" in events[0]["detail"]
    # 已入账的只有一笔；持仓归零
    assert base._positions(fx.conn, fx.account_id) == []
    assert stack.fake.fills[-1]["ordId"] in {
        l["venue_order_id"] for l in _legs(fx.conn, pid)
    }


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


def test_protection_cancel_requested_cancels_legs_without_reattach(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    _scan(fx)
    assert _protection(fx.conn, pid)["status"] == "ATTACHED"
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
    # 持仓仍 > 0，不自动 CLOSED；但腿已全部撤销且不再重挂
    assert p["status"] == "ATTACHED"
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2
    assert all(l["status"] == "CANCELLED" for l in legs)
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2
    _scan(fx)
    assert len(_legs(fx.conn, pid)) == 2
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2


# ---------------------------------------------------------------------------
# ⑦ 与 reconcile_real_intents 共存 / 同轮反复
# ---------------------------------------------------------------------------


def test_protection_coexists_with_reconcile_real_intents_repeatedly(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    for _ in range(3):
        real_execution.reconcile_real_intents(fx.conn)
        _scan(fx)
    legs = _legs(fx.conn, pid)
    assert len(legs) == 2
    assert all(l["status"] == "OPEN" for l in legs)
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 2
    assert len(stack.fake.trigger_pending(DEEPCOIN_INST)) == 2

    stack.fake.tick("110000", DEEPCOIN_INST)
    for _ in range(3):
        real_execution.reconcile_real_intents(fx.conn)
        _scan(fx)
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
    assert action["idempotency_key"] == "auto-fallback"
    assert action["status"] == "APPLIED"
    assert action["result"]["orderPublicId"]
    assert len(calls) == 1
    assert len(stack.admission.protection_actions_seen) == 1
    assert stack.admission.protection_actions_seen[0]["payload"]["action"] == "FALLBACK_CLOSE"
    assert stack.admission.protection_actions_seen[0]["payload"]["idempotencyKey"] == "auto-fallback"
    events = [e["event_type"] for e in _events(fx.conn, pid)]
    assert "fallback_requested" in events
    assert "fallback_submitted" in events
    assert "retry_exhausted" in events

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
    assert "fallback_filled" in final_events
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
    assert legs2[0]["status"] == "UNKNOWN"
    assert legs2[0]["venue_order_id"] is None
    unresolved = [
        e
        for e in _events(fx.conn, pid, "leg_reconciled")
        if (e["detail"] or {}).get("unresolved") is True
    ]
    assert len(unresolved) >= 1
    # 零次重复创建
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1
    _scan(fx)
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1


def test_protection_unknown_proven_not_created_converges_without_resend(fx, stack):
    seed = _entry_and_position(fx, stack)
    pid = seed["protection_id"]
    sl_cl = protection.format_trigger_client_order_id(pid, "STOP_LOSS", 1)
    stack.fake.set_trigger_behavior("disconnect", sl_cl)
    _scan(fx)
    legs = _legs(fx.conn, pid)
    assert len(legs) == 1 and legs[0]["status"] == "UNKNOWN"
    assert stack.fake.trigger_pending(DEEPCOIN_INST) == []
    assert _post_count(stack.fake, "/deepcoin/trade/trigger-order") == 1
    counts = _scan(fx)
    assert counts["errors"] == 0
    p = _protection(fx.conn, pid)
    assert p["status"] == "MANUAL_REVIEW"
    assert p["last_error"] == "UNKNOWN_RESOLVED_NOT_CREATED"
    legs2 = _legs(fx.conn, pid)
    assert len(legs2) == 1
    assert legs2[0]["status"] == "REJECTED"
    assert legs2[0]["error_code"] == "UNKNOWN_RESOLVED_NOT_CREATED"
    reconciled = [
        e
        for e in _events(fx.conn, pid, "leg_reconciled")
        if (e["detail"] or {}).get("outcome") == "not_created"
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
    stack.admission.protection_actions_enabled = False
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
              AND idempotency_key = 'auto-fallback'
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

    # 内部接口恢复 -> 下一轮按退避重试（背退避 0）调用一次并建单
    calls: list[dict] = []
    stack.admission.protection_actions_enabled = True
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
          AND idempotency_key = 'auto-fallback'
        """,
        (pid,),
    )
    assert action2["status"] == "APPLIED"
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
