"""F-54 真实跨语言闭环测试：Python 持仓保护执行器 → 真实 Spring/Java → 真实 PostgreSQL。

由 Java 侧 ``ProtectionCrossLanguageContractTest`` 启动真实 Spring Boot（随机端口）、
Testcontainers PostgreSQL 与回环替身交易所（``scripts/e2e/deepcoin_fake_server.py``）
后，以本文件作为子进程驱动真实 Python 执行引擎模块：

- 入场订单、提交意图与保护行均由真实 Java 服务产生；
- 入场提交/对账/保护挂腿/重试/自动兜底由真实 Python 模块（``real_execution`` /
  ``engine`` / ``protection``）产生，凭据由 Java ``SecretCrypto`` 封存、Python 解封；
- 自动兜底动作经真实 HTTP 调真实 Spring 的
  ``POST /internal/v1/execution/protections/actions``；本文件通过 monkeypatch
  拦截 ``admission_api._post_admission`` / ``_post_protection_action`` 的**返回值**
  打印真实 URL、真实状态码与真实响应体原文（不打印令牌、请求头或任何密钥）；
- 本文件不直接写业务表（orders / order_submit_intents / position_protections /
  protection_legs / protection_events / protection_actions / fills / positions 的
  写入全部来自真实 Java/Python 模块）；仅调用替身控制 API 注入行为/推进成交/同步
  交易所持仓视图，并读写断言数据库状态。

环境变量由 JUnit 注入：``R29_*`` 标识夹具，``TRADEPULSE_*`` 为 Python 运行时配置。
场景 5 分 ``R29_PHASE=prepare|dispatch`` 两阶段（JUnit 在中间清除 K 线）。
场景 4 的 ``POSITION_VIEW_MISMATCH`` 分支无法在单一共享 PostgreSQL 下用真实 Java
确定性触发（Java 与 Python 读取同一 positions 表，仅并发写入竞态可造成分歧），
因此真实跨语言覆盖“本地持仓为零 + 真实 Java 返回 NO_POSITION → 正常收敛 CLOSED”，
该分支的 Python 语义由既有集成/单元测试覆盖。
"""

from __future__ import annotations

import os
import socket
import types
from datetime import datetime, timezone
from decimal import Decimal

import httpx
import pytest

from tradepulse_runtime.execution_engine import (
    admission_api,
    db,
    deepcoin,
    engine,
    protection,
    real_execution,
)

pytestmark = pytest.mark.integration

D = Decimal
BTC_INSTRUMENT = "BINANCE:SWAP:BTC-USDT"
DEEPCOIN_INST = "BTC-USDT-SWAP"
CONTRACT_VALUE = D("0.001")


# ---------------------------------------------------------------------------
# 环境与跨语言证据采集
# ---------------------------------------------------------------------------


def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())


def _env(name: str) -> str:
    raw = os.environ.get(name, "").strip()
    assert raw, f"missing required environment variable: {name}"
    return raw


def _instrument_cross_language(monkeypatch) -> None:
    """给真实 HTTP 客户端加只读日志包装（不改请求/响应，不打印令牌）。"""
    orig_admission = admission_api._post_admission
    orig_protection = admission_api._post_protection_action

    def logged_admission(url, payload, headers, timeout):
        try:
            response = orig_admission(url, payload, headers, timeout)
        except Exception as ex:  # noqa: BLE001 - re-raise after evidence log
            print(
                f"[cross-language] POST {url} -> ERROR {type(ex).__name__}: {ex}",
                flush=True,
            )
            raise
        print(
            f"[cross-language] POST {url} -> {response.status_code} "
            f"{_one_line(response.text)}",
            flush=True,
        )
        return response

    def logged_protection(url, payload, headers, timeout, transport=None):
        try:
            response = orig_protection(url, payload, headers, timeout, transport)
        except Exception as ex:  # noqa: BLE001 - re-raise after evidence log
            print(
                f"[cross-language] POST {url} -> ERROR {type(ex).__name__}: {ex}",
                flush=True,
            )
            raise
        print(
            f"[cross-language] POST {url} -> {response.status_code} "
            f"{_one_line(response.text)}",
            flush=True,
        )
        return response

    monkeypatch.setattr(admission_api, "_post_admission", logged_admission)
    monkeypatch.setattr(
        admission_api, "_post_protection_action", logged_protection
    )


class CrossContext:
    def __init__(self, conn, **ids):
        self.conn = conn
        self.__dict__.update(ids)
        self.closed_sockets: list[socket.socket] = []


