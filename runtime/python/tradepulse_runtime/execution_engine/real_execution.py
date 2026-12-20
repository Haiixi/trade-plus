"""真实执行（Deepcoin USDT 永续）提交路径与只读对账恢复。

第 20 轮（AC-6）：
- 提交：意图必须存在且为 PENDING；先问 Java 准入，再跑 Python 本地守卫与张数
  复核；之后 ``PENDING -> SENDING`` 的 CAS（影响 1 行）+ ``orders.status='SUBMITTED'``
  并在提交后发**唯一一次**下单请求。Accepted / Rejected / Unknown 三种落库。
- 对账：``SENDING`` 超 60 秒收敛为 ``UNKNOWN``；``UNKNOWN`` 按
  ``list_pending -> list_fills(begin=created_at) -> list_history`` 每轮最多一个
  只读请求恢复并绑定 ``ordId``；成交按 ``tradeId`` 去重入账；终态先入账再写；
  撤单只发一次（``CANCEL_PENDING -> CANCEL_SENDING`` CAS）。任何读失败不改变状态。

环境变量：
- ``TRADEPULSE_DEEPCOIN_REAL_SUBMIT_ARMED``（空/false=关）
- ``TRADEPULSE_DEEPCOIN_BASE_URL``（默认 ``https://api.deepcoin.com``）
- 写发送条件 = 武装开 且（基址主机为回环 或 显式 ``TRADEPULSE_ALLOW_MAINNET``），
  否则 ``DEEPCOIN_SUBMIT_DISABLED`` 且零外写；只读查询/对账不受开关影响。
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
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

TERMINAL_STATES = frozenset({"FILLED", "CANCELED", "REJECTED"})
NON_TERMINAL_STATES = frozenset(
    {"PENDING", "SENDING", "UNKNOWN", "OPEN", "PARTIAL", "CANCEL_PENDING", "CANCEL_SENDING", "BOOKING_HELD"}
)
RECOGNIZED_ORDER_STATES = frozenset({"live", "partially_filled", "filled", "canceled"})

_ORDER_STATUS_BY_INTENT = {
    "PENDING": "NEW",
    "SENDING": "SUBMITTED",
    "UNKNOWN": "SUBMITTED",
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
) -> None:
    db.reject_order(conn, order_id, order_reason)
    db.update_submit_intent(
        conn,
        intent_id,
        state="REJECTED",
        last_reason=(intent_reason or order_reason)[:64],
        last_detail=(detail or "")[:4000] or None,
        expected_state="PENDING",
    )
    conn.commit()
    logger.info("order %s REJECTED: %s", order_id, order_reason)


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
                )
                if changed:
                    db.set_order_venue_binding(
                        conn, order_id, result.venue_order_id, "DEEPCOIN"
                    )
                conn.commit()
            except psycopg.errors.UniqueViolation:
                conn.rollback()
                db.update_submit_intent(
                    conn,
                    intent_id,
                    state="BOOKING_HELD",
                    last_reason="VENUE_ORDER_ID_CONFLICT",
                    last_detail=(
                        f"venue_order_id={result.venue_order_id} conflicts with another intent"
                    ),
                    raw_last_response=result.raw,
                )
                conn.commit()
                logger.warning(
                    "order %s intent %s BOOKING_HELD: venue_order_id conflict",
                    order_id,
                    intent_id,
                )
            return
        if isinstance(result, deepcoin.Rejected):
            order_reason = f"VENUE_REJECTED:{result.code}:{result.msg}"
            db.reject_order(conn, order_id, order_reason)
            db.update_submit_intent(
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
            )
            conn.commit()
            logger.info("order %s REJECTED: %s", order_id, order_reason)
            return
        reason = result.reason if isinstance(result, deepcoin.Unknown) else "UNKNOWN"
        db.update_submit_intent(
            conn,
            intent_id,
            state="UNKNOWN",
            last_reason=str(reason)[:64],
            last_detail=str(reason)[:4000],
            raw_last_response={
                "unknown_reason": reason,
                "unknown_search_attempted": [],
            },
        )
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
        mapped = _ORDER_STATUS_BY_INTENT.get(state)
        if mapped:
            db.set_order_status(conn, order_id, mapped)
        conn.commit()
        logger.info("order %s skipped: intent state=%s never resend", order_id, state)
        return

    client_order_id = str(intent.get("client_order_id") or "")
    if not deepcoin.validate_client_order_id(client_order_id):
        _reject_real_intent(
            conn,
            order_id,
            intent_id,
            "CLIENT_ORDER_ID_INVALID",
            detail=f"client_order_id={client_order_id!r}",
        )
        return

    verdict = admission_api.evaluate_order(order_id)
    if not verdict.allowed:
        code = verdict.blocking_code()
        detail = None
        for check in verdict.checks:
            if isinstance(check, dict) and check.get("passed") is False:
                detail = str(check.get("messageZh") or check.get("message") or check.get("detail") or "")
                break
        _reject_real_intent(
            conn,
            order_id,
            intent_id,
            f"ADMISSION_DENIED:{code}",
            intent_reason=code,
            detail=detail,
        )
        return

    reason, detail = evaluate_local_guards(conn, order, intent)
    if reason:
        _reject_real_intent(
            conn, order_id, intent_id, reason, intent_reason=reason, detail=detail
        )
        return

    payload, reason, detail = prepare_order_payload(intent)
    if payload is None or reason:
        _reject_real_intent(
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
        _reject_real_intent(
            conn,
            order_id,
            intent_id,
            "ROUTE_INVALID",
            intent_reason="ROUTE_INVALID",
            detail="connection credentials unavailable",
        )
        return

    # —— 不可逆点：CAS 成功并提交后，任何进程都不得再为该意图发第二张单 ——
    if not db.claim_submit_intent_sending(conn, intent_id):
        conn.rollback()
        logger.info("order %s submit skipped: intent CAS PENDING->SENDING lost", order_id)
        return
    db.mark_submitted(conn, order_id)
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


def _write_unknown_miss(conn: Any, intent: dict[str, Any], attempted: list[str]) -> None:
    raw = _raw_dict(intent)
    if "unknown_reason" not in raw and intent.get("last_reason"):
        raw["unknown_reason"] = intent.get("last_reason")
    raw["unknown_search_attempted"] = attempted
    db.update_submit_intent(
        conn,
        int(intent["id"]),
        state="UNKNOWN",
        expected_state="UNKNOWN",
        raw_last_response=raw,
    )
    conn.commit()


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
        db.update_submit_intent(
            conn,
            int(intent["id"]),
            state="BOOKING_HELD",
            last_reason="VENUE_ORDER_ID_CONFLICT",
            last_detail=f"venue_order_id={ord_id} conflicts with another intent",
            raw_last_response={"venue_order_id": ord_id, "conflict": True},
        )
        conn.commit()
        return False


def _set_terminal_state(conn: Any, intent: dict[str, Any], state: str) -> bool:
    changed = db.update_submit_intent(
        conn,
        int(intent["id"]),
        state=state,
        last_reason=None,
        last_detail=None,
        expected_states=("SENDING", "UNKNOWN", "OPEN", "PARTIAL", "CANCEL_SENDING"),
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
        elif result == "HELD":
            return applied, True
    return applied, False


def _recover_from_fills(
    conn: Any, intent: dict[str, Any], fill_rows: list[dict[str, Any]]
) -> bool:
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


def _recover_unknown(conn: Any, intent: dict[str, Any], *, http_client: httpx.Client | None) -> bool:
    attempted = _unknown_attempted(intent)
    stages = (
        ("pending", "list_pending"),
        ("fills", "list_fills"),
        ("history", "list_history"),
    )
    next_stage: tuple[str, str] | None = None
    for key, name in stages:
        if name not in attempted:
            next_stage = (key, name)
            break
    if next_stage is None:
        return False
    client, owned = _client_for_intent(conn, intent, http_client)
    if client is None:
        return False
    cl_ord_id = str(intent.get("client_order_id") or "")
    inst_id = str(intent.get("inst_id") or "")
    try:
        if next_stage[0] == "pending":
            outcome = client.list_pending(inst_id)
        elif next_stage[0] == "fills":
            outcome = client.list_fills(inst_id, begin_ms=_created_ms(intent.get("created_at")))
        else:
            outcome = client.list_history(inst_id)
        if isinstance(outcome, deepcoin.ReadFailed):
            logger.info(
                "real reconcile intent %s read failed stage=%s reason=%s",
                intent["id"],
                next_stage[1],
                outcome.reason,
            )
            return False
        data = outcome.data if isinstance(outcome, deepcoin.ReadResult) else None
        if isinstance(data, list):
            rows = data
        elif isinstance(data, dict):
            rows = [data]
        else:
            rows = []
        matched = [
            row
            for row in rows
            if isinstance(row, dict)
            and str(row.get("clOrdId") or "") == cl_ord_id
        ]
        if not matched:
            attempted.append(next_stage[1])
            _write_unknown_miss(conn, intent, attempted)
            return False
        if next_stage[0] == "fills":
            return _recover_from_fills(conn, intent, matched)
        return _recover_from_order_row(conn, intent, matched[0])
    finally:
        _close_quietly(owned)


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
        fills_outcome = client.list_fills(inst_id, ord_id=str(venue_order_id))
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
        elif isinstance(data, dict):
            fill_rows = [data]
        else:
            fill_rows = []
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
        if raw_state == "filled" or (total > 0 and filled >= total):
            new_state = "FILLED"
        elif raw_state == "canceled":
            new_state = "CANCELED"
        elif raw_state == "partially_filled" or filled > 0 or acc_fill > 0:
            new_state = "PARTIAL"
        else:
            new_state = "OPEN"
        if state_before == "CANCEL_SENDING" and new_state in ("OPEN", "PARTIAL"):
            new_state = "CANCEL_SENDING"
        if new_state in ("FILLED", "CANCELED"):
            changed = _set_terminal_state(conn, fresh, new_state)
        else:
            changed = db.update_submit_intent(
                conn,
                int(fresh["id"]),
                state=new_state,
                last_reason=None,
                last_detail=None,
                expected_states=(state_before,),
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
    client, owned = _client_for_intent(conn, intent, http_client)
    if client is None:
        return False
    try:
        outcome = client.list_fills(
            str(intent.get("inst_id") or ""), ord_id=str(venue_order_id)
        )
        if isinstance(outcome, deepcoin.ReadFailed):
            return False
        data = outcome.data
        rows = data if isinstance(data, list) else ([data] if isinstance(data, dict) else [])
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

    updated = False
    if state == "SENDING":
        last_submitted = intent.get("last_submitted_at")
        if last_submitted is None:
            return False
        if not isinstance(last_submitted, datetime):
            return False
        last_submitted = _utc(last_submitted)
        moment = _utc(now) if now is not None else datetime.now(timezone.utc)
        if (moment - last_submitted).total_seconds() >= SENDING_TIMEOUT_SEC:
            raw = _raw_dict(intent)
            raw.setdefault("unknown_reason", "SENDING_TIMEOUT")
            raw.setdefault("unknown_search_attempted", [])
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

    if state == "UNKNOWN":
        return updated or _recover_unknown(conn, intent, http_client=http_client)
    if state in ("OPEN", "PARTIAL", "CANCEL_SENDING"):
        return updated or _sync_bound_intent(conn, intent, http_client=http_client)
    if state == "CANCEL_PENDING":
        return updated or _handle_cancel_pending(conn, intent, http_client=http_client)
    if state in ("FILLED", "CANCELED"):
        return updated or _sync_terminal_fills(conn, intent, http_client=http_client)
    return updated


def reconcile_real_intents(
    conn: Any,
    *,
    limit: int = 50,
    now: datetime | None = None,
    http_client: httpx.Client | None = None,
) -> int:
    """对账一轮真实执行意图；任何读失败只跳过该意图，不改状态。"""
    intents = db.list_reconcile_intents(conn, limit=limit)
    updated = 0
    for brief in intents:
        try:
            if _reconcile_one(
                conn, brief, now=now, http_client=http_client
            ):
                updated += 1
        except Exception:  # noqa: BLE001
            conn.rollback()
            logger.exception("real reconcile intent %s failed", brief.get("id"))
    return updated
