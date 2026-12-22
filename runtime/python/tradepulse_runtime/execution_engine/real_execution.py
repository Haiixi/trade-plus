"""真实执行（Deepcoin USDT 永续）提交路径与只读对账恢复。

第 20 轮（AC-6）与第 23 轮（R23-2）：
- 提交：意图必须存在且为 PENDING；先问 Java 准入，再跑 Python 本地守卫与张数
  复核；consume 通过后先在同一事务提交 ``orders.status='SUBMITTED'`` 与
  ``submit_prepared_at``（本地准备），再新事务 CAS ``submit_started_at`` 并把意图
  置 ``UNKNOWN``（外部 POST 可能已开始），成功后才发**唯一一次**下单请求。
  Accepted / Rejected / Unknown 三种落库；永不自动重发。
- SENDING 区分两种含义：``submit_started_at`` 为空且已准备超过 60 秒 → 可证明
  未发送，本地收敛 ``REJECTED/SUBMIT_NOT_STARTED``；旧版/已开始 SENDING 保持
  60 秒超时 → ``UNKNOWN/SENDING_TIMEOUT``。``UNKNOWN`` 只读恢复并按
  ``list_pending -> list_fills(begin=created_at) -> list_history`` 分页/预算续扫，
  成交按唯一叶子窗口及 ``tradeId`` 计量；超过
  ``TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC``（默认 3600 秒）无法判定则转入
  确定性人工终态 ``MANUAL_REVIEW``（不再自动扫描，须调用
  ``resolve_manual_review_intent`` 以 ``not_submitted`` 或 ``bind`` 闭环）。
- 对账：终态先入账再写；撤单只发一次（``CANCEL_PENDING -> CANCEL_SENDING`` CAS）。
  任何读失败不改变状态。

环境变量：
- ``TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED``（空/false=关）
- ``TRADEPULSE_DEEPCOIN_BASE_URL``（默认 ``https://api.deepcoin.com``）
- 写发送条件 = 武装开 且（基址主机为回环 或 显式 ``TRADEPULSE_ALLOW_MAINNET``），
  否则 ``DEEPCOIN_SUBMIT_DISABLED`` 且零外写；只读查询/对账不受开关影响。
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
import psycopg

from tradepulse_runtime.execution_engine import (
    admission_api,
    db,
    deepcoin,
    live_broker,
    secrets_crypto,
)

logger = logging.getLogger(__name__)

ARMED_ENV_VAR = "TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED"
BASE_URL_ENV_VAR = deepcoin.BASE_URL_ENV_VAR
# 单次 HTTP 请求超时（测试可替换为短超时验证 Unknown）。
HTTP_TIMEOUT_SEC = 5.0
SENDING_TIMEOUT_SEC = 60.0
UNKNOWN_RETRY_BACKOFF_SEC = (5, 15, 60, 300, 900, 3600)
MAX_UNKNOWN_BACKOFF_SEC = 3600
# 每个 UNKNOWN 意图每轮最多发出的只读页请求数（可续扫，预算用完保存游标）。
UNKNOWN_SCAN_PAGE_BUDGET_DEFAULT = 4
UNKNOWN_SCAN_PAGE_BUDGET_ENV_VAR = "TRADEPULSE_UNKNOWN_SCAN_PAGE_BUDGET"
# 每轮 reconcile 最多处理的意图数（轮转起点避免靠后意图被饿死）。
RECONCILE_INTENT_LIMIT_DEFAULT = 20
RECONCILE_INTENT_LIMIT_ENV_VAR = "TRADEPULSE_REAL_RECONCILE_INTENT_LIMIT"
# 每轮 reconcile 时间预算（秒）：开始下一个意图前超出即停止本轮，不打断正在
# 处理的意图，避免已绑定意图的多次只读请求长期占用 worker 而饿死领单/平仓。
RECONCILE_TIME_BUDGET_SEC_DEFAULT = 10.0
RECONCILE_TIME_BUDGET_SEC_ENV_VAR = "TRADEPULSE_REAL_RECONCILE_TIME_BUDGET_SEC"
# UNKNOWN 超过该期限仍无法判定（读失败/无匹配等）→ 确定性人工处置终态
# MANUAL_REVIEW，不再无限自动扫描。默认 3600 秒。
UNKNOWN_MANUAL_REVIEW_AFTER_SEC_DEFAULT = 3600.0
UNKNOWN_MANUAL_REVIEW_AFTER_SEC_ENV_VAR = "TRADEPULSE_UNKNOWN_MANUAL_REVIEW_AFTER_SEC"
EXCHANGE_EQUITY_DROP_TOLERANCE = Decimal("0.005")
_MISSING = object()
_reconcile_cursor_id: int = 0

TERMINAL_STATES = frozenset({"FILLED", "CANCELED", "REJECTED"})
NON_TERMINAL_STATES = frozenset(
    {
        "PENDING",
        "SENDING",
        "UNKNOWN",
        "MANUAL_REVIEW",
        "OPEN",
        "PARTIAL",
        "CANCEL_PENDING",
        "CANCEL_SENDING",
        "BOOKING_HELD",
    }
)
RECOGNIZED_ORDER_STATES = frozenset({"live", "partially_filled", "filled", "canceled"})

_ORDER_STATUS_BY_INTENT = {
    "PENDING": "NEW",
    "SENDING": "SUBMITTED",
    "UNKNOWN": "SUBMITTED",
    "MANUAL_REVIEW": "SUBMITTED",
    "OPEN": "SUBMITTED",
    "PARTIAL": "SUBMITTED",
    "CANCEL_PENDING": "SUBMITTED",
    "CANCEL_SENDING": "SUBMITTED",
    "BOOKING_HELD": "SUBMITTED",
    "FILLED": "FILLED",
    "CANCELED": "CANCELLED",
    "REJECTED": "REJECTED",
}


# ---------------------------------------------------------------------------
# 环境开关与基址
# ---------------------------------------------------------------------------


def _truthy(raw: str | None) -> bool:
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def real_submit_armed() -> bool:
    return _truthy(os.environ.get(ARMED_ENV_VAR))


def allow_mainnet() -> bool:
    return live_broker.allow_mainnet()


def deepcoin_base_url() -> str:
    raw = os.environ.get(BASE_URL_ENV_VAR, "").strip()
    return (raw or deepcoin.DEFAULT_BASE_URL).rstrip("/")


def send_allowed() -> bool:
    """真实下单/撤单外部写请求的唯一判定（默认关闭）。"""
    if not real_submit_armed():
        return False
    return deepcoin.is_loopback_url(deepcoin_base_url()) or allow_mainnet()


# ---------------------------------------------------------------------------
# 凭据与客户端
# ---------------------------------------------------------------------------


def _load_creds_for_intent(conn: Any, intent: dict[str, Any]) -> deepcoin.DeepcoinCredentials | None:
    connection_id = intent.get("connection_id")
    if connection_id is None:
        return None
    row = db.load_connection_secret(conn, int(connection_id))
    if row is None:
        return None
    if str(row.get("venue") or "").upper() != "DEEPCOIN":
        return None
    try:
        api_key = secrets_crypto.open(str(row["api_key_enc"]))
        api_secret = secrets_crypto.open(str(row["api_secret_enc"]))
        enc_pass = row.get("passphrase_enc")
        passphrase = secrets_crypto.open(str(enc_pass)) if enc_pass else ""
    except (secrets_crypto.CryptoError, TypeError, ValueError):
        return None
    if not api_key or not api_secret or not passphrase:
        return None
    return deepcoin.DeepcoinCredentials(api_key, api_secret, passphrase)


def _make_deepcoin_client(
    http_client: httpx.Client, creds: deepcoin.DeepcoinCredentials
) -> deepcoin.DeepcoinClient:
    return deepcoin.DeepcoinClient(
        http_client, base_url=deepcoin_base_url(), creds=creds
    )


def _client_for_intent(
    conn: Any, intent: dict[str, Any], http_client: httpx.Client | None
) -> tuple[deepcoin.DeepcoinClient | None, httpx.Client | None]:
    creds = _load_creds_for_intent(conn, intent)
    if creds is None:
        return None, None
    if http_client is not None:
        return _make_deepcoin_client(http_client, creds), None
    owned = httpx.Client(timeout=HTTP_TIMEOUT_SEC)
    return _make_deepcoin_client(owned, creds), owned


def _close_quietly(http_client: httpx.Client | None) -> None:
    if http_client is None:
        return
    try:
        http_client.close()
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------
# 提交路径
# ---------------------------------------------------------------------------


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        import json

        try:
            parsed = json.loads(value)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _reject_real_intent(
    conn: Any,
    order_id: int,
    intent_id: int,
    order_reason: str,
    *,
    intent_reason: str | None = None,
    detail: str | None = None,
) -> bool:
    """原子拒绝：先 CAS 意图 PENDING -> REJECTED，影响 1 行才写订单并提交。

    Java consume 在同一意图行锁上串行：若其已提交 SENDING，则本 CAS 在锁上
    等待后影响 0 行并回滚；调用方绝不在这种情况下把订单写成 REJECTED。
    """
    changed = db.update_submit_intent(
        conn,
        intent_id,
        state="REJECTED",
        last_reason=(intent_reason or order_reason)[:64],
        last_detail=(detail or "")[:4000] or None,
        expected_state="PENDING",
    )
    if not changed:
        conn.rollback()
        return False
    db.reject_order(conn, order_id, order_reason)
    conn.commit()
    logger.info("order %s REJECTED: %s", order_id, order_reason)
    return True


def _converge_consumed_not_sent(
    conn: Any,
    order_id: int,
    intent_id: int,
    reason: str,
    *,
    detail: str | None = None,
) -> bool:
    """本地收敛：permit 已消费但从未发送（订单仍 NEW），订单与意图一起 REJECTED。"""
    changed = db.reject_unsent_sending_intent(conn, intent_id, reason, detail)
    if not changed:
        conn.rollback()
        logger.info(
            "order %s local convergence skipped: intent not SENDING/unsent",
            order_id,
        )
        return False
    db.reject_order(conn, order_id, reason)
    conn.commit()
    logger.info(
        "order %s REJECTED: %s (permit consumed but never sent; converged locally)",
        order_id,
        reason,
    )
    return True


def _converge_if_consumed_sending(
    conn: Any,
    order_id: int,
    intent_id: int,
    *,
    detail: str | None = None,
) -> bool:
    """原子拒绝 CAS 0 行后重读意图：已消费 SENDING 则本地收敛，否则回滚。"""
    fresh = db.load_submit_intent_by_id(conn, intent_id)
    if _is_consumed_sending(fresh):
        return _converge_consumed_not_sent(
            conn,
            order_id,
            intent_id,
            "PERMIT_CONSUMED_NOT_SENT",
            detail=detail,
        )
    conn.rollback()
    return False


def _reject_or_converge(
    conn: Any,
    order_id: int,
    intent_id: int,
    order_reason: str,
    *,
    intent_reason: str | None = None,
    detail: str | None = None,
) -> None:
    if _reject_real_intent(
        conn,
        order_id,
        intent_id,
        order_reason,
        intent_reason=intent_reason,
        detail=detail,
    ):
        return
    _converge_if_consumed_sending(conn, order_id, intent_id, detail=detail)


# ---------------------------------------------------------------------------
# 发单前本地许可健全性复核与交易所快照容差（全门禁由 Java consume 原子完成）
# ---------------------------------------------------------------------------


class _GateMismatch(Exception):
    def __init__(self, code: str, detail: str | None = None):
        self.code = code
        self.detail = detail or code
        super().__init__(self.detail)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _now_micros() -> int:
    return int(_now_utc().timestamp() * 1_000_000)


def _ts_micros(value: Any) -> int | None:
    """把 datetime / ISO 字符串 / epoch(micros|ms|s) 统一转为 UTC 微秒。"""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("invalid timestamp")
    if isinstance(value, datetime):
        moment = value
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return int(moment.astimezone(timezone.utc).timestamp() * 1_000_000)
    if isinstance(value, (int, float)):
        number = float(value)
        if number != number:  # NaN
            raise ValueError("invalid timestamp")
        magnitude = abs(number)
        if magnitude >= 1e14:
            return int(number)
        if magnitude >= 1e11:
            return int(number * 1000)
        return int(number * 1_000_000)
    if isinstance(value, str):
        text = value.strip()
        if text.lstrip("-").isdigit():
            return _ts_micros(int(text))
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as ex:
            raise ValueError("invalid timestamp") from ex
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.astimezone(timezone.utc).timestamp() * 1_000_000)
    raise ValueError("invalid timestamp")


def _gate_get(obj: Any, *names: str, default: Any = _MISSING) -> Any:
    if isinstance(obj, dict):
        for name in names:
            if name in obj:
                return obj[name]
    return default


def _gate_decimal(value: Any, code: str = "GATE_SNAPSHOT_INVALID") -> Decimal:
    if value is None or isinstance(value, bool) or value is _MISSING:
        raise _GateMismatch(code, "invalid decimal")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as ex:
        raise _GateMismatch(code, "invalid decimal") from ex
    if not dec.is_finite():
        raise _GateMismatch(code, "invalid decimal")
    return dec


def _normalize_side(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in ("long", "short"):
        return text
    if text == "buy":
        return "long"  # only used if exchange returns side instead of posSide
    if text == "sell":
        return "short"
    return text


def _normalize_exchange_positions(rows: Any) -> list[tuple[str, str, Decimal]]:
    if rows is None:
        return []
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        raise _GateMismatch("EXCHANGE_STATE_UNAVAILABLE", "positions data malformed")
    out: list[tuple[str, str, Decimal]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise _GateMismatch("EXCHANGE_STATE_UNAVAILABLE", "position row malformed")
        inst_id = _gate_get(row, "instId", "inst_id", "instrumentId", "instrument_id")
        pos_side_raw = _gate_get(row, "posSide", "pos_side", "direction")
        contracts_raw = _gate_get(row, "contracts", "pos", "size", "quantity")
        if inst_id is _MISSING or pos_side_raw is _MISSING or contracts_raw is _MISSING:
            raise _GateMismatch("EXCHANGE_STATE_UNAVAILABLE", "position row fields missing")
        try:
            contracts = Decimal(str(contracts_raw).strip())
        except (InvalidOperation, ValueError) as ex:
            raise _GateMismatch(
                "EXCHANGE_STATE_UNAVAILABLE", "position contracts invalid"
            ) from ex
        if not contracts.is_finite():
            raise _GateMismatch("EXCHANGE_STATE_UNAVAILABLE", "position contracts invalid")
        if contracts == 0:
            continue
        contracts = abs(contracts)
        pos_side = _normalize_side(pos_side_raw)
        if pos_side not in ("long", "short"):
            raise _GateMismatch("EXCHANGE_STATE_UNAVAILABLE", "position side invalid")
        out.append((str(inst_id).strip(), pos_side, contracts))
    out.sort()
    return out


def _normalize_pending_ids(rows: Any, *, code: str) -> set[str]:
    if rows is None:
        return set()
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        raise _GateMismatch(code, "pending orders data malformed")
    ids: set[str] = set()
    for row in rows:
        if isinstance(row, str):
            cl = row.strip()
        elif isinstance(row, dict):
            cl_raw = _gate_get(row, "clOrdId", "cl_ord_id", "clientOrderId", "client_order_id")
            cl = "" if cl_raw is _MISSING or cl_raw is None else str(cl_raw).strip()
        else:
            raise _GateMismatch(code, "pending order row malformed")
        if not cl:
            raise _GateMismatch(code, "pending order clOrdId missing")
        ids.add(cl)
    return ids


def _read_outcome_data(outcome: Any, *, code: str) -> Any:
    if isinstance(outcome, deepcoin.ReadFailed):
        raise _GateMismatch("EXCHANGE_STATE_UNAVAILABLE", f"read failed: {outcome.reason}")
    if isinstance(outcome, deepcoin.ReadResult):
        return outcome.data
    if isinstance(outcome, (list, dict)):
        return outcome
    raise _GateMismatch(code, "exchange read outcome invalid")


def _verify_exchange_snapshot(
    client: Any,
    snapshot: dict[str, Any],
    intent: dict[str, Any],
) -> None:
    snap_exchange = _gate_get(snapshot, "exchange", default=_MISSING)
    if not isinstance(snap_exchange, dict):
        raise _GateMismatch("EXCHANGE_STATE_UNAVAILABLE", "gate.exchange missing")
    snap_equity_raw = _gate_get(snap_exchange, "equity", default=_MISSING)
    snap_avail_raw = _gate_get(
        snap_exchange, "available", "availBal", "avail_bal", default=_MISSING
    )
    if snap_equity_raw is _MISSING or snap_avail_raw is _MISSING:
        raise _GateMismatch("EXCHANGE_STATE_UNAVAILABLE", "gate.exchange balance missing")
    snap_equity = _gate_decimal(snap_equity_raw, "EXCHANGE_STATE_UNAVAILABLE")
    snap_avail = _gate_decimal(snap_avail_raw, "EXCHANGE_STATE_UNAVAILABLE")
    snap_positions_raw = _gate_get(snap_exchange, "positions", default=_MISSING)
    snap_pending_raw = _gate_get(
        snap_exchange, "pendingOrders", "pending_orders", default=_MISSING
    )
    if snap_positions_raw is _MISSING or snap_pending_raw is _MISSING:
        raise _GateMismatch("EXCHANGE_STATE_UNAVAILABLE", "gate.exchange snapshot incomplete")
    snap_positions = _normalize_exchange_positions(snap_positions_raw)
    snap_pending = _normalize_pending_ids(
        snap_pending_raw, code="EXCHANGE_STATE_UNAVAILABLE"
    )

    try:
        balances = _read_outcome_data(
            client.get_balances(), code="EXCHANGE_STATE_UNAVAILABLE"
        )
    except _GateMismatch:
        raise
    except Exception as ex:  # noqa: BLE001 - fail closed
        raise _GateMismatch(
            "EXCHANGE_STATE_UNAVAILABLE", f"balances read error: {type(ex).__name__}"
        ) from ex
    balance_rows = [balances] if isinstance(balances, dict) else balances
    if not isinstance(balance_rows, list):
        raise _GateMismatch("EXCHANGE_STATE_UNAVAILABLE", "balances data malformed")
    usdt_row = None
    for row in balance_rows:
        if isinstance(row, dict) and str(row.get("ccy") or "").upper() == "USDT":
            usdt_row = row
            break
    if usdt_row is None:
        raise _GateMismatch("EXCHANGE_STATE_UNAVAILABLE", "USDT balance missing")
    live_equity = _gate_decimal(
        _gate_get(usdt_row, "equity", default=_MISSING), "EXCHANGE_STATE_UNAVAILABLE"
    )
    live_avail = _gate_decimal(
        _gate_get(usdt_row, "availBal", "avail_bal", default=_MISSING),
        "EXCHANGE_STATE_UNAVAILABLE",
    )
    # 权益含未实现盈亏、可用含资金费/其他成交，不能与准入快照做精确相等。
    # 只允许权益小幅波动与可用余额未减少：大幅权益下跌、非正权益、非正可用
    # 或可用低于本意图估算保证金时 fail-closed。
    if live_equity <= 0:
        raise _GateMismatch(
            "EXCHANGE_STATE_UNAVAILABLE",
            f"non-positive equity: {live_equity}",
        )
    equity_floor = snap_equity * (
        Decimal("1") - EXCHANGE_EQUITY_DROP_TOLERANCE
    )
    if live_equity < equity_floor:
        raise _GateMismatch(
            "EXCHANGE_STATE_CHANGED",
            f"equity dropped: live={live_equity} snapshot={snap_equity}",
        )
    if live_avail < 0:
        raise _GateMismatch(
            "EXCHANGE_STATE_UNAVAILABLE",
            f"negative available balance: {live_avail}",
        )
    est_raw = intent.get("est_margin")
    est_margin: Decimal | None = None
    if est_raw is not None:
        try:
            est_margin = Decimal(str(est_raw).strip())
        except (InvalidOperation, ValueError) as ex:
            raise _GateMismatch(
                "EXCHANGE_STATE_UNAVAILABLE", "intent est_margin invalid"
            ) from ex
        if not est_margin.is_finite():
            raise _GateMismatch(
                "EXCHANGE_STATE_UNAVAILABLE", "intent est_margin invalid"
            )
    if est_margin is not None and est_margin != 0:
        if live_avail < est_margin:
            raise _GateMismatch(
                "EXCHANGE_STATE_CHANGED",
                f"available below est_margin: avail={live_avail} est={est_margin}",
            )
    else:
        avail_floor = snap_avail * (
            Decimal("1") - EXCHANGE_EQUITY_DROP_TOLERANCE
        )
        if live_avail < avail_floor:
            raise _GateMismatch(
                "EXCHANGE_STATE_CHANGED",
                f"available dropped: live={live_avail} snapshot={snap_avail}",
            )

    try:
        positions_raw = _read_outcome_data(
            client.get_positions(), code="EXCHANGE_STATE_UNAVAILABLE"
        )
        pending_raw = _read_outcome_data(
            client.list_pending(), code="EXCHANGE_STATE_UNAVAILABLE"
        )
    except _GateMismatch:
        raise
    except Exception as ex:  # noqa: BLE001 - fail closed
        raise _GateMismatch(
            "EXCHANGE_STATE_UNAVAILABLE", f"exchange read error: {type(ex).__name__}"
        ) from ex
    live_positions = _normalize_exchange_positions(positions_raw)
    if live_positions != snap_positions:
        raise _GateMismatch("EXCHANGE_STATE_CHANGED", "exchange positions changed")
    live_pending = _normalize_pending_ids(pending_raw, code="EXCHANGE_STATE_UNAVAILABLE")
    if live_pending != snap_pending:
        raise _GateMismatch("EXCHANGE_STATE_CHANGED", "exchange pending orders changed")


def evaluate_local_guards(
    conn: Any, order: dict[str, Any], intent: dict[str, Any]
) -> tuple[str | None, str | None]:
    """Python 本地守卫（与 Java 同场景，任一不过即 REJECTED 且零外写）。"""
    if not send_allowed():
        return "DEEPCOIN_SUBMIT_DISABLED", "real submit disarmed or non-loopback base url"

    connection_id = intent.get("connection_id")
    if connection_id is None:
        return "ROUTE_INVALID", "intent has no connection_id"
    connection = db.load_connection(conn, int(connection_id))
    if connection is None:
        return "ROUTE_INVALID", "connection not found"
    if str(connection.get("venue") or "").upper() != "DEEPCOIN":
        return "ROUTE_INVALID", "connection venue is not DEEPCOIN"
    if str(connection.get("network") or "").upper() != "MAINNET":
        return "ROUTE_INVALID", "connection network is not MAINNET"
    if str(connection.get("status") or "").upper() != "ACTIVE":
        return "ROUTE_INVALID", "connection is not ACTIVE"

    if str(intent.get("venue") or "").upper() != "DEEPCOIN":
        return "ROUTE_MISMATCH", "intent venue is not DEEPCOIN"
    if str(order.get("mode") or "").upper() != "LIVE":
        return "ROUTE_MISMATCH", "order mode is not LIVE"
    order_conn = order.get("connection_id")
    if order_conn is None or int(order_conn) != int(connection_id):
        return "ROUTE_MISMATCH", "order connection_id differs from intent"
    if int(order.get("account_id") or 0) != int(intent.get("account_id") or 0):
        return "ROUTE_MISMATCH", "order account differs from intent"

    direction = str(intent.get("direction") or "").upper()
    effect = str(intent.get("position_effect") or "").upper()
    is_open = effect == "OPEN"

    # 沿用已持久化路由：REAL 订单必须仍属于某个 REAL 交易，且交易绑定的
    # 执行连接与意图一致（开仓/平仓都校验；平仓仍豁免 enabled/TASK_DISABLED）。
    trade_task_id = intent.get("trade_task_id")
    if trade_task_id is None:
        return "ROUTE_MISMATCH", "intent has no trade_task_id"
    task = db.load_trade_task(conn, int(trade_task_id))
    if task is None:
        return "ROUTE_MISMATCH", "trade task not found"
    if str(task.get("execution_channel") or "").upper() != "REAL":
        return "ROUTE_MISMATCH", "trade task execution_channel is not REAL"
    task_conn = task.get("execution_connection_id")
    if task_conn is None or int(task_conn) != int(connection_id):
        return "ROUTE_MISMATCH", "trade task execution_connection_id differs from intent"
    if is_open and (
        not bool(task.get("enabled"))
        or str(task.get("suspended_reason") or "").strip() != ""
        or bool(task.get("archived"))
    ):
        return "TASK_DISABLED", "trade task disabled, paused or archived"

    if is_open:
        conflict = db.real_intent_conflict(
            conn,
            account_id=int(intent.get("account_id") or 0),
            inst_id=str(intent.get("inst_id") or ""),
            trade_task_id=None if trade_task_id is None else int(trade_task_id),
            exclude_intent_id=int(intent["id"]),
        )
        if conflict:
            return conflict, "active or unknown intent conflict"

    if not is_open:
        try:
            base_qty = Decimal(str(intent.get("contracts"))) * Decimal(
                str(intent.get("contract_value"))
            )
        except (InvalidOperation, ValueError, TypeError):
            return "SIZE_MISMATCH", "invalid contracts/contract_value"
        try:
            _, position = db.load_margin_position(
                conn,
                int(intent.get("account_id") or 0),
                str(intent.get("market_instrument_id") or ""),
                intent.get("allocation_id"),
                direction,
                trade_task_id=None if trade_task_id is None else int(trade_task_id),
                for_update=False,
            )
        except Exception as ex:  # noqa: BLE001 - fail closed
            return "POSITION_NOT_OWNED", f"position lookup failed: {type(ex).__name__}"
        if (
            position.quantity <= 0
            or str(position.direction or "").upper() != direction
            or position.quantity < base_qty
        ):
            return (
                "POSITION_NOT_OWNED",
                f"local position qty={position.quantity} required={base_qty}",
            )
    return None, None


def prepare_order_payload(
    intent: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """规格校验 + 张数复核 + 限价取整 + 构造请求体。"""
    try:
        spec = deepcoin.parse_instrument_spec(_as_dict(intent.get("spec_json")))
    except deepcoin.OrderSizeError as ex:
        return None, ex.code, str(ex)

    market_inst = str(intent.get("market_instrument_id") or "")
    intent_inst = str(intent.get("inst_id") or "").strip()
    try:
        deepcoin.resolve_inst_id(market_inst, intent_inst or None)
    except deepcoin.UnsupportedOrderCombo as ex:
        return None, ex.code, str(ex)

    direction = str(intent.get("direction") or "").upper()
    effect = str(intent.get("position_effect") or "").upper()
    combo = deepcoin.ORDER_COMBO_MAP.get((direction, effect))
    if combo is None:
        return None, "ORDER_COMBO_UNSUPPORTED", f"{direction}/{effect}"
    order_type = str(intent.get("order_type") or "").upper()
    if order_type == "MARKET":
        max_sz = spec.max_mkt_sz
    elif order_type == "LIMIT":
        max_sz = spec.max_lmt_sz
    else:
        return None, "ORDER_COMBO_UNSUPPORTED", f"order_type={order_type}"

    try:
        contract_value = Decimal(str(intent.get("contract_value")))
        if contract_value != spec.ct_val:
            return (
                None,
                "SIZE_MISMATCH",
                f"contract_value {contract_value} != spec.ctVal {spec.ct_val}",
            )
        contracts = deepcoin.contracts_from_base_qty(
            intent.get("planned_base_qty"),
            contract_value,
            spec.lot_sz,
            spec.min_sz,
            max_sz,
        )
        intent_contracts = Decimal(str(intent.get("contracts")))
    except deepcoin.OrderSizeError as ex:
        return None, ex.code, str(ex)
    except (InvalidOperation, ValueError, TypeError) as ex:
        return None, "INSTRUMENT_SPEC_INVALID", str(ex)
    if contracts != intent_contracts:
        return (
            None,
            "SIZE_MISMATCH",
            f"contracts {contracts} != intent contracts {intent_contracts}",
        )

    limit_price: Decimal | None = None
    if order_type == "LIMIT":
        raw_limit = intent.get("limit_price")
        if raw_limit is None:
            return None, "PRICE_MISSING", "limit order requires limit_price"
        try:
            limit_price = deepcoin.round_price(raw_limit, spec.tick_sz, combo[0])
        except deepcoin.UnsupportedOrderCombo as ex:
            return None, ex.code, str(ex)
        except ValueError as ex:
            code = "PRICE_MISSING" if str(ex) == "PRICE_MISSING" else "PRICE_INVALID"
            return None, code, str(ex)

    try:
        payload = deepcoin.build_order_payload(
            market_instrument_id=market_inst,
            direction=direction,
            position_effect=effect,
            order_type=order_type,
            contracts=contracts,
            cl_ord_id=str(intent.get("client_order_id") or ""),
            limit_price=limit_price,
        )
    except deepcoin.UnsupportedOrderCombo as ex:
        return None, ex.code, str(ex)
    except ValueError as ex:
        return None, "ORDER_PAYLOAD_INVALID", str(ex)
    return payload, None, None


def _persist_place_result(conn: Any, order_id: int, intent_id: int, result: Any) -> None:
    # 发送前 ``mark_submit_started`` 已把意图 CAS 为 UNKNOWN；迟到结果只允许
    # 在仍为 UNKNOWN 时落库，状态已被其它路径推进则回滚忽略、不覆盖。
    try:
        if isinstance(result, deepcoin.Accepted):
            try:
                changed = db.update_submit_intent(
                    conn,
                    intent_id,
                    state="OPEN",
                    venue_order_id=result.venue_order_id,
                    last_reason=None,
                    last_detail=None,
                    raw_last_response=result.raw,
                    expected_state="UNKNOWN",
                )
                if not changed:
                    conn.rollback()
                    logger.info(
                        "order %s late Accepted ignored: intent no longer UNKNOWN (no binding)",
                        order_id,
                    )
                    return
                db.set_order_venue_binding(
                    conn, order_id, result.venue_order_id, "DEEPCOIN"
                )
                conn.commit()
            except psycopg.errors.UniqueViolation:
                conn.rollback()
                held = db.update_submit_intent(
                    conn,
                    intent_id,
                    state="BOOKING_HELD",
                    last_reason="VENUE_ORDER_ID_CONFLICT",
                    last_detail=(
                        f"venue_order_id={result.venue_order_id} conflicts with another intent"
                    ),
                    raw_last_response=result.raw,
                    expected_state="UNKNOWN",
                )
                if held:
                    conn.commit()
                    logger.warning(
                        "order %s intent %s BOOKING_HELD: venue_order_id conflict",
                        order_id,
                        intent_id,
                    )
                else:
                    conn.rollback()
            return
        if isinstance(result, deepcoin.Rejected):
            order_reason = f"VENUE_REJECTED:{result.code}:{result.msg}"
            changed = db.update_submit_intent(
                conn,
                intent_id,
                state="REJECTED",
                last_reason=f"VENUE_REJECTED:{result.code}"[:64],
                last_detail=str(result.msg)[:4000],
                raw_last_response={
                    "code": result.code,
                    "msg": result.msg,
                    "httpStatus": result.http_status,
                },
                expected_state="UNKNOWN",
            )
            if not changed:
                conn.rollback()
                logger.info(
                    "order %s late Rejected ignored: intent no longer UNKNOWN",
                    order_id,
                )
                return
            db.reject_order(conn, order_id, order_reason)
            conn.commit()
            logger.info("order %s REJECTED: %s", order_id, order_reason)
            return
        reason = result.reason if isinstance(result, deepcoin.Unknown) else "UNKNOWN"
        changed = db.update_submit_intent(
            conn,
            intent_id,
            state="UNKNOWN",
            last_reason=str(reason)[:64],
            last_detail=str(reason)[:4000],
            raw_last_response={
                "unknown_reason": reason,
                "unknown_search_attempted": [],
                "unknown_attempts": 0,
            },
            expected_state="UNKNOWN",
        )
        if not changed:
            conn.rollback()
            logger.info(
                "order %s late Unknown ignored: intent no longer UNKNOWN",
                order_id,
            )
            return
        conn.commit()
        logger.info("order %s UNKNOWN: %s (will not resend)", order_id, reason)
    except Exception:
        conn.rollback()
        raise


def _place_once(
    creds: deepcoin.DeepcoinCredentials,
    payload: dict[str, Any],
    http_client: httpx.Client | None,
) -> Any:
    owned = http_client
    if owned is None:
        owned = httpx.Client(timeout=HTTP_TIMEOUT_SEC)
    try:
        client = _make_deepcoin_client(owned, creds)
        try:
            return client.place_order(payload)
        except Exception as ex:  # noqa: BLE001 - never leave SENDING on unexpected client error
            return deepcoin.Unknown(f"CLIENT_ERROR:{type(ex).__name__}")
    finally:
        if http_client is None:
            _close_quietly(owned)


def _permit_problem(
    fresh: dict[str, Any] | None, token: str
) -> tuple[str, str] | None:
    if fresh is None:
        return "ADMISSION_PERMIT_MISSING", "submit intent missing"
    if str(fresh.get("state") or "").upper() != "PENDING":
        return (
            "ADMISSION_PERMIT_INVALID",
            f"intent state={fresh.get('state')!r} is not PENDING",
        )
    stored_token = str(fresh.get("admission_token") or "")
    if not stored_token:
        return "ADMISSION_PERMIT_MISSING", "intent has no admission_token"
    if not isinstance(token, str) or token != stored_token:
        return "ADMISSION_PERMIT_INVALID", "admission token mismatch"
    if fresh.get("admission_revoked_at") is not None:
        return (
            "ADMISSION_PERMIT_REVOKED",
            f"revoked reason={fresh.get('admission_revoked_reason')!r}",
        )
    if fresh.get("admission_consumed_at") is not None:
        return "ADMISSION_PERMIT_CONSUMED", "admission token already consumed"
    expires_raw = fresh.get("admission_expires_at")
    if expires_raw is None:
        return "ADMISSION_PERMIT_INVALID", "admission_expires_at missing"
    try:
        expires_micros = _ts_micros(expires_raw)
    except ValueError:
        return "ADMISSION_PERMIT_INVALID", "admission_expires_at invalid"
    if expires_micros is None or expires_micros <= _now_micros():
        return "ADMISSION_PERMIT_EXPIRED", "admission permit expired"
    return None


def _is_consumed_sending(
    fresh: dict[str, Any] | None, token: str | None = None
) -> bool:
    if not isinstance(fresh, dict):
        return False
    if str(fresh.get("state") or "").upper() != "SENDING":
        return False
    if fresh.get("admission_consumed_at") is None:
        return False
    if token is not None:
        return str(fresh.get("admission_token") or "") == str(token)
    return True


def _permit_expired(fresh: dict[str, Any] | None) -> bool:
    """发送前复核最新意图行的许可有效期；缺失/非法/已过期均按过期处理。"""
    if not isinstance(fresh, dict):
        return True
    expires_raw = fresh.get("admission_expires_at")
    if expires_raw is None:
        return True
    try:
        expires_micros = _ts_micros(expires_raw)
    except ValueError:
        return True
    return expires_micros is None or expires_micros <= _now_micros()


def process_real_order(
    conn: Any,
    order: dict[str, Any],
    *,
    http_client: httpx.Client | None = None,
) -> None:
    """``engine.process_order`` 对 ``venue == DEEPCOIN`` 的真实路径入口。"""
    order_id = int(order["id"])
    intent = db.load_submit_intent(conn, order_id)
    if intent is None:
        db.reject_order(conn, order_id, "INTENT_MISSING")
        conn.commit()
        logger.info("order %s REJECTED: INTENT_MISSING", order_id)
        return
    intent_id = int(intent["id"])
    state = str(intent.get("state") or "").upper()
    if state != "PENDING":
        if state == "SENDING" and str(order.get("status") or "").upper() == "NEW":
            # 迟到提交但从未发送：认领者发现订单仍 NEW，本地收敛而非留给对账。
            _converge_consumed_not_sent(
                conn,
                order_id,
                intent_id,
                "PERMIT_CONSUMED_NOT_SENT",
                detail="intent SENDING while claimed order is still NEW; never sent",
            )
            return
        if state == "MANUAL_REVIEW":
            # 人工处置终态：订单只允许 NEW 条件推进为 SUBMITTED，不覆盖终态。
            if str(order.get("status") or "").upper() == "NEW":
                db.mark_submitted(conn, order_id)
            conn.commit()
            logger.info(
                "order %s skipped: intent state=%s awaits manual resolution",
                order_id,
                state,
            )
            return
        mapped = _ORDER_STATUS_BY_INTENT.get(state)
        if mapped:
            db.set_order_status(conn, order_id, mapped)
        conn.commit()
        logger.info("order %s skipped: intent state=%s never resend", order_id, state)
        return

    client_order_id = str(intent.get("client_order_id") or "")
    if not deepcoin.validate_client_order_id(client_order_id):
        _reject_or_converge(
            conn,
            order_id,
            intent_id,
            "CLIENT_ORDER_ID_INVALID",
            detail=f"client_order_id={client_order_id!r}",
        )
        return

    verdict = admission_api.evaluate_order(order_id)
    if not verdict.allowed:
        if verdict.issue_busy:
            logger.info(
                "order %s admission issue busy; rollback claim for retry without reject",
                order_id,
            )
            conn.rollback()
            return
        code = verdict.blocking_code()
        detail = None
        for check in verdict.checks:
            if isinstance(check, dict) and check.get("passed") is False:
                detail = str(check.get("messageZh") or check.get("message") or check.get("detail") or "")
                break
        _reject_or_converge(
            conn,
            order_id,
            intent_id,
            f"ADMISSION_DENIED:{code}",
            intent_reason=code,
            detail=detail,
        )
        return

    authorization = verdict.authorization
    if authorization is None or not str(getattr(authorization, "token", "") or "").strip():
        _reject_or_converge(
            conn,
            order_id,
            intent_id,
            "ADMISSION_PERMIT_MISSING",
            intent_reason="ADMISSION_PERMIT_MISSING",
            detail="admission allowed without authorization permit",
        )
        return

    reason, detail = evaluate_local_guards(conn, order, intent)
    if reason:
        _reject_or_converge(
            conn, order_id, intent_id, reason, intent_reason=reason, detail=detail
        )
        return

    payload, reason, detail = prepare_order_payload(intent)
    if payload is None or reason:
        _reject_or_converge(
            conn,
            order_id,
            intent_id,
            reason or "ORDER_PAYLOAD_INVALID",
            intent_reason=reason,
            detail=detail,
        )
        return

    creds = _load_creds_for_intent(conn, intent)
    if creds is None:
        _reject_or_converge(
            conn,
            order_id,
            intent_id,
            "ROUTE_INVALID",
            intent_reason="ROUTE_INVALID",
            detail="connection credentials unavailable",
        )
        return

    token = str(authorization.token)

    # a) 许可健全性：普通读取意图行，仍在 claim 事务内（不提交、不回滚）。
    fresh = db.load_submit_intent_by_id(conn, intent_id)
    problem = _permit_problem(fresh, token)
    if problem is not None:
        code, detail = problem
        _reject_or_converge(
            conn, order_id, intent_id, code, intent_reason=code, detail=detail
        )
        return
    assert fresh is not None

    # b) 交易所快照容差比对（authorization.gate.exchange），失败即拒绝、零外写。
    gate_snapshot = getattr(authorization, "gate", None)
    snapshot = gate_snapshot if isinstance(gate_snapshot, dict) else {}
    owned_http: httpx.Client | None = None
    try:
        if http_client is not None:
            exchange_client = _make_deepcoin_client(http_client, creds)
        else:
            owned_http = httpx.Client(timeout=HTTP_TIMEOUT_SEC)
            exchange_client = _make_deepcoin_client(owned_http, creds)
        _verify_exchange_snapshot(exchange_client, snapshot, fresh)
    except _GateMismatch as ex:
        _reject_or_converge(
            conn,
            order_id,
            intent_id,
            ex.code,
            intent_reason=ex.code,
            detail=ex.detail,
        )
        return
    except Exception as ex:  # noqa: BLE001 - fail closed
        _reject_or_converge(
            conn,
            order_id,
            intent_id,
            "EXCHANGE_STATE_UNAVAILABLE",
            intent_reason="EXCHANGE_STATE_UNAVAILABLE",
            detail=f"exchange snapshot error: {type(ex).__name__}",
        )
        return
    finally:
        _close_quietly(owned_http)

    # c) Java 原子 consume：同一事务内复核全部门禁并 CAS SENDING/消费许可。
    consume = admission_api.consume_order(order_id, token)
    if not consume.allowed:
        if consume.code == admission_api.CONSUME_BUSY:
            logger.info(
                "order %s consume busy; rollback claim for retry without reject",
                order_id,
            )
            conn.rollback()
            return
        if consume.code == admission_api.CONSUME_UNAVAILABLE:
            # 不确定结果：只有原子拒绝 CAS 确认意图仍 PENDING 才把订单与意图
            # 一起置 REJECTED；若 Java 已提交 SENDING，则回滚后按真实状态处理。
            if _reject_real_intent(
                conn,
                order_id,
                intent_id,
                "ADMISSION_CONSUME_UNAVAILABLE",
                intent_reason="ADMISSION_CONSUME_UNAVAILABLE",
                detail=consume.message_zh,
            ):
                return
            current = db.load_submit_intent_by_id(conn, intent_id)
            if not _is_consumed_sending(current, token):
                conn.rollback()
                logger.info(
                    "order %s consume unavailable; intent not our consumed SENDING; "
                    "rollback without reject or send",
                    order_id,
                )
                return
            # 已消费且令牌就是本次令牌：同一认领内走单一「继续发送」路径。
            fresh = current  # type: ignore[assignment]
        else:
            code = consume.code or "ADMISSION_CONSUME_DENIED"
            _reject_or_converge(
                conn,
                order_id,
                intent_id,
                code,
                intent_reason=code,
                detail=consume.message_zh,
            )
            return
    else:
        current = db.load_submit_intent_by_id(conn, intent_id)
        if not _is_consumed_sending(current, token):
            logger.warning(
                "order %s consume allowed but intent not SENDING/consumed; rollback no send",
                order_id,
            )
            conn.rollback()
            return
        fresh = current  # type: ignore[assignment]

    # 发送前复核许可有效期：过期后零外写，本地收敛为 REJECTED（不进入 UNKNOWN）。
    if _permit_expired(fresh):
        _converge_consumed_not_sent(
            conn,
            order_id,
            intent_id,
            "ADMISSION_PERMIT_EXPIRED",
            detail="admission permit expired before submit; no external send",
        )
        return

    # d) 两阶段持久化：
    #    1. 与订单 NEW->SUBMITTED 同一事务写 submit_prepared_at（证明仅本地
    #       准备、外部 POST 尚未开始），任一失败回滚且零外写；
    #    2. 独立事务 CAS start（SENDING->UNKNOWN + submit_started_at），影响
    #       1 行才允许发唯一一次 POST；CAS 失败说明已被恢复/其它路径收敛，
    #       回滚且绝不 POST。
    # 门必须先于本事务的第一个业务行锁：mark_submitted 会 UPDATE orders 行锁，
    # 因此先取得意图规范桶门并持有到本次 commit（mark_submit_* 自身幂等取同门）。
    try:
        db.acquire_intent_bucket_gate(conn, intent_id)
    except Exception:
        conn.rollback()
        raise
    if not db.mark_submitted(conn, order_id):
        logger.warning(
            "order %s mark_submitted failed (status changed); rollback no send",
            order_id,
        )
        conn.rollback()
        return
    if not db.mark_submit_prepared(conn, intent_id):
        logger.warning(
            "order %s mark_submit_prepared failed; rollback no send",
            order_id,
        )
        conn.rollback()
        return
    conn.commit()
    if not db.mark_submit_started(conn, intent_id):
        conn.rollback()
        logger.warning(
            "order %s mark_submit_started failed (intent converged elsewhere); "
            "rollback no send",
            order_id,
        )
        return
    conn.commit()
    result = _place_once(creds, payload, http_client)
    _persist_place_result(conn, order_id, intent_id, result)


# ---------------------------------------------------------------------------
# 对账与恢复
# ---------------------------------------------------------------------------


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _created_ms(value: Any) -> int | None:
    if isinstance(value, datetime):
        return int(_utc(value).timestamp() * 1000)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return int(_utc(parsed).timestamp() * 1000)
    return None


def _dec_or_zero(value: Any) -> Decimal:
    if value is None or value == "":
        return Decimal("0")
    return Decimal(str(value))


def _raw_dict(intent: dict[str, Any]) -> dict[str, Any]:
    raw = intent.get("raw_last_response")
    return dict(raw) if isinstance(raw, dict) else {}


def _unknown_attempted(intent: dict[str, Any]) -> list[str]:
    raw = _raw_dict(intent)
    attempted = raw.get("unknown_search_attempted")
    if isinstance(attempted, list):
        return [str(item) for item in attempted]
    return []


def _unknown_backoff_seconds(attempts: int) -> int:
    index = max(0, int(attempts) - 1)
    if index >= len(UNKNOWN_RETRY_BACKOFF_SEC):
        return MAX_UNKNOWN_BACKOFF_SEC
    return UNKNOWN_RETRY_BACKOFF_SEC[index]


def _schedule_unknown_retry(
    conn: Any, intent: dict[str, Any], moment: datetime
) -> bool:
    raw = _raw_dict(intent)
    if "unknown_reason" not in raw and intent.get("last_reason"):
        raw["unknown_reason"] = intent.get("last_reason")
    attempted = _unknown_attempted(intent)
    for name in ("list_pending", "list_fills", "list_history"):
        if name not in attempted:
            attempted.append(name)
    attempts = int(raw.get("unknown_attempts") or 0) + 1
    next_at = moment + timedelta(seconds=_unknown_backoff_seconds(attempts))
    raw["unknown_attempts"] = attempts
    raw["unknown_next_retry_at"] = deepcoin.iso_timestamp(next_at)
    raw["unknown_search_attempted"] = attempted
    raw.pop("unknown_scan", None)
    changed = db.update_submit_intent(
        conn,
        int(intent["id"]),
        state="UNKNOWN",
        expected_state="UNKNOWN",
        raw_last_response=raw,
    )
    if changed:
        conn.commit()
    else:
        conn.rollback()
    return changed


def _first_order_row(data: Any) -> dict[str, Any] | None:
    if isinstance(data, dict):
        return data
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                return item
    return None


def _bind_venue_order(
    conn: Any,
    intent: dict[str, Any],
    ord_id: str,
    *,
    expected_state: str | None = "UNKNOWN",
    **fields: Any,
) -> bool:
    try:
        changed = db.update_submit_intent(
            conn,
            int(intent["id"]),
            venue_order_id=ord_id,
            expected_state=expected_state,
            **fields,
        )
        if not changed:
            conn.rollback()
            return False
        db.set_order_venue_binding(
            conn, int(intent["order_id"]), ord_id, "DEEPCOIN"
        )
        conn.commit()
        return True
    except psycopg.errors.UniqueViolation:
        conn.rollback()
        # 回滚到 fallback 之间意图可能已被并发推进（人工处置、拒绝或绑定）；
        # 仅允许 UNKNOWN → BOOKING_HELD 条件 CAS，0 行则回滚且不覆盖任何状态。
        held = db.update_submit_intent(
            conn,
            int(intent["id"]),
            state="BOOKING_HELD",
            last_reason="VENUE_ORDER_ID_CONFLICT",
            last_detail=f"venue_order_id={ord_id} conflicts with another intent",
            raw_last_response={"venue_order_id": ord_id, "conflict": True},
            expected_state="UNKNOWN",
        )
        if held:
            conn.commit()
            logger.warning(
                "intent %s BOOKING_HELD: venue_order_id=%s conflict",
                intent.get("id"),
                ord_id,
            )
        else:
            conn.rollback()
            logger.info(
                "intent %s venue_order_id=%s conflict fallback ignored: "
                "intent no longer UNKNOWN",
                intent.get("id"),
                ord_id,
            )
        return False


def _set_terminal_state(conn: Any, intent: dict[str, Any], state: str) -> bool:
    changed = db.update_submit_intent(
        conn,
        int(intent["id"]),
        state=state,
        last_reason=None,
        last_detail=None,
        expected_states=(
            "SENDING",
            "UNKNOWN",
            "OPEN",
            "PARTIAL",
            "CANCEL_PENDING",
            "CANCEL_SENDING",
        ),
    )
    if changed:
        if state == "FILLED":
            db.set_order_status(
                conn, int(intent["order_id"]), "FILLED", reject_reason=None
            )
        elif state == "CANCELED":
            db.set_order_status(
                conn, int(intent["order_id"]), "CANCELLED", reject_reason=None
            )
    conn.commit()
    return changed


def _fill_identity_problem(
    intent: dict[str, Any], row: Any, *, expected_ord_id: str | None = None
) -> str | None:
    if not isinstance(row, dict):
        return "fill row is not an object"
    expected_cl = str(intent.get("client_order_id") or "")
    expected_inst = str(intent.get("inst_id") or "")
    expected_ord = (
        str(expected_ord_id)
        if expected_ord_id is not None
        else str(intent.get("venue_order_id") or "")
    )
    ord_id = str(row.get("ordId") or "")
    if not ord_id:
        return "fill missing ordId"
    if expected_ord and ord_id != expected_ord:
        return f"fill ordId={ord_id} != {expected_ord}"
    if str(row.get("instId") or "") != expected_inst:
        return f"fill instId={row.get('instId')!r} != {expected_inst!r}"
    if str(row.get("clOrdId") or "") != expected_cl:
        return f"fill clOrdId={row.get('clOrdId')!r} != {expected_cl!r}"
    combo = deepcoin.ORDER_COMBO_MAP.get(
        (
            str(intent.get("direction") or "").upper(),
            str(intent.get("position_effect") or "").upper(),
        )
    )
    side = str(row.get("side") or "").strip().lower()
    pos_side = str(row.get("posSide") or "").strip().lower()
    if combo is None or (side, pos_side) != combo:
        return f"fill side/posSide={side}/{pos_side} mismatch"
    raw_sz = row.get("fillSz")
    try:
        if isinstance(raw_sz, bool) or raw_sz is None or str(raw_sz).strip() == "":
            raise InvalidOperation
        fill_sz = Decimal(str(raw_sz).strip())
    except (InvalidOperation, ValueError):
        return f"fill fillSz={raw_sz!r} invalid"
    if (
        not fill_sz.is_finite()
        or fill_sz <= 0
        or fill_sz != fill_sz.to_integral_value()
    ):
        return f"fill fillSz={raw_sz!r} must be positive integer"
    if str(row.get("feeCcy") or "") != "USDT":
        return f"fill feeCcy={row.get('feeCcy')!r} unsupported"
    return None


def _fill_rows_identity_problem(
    intent: dict[str, Any],
    fill_rows: list[Any],
    *,
    expected_ord_id: str | None = None,
) -> str | None:
    if not fill_rows:
        return "no fill rows"
    first_ord_id: str | None = None
    for row in fill_rows:
        problem = _fill_identity_problem(intent, row, expected_ord_id=expected_ord_id)
        if problem:
            return problem
        ord_id = str(row.get("ordId") or "")
        if first_ord_id is None:
            first_ord_id = ord_id
        elif ord_id != first_ord_id:
            return f"fill rows mixed ordId={first_ord_id}/{ord_id}"
    return None


def _order_identity_problem(intent: dict[str, Any], row: Any) -> str | None:
    if not isinstance(row, dict):
        return "order row is not an object"
    expected_cl = str(intent.get("client_order_id") or "")
    expected_inst = str(intent.get("inst_id") or "")
    expected_ord = str(intent.get("venue_order_id") or "")
    ord_id = str(row.get("ordId") or "")
    if not ord_id:
        return "order row missing ordId"
    if expected_ord and ord_id != expected_ord:
        return f"order ordId={ord_id} != {expected_ord}"
    if str(row.get("instId") or "") != expected_inst:
        return f"order instId={row.get('instId')!r} != {expected_inst!r}"
    if str(row.get("clOrdId") or "") != expected_cl:
        return f"order clOrdId={row.get('clOrdId')!r} != {expected_cl!r}"
    combo = deepcoin.ORDER_COMBO_MAP.get(
        (
            str(intent.get("direction") or "").upper(),
            str(intent.get("position_effect") or "").upper(),
        )
    )
    side = str(row.get("side") or "").strip().lower()
    pos_side = str(row.get("posSide") or "").strip().lower()
    if combo is None or (side, pos_side) != combo:
        return f"order side/posSide={side}/{pos_side} mismatch"
    expected_type = deepcoin.ORDER_TYPE_MAP.get(
        str(intent.get("order_type") or "").upper()
    )
    if expected_type is None or str(row.get("ordType") or "").strip().lower() != expected_type:
        return f"order ordType={row.get('ordType')!r} mismatch"
    try:
        sz = Decimal(str(row.get("sz")).strip())
        expected_sz = Decimal(str(intent.get("contracts")).strip())
    except (InvalidOperation, ValueError):
        return f"order sz={row.get('sz')!r} invalid"
    if not sz.is_finite() or sz != expected_sz:
        return f"order sz={sz} != {expected_sz}"
    return None


def _record_identity_mismatch(
    conn: Any,
    intent: dict[str, Any],
    detail: str,
    expected_states: tuple[str, ...],
) -> bool:
    changed = db.update_submit_intent(
        conn,
        int(intent["id"]),
        last_reason="IDENTITY_MISMATCH",
        last_detail=(detail or "IDENTITY_MISMATCH")[:4000],
        expected_states=expected_states,
    )
    conn.commit()
    return bool(changed)


def _apply_fills_for_intent(
    conn: Any, intent_id: int, fill_rows: list[Any]
) -> tuple[bool, bool]:
    applied = False
    for row in fill_rows:
        if not isinstance(row, dict):
            continue
        result = db.apply_perp_fill(conn, intent_id, row)
        if result == "APPLIED":
            applied = True
        elif result in ("HELD", "HELD_CONFLICT"):
            return applied, True
    return applied, False


def _recover_from_fills(
    conn: Any, intent: dict[str, Any], fill_rows: list[dict[str, Any]]
) -> bool:
    problem = _fill_rows_identity_problem(intent, fill_rows)
    if problem:
        logger.warning(
            "real reconcile intent %s fill identity mismatch: %s",
            intent.get("id"),
            problem,
        )
        _record_identity_mismatch(conn, intent, problem, ("UNKNOWN",))
        return False
    ord_id = str(fill_rows[0].get("ordId") or "")
    if not ord_id:
        return False
    if not _bind_venue_order(
        conn,
        intent,
        ord_id,
        expected_state="UNKNOWN",
        last_reason=None,
        last_detail=None,
        raw_last_response={"recovered_via": "fills", "ordId": ord_id},
    ):
        return False
    fresh = db.load_submit_intent_by_id(conn, int(intent["id"]))
    conn.commit()
    if fresh is None:
        return False
    applied, held = _apply_fills_for_intent(conn, int(fresh["id"]), fill_rows)
    fresh = db.load_submit_intent_by_id(conn, int(fresh["id"]))
    conn.commit()
    if fresh is None:
        return applied
    if held or str(fresh.get("state") or "").upper() == "BOOKING_HELD":
        return True
    total = _dec_or_zero(fresh.get("contracts"))
    filled = _dec_or_zero(fresh.get("filled_contracts"))
    if total > 0 and filled >= total:
        _set_terminal_state(conn, fresh, "FILLED")
    else:
        db.update_submit_intent(
            conn,
            int(fresh["id"]),
            state="PARTIAL",
            last_reason=None,
            last_detail=None,
            expected_states=("UNKNOWN", "OPEN", "PARTIAL"),
        )
        conn.commit()
    return True


def _recover_from_order_row(
    conn: Any, intent: dict[str, Any], row: dict[str, Any]
) -> bool:
    problem = _order_identity_problem(intent, row)
    if problem:
        logger.warning(
            "real reconcile intent %s order identity mismatch: %s",
            intent.get("id"),
            problem,
        )
        _record_identity_mismatch(conn, intent, problem, ("UNKNOWN",))
        return False
    ord_id = str(row.get("ordId") or "")
    if not ord_id:
        return False
    raw_state = str(row.get("state") or "").strip().lower()
    if raw_state not in RECOGNIZED_ORDER_STATES:
        changed = db.update_submit_intent(
            conn,
            int(intent["id"]),
            last_reason="UNRECOGNIZED_STATE",
            last_detail=f"state={row.get('state')!r}",
            expected_state="UNKNOWN",
        )
        conn.commit()
        return changed
    acc_fill = _dec_or_zero(row.get("accFillSz"))
    booked = _dec_or_zero(intent.get("filled_contracts"))
    total = _dec_or_zero(intent.get("contracts"))
    if raw_state == "live":
        desired = "PARTIAL" if (acc_fill > 0 or booked > 0) else "OPEN"
    elif raw_state == "partially_filled":
        desired = "PARTIAL"
    elif raw_state == "filled":
        desired = "FILLED"
    else:
        desired = "CANCELED"

    if desired in ("OPEN", "PARTIAL"):
        return _bind_venue_order(
            conn,
            intent,
            ord_id,
            expected_state="UNKNOWN",
            state=desired,
            last_reason=None,
            last_detail=None,
            raw_last_response=row,
        )

    if desired == "FILLED":
        if total > 0 and booked >= total:
            ok = _bind_venue_order(
                conn,
                intent,
                ord_id,
                expected_state="UNKNOWN",
                state="FILLED",
                last_reason=None,
                last_detail=None,
                raw_last_response=row,
            )
            if ok:
                db.set_order_status(
                    conn, int(intent["order_id"]), "FILLED", reject_reason=None
                )
                conn.commit()
            return ok
        interim = "PARTIAL" if booked > 0 else "OPEN"
        return _bind_venue_order(
            conn,
            intent,
            ord_id,
            expected_state="UNKNOWN",
            state=interim,
            last_reason="RECOVERY_FILLS_PENDING",
            last_detail="terminal order requires fill booking",
            raw_last_response=row,
        )

    # CANCELED
    if acc_fill == 0 and booked == 0:
        ok = _bind_venue_order(
            conn,
            intent,
            ord_id,
            expected_state="UNKNOWN",
            state="CANCELED",
            last_reason=None,
            last_detail=None,
            raw_last_response=row,
        )
        if ok:
            db.set_order_status(
                conn, int(intent["order_id"]), "CANCELLED", reject_reason=None
            )
            conn.commit()
        return ok
    if booked >= acc_fill and booked > 0:
        ok = _bind_venue_order(
            conn,
            intent,
            ord_id,
            expected_state="UNKNOWN",
            state="CANCELED",
            last_reason=None,
            last_detail=None,
            raw_last_response=row,
        )
        if ok:
            db.set_order_status(
                conn, int(intent["order_id"]), "CANCELLED", reject_reason=None
            )
            conn.commit()
        return ok
    interim = "PARTIAL" if booked > 0 else "OPEN"
    return _bind_venue_order(
        conn,
        intent,
        ord_id,
        expected_state="UNKNOWN",
        state=interim,
        last_reason="RECOVERY_FILLS_PENDING",
        last_detail="canceled order requires fill booking",
        raw_last_response=row,
    )


def _unknown_scan_page_budget() -> int:
    raw = os.environ.get(UNKNOWN_SCAN_PAGE_BUDGET_ENV_VAR, "").strip()
    if not raw:
        return UNKNOWN_SCAN_PAGE_BUDGET_DEFAULT
    try:
        value = int(raw)
    except ValueError:
        return UNKNOWN_SCAN_PAGE_BUDGET_DEFAULT
    return value if value > 0 else UNKNOWN_SCAN_PAGE_BUDGET_DEFAULT


UNKNOWN_SCAN_VERSION = 2


def _new_unknown_scan(intent: dict[str, Any], moment_ms: int) -> dict[str, Any]:
    created_ms = _created_ms(intent.get("created_at"))
    begin = created_ms if created_ms is not None else 1
    if begin < 0:
        begin = 1
    end = int(moment_ms)
    windows: list[list[int]] = []
    if end >= begin:
        windows.append([begin, end])
    return {
        "scan_version": UNKNOWN_SCAN_VERSION,
        "stage": "pending",
        "pending_index": 1,
        "fills_windows": windows,
        "history_after": None,
        "history_pages": 0,
        "rows_scanned": 0,
        "read_failures": 0,
    }


def _mark_unknown_page_ok(scan: dict[str, Any], raw: dict[str, Any]) -> None:
    """成功一页：清零读失败计数并移除失败退避门（扫描继续期间不额外退避）。"""
    scan["read_failures"] = 0
    scan.pop("last_read_failure", None)
    raw.pop("unknown_next_retry_at", None)


def _load_unknown_scan(
    intent: dict[str, Any], moment_ms: int
) -> dict[str, Any]:
    saved = _raw_dict(intent).get("unknown_scan")
    if not isinstance(saved, dict):
        return _new_unknown_scan(intent, moment_ms)
    try:
        saved_version = int(saved.get("scan_version") or 0)
    except (TypeError, ValueError):
        saved_version = 0
    stage = str(saved.get("stage") or "pending").strip().lower()
    if stage not in ("pending", "fills", "history"):
        stage = "pending"
    try:
        pending_index = int(saved.get("pending_index") or 1)
    except (TypeError, ValueError):
        pending_index = 1
    pending_index = max(1, min(pending_index, deepcoin.MAX_PENDING_PAGES))
    raw_windows = saved.get("fills_windows")
    windows: list[list[int]] = []
    if isinstance(raw_windows, list):
        for item in raw_windows:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                try:
                    begin = int(item[0])
                    end = int(item[1])
                except (TypeError, ValueError):
                    continue
                if begin <= end:
                    windows.append([begin, end])
    else:
        windows = _new_unknown_scan(intent, moment_ms)["fills_windows"]
    history_after = saved.get("history_after")
    if history_after is not None:
        history_after = str(history_after) or None
    try:
        history_pages = max(0, int(saved.get("history_pages") or 0))
    except (TypeError, ValueError):
        history_pages = 0
    try:
        rows_scanned = max(0, int(saved.get("rows_scanned") or 0))
    except (TypeError, ValueError):
        rows_scanned = 0
    if saved_version < UNKNOWN_SCAN_VERSION:
        # 旧版每页重复累计导致 rows_scanned 虚高；保留窗口栈/游标但清零计数。
        rows_scanned = 0
    try:
        read_failures = max(0, int(saved.get("read_failures") or 0))
    except (TypeError, ValueError):
        read_failures = 0
    state: dict[str, Any] = {
        "scan_version": UNKNOWN_SCAN_VERSION,
        "stage": stage,
        "pending_index": pending_index,
        "fills_windows": windows,
        "history_after": history_after,
        "history_pages": history_pages,
        "rows_scanned": rows_scanned,
        "read_failures": read_failures,
    }
    last_failure = saved.get("last_read_failure")
    if isinstance(last_failure, str) and last_failure:
        state["last_read_failure"] = last_failure[:64]
    return state


def _save_unknown_scan(
    conn: Any,
    intent: dict[str, Any],
    raw: dict[str, Any],
    scan: dict[str, Any],
) -> bool:
    payload = dict(raw)
    payload["unknown_scan"] = dict(scan)
    changed = db.update_submit_intent(
        conn,
        int(intent["id"]),
        raw_last_response=payload,
        expected_state="UNKNOWN",
    )
    if changed:
        conn.commit()
        return True
    conn.rollback()
    return False


def _record_unknown_read_failure(
    conn: Any,
    intent: dict[str, Any],
    raw: dict[str, Any],
    scan: dict[str, Any],
    moment: datetime,
    reason: str,
) -> bool:
    """读失败页：持久化失败次数并按既有退避阶梯安排下一次尝试，不改状态。"""
    failures = int(scan.get("read_failures") or 0) + 1
    scan["read_failures"] = failures
    scan["last_read_failure"] = str(reason)[:64]
    payload = dict(raw)
    payload["unknown_scan"] = dict(scan)
    payload["unknown_next_retry_at"] = deepcoin.iso_timestamp(
        moment + timedelta(seconds=_unknown_backoff_seconds(failures))
    )
    changed = db.update_submit_intent(
        conn,
        int(intent["id"]),
        raw_last_response=payload,
        expected_state="UNKNOWN",
    )
    if changed:
        conn.commit()
        logger.info(
            "real reconcile intent %s read failed reason=%s failures=%s next_retry_at=%s",
            intent.get("id"),
            reason,
            failures,
            payload["unknown_next_retry_at"],
        )
    else:
        conn.rollback()
    return changed


def _finish_unknown_scan_no_match(
    conn: Any,
    intent: dict[str, Any],
    raw: dict[str, Any],
    moment: datetime,
) -> bool:
    probe = dict(intent)
    payload = dict(raw)
    payload.pop("unknown_scan", None)
    probe["raw_last_response"] = payload
    _schedule_unknown_retry(conn, probe, moment)
    return False


def _match_unknown_rows(
    rows: list[Any], cl_ord_id: str
) -> list[dict[str, Any]]:
    return [
        row
        for row in rows
        if isinstance(row, dict) and str(row.get("clOrdId") or "") == cl_ord_id
    ]


def _unique_fill_rows_count(rows: list[Any]) -> int:
    """叶子窗口页内唯一成交计数：按 tradeId 去重，缺失时用行确定性键。"""
    keys: set[str] = set()
    for row in rows:
        if isinstance(row, dict):
            trade_id = str(row.get("tradeId") or "").strip()
            if trade_id:
                key = f"trade:{trade_id}"
            else:
                try:
                    body = json.dumps(
                        row, sort_keys=True, ensure_ascii=False, default=str
                    )
                except (TypeError, ValueError):
                    body = repr(row)
                key = f"row:{body}"
        else:
            key = f"raw:{row!r}"
        keys.add(key)
    return len(keys)


def _unknown_manual_review_after_sec() -> float:
    raw = os.environ.get(UNKNOWN_MANUAL_REVIEW_AFTER_SEC_ENV_VAR, "").strip()
    if not raw:
        return UNKNOWN_MANUAL_REVIEW_AFTER_SEC_DEFAULT
    try:
        value = float(raw)
    except ValueError:
        return UNKNOWN_MANUAL_REVIEW_AFTER_SEC_DEFAULT
    if not math.isfinite(value) or value <= 0:
        return UNKNOWN_MANUAL_REVIEW_AFTER_SEC_DEFAULT
    return value


def _coerce_utc_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return _utc(value)
    if value is None or isinstance(value, bool):
        return None
    try:
        micros = _ts_micros(value)
    except (TypeError, ValueError):
        return None
    if micros is None:
        return None
    try:
        return datetime.fromtimestamp(micros / 1_000_000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _intent_review_base_time(intent: dict[str, Any]) -> datetime | None:
    for key in ("submit_started_at", "last_submitted_at", "created_at"):
        moment = _coerce_utc_datetime(intent.get(key))
        if moment is not None:
            return moment
    return None


def _unknown_manual_review_due(intent: dict[str, Any], moment: datetime) -> bool:
    base = _intent_review_base_time(intent)
    if base is None:
        return False
    threshold = _unknown_manual_review_after_sec()
    return (moment - base).total_seconds() >= threshold


def _iso_utc_or_none(value: Any) -> str | None:
    moment = _coerce_utc_datetime(value)
    if moment is None:
        return None
    return deepcoin.iso_timestamp(moment)


def _unknown_scan_snapshot(scan: dict[str, Any]) -> dict[str, Any]:
    windows: list[list[int]] = []
    raw_windows = scan.get("fills_windows")
    if isinstance(raw_windows, list):
        for item in raw_windows:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                try:
                    windows.append([int(item[0]), int(item[1])])
                except (TypeError, ValueError):
                    continue
    try:
        pending_index = max(1, int(scan.get("pending_index") or 1))
    except (TypeError, ValueError):
        pending_index = 1
    try:
        history_pages = max(0, int(scan.get("history_pages") or 0))
    except (TypeError, ValueError):
        history_pages = 0
    try:
        rows_scanned = max(0, int(scan.get("rows_scanned") or 0))
    except (TypeError, ValueError):
        rows_scanned = 0
    try:
        read_failures = max(0, int(scan.get("read_failures") or 0))
    except (TypeError, ValueError):
        read_failures = 0
    return {
        "stage": str(scan.get("stage") or "pending"),
        "pending_index": pending_index,
        "windows": windows,
        "history": {
            "after": scan.get("history_after"),
            "pages": history_pages,
        },
        "rows_scanned": rows_scanned,
        "read_failures": read_failures,
        "last_read_failure": scan.get("last_read_failure"),
    }


def _escalate_unknown_to_manual_review(
    conn: Any,
    intent: dict[str, Any],
    moment: datetime,
    raw: dict[str, Any],
) -> bool:
    intent_id = int(intent["id"])
    order_id = int(intent["order_id"])
    base = _intent_review_base_time(intent)
    threshold = _unknown_manual_review_after_sec()
    moment_ms = int(moment.timestamp() * 1000)
    scan = _load_unknown_scan(intent, moment_ms)
    evidence = dict(raw)
    evidence.pop("unknown_scan", None)
    evidence.pop("unknown_next_retry_at", None)
    evidence["manual_review"] = {
        "reason": "SUBMIT_UNCERTAIN",
        "clOrdId": str(intent.get("client_order_id") or ""),
        "instId": str(intent.get("inst_id") or ""),
        "submit_started_at": _iso_utc_or_none(intent.get("submit_started_at")),
        "last_submitted_at": _iso_utc_or_none(intent.get("last_submitted_at")),
        "created_at": _iso_utc_or_none(intent.get("created_at")),
        "send_attempts": int(intent.get("send_attempts") or 0),
        "unknown_scan": _unknown_scan_snapshot(scan),
        "exchange_match_found": False,
        "next_actions": [
            "verify_exchange_order_by_cl_ord_id",
            "resolve_manual_review_intent(decision='not_submitted')",
            "resolve_manual_review_intent(decision='bind', venue_order_id=...)",
        ],
    }
    detail = (
        f"UNKNOWN not resolved within {threshold:g}s "
        f"(base={_iso_utc_or_none(base) or 'unknown'}); manual review required"
    )
    changed = db.escalate_unknown_to_manual_review(
        conn,
        intent_id,
        "SUBMIT_UNCERTAIN_MANUAL_REVIEW",
        detail,
        evidence,
    )
    if not changed:
        conn.rollback()
        return False
    # 订单若仍 NEW 则条件推进为 SUBMITTED；绝不覆盖 FILLED/REJECTED/CANCELED。
    db.mark_submitted(conn, order_id)
    conn.commit()
    logger.warning(
        "real reconcile intent %s escalated to MANUAL_REVIEW (order %s, base=%s)",
        intent_id,
        order_id,
        _iso_utc_or_none(base),
    )
    return True


def _recover_unknown_match(
    conn: Any,
    intent: dict[str, Any],
    stage: str,
    rows: list[dict[str, Any]],
    moment: datetime,
) -> bool:
    if stage == "fills":
        recovered = _recover_from_fills(conn, intent, rows)
    else:
        recovered = _recover_from_order_row(conn, intent, rows[0])
    if not recovered:
        fresh = db.load_submit_intent_by_id(conn, int(intent["id"]))
        conn.commit()
        if fresh is not None and str(fresh.get("state") or "").upper() == "UNKNOWN":
            _schedule_unknown_retry(conn, fresh, moment)
    return recovered


def _recover_unknown(
    conn: Any,
    intent: dict[str, Any],
    *,
    http_client: httpx.Client | None,
    now: datetime | None = None,
) -> bool:
    moment = _utc(now) if now is not None else _now_utc()
    raw = _raw_dict(intent)
    # 人工处置期限优先于退避门/扫描：即使读失败或退避未到期，超过期限也必须
    # 转入确定性 MANUAL_REVIEW 终态，不能无限 UNKNOWN。
    if _unknown_manual_review_due(intent, moment):
        return _escalate_unknown_to_manual_review(conn, intent, moment, raw)
    next_raw = raw.get("unknown_next_retry_at")
    if next_raw is not None:
        try:
            next_micros = _ts_micros(next_raw)
        except ValueError:
            next_micros = None
        if next_micros is not None and int(moment.timestamp() * 1_000_000) < next_micros:
            return False
    client, owned = _client_for_intent(conn, intent, http_client)
    if client is None:
        return False
    cl_ord_id = str(intent.get("client_order_id") or "")
    inst_id = str(intent.get("inst_id") or "")
    moment_ms = int(moment.timestamp() * 1000)
    scan = _load_unknown_scan(intent, moment_ms)
    budget = _unknown_scan_page_budget()
    pages_used = 0
    try:
        while pages_used < budget:
            stage = str(scan.get("stage") or "pending")
            if stage == "pending":
                index = int(scan.get("pending_index") or 1)
                outcome = client.pending_page(inst_id, index)
                pages_used += 1
                if isinstance(outcome, deepcoin.ReadFailed):
                    _record_unknown_read_failure(
                        conn, intent, raw, scan, moment, outcome.reason
                    )
                    return False
                rows = list(outcome.rows)
                matched = _match_unknown_rows(rows, cl_ord_id)
                if matched:
                    return _recover_unknown_match(
                        conn, intent, "pending", matched, moment
                    )
                _mark_unknown_page_ok(scan, raw)
                if not outcome.full:
                    scan["stage"] = "fills"
                    if not _save_unknown_scan(conn, intent, raw, scan):
                        return False
                    continue
                if index >= deepcoin.MAX_PENDING_PAGES:
                    _record_unknown_read_failure(
                        conn,
                        intent,
                        raw,
                        scan,
                        moment,
                        "PAGINATION_INCOMPLETE",
                    )
                    return False
                scan["pending_index"] = index + 1
                if not _save_unknown_scan(conn, intent, raw, scan):
                    return False
                continue
            if stage == "fills":
                windows = scan.get("fills_windows")
                if not isinstance(windows, list):
                    windows = []
                    scan["fills_windows"] = windows
                if not windows:
                    scan["stage"] = "history"
                    if not _save_unknown_scan(conn, intent, raw, scan):
                        return False
                    continue
                try:
                    begin_ms = int(windows[-1][0])
                    end_ms = int(windows[-1][1])
                except (TypeError, ValueError, IndexError):
                    windows = []
                    scan["fills_windows"] = windows
                    scan["stage"] = "history"
                    if not _save_unknown_scan(conn, intent, raw, scan):
                        return False
                    continue
                outcome = client.fills_window_page(
                    inst_id, None, begin_ms, end_ms
                )
                pages_used += 1
                if isinstance(outcome, deepcoin.ReadFailed):
                    _record_unknown_read_failure(
                        conn, intent, raw, scan, moment, outcome.reason
                    )
                    return False
                rows = list(outcome.rows)
                matched = _match_unknown_rows(rows, cl_ord_id)
                if matched:
                    return _recover_unknown_match(
                        conn, intent, "fills", matched, moment
                    )
                if outcome.full:
                    # 满页父窗只拆分、不计入 rows_scanned；子窗互不相交，
                    # 唯一成交只在叶子窗口（非满页）计数一次。
                    if begin_ms >= end_ms:
                        # 无法再拆分仍满页：保留当前窗口，fail-closed 并退避。
                        _record_unknown_read_failure(
                            conn,
                            intent,
                            raw,
                            scan,
                            moment,
                            "PAGINATION_INCOMPLETE",
                        )
                        return False
                    _mark_unknown_page_ok(scan, raw)
                    mid = (begin_ms + end_ms) // 2
                    windows.pop()
                    windows.append([mid + 1, end_ms])
                    windows.append([begin_ms, mid])
                else:
                    scanned = int(scan.get("rows_scanned") or 0) + _unique_fill_rows_count(
                        rows
                    )
                    scan["rows_scanned"] = scanned
                    if scanned > deepcoin.MAX_FILL_ROWS:
                        _record_unknown_read_failure(
                            conn,
                            intent,
                            raw,
                            scan,
                            moment,
                            "PAGINATION_INCOMPLETE",
                        )
                        return False
                    _mark_unknown_page_ok(scan, raw)
                    windows.pop()
                scan["fills_windows"] = windows
                if not windows:
                    scan["stage"] = "history"
                if not _save_unknown_scan(conn, intent, raw, scan):
                    return False
                continue
            if stage == "history":
                history_pages = int(scan.get("history_pages") or 0)
                if history_pages >= deepcoin.MAX_HISTORY_PAGES:
                    _record_unknown_read_failure(
                        conn,
                        intent,
                        raw,
                        scan,
                        moment,
                        "PAGINATION_INCOMPLETE",
                    )
                    return False
                after = scan.get("history_after")
                outcome = client.history_page(inst_id, after)
                pages_used += 1
                if isinstance(outcome, deepcoin.ReadFailed):
                    _record_unknown_read_failure(
                        conn, intent, raw, scan, moment, outcome.reason
                    )
                    return False
                rows = list(outcome.rows)
                scan["history_pages"] = history_pages + 1
                matched = _match_unknown_rows(rows, cl_ord_id)
                if matched:
                    return _recover_unknown_match(
                        conn, intent, "history", matched, moment
                    )
                _mark_unknown_page_ok(scan, raw)
                # 按 ordId 游标翻页，不使用 cTime 提前停止：没有可核对的外部
                # 跨页排序契约，页内 cTime 再旧也不能推定更早页无匹配。
                if not outcome.full:
                    return _finish_unknown_scan_no_match(
                        conn, intent, raw, moment
                    )
                next_after = outcome.last_ord_id
                if not next_after or next_after == after:
                    _record_unknown_read_failure(
                        conn,
                        intent,
                        raw,
                        scan,
                        moment,
                        "PAGINATION_INCOMPLETE",
                    )
                    return False
                scan["history_after"] = next_after
                if not _save_unknown_scan(conn, intent, raw, scan):
                    return False
                continue
            return _finish_unknown_scan_no_match(conn, intent, raw, moment)
        # 一轮预算用完：保存游标/页码/窗口栈，下一轮从游标继续，不从头重扫。
        _save_unknown_scan(conn, intent, raw, scan)
        logger.info(
            "real reconcile intent %s unknown scan budget exhausted pages=%s stage=%s",
            intent.get("id"),
            pages_used,
            scan.get("stage"),
        )
        return False
    finally:
        _close_quietly(owned)


def resolve_manual_review_intent(
    conn: Any,
    intent_id: int,
    *,
    decision: str,
    venue_order_id: str | None = None,
    detail: str | None = None,
    http_client: httpx.Client | None = None,
) -> str:
    """人工处置 ``MANUAL_REVIEW`` 意图的确定性动作（零外部写）。

    成功返回 ``"REJECTED"``（``decision='not_submitted'``）或 ``"OPEN"``
    （``decision='bind'``）。输入/状态/绑定前置条件不满足抛 ``ValueError``；
    读失败、交易所无该单、身份不匹配、并发 CAS 失败或唯一约束冲突抛
    ``RuntimeError``，均回滚且不改状态/不发送任何下单请求。

    锁边界：先无锁读取并做形状校验；bind 的只读交易所 ``get_order`` 在没有
    行锁、没有桶门的阶段完成（门内严禁 HTTP）；随后取得意图规范桶门，门后
    ``SELECT ... FOR UPDATE`` 重读最新意图并复核 ``MANUAL_REVIEW``/无绑定/
    无成交前提与身份，再执行条件 CAS 写意图与订单并 commit。
    """
    decision_text = str(decision or "").strip().lower()
    if decision_text not in ("not_submitted", "bind"):
        raise ValueError(f"unsupported manual review decision: {decision!r}")
    # 1) 门前 unlocked 读取 + 形状校验（不持有任何行锁/桶门）。
    intent = db.load_submit_intent_by_id(conn, int(intent_id))
    if intent is None:
        conn.rollback()
        raise ValueError(f"submit intent {intent_id} not found")
    state = str(intent.get("state") or "").upper()
    if state != "MANUAL_REVIEW":
        conn.rollback()
        raise ValueError(
            f"submit intent {intent_id} state={state!r} is not MANUAL_REVIEW"
        )
    order_id = int(intent.get("order_id") or 0)

    if decision_text == "not_submitted":
        if intent.get("venue_order_id") is not None:
            conn.rollback()
            raise ValueError("manual review intent already has venue_order_id")
        if _dec_or_zero(intent.get("filled_contracts")) != 0:
            conn.rollback()
            raise ValueError("manual review intent already has booked fills")
        # 结束只读事务，门必须从全新事务开始且先于任何行锁。
        conn.rollback()
        db.acquire_intent_bucket_gate(conn, int(intent_id))
        fresh = db.load_submit_intent_by_id(conn, int(intent_id), for_update=True)
        if fresh is None:
            conn.rollback()
            raise RuntimeError("manual review intent changed concurrently")
        fresh_state = str(fresh.get("state") or "").upper()
        if fresh_state != "MANUAL_REVIEW":
            conn.rollback()
            raise RuntimeError("manual review intent changed concurrently")
        if (
            fresh.get("venue_order_id") is not None
            or _dec_or_zero(fresh.get("filled_contracts")) != 0
        ):
            conn.rollback()
            raise RuntimeError("manual review intent changed concurrently")
        order_id = int(fresh.get("order_id") or order_id)
        changed = db.reject_manual_review_intent(
            conn, int(intent_id), "MANUAL_REVIEW_NOT_SUBMITTED", detail
        )
        if not changed:
            conn.rollback()
            raise RuntimeError("manual review intent changed concurrently")
        db.reject_order(conn, order_id, "MANUAL_REVIEW_NOT_SUBMITTED")
        conn.commit()
        logger.info(
            "order %s REJECTED: MANUAL_REVIEW_NOT_SUBMITTED (manual review)",
            order_id,
        )
        return "REJECTED"

    ord_id = str(venue_order_id or "").strip()
    if not ord_id:
        conn.rollback()
        raise ValueError("decision='bind' requires non-empty venue_order_id")
    # 2) 交易所只读 I/O 必须在无行锁、无桶门阶段完成。
    conn.rollback()
    client, owned = _client_for_intent(conn, intent, http_client)
    if client is None:
        conn.rollback()
        raise RuntimeError(
            "connection credentials unavailable for manual review bind"
        )
    try:
        try:
            outcome = client.get_order(str(intent.get("inst_id") or ""), ord_id)
        except Exception as ex:  # noqa: BLE001
            conn.rollback()
            raise RuntimeError(f"get_order failed: {type(ex).__name__}") from ex
    finally:
        _close_quietly(owned)
    if isinstance(outcome, deepcoin.ReadFailed):
        conn.rollback()
        raise RuntimeError(f"get_order failed: {outcome.reason}")
    data = (
        outcome.data
        if isinstance(outcome, deepcoin.ReadResult)
        else outcome
    )
    row = _first_order_row(data)
    if row is None:
        conn.rollback()
        raise RuntimeError(f"order {ord_id} not found on exchange")
    row_ord = str(row.get("ordId") or "")
    if row_ord != ord_id:
        conn.rollback()
        raise RuntimeError(
            f"order ordId={row_ord!r} != requested venue_order_id={ord_id!r}"
        )
    # 3) HTTP 后关闭事务重新开始：门在最前，门后 FOR UPDATE 重读并复核前提。
    conn.rollback()
    db.acquire_intent_bucket_gate(conn, int(intent_id))
    fresh = db.load_submit_intent_by_id(conn, int(intent_id), for_update=True)
    if fresh is None:
        conn.rollback()
        raise RuntimeError("manual review intent changed concurrently")
    fresh_state = str(fresh.get("state") or "").upper()
    if fresh_state != "MANUAL_REVIEW":
        conn.rollback()
        raise RuntimeError("manual review intent changed concurrently")
    if (
        fresh.get("venue_order_id") is not None
        or _dec_or_zero(fresh.get("filled_contracts")) != 0
    ):
        conn.rollback()
        raise RuntimeError("manual review intent changed concurrently")
    problem = _order_identity_problem(fresh, row)
    if problem:
        conn.rollback()
        raise RuntimeError(f"order identity mismatch: {problem}")
    order_id = int(fresh.get("order_id") or order_id)
    try:
        changed = db.bind_manual_review_intent(
            conn, int(intent_id), ord_id, row
        )
        if not changed:
            conn.rollback()
            raise RuntimeError("manual review intent changed concurrently")
        db.set_order_venue_binding(conn, order_id, ord_id, "DEEPCOIN")
        db.mark_submitted(conn, order_id)
        conn.commit()
    except psycopg.errors.UniqueViolation as ex:
        conn.rollback()
        raise RuntimeError(
            f"venue_order_id={ord_id} conflicts with another intent"
        ) from ex
    except Exception:
        conn.rollback()
        raise
    logger.info(
        "manual review intent %s bound venue_order_id=%s -> OPEN",
        intent_id,
        ord_id,
    )
    return "OPEN"


def _sync_bound_intent(
    conn: Any, intent: dict[str, Any], *, http_client: httpx.Client | None
) -> bool:
    state_before = str(intent.get("state") or "").upper()
    venue_order_id = intent.get("venue_order_id")
    if not venue_order_id:
        return False
    client, owned = _client_for_intent(conn, intent, http_client)
    if client is None:
        return False
    inst_id = str(intent.get("inst_id") or "")
    try:
        outcome = client.get_order(inst_id, str(venue_order_id))
        if isinstance(outcome, deepcoin.ReadFailed):
            logger.info(
                "real reconcile intent %s get_order failed: %s",
                intent["id"],
                outcome.reason,
            )
            return False
        row = _first_order_row(outcome.data)
        if row is None:
            return False
        problem = _order_identity_problem(intent, row)
        if problem:
            logger.warning(
                "real reconcile intent %s order identity mismatch: %s",
                intent.get("id"),
                problem,
            )
            return _record_identity_mismatch(
                conn, intent, problem, (state_before,)
            )
        raw_state = str(row.get("state") or "").strip().lower()
        if raw_state not in RECOGNIZED_ORDER_STATES:
            changed = db.update_submit_intent(
                conn,
                int(intent["id"]),
                last_reason="UNRECOGNIZED_STATE",
                last_detail=f"state={row.get('state')!r}",
                expected_state=state_before,
            )
            conn.commit()
            return changed
        fills_outcome = client.list_fills(
            inst_id,
            ord_id=str(venue_order_id),
            begin_ms=_created_ms(intent.get("created_at")),
        )
        if isinstance(fills_outcome, deepcoin.ReadFailed):
            logger.info(
                "real reconcile intent %s list_fills failed: %s",
                intent["id"],
                fills_outcome.reason,
            )
            return False
        data = fills_outcome.data
        if isinstance(data, list):
            fill_rows = [item for item in data if isinstance(item, dict)]
            raw_count = len(data)
        elif isinstance(data, dict):
            fill_rows = [data]
            raw_count = 1
        else:
            fill_rows = []
            raw_count = 0
        if raw_count != len(fill_rows):
            return _record_identity_mismatch(
                conn, intent, "fill rows contain non-object", (state_before,)
            )
        if fill_rows:
            fill_problem = _fill_rows_identity_problem(
                intent, fill_rows, expected_ord_id=str(venue_order_id)
            )
            if fill_problem:
                logger.warning(
                    "real reconcile intent %s fill identity mismatch: %s",
                    intent.get("id"),
                    fill_problem,
                )
                return _record_identity_mismatch(
                    conn, intent, fill_problem, (state_before,)
                )
        applied, held = _apply_fills_for_intent(conn, int(intent["id"]), fill_rows)
        fresh = db.load_submit_intent_by_id(conn, int(intent["id"]))
        conn.commit()
        if fresh is None:
            return applied
        if held or str(fresh.get("state") or "").upper() == "BOOKING_HELD":
            return True
        total = _dec_or_zero(fresh.get("contracts"))
        filled = _dec_or_zero(fresh.get("filled_contracts"))
        acc_fill = _dec_or_zero(row.get("accFillSz"))
        current_state = str(fresh.get("state") or state_before).upper()

        if (
            current_state
            in ("MANUAL_REVIEW", "BOOKING_HELD", "FILLED", "CANCELED", "REJECTED")
        ):
            # 门后/同步期间已被人工或其它路径终结：绝不自动降级或回退状态。
            return bool(applied)
        if raw_state in ("live", "partially_filled") and current_state in (
            "CANCEL_PENDING",
            "CANCEL_SENDING",
        ):
            # 未确认的 live 不得覆盖取消进行中的状态。
            new_state = current_state
        elif raw_state == "filled":
            if total > 0 and filled >= total:
                new_state = "FILLED"
            else:
                if current_state not in db.BOOKING_HELD_SOURCE_STATES:
                    return bool(applied)
                changed = db.update_submit_intent(
                    conn,
                    int(fresh["id"]),
                    state="BOOKING_HELD",
                    last_reason="FILLS_INCOMPLETE",
                    last_detail=(
                        f"raw filled but local filled={filled} < contracts={total}"
                    ),
                    expected_state=current_state,
                )
                conn.commit()
                return bool(changed or applied)
        elif raw_state == "canceled":
            if acc_fill > filled:
                if current_state not in db.BOOKING_HELD_SOURCE_STATES:
                    return bool(applied)
                changed = db.update_submit_intent(
                    conn,
                    int(fresh["id"]),
                    state="BOOKING_HELD",
                    last_reason="FILLS_INCOMPLETE",
                    last_detail=(
                        f"raw canceled accFillSz={acc_fill} but local filled={filled}"
                    ),
                    expected_state=current_state,
                )
                conn.commit()
                return bool(changed or applied)
            new_state = "CANCELED"
        elif raw_state == "partially_filled" or filled > 0 or acc_fill > 0:
            new_state = "PARTIAL"
        else:
            new_state = "OPEN"

        if new_state in ("FILLED", "CANCELED"):
            changed = _set_terminal_state(conn, fresh, new_state)
        else:
            changed = db.update_submit_intent(
                conn,
                int(fresh["id"]),
                state=new_state,
                last_reason=None,
                last_detail=None,
                expected_state=current_state,
            )
            conn.commit()
        return bool(changed or applied)
    finally:
        _close_quietly(owned)


def _sync_terminal_fills(
    conn: Any, intent: dict[str, Any], *, http_client: httpx.Client | None
) -> bool:
    venue_order_id = intent.get("venue_order_id")
    if not venue_order_id:
        return False
    state_before = str(intent.get("state") or "").upper()
    client, owned = _client_for_intent(conn, intent, http_client)
    if client is None:
        return False
    try:
        outcome = client.list_fills(
            str(intent.get("inst_id") or ""),
            ord_id=str(venue_order_id),
            begin_ms=_created_ms(intent.get("created_at")),
        )
        if isinstance(outcome, deepcoin.ReadFailed):
            return False
        data = outcome.data
        if isinstance(data, list):
            rows = data
        elif isinstance(data, dict):
            rows = [data]
        else:
            rows = []
        if rows:
            fill_problem = _fill_rows_identity_problem(
                intent, rows, expected_ord_id=str(venue_order_id)
            )
            if fill_problem:
                logger.warning(
                    "real reconcile terminal intent %s fill identity mismatch: %s",
                    intent.get("id"),
                    fill_problem,
                )
                return _record_identity_mismatch(
                    conn, intent, fill_problem, (state_before,)
                )
        applied, held = _apply_fills_for_intent(conn, int(intent["id"]), rows)
        return bool(applied or held)
    finally:
        _close_quietly(owned)


def _handle_cancel_pending(
    conn: Any, intent: dict[str, Any], *, http_client: httpx.Client | None
) -> bool:
    intent_id = int(intent["id"])
    if not send_allowed():
        db.update_submit_intent(
            conn,
            intent_id,
            last_reason="DEEPCOIN_SUBMIT_DISABLED",
            expected_state="CANCEL_PENDING",
        )
        conn.commit()
        return True
    venue_order_id = intent.get("venue_order_id")
    if not venue_order_id:
        db.update_submit_intent(
            conn,
            intent_id,
            last_reason="CANCEL_NO_ORDER_ID",
            expected_state="CANCEL_PENDING",
        )
        conn.commit()
        return True
    creds = _load_creds_for_intent(conn, intent)
    if creds is None:
        db.update_submit_intent(
            conn,
            intent_id,
            last_reason="ROUTE_INVALID",
            expected_state="CANCEL_PENDING",
        )
        conn.commit()
        return True
    if not db.mark_intent_cancel_sending(conn, intent_id):
        conn.rollback()
        return False
    conn.commit()

    owned: httpx.Client | None = None
    http = http_client
    if http is None:
        http = httpx.Client(timeout=HTTP_TIMEOUT_SEC)
        owned = http
    try:
        client = _make_deepcoin_client(http, creds)
        try:
            result = client.cancel_order(str(intent["inst_id"]), str(venue_order_id))
        except Exception as ex:  # noqa: BLE001
            result = deepcoin.Unknown(f"CLIENT_ERROR:{type(ex).__name__}")
    finally:
        _close_quietly(owned)

    if isinstance(result, deepcoin.Accepted):
        db.update_submit_intent(
            conn,
            intent_id,
            last_reason=None,
            last_detail=None,
            expected_state="CANCEL_SENDING",
        )
        conn.commit()
    elif isinstance(result, deepcoin.Rejected):
        fallback = (
            "PARTIAL" if _dec_or_zero(intent.get("filled_contracts")) > 0 else "OPEN"
        )
        db.update_submit_intent(
            conn,
            intent_id,
            state=fallback,
            last_reason=f"CANCEL_REJECTED:{result.code}"[:64],
            last_detail=str(result.msg)[:4000],
            expected_state="CANCEL_SENDING",
        )
        conn.commit()
    else:
        reason = result.reason if isinstance(result, deepcoin.Unknown) else "UNKNOWN"
        db.update_submit_intent(
            conn,
            intent_id,
            last_reason="CANCEL_SEND_UNKNOWN",
            last_detail=str(reason)[:4000],
            expected_state="CANCEL_SENDING",
        )
        conn.commit()
    logger.info(
        "real reconcile cancel intent=%s ord=%s outcome=%s",
        intent_id,
        venue_order_id,
        result.__class__.__name__,
    )
    return True


def _reconcile_one(
    conn: Any,
    brief: dict[str, Any],
    *,
    now: datetime | None,
    http_client: httpx.Client | None,
) -> bool:
    intent_id = int(brief["id"])
    intent = db.load_submit_intent_by_id(conn, intent_id)
    if intent is None:
        conn.rollback()
        return False
    conn.commit()
    state = str(intent.get("state") or "").upper()
    if state == "BOOKING_HELD":
        return False
    moment = _utc(now) if now is not None else _now_utc()

    updated = False
    if state == "SENDING":
        started_at = intent.get("submit_started_at")
        prepared_at = intent.get("submit_prepared_at")
        if started_at is None and prepared_at is not None:
            # 新路径：本地已准备提交但外部 POST 尚未开始（started_at 空）。
            # 等待 60 秒避免与仍在进行的提交竞争：sender 的 mark_submit_started
            # CAS 与恢复的 reject_prepared_sending_intent 在同一行上互斥。
            prepared_dt = _coerce_utc_datetime(prepared_at)
            if prepared_dt is None:
                return False
            if (moment - prepared_dt).total_seconds() < SENDING_TIMEOUT_SEC:
                return False
            changed = db.reject_prepared_sending_intent(
                conn,
                intent_id,
                "SUBMIT_NOT_STARTED",
                (
                    f"submit prepared at {deepcoin.iso_timestamp(prepared_dt)} but "
                    f"external POST never started within {SENDING_TIMEOUT_SEC:g}s; "
                    "converged locally"
                ),
            )
            if not changed:
                conn.rollback()
                logger.info(
                    "real reconcile intent %s prepared SENDING already converged",
                    intent_id,
                )
                return False
            db.reject_order(
                conn, int(intent.get("order_id") or 0), "SUBMIT_NOT_STARTED"
            )
            conn.commit()
            logger.info(
                "order %s REJECTED: SUBMIT_NOT_STARTED (prepared SENDING converged locally)",
                intent.get("order_id"),
            )
            return True
        # 旧版 SENDING（无新标记）或兼容回填的已开始 SENDING：沿用既有
        # 超时 -> UNKNOWN 语义，永不重发。
        base_raw = intent.get("last_submitted_at")
        base_dt = _coerce_utc_datetime(base_raw) if base_raw is not None else None
        if base_dt is None and started_at is not None:
            base_dt = _coerce_utc_datetime(started_at)
        if base_dt is None:
            return False
        if (moment - base_dt).total_seconds() >= SENDING_TIMEOUT_SEC:
            raw = _raw_dict(intent)
            raw.setdefault("unknown_reason", "SENDING_TIMEOUT")
            raw.setdefault("unknown_search_attempted", [])
            raw.setdefault("unknown_attempts", 0)
            changed = db.update_submit_intent(
                conn,
                intent_id,
                state="UNKNOWN",
                last_reason="SENDING_TIMEOUT",
                last_detail="SENDING older than 60s; never resend",
                raw_last_response=raw,
                expected_state="SENDING",
            )
            conn.commit()
            if not changed:
                return False
            intent = db.load_submit_intent_by_id(conn, intent_id) or intent
            conn.commit()
            state = "UNKNOWN"
            updated = True
        else:
            return False

    if state == "MANUAL_REVIEW":
        # 人工处置终态：自动对账不再推进，须显式 resolve_manual_review_intent。
        return False
    if state == "UNKNOWN":
        return updated or _recover_unknown(
            conn, intent, http_client=http_client, now=moment
        )
    if state in ("OPEN", "PARTIAL", "CANCEL_SENDING"):
        return updated or _sync_bound_intent(conn, intent, http_client=http_client)
    if state == "CANCEL_PENDING":
        return updated or _handle_cancel_pending(conn, intent, http_client=http_client)
    if state in ("FILLED", "CANCELED"):
        return updated or _sync_terminal_fills(conn, intent, http_client=http_client)
    return updated


def _reset_reconcile_rotation() -> None:
    """重置轮转起点（测试用）。"""
    global _reconcile_cursor_id
    _reconcile_cursor_id = 0


def _reconcile_intent_limit(limit: int | None) -> int:
    if limit is not None:
        return max(1, min(int(limit), 200))
    raw = os.environ.get(RECONCILE_INTENT_LIMIT_ENV_VAR, "").strip()
    if not raw:
        return RECONCILE_INTENT_LIMIT_DEFAULT
    try:
        value = int(raw)
    except ValueError:
        return RECONCILE_INTENT_LIMIT_DEFAULT
    return max(1, min(value, 200)) if value > 0 else RECONCILE_INTENT_LIMIT_DEFAULT


def _reconcile_time_budget(time_budget_sec: float | None) -> float:
    """每轮 reconcile 时间预算（秒）。

    参数 ``time_budget_sec`` 仅测试使用；显式传 0 表示极小预算（每轮仍处理
    首个意图后停止）。环境变量非法/非有限/≤0 时回退默认 10 秒。
    """
    if time_budget_sec is not None:
        try:
            value = float(time_budget_sec)
        except (TypeError, ValueError):
            return RECONCILE_TIME_BUDGET_SEC_DEFAULT
        if math.isfinite(value) and value >= 0:
            return value
        return RECONCILE_TIME_BUDGET_SEC_DEFAULT
    raw = os.environ.get(RECONCILE_TIME_BUDGET_SEC_ENV_VAR, "").strip()
    if not raw:
        return RECONCILE_TIME_BUDGET_SEC_DEFAULT
    try:
        value = float(raw)
    except ValueError:
        return RECONCILE_TIME_BUDGET_SEC_DEFAULT
    if not math.isfinite(value) or value <= 0:
        return RECONCILE_TIME_BUDGET_SEC_DEFAULT
    return value


def reconcile_real_intents(
    conn: Any,
    *,
    limit: int | None = None,
    time_budget_sec: float | None = None,
    now: datetime | None = None,
    http_client: httpx.Client | None = None,
) -> int:
    """对账一轮真实执行意图；任何读失败只跳过该意图，不改状态。

    每轮最多处理 ``limit`` 个意图（默认 20，可用
    ``TRADEPULSE_REAL_RECONCILE_INTENT_LIMIT`` 覆盖），并按模块级游标轮转
    起点，避免靠前的长期占用意图饿死靠后的领单/平仓对账。每轮另有时间预算
    （默认 10 秒，可用 ``TRADEPULSE_REAL_RECONCILE_TIME_BUDGET_SEC`` 覆盖）：
    开始下一个意图前若已用时间达到预算则结束本轮，正在处理的意图完成自身
    有界工作；轮转游标停在「本轮实际开始处理的最后一个意图」，未处理意图
    下一轮从其后继续，不会被跳过。
    """
    global _reconcile_cursor_id
    budget = _reconcile_intent_limit(limit)
    time_budget = _reconcile_time_budget(time_budget_sec)
    cursor = _reconcile_cursor_id
    intents = db.list_reconcile_intents(
        conn, limit=budget, after_id=cursor if cursor > 0 else None
    )
    if len(intents) < budget and cursor > 0:
        remaining = budget - len(intents)
        head = db.list_reconcile_intents(conn, limit=remaining)
        for row in head:
            if len(intents) >= budget:
                break
            if int(row["id"]) <= cursor:
                intents.append(row)
    if not intents:
        _reconcile_cursor_id = 0
        return 0
    started_at = time.monotonic()
    updated = 0
    processed_ids: list[int] = []
    last_processed_id: int | None = None
    for brief in intents:
        if (
            last_processed_id is not None
            and (time.monotonic() - started_at) >= time_budget
        ):
            # 预算已到：不再开始下一个意图；已开始的意图已完整处理。
            logger.info(
                "real reconcile time budget %.3fs reached; processed %s intent(s), "
                "stopping round before intent %s",
                time_budget,
                len(processed_ids),
                brief.get("id"),
            )
            break
        brief_id = int(brief["id"])
        # 开始处理即记入游标：即使本轮无更新或抛异常，下一轮也不会卡在同一意图。
        last_processed_id = brief_id
        processed_ids.append(brief_id)
        try:
            if _reconcile_one(
                conn, brief, now=now, http_client=http_client
            ):
                updated += 1
        except Exception:  # noqa: BLE001
            conn.rollback()
            logger.exception("real reconcile intent %s failed", brief.get("id"))
    if last_processed_id is not None:
        _reconcile_cursor_id = last_processed_id
    return updated