@pytest.fixture()
def env(monkeypatch):
    if not os.environ.get("R29_JAVA_BASE_URL", "").strip():
        pytest.skip(
            "R29_* driver env unset — this file is driven only by "
            "ProtectionCrossLanguageContractTest (real Spring + Testcontainers)"
        )
    if not os.environ.get("PG_DSN", "").strip():
        pytest.skip("PG_DSN unset — cross-language protection test skipped")

    ids = {
        "protection_id": int(_env("R29_PROTECTION_ID")),
        "protection_public_id": _env("R29_PROTECTION_PUBLIC_ID"),
        "task_id": int(_env("R29_TASK_ID")),
        "account_id": int(_env("R29_ACCOUNT_ID")),
        "entry_order_id": int(_env("R29_ENTRY_ORDER_ID")),
        "java_base_url": _env("R29_JAVA_BASE_URL").rstrip("/"),
        "task_public_id": _env("R29_TASK_PUBLIC_ID"),
        "account_public_id": _env("R29_ACCOUNT_PUBLIC_ID"),
        "user_token": _env("R29_USER_TOKEN"),
    }

    # 测试安全旋钮：所有值均由 JUnit 注入；这里只兜底并缩短退避。
    monkeypatch.setenv("TRADEPULSE_PROTECTION_SCAN_ARMED", "true")
    monkeypatch.setenv("TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED", "true")
    monkeypatch.setenv(
        "TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC",
        os.environ.get("TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC", "0,0,0"),
    )
    monkeypatch.setenv(
        "TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC",
        os.environ.get("TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC", "120"),
    )
    monkeypatch.setenv("TRADEPULSE_PROTECTION_NAKED_ALERT_SEC", "300")
    monkeypatch.setenv("TRADEPULSE_RISK_API_TIMEOUT_SEC", "5")
    monkeypatch.setenv("TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED", "true")
    monkeypatch.delenv("TRADEPULSE_ALLOW_MAINNET", raising=False)
    monkeypatch.setattr(deepcoin, "MIN_INTERVAL_SEC", 0.0)
    monkeypatch.setattr(real_execution, "HTTP_TIMEOUT_SEC", 5.0)
    monkeypatch.setattr(protection, "HTTP_TIMEOUT_SEC", 5.0)
    deepcoin.reset_throttle()
    _instrument_cross_language(monkeypatch)

    conn = db.connect()
    protection._reset_protection_scan_cursor()
    real_execution._reset_reconcile_rotation()
    ctx = CrossContext(conn, **ids)
    try:
        yield ctx
    finally:
        for sock in ctx.closed_sockets:
            try:
                sock.close()
            except OSError:
                pass
        conn.close()
        deepcoin.reset_throttle()


# ---------------------------------------------------------------------------
# 数据库只读断言辅助
# ---------------------------------------------------------------------------


def _rows(ctx, sql: str, params=()) -> list[dict]:
    with ctx.conn.cursor() as cur:
        cur.execute(sql, params)
        rows = [dict(row) for row in cur.fetchall()]
    ctx.conn.commit()
    return rows


def _one(ctx, sql: str, params=()) -> dict:
    rows = _rows(ctx, sql, params)
    assert len(rows) == 1, f"expected 1 row, got {len(rows)}: {rows}"
    return rows[0]


def _protection(ctx) -> dict:
    return _one(
        ctx, "SELECT * FROM position_protections WHERE id = %s", (ctx.protection_id,)
    )


def _action_rows(ctx) -> list[dict]:
    return _rows(
        ctx,
        "SELECT * FROM protection_actions WHERE protection_id = %s ORDER BY id",
        (ctx.protection_id,),
    )


def _legs(ctx) -> list[dict]:
    return _rows(
        ctx,
        "SELECT * FROM protection_legs WHERE protection_id = %s ORDER BY id",
        (ctx.protection_id,),
    )


def _events(ctx, event_type: str | None = None) -> list[dict]:
    if event_type is None:
        return _rows(
            ctx,
            "SELECT * FROM protection_events WHERE protection_id = %s ORDER BY id",
            (ctx.protection_id,),
        )
    return _rows(
        ctx,
        """
        SELECT * FROM protection_events
        WHERE protection_id = %s AND event_type = %s
        ORDER BY id
        """,
        (ctx.protection_id, event_type),
    )


def _task_orders(ctx) -> list[dict]:
    return _rows(
        ctx, "SELECT * FROM orders WHERE trade_task_id = %s ORDER BY id", (ctx.task_id,)
    )


def _task_intents(ctx) -> list[dict]:
    return _rows(
        ctx,
        "SELECT * FROM order_submit_intents WHERE trade_task_id = %s ORDER BY id",
        (ctx.task_id,),
    )


def _order(ctx, order_id: int) -> dict:
    return _one(ctx, "SELECT * FROM orders WHERE id = %s", (int(order_id),))


def _intent_for_order(ctx, order_id: int) -> dict:
    return _one(
        ctx,
        "SELECT * FROM order_submit_intents WHERE order_id = %s",
        (int(order_id),),
    )


def _task_position_rows(ctx) -> list[dict]:
    return _rows(
        ctx,
        """
        SELECT * FROM positions
        WHERE trade_task_id = %s AND instrument_id = %s AND quantity > 0
        ORDER BY id
        """,
        (ctx.task_id, BTC_INSTRUMENT),
    )


