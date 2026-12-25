"""R33 AC-7 脱敏证据导出器测试（纯单元 + 真实隔离 PostgreSQL 集成）。

- 纯单元：快照校验/脱敏、Decimal 格式化、脚本无网络模块导入、CLI 安全失败。
- 集成（`@pytest.mark.integration`，需 PG_DSN 指向 V1..V72 隔离库）：
  复用 `test_protection_integration.py` 的真实 PG + 本地回环假 Deepcoin/准入替身夹具，
  通过生产 `real_execution`/`protection` 模块跑完整长仓链（入场成交 -> 同事务保护登记夹具
  -> 两腿 ATTACHED -> 触发止盈腿成交/撤止损腿/入账/持仓归零/保护 CLOSED -> 停用写 DISABLED 日志），
  再用 `scripts/e2e/ac7_evidence_export.py` 导出并通过 `ac7_acceptance_check.py --verify`。
  离线演练产物（环境别名 `OFFLINE_REHEARSAL_FAKE_VENUE`）不是真实 AC-7 证据。

所有 HTTP 仅到 127.0.0.1 回环假服务；凭据为仓库测试假值；不访问真实网络。
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from support import REPO_ROOT, SCRIPTS_E2E

import ac7_acceptance_check as ac7  # type: ignore[import-not-found]
import ac7_evidence_export as exporter  # type: ignore[import-not-found]
import test_protection_integration as prot
import test_real_execution_integration as base
from test_protection_integration import fx, stack  # noqa: F401  (pytest fixtures)

D = Decimal
ENVIRONMENT = "OFFLINE_REHEARSAL_FAKE_VENUE"
SNAPSHOT_NOTE = (
    "OFFLINE REHEARSAL ONLY: real isolated PostgreSQL + loopback fake Deepcoin; "
    "NOT real AC-7 evidence; no real credentials or network."
)

SENTINEL_ENV = {
    "TRADEPULSE_INTERNAL_TOKEN": "AC7_SENTINEL_INTERNAL_TOKEN_DO_NOT_ECHO",
    "TRADEPULSE_SECRETS_AES_KEY": "AC7_SENTINEL_AES_KEY_DO_NOT_ECHO",
    "TRADEPULSE_DEEPCOIN_API_KEY": "AC7_SENTINEL_API_KEY_DO_NOT_ECHO",
    "TRADEPULSE_DEEPCOIN_API_SECRET": "AC7_SENTINEL_API_SECRET_DO_NOT_ECHO",
    "TRADEPULSE_DEEPCOIN_PASSPHRASE": "AC7_SENTINEL_PASSPHRASE_DO_NOT_ECHO",
}
SENTINEL_VALUES = list(SENTINEL_ENV.values()) + [
    "r20-test-key",
    "r20-test-secret-key",
    "r20-test-passphrase",
    "AC7SNAPSHOT_APIKEY_SENTINEL",
    "Bearer AC7SNAPSHOTBEARER_SENTINEL",
    "DC-ACCESS-AC7SNAPSHOT_SENTINEL",
]

ALLOWED_TOP_KEYS = {
    "schemaVersion",
    "kind",
    "generatedAt",
    "environment",
    "note",
    "account",
    "task",
    "orders",
    "fills",
    "protections",
    "accounting",
    "disableCheck",
}
ALLOWED_ACCOUNT_KEYS = {
    "accountPublicId",
    "mode",
    "assetClass",
    "currency",
    "venueBalanceBefore",
    "venueBalanceAfter",
    "positionQuantityBefore",
    "positionQuantityAfter",
}
ALLOWED_TASK_KEYS = {
    "publicId",
    "instrumentId",
    "instId",
    "direction",
    "executionChannel",
    "executionConnectionPublicId",
}
ALLOWED_ORDER_KEYS = {
    "orderPublicId",
    "clientOrderId",
    "venueOrderId",
    "orderSource",
    "orderType",
    "positionEffect",
    "direction",
    "side",
    "status",
    "contracts",
    "contractValue",
    "quantity",
    "filledContracts",
    "price",
    "avgFillPx",
    "feeTotal",
    "feeCcy",
    "createdAt",
}
ALLOWED_FILL_KEYS = {
    "venue",
    "venueTradeId",
    "orderPublicId",
    "clientOrderId",
    "venueOrderId",
    "direction",
    "positionEffect",
    "side",
    "posSide",
    "contracts",
    "baseQuantity",
    "price",
    "fee",
    "feeCcy",
    "realizedPnl",
    "tradeTime",
}
ALLOWED_PROTECTION_KEYS = {
    "publicId",
    "status",
    "fallbackMode",
    "direction",
    "entryOrderPublicId",
    "entryPrice",
    "stopPrice",
    "takeProfitPrice",
    "positionQuantity",
    "contracts",
    "contractValue",
    "closePath",
    "fallbackOrderPublicId",
    "createdAt",
    "closedAt",
    "legs",
    "events",
}
ALLOWED_LEG_KEYS = {
    "legType",
    "attemptNo",
    "clientOrderId",
    "venueOrderId",
    "orderPublicId",
    "status",
    "triggerPrice",
    "contracts",
    "baseQuantity",
    "filledContracts",
    "avgFillPx",
    "feeTotal",
    "feeCcy",
    "realizedPnl",
    "errorCode",
    "lastError",
    "submittedAt",
    "openedAt",
    "triggeredAt",
    "filledAt",
    "cancelledAt",
}
ALLOWED_ACCOUNTING_KEYS = {
    "cashBefore",
    "cashAfter",
    "feesTotal",
    "realizedPnlTotal",
    "marginNetChange",
}
ALLOWED_DISABLE_KEYS = {"disabledAt", "newSubmissionsAfterDisable", "note"}


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------


def _fmt(value: Decimal) -> str:
    return exporter._dec_str(value)


def _dsn_password() -> str:
    dsn = os.environ.get("PG_DSN", "")
    if "://" not in dsn or "@" not in dsn:
        return ""
    auth = dsn.split("://", 1)[1].split("@", 1)[0]
    return auth.split(":", 1)[1] if ":" in auth else ""


def _minimal_env(*, with_dsn: bool) -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", ""),
        "HOME": os.environ.get("HOME", ""),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "PYTHONIOENCODING": "utf-8",
        **SENTINEL_ENV,
    }
    if with_dsn:
        dsn = os.environ.get("PG_DSN")
        if dsn:
            env["PG_DSN"] = dsn
    return env


def _assert_no_secrets(text: str) -> None:
    for value in SENTINEL_VALUES:
        assert value not in text, f"sensitive sentinel leaked: {value[:12]}..."
    password = _dsn_password()
    if password:
        assert password not in text, "throwaway PG password leaked"
    assert "postgresql://" not in text, "DSN leaked"
    for token in (
        "Authorization:",
        "DC-ACCESS-",
        "-----BEGIN PRIVATE KEY-----",
        "TRADEPULSE_DEEPCOIN_API_SECRET",
    ):
        assert token not in text, f"sensitive token leaked: {token}"


def _write_json(path: Path, data: Any) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _invoke_exporter(
    snapshot_path: Path,
    out_path: Path,
    *,
    task_public_id: str,
    environment: str = ENVIRONMENT,
    with_dsn: bool = True,
    extra_args: list[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    cmd = [
        sys.executable,
        str(SCRIPTS_E2E / "ac7_evidence_export.py"),
        "--task-public-id",
        task_public_id,
        "--environment",
        environment,
        "--snapshot",
        str(snapshot_path),
        "--out",
        str(out_path),
    ]
    if extra_args:
        cmd.extend(extra_args)
    return subprocess.run(
        cmd,
        cwd=str(REPO_ROOT),
        env=_minimal_env(with_dsn=with_dsn),
        capture_output=True,
        text=True,
    )


def _invoke_verify(evidence_path: Path) -> subprocess.CompletedProcess[str]:
    cmd = [
        sys.executable,
        str(SCRIPTS_E2E / "ac7_acceptance_check.py"),
        "--verify",
        str(evidence_path),
    ]
    return subprocess.run(
        cmd,
        cwd=str(REPO_ROOT),
        env=_minimal_env(with_dsn=False),
        capture_output=True,
        text=True,
    )


def _fetch_one(conn, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
    return dict(row) if row is not None else None


def _fetch_all(conn, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = [dict(row) for row in cur.fetchall()]
    return rows


def _fake_usdt_balance(fake) -> Decimal:
    with fake._lock:
        rows = [dict(row) for row in fake.balances]
    for row in rows:
        if str(row.get("ccy") or "").upper() == "USDT":
            return D(str(row.get("equity") or row.get("bal") or "0"))
    raise AssertionError("fake Deepcoin has no USDT balance row")


def _set_fake_usdt_balance(fake, value: Decimal) -> None:
    text = _fmt(value)
    with fake._lock:
        found = False
        for row in fake.balances:
            if str(row.get("ccy") or "").upper() == "USDT":
                row["bal"] = text
                row["availBal"] = text
                row["equity"] = text
                found = True
        assert found, "fake Deepcoin has no USDT balance row"


def _apply_fake_fills_to_balance(fake, starting_balance: Decimal) -> Decimal:
    """按假交易所自身成交（方向/价格/数量/手续费）更新替身 USDT 余额（只用于离线演练快照）。"""
    with fake._lock:
        fills = [dict(item) for item in fake.fills]
        instruments = {str(row["instId"]): dict(row) for row in fake.instruments}
    positions: dict[tuple[str, str], tuple[Decimal, Decimal]] = {}
    realized = D("0")
    fees = D("0")
    for fill in fills:
        inst_id = str(fill["instId"])
        ct_val = D(str(instruments[inst_id]["ctVal"]))
        qty = D(str(fill["fillSz"])) * ct_val
        px = D(str(fill["fillPx"]))
        fees += D(str(fill["fee"]))
        side = str(fill["side"]).lower()
        pos_side = str(fill["posSide"]).lower()
        key = (inst_id, pos_side)
        cur_qty, avg = positions.get(key, (D("0"), D("0")))
        if pos_side == "long":
            if side == "buy":
                new_qty = cur_qty + qty
                avg = (cur_qty * avg + qty * px) / new_qty if new_qty > 0 else D("0")
                cur_qty = new_qty
            else:
                close_qty = min(qty, cur_qty)
                realized += (px - avg) * close_qty
                cur_qty -= qty
                if cur_qty <= 0:
                    cur_qty = D("0")
                    avg = D("0")
        else:
            if side == "sell":
                new_qty = cur_qty + qty
                avg = (cur_qty * avg + qty * px) / new_qty if new_qty > 0 else D("0")
                cur_qty = new_qty
            else:
                close_qty = min(qty, cur_qty)
                realized += (avg - px) * close_qty
                cur_qty -= qty
                if cur_qty <= 0:
                    cur_qty = D("0")
                    avg = D("0")
        positions[key] = (cur_qty, avg)
    after = starting_balance + realized - fees
    _set_fake_usdt_balance(fake, after)
    return after


def _snapshot_base(facts: dict[str, Any], *, include_disabled_at: bool = False) -> dict[str, Any]:
    data = {
        "environment": facts["environment"],
        "accountPublicId": facts["account_public_id"],
        "venueBalanceBefore": _fmt(facts["venue_before"]),
        "venueBalanceAfter": _fmt(facts["venue_after"]),
        "cashBefore": _fmt(facts["cash_before"]),
        "positionQuantityBefore": _fmt(facts["open_base"]),
        "positionQuantityAfter": _fmt(facts["close_position_after"]),
        "note": facts["note"],
    }
    if include_disabled_at:
        data["disabledAt"] = exporter._format_utc(facts["disabled_at"])
    return data


def _assert_evidence_structure(data: dict[str, Any]) -> None:
    assert set(data.keys()) == ALLOWED_TOP_KEYS
    assert set(data["account"].keys()) == ALLOWED_ACCOUNT_KEYS
    assert set(data["task"].keys()) == ALLOWED_TASK_KEYS
    for order in data["orders"]:
        assert set(order.keys()) == ALLOWED_ORDER_KEYS
    for fill in data["fills"]:
        assert set(fill.keys()) == ALLOWED_FILL_KEYS
    for protection in data["protections"]:
        assert set(protection.keys()) == ALLOWED_PROTECTION_KEYS
        for leg in protection["legs"]:
            assert set(leg.keys()) == ALLOWED_LEG_KEYS
        for event in protection["events"]:
            assert set(event.keys()) == {"eventType", "actor"}
    assert set(data["accounting"].keys()) == ALLOWED_ACCOUNTING_KEYS
    assert set(data["disableCheck"].keys()) == ALLOWED_DISABLE_KEYS
    assert ac7._scan_forbidden(data) == []


def _seed_entry_order_intent_and_protection(fx, stack) -> dict[str, Any]:
    """与生产 Java 同事务落库的入场订单+意图+保护登记夹具（真实 Java 语义）。

    - 真实 Java 计划单：orders.client_order_id 为内部幂等号 ``plan-<planPublicId>``
      （PositionPlanService.planOrderParams），外部交易所 clOrdId（``TP...``）写在
      order_submit_intents.client_order_id（PaperService.createRealSubmitIntent），两者不同；
    - 真实 Java 计划量不回写：计划基础量 quantity=0.0034，意图 contracts=3/contract_value=0.001
      （实际成交 3 张 = 0.003），PositionProtectionRegistrar 写 planned_quantity=entryOrder.quantity
      （0.0034），执行器 _persist_contract_progress 按实际持仓更新保护 contracts/contract_value；
    - position_protections(PENDING) + protection_events(registered) 与入场订单/意图在同一
      PostgreSQL 事务内写入（镜像 PositionProtectionRegistrar.registerRealEntry 的字段/事件）；
    - 后续提交、准入、成交、账务、保护腿与平仓全部由生产 Python 模块执行，不直接写伪造成交/状态。
    """
    plan_public_id = str(uuid.uuid4())
    order_cl_id = "plan-" + plan_public_id
    cl_id = base._client_order_id()  # 外部 clOrdId（TP...），与 orders.client_order_id 不同
    assert cl_id != order_cl_id
    order_public_id = str(uuid.uuid4())
    protection_public_id = str(uuid.uuid4())
    with fx.conn.cursor() as cur:
        cur.execute(
            "SELECT allocation_id FROM trade_tasks WHERE id = %s",
            (fx.trade_task_id,),
        )
        allocation_id = cur.fetchone()["allocation_id"]
        cur.execute(
            """
            INSERT INTO orders (
                public_id, account_id, instrument_id, side, quantity, price,
                status, mode, strategy_id, allocation_id, client_order_id,
                connection_id, venue, direction, position_effect, leverage,
                order_type, order_source, trade_task_id, auto_executed,
                created_at, updated_at
            ) VALUES (
                %s::uuid, %s, %s, 'BUY', %s, %s,
                'NEW', 'LIVE', NULL, %s, %s,
                %s, 'DEEPCOIN', 'LONG', 'OPEN', 5,
                'MARKET', 'PLAN', %s, FALSE,
                NOW() - INTERVAL '5 seconds', NOW() - INTERVAL '5 seconds'
            )
            RETURNING id
            """,
            (
                order_public_id,
                fx.account_id,
                prot.MARKET_INSTRUMENT,
                D("0.0034"),
                D("100000"),
                allocation_id,
                order_cl_id,
                fx.connection_id,
                fx.trade_task_id,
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
                %s, 'LONG', 'OPEN', 'MARKET',
                5, %s, %s, %s,
                NULL, %s::jsonb, 'PENDING'
            )
            RETURNING id
            """,
            (
                order_id,
                cl_id,
                fx.account_id,
                fx.trade_task_id,
                allocation_id,
                fx.connection_id,
                prot.DEEPCOIN_INST,
                prot.MARKET_INSTRUMENT,
                D("3"),
                D("0.001"),
                D("0.0034"),
                json.dumps(base.SPEC),
            ),
        )
        intent_id = int(cur.fetchone()["id"])
        issued_at = datetime.now(timezone.utc)
        expires_at = issued_at + timedelta(seconds=30)
        token = uuid.uuid4().hex.upper()
        est_margin = D("3") * D("0.001") * D("100000") / D("5")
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
                'LONG', %s, %s, %s,
                %s, %s, %s, 5, 'PENDING',
                'FULL_CLOSE', 0, 3, NOW(), NOW()
            )
            RETURNING id
            """,
            (
                protection_public_id,
                fx.account_id,
                fx.trade_task_id,
                allocation_id,
                order_id,
                fx.connection_id,
                prot.MARKET_INSTRUMENT,
                prot.DEEPCOIN_INST,
                D("100000"),
                D("90000"),
                D("110000"),
                D("0.0034"),
                D("3"),
                D("0.001"),
            ),
        )
        protection_id = int(cur.fetchone()["id"])
        cur.execute(
            """
            INSERT INTO protection_events (protection_id, event_type, detail, actor)
            VALUES (%s, 'registered', %s::jsonb, 'SYSTEM')
            """,
            (protection_id, json.dumps({"direction": "LONG"})),
        )
    # 替身准入响应（与生产 Java 签发的 permit/gate 快照同形）。
    with stack.fake._lock:
        balances = [dict(row) for row in stack.fake.balances]
        positions = [dict(row) for row in stack.fake.positions]
        pending = [
            stack.fake._public_order(order)
            for order in stack.fake.orders.values()
            if order["state"] in ("live", "partially_filled")
        ]
    usdt = next((row for row in balances if str(row.get("ccy") or "").upper() == "USDT"), None)
    exchange_snapshot = {
        "equity": usdt.get("equity", "0") if usdt else "0",
        "available": usdt.get("availBal", "0") if usdt else "0",
        "positions": positions,
        "pendingOrders": pending,
    }
    gate = {"version": 2, "exchange": exchange_snapshot}
    stack.admission.set_response(
        order_id,
        {
            "allowed": True,
            "checks": [{"code": "REAL_SUBMIT_ARMED", "passed": True}],
            "snapshot": {
                "instId": prot.DEEPCOIN_INST,
                "ctVal": "0.001",
                "contracts": "3",
                "leverage": 5,
            },
            "authorization": {
                "token": token,
                "expiresAt": expires_at.isoformat().replace("+00:00", "Z"),
                "gate": gate,
            },
        },
    )
    fx.conn.commit()
    return {
        "entry_order_id": order_id,
        "entry_intent_id": intent_id,
        "entry_cl": cl_id,
        "entry_order_cl": order_cl_id,
        "protection_id": protection_id,
        "protection_public_id": protection_public_id,
    }


@pytest.fixture()
def ac7_chain(fx, stack):
    """完整长仓链（真实 PG + 回环替身 + 生产执行/保护模块），产出脱敏快照事实。"""
    # 让替身 USDT 余额与本地账户期初一致（1000），快照外部事实更有可比性。
    _set_fake_usdt_balance(stack.fake, D("1000"))
    cash_before = base._cash(fx.conn, fx.account_id)
    assert cash_before == D("1000")
    venue_before = _fake_usdt_balance(stack.fake)
    assert venue_before == D("1000")

    seed = _seed_entry_order_intent_and_protection(fx, stack)
    base._claim_and_process(fx.conn, seed["entry_order_id"])
    stack.fake.fill_order(seed["entry_cl"], 3, "100000", "0.09")
    base.real_execution.reconcile_real_intents(fx.conn)
    positions = base._positions(fx.conn, fx.account_id)
    assert positions and D(str(positions[0]["quantity"])) == D("0.003")
    pid = seed["protection_id"]

    attach_counts = prot._scan(fx)
    assert attach_counts["errors"] == 0
    assert attach_counts["attached"] == 1
    attached = prot._protection(fx.conn, pid)
    assert attached["status"] == "ATTACHED"
    open_legs = prot._legs(fx.conn, pid)
    assert len(open_legs) == 2
    assert all(str(leg["status"]) == "OPEN" for leg in open_legs)
    assert len(stack.fake.trigger_pending(prot.DEEPCOIN_INST)) == 2

    # 替身推进止盈触发成交（不直接改 DB），保护扫描识别触发、撤止损腿、入账并 CLOSED。
    triggered = stack.fake.tick("110000", prot.DEEPCOIN_INST)
    assert len(triggered) == 1
    close_counts = prot._scan(fx)
    assert close_counts["errors"] == 0
    assert close_counts["fills_booked"] == 1
    assert close_counts["closed"] == 1
    closed = prot._protection(fx.conn, pid)
    assert closed["status"] == "CLOSED" and closed["closed_at"] is not None
    final_legs = prot._legs(fx.conn, pid)
    by_type = {str(leg["leg_type"]): leg for leg in final_legs}
    assert str(by_type["STOP_LOSS"]["status"]) == "CANCELLED"
    assert str(by_type["TAKE_PROFIT"]["status"]) == "FILLED"
    assert stack.fake.trigger_pending(prot.DEEPCOIN_INST) == []
    assert base._positions(fx.conn, fx.account_id) == []
    cash_after = base._cash(fx.conn, fx.account_id)
    assert cash_after == D("1029.811")

    # 替身侧余额：按假交易所自身两笔成交（入场费 0.09 + 止盈平仓费 0.099 + 已实现 30）更新。
    venue_after = _apply_fake_fills_to_balance(stack.fake, venue_before)
    assert venue_after == D("1029.811")
    assert len(stack.fake.fills) == 2

    # 停用任务（不并平仓）并写 DISABLED 日志；停用由 Java 端点负责，这里按其持久化语义写库。
    with fx.conn.cursor() as cur:
        cur.execute(
            """
            UPDATE trade_tasks
            SET enabled = FALSE, updated_at = NOW()
            WHERE id = %s
            RETURNING user_id, public_id, allocation_id, execution_connection_id
            """,
            (fx.trade_task_id,),
        )
        task_row = cur.fetchone()
        task_user_id = int(task_row["user_id"])
        task_public_id = str(task_row["public_id"])
        allocation_id = task_row["allocation_id"]
        cur.execute(
            """
            INSERT INTO trade_task_logs (
                trade_task_id, user_id, event, level, message, created_at
            ) VALUES (%s, %s, 'DISABLED', 'INFO', %s, NOW())
            RETURNING created_at
            """,
            (fx.trade_task_id, task_user_id, "r33 offline rehearsal disable"),
        )
        disabled_at = cur.fetchone()["created_at"]
    fx.conn.commit()

    account_row = _fetch_one(
        fx.conn,
        "SELECT public_id, cash FROM accounts WHERE id = %s",
        (fx.account_id,),
    )
    connection_row = _fetch_one(
        fx.conn,
        "SELECT public_id FROM exchange_connections WHERE id = %s",
        (fx.connection_id,),
    )
    assert account_row is not None and connection_row is not None
    fx.conn.commit()
    fill_sums = _fetch_one(
        fx.conn,
        """
        SELECT COALESCE(SUM(f.quantity) FILTER (WHERE f.position_effect = 'OPEN'), 0) AS open_base,
               COALESCE(SUM(f.quantity) FILTER (WHERE f.position_effect = 'CLOSE'), 0) AS close_base
        FROM fills f
        JOIN orders o ON o.id = f.order_id
        WHERE o.trade_task_id = %s
        """,
        (fx.trade_task_id,),
    )
    fx.conn.commit()
    open_base = D(str(fill_sums["open_base"]))
    close_base = D(str(fill_sums["close_base"]))
    assert open_base == D("0.003")
    assert close_base == D("0.003")

    facts = {
        "fx": fx,
        "stack": stack,
        "seed": seed,
        "protection_id": pid,
        "task_id": int(fx.trade_task_id),
        "account_id": int(fx.account_id),
        "connection_id": int(fx.connection_id),
        "allocation_id": allocation_id,
        "task_public_id": task_public_id,
        "account_public_id": str(account_row["public_id"]),
        "connection_public_id": str(connection_row["public_id"]),
        "environment": ENVIRONMENT,
        "note": SNAPSHOT_NOTE,
        "cash_before": cash_before,
        "cash_after": cash_after,
        "venue_before": venue_before,
        "venue_after": venue_after,
        "open_base": open_base,
        "close_position_after": open_base - close_base,
        "disabled_at": disabled_at,
        "task_user_id": task_user_id,
    }
    yield facts


# ---------------------------------------------------------------------------
# 纯单元测试（无 PG、无网络）
# ---------------------------------------------------------------------------


def _source_imported_modules(source: str) -> set[str]:
    tree = ast.parse(source)
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module.split(".")[0])
    return modules


def test_exporter_source_imports_no_network_modules():
    source = (SCRIPTS_E2E / "ac7_evidence_export.py").read_text(encoding="utf-8")
    assert ac7.analyze_network_imports(source) == []
    imported = _source_imported_modules(source)
    assert imported, "exporter source must import modules (static check must not be vacuous)"
    assert imported.isdisjoint(ac7.FORBIDDEN_NETWORK_MODULES)
    for forbidden in ("urllib", "socket", "http", "requests", "httpx", "ssl", "asyncio"):
        assert forbidden not in imported
    assert exporter.SCHEMA_VERSION == 1
    assert exporter.EVIDENCE_KIND == "ac7_offline_evidence"


def test_decimal_formatting_is_plain_without_exponent_or_trailing_zeros():
    assert exporter._dec_str(D("0.003000")) == "0.003"
    assert exporter._dec_str(D("100000.000")) == "100000"
    assert exporter._dec_str(D("1E+2")) == "100"
    assert exporter._dec_str(D("0.000")) == "0"
    assert exporter._dec_str(D("-0.00")) == "0"
    assert exporter._dec_str(D("1029.811")) == "1029.811"


def _valid_snapshot() -> dict[str, Any]:
    return {
        "environment": "TESTNET_ALIAS",
        "accountPublicId": "00000000-0000-4000-8000-000000000001",
        "venueBalanceBefore": "1000.000",
        "venueBalanceAfter": "1029.8110",
        "cashBefore": "1000",
        "positionQuantityBefore": "0.003000",
        "positionQuantityAfter": "0",
        "disabledAt": "2026-12-22T00:06:00Z",
        "note": "placeholder redacted snapshot",
    }


def test_validate_snapshot_accepts_normalizes_and_rejects_forbidden_fields():
    normalized = exporter.validate_snapshot(_valid_snapshot(), "TESTNET_ALIAS")
    assert normalized["environment"] == "TESTNET_ALIAS"
    assert normalized["accountPublicId"] == "00000000-0000-4000-8000-000000000001"
    assert normalized["venueBalanceBefore"] == D("1000")
    assert normalized["venueBalanceAfter"] == D("1029.811")
    assert normalized["positionQuantityBefore"] == D("0.003")
    assert normalized["positionQuantityAfter"] == D("0")
    assert normalized["disabledAt"] == datetime(2026, 12, 22, 0, 6, tzinfo=timezone.utc)
    assert normalized["note"] == "placeholder redacted snapshot"

    # 省略 disabledAt 也允许（后续由 DISABLED 日志推导）
    without = _valid_snapshot()
    without.pop("disabledAt")
    assert exporter.validate_snapshot(without, "TESTNET_ALIAS")["disabledAt"] is None

    cases = [
        ("SNAPSHOT_ENVIRONMENT_MISMATCH", lambda d: d.update(environment="OTHER_ALIAS")),
        ("SNAPSHOT_FIELD_MISSING", lambda d: d.pop("venueBalanceAfter")),
        ("SNAPSHOT_FIELD_INVALID", lambda d: d.update(accountPublicId="not-a-uuid")),
        ("SNAPSHOT_FIELD_INVALID", lambda d: d.update(disabledAt="2026-12-22T00:06:00")),
        ("SNAPSHOT_UNKNOWN_FIELD", lambda d: d.update(extra="unexpected")),
        ("SNAPSHOT_FORBIDDEN", lambda d: d.update(apiKey="AC7SNAPSHOT_APIKEY_SENTINEL")),
        ("SNAPSHOT_FORBIDDEN", lambda d: d.update(note="Bearer AC7SNAPSHOTBEARER_SENTINEL")),
        ("SNAPSHOT_FORBIDDEN", lambda d: d.update(note="DC-ACCESS-AC7SNAPSHOT_SENTINEL")),
        (
            "SNAPSHOT_FORBIDDEN",
            lambda d: d.update(
                note="postgresql://user:AC7SNAPSHOT_DSN_SENTINEL@localhost/db"
            ),
        ),
        (
            "SNAPSHOT_FORBIDDEN",
            lambda d: d.update(note="Authorization: AC7SNAPSHOT_AUTH_SENTINEL"),
        ),
    ]
    for expected_code, mutate in cases:
        data = _valid_snapshot()
        mutate(data)
        with pytest.raises(exporter.ExportError) as excinfo:
            exporter.validate_snapshot(data, "TESTNET_ALIAS")
        assert excinfo.value.code == expected_code
        detail = f"{excinfo.value.code} {excinfo.value.detail}"
        assert "AC7SNAPSHOT" not in detail
        assert "DC-ACCESS-" not in detail


def test_cli_fails_closed_without_dsn_and_does_not_echo_snapshots_or_env(tmp_path):
    snapshot = _valid_snapshot()
    snapshot_path = _write_json(tmp_path / "snapshot.json", snapshot)
    out_path = tmp_path / "evidence.json"
    result = _invoke_exporter(
        snapshot_path,
        out_path,
        task_public_id="00000000-0000-4000-8000-000000000002",
        environment="TESTNET_ALIAS",
        with_dsn=False,
    )
    assert result.returncode == 1
    assert "DB_DSN_MISSING" in result.stderr
    assert not out_path.exists()
    _assert_no_secrets(result.stdout + result.stderr)


def test_cli_rejects_sensitive_snapshot_before_writing(tmp_path):
    snapshot = _valid_snapshot()
    snapshot["apiKey"] = "AC7SNAPSHOT_APIKEY_SENTINEL"
    snapshot_path = _write_json(tmp_path / "snapshot.json", snapshot)
    out_path = tmp_path / "evidence.json"
    result = _invoke_exporter(
        snapshot_path,
        out_path,
        task_public_id="00000000-0000-4000-8000-000000000002",
        environment="TESTNET_ALIAS",
        with_dsn=False,
    )
    assert result.returncode == 1
    assert "SNAPSHOT_FORBIDDEN" in result.stderr
    assert not out_path.exists()
    assert "AC7SNAPSHOT_APIKEY_SENTINEL" not in (result.stdout + result.stderr)
    _assert_no_secrets(result.stdout + result.stderr)


def _order_meta_task() -> dict[str, Any]:
    return {"account_id": 11, "instrument_id": "BINANCE:SWAP:BTC-USDT"}


def _order_meta_order(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": 100,
        "public_id": "00000000-0000-4000-8000-000000000100",
        "account_id": 11,
        "instrument_id": "BINANCE:SWAP:BTC-USDT",
        "client_order_id": "plan-00000000-0000-4000-8000-000000000200",
        "venue_order_id": "V-ORDER-1",
        "order_source": "PLAN",
        "order_type": "MARKET",
        "position_effect": "OPEN",
        "direction": "LONG",
        "side": "BUY",
        "status": "FILLED",
        "venue": "DEEPCOIN",
        "quantity": D("0.0034"),
        "price": D("100000"),
        "created_at": datetime(2026, 12, 22, tzinfo=timezone.utc),
    }
    data.update(overrides)
    return data


def test_order_external_client_order_id_mapping_real_java_semantics():
    task = _order_meta_task()
    order = _order_meta_order()
    intent = {
        "client_order_id": "TP000000000000000001",
        "venue_order_id": "V-ORDER-1",
        "direction": "LONG",
        "position_effect": "OPEN",
        "order_type": "MARKET",
        "contracts": D("3"),
        "contract_value": D("0.001"),
    }
    meta = exporter._build_order_meta(order, task=task, intent=intent, leg=None, protection=None)
    assert meta["client_order_id"] == "TP000000000000000001"
    assert meta["client_order_id"] != order["client_order_id"]
    assert meta["quantity"] == D("0.0034") and meta["contracts"] == D("3")
    # 回归保护：若导出器误恢复“orders.client_order_id == intent.client_order_id”要求，
    # 上述真实形态调用会抛 ORDER_CONTRACT_CONFLICT 使本测试失败。
    manual_order = _order_meta_order(
        id=101,
        public_id="00000000-0000-4000-8000-000000000101",
        client_order_id="00000000-0000-4000-8000-000000000300",
        venue_order_id="V-ORDER-2",
        order_source="MANUAL",
        position_effect="CLOSE",
        side="SELL",
        status="CANCELLED",
        quantity=D("0.003"),
        price=D("110000"),
    )
    manual_intent = {
        "client_order_id": "TP000000000000000002",
        "venue_order_id": "V-ORDER-2",
        "direction": "LONG",
        "position_effect": "CLOSE",
        "order_type": "MARKET",
        "contracts": D("3"),
        "contract_value": D("0.001"),
    }
    manual_meta = exporter._build_order_meta(
        manual_order, task=task, intent=manual_intent, leg=None, protection=None
    )
    assert manual_meta["client_order_id"] == "TP000000000000000002"
    assert manual_meta["client_order_id"] != manual_order["client_order_id"]

    # intent/order venue_order_id 均非空且不一致 fail-closed（intent SELECT 必须含该列）。
    bad_intent = dict(intent, venue_order_id="V-OTHER")
    with pytest.raises(exporter.ExportError) as excinfo:
        exporter._build_order_meta(order, task=task, intent=bad_intent, leg=None, protection=None)
    assert excinfo.value.code == "ORDER_CONTRACT_CONFLICT"

    # 非保护订单 quantity < contracts * contractValue fail-closed；相等/大于允许。
    with pytest.raises(exporter.ExportError) as excinfo:
        exporter._build_order_meta(
            _order_meta_order(quantity=D("0.002")),
            task=task,
            intent=intent,
            leg=None,
            protection=None,
        )
    assert excinfo.value.code == "ORDER_QUANTITY_CONFLICT"
    equal_meta = exporter._build_order_meta(
        _order_meta_order(quantity=D("0.003")),
        task=task,
        intent=intent,
        leg=None,
        protection=None,
    )
    assert equal_meta["quantity"] == D("0.003")


def test_order_protection_leg_client_order_id_and_strict_quantity():
    task = _order_meta_task()
    leg_cl = "TPP0000000S001"
    order = _order_meta_order(
        id=102,
        public_id="00000000-0000-4000-8000-000000000102",
        client_order_id=leg_cl,
        venue_order_id="V-PROT-1",
        order_source="PROTECTION",
        order_type="MARKET",
        position_effect="CLOSE",
        direction="LONG",
        side="SELL",
        status="CANCELLED",
        quantity=D("0.003"),
        price=D("90000"),
    )
    protection = {"contract_value": D("0.001"), "direction": "LONG"}
    leg = {"client_order_id": leg_cl, "contracts": D("3")}
    meta = exporter._build_order_meta(order, task=task, intent=None, leg=leg, protection=protection)
    assert meta["client_order_id"] == leg_cl

    # 保护腿 clientOrderId 必须与保护订单 orders.client_order_id 一致。
    bad_order = dict(order, client_order_id="TPP0000000S999")
    with pytest.raises(exporter.ExportError) as excinfo:
        exporter._build_order_meta(
            bad_order, task=task, intent=None, leg=leg, protection=protection
        )
    assert excinfo.value.code == "ORDER_CONTRACT_CONFLICT"

    # PROTECTION 订单 quantity 必须严格等于 contracts * contractValue。
    with pytest.raises(exporter.ExportError) as excinfo:
        exporter._build_order_meta(
            dict(order, quantity=D("0.0034")),
            task=task,
            intent=None,
            leg=leg,
            protection=protection,
        )
    assert excinfo.value.code == "ORDER_QUANTITY_CONFLICT"


# ---------------------------------------------------------------------------
# 真实 PostgreSQL + 回环替身集成测试
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_r33_2_full_chain_rehearsal_exports_and_verifies(ac7_chain, tmp_path):
    facts = ac7_chain
    # 1) 省略 snapshot.disabledAt：导出器必须从 trade_task_logs 最近 DISABLED 推导。
    snapshot = _snapshot_base(facts)
    snapshot_path = _write_json(tmp_path / "snapshot.json", snapshot)
    out_path = tmp_path / "ac7-evidence.json"
    result = _invoke_exporter(
        snapshot_path, out_path, task_public_id=facts["task_public_id"]
    )
    assert result.returncode == 0, result.stderr
    assert out_path.exists()
    assert "SNAPSHOT" not in result.stderr
    _assert_no_secrets(result.stdout + result.stderr)
    text = out_path.read_text(encoding="utf-8")
    _assert_no_secrets(text)
    data = json.loads(text)
    _assert_evidence_structure(data)

    assert data["schemaVersion"] == 1
    assert data["kind"] == "ac7_offline_evidence"
    assert data["environment"] == ENVIRONMENT
    assert "OFFLINE REHEARSAL ONLY" in data["note"]
    assert "NOT real AC-7 evidence" in data["note"]
    assert data["account"] == {
        "accountPublicId": facts["account_public_id"],
        "mode": "LIVE",
        "assetClass": "CRYPTO",
        "currency": "USDT",
        "venueBalanceBefore": "1000",
        "venueBalanceAfter": "1029.811",
        "positionQuantityBefore": "0.003",
        "positionQuantityAfter": "0",
    }
    assert data["task"] == {
        "publicId": facts["task_public_id"],
        "instrumentId": "BINANCE:SWAP:BTC-USDT",
        "instId": "BTC-USDT-SWAP",
        "direction": "LONG",
        "executionChannel": "REAL",
        "executionConnectionPublicId": facts["connection_public_id"],
    }

    # 订单：入场 PLAN/OPEN/FILLED + 保护两腿（STOP_LOSS CANCELLED / TAKE_PROFIT FILLED）。
    assert len(data["orders"]) == 3
    entry_order = next(
        o for o in data["orders"] if o["orderSource"] == "PLAN" and o["positionEffect"] == "OPEN"
    )
    sl_order = next(o for o in data["orders"] if o["status"] == "CANCELLED")
    tp_order = next(o for o in data["orders"] if o["status"] == "FILLED" and o["orderSource"] == "PROTECTION")
    assert entry_order["status"] == "FILLED"
    assert entry_order["contracts"] == "3"
    assert entry_order["contractValue"] == "0.001"
    # 真实 Java 计划量不回写：quantity 为计划基础量 0.0034，实际成交 3 张 = 0.003。
    assert entry_order["quantity"] == "0.0034"
    assert entry_order["filledContracts"] == "3"
    # 外部 clOrdId 取 intent.client_order_id（TP...），不得输出内部 plan-... 幂等号。
    assert entry_order["clientOrderId"] == facts["seed"]["entry_cl"]
    assert entry_order["clientOrderId"].startswith("TP")
    assert entry_order["clientOrderId"] != facts["seed"]["entry_order_cl"]
    assert facts["seed"]["entry_order_cl"].startswith("plan-")
    assert entry_order["avgFillPx"] == "100000"
    assert entry_order["feeTotal"] == "0.09"
    assert entry_order["feeCcy"] == "USDT"
    assert entry_order["direction"] == "LONG" and entry_order["side"] == "BUY"
    assert sl_order["orderSource"] == "PROTECTION" and sl_order["positionEffect"] == "CLOSE"
    assert sl_order["contracts"] == "3" and sl_order["quantity"] == "0.003"
    assert sl_order["filledContracts"] == "0" and sl_order["avgFillPx"] is None
    assert sl_order["feeTotal"] == "0" and sl_order["feeCcy"] == "USDT"
    assert sl_order["side"] == "SELL" and sl_order["price"] == "90000"
    assert sl_order["clientOrderId"].startswith("TPP")
    assert tp_order["contracts"] == "3" and tp_order["quantity"] == "0.003"
    assert tp_order["filledContracts"] == "3" and tp_order["avgFillPx"] == "110000"
    assert tp_order["feeTotal"] == "0.099" and tp_order["feeCcy"] == "USDT"
    assert tp_order["side"] == "SELL" and tp_order["price"] == "110000"
    assert tp_order["clientOrderId"].startswith("TPP")

    # 成交：入场 + 止盈平仓，venueTradeId 与替身一致。
    assert len(data["fills"]) == 2
    fake_fills = [dict(item) for item in facts["stack"].fake.fills]
    assert {f["venueTradeId"] for f in data["fills"]} == {f["tradeId"] for f in fake_fills}
    entry_fill = next(f for f in data["fills"] if f["positionEffect"] == "OPEN")
    close_fill = next(f for f in data["fills"] if f["positionEffect"] == "CLOSE")
    assert entry_fill["venue"] == "DEEPCOIN"
    assert entry_fill["orderPublicId"] == entry_order["orderPublicId"]
    assert entry_fill["clientOrderId"] == entry_order["clientOrderId"] == facts["seed"]["entry_cl"]
    assert entry_fill["direction"] == "LONG" and entry_fill["positionEffect"] == "OPEN"
    assert entry_fill["side"] == "buy" and entry_fill["posSide"] == "long"
    assert entry_fill["contracts"] == "3" and entry_fill["baseQuantity"] == "0.003"
    assert entry_fill["price"] == "100000" and entry_fill["fee"] == "0.09"
    assert entry_fill["feeCcy"] == "USDT" and entry_fill["realizedPnl"] == "0"
    # 计划基础量与实际成交基础量不相等（R34-2 真实非整倍计划量）。
    assert D(entry_order["quantity"]) != D(entry_fill["baseQuantity"])
    assert D(entry_order["quantity"]) > D(entry_fill["baseQuantity"])
    assert close_fill["orderPublicId"] == tp_order["orderPublicId"]
    assert close_fill["clientOrderId"] == tp_order["clientOrderId"]
    assert close_fill["direction"] == "LONG" and close_fill["positionEffect"] == "CLOSE"
    assert close_fill["side"] == "sell" and close_fill["posSide"] == "long"
    assert close_fill["contracts"] == "3" and close_fill["baseQuantity"] == "0.003"
    assert close_fill["price"] == "110000" and close_fill["fee"] == "0.099"
    assert close_fill["feeCcy"] == "USDT" and close_fill["realizedPnl"] == "30"

    # 保护链与事件（事件只输出 eventType/actor，不输出 detail）。
    assert len(data["protections"]) == 1
    protection = data["protections"][0]
    assert protection["status"] == "CLOSED"
    assert protection["fallbackMode"] == "FULL_CLOSE"
    assert protection["direction"] == "LONG"
    assert protection["entryOrderPublicId"] == entry_order["orderPublicId"]
    assert protection["entryPrice"] == "100000"
    assert protection["stopPrice"] == "90000"
    assert protection["takeProfitPrice"] == "110000"
    assert protection["positionQuantity"] == "0.003"
    assert protection["contracts"] == "3" and protection["contractValue"] == "0.001"
    assert protection["closePath"] == "PROTECTION_LEG"
    assert protection["fallbackOrderPublicId"] is None
    assert protection["closedAt"] is not None
    assert len(protection["legs"]) == 2
    legs = {leg["legType"]: leg for leg in protection["legs"]}
    sl = legs["STOP_LOSS"]
    tp = legs["TAKE_PROFIT"]
    assert sl["status"] == "CANCELLED" and sl["triggerPrice"] == "90000"
    assert sl["contracts"] == "3" and sl["baseQuantity"] == "0.003"
    assert sl["filledContracts"] == "0" and sl["avgFillPx"] is None
    assert sl["feeTotal"] == "0" and sl["feeCcy"] is None and sl["realizedPnl"] == "0"
    assert sl["orderPublicId"] == sl_order["orderPublicId"]
    assert tp["status"] == "FILLED" and tp["triggerPrice"] == "110000"
    assert tp["filledContracts"] == "3" and tp["avgFillPx"] == "110000"
    assert tp["feeTotal"] == "0.099" and tp["feeCcy"] == "USDT"
    assert tp["realizedPnl"] == "30"
    assert tp["orderPublicId"] == tp_order["orderPublicId"]
    assert sl["clientOrderId"].startswith("TPP") and len(sl["clientOrderId"]) == 14
    assert tp["clientOrderId"].startswith("TPP") and len(tp["clientOrderId"]) == 14
    assert sl["clientOrderId"][10] == "S" and tp["clientOrderId"][10] == "T"
    assert sl["clientOrderId"] == sl_order["clientOrderId"]
    assert tp["clientOrderId"] == tp_order["clientOrderId"]
    assert sl["clientOrderId"] != entry_order["clientOrderId"]
    assert tp["clientOrderId"] != entry_order["clientOrderId"]
    # 保护 positionQuantity 取实际 contracts*contractValue（0.003），不是 planned_quantity（0.0034）。
    assert protection["positionQuantity"] == "0.003"
    assert protection["positionQuantity"] != entry_order["quantity"]
    assert sl["baseQuantity"] == "0.003" and tp["baseQuantity"] == "0.003"
    event_types = [e["eventType"] for e in protection["events"]]
    for expected in (
        "registered",
        "attach_started",
        "leg_created",
        "leg_submitted",
        "leg_accepted",
        "attached",
        "leg_triggered",
        "sibling_cancelled",
        "fill_booked",
        "closed",
    ):
        assert expected in event_types
    assert all(e["actor"] == "SYSTEM" for e in protection["events"])
    # JSON 中不存在 detail/reason 字段，也不包含事件 detail 的原始内容。
    assert '"detail"' not in text and '"reason"' not in text

    assert data["accounting"] == {
        "cashBefore": "1000",
        "cashAfter": "1029.811",
        "feesTotal": "0.189",
        "realizedPnlTotal": "30",
        "marginNetChange": "0",
    }
    assert data["disableCheck"]["newSubmissionsAfterDisable"] == 0
    assert data["disableCheck"]["disabledAt"] == exporter._format_utc(facts["disabled_at"])
    assert "disabledAt" not in snapshot

    # 与 DB 事实核对（订单/成交/保护/腿/事件）。
    db_orders = _fetch_all(
        facts["fx"].conn,
        """
        SELECT public_id, client_order_id, venue_order_id, status, quantity, price
        FROM orders WHERE trade_task_id = %s ORDER BY created_at, id
        """,
        (facts["task_id"],),
    )
    facts["fx"].conn.commit()
    assert {o["orderPublicId"] for o in data["orders"]} == {str(r["public_id"]) for r in db_orders}
    db_entry_cl = next(
        str(r["client_order_id"])
        for r in db_orders
        if str(r["client_order_id"]) == facts["seed"]["entry_order_cl"]
    )
    assert db_entry_cl == facts["seed"]["entry_order_cl"] and db_entry_cl.startswith("plan-")
    db_entry_intent = _fetch_one(
        facts["fx"].conn,
        "SELECT client_order_id, venue_order_id FROM order_submit_intents WHERE order_id = %s",
        (facts["seed"]["entry_order_id"],),
    )
    facts["fx"].conn.commit()
    assert db_entry_intent is not None
    assert str(db_entry_intent["client_order_id"]) == facts["seed"]["entry_cl"]
    assert str(db_entry_intent["venue_order_id"] or "") != ""
    assert entry_order["venueOrderId"] == str(db_entry_intent["venue_order_id"])
    db_fills = _fetch_all(
        facts["fx"].conn,
        """
        SELECT f.venue_trade_id, f.contracts, f.quantity, f.price, f.fee, f.realized_pnl
        FROM fills f JOIN orders o ON o.id = f.order_id
        WHERE o.trade_task_id = %s ORDER BY f.created_at, f.id
        """,
        (facts["task_id"],),
    )
    facts["fx"].conn.commit()
    assert [str(r["venue_trade_id"]) for r in db_fills] == [f["venueTradeId"] for f in data["fills"]]
    assert [D(str(r["realized_pnl"])) for r in db_fills] == [
        D(f["realizedPnl"]) for f in data["fills"]
    ]
    db_events = _fetch_all(
        facts["fx"].conn,
        """
        SELECT e.event_type, e.actor FROM protection_events e
        WHERE e.protection_id = %s ORDER BY e.id
        """,
        (facts["protection_id"],),
    )
    facts["fx"].conn.commit()
    assert [e["eventType"] for e in protection["events"]] == [e["event_type"] for e in db_events]
    assert [e["actor"] for e in protection["events"]] == [e["actor"] for e in db_events]

    # verify_evidence 全部 PASS（18/18），CLI --verify 退出码 0。
    report = ac7.verify_evidence(data)
    assert not report.failed
    assert len(report.rows) == 18
    assert all(ok for ok, _name, _detail in report.rows)
    verified = _invoke_verify(out_path)
    assert verified.returncode == 0, verified.stdout + verified.stderr
    assert "[FAIL]" not in verified.stdout
    assert "Summary: 18 passed, 0 failed, 18 total" in verified.stdout
    _assert_no_secrets(verified.stdout + verified.stderr)

    # 2) 显式提供 snapshot.disabledAt 也应通过且结果一致。
    snapshot2 = _snapshot_base(facts, include_disabled_at=True)
    snapshot2_path = _write_json(tmp_path / "snapshot-explicit.json", snapshot2)
    out2_path = tmp_path / "ac7-evidence-explicit.json"
    result2 = _invoke_exporter(
        snapshot2_path, out2_path, task_public_id=facts["task_public_id"]
    )
    assert result2.returncode == 0, result2.stderr
    data2 = json.loads(out2_path.read_text(encoding="utf-8"))
    assert data2["disableCheck"]["disabledAt"] == data["disableCheck"]["disabledAt"]
    assert ac7.verify_evidence(data2).failed is False
    verified2 = _invoke_verify(out2_path)
    assert verified2.returncode == 0


@pytest.mark.integration
def test_r33_2_post_disable_submission_is_counted_and_verify_fails(ac7_chain, tmp_path):
    facts = ac7_chain
    fx_conn = facts["fx"].conn
    disabled_at = facts["disabled_at"]
    after_disable = disabled_at + timedelta(seconds=1)
    new_client_id = "TP" + uuid.uuid4().hex[:18].upper()
    with fx_conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO orders (
                public_id, account_id, instrument_id, side, quantity, price,
                status, mode, strategy_id, allocation_id, client_order_id,
                connection_id, venue, venue_order_id, direction, position_effect,
                leverage, order_type, order_source, trade_task_id,
                created_at, updated_at
            ) VALUES (
                %s::uuid, %s, 'BINANCE:SWAP:BTC-USDT', 'BUY', %s, %s,
                'SUBMITTED', 'LIVE', NULL, %s, %s,
                %s, 'DEEPCOIN', %s, 'LONG', 'OPEN',
                5, 'MARKET', 'PLAN', %s,
                %s, %s
            )
            RETURNING id
            """,
            (
                str(uuid.uuid4()),
                facts["account_id"],
                D("0.003"),
                D("100000"),
                facts["allocation_id"],
                new_client_id,
                facts["connection_id"],
                f"NEG-ORD-{new_client_id[-8:]}",
                facts["task_id"],
                after_disable,
                after_disable,
            ),
        )
        new_order_id = int(cur.fetchone()["id"])
        cur.execute(
            """
            INSERT INTO order_submit_intents (
                order_id, client_order_id, account_id, trade_task_id,
                allocation_id, connection_id, venue, inst_id,
                market_instrument_id, direction, position_effect, order_type,
                leverage, contracts, contract_value, planned_base_qty,
                spec_json, state, created_at, last_submitted_at
            ) VALUES (
                %s, %s, %s, %s,
                %s, %s, 'DEEPCOIN', 'BTC-USDT-SWAP',
                'BINANCE:SWAP:BTC-USDT', 'LONG', 'OPEN', 'MARKET',
                5, %s, %s, %s,
                '{}'::jsonb, 'PENDING', %s, %s
            )
            """,
            (
                new_order_id,
                new_client_id,
                facts["account_id"],
                facts["task_id"],
                facts["allocation_id"],
                facts["connection_id"],
                D("3"),
                D("0.001"),
                D("0.003"),
                after_disable,
                after_disable,
            ),
        )
    fx_conn.commit()

    snapshot = _snapshot_base(facts)
    snapshot_path = _write_json(tmp_path / "snapshot.json", snapshot)
    out_path = tmp_path / "ac7-evidence.json"
    result = _invoke_exporter(
        snapshot_path, out_path, task_public_id=facts["task_public_id"]
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(out_path.read_text(encoding="utf-8"))
    assert data["disableCheck"]["newSubmissionsAfterDisable"] == 1
    assert len(data["orders"]) == 4

    report = ac7.verify_evidence(data)
    assert report.failed is True
    failed_names = [name for ok, name, _detail in report.rows if not ok]
    assert failed_names == ["disableCheck.no_new_submissions"]
    verified = _invoke_verify(out_path)
    assert verified.returncode != 0
    assert "[FAIL] disableCheck.no_new_submissions" in verified.stdout
    assert "newSubmissionsAfterDisable=1" in verified.stdout
    assert "Summary: 17 passed, 1 failed, 18 total" in verified.stdout
    _assert_no_secrets(verified.stdout + verified.stderr)


@pytest.mark.integration
def test_export_fail_closed_wrong_task_snapshot_mismatch_and_task_states(ac7_chain, tmp_path):
    facts = ac7_chain
    fx_conn = facts["fx"].conn
    snapshot = _snapshot_base(facts)
    snapshot_path = _write_json(tmp_path / "snapshot.json", snapshot)
    out_path = tmp_path / "evidence.json"

    # 错误 task
    wrong_task = str(uuid.uuid4())
    res = _invoke_exporter(snapshot_path, out_path, task_public_id=wrong_task)
    assert res.returncode == 1 and "TASK_NOT_FOUND" in res.stderr
    assert not out_path.exists()

    # 快照环境不一致（在 DB 之前拒绝）
    res = _invoke_exporter(
        snapshot_path, out_path, task_public_id=facts["task_public_id"], environment="OTHER_ENV"
    )
    assert res.returncode == 1 and "SNAPSHOT_ENVIRONMENT_MISMATCH" in res.stderr
    assert not out_path.exists()

    # 快照 accountPublicId 不匹配
    bad = dict(snapshot, accountPublicId=str(uuid.uuid4()))
    bad_path = _write_json(tmp_path / "bad-account.json", bad)
    res = _invoke_exporter(bad_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "SNAPSHOT_MISMATCH" in res.stderr
    assert not out_path.exists()

    # 快照 positionQuantityBefore 不匹配 DB 成交汇总
    bad = dict(snapshot, positionQuantityBefore="0.004")
    bad_path = _write_json(tmp_path / "bad-pos.json", bad)
    res = _invoke_exporter(bad_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "SNAPSHOT_POSITION_MISMATCH" in res.stderr
    assert not out_path.exists()

    # 快照 cashBefore 与 DB 账本/成交算术不一致
    bad = dict(snapshot, cashBefore="999")
    bad_path = _write_json(tmp_path / "bad-cash.json", bad)
    res = _invoke_exporter(bad_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "SNAPSHOT_CASH_MISMATCH" in res.stderr
    assert not out_path.exists()

    # 快照交易所余额差与本地现金差不一致
    bad = dict(snapshot, venueBalanceAfter="1029")
    bad_path = _write_json(tmp_path / "bad-venue.json", bad)
    res = _invoke_exporter(bad_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "SNAPSHOT_VENUE_MISMATCH" in res.stderr
    assert not out_path.exists()

    # 既有 out 文件在失败时保持不变，且无临时半成品残留
    preserved = tmp_path / "preserved.json"
    preserved.write_text("PREVIOUS-CONTENT", encoding="utf-8")
    res = _invoke_exporter(bad_path, preserved, task_public_id=facts["task_public_id"])
    assert res.returncode == 1
    assert preserved.read_text(encoding="utf-8") == "PREVIOUS-CONTENT"
    assert list(tmp_path.glob(".ac7-evidence-*.tmp")) == []

    # 任务仍 enabled
    with fx_conn.cursor() as cur:
        cur.execute(
            "UPDATE trade_tasks SET enabled = TRUE WHERE id = %s", (facts["task_id"],)
        )
    fx_conn.commit()
    res = _invoke_exporter(snapshot_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "TASK_STILL_ENABLED" in res.stderr
    assert not out_path.exists()

    # 非 REAL 任务
    with fx_conn.cursor() as cur:
        cur.execute(
            """
            UPDATE trade_tasks
            SET enabled = FALSE, execution_channel = 'SHADOW', execution_connection_id = NULL
            WHERE id = %s
            """,
            (facts["task_id"],),
        )
    fx_conn.commit()
    res = _invoke_exporter(snapshot_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "TASK_NOT_REAL" in res.stderr
    assert not out_path.exists()

    # 恢复 REAL 连接后，非 LIVE 账户
    with fx_conn.cursor() as cur:
        cur.execute(
            """
            UPDATE trade_tasks
            SET execution_channel = 'REAL', execution_connection_id = %s
            WHERE id = %s
            """,
            (facts["connection_id"], facts["task_id"]),
        )
        cur.execute(
            "UPDATE accounts SET mode = 'PAPER' WHERE id = %s", (facts["account_id"],)
        )
    fx_conn.commit()
    res = _invoke_exporter(snapshot_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "TASK_ACCOUNT_INVALID" in res.stderr
    assert not out_path.exists()
    _assert_no_secrets(res.stdout + res.stderr)


@pytest.mark.integration
def test_export_fail_closed_missing_fills(ac7_chain, tmp_path):
    facts = ac7_chain
    with facts["fx"].conn.cursor() as cur:
        cur.execute(
            """
            DELETE FROM fills
            WHERE order_id IN (SELECT id FROM orders WHERE trade_task_id = %s)
            """,
            (facts["task_id"],),
        )
    facts["fx"].conn.commit()
    snapshot_path = _write_json(tmp_path / "snapshot.json", _snapshot_base(facts))
    out_path = tmp_path / "evidence.json"
    res = _invoke_exporter(snapshot_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "NO_FILLS" in res.stderr
    assert not out_path.exists()


@pytest.mark.integration
def test_export_fail_closed_open_position(ac7_chain, tmp_path):
    facts = ac7_chain
    with facts["fx"].conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO positions (
                account_id, instrument_id, allocation_id, trade_task_id,
                direction, quantity, avg_price, leverage, margin
            ) VALUES (%s, 'BINANCE:SWAP:BTC-USDT', %s, %s, 'LONG', %s, %s, 5, %s)
            """,
            (
                facts["account_id"],
                facts["allocation_id"],
                facts["task_id"],
                D("0.003"),
                D("100000"),
                D("60"),
            ),
        )
    facts["fx"].conn.commit()
    snapshot_path = _write_json(tmp_path / "snapshot.json", _snapshot_base(facts))
    out_path = tmp_path / "evidence.json"
    res = _invoke_exporter(snapshot_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "OPEN_POSITION_PRESENT" in res.stderr
    assert not out_path.exists()


@pytest.mark.integration
def test_export_fail_closed_missing_protections(ac7_chain, tmp_path):
    facts = ac7_chain
    with facts["fx"].conn.cursor() as cur:
        cur.execute(
            """
            DELETE FROM protection_actions
            WHERE protection_id IN (
                SELECT id FROM position_protections WHERE account_id = %s
            )
            """,
            (facts["account_id"],),
        )
        cur.execute(
            """
            DELETE FROM protection_events
            WHERE protection_id IN (
                SELECT id FROM position_protections WHERE account_id = %s
            )
            """,
            (facts["account_id"],),
        )
        cur.execute(
            """
            DELETE FROM protection_legs
            WHERE protection_id IN (
                SELECT id FROM position_protections WHERE account_id = %s
            )
            """,
            (facts["account_id"],),
        )
        cur.execute(
            "DELETE FROM position_protections WHERE account_id = %s",
            (facts["account_id"],),
        )
    facts["fx"].conn.commit()
    snapshot_path = _write_json(tmp_path / "snapshot.json", _snapshot_base(facts))
    out_path = tmp_path / "evidence.json"
    res = _invoke_exporter(snapshot_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "NO_PROTECTIONS" in res.stderr
    assert not out_path.exists()


@pytest.mark.integration
def test_export_rejects_forbidden_snapshot_and_atomic_out_failure(ac7_chain, tmp_path):
    facts = ac7_chain
    snapshot = _snapshot_base(facts)

    # 未知字段
    bad = dict(snapshot, extra="unexpected")
    bad_path = _write_json(tmp_path / "unknown.json", bad)
    out_path = tmp_path / "out.json"
    res = _invoke_exporter(bad_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "SNAPSHOT_UNKNOWN_FIELD" in res.stderr
    assert not out_path.exists()

    # 非法 JSON
    broken = tmp_path / "broken.json"
    broken.write_text("{not-json", encoding="utf-8")
    res = _invoke_exporter(broken, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "SNAPSHOT_INVALID_JSON" in res.stderr
    assert not out_path.exists()

    # 敏感快照（键/值）在写入前 fail-closed，且值不回显
    sensitive_key = dict(snapshot, apiKey="AC7SNAPSHOT_APIKEY_SENTINEL")
    sensitive_key_path = _write_json(tmp_path / "sensitive-key.json", sensitive_key)
    res = _invoke_exporter(
        sensitive_key_path, out_path, task_public_id=facts["task_public_id"]
    )
    assert res.returncode == 1 and "SNAPSHOT_FORBIDDEN" in res.stderr
    assert not out_path.exists()
    assert "AC7SNAPSHOT_APIKEY_SENTINEL" not in (res.stdout + res.stderr)

    sensitive_val = dict(snapshot, note="Bearer AC7SNAPSHOTBEARER_SENTINEL")
    sensitive_val_path = _write_json(tmp_path / "sensitive-val.json", sensitive_val)
    res = _invoke_exporter(
        sensitive_val_path, out_path, task_public_id=facts["task_public_id"]
    )
    assert res.returncode == 1 and "SNAPSHOT_FORBIDDEN" in res.stderr
    assert not out_path.exists()
    assert "AC7SNAPSHOTBEARER_SENTINEL" not in (res.stdout + res.stderr)

    # out 路径是目录：原子写失败、无临时文件残留
    valid_path = _write_json(tmp_path / "valid.json", snapshot)
    out_dir = tmp_path / "out-dir"
    out_dir.mkdir()
    res = _invoke_exporter(valid_path, out_dir, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "EVIDENCE_WRITE_FAILED" in res.stderr
    assert out_dir.is_dir()
    assert list(tmp_path.glob(".ac7-evidence-*.tmp")) == []

    # out 父目录不存在：同样无半成品
    missing_parent_out = tmp_path / "missing-dir" / "evidence.json"
    res = _invoke_exporter(
        valid_path, missing_parent_out, task_public_id=facts["task_public_id"]
    )
    assert res.returncode == 1 and "EVIDENCE_WRITE_FAILED" in res.stderr
    assert not missing_parent_out.exists()


# ---------------------------------------------------------------------------
# 第 34 轮返修回归（R34-1 外部单号 / R34-2 数量契约 / R34-3 停用检查）
# ---------------------------------------------------------------------------


@pytest.mark.integration
def test_r34_1_manual_close_order_exports_intent_external_client_id(ac7_chain, tmp_path):
    """MANUAL/平仓订单：orders.client_order_id 为内部 UUID，证据 clientOrderId 取 intent 的 TP..."""
    facts = ac7_chain
    conn = facts["fx"].conn
    internal_cl = str(uuid.uuid4())
    external_cl = base._client_order_id()
    order_public_id = str(uuid.uuid4())
    venue_order_id = "MANUAL-" + external_cl[-8:]
    created_at = facts["disabled_at"] - timedelta(seconds=5)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT allocation_id FROM trade_tasks WHERE id = %s", (facts["task_id"],)
        )
        allocation_id = cur.fetchone()["allocation_id"]
        cur.execute(
            """
            INSERT INTO orders (
                public_id, account_id, instrument_id, side, quantity, price,
                status, mode, strategy_id, allocation_id, client_order_id,
                connection_id, venue, venue_order_id, direction, position_effect,
                leverage, order_type, order_source, trade_task_id, auto_executed,
                created_at, updated_at
            ) VALUES (
                %s::uuid, %s, 'BINANCE:SWAP:BTC-USDT', 'SELL', %s, %s,
                'CANCELLED', 'LIVE', NULL, %s, %s,
                %s, 'DEEPCOIN', %s, 'LONG', 'CLOSE',
                5, 'MARKET', 'MANUAL', %s, FALSE,
                %s, %s
            )
            RETURNING id
            """,
            (
                order_public_id,
                facts["account_id"],
                D("0.003"),
                D("110000"),
                allocation_id,
                internal_cl,
                facts["connection_id"],
                venue_order_id,
                facts["task_id"],
                created_at,
                created_at,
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
                limit_price, spec_json, state, created_at, last_submitted_at
            ) VALUES (
                %s, %s, %s, %s,
                %s, %s, 'DEEPCOIN', 'BTC-USDT-SWAP',
                'BINANCE:SWAP:BTC-USDT', 'LONG', 'CLOSE', 'MARKET',
                5, %s, %s, %s,
                NULL, %s::jsonb, 'CANCELED', %s, %s
            )
            """,
            (
                order_id,
                external_cl,
                facts["account_id"],
                facts["task_id"],
                allocation_id,
                facts["connection_id"],
                D("3"),
                D("0.001"),
                D("0.003"),
                json.dumps(base.SPEC),
                created_at,
                created_at,
            ),
        )
    conn.commit()
    snapshot_path = _write_json(tmp_path / "snapshot.json", _snapshot_base(facts))
    out_path = tmp_path / "ac7-evidence.json"
    result = _invoke_exporter(snapshot_path, out_path, task_public_id=facts["task_public_id"])
    assert result.returncode == 0, result.stderr
    data = json.loads(out_path.read_text(encoding="utf-8"))
    assert len(data["orders"]) == 4 and len(data["fills"]) == 2
    manual = next(o for o in data["orders"] if o["orderPublicId"] == order_public_id)
    assert manual["clientOrderId"] == external_cl
    assert manual["clientOrderId"] != internal_cl
    assert manual["clientOrderId"].startswith("TP")
    assert not manual["clientOrderId"].startswith("plan-")
    assert manual["quantity"] == "0.003" and manual["filledContracts"] == "0"
    report = ac7.verify_evidence(data)
    assert report.failed is False and len(report.rows) == 18
    verified = _invoke_verify(out_path)
    assert verified.returncode == 0, verified.stdout + verified.stderr
    assert "Summary: 18 passed, 0 failed, 18 total" in verified.stdout


@pytest.mark.integration
def test_r34_2_protection_order_quantity_mismatch_fails_closed(ac7_chain, tmp_path):
    facts = ac7_chain
    with facts["fx"].conn.cursor() as cur:
        cur.execute(
            """
            UPDATE orders SET quantity = %s
            WHERE trade_task_id = %s AND order_source = 'PROTECTION' AND status = 'CANCELLED'
            """,
            (D("0.004"), facts["task_id"]),
        )
        assert cur.rowcount == 1
    facts["fx"].conn.commit()
    snapshot_path = _write_json(tmp_path / "snapshot.json", _snapshot_base(facts))
    out_path = tmp_path / "evidence.json"
    res = _invoke_exporter(snapshot_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "ORDER_QUANTITY_CONFLICT" in res.stderr
    assert not out_path.exists()


@pytest.mark.integration
def test_r34_2_protection_actual_quantity_mismatch_entry_fills_fails_closed(ac7_chain, tmp_path):
    facts = ac7_chain
    with facts["fx"].conn.cursor() as cur:
        cur.execute(
            "UPDATE position_protections SET contracts = %s WHERE id = %s",
            (D("2"), facts["protection_id"]),
        )
        assert cur.rowcount == 1
    facts["fx"].conn.commit()
    snapshot_path = _write_json(tmp_path / "snapshot.json", _snapshot_base(facts))
    out_path = tmp_path / "evidence.json"
    res = _invoke_exporter(snapshot_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "PROTECTION_QUANTITY_CONFLICT" in res.stderr
    assert not out_path.exists()


@pytest.mark.integration
def test_r34_2_non_protection_order_quantity_below_contracts_fails_closed(ac7_chain, tmp_path):
    facts = ac7_chain
    with facts["fx"].conn.cursor() as cur:
        cur.execute(
            "UPDATE orders SET quantity = %s WHERE id = %s",
            (D("0.002"), facts["seed"]["entry_order_id"]),
        )
        assert cur.rowcount == 1
    facts["fx"].conn.commit()
    snapshot_path = _write_json(tmp_path / "snapshot.json", _snapshot_base(facts))
    out_path = tmp_path / "evidence.json"
    res = _invoke_exporter(snapshot_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "ORDER_QUANTITY_CONFLICT" in res.stderr
    assert not out_path.exists()


@pytest.mark.integration
def test_r34_3_submit_started_at_after_disable_counts_and_verify_fails(ac7_chain, tmp_path):
    facts = ac7_chain
    after_disable = facts["disabled_at"] + timedelta(seconds=1)
    with facts["fx"].conn.cursor() as cur:
        cur.execute(
            """
            UPDATE order_submit_intents SET submit_started_at = %s
            WHERE id = %s AND created_at < %s
            """,
            (after_disable, facts["seed"]["entry_intent_id"], facts["disabled_at"]),
        )
        assert cur.rowcount == 1
    facts["fx"].conn.commit()
    snapshot_path = _write_json(tmp_path / "snapshot.json", _snapshot_base(facts))
    out_path = tmp_path / "ac7-evidence.json"
    result = _invoke_exporter(snapshot_path, out_path, task_public_id=facts["task_public_id"])
    assert result.returncode == 0, result.stderr
    data = json.loads(out_path.read_text(encoding="utf-8"))
    assert len(data["orders"]) == 3
    assert data["disableCheck"]["newSubmissionsAfterDisable"] == 1
    report = ac7.verify_evidence(data)
    assert report.failed is True
    failed_names = [name for ok, name, _detail in report.rows if not ok]
    assert failed_names == ["disableCheck.no_new_submissions"]
    verified = _invoke_verify(out_path)
    assert verified.returncode != 0
    assert "[FAIL] disableCheck.no_new_submissions" in verified.stdout
    assert "newSubmissionsAfterDisable=1" in verified.stdout
    assert "Summary: 17 passed, 1 failed, 18 total" in verified.stdout


@pytest.mark.integration
def test_r34_3_snapshot_disabled_at_later_than_db_log_fails_closed(ac7_chain, tmp_path):
    facts = ac7_chain
    bad = _snapshot_base(facts, include_disabled_at=True)
    bad["disabledAt"] = exporter._format_utc(facts["disabled_at"] + timedelta(seconds=2))
    bad_path = _write_json(tmp_path / "bad-disabled-at.json", bad)
    out_path = tmp_path / "evidence.json"
    res = _invoke_exporter(bad_path, out_path, task_public_id=facts["task_public_id"])
    assert res.returncode == 1 and "DISABLED_AT_CONFLICT" in res.stderr
    assert not out_path.exists()

    # 相差正好 1 秒属允许范围（≤1 秒），且输出以 DB DISABLED 日志为权威时间。
    tolerated = _snapshot_base(facts, include_disabled_at=True)
    tolerated["disabledAt"] = exporter._format_utc(facts["disabled_at"] + timedelta(seconds=1))
    tolerated_path = _write_json(tmp_path / "tolerated-disabled-at.json", tolerated)
    out2_path = tmp_path / "evidence-tolerated.json"
    res2 = _invoke_exporter(tolerated_path, out2_path, task_public_id=facts["task_public_id"])
    assert res2.returncode == 0, res2.stderr
    data2 = json.loads(out2_path.read_text(encoding="utf-8"))
    assert data2["disableCheck"]["disabledAt"] == exporter._format_utc(facts["disabled_at"])
    assert data2["disableCheck"]["newSubmissionsAfterDisable"] == 0
    assert ac7.verify_evidence(data2).failed is False


@pytest.mark.integration
def test_r34_3_no_disabled_log_snapshot_fallback_and_missing_fail_closed(ac7_chain, tmp_path):
    facts = ac7_chain
    with facts["fx"].conn.cursor() as cur:
        cur.execute(
            "DELETE FROM trade_task_logs WHERE trade_task_id = %s AND event = 'DISABLED'",
            (facts["task_id"],),
        )
        assert cur.rowcount >= 1
    facts["fx"].conn.commit()

    missing_snapshot_path = _write_json(tmp_path / "no-disabled.json", _snapshot_base(facts))
    out_path = tmp_path / "evidence.json"
    res = _invoke_exporter(
        missing_snapshot_path, out_path, task_public_id=facts["task_public_id"]
    )
    assert res.returncode == 1 and "DISABLED_AT_MISSING" in res.stderr
    assert not out_path.exists()

    fallback = _snapshot_base(facts, include_disabled_at=True)
    fallback_path = _write_json(tmp_path / "fallback-disabled.json", fallback)
    out2_path = tmp_path / "evidence-fallback.json"
    res2 = _invoke_exporter(fallback_path, out2_path, task_public_id=facts["task_public_id"])
    assert res2.returncode == 0, res2.stderr
    data2 = json.loads(out2_path.read_text(encoding="utf-8"))
    assert data2["disableCheck"]["disabledAt"] == exporter._format_utc(facts["disabled_at"])
    assert "LIMITATION" in data2["disableCheck"]["note"]
    assert ac7.verify_evidence(data2).failed is False