def _fills_count(ctx) -> int:
    row = _one(
        ctx,
        """
        SELECT COUNT(*) AS n FROM fills
        WHERE order_id IN (SELECT id FROM orders WHERE trade_task_id = %s)
        """,
        (ctx.task_id,),
    )
    return int(row["n"])


def _non_protection_close_orders(ctx) -> list[dict]:
    return [
        order
        for order in _task_orders(ctx)
        if str(order.get("position_effect") or "").upper() == "CLOSE"
        and str(order.get("order_source") or "").upper() != "PROTECTION"
    ]


# ---------------------------------------------------------------------------
# 替身控制 API 与真实 Python 执行辅助
# ---------------------------------------------------------------------------


def _fake_base() -> str:
    return _env("TRADEPULSE_DEEPCOIN_BASE_URL").rstrip("/")


def _fake_control(ctx, path: str, payload: dict | None = None) -> dict:
    response = httpx.post(
        _fake_base() + path, json=payload if payload is not None else {}, timeout=10
    )
    assert response.status_code == 200, (path, response.status_code, response.text)
    body = response.json()
    assert body.get("ok") is True, body
    return body


def _reset_fake(ctx) -> None:
    _fake_control(ctx, "/__control/reset")


def _fake_state(ctx) -> dict:
    response = httpx.get(_fake_base() + "/__control/state", timeout=10)
    assert response.status_code == 200, response.text
    return response.json()


def _set_fake_positions(ctx, contracts: int) -> None:
    positions = (
        []
        if int(contracts) <= 0
        else [
            {
                "instId": DEEPCOIN_INST,
                "pos": str(int(contracts)),
                "posSide": "long",
            }
        ]
    )
    _fake_control(ctx, "/__control/positions", {"positions": positions})


def _set_trigger_behavior(ctx, behavior: str) -> None:
    _fake_control(
        ctx,
        "/__control/order-behavior",
        {"scope": "trigger", "behavior": behavior},
    )


def _fill_fake_order(ctx, client_order_id: str, contracts: int, px: str) -> None:
    _fake_control(
        ctx,
        "/__control/fill-order",
        {"clOrdId": client_order_id, "contracts": int(contracts), "px": str(px)},
    )


def _reserve_closed_port(ctx) -> int:
    """占用但不 listen 的回环端口：连接必被拒绝（真实网络不可达）。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    ctx.closed_sockets.append(sock)
    return int(sock.getsockname()[1])


def _scan_target(ctx) -> dict[str, int]:
    """只处理本场景的目标保护（设置轮转游标避免处理其它场景的历史保护）。"""
    current = _protection(ctx)
    assert str(current["status"]).upper() not in ("CLOSED", "VOIDED"), current
    protection._protection_scan_cursor_id = int(ctx.protection_id) - 1
    counts = protection.run_protection_scan(ctx.conn, limit=1)
    assert counts.get("errors", 0) == 0, counts
    return counts


def _claim_and_process(ctx, order_id: int) -> None:
    claimed = db.claim_one(ctx.conn, "r29-cross-language")
    assert claimed is not None, f"order {order_id} was not claimable as NEW"
    assert int(claimed["id"]) == int(order_id), (
        f"claimed order {claimed['id']} expected {order_id}"
    )
    try:
        engine.process_order(ctx.conn, claimed)
    finally:
        db.release_order_claim(ctx.conn, int(claimed["id"]))


def _submit_and_fill(ctx, order_id: int, *, contracts: int, px: str = "100000") -> None:
    intent_before = _intent_for_order(ctx, order_id)
    assert intent_before["state"] == "PENDING", intent_before
    cl_ord_id = str(intent_before["client_order_id"])

    _claim_and_process(ctx, order_id)

    intent_open = _intent_for_order(ctx, order_id)
    assert intent_open["state"] == "OPEN", intent_open
    order_submitted = _order(ctx, order_id)
    assert order_submitted["status"] == "SUBMITTED", order_submitted

    _fill_fake_order(ctx, cl_ord_id, contracts, px)
    real_execution.reconcile_real_intents(ctx.conn, limit=200)

    intent_final = _intent_for_order(ctx, order_id)
    assert intent_final["state"] == "FILLED", intent_final
    assert D(str(intent_final["filled_contracts"])) == D(str(int(contracts)))
    order_final = _order(ctx, order_id)
    assert order_final["status"] == "FILLED", order_final


def _java_rest(ctx, method: str, path: str, body: dict | None = None) -> dict:
    url = ctx.java_base_url + path
    response = httpx.request(
        method,
        url,
        json=body,
        headers={"Authorization": f"Bearer {ctx.user_token}"},
        timeout=30,
    )
    print(
        f"[cross-language] {method} {url} -> {response.status_code} "
        f"{_one_line(response.text)}",
        flush=True,
    )
    assert response.status_code == 201, (response.status_code, response.text)
    return response.json()


def _create_rest_close(ctx, quantity: str | None = None) -> tuple[int, dict, dict]:
    positions = _task_position_rows(ctx)
    assert len(positions) == 1, positions
    body: dict = {
        "positionId": int(positions[0]["id"]),
        "direction": str(positions[0]["direction"]),
    }
    if quantity is not None:
        body["quantity"] = str(quantity)
    path = (
        f"/api/v1/paper/accounts/{ctx.account_public_id}"
        f"/positions/{BTC_INSTRUMENT}/close"
    )
    data = _java_rest(ctx, "POST", path, body)
    order_rows = _rows(
        ctx,
        "SELECT * FROM orders WHERE public_id = %s::uuid",
        (str(data["publicId"]),),
    )
    assert len(order_rows) == 1, data
    order = order_rows[0]
    assert order["position_effect"] == "CLOSE", order
    assert order["status"] == "NEW", order
    assert str(order["order_source"]).upper() != "PROTECTION", order
    intent = _intent_for_order(ctx, int(order["id"]))
    assert intent["state"] == "PENDING", intent
    return int(order["id"]), order, intent


def _prepare_entry_position(ctx, *, contracts: int = 10) -> dict:
    # 不 reset 替身（避免 ordId 复用与 order_submit_intents.venue_order_id 唯一索引冲突）；
    # 仅清空交易所持仓视图，保证本场景入场准入的交易所快照干净。
    _set_fake_positions(ctx, 0)
    entry_intent = _intent_for_order(ctx, ctx.entry_order_id)
    assert entry_intent["position_effect"] == "OPEN", entry_intent
    assert entry_intent["state"] == "PENDING", entry_intent

    _submit_and_fill(ctx, ctx.entry_order_id, contracts=contracts, px="100000")
    positions = _task_position_rows(ctx)
    assert len(positions) == 1, positions
    expected_qty = D(int(contracts)) * CONTRACT_VALUE
    assert D(str(positions[0]["quantity"])) == expected_qty, positions[0]
    assert str(positions[0]["direction"]).upper() == "LONG", positions[0]
    # 交易所持仓视图与本地持仓保持一致（真实 Java 平仓/兜底预检会核对）。
    _set_fake_positions(ctx, contracts)
    return positions[0]


def _fail_stop_loss_and_retry_cycles(ctx) -> None:
    """注入止损可重试拒绝，推进前 3 次重试至 RETRY_WAIT（retry_count=3）。"""
    _set_trigger_behavior(ctx, "reject:31")
    for expected_retry in (1, 2, 3):
        counts = _scan_target(ctx)
        assert counts.get("retry_scheduled", 0) >= 1, counts
        current = _protection(ctx)
        assert current["status"] == "RETRY_WAIT", current
        assert int(current["retry_count"]) == expected_retry, current
    legs = _legs(ctx)
    assert len(legs) == 3, legs
    assert all(
        leg["leg_type"] == "STOP_LOSS" and leg["status"] == "REJECTED"
        for leg in legs
    ), legs
    assert [int(leg["attempt_no"]) for leg in legs] == [1, 2, 3], legs


def _assert_no_trigger_orders_pending(ctx) -> None:
    state = _fake_state(ctx)
    assert state["triggerOrders"] == [], state["triggerOrders"]


# ---------------------------------------------------------------------------
# 场景 1：全仓成功 CLOSE_SUBMITTED
# ---------------------------------------------------------------------------


def test_r29_cross_language_fallback_close_submitted(env):
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)
    _assert_no_trigger_orders_pending(ctx)

    counts = _scan_target(ctx)
    assert counts["fallback_requested"] == 1, counts
    assert counts["fallbacks_submitted"] == 1, counts

    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is not None, p
    close_order_id = int(p["fallback_order_id"])
    assert p["fallback_requested_at"] is not None
    assert p["cancel_requested_at"] is not None

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["actor"] == "SYSTEM", action
    assert action["action"] == "FALLBACK_CLOSE", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert action["status"] == "APPLIED", action
    assert action["result"]["applied"] is True, action["result"]
    assert action["result"]["code"] == "CLOSE_SUBMITTED", action["result"]

    outcome_events = _events(ctx, "fallback_dispatch_outcome")
    assert len(outcome_events) == 1, outcome_events
    assert outcome_events[0]["detail"]["applied"] is True
    assert outcome_events[0]["detail"]["code"] == "CLOSE_SUBMITTED"
    assert outcome_events[0]["detail"]["orderPublicId"] == str(
        action["result"]["orderPublicId"]
    )
    assert len(_events(ctx, "fallback_submitted")) == 1  # Java 侧
    assert len(_events(ctx, "retry_exhausted")) == 1

    closes = _non_protection_close_orders(ctx)
    assert len(closes) == 1, closes
    assert int(closes[0]["id"]) == close_order_id
    assert closes[0]["status"] == "NEW", closes[0]
    assert D(str(closes[0]["quantity"])) == D("0.01")
    close_intent = _intent_for_order(ctx, close_order_id)
    assert close_intent["state"] == "PENDING", close_intent
    assert D(str(close_intent["contracts"])) == D("10")

    _submit_and_fill(ctx, close_order_id, contracts=10, px="100000")
    assert _task_position_rows(ctx) == []
    _set_fake_positions(ctx, 0)

    counts2 = _scan_target(ctx)
    assert counts2["closed"] == 1, counts2
    p_final = _protection(ctx)
    assert p_final["status"] == "CLOSED", p_final
    assert p_final["closed_at"] is not None
    assert len(_events(ctx, "fallback_filled")) == 1
    assert len(_events(ctx, "closed")) == 1
    assert len(_events(ctx, "fallback_failed")) == 0
    assert len(_events(ctx, "fallback_retry_scheduled")) == 0

    orders = _task_orders(ctx)
    assert len(orders) == 2, orders  # 入场 + 唯一全平单
    intents = _task_intents(ctx)
    assert len(intents) == 2 and all(i["state"] == "FILLED" for i in intents)
    assert _fills_count(ctx) == 2
    assert len(_action_rows(ctx)) == 1


# ---------------------------------------------------------------------------
# 场景 2：全仓在途 EXISTING_CLOSE
# ---------------------------------------------------------------------------


def test_r29_cross_language_existing_close_full_in_flight(env, monkeypatch):
    """真实 REST 全平单在途 → 真实 Java 返回 EXISTING_CLOSE（不新建第二张全平单）。

    时序说明：重试耗尽与首次自动派发在真实扫描中同轮发生。为让“全平单在途”出现在
    首次成功派发前，这里先指向不可达回环端口让该次派发按真实网络失败保留动作 PENDING
    （fallback_retry_scheduled），再用真实 REST 下全平单（置保护撤腿闩锁且订单在途），
    恢复真实 Java 地址后再次派发得到 EXISTING_CLOSE。Java 侧动作行回放同一幂等键。
    """
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)

    closed_port = _reserve_closed_port(ctx)
    monkeypatch.setenv(
        "TRADEPULSE_RISK_API_BASE_URL", f"http://127.0.0.1:{closed_port}"
    )
    counts4 = _scan_target(ctx)
    assert counts4.get("fallback_unavailable") == 1, counts4
    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is None
    actions = _action_rows(ctx)
    assert len(actions) == 1 and actions[0]["status"] == "PENDING", actions
    assert len(_events(ctx, "fallback_retry_scheduled")) == 1

    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", ctx.java_base_url)

    rest_order_id, rest_order, _rest_intent = _create_rest_close(ctx, quantity=None)
    assert D(str(rest_order["quantity"])) == D("0.01")
    p = _protection(ctx)
    assert p["cancel_requested_at"] is not None, p  # 真实 REST 全平置闩锁

    counts5 = _scan_target(ctx)
    assert counts5.get("fallbacks_submitted", 0) == 1, counts5
    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert int(p["fallback_order_id"]) == rest_order_id, p

    action = _action_rows(ctx)[0]
    assert action["status"] == "APPLIED", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert action["result"]["applied"] is True, action["result"]
    assert action["result"]["code"] == "EXISTING_CLOSE", action["result"]
    outcome = _events(ctx, "fallback_dispatch_outcome")
    assert len(outcome) == 1, outcome
    assert outcome[0]["detail"]["applied"] is True
    assert outcome[0]["detail"]["code"] == "EXISTING_CLOSE"
    assert outcome[0]["detail"]["ordersId"] == rest_order_id
    assert len(_events(ctx, "fallback_existing_close")) == 1  # Java 侧
    assert len(_events(ctx, "fallback_submitted")) == 0
    assert len(_events(ctx, "fallback_failed")) == 0

    closes = _non_protection_close_orders(ctx)
    assert len(closes) == 1, closes  # 未新建第二张全平单
    assert int(closes[0]["id"]) == rest_order_id

    _submit_and_fill(ctx, rest_order_id, contracts=10, px="100000")
    assert _task_position_rows(ctx) == []
    _set_fake_positions(ctx, 0)

    counts6 = _scan_target(ctx)
    assert counts6["closed"] == 1, counts6
    p_final = _protection(ctx)
    assert p_final["status"] == "CLOSED", p_final
    assert len(_events(ctx, "fallback_filled")) == 1
    assert len(_events(ctx, "closed")) == 1
    orders = _task_orders(ctx)
    assert len(orders) == 2, orders
    intents = _task_intents(ctx)
    assert len(intents) == 2 and all(i["state"] == "FILLED" for i in intents)
    assert _fills_count(ctx) == 2


# ---------------------------------------------------------------------------
# 场景 3：部分平仓在途 PARTIAL_CLOSE_IN_FLIGHT → 补发 CLOSE_SUBMITTED
# ---------------------------------------------------------------------------


def test_r29_cross_language_partial_close_in_flight_then_submitted(env):
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)

    partial_order_id, partial_order, partial_intent = _create_rest_close(
        ctx, quantity="0.002"
    )
    assert D(str(partial_order["quantity"])) == D("0.002")
    assert D(str(partial_intent["contracts"])) == D("2")
    p = _protection(ctx)
    assert p["cancel_requested_at"] is None, p  # 部分平仓不置撤腿闩锁

    counts4 = _scan_target(ctx)
    assert counts4.get("fallback_retry_scheduled", 0) == 1, counts4
    assert counts4.get("fallbacks_submitted", 0) == 0, counts4
    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is None

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["status"] == "PENDING", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert int(action["result"]["attempts"]) == 1
    assert action["result"]["lastCode"] == "PARTIAL_CLOSE_IN_FLIGHT", action["result"]
    assert action["result"]["lastRetryable"] is True, action["result"]

    retry_events = _events(ctx, "fallback_retry_scheduled")
    assert len(retry_events) == 1, retry_events
    assert retry_events[0]["detail"]["code"] == "PARTIAL_CLOSE_IN_FLIGHT"
    assert retry_events[0]["detail"]["retryable"] is True
    assert len(_events(ctx, "fallback_submitted")) == 0  # Java 可重试冲突零持久化
    assert len(_events(ctx, "fallback_failed")) == 0
    closes = _non_protection_close_orders(ctx)
    assert [int(o["id"]) for o in closes] == [partial_order_id]

    # 推进部分平仓成交：持仓 0.01 → 0.008
    _submit_and_fill(ctx, partial_order_id, contracts=2, px="100000")
    positions = _task_position_rows(ctx)
    assert len(positions) == 1, positions
    assert D(str(positions[0]["quantity"])) == D("0.008"), positions[0]
    _set_fake_positions(ctx, 8)

    # 再次派发：为剩余 0.008（8 张）新建唯一全平单
    counts5 = _scan_target(ctx)
    assert counts5.get("fallbacks_submitted", 0) == 1, counts5
    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is not None, p
    full_order_id = int(p["fallback_order_id"])
    assert full_order_id != partial_order_id
    full_order = _order(ctx, full_order_id)
    assert D(str(full_order["quantity"])) == D("0.008"), full_order
    assert full_order["status"] == "NEW", full_order
    full_intent = _intent_for_order(ctx, full_order_id)
    assert full_intent["state"] == "PENDING", full_intent
    assert D(str(full_intent["contracts"])) == D("8"), full_intent

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["status"] == "APPLIED", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert action["result"]["applied"] is True, action["result"]
    assert action["result"]["code"] == "CLOSE_SUBMITTED", action["result"]
    outcome = _events(ctx, "fallback_dispatch_outcome")
    assert len(outcome) == 1, outcome
    assert outcome[0]["detail"]["applied"] is True
    assert outcome[0]["detail"]["code"] == "CLOSE_SUBMITTED"
    assert outcome[0]["detail"]["ordersId"] == full_order_id
    assert len(_events(ctx, "fallback_submitted")) == 1

    closes = _non_protection_close_orders(ctx)
    assert len(closes) == 2, closes  # 部分 0.002 + 全平剩余 0.008
    full_closes = [o for o in closes if D(str(o["quantity"])) == D("0.008")]
    assert len(full_closes) == 1, closes
    assert int(full_closes[0]["id"]) == full_order_id
    assert int(_action_rows(ctx)[0]["id"]) == int(action["id"])

    _submit_and_fill(ctx, full_order_id, contracts=8, px="100000")
    assert _task_position_rows(ctx) == []
    _set_fake_positions(ctx, 0)

    counts6 = _scan_target(ctx)
    assert counts6["closed"] == 1, counts6
    p_final = _protection(ctx)
    assert p_final["status"] == "CLOSED", p_final
    assert len(_events(ctx, "fallback_filled")) == 1
    assert len(_events(ctx, "closed")) == 1
    assert len(_events(ctx, "fallback_failed")) == 0
    orders = _task_orders(ctx)
    assert len(orders) == 3, orders  # 入场 + 部分平仓 + 唯一全平单
    intents = _task_intents(ctx)
    assert len(intents) == 3 and all(i["state"] == "FILLED" for i in intents)
    assert _fills_count(ctx) == 3
    assert len(_action_rows(ctx)) == 1


# ---------------------------------------------------------------------------
# 场景 4：PENDING 期间持仓经另一条真实路径归零 → NO_POSITION
# ---------------------------------------------------------------------------


def test_r29_cross_language_no_position(env, monkeypatch):
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)

    closed_port = _reserve_closed_port(ctx)
    monkeypatch.setenv(
        "TRADEPULSE_RISK_API_BASE_URL", f"http://127.0.0.1:{closed_port}"
    )
    counts4 = _scan_target(ctx)
    assert counts4.get("fallback_unavailable") == 1, counts4
    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is None
    actions = _action_rows(ctx)
    assert len(actions) == 1 and actions[0]["status"] == "PENDING", actions
    assert len(_events(ctx, "fallback_retry_scheduled")) == 1

    monkeypatch.setenv("TRADEPULSE_RISK_API_BASE_URL", ctx.java_base_url)

    # 另一条真实路径（真实 REST 全平 + 提交器成交 + 对账）把本地持仓归零。
    rest_order_id, _rest_order, _rest_intent = _create_rest_close(ctx, quantity=None)
    _submit_and_fill(ctx, rest_order_id, contracts=10, px="100000")
    assert _task_position_rows(ctx) == []
    _set_fake_positions(ctx, 0)

    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert _action_rows(ctx)[0]["status"] == "PENDING"

    # 扫描入口在本地零持仓时会直接收尾，因此直接调用生产派发函数向真实 Java 发起
    # 本次 HTTP（真实 Java 返回 200 + NO_POSITION）；随后再由真实扫描收敛 CLOSED。
    counts = protection._empty_counts()
    protection._dispatch_fallback_action(
        ctx.conn,
        int(ctx.protection_id),
        now=datetime.now(timezone.utc),
        counts=counts,
    )

    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p  # NO_POSITION 不改保护状态
    assert p["fallback_order_id"] is None, p

    action = _action_rows(ctx)[0]
    assert action["status"] == "REJECTED", action
    assert action["error_code"] == "NO_POSITION", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert action["result"]["applied"] is False, action["result"]
    assert action["result"]["code"] == "NO_POSITION", action["result"]
    assert action["applied_at"] is None, action

    outcome = _events(ctx, "fallback_dispatch_outcome")
    assert len(outcome) == 1, outcome
    assert outcome[0]["detail"]["applied"] is False
    assert outcome[0]["detail"]["code"] == "NO_POSITION"
    assert outcome[0]["detail"]["localPosition"] == "0"
    assert len(_events(ctx, "fallback_no_position")) == 1  # Java 侧
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "fallback_submitted")) == 0

    counts2 = _scan_target(ctx)
    assert counts2["closed"] == 1, counts2
    p_final = _protection(ctx)
    assert p_final["status"] == "CLOSED", p_final
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "closed")) == 1
    orders = _task_orders(ctx)
    assert len(orders) == 2, orders  # 入场 + 真实 REST 全平，无兜底新单
    assert len(_action_rows(ctx)) == 1


# ---------------------------------------------------------------------------
# 场景 5：明确失败（无现价 MARK_PRICE_UNAVAILABLE）
# ---------------------------------------------------------------------------


def test_r29_cross_language_definitive_failure(env):
    ctx = env
    phase = os.environ.get("R29_PHASE", "full").strip().lower()
    assert phase in ("prepare", "dispatch"), phase

    if phase == "prepare":
        _prepare_entry_position(ctx, contracts=10)
        _fail_stop_loss_and_retry_cycles(ctx)
        p = _protection(ctx)
        assert p["status"] == "RETRY_WAIT" and int(p["retry_count"]) == 3, p
        assert _task_position_rows(ctx), "position must remain open for dispatch phase"
        state = _fake_state(ctx)
        assert state["positions"] == [
            {"instId": DEEPCOIN_INST, "pos": "10", "posSide": "long"}
        ], state["positions"]
        return

    # dispatch 阶段：JUnit 已清除 BTC K 线；保护仍为 RETRY_WAIT(retry_count=3)。
    p = _protection(ctx)
    assert p["status"] == "RETRY_WAIT" and int(p["retry_count"]) == 3, p
    positions = _task_position_rows(ctx)
    assert len(positions) == 1
    assert D(str(positions[0]["quantity"])) == D("0.01")
    state = _fake_state(ctx)
    assert state["positions"] == [
        {"instId": DEEPCOIN_INST, "pos": "10", "posSide": "long"}
    ], state["positions"]

    counts = _scan_target(ctx)
    assert counts.get("fallback_failed", 0) == 1, counts

    p = _protection(ctx)
    assert p["status"] == "MANUAL_REVIEW", p
    assert p["last_error"] == "FALLBACK_REJECTED", p
    assert "MARK_PRICE_UNAVAILABLE" in str(p["last_detail"]), p
    assert p["fallback_order_id"] is None, p

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["status"] == "FAILED", action
    assert action["error_code"] == "MARK_PRICE_UNAVAILABLE", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert action["result"]["applied"] is False, action["result"]
    assert action["result"]["code"] == "MARK_PRICE_UNAVAILABLE", action["result"]

    assert len(_events(ctx, "fallback_failed")) == 1  # Java 侧
    outcome = _events(ctx, "fallback_dispatch_outcome")
    assert len(outcome) == 1, outcome
    assert outcome[0]["detail"]["applied"] is False
    assert outcome[0]["detail"]["code"] == "MARK_PRICE_UNAVAILABLE"
    assert len(_events(ctx, "fallback_retry_scheduled")) == 0
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "fallback_submitted")) == 0

    orders = _task_orders(ctx)
    assert len(orders) == 1, orders  # 仅入场单，无平仓单
    intents = _task_intents(ctx)
    assert len(intents) == 1 and intents[0]["state"] == "FILLED"

    # 再次扫描：明确失败不重试
    _scan_target(ctx)
    assert len(_action_rows(ctx)) == 1
    assert _action_rows(ctx)[0]["status"] == "FAILED"
    assert len(_events(ctx, "fallback_dispatch_outcome")) == 1
    assert len(_events(ctx, "fallback_failed")) == 1
    assert len(_events(ctx, "fallback_retry_scheduled")) == 0


# ---------------------------------------------------------------------------
# 场景 6：内部接口不可达
# ---------------------------------------------------------------------------


def test_r29_cross_language_unreachable(env, monkeypatch):
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)

    closed_port = _reserve_closed_port(ctx)
    monkeypatch.setenv(
        "TRADEPULSE_RISK_API_BASE_URL", f"http://127.0.0.1:{closed_port}"
    )
    counts = _scan_target(ctx)
    assert counts.get("fallback_unavailable") == 1, counts
    assert counts.get("fallbacks_submitted", 0) == 0, counts

    p = _protection(ctx)
    assert p["status"] == "FALLBACK_CLOSE", p
    assert p["fallback_order_id"] is None, p

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["status"] == "PENDING", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert int(action["result"]["attempts"]) == 1, action["result"]
    assert "ConnectError" in str(action["result"]["lastError"]), action["result"]
    assert action["result"]["nextRetryAt"], action["result"]

    retry_events = _events(ctx, "fallback_retry_scheduled")
    assert len(retry_events) == 1, retry_events
    assert retry_events[0]["detail"]["unavailable"] is True
    assert retry_events[0]["detail"]["retryable"] is False
    assert "ConnectError" in str(retry_events[0]["detail"]["reason"])
    assert len(_events(ctx, "fallback_dispatch_outcome")) == 0
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "fallback_submitted")) == 0
    assert len(_events(ctx, "fallback_failed")) == 0

    orders = _task_orders(ctx)
    assert len(orders) == 1, orders  # 未建全平单
    intents = _task_intents(ctx)
    assert len(intents) == 1 and intents[0]["state"] == "FILLED"
    positions = _task_position_rows(ctx)
    assert len(positions) == 1
    assert D(str(positions[0]["quantity"])) == D("0.01")
    assert len(_legs(ctx)) == 4


# ---------------------------------------------------------------------------
# 场景 7：内部令牌错误（401/403 永久失败）
# ---------------------------------------------------------------------------


def test_r29_cross_language_wrong_token(env, monkeypatch):
    ctx = env
    _prepare_entry_position(ctx, contracts=10)
    _fail_stop_loss_and_retry_cycles(ctx)

    monkeypatch.setenv("TRADEPULSE_INTERNAL_TOKEN", "r29-wrong-internal-token")
    counts = _scan_target(ctx)
    assert counts.get("fallback_dispatch_failed", 0) == 1, counts
    assert counts.get("fallbacks_submitted", 0) == 0, counts

    p = _protection(ctx)
    assert p["status"] == "MANUAL_REVIEW", p
    assert p["last_error"] == "FALLBACK_REJECTED", p
    assert p["fallback_order_id"] is None, p

    actions = _action_rows(ctx)
    assert len(actions) == 1, actions
    action = actions[0]
    assert action["status"] == "FAILED", action
    assert action["idempotency_key"] == "auto-fallback-1", action
    assert action["error_code"] in ("UNAUTHORIZED", "HTTP_401"), action
    assert action["result"]["applied"] is False, action["result"]
    assert action["result"]["code"] in ("UNAUTHORIZED", "HTTP_401"), action["result"]

    failed_events = _events(ctx, "fallback_dispatch_failed")
    assert len(failed_events) == 1, failed_events
    assert failed_events[0]["detail"]["httpStatus"] == 401
    assert failed_events[0]["detail"]["code"] in ("UNAUTHORIZED", "HTTP_401")
    assert len(_events(ctx, "naked_alert")) == 1
    assert len(_events(ctx, "fallback_retry_scheduled")) == 0
    assert len(_events(ctx, "fallback_filled")) == 0
    assert len(_events(ctx, "fallback_submitted")) == 0
    assert len(_events(ctx, "fallback_failed")) == 0  # Java 未进入业务处理

    orders = _task_orders(ctx)
    assert len(orders) == 1, orders  # 未建全平单
    intents = _task_intents(ctx)
    assert len(intents) == 1 and intents[0]["state"] == "FILLED"
    positions = _task_position_rows(ctx)
    assert len(positions) == 1
    assert D(str(positions[0]["quantity"])) == D("0.01")

    # 再次扫描不得重试永久失败
    _scan_target(ctx)
    assert len(_action_rows(ctx)) == 1
    assert _action_rows(ctx)[0]["status"] == "FAILED"
    assert len(_events(ctx, "fallback_dispatch_failed")) == 1
    assert len(_events(ctx, "fallback_retry_scheduled")) == 0
