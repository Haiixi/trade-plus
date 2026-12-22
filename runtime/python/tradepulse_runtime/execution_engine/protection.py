"""持仓保护执行器（R28-3 / R28-4）：两腿互斥、成交入账、裸仓检测与自动兜底。

职责：
- 对 ``position_protections`` 中需要保护的 REAL 交易任务持仓（**仅本交易**
  ``trade_task_id`` + ``instrument_id`` 的真实持仓，D3 不放宽）挂止损/止盈
  触发单（先 STOP_LOSS 再 TAKE_PROFIT），追踪腿状态并做两腿互斥；
- 任一腿触发后先撤另一腿，再把全部已成交回报按 ``tradeId`` 去重后经
  ``db.apply_protection_fill`` 入既有永续账本（手续费/保证金释放/已实现盈亏
  Decimal 口径与 ``apply_perp_fill`` 共用内核）；
- 裸仓检测与告警事件、可重试失败退避与重试耗尽、FULL_CLOSE 自动兜底
  （经 Java 内部接口创建全平单，Python 绝不自行建 orders/intents）、
  ALERT_ONLY、MANUAL_REVIEW 与人工动作后的新代次重挂；
- 所有交易所写（创建/撤触发单）必须先通过 ``real_execution.send_allowed()``；
  未武装时只做只读查询与本地状态维护；HTTP 绝不在持有门锁的事务内执行。

触发单字段依据 CCXT 源码 ``e6fea731`` 推断；真实触发单行为、clOrdId 回显与
触发后成交查询均未在真实环境验证（AC-7 真实环境验证前不视为已验证）。

环境变量（默认值）：
- ``PROTECTION_SCAN_SEC``（5.0，仅 main 循环节拍）
- ``TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC``（``5,15,60``，末值重复）
- ``TRADEPULSE_PROTECTION_MAX_RETRIES``（3，仅新建保护行缺省，实际以行值为准）
- ``TRADEPULSE_PROTECTION_UNKNOWN_MANUAL_REVIEW_AFTER_SEC``（300）
- ``TRADEPULSE_PROTECTION_NAKED_ALERT_SEC``（300）
- ``TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC``（120）
- ``TRADEPULSE_PROTECTION_SUBMITTING_STALE_SEC``（30）
- ``TRADEPULSE_PROTECTION_SCAN_LIMIT``（50）
- ``TRADEPULSE_PROTECTION_SCAN_TIME_BUDGET_SEC``（10）
"""

from __future__ import annotations

import json
import logging
import math
import os
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
import psycopg

from tradepulse_runtime.execution_engine import (
    admission_api,
    db,
    deepcoin,
    perp_ledger,
    real_execution,
    secrets_crypto,
)

logger = logging.getLogger(__name__)

SCAN_SEC_DEFAULT = 5.0
SCAN_SEC_ENV_VAR = "PROTECTION_SCAN_SEC"
SCAN_LIMIT_DEFAULT = 50
SCAN_LIMIT_ENV_VAR = "TRADEPULSE_PROTECTION_SCAN_LIMIT"
SCAN_TIME_BUDGET_SEC_DEFAULT = 10.0
SCAN_TIME_BUDGET_SEC_ENV_VAR = "TRADEPULSE_PROTECTION_SCAN_TIME_BUDGET_SEC"
RETRY_BACKOFF_ENV_VAR = "TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC"
RETRY_BACKOFF_DEFAULT = (5.0, 15.0, 60.0)
MAX_RETRIES_ENV_VAR = "TRADEPULSE_PROTECTION_MAX_RETRIES"
MAX_RETRIES_DEFAULT = 3
UNKNOWN_MANUAL_REVIEW_AFTER_SEC_ENV_VAR = (
    "TRADEPULSE_PROTECTION_UNKNOWN_MANUAL_REVIEW_AFTER_SEC"
)
UNKNOWN_MANUAL_REVIEW_AFTER_SEC_DEFAULT = 300.0
NAKED_ALERT_SEC_ENV_VAR = "TRADEPULSE_PROTECTION_NAKED_ALERT_SEC"
NAKED_ALERT_SEC_DEFAULT = 300.0
FALLBACK_TIMEOUT_SEC_ENV_VAR = "TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC"
FALLBACK_TIMEOUT_SEC_DEFAULT = 120.0
SUBMITTING_STALE_SEC_ENV_VAR = "TRADEPULSE_PROTECTION_SUBMITTING_STALE_SEC"
SUBMITTING_STALE_SEC_DEFAULT = 30.0
HTTP_TIMEOUT_SEC = 5.0
AUTO_FALLBACK_KEY = "auto-fallback"
# 保护扫描轮转游标：与 real_execution._reconcile_cursor_id 同思路，避免 id 靠后的
# 保护在时间预算有限时被永久饿死。
_protection_scan_cursor_id: int = 0


def _reset_protection_scan_cursor() -> None:
    """重置保护扫描轮转游标（测试用）。"""
    global _protection_scan_cursor_id
    _protection_scan_cursor_id = 0

_ACTIVE_LEG_STATUSES = (
    "PENDING",
    "SUBMITTING",
    "OPEN",
    "TRIGGERED",
    "CANCEL_PENDING",
    "UNKNOWN",
    "CANCEL_UNKNOWN",
)
_TERMINAL_LEG_STATUSES = ("FILLED", "CANCELLED", "REJECTED")

_BASE36_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

_ALLOWED_PROTECTION_UPDATE = frozenset(
    {
        "status",
        "retry_count",
        "next_retry_at",
        "naked_since",
        "last_naked_alert_at",
        "last_error",
        "last_detail",
        "contracts",
        "contract_value",
        "fallback_requested_at",
        "fallback_order_id",
        "closed_at",
        "cancel_requested_at",
        "fallback_mode",
    }
)


# ---------------------------------------------------------------------------
# 环境变量与纯逻辑辅助
# ---------------------------------------------------------------------------


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if not math.isfinite(value) or value < 0:
        return default
    return value


def protection_scan_interval() -> float:
    return _env_float(SCAN_SEC_ENV_VAR, SCAN_SEC_DEFAULT)


def protection_scan_limit(limit: int | None = None) -> int:
    if limit is not None:
        try:
            value = int(limit)
        except (TypeError, ValueError):
            return SCAN_LIMIT_DEFAULT
        return max(1, value)
    raw = os.environ.get(SCAN_LIMIT_ENV_VAR, "").strip()
    if not raw:
        return SCAN_LIMIT_DEFAULT
    try:
        value = int(raw)
    except ValueError:
        return SCAN_LIMIT_DEFAULT
    return max(1, value) if value > 0 else SCAN_LIMIT_DEFAULT


def protection_time_budget(time_budget_sec: float | None = None) -> float:
    if time_budget_sec is not None:
        try:
            value = float(time_budget_sec)
        except (TypeError, ValueError):
            return SCAN_TIME_BUDGET_SEC_DEFAULT
        if math.isfinite(value) and value >= 0:
            return value
        return SCAN_TIME_BUDGET_SEC_DEFAULT
    raw = os.environ.get(SCAN_TIME_BUDGET_SEC_ENV_VAR, "").strip()
    if not raw:
        return SCAN_TIME_BUDGET_SEC_DEFAULT
    try:
        value = float(raw)
    except ValueError:
        return SCAN_TIME_BUDGET_SEC_DEFAULT
    if not math.isfinite(value) or value <= 0:
        return SCAN_TIME_BUDGET_SEC_DEFAULT
    return value


def retry_backoff_seconds() -> tuple[float, ...]:
    """解析重试退避序列；非法/空时回退默认 (5, 15, 60)。"""
    raw = os.environ.get(RETRY_BACKOFF_ENV_VAR, "").strip()
    if not raw:
        return RETRY_BACKOFF_DEFAULT
    values: list[float] = []
    for part in raw.split(","):
        text = part.strip()
        if not text:
            continue
        try:
            value = float(text)
        except ValueError:
            return RETRY_BACKOFF_DEFAULT
        if not math.isfinite(value) or value < 0:
            return RETRY_BACKOFF_DEFAULT
        values.append(value)
    if not values:
        return RETRY_BACKOFF_DEFAULT
    return tuple(values)


def max_retries_default() -> int:
    raw = os.environ.get(MAX_RETRIES_ENV_VAR, "").strip()
    if not raw:
        return MAX_RETRIES_DEFAULT
    try:
        value = int(raw)
    except ValueError:
        return MAX_RETRIES_DEFAULT
    return value if value >= 0 else MAX_RETRIES_DEFAULT


def unknown_manual_review_after_sec() -> float:
    return _env_float(
        UNKNOWN_MANUAL_REVIEW_AFTER_SEC_ENV_VAR,
        UNKNOWN_MANUAL_REVIEW_AFTER_SEC_DEFAULT,
    )


def naked_alert_sec() -> float:
    return _env_float(NAKED_ALERT_SEC_ENV_VAR, NAKED_ALERT_SEC_DEFAULT)


def fallback_timeout_sec() -> float:
    return _env_float(FALLBACK_TIMEOUT_SEC_ENV_VAR, FALLBACK_TIMEOUT_SEC_DEFAULT)


def submitting_stale_sec() -> float:
    return _env_float(SUBMITTING_STALE_SEC_ENV_VAR, SUBMITTING_STALE_SEC_DEFAULT)


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _as_utc(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return _utc(value)
    if isinstance(value, str) and value.strip():
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            return _utc(datetime.fromisoformat(text))
        except ValueError:
            return None
    return None


def _base36(value: Any, width: int) -> str:
    if isinstance(value, bool):
        raise ValueError("base36 value invalid")
    try:
        number = int(value)
    except (TypeError, ValueError) as ex:
        raise ValueError("base36 value invalid") from ex
    if number < 0:
        raise ValueError("base36 value must be non-negative")
    if number == 0:
        text = "0"
    else:
        chars: list[str] = []
        while number > 0:
            number, rem = divmod(number, 36)
            chars.append(_BASE36_ALPHABET[rem])
        text = "".join(reversed(chars))
    if len(text) > width:
        raise ValueError("base36 value too large for width")
    return text.rjust(width, "0")


def format_trigger_client_order_id(
    protection_id: Any, leg_type: str, attempt_no: Any
) -> str:
    """代次客户单号：TPP + base36(protectionId,7) + S/T + base36(attemptNo,3)。"""
    kind = str(leg_type or "").strip().upper()
    if kind == "STOP_LOSS":
        marker = "S"
    elif kind == "TAKE_PROFIT":
        marker = "T"
    else:
        raise ValueError(f"unsupported leg_type: {leg_type!r}")
    text = (
        "TPP"
        + _base36(protection_id, 7)
        + marker
        + _base36(attempt_no, 3)
    )
    if len(text) != 14 or not deepcoin.validate_trigger_client_order_id(text):
        raise ValueError("invalid trigger client_order_id")
    return text


def _close_side_pos(direction: str) -> tuple[str, str, str]:
    """平仓方向映射：LONG -> (SELL, long, sell)；SHORT -> (BUY, short, buy)。"""
    value = str(direction or "").strip().upper()
    if value == "LONG":
        return "SELL", "long", "sell"
    if value == "SHORT":
        return "BUY", "short", "buy"
    raise ValueError(f"unsupported direction: {direction!r}")


def _required_legs(protection: dict[str, Any]) -> list[tuple[str, Decimal]]:
    legs: list[tuple[str, Decimal]] = []
    if protection.get("stop_price") is not None:
        legs.append(("STOP_LOSS", Decimal(str(protection["stop_price"]))))
    if protection.get("take_profit_price") is not None:
        legs.append(("TAKE_PROFIT", Decimal(str(protection["take_profit_price"]))))
    return legs


def plan_retry(
    protection: dict[str, Any],
    *,
    retryable: bool,
    now: datetime,
) -> tuple[str, int, datetime | None]:
    """重试/耗尽判定纯函数：返回 (状态, 新 retry_count, next_retry_at)。"""
    retry_count = int(protection.get("retry_count") or 0)
    raw_max = protection.get("max_retries")
    max_retries = int(raw_max) if raw_max is not None else max_retries_default()
    if retryable and retry_count < max_retries:
        backoff = retry_backoff_seconds()
        delay = backoff[min(retry_count, len(backoff) - 1)] if backoff else 0.0
        return "RETRY_WAIT", retry_count + 1, now + timedelta(seconds=delay)
    return "RETRY_EXHAUSTED", retry_count, None


def unknown_review_due(
    leg: dict[str, Any], now: datetime, *, after_sec: float | None = None
) -> tuple[bool, float]:
    """UNKNOWN/CANCEL_UNKNOWN 超期判定：返回 (是否超期, 已过秒数)。"""
    threshold = unknown_manual_review_after_sec() if after_sec is None else after_sec
    base = _as_utc(
        leg.get("updated_at")
        or leg.get("submitted_at")
        or leg.get("created_at")
    )
    if base is None:
        return False, 0.0
    elapsed = (now - base).total_seconds()
    return elapsed >= threshold, elapsed


def plan_leg_attachment(
    latest_leg: dict[str, Any] | None, desired_contracts: int
) -> str:
    """某腿类型当前代次应执行的动作（纯函数；UNKNOWN 永不重发/不换号新建）。

    返回：``CREATE_NEW`` / ``SUBMIT_PENDING`` / ``SKIP_OPEN`` / ``STOP``。
    """
    if latest_leg is None:
        return "CREATE_NEW"
    status = str(latest_leg.get("status") or "").strip().upper()
    if status == "OPEN":
        try:
            contracts = Decimal(str(latest_leg.get("contracts")))
        except (InvalidOperation, ValueError):
            return "STOP"
        if contracts == Decimal(desired_contracts):
            return "SKIP_OPEN"
        return "STOP"
    if status == "PENDING":
        return "SUBMIT_PENDING"
    if status in ("CANCELLED", "REJECTED"):
        return "CREATE_NEW"
    # UNKNOWN / CANCEL_UNKNOWN / SUBMITTING / TRIGGERED / FILLED：不得重发或换新
    return "STOP"


def compute_naked_reasons(
    protection: dict[str, Any],
    legs: list[dict[str, Any]],
    desired_contracts: int | None,
) -> list[str]:
    """裸仓判定纯函数：返回缺失/失效原因列表；空列表表示保护完整（非裸仓）。"""
    reasons: list[str] = []
    for leg_type, _price in _required_legs(protection):
        type_legs = [l for l in legs if str(l.get("leg_type")) == leg_type]
        if not type_legs:
            reasons.append(f"{leg_type}_MISSING")
            continue
        latest = max(type_legs, key=lambda l: int(l.get("attempt_no") or 0))
        status = str(latest.get("status") or "").strip().upper()
        if status != "OPEN":
            reasons.append(f"{leg_type}_{status}")
            continue
        if desired_contracts is not None:
            try:
                contracts = Decimal(str(latest.get("contracts")))
            except (InvalidOperation, ValueError):
                reasons.append(f"{leg_type}_CONTRACTS_INVALID")
                continue
            if contracts != Decimal(desired_contracts):
                reasons.append(f"{leg_type}_CONTRACTS_MISMATCH")
    return reasons


# ---------------------------------------------------------------------------
# 读取、凭据与门锁事务辅助
# ---------------------------------------------------------------------------


def _load_protection(conn: Any, protection_id: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM position_protections WHERE id = %s",
            (int(protection_id),),
        )
        row = cur.fetchone()
    return dict(row) if row is not None else None


def _load_leg(conn: Any, leg_id: int) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM protection_legs WHERE id = %s", (int(leg_id),)
        )
        row = cur.fetchone()
    return dict(row) if row is not None else None


def _load_legs(conn: Any, protection_id: int) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT * FROM protection_legs
            WHERE protection_id = %s
            ORDER BY id
            """,
            (int(protection_id),),
        )
        return [dict(row) for row in cur.fetchall()]


def _task_positions(conn: Any, protection: dict[str, Any]) -> list[dict[str, Any]]:
    """D3：只读本交易任务（trade_task_id + instrument_id）的真实持仓。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, quantity, avg_price, direction, leverage, margin
            FROM positions
            WHERE trade_task_id = %s
              AND instrument_id = %s
              AND quantity > 0
            ORDER BY id
            """,
            (protection["trade_task_id"], protection["instrument_id"]),
        )
        return [dict(row) for row in cur.fetchall()]


def _task_position_qty(conn: Any, protection: dict[str, Any]) -> Decimal:
    total = Decimal("0")
    for row in _task_positions(conn, protection):
        total += Decimal(str(row["quantity"]))
    return total


def _entry_state(conn: Any, protection: dict[str, Any]) -> str:
    entry_order_id = protection.get("entry_order_id")
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id, status FROM orders WHERE id = %s", (entry_order_id,)
        )
        order_row = cur.fetchone()
        cur.execute(
            """
            SELECT state, filled_contracts
            FROM order_submit_intents
            WHERE order_id = %s
            """,
            (entry_order_id,),
        )
        intent_row = cur.fetchone()
        cur.execute(
            "SELECT COUNT(*) AS n FROM fills WHERE order_id = %s",
            (entry_order_id,),
        )
        fill_count = int(cur.fetchone()["n"])
    order_status = str(order_row["status"]).upper() if order_row else ""
    intent = dict(intent_row) if intent_row else None
    intent_state = str(intent["state"]).upper() if intent else ""
    if intent_state in ("REJECTED", "CANCELED"):
        return "NEVER_FILLED"
    if intent is not None:
        filled = Decimal(str(intent.get("filled_contracts") or 0))
        if intent_state == "FILLED" and filled <= 0:
            return "NEVER_FILLED"
    if order_status in ("CANCELLED", "CANCELED", "REJECTED"):
        return "NEVER_FILLED" if fill_count == 0 else "FILLED"
    if intent_state in (
        "PENDING",
        "SENDING",
        "UNKNOWN",
        "OPEN",
        "PARTIAL",
        "BOOKING_HELD",
        "MANUAL_REVIEW",
    ) or order_status == "NEW":
        return "IN_FLIGHT"
    if intent_state == "FILLED" or order_status == "FILLED":
        return "FILLED"
    if order_status == "SUBMITTED":
        return "IN_FLIGHT"
    return "UNKNOWN"


def _spec_from_intent(conn: Any, protection: dict[str, Any]) -> dict[str, Any] | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT spec_json FROM order_submit_intents WHERE order_id = %s",
            (protection.get("entry_order_id"),),
        )
        row = cur.fetchone()
    if row is None:
        return None
    spec = row.get("spec_json")
    if isinstance(spec, str):
        try:
            spec = json.loads(spec)
        except ValueError:
            return None
    return spec if isinstance(spec, dict) else None


def _spec_from_exchange(
    client: Any, protection: dict[str, Any]
) -> dict[str, Any] | None:
    if client is None:
        return None
    try:
        outcome = client.get_instruments("SWAP", protection["inst_id"])
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(outcome, deepcoin.ReadResult):
        return None
    data = outcome.data
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict) and str(item.get("instId")) == str(
                protection["inst_id"]
            ):
                return item
    return None


def _resolve_spec(
    conn: Any, protection: dict[str, Any], client: Any
) -> dict[str, Decimal | None]:
    spec = _spec_from_intent(conn, protection)
    tick_raw = spec.get("tickSz") if isinstance(spec, dict) else None
    ct_val_raw = spec.get("ctVal") if isinstance(spec, dict) else None
    if tick_raw is None or ct_val_raw is None:
        exchange_spec = _spec_from_exchange(client, protection)
        if isinstance(exchange_spec, dict):
            if tick_raw is None:
                tick_raw = exchange_spec.get("tickSz")
            if ct_val_raw is None:
                ct_val_raw = exchange_spec.get("ctVal")
    tick_sz: Decimal | None = None
    ct_val: Decimal | None = None
    try:
        if tick_raw is not None:
            tick_sz = Decimal(str(tick_raw))
    except InvalidOperation:
        tick_sz = None
    try:
        if ct_val_raw is not None:
            ct_val = Decimal(str(ct_val_raw))
    except InvalidOperation:
        ct_val = None
    if tick_sz is not None and (not tick_sz.is_finite() or tick_sz <= 0):
        tick_sz = None
    if ct_val is not None and (not ct_val.is_finite() or ct_val <= 0):
        ct_val = None
    stored = protection.get("contract_value")
    contract_value: Decimal | None = None
    if stored is not None:
        try:
            contract_value = Decimal(str(stored))
        except InvalidOperation:
            contract_value = None
        if contract_value is not None and (
            not contract_value.is_finite() or contract_value <= 0
        ):
            contract_value = None
    if contract_value is None:
        contract_value = ct_val
    return {"tick_sz": tick_sz, "contract_value": contract_value}


def _load_creds(conn: Any, connection_id: Any) -> deepcoin.DeepcoinCredentials | None:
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
        pass_enc = row.get("passphrase_enc")
        passphrase = secrets_crypto.open(str(pass_enc)) if pass_enc else ""
    except Exception:  # noqa: BLE001
        return None
    if not api_key or not api_secret or not passphrase:
        return None
    return deepcoin.DeepcoinCredentials(api_key, api_secret, passphrase)


def _client_for_protection(
    conn: Any, protection: dict[str, Any], injected: Any
) -> tuple[Any, httpx.Client | None]:
    if injected is not None:
        return injected, None
    creds = _load_creds(conn, protection.get("connection_id"))
    if creds is None:
        return None, None
    http = httpx.Client(timeout=HTTP_TIMEOUT_SEC)
    client = deepcoin.DeepcoinClient(
        http, base_url=real_execution.deepcoin_base_url(), creds=creds
    )
    return client, http


def _insert_event(
    cur: Any,
    protection_id: int,
    leg_id: int | None,
    event_type: str,
    detail: dict[str, Any] | None = None,
    *,
    actor: str = "SYSTEM",
    reason: str | None = None,
) -> None:
    payload = json.dumps(detail or {}, ensure_ascii=False, default=str)
    cur.execute(
        """
        INSERT INTO protection_events (
            protection_id, leg_id, event_type, detail, actor, reason
        ) VALUES (%s, %s, %s, %s::jsonb, %s, %s)
        """,
        (
            int(protection_id),
            None if leg_id is None else int(leg_id),
            str(event_type),
            payload,
            str(actor)[:64],
            str(reason)[:500] if reason else None,
        ),
    )


def _update_protection_row(cur: Any, protection_id: int, **fields: Any) -> None:
    unknown = set(fields) - _ALLOWED_PROTECTION_UPDATE
    if unknown:
        raise ValueError(f"unsupported protection fields: {sorted(unknown)}")
    sets: list[str] = []
    params: list[Any] = []
    for name, value in fields.items():
        if name == "last_error":
            sets.append("last_error = %s")
            params.append(None if value is None else str(value)[:64])
        elif name == "last_detail":
            sets.append("last_detail = %s")
            params.append(None if value is None else str(value)[:4000])
        else:
            sets.append(f"{name} = %s")
            params.append(value)
    sets.append("updated_at = NOW()")
    params.append(int(protection_id))
    cur.execute(
        f"UPDATE position_protections SET {', '.join(sets)} WHERE id = %s",
        params,
    )


@contextmanager
def _locked_protection(conn: Any, protection_id: int):
    """取账户门→桶门后 FOR UPDATE 保护行；异常回滚并上抛。"""
    pid = int(protection_id)
    hint = _load_protection(conn, pid)
    if hint is None:
        conn.rollback()
        raise LookupError(f"protection id={pid} not found")
    account_id = int(hint["account_id"])
    keys = db.resolve_protection_bucket_keys(conn, hint)
    accounts = {account_id}
    accounts.update(account for account, _ in keys)
    db.lock_execution_gates(conn, accounts, keys)
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT * FROM position_protections WHERE id = %s FOR UPDATE",
            (pid,),
        )
        row = cur.fetchone()
        if row is None:
            conn.rollback()
            raise LookupError(f"protection id={pid} not found")
        fresh = dict(row)
        if int(fresh["account_id"]) != account_id:
            conn.rollback()
            raise db.BucketGateError(
                f"protection id={pid} account changed under gate: "
                f"{account_id} -> {fresh['account_id']}"
            )
        fresh_keys = db.resolve_protection_bucket_keys(conn, fresh)
        if fresh_keys != keys:
            conn.rollback()
            raise db.BucketGateError(
                f"protection id={pid} bucket keys changed under gate"
            )
        yield cur, fresh
    except Exception:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise
    finally:
        try:
            cur.close()
        except Exception:  # noqa: BLE001
            pass


def _lock_leg_row(cur: Any, leg_id: int) -> dict[str, Any] | None:
    cur.execute(
        "SELECT * FROM protection_legs WHERE id = %s FOR UPDATE", (int(leg_id),)
    )
    row = cur.fetchone()
    return dict(row) if row is not None else None


def _update_leg_order_status(cur: Any, leg_row: dict[str, Any], status: str) -> None:
    order_id = leg_row.get("order_id")
    if order_id is None:
        return
    cur.execute(
        "UPDATE orders SET status = %s, updated_at = NOW() WHERE id = %s",
        (status, int(order_id)),
    )


def _ensure_leg_order_row(
    cur: Any, protection: dict[str, Any], leg_row: dict[str, Any]
) -> int:
    """保护腿本地 orders 行（[D]：PROTECTION / LIVE / CLOSE / 永不为 NEW）。"""
    existing = leg_row.get("order_id")
    if existing is not None:
        return int(existing)
    entry_order_id = protection.get("entry_order_id")
    cur.execute(
        """
        SELECT strategy_id, allocation_id, connection_id
        FROM orders
        WHERE id = %s
        """,
        (entry_order_id,),
    )
    entry = dict(cur.fetchone() or {})
    allocation_id = protection.get("allocation_id")
    if allocation_id is None:
        allocation_id = entry.get("allocation_id")
    strategy_id = entry.get("strategy_id")
    connection_id = protection.get("connection_id") or entry.get("connection_id")
    side_upper, _pos_lower, _side_lower = _close_side_pos(protection["direction"])
    cur.execute(
        """
        INSERT INTO orders (
            public_id, account_id, instrument_id, side, quantity, price,
            status, mode, strategy_id, allocation_id, client_order_id,
            connection_id, venue, venue_order_id, direction, position_effect,
            leverage, margin, order_source, order_type, limit_price,
            trade_task_id, auto_executed, created_at, updated_at
        ) VALUES (
            %s::uuid, %s, %s, %s, %s, %s,
            'SUBMITTED', 'LIVE', %s, %s, %s,
            %s, 'DEEPCOIN', %s, %s, 'CLOSE',
            %s, NULL, 'PROTECTION', 'MARKET', NULL,
            %s, FALSE, NOW(), NOW()
        )
        RETURNING id
        """,
        (
            str(uuid.uuid4()),
            protection["account_id"],
            protection["instrument_id"],
            side_upper,
            Decimal(str(leg_row["base_quantity"])),
            Decimal(str(leg_row["trigger_price"])),
            strategy_id,
            allocation_id,
            leg_row["client_order_id"],
            connection_id,
            leg_row.get("venue_order_id"),
            protection["direction"],
            int(protection["leverage"]),
            protection["trade_task_id"],
        ),
    )
    order_id = int(cur.fetchone()["id"])
    cur.execute(
        """
        UPDATE protection_legs
        SET order_id = %s, updated_at = NOW()
        WHERE id = %s
        """,
        (order_id, int(leg_row["id"])),
    )
    return order_id


# ---------------------------------------------------------------------------
# 交易所只读查询辅助
# ---------------------------------------------------------------------------


class _ExchangeReads:
    """一次扫描内共享的触发单挂单/历史只读结果（失败不改变状态）。"""

    def __init__(self, client: Any, inst_id: str):
        self.client = client
        self.inst_id = str(inst_id)
        self._pending: list[dict[str, Any]] | None = None
        self._history: list[dict[str, Any]] | None = None
        self.pending_failed: str | None = None
        self.history_failed: str | None = None

    def pending(self) -> list[dict[str, Any]] | None:
        if self._pending is not None or self.pending_failed is not None:
            return self._pending
        if self.client is None:
            self.pending_failed = "CLIENT_UNAVAILABLE"
            return None
        try:
            outcome = self.client.list_trigger_pending(self.inst_id)
        except Exception as ex:  # noqa: BLE001
            outcome = deepcoin.ReadFailed(f"CLIENT_ERROR:{type(ex).__name__}")
        data = None
        if isinstance(outcome, deepcoin.ReadResult):
            data = outcome.data
        elif isinstance(outcome, list):
            data = outcome
        if isinstance(data, list):
            self._pending = [r for r in data if isinstance(r, dict)]
        else:
            self.pending_failed = getattr(outcome, "reason", "READ_FAILED")
        return self._pending

    def history(self) -> list[dict[str, Any]] | None:
        if self._history is not None or self.history_failed is not None:
            return self._history
        if self.client is None:
            self.history_failed = "CLIENT_UNAVAILABLE"
            return None
        try:
            outcome = self.client.list_trigger_history(self.inst_id)
        except Exception as ex:  # noqa: BLE001
            outcome = deepcoin.ReadFailed(f"CLIENT_ERROR:{type(ex).__name__}")
        data = None
        if isinstance(outcome, deepcoin.ReadResult):
            data = outcome.data
        elif isinstance(outcome, list):
            data = outcome
        if isinstance(data, list):
            self._history = [r for r in data if isinstance(r, dict)]
        else:
            self.history_failed = getattr(outcome, "reason", "READ_FAILED")
        return self._history


def _match_trigger_row(
    rows: list[dict[str, Any]] | None, leg: dict[str, Any]
) -> dict[str, Any] | None:
    """按 venue_order_id 或（响应回显时）clOrdId 匹配；不得凭 side/sz/价格推断。"""
    if not rows:
        return None
    venue = str(leg.get("venue_order_id") or "")
    client_id = str(leg.get("client_order_id") or "")
    for row in rows:
        if not isinstance(row, dict):
            continue
        ord_id = str(row.get("ordId") or "")
        row_cl = row.get("clOrdId")
        row_cl_text = "" if row_cl is None else str(row_cl)
        if venue:
            if ord_id != venue:
                continue
            if row_cl_text and row_cl_text != client_id:
                continue
            return row
        if row_cl_text and row_cl_text == client_id:
            return row
        # 既无 venue_order_id 又无回显 clOrdId：不推断为已创建
    return None


def _history_row_cancelled(row: dict[str, Any]) -> bool:
    raw = row.get("triggerTime")
    if raw is None or str(raw).strip() == "":
        return False
    try:
        return int(str(raw)) == 0
    except ValueError:
        return False


def _fetch_fills(
    client: Any, inst_id: str, leg: dict[str, Any]
) -> list[dict[str, Any]] | None:
    if client is None or not leg.get("venue_order_id"):
        return None
    try:
        outcome = client.list_fills(
            str(inst_id),
            ord_id=str(leg["venue_order_id"]),
            begin_ms=1,
        )
    except Exception:  # noqa: BLE001
        return None
    if isinstance(outcome, deepcoin.ReadResult):
        data = outcome.data
    elif isinstance(outcome, (list, dict)):
        data = outcome
    else:
        return None
    if isinstance(data, list):
        return [dict(item) for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        return [dict(data)]
    return []


def _get_order_state(client: Any, inst_id: str, ord_id: Any) -> str | None:
    if client is None or not ord_id:
        return None
    try:
        outcome = client.get_order(str(inst_id), str(ord_id))
    except Exception:  # noqa: BLE001
        return "READ_FAILED"
    if not isinstance(outcome, deepcoin.ReadResult):
        return "READ_FAILED"
    data = outcome.data
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        rows = [data]
    else:
        rows = []
    if not rows:
        return "NOT_FOUND"
    first = rows[0]
    if not isinstance(first, dict):
        return "NOT_FOUND"
    state = str(first.get("state") or "").strip().lower()
    return state or "UNKNOWN"


# ---------------------------------------------------------------------------
# 状态迁移与事件
# ---------------------------------------------------------------------------


def _set_manual_review(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    error: str,
    detail: str | None = None,
    counts: dict[str, int],
    event_type: str = "leg_reconciled",
    event_detail: dict[str, Any] | None = None,
    leg_id: int | None = None,
) -> bool:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        status = str(fresh["status"]).upper()
        if status in ("CLOSED", "VOIDED"):
            conn.commit()
            return False
        transitioned = status != "MANUAL_REVIEW"
        _update_protection_row(
            cur,
            protection_id,
            status="MANUAL_REVIEW",
            last_error=error,
            last_detail=detail,
        )
        if transitioned or str(fresh.get("last_error") or "") != error:
            payload = {"error": error}
            if event_detail:
                payload.update(event_detail)
            _insert_event(
                cur,
                protection_id,
                leg_id,
                event_type,
                payload,
                reason=detail,
            )
            if transitioned:
                counts["manual_review"] += 1
        conn.commit()
        return transitioned


def _schedule_retry_locked(
    cur: Any,
    protection: dict[str, Any],
    leg_id: int | None,
    *,
    now: datetime,
    counts: dict[str, int],
    reason: str,
    retryable: bool,
    detail: dict[str, Any] | None = None,
) -> str:
    grant = int(protection.get("retry_count") or 0)
    new_state, new_count, next_at = plan_retry(
        protection, retryable=retryable, now=now
    )
    payload = {"legId": leg_id, "reason": reason, "retryable": retryable}
    if detail:
        payload.update(detail)
    if new_state == "RETRY_WAIT":
        _update_protection_row(
            cur,
            protection["id"],
            status="RETRY_WAIT",
            retry_count=new_count,
            next_retry_at=next_at,
            last_error=reason,
            last_detail=str((detail or {}).get("msg") or reason),
        )
        payload.update(
            {
                "retryCount": new_count,
                "maxRetries": int(
                    protection.get("max_retries")
                    if protection.get("max_retries") is not None
                    else max_retries_default()
                ),
                "nextRetryAt": next_at.isoformat() if next_at else None,
            }
        )
        _insert_event(
            cur, protection["id"], leg_id, "retry_scheduled", payload, reason=reason
        )
        counts["retry_scheduled"] += 1
        return "RETRY_WAIT"
    _update_protection_row(
        cur,
        protection["id"],
        status="RETRY_EXHAUSTED",
        retry_count=grant,
        next_retry_at=None,
        last_error=reason,
        last_detail=str((detail or {}).get("msg") or reason),
    )
    payload.update(
        {
            "retryCount": new_count,
            "maxRetries": int(
                protection.get("max_retries")
                if protection.get("max_retries") is not None
                else max_retries_default()
            ),
        }
    )
    _insert_event(
        cur, protection["id"], leg_id, "retry_exhausted", payload, reason=reason
    )
    counts["retry_exhausted"] += 1
    return "RETRY_EXHAUSTED"


def _persist_contract_progress(
    conn: Any,
    protection_id: int,
    desired_contracts: int,
    contract_value: Decimal,
    now: datetime,
) -> None:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if str(fresh["status"]).upper() in ("CLOSED", "VOIDED"):
            conn.commit()
            return
        fields: dict[str, Any] = {}
        try:
            old_contracts = (
                None
                if fresh.get("contracts") is None
                else Decimal(str(fresh["contracts"]))
            )
        except InvalidOperation:
            old_contracts = None
        if old_contracts != Decimal(desired_contracts):
            fields["contracts"] = Decimal(desired_contracts)
        try:
            old_cv = (
                None
                if fresh.get("contract_value") is None
                else Decimal(str(fresh["contract_value"]))
            )
        except InvalidOperation:
            old_cv = None
        if old_cv != contract_value:
            fields["contract_value"] = contract_value
        if fields:
            _update_protection_row(cur, protection_id, **fields)
        conn.commit()


def _transition_attach_started(
    conn: Any, protection_id: int, *, now: datetime, counts: dict[str, int]
) -> None:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if str(fresh["status"]).upper() != "PENDING":
            conn.commit()
            return
        _update_protection_row(cur, protection_id, status="ATTACHING")
        _insert_event(
            cur,
            protection_id,
            None,
            "attach_started",
            {"retry": False},
        )
        counts["attach_started"] += 1
        conn.commit()


def _transition_retry_to_attaching(
    conn: Any, protection_id: int, *, now: datetime, counts: dict[str, int]
) -> None:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if str(fresh["status"]).upper() != "RETRY_WAIT":
            conn.commit()
            return
        _update_protection_row(
            cur, protection_id, status="ATTACHING", next_retry_at=None
        )
        _insert_event(
            cur,
            protection_id,
            None,
            "attach_started",
            {
                "retry": True,
                "retryCount": int(fresh.get("retry_count") or 0),
            },
        )
        counts["attach_started"] += 1
        conn.commit()


# ---------------------------------------------------------------------------
# 腿状态迁移辅助
# ---------------------------------------------------------------------------


def _mark_leg_triggered(
    conn: Any,
    protection_id: int,
    leg_id: int,
    *,
    ord_id: str | None,
    now: datetime,
    source: str,
    counts: dict[str, int],
) -> bool:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        leg = _lock_leg_row(cur, leg_id)
        if leg is None:
            conn.commit()
            return False
        status = str(leg["status"]).upper()
        if status not in (
            "OPEN",
            "UNKNOWN",
            "CANCEL_PENDING",
            "CANCEL_UNKNOWN",
            "SUBMITTING",
        ):
            conn.commit()
            return False
        venue = str(ord_id or leg.get("venue_order_id") or "")
        if not venue and status == "UNKNOWN":
            conn.commit()
            return False
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'TRIGGERED',
                venue_order_id = COALESCE(venue_order_id, %s),
                triggered_at = COALESCE(triggered_at, %s),
                error_code = NULL,
                last_error = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (venue or None, now, leg_id),
        )
        if leg.get("order_id") is None:
            leg_for_order = dict(leg)
            leg_for_order["venue_order_id"] = venue or leg.get("venue_order_id")
            _ensure_leg_order_row(cur, fresh, leg_for_order)
        detail = {
            "legId": leg_id,
            "legType": leg["leg_type"],
            "previousStatus": status,
            "ordId": venue,
            "source": source,
            "contracts": str(leg["contracts"]),
        }
        _insert_event(cur, protection_id, leg_id, "leg_triggered", detail)
        if source.startswith("reconcile"):
            _insert_event(
                cur,
                protection_id,
                leg_id,
                "leg_reconciled",
                {"outcome": "triggered", "source": source, "ordId": venue},
            )
        p_status = str(fresh["status"]).upper()
        if p_status in (
            "PENDING",
            "ATTACHING",
            "ATTACHED",
            "RETRY_WAIT",
            "RETRY_EXHAUSTED",
            "ALERT_ONLY",
        ):
            _update_protection_row(
                cur, protection_id, status="TRIGGERED", next_retry_at=None
            )
        counts["legs_triggered"] += 1
        conn.commit()
        return True


def _mark_leg_external_cancel(
    conn: Any,
    protection_id: int,
    leg_id: int,
    *,
    now: datetime,
    counts: dict[str, int],
    source: str = "venue_history",
) -> bool:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        leg = _lock_leg_row(cur, leg_id)
        if leg is None or str(leg["status"]).upper() != "OPEN":
            conn.commit()
            return False
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED',
                cancelled_at = COALESCE(cancelled_at, %s),
                error_code = 'CANCELLED_EXTERNALLY',
                last_error = 'CANCELLED_EXTERNALLY',
                updated_at = NOW()
            WHERE id = %s
            """,
            (now, leg_id),
        )
        _update_leg_order_status(cur, leg, "CANCELLED")
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_cancelled_externally",
            {
                "legId": leg_id,
                "legType": leg["leg_type"],
                "ordId": leg.get("venue_order_id"),
                "source": source,
            },
        )
        counts["legs_cancelled_externally"] += 1
        p_status = str(fresh["status"]).upper()
        if p_status in ("ATTACHING", "ATTACHED", "RETRY_WAIT"):
            _schedule_retry_locked(
                cur,
                fresh,
                leg_id,
                now=now,
                counts=counts,
                reason="CANCELLED_EXTERNALLY",
                retryable=True,
                detail={"legType": leg["leg_type"], "msg": "cancelled externally"},
            )
        conn.commit()
        return True


def _mark_leg_cancelled_local(
    conn: Any,
    protection_id: int,
    leg_id: int,
    *,
    now: datetime,
    counts: dict[str, int],
    reason: str,
    sibling: bool = False,
) -> bool:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        leg = _lock_leg_row(cur, leg_id)
        if leg is None or str(leg["status"]).upper() != "PENDING":
            conn.commit()
            return False
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED',
                cancelled_at = COALESCE(cancelled_at, %s),
                last_error = %s,
                updated_at = NOW()
            WHERE id = %s
            """,
            (now, f"CANCELLED_LOCAL:{reason}"[:4000], leg_id),
        )
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_cancelled",
            {
                "legId": leg_id,
                "legType": leg["leg_type"],
                "reason": reason,
                "neverSubmitted": True,
            },
            reason=reason,
        )
        if sibling:
            _insert_event(
                cur,
                protection_id,
                leg_id,
                "sibling_cancelled",
                {
                    "legId": leg_id,
                    "legType": leg["leg_type"],
                    "outcome": "CANCELLED",
                    "reason": reason,
                },
                reason=reason,
            )
        counts["legs_cancelled"] += 1
        conn.commit()
        return True


def _convert_submitting_to_unknown(
    conn: Any, protection_id: int, leg_id: int, now: datetime, counts: dict[str, int]
) -> str:
    with _locked_protection(conn, protection_id) as (cur, _fresh):
        leg = _lock_leg_row(cur, leg_id)
        if leg is None or str(leg["status"]).upper() != "SUBMITTING":
            status = str(leg["status"]).upper() if leg else ""
            conn.commit()
            return status
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'UNKNOWN',
                last_error = 'SUBMITTING_INTERRUPTED',
                updated_at = NOW()
            WHERE id = %s
            """,
            (leg_id,),
        )
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_unknown",
            {
                "reason": "SUBMITTING_INTERRUPTED",
                "clientOrderId": leg["client_order_id"],
                "legType": leg["leg_type"],
                "attemptNo": int(leg["attempt_no"]),
            },
        )
        counts["legs_unknown"] += 1
        conn.commit()
        return "UNKNOWN"


def _convert_cancel_pending_to_unknown(
    conn: Any, protection_id: int, leg_id: int, now: datetime, counts: dict[str, int]
) -> str:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        leg = _lock_leg_row(cur, leg_id)
        if leg is None or str(leg["status"]).upper() != "CANCEL_PENDING":
            status = str(leg["status"]).upper() if leg else ""
            conn.commit()
            return status
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCEL_UNKNOWN',
                last_error = 'CANCEL_PENDING_INTERRUPTED',
                updated_at = NOW()
            WHERE id = %s
            """,
            (leg_id,),
        )
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_cancel_unknown",
            {
                "reason": "CANCEL_PENDING_INTERRUPTED",
                "clientOrderId": leg["client_order_id"],
                "ordId": leg.get("venue_order_id"),
            },
        )
        counts["leg_cancel_unknown"] += 1
        p_status = str(fresh["status"]).upper()
        if p_status not in ("CLOSED", "VOIDED", "MANUAL_REVIEW"):
            _update_protection_row(
                cur,
                protection_id,
                status="MANUAL_REVIEW",
                last_error="CANCEL_UNKNOWN",
                last_detail=f"legId={leg_id} interrupted cancel",
            )
            counts["manual_review"] += 1
        conn.commit()
        return "CANCEL_UNKNOWN"


# ---------------------------------------------------------------------------
# UNKNOWN / CANCEL_UNKNOWN 只读查证
# ---------------------------------------------------------------------------


def _resolve_unknown_open(
    conn: Any,
    protection_id: int,
    leg_id: int,
    row: dict[str, Any],
    *,
    now: datetime,
    counts: dict[str, int],
) -> None:
    venue = str(row.get("ordId") or "")
    if not venue:
        return
    with _locked_protection(conn, protection_id) as (cur, fresh):
        leg = _lock_leg_row(cur, leg_id)
        if leg is None or str(leg["status"]).upper() != "UNKNOWN":
            conn.commit()
            return
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'OPEN',
                venue_order_id = %s,
                opened_at = COALESCE(opened_at, %s),
                error_code = NULL,
                last_error = NULL,
                raw_last_response = %s::jsonb,
                updated_at = NOW()
            WHERE id = %s
            """,
            (
                venue,
                now,
                json.dumps(row, ensure_ascii=False, default=str),
                leg_id,
            ),
        )
        leg_updated = dict(leg)
        leg_updated.update({"venue_order_id": venue, "status": "OPEN"})
        order_id = _ensure_leg_order_row(cur, fresh, leg_updated)
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_reconciled",
            {
                "outcome": "open",
                "venueOrderId": venue,
                "ordersId": order_id,
                "clientOrderId": leg["client_order_id"],
            },
        )
        counts["legs_reconciled"] += 1
        conn.commit()


def _rearm_applied_since(cur: Any, protection_id: int, leg: dict[str, Any]) -> bool:
    """自该腿进入未决状态以来，是否存在已应用的 REARM 人工动作。"""
    base = leg.get("updated_at") or leg.get("created_at")
    if base is None:
        return False
    cur.execute(
        """
        SELECT 1 FROM protection_actions
        WHERE protection_id = %s
          AND action = 'REARM'
          AND status = 'APPLIED'
          AND applied_at IS NOT NULL
          AND applied_at >= %s
        LIMIT 1
        """,
        (int(protection_id), base),
    )
    return cur.fetchone() is not None


def _resolve_unknown_cancelled(
    conn: Any,
    protection_id: int,
    leg_id: int,
    *,
    now: datetime,
    counts: dict[str, int],
) -> None:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        leg = _lock_leg_row(cur, leg_id)
        if leg is None or str(leg["status"]).upper() != "UNKNOWN":
            conn.commit()
            return
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED',
                cancelled_at = COALESCE(cancelled_at, %s),
                error_code = 'UNKNOWN_RESOLVED_CANCELLED',
                last_error = 'UNKNOWN_RESOLVED_CANCELLED',
                updated_at = NOW()
            WHERE id = %s
            """,
            (now, leg_id),
        )
        _update_leg_order_status(cur, leg, "CANCELLED")
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_reconciled",
            {
                "outcome": "cancelled",
                "clientOrderId": leg["client_order_id"],
                "ordId": leg.get("venue_order_id"),
            },
        )
        counts["legs_reconciled"] += 1
        p_status = str(fresh["status"]).upper()
        if not _rearm_applied_since(cur, protection_id, leg) and p_status not in (
            "CLOSED",
            "VOIDED",
            "MANUAL_REVIEW",
        ):
            _update_protection_row(
                cur,
                protection_id,
                status="MANUAL_REVIEW",
                last_error="UNKNOWN_RESOLVED_CANCELLED",
                last_detail=f"legId={leg_id} resolved cancelled after UNKNOWN",
            )
            counts["manual_review"] += 1
        conn.commit()


def _resolve_unknown_not_created(
    conn: Any,
    protection_id: int,
    leg_id: int,
    *,
    now: datetime,
    counts: dict[str, int],
) -> None:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        leg = _lock_leg_row(cur, leg_id)
        if leg is None or str(leg["status"]).upper() != "UNKNOWN":
            conn.commit()
            return
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'REJECTED',
                error_code = 'UNKNOWN_RESOLVED_NOT_CREATED',
                last_error = 'UNKNOWN_RESOLVED_NOT_CREATED',
                raw_last_response = %s::jsonb,
                updated_at = NOW()
            WHERE id = %s
            """,
            (
                json.dumps(
                    {"verification": "not_created", "verifiedAt": now.isoformat()},
                    ensure_ascii=False,
                ),
                leg_id,
            ),
        )
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_reconciled",
            {
                "outcome": "not_created",
                "clientOrderId": leg["client_order_id"],
                "errorCode": "UNKNOWN_RESOLVED_NOT_CREATED",
            },
        )
        counts["legs_reconciled"] += 1
        p_status = str(fresh["status"]).upper()
        if not _rearm_applied_since(cur, protection_id, leg) and p_status not in (
            "CLOSED",
            "VOIDED",
            "MANUAL_REVIEW",
        ):
            _update_protection_row(
                cur,
                protection_id,
                status="MANUAL_REVIEW",
                last_error="UNKNOWN_RESOLVED_NOT_CREATED",
                last_detail=f"legId={leg_id} proven not created; REARM required",
            )
            counts["manual_review"] += 1
        conn.commit()


def _resolve_cancel_unknown_cancelled(
    conn: Any,
    protection_id: int,
    leg_id: int,
    *,
    now: datetime,
    counts: dict[str, int],
) -> None:
    with _locked_protection(conn, protection_id) as (cur, _fresh):
        leg = _lock_leg_row(cur, leg_id)
        if leg is None or str(leg["status"]).upper() != "CANCEL_UNKNOWN":
            conn.commit()
            return
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED',
                cancelled_at = COALESCE(cancelled_at, %s),
                last_error = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (now, leg_id),
        )
        _update_leg_order_status(cur, leg, "CANCELLED")
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_reconciled",
            {
                "outcome": "cancelled",
                "source": "cancel_unknown_reconcile",
                "ordId": leg.get("venue_order_id"),
            },
        )
        counts["legs_reconciled"] += 1
        conn.commit()


def _check_unknown_timeout(
    conn: Any,
    protection_id: int,
    leg: dict[str, Any],
    *,
    now: datetime,
    counts: dict[str, int],
    kind: str,
) -> None:
    due, elapsed = unknown_review_due(leg, now)
    if not due:
        return
    leg_id = int(leg["id"])
    with _locked_protection(conn, protection_id) as (cur, fresh):
        leg_row = _lock_leg_row(cur, leg_id)
        if leg_row is None or str(leg_row["status"]).upper() not in (
            "UNKNOWN",
            "CANCEL_UNKNOWN",
        ):
            conn.commit()
            return
        p_status = str(fresh["status"]).upper()
        if p_status in ("CLOSED", "VOIDED"):
            conn.commit()
            return
        transitioned = p_status != "MANUAL_REVIEW"
        _update_protection_row(
            cur,
            protection_id,
            status="MANUAL_REVIEW",
            last_error="LEG_UNKNOWN_TIMEOUT",
            last_detail=(
                f"legId={leg_id} status={leg_row['status']} "
                f"elapsedSec={int(elapsed)}"
            ),
        )
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_reconciled",
            {
                "unresolved": True,
                "legId": leg_id,
                "status": leg_row["status"],
                "kind": kind,
                "elapsedSec": elapsed,
                "afterSec": unknown_manual_review_after_sec(),
            },
        )
        counts["legs_reconciled"] += 1
        if transitioned:
            counts["manual_review"] += 1
        conn.commit()


def _reconcile_one_unresolved(
    conn: Any,
    protection: dict[str, Any],
    leg: dict[str, Any],
    *,
    now: datetime,
    client: Any,
    reads: _ExchangeReads,
    counts: dict[str, int],
) -> None:
    pid = int(protection["id"])
    leg_id = int(leg["id"])
    status = str(leg["status"]).upper()
    inst_id = str(protection["inst_id"])
    if status == "CANCEL_UNKNOWN":
        pending = reads.pending()
        history = reads.history()
        if pending is not None:
            if _match_trigger_row(pending, leg) is not None:
                # 仍在挂：不重复撤、不重下；等待超期或人工处置
                _check_unknown_timeout(
                    conn, pid, leg, now=now, counts=counts, kind="CANCEL_UNKNOWN"
                )
                return
            fills = _fetch_fills(client, inst_id, leg)
            if fills:
                _mark_leg_triggered(
                    conn,
                    pid,
                    leg_id,
                    ord_id=leg.get("venue_order_id"),
                    now=now,
                    source="reconcile_cancel_unknown_fills",
                    counts=counts,
                )
                return
            if history is not None:
                row = _match_trigger_row(history, leg)
                if row is not None:
                    if _history_row_cancelled(row):
                        _resolve_cancel_unknown_cancelled(
                            conn, pid, leg_id, now=now, counts=counts
                        )
                    else:
                        _mark_leg_triggered(
                            conn,
                            pid,
                            leg_id,
                            ord_id=leg.get("venue_order_id"),
                            now=now,
                            source="reconcile_cancel_unknown_history",
                            counts=counts,
                        )
                    return
            order_state = _get_order_state(
                client, inst_id, leg.get("venue_order_id")
            )
            if order_state in ("filled", "partially_filled"):
                _mark_leg_triggered(
                    conn,
                    pid,
                    leg_id,
                    ord_id=leg.get("venue_order_id"),
                    now=now,
                    source="reconcile_cancel_unknown_order",
                    counts=counts,
                )
                return
            if order_state == "canceled":
                _resolve_cancel_unknown_cancelled(
                    conn, pid, leg_id, now=now, counts=counts
                )
                return
            if order_state == "NOT_FOUND" and history is not None:
                _resolve_cancel_unknown_cancelled(
                    conn, pid, leg_id, now=now, counts=counts
                )
                return
        _check_unknown_timeout(
            conn, pid, leg, now=now, counts=counts, kind="CANCEL_UNKNOWN"
        )
        return

    # UNKNOWN
    pending = reads.pending()
    history = reads.history()
    if pending is None or history is None:
        _check_unknown_timeout(
            conn, pid, leg, now=now, counts=counts, kind="UNKNOWN"
        )
        return
    pending_row = _match_trigger_row(pending, leg)
    if pending_row is not None:
        _resolve_unknown_open(
            conn, pid, leg_id, pending_row, now=now, counts=counts
        )
        return
    history_row = _match_trigger_row(history, leg)
    if history_row is not None:
        if _history_row_cancelled(history_row):
            _resolve_unknown_cancelled(conn, pid, leg_id, now=now, counts=counts)
        else:
            ord_id = str(
                history_row.get("ordId") or leg.get("venue_order_id") or ""
            )
            _mark_leg_triggered(
                conn,
                pid,
                leg_id,
                ord_id=ord_id,
                now=now,
                source="reconcile_unknown_history",
                counts=counts,
            )
        return
    # 无 venue_order_id 且列表响应不回显 clOrdId：不得推断未创建
    ambiguous = False
    if not leg.get("venue_order_id"):
        all_rows = list(pending) + list(history)
        if all_rows and not any(
            "clOrdId" in row and str(row.get("clOrdId") or "") != ""
            for row in all_rows
        ):
            ambiguous = True
    if ambiguous:
        _check_unknown_timeout(
            conn, pid, leg, now=now, counts=counts, kind="UNKNOWN"
        )
        return
    _resolve_unknown_not_created(conn, pid, leg_id, now=now, counts=counts)


def _reconcile_scan_start_legs(
    conn: Any,
    protection: dict[str, Any],
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
) -> None:
    pid = int(protection["id"])
    legs = _load_legs(conn, pid)
    conn.commit()
    reads = _ExchangeReads(client, protection["inst_id"])
    stale = submitting_stale_sec()
    for leg in legs:
        leg_id = int(leg["id"])
        status = str(leg["status"]).upper()
        if status == "SUBMITTING":
            updated = _as_utc(leg.get("updated_at") or leg.get("submitted_at"))
            if updated is not None and (now - updated).total_seconds() < stale:
                continue
            status = _convert_submitting_to_unknown(
                conn, pid, leg_id, now, counts
            )
            if status != "UNKNOWN":
                continue
            leg = _load_leg(conn, leg_id) or leg
            conn.commit()
        elif status == "CANCEL_PENDING":
            status = _convert_cancel_pending_to_unknown(
                conn, pid, leg_id, now, counts
            )
            if status != "CANCEL_UNKNOWN":
                continue
            leg = _load_leg(conn, leg_id) or leg
            conn.commit()
        if status in ("UNKNOWN", "CANCEL_UNKNOWN"):
            _reconcile_one_unresolved(
                conn,
                protection,
                leg,
                now=now,
                client=client,
                reads=reads,
                counts=counts,
            )
            protection = _load_protection(conn, pid) or protection
            conn.commit()


# ---------------------------------------------------------------------------
# 撤单流程
# ---------------------------------------------------------------------------


def _verify_after_cancel_reject(
    client: Any, inst_id: str, leg: dict[str, Any]
) -> tuple[str | None, list[dict[str, Any]]]:
    if client is None or not leg.get("venue_order_id"):
        return None, []
    reads = _ExchangeReads(client, inst_id)
    pending = reads.pending()
    history = reads.history()
    if pending is not None and _match_trigger_row(pending, leg) is not None:
        return "OPEN", []
    fills = _fetch_fills(client, inst_id, leg)
    if fills:
        return "TRIGGERED", fills
    if history is not None:
        row = _match_trigger_row(history, leg)
        if row is not None:
            return ("CANCELLED" if _history_row_cancelled(row) else "TRIGGERED"), []
    order_state = _get_order_state(client, inst_id, leg.get("venue_order_id"))
    if order_state in ("filled", "partially_filled"):
        return "TRIGGERED", []
    if order_state == "canceled":
        return "CANCELLED", []
    if order_state == "live":
        return "OPEN", []
    if pending is not None and history is not None:
        return "CANCELLED", []
    return None, []


def _cancel_leg(
    conn: Any,
    protection_id: int,
    leg_id: int,
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
    reason: str,
    sibling: bool = False,
) -> str | None:
    """OPEN -> CANCEL_PENDING -> HTTP 撤单 -> CANCELLED/CANCEL_UNKNOWN/... 单次撤单。"""
    if not real_execution.send_allowed():
        counts["writes_blocked"] += 1
        return None
    leg = _load_leg(conn, leg_id)
    conn.commit()
    if leg is None or str(leg["status"]).upper() != "OPEN":
        return None
    inst_id = ""
    with _locked_protection(conn, protection_id) as (cur, fresh):
        leg_row = _lock_leg_row(cur, leg_id)
        if leg_row is None or str(leg_row["status"]).upper() != "OPEN":
            conn.commit()
            return None
        inst_id = str(fresh["inst_id"])
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCEL_PENDING',
                updated_at = NOW()
            WHERE id = %s
            """,
            (leg_id,),
        )
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_cancel_requested",
            {"ordId": leg_row.get("venue_order_id"), "reason": reason},
            reason=reason,
        )
        conn.commit()

    if client is None:
        result: Any = deepcoin.Unknown("CLIENT_UNAVAILABLE")
    else:
        try:
            result = client.cancel_trigger_order(
                inst_id, str(leg.get("venue_order_id") or "")
            )
        except Exception as ex:  # noqa: BLE001
            result = deepcoin.Unknown(f"CLIENT_ERROR:{type(ex).__name__}")

    if isinstance(result, deepcoin.Accepted):
        with _locked_protection(conn, protection_id) as (cur, _fresh):
            leg_row = _lock_leg_row(cur, leg_id)
            if (
                leg_row is not None
                and str(leg_row["status"]).upper() == "CANCEL_PENDING"
            ):
                cur.execute(
                    """
                    UPDATE protection_legs
                    SET status = 'CANCELLED',
                        cancelled_at = COALESCE(cancelled_at, %s),
                        last_error = NULL,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (now, leg_id),
                )
                _update_leg_order_status(cur, leg_row, "CANCELLED")
                _insert_event(
                    cur,
                    protection_id,
                    leg_id,
                    "leg_cancelled",
                    {
                        "legId": leg_id,
                        "legType": leg_row["leg_type"],
                        "ordId": leg_row.get("venue_order_id"),
                        "reason": reason,
                    },
                    reason=reason,
                )
                if sibling:
                    _insert_event(
                        cur,
                        protection_id,
                        leg_id,
                        "sibling_cancelled",
                        {
                            "legId": leg_id,
                            "legType": leg_row["leg_type"],
                            "outcome": "CANCELLED",
                            "reason": reason,
                        },
                        reason=reason,
                    )
                counts["legs_cancelled"] += 1
            conn.commit()
        return "CANCELLED"

    if isinstance(result, deepcoin.Rejected):
        verify_state, _fills = _verify_after_cancel_reject(client, inst_id, leg)
        with _locked_protection(conn, protection_id) as (cur, fresh):
            leg_row = _lock_leg_row(cur, leg_id)
            if (
                leg_row is None
                or str(leg_row["status"]).upper() != "CANCEL_PENDING"
            ):
                conn.commit()
                return None
            if verify_state == "TRIGGERED":
                cur.execute(
                    """
                    UPDATE protection_legs
                    SET status = 'TRIGGERED',
                        triggered_at = COALESCE(triggered_at, %s),
                        last_error = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (now, f"CANCEL_REJECTED:{result.code}", leg_id),
                )
                _insert_event(
                    cur,
                    protection_id,
                    leg_id,
                    "leg_reconciled",
                    {
                        "outcome": "triggered_after_cancel_rejected",
                        "code": result.code,
                        "msg": str(result.msg)[:500],
                        "reason": reason,
                    },
                )
                if sibling:
                    _insert_event(
                        cur,
                        protection_id,
                        leg_id,
                        "sibling_cancelled",
                        {
                            "legId": leg_id,
                            "legType": leg_row["leg_type"],
                            "outcome": "TRIGGERED",
                            "reason": reason,
                        },
                        reason=reason,
                    )
                p_status = str(fresh["status"]).upper()
                if p_status in (
                    "PENDING",
                    "ATTACHING",
                    "ATTACHED",
                    "RETRY_WAIT",
                    "RETRY_EXHAUSTED",
                    "ALERT_ONLY",
                ):
                    _update_protection_row(
                        cur, protection_id, status="TRIGGERED", next_retry_at=None
                    )
                counts["legs_triggered"] += 1
                conn.commit()
                return "TRIGGERED"
            if verify_state == "CANCELLED":
                cur.execute(
                    """
                    UPDATE protection_legs
                    SET status = 'CANCELLED',
                        cancelled_at = COALESCE(cancelled_at, %s),
                        last_error = NULL,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (now, leg_id),
                )
                _update_leg_order_status(cur, leg_row, "CANCELLED")
                _insert_event(
                    cur,
                    protection_id,
                    leg_id,
                    "leg_cancelled",
                    {
                        "legId": leg_id,
                        "legType": leg_row["leg_type"],
                        "ordId": leg_row.get("venue_order_id"),
                        "reason": "CANCEL_REJECTED_CONFIRMED_TERMINAL",
                        "code": result.code,
                        "source_reason": reason,
                    },
                    reason=reason,
                )
                if sibling:
                    _insert_event(
                        cur,
                        protection_id,
                        leg_id,
                        "sibling_cancelled",
                        {
                            "legId": leg_id,
                            "legType": leg_row["leg_type"],
                            "outcome": "CANCELLED",
                            "reason": reason,
                        },
                        reason=reason,
                    )
                counts["legs_cancelled"] += 1
                conn.commit()
                return "CANCELLED"
            # 无法确认已结束：恢复 OPEN，不重复撤单/不重下
            cur.execute(
                """
                UPDATE protection_legs
                SET status = 'OPEN',
                    last_error = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (f"CANCEL_REJECTED:{result.code}", leg_id),
            )
            _insert_event(
                cur,
                protection_id,
                leg_id,
                "leg_reconciled",
                {
                    "outcome": "cancel_rejected_reverted_open",
                    "code": result.code,
                    "msg": str(result.msg)[:500],
                    "reason": reason,
                },
            )
            if sibling:
                _insert_event(
                    cur,
                    protection_id,
                    leg_id,
                    "sibling_cancelled",
                    {
                        "legId": leg_id,
                        "legType": leg_row["leg_type"],
                        "outcome": "OPEN",
                        "reason": reason,
                    },
                    reason=reason,
                )
            conn.commit()
            return "OPEN"

    reason_text = (
        result.reason if isinstance(result, deepcoin.Unknown) else "UNKNOWN"
    )
    with _locked_protection(conn, protection_id) as (cur, fresh):
        leg_row = _lock_leg_row(cur, leg_id)
        if (
            leg_row is not None
            and str(leg_row["status"]).upper() == "CANCEL_PENDING"
        ):
            cur.execute(
                """
                UPDATE protection_legs
                SET status = 'CANCEL_UNKNOWN',
                    last_error = %s,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (str(reason_text)[:4000], leg_id),
            )
            _insert_event(
                cur,
                protection_id,
                leg_id,
                "leg_cancel_unknown",
                {
                    "legId": leg_id,
                    "legType": leg_row["leg_type"],
                    "ordId": leg_row.get("venue_order_id"),
                    "reason": str(reason_text),
                    "source_reason": reason,
                },
                reason=reason,
            )
            if sibling:
                _insert_event(
                    cur,
                    protection_id,
                    leg_id,
                    "sibling_cancelled",
                    {
                        "legId": leg_id,
                        "legType": leg_row["leg_type"],
                        "outcome": "CANCEL_UNKNOWN",
                        "reason": reason,
                    },
                    reason=reason,
                )
            counts["leg_cancel_unknown"] += 1
            p_status = str(fresh["status"]).upper()
            if p_status not in ("CLOSED", "VOIDED", "MANUAL_REVIEW"):
                _update_protection_row(
                    cur,
                    protection_id,
                    status="MANUAL_REVIEW",
                    last_error="CANCEL_UNKNOWN",
                    last_detail=(
                        f"legId={leg_id} reason={str(reason_text)[:500]}"
                    ),
                )
                counts["manual_review"] += 1
        conn.commit()
    return "CANCEL_UNKNOWN"


def _cancel_all_live_legs(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
    reason: str,
) -> None:
    legs = _load_legs(conn, protection_id)
    conn.commit()
    for leg in legs:
        status = str(leg["status"]).upper()
        leg_id = int(leg["id"])
        if status == "PENDING":
            _mark_leg_cancelled_local(
                conn,
                protection_id,
                leg_id,
                now=now,
                counts=counts,
                reason=reason,
            )
        elif status == "OPEN":
            _cancel_leg(
                conn,
                protection_id,
                leg_id,
                now=now,
                client=client,
                counts=counts,
                reason=reason,
            )


def _cleanup_terminal_legs(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
) -> None:
    legs = _load_legs(conn, protection_id)
    conn.commit()
    for leg in legs:
        status = str(leg["status"]).upper()
        leg_id = int(leg["id"])
        if status == "PENDING":
            _mark_leg_cancelled_local(
                conn,
                protection_id,
                leg_id,
                now=now,
                counts=counts,
                reason="TERMINAL_CLEANUP",
            )
        elif status == "OPEN":
            _cancel_leg(
                conn,
                protection_id,
                leg_id,
                now=now,
                client=client,
                counts=counts,
                reason="TERMINAL_CLEANUP",
            )


# ---------------------------------------------------------------------------
# 下单与重挂
# ---------------------------------------------------------------------------


def _apply_place_outcome(
    conn: Any,
    protection_id: int,
    leg_id: int,
    result: Any,
    *,
    now: datetime,
    counts: dict[str, int],
) -> str:
    if isinstance(result, deepcoin.Accepted):
        with _locked_protection(conn, protection_id) as (cur, fresh):
            leg_row = _lock_leg_row(cur, leg_id)
            if (
                leg_row is None
                or str(leg_row["status"]).upper() != "SUBMITTING"
            ):
                conn.commit()
                return str(leg_row["status"]).upper() if leg_row else "MISSING"
            venue = str(result.venue_order_id)
            cur.execute(
                """
                UPDATE protection_legs
                SET status = 'OPEN',
                    venue_order_id = %s,
                    opened_at = COALESCE(opened_at, %s),
                    error_code = NULL,
                    last_error = NULL,
                    raw_last_response = %s::jsonb,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (
                    venue,
                    now,
                    json.dumps(result.raw or {}, ensure_ascii=False, default=str),
                    leg_id,
                ),
            )
            leg_updated = dict(leg_row)
            leg_updated.update({"venue_order_id": venue, "status": "OPEN"})
            order_id = _ensure_leg_order_row(cur, fresh, leg_updated)
            _insert_event(
                cur,
                protection_id,
                leg_id,
                "leg_accepted",
                {
                    "venueOrderId": venue,
                    "ordersId": order_id,
                    "clientOrderId": leg_row["client_order_id"],
                    "legType": leg_row["leg_type"],
                    "attemptNo": int(leg_row["attempt_no"]),
                    "contracts": str(leg_row["contracts"]),
                },
            )
            counts["legs_accepted"] += 1
            conn.commit()
        return "OPEN"
    if isinstance(result, deepcoin.Rejected):
        with _locked_protection(conn, protection_id) as (cur, fresh):
            leg_row = _lock_leg_row(cur, leg_id)
            if (
                leg_row is None
                or str(leg_row["status"]).upper() != "SUBMITTING"
            ):
                conn.commit()
                return str(leg_row["status"]).upper() if leg_row else "MISSING"
            cur.execute(
                """
                UPDATE protection_legs
                SET status = 'REJECTED',
                    error_code = %s,
                    last_error = %s,
                    raw_last_response = %s::jsonb,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (
                    str(result.code)[:64],
                    str(result.msg)[:4000] or str(result.code),
                    json.dumps(
                        {
                            "code": result.code,
                            "msg": result.msg,
                            "httpStatus": result.http_status,
                        },
                        ensure_ascii=False,
                    ),
                    leg_id,
                ),
            )
            _insert_event(
                cur,
                protection_id,
                leg_id,
                "leg_rejected",
                {
                    "code": result.code,
                    "msg": str(result.msg)[:500],
                    "httpStatus": result.http_status,
                    "clientOrderId": leg_row["client_order_id"],
                    "legType": leg_row["leg_type"],
                    "attemptNo": int(leg_row["attempt_no"]),
                },
                reason=str(result.code),
            )
            counts["legs_rejected"] += 1
            retryable = deepcoin.classify_rejection(result.code)
            new_state = _schedule_retry_locked(
                cur,
                fresh,
                leg_id,
                now=now,
                counts=counts,
                reason=f"REJECTED:{result.code}",
                retryable=retryable,
                detail={
                    "code": result.code,
                    "msg": str(result.msg)[:500],
                    "legType": leg_row["leg_type"],
                    "attemptNo": int(leg_row["attempt_no"]),
                },
            )
            conn.commit()
        return new_state
    reason = result.reason if isinstance(result, deepcoin.Unknown) else "UNKNOWN"
    with _locked_protection(conn, protection_id) as (cur, fresh):
        leg_row = _lock_leg_row(cur, leg_id)
        if leg_row is None or str(leg_row["status"]).upper() != "SUBMITTING":
            conn.commit()
            return str(leg_row["status"]).upper() if leg_row else "MISSING"
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'UNKNOWN',
                error_code = NULL,
                last_error = %s,
                raw_last_response = %s::jsonb,
                updated_at = NOW()
            WHERE id = %s
            """,
            (
                str(reason)[:4000],
                json.dumps({"reason": reason}, ensure_ascii=False),
                leg_id,
            ),
        )
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_unknown",
            {
                "reason": str(reason),
                "clientOrderId": leg_row["client_order_id"],
                "legType": leg_row["leg_type"],
                "attemptNo": int(leg_row["attempt_no"]),
            },
            reason=str(reason)[:500],
        )
        p_status = str(fresh["status"]).upper()
        if p_status in ("RETRY_WAIT", "PENDING"):
            _update_protection_row(
                cur, protection_id, status="ATTACHING", next_retry_at=None
            )
        counts["legs_unknown"] += 1
        conn.commit()
    return "UNKNOWN"


def _submit_leg(
    conn: Any,
    protection_id: int,
    leg_id: int,
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
    tick_sz: Decimal,
) -> str:
    if not real_execution.send_allowed():
        counts["writes_blocked"] += 1
        return "BLOCKED"
    leg = _load_leg(conn, leg_id)
    conn.commit()
    if leg is None:
        return "MISSING"
    if str(leg["status"]).upper() != "PENDING":
        return str(leg["status"]).upper()
    with _locked_protection(conn, protection_id) as (cur, _fresh):
        leg_row = _lock_leg_row(cur, leg_id)
        if leg_row is None or str(leg_row["status"]).upper() != "PENDING":
            conn.commit()
            return (
                str(leg_row["status"]).upper() if leg_row else "MISSING"
            )
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'SUBMITTING',
                submitted_at = COALESCE(submitted_at, %s),
                updated_at = NOW()
            WHERE id = %s
            """,
            (now, leg_id),
        )
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_submitted",
            {
                "clientOrderId": leg_row["client_order_id"],
                "legType": leg_row["leg_type"],
                "attemptNo": int(leg_row["attempt_no"]),
                "contracts": str(leg_row["contracts"]),
                "triggerPrice": str(leg_row["trigger_price"]),
            },
        )
        conn.commit()
    counts["legs_submitted"] += 1

    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return "MISSING"
    _side_upper, pos_lower, side_lower = _close_side_pos(protection["direction"])
    try:
        contracts_int = int(Decimal(str(leg["contracts"])))
        payload = deepcoin.build_trigger_order_payload(
            str(protection["inst_id"]),
            side_lower,
            pos_lower,
            contracts_int,
            leg["trigger_price"],
            client_order_id=str(leg["client_order_id"]),
            tick_sz=tick_sz,
        )
    except Exception as ex:  # noqa: BLE001
        result: Any = deepcoin.Rejected(
            "PAYLOAD_INVALID", f"{type(ex).__name__}: {ex}", 0
        )
    else:
        if client is None:
            result = deepcoin.Unknown("CLIENT_UNAVAILABLE")
        else:
            try:
                result = client.place_trigger_order(payload)
            except Exception as ex:  # noqa: BLE001
                result = deepcoin.Unknown(f"CLIENT_ERROR:{type(ex).__name__}")
    return _apply_place_outcome(
        conn, protection_id, leg_id, result, now=now, counts=counts
    )


def _all_required_open(
    protection: dict[str, Any],
    legs: list[dict[str, Any]],
    desired_contracts: int,
) -> bool:
    for leg_type, _price in _required_legs(protection):
        type_legs = [l for l in legs if l["leg_type"] == leg_type]
        if not type_legs:
            return False
        latest = max(type_legs, key=lambda l: int(l["attempt_no"]))
        if str(latest["status"]).upper() != "OPEN":
            return False
        if Decimal(str(latest["contracts"])) != Decimal(desired_contracts):
            return False
    return True


def _attach_missing_legs(
    conn: Any,
    protection_id: int,
    *,
    desired_contracts: int,
    contract_value: Decimal,
    spec: dict[str, Any],
    now: datetime,
    client: Any,
    counts: dict[str, int],
) -> None:
    if not real_execution.send_allowed():
        counts["writes_blocked"] += 1
        return
    tick_sz = spec.get("tick_sz")
    if tick_sz is None:
        _set_manual_review(
            conn,
            protection_id,
            now=now,
            error="INSTRUMENT_SPEC_UNAVAILABLE",
            detail="tickSz unavailable for protection trigger order",
            counts=counts,
        )
        return
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return
    for leg_type, trigger_price in _required_legs(protection):
        protection = _load_protection(conn, protection_id)
        conn.commit()
        if protection is None or protection.get("cancel_requested_at") is not None:
            return
        legs = _load_legs(conn, protection_id)
        conn.commit()
        type_legs = [l for l in legs if l["leg_type"] == leg_type]
        latest = (
            max(type_legs, key=lambda l: int(l["attempt_no"]))
            if type_legs
            else None
        )
        action = plan_leg_attachment(latest, desired_contracts)
        if action == "SKIP_OPEN":
            continue
        if action == "STOP":
            break
        if action == "SUBMIT_PENDING":
            result_state = _submit_leg(
                conn,
                protection_id,
                int(latest["id"]),
                now=now,
                client=client,
                counts=counts,
                tick_sz=tick_sz,
            )
            if result_state != "OPEN":
                break
            continue
        # CREATE_NEW
        attempt_no = int(latest["attempt_no"]) + 1 if latest is not None else 1
        side_upper, pos_lower, _side_lower = _close_side_pos(
            protection["direction"]
        )
        try:
            cl_id = format_trigger_client_order_id(
                protection_id, leg_type, attempt_no
            )
        except ValueError:
            _set_manual_review(
                conn,
                protection_id,
                now=now,
                error="CLIENT_ORDER_ID_INVALID",
                detail=f"legType={leg_type} attemptNo={attempt_no}",
                counts=counts,
            )
            return
        base_quantity = Decimal(desired_contracts) * contract_value
        new_leg_id: int | None = None
        with _locked_protection(conn, protection_id) as (cur, fresh):
            if str(fresh["status"]).upper() not in ("ATTACHING", "RETRY_WAIT"):
                conn.commit()
                return
            if fresh.get("cancel_requested_at") is not None:
                conn.commit()
                return
            cur.execute(
                """
                SELECT COALESCE(MAX(attempt_no), 0) AS m
                FROM protection_legs
                WHERE protection_id = %s AND leg_type = %s
                """,
                (protection_id, leg_type),
            )
            max_attempt = int(cur.fetchone()["m"])
            if attempt_no <= max_attempt:
                attempt_no = max_attempt + 1
                cl_id = format_trigger_client_order_id(
                    protection_id, leg_type, attempt_no
                )
            cur.execute(
                """
                INSERT INTO protection_legs (
                    protection_id, leg_type, attempt_no, client_order_id,
                    trigger_price, contracts, base_quantity, side, pos_side,
                    status, created_at, updated_at
                ) VALUES (
                    %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    'PENDING', NOW(), NOW()
                )
                RETURNING id
                """,
                (
                    protection_id,
                    leg_type,
                    attempt_no,
                    cl_id,
                    trigger_price,
                    Decimal(desired_contracts),
                    base_quantity,
                    side_upper,
                    pos_lower,
                ),
            )
            new_leg_id = int(cur.fetchone()["id"])
            _insert_event(
                cur,
                protection_id,
                new_leg_id,
                "leg_created",
                {
                    "legType": leg_type,
                    "attemptNo": attempt_no,
                    "clientOrderId": cl_id,
                    "triggerPrice": str(trigger_price),
                    "contracts": str(desired_contracts),
                    "baseQuantity": str(base_quantity),
                    "side": side_upper,
                    "posSide": pos_lower,
                },
            )
            counts["legs_created"] += 1
            conn.commit()
        if new_leg_id is None:
            return
        result_state = _submit_leg(
            conn,
            protection_id,
            new_leg_id,
            now=now,
            client=client,
            counts=counts,
            tick_sz=tick_sz,
        )
        if result_state != "OPEN":
            break

    protection = _load_protection(conn, protection_id)
    legs = _load_legs(conn, protection_id)
    conn.commit()
    if protection is None:
        return
    if str(protection["status"]).upper() in (
        "ATTACHING",
        "RETRY_WAIT",
    ) and _all_required_open(protection, legs, desired_contracts):
        with _locked_protection(conn, protection_id) as (cur, fresh):
            cur.execute(
                "SELECT * FROM protection_legs WHERE protection_id = %s ORDER BY id",
                (protection_id,),
            )
            fresh_legs = [dict(r) for r in cur.fetchall()]
            if str(fresh["status"]).upper() in (
                "ATTACHING",
                "RETRY_WAIT",
                "ATTACHED",
            ) and _all_required_open(fresh, fresh_legs, desired_contracts):
                if str(fresh["status"]).upper() != "ATTACHED":
                    _update_protection_row(
                        cur,
                        protection_id,
                        status="ATTACHED",
                        naked_since=None,
                        last_naked_alert_at=None,
                        last_error=None,
                        last_detail=None,
                        next_retry_at=None,
                    )
                    _insert_event(
                        cur,
                        protection_id,
                        None,
                        "attached",
                        {
                            "contracts": str(desired_contracts),
                            "legs": [
                                {
                                    "legId": int(l["id"]),
                                    "legType": l["leg_type"],
                                    "attemptNo": int(l["attempt_no"]),
                                    "clientOrderId": l["client_order_id"],
                                    "venueOrderId": l.get("venue_order_id"),
                                    "contracts": str(l["contracts"]),
                                }
                                for l in fresh_legs
                                if str(l["status"]).upper() == "OPEN"
                            ],
                        },
                    )
                    counts["attached"] += 1
            conn.commit()


def _maybe_resize(
    conn: Any,
    protection_id: int,
    protection: dict[str, Any],
    legs: list[dict[str, Any]],
    desired_contracts: int | None,
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
) -> bool:
    if desired_contracts is None:
        return False
    status = str(protection["status"]).upper()
    if status not in ("ATTACHING", "ATTACHED", "RETRY_WAIT"):
        return False
    if protection.get("cancel_requested_at") is not None:
        return False
    if any(
        str(l["status"]).upper() in ("TRIGGERED", "FILLED") for l in legs
    ):
        return False
    mismatched = [
        l
        for l in legs
        if str(l["status"]).upper() == "OPEN"
        and Decimal(str(l["contracts"])) != Decimal(desired_contracts)
    ]
    if not mismatched:
        return False
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if fresh.get("cancel_requested_at") is not None:
            conn.commit()
            return False
        _insert_event(
            cur,
            protection_id,
            None,
            "resize_started",
            {
                "newContracts": str(desired_contracts),
                "oldContracts": [str(l["contracts"]) for l in mismatched],
                "legIds": [int(l["id"]) for l in mismatched],
            },
        )
        conn.commit()
    counts["resize_started"] = counts.get("resize_started", 0) + 1
    for leg in mismatched:
        outcome = _cancel_leg(
            conn,
            protection_id,
            int(leg["id"]),
            now=now,
            client=client,
            counts=counts,
            reason="RESIZE",
        )
        if outcome == "CANCEL_UNKNOWN":
            _set_manual_review(
                conn,
                protection_id,
                now=now,
                error="RESIZE_CANCEL_UNKNOWN",
                detail=f"legId={leg['id']} cancel unknown during resize",
                counts=counts,
            )
            return False
        if outcome in ("TRIGGERED", "OPEN", None):
            return False
    legs_now = _load_legs(conn, protection_id)
    conn.commit()
    if any(
        str(l["status"]).upper()
        in ("CANCEL_UNKNOWN", "UNKNOWN", "SUBMITTING", "CANCEL_PENDING")
        for l in legs_now
    ):
        return False
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if str(fresh["status"]).upper() in (
            "ATTACHING",
            "ATTACHED",
            "RETRY_WAIT",
        ):
            _update_protection_row(
                cur, protection_id, status="ATTACHING", next_retry_at=None
            )
        conn.commit()
    return True


# ---------------------------------------------------------------------------
# 成交检测 / 两腿互斥 / 成交入账
# ---------------------------------------------------------------------------


def _book_collected_fills(
    conn: Any,
    protection_id: int,
    *,
    triggered_ids: set[int],
    fills_by_leg: dict[int, list[dict[str, Any]]],
    now: datetime,
    counts: dict[str, int],
) -> None:
    leg_order = sorted(triggered_ids)
    for leg_id in leg_order:
        fills = fills_by_leg.get(leg_id) or []
        if not fills:
            continue
        for fill in fills:
            result = db.apply_protection_fill(conn, leg_id, fill)
            if result == "APPLIED":
                counts["fills_booked"] += 1
                continue
            if result == "DUPLICATE":
                counts["fills_duplicate"] += 1
                continue
            leg = _load_leg(conn, leg_id)
            conn.commit()
            error_code = (
                str(leg.get("error_code") or leg.get("last_error") or "")
                if leg
                else ""
            )
            trade_id = str(fill.get("tradeId") or "")
            if result == "HELD" and error_code in (
                "OVERCLOSE",
                "POSITION_MISSING",
                "OVERFILL",
            ):
                _set_manual_review(
                    conn,
                    protection_id,
                    now=now,
                    error="OVERSELL_DETECTED",
                    detail=f"legId={leg_id} tradeId={trade_id} code={error_code}",
                    counts=counts,
                    event_type="oversell_detected",
                    event_detail={
                        "legId": leg_id,
                        "tradeId": trade_id,
                        "code": error_code,
                        "detail": str(leg.get("last_error") or "") if leg else "",
                    },
                    leg_id=leg_id,
                )
                counts["oversell_detected"] += 1
                return
            _set_manual_review(
                conn,
                protection_id,
                now=now,
                error="FILL_BOOKING_FAILED" if result == "HELD" else "FILL_CONFLICT",
                detail=(
                    f"legId={leg_id} tradeId={trade_id} result={result} "
                    f"code={error_code}"
                ),
                counts=counts,
                event_type="leg_reconciled",
                event_detail={
                    "outcome": "fill_held" if result == "HELD" else "fill_conflict",
                    "legId": leg_id,
                    "tradeId": trade_id,
                    "code": error_code,
                },
                leg_id=leg_id,
            )
            return


def _monitor_legs(
    conn: Any,
    protection: dict[str, Any],
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
) -> None:
    protection_id = int(protection["id"])
    fresh = _load_protection(conn, protection_id)
    conn.commit()
    if fresh is None:
        return
    legs = _load_legs(conn, protection_id)
    conn.commit()
    monitorable = [
        l
        for l in legs
        if str(l["status"]).upper() in ("OPEN", "TRIGGERED")
    ]
    if not monitorable:
        return
    inst_id = str(fresh["inst_id"])
    reads = _ExchangeReads(client, inst_id)
    triggered_ids: set[int] = set()
    fills_by_leg: dict[int, list[dict[str, Any]]] = {}

    for leg in monitorable:
        leg_id = int(leg["id"])
        status = str(leg["status"]).upper()
        if status == "TRIGGERED":
            triggered_ids.add(leg_id)
            fills = _fetch_fills(client, inst_id, leg)
            if fills is not None:
                fills_by_leg[leg_id] = fills
            continue
        # OPEN
        pending = reads.pending()
        history = reads.history()
        pending_row = (
            _match_trigger_row(pending, leg) if pending is not None else None
        )
        if pending_row is not None:
            continue
        filled = _fetch_fills(client, inst_id, leg)
        if filled:
            _mark_leg_triggered(
                conn,
                protection_id,
                leg_id,
                ord_id=leg.get("venue_order_id"),
                now=now,
                source="fills",
                counts=counts,
            )
            triggered_ids.add(leg_id)
            fills_by_leg[leg_id] = filled
            continue
        history_row = (
            _match_trigger_row(history, leg) if history is not None else None
        )
        if history_row is not None:
            if _history_row_cancelled(history_row):
                _mark_leg_external_cancel(
                    conn,
                    protection_id,
                    leg_id,
                    now=now,
                    counts=counts,
                    source="history_triggerTime_0",
                )
                continue
            _mark_leg_triggered(
                conn,
                protection_id,
                leg_id,
                ord_id=leg.get("venue_order_id"),
                now=now,
                source="history",
                counts=counts,
            )
            triggered_ids.add(leg_id)
            fills = _fetch_fills(client, inst_id, leg)
            if fills is not None:
                fills_by_leg[leg_id] = fills
            continue
        order_state = _get_order_state(
            client, inst_id, leg.get("venue_order_id")
        )
        if order_state in ("filled", "partially_filled"):
            _mark_leg_triggered(
                conn,
                protection_id,
                leg_id,
                ord_id=leg.get("venue_order_id"),
                now=now,
                source="get_order",
                counts=counts,
            )
            triggered_ids.add(leg_id)
            fills = _fetch_fills(client, inst_id, leg)
            if fills is not None:
                fills_by_leg[leg_id] = fills
        elif order_state == "canceled":
            _mark_leg_external_cancel(
                conn,
                protection_id,
                leg_id,
                now=now,
                counts=counts,
                source="get_order_canceled",
            )
        else:
            # 读取失败/暂未确认：保持 OPEN 不误判
            continue

    if not triggered_ids:
        return
    # 先撤另一腿，再入账（两腿竞态时撤单 Rejected 24 会查证为 TRIGGERED 并一起入账）
    legs_now = _load_legs(conn, protection_id)
    conn.commit()
    for leg in legs_now:
        leg_id = int(leg["id"])
        if leg_id in triggered_ids:
            continue
        status = str(leg["status"]).upper()
        if status == "PENDING":
            _mark_leg_cancelled_local(
                conn,
                protection_id,
                leg_id,
                now=now,
                counts=counts,
                reason="SIBLING_TRIGGERED",
                sibling=True,
            )
        elif status == "OPEN":
            outcome = _cancel_leg(
                conn,
                protection_id,
                leg_id,
                now=now,
                client=client,
                counts=counts,
                reason="SIBLING_TRIGGERED",
                sibling=True,
            )
            if outcome == "TRIGGERED":
                triggered_ids.add(leg_id)
                leg_now = _load_leg(conn, leg_id)
                conn.commit()
                if leg_now is not None:
                    fills = _fetch_fills(client, inst_id, leg_now)
                    if fills is not None:
                        fills_by_leg[leg_id] = fills
    _book_collected_fills(
        conn,
        protection_id,
        triggered_ids=triggered_ids,
        fills_by_leg=fills_by_leg,
        now=now,
        counts=counts,
    )


# ---------------------------------------------------------------------------
# 兜底（FULL_CLOSE 内部动作）与 ALERT_ONLY
# ---------------------------------------------------------------------------


def _handle_retry_exhausted(
    conn: Any, protection_id: int, *, now: datetime, counts: dict[str, int]
) -> None:
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None or str(protection["status"]).upper() != "RETRY_EXHAUSTED":
        return
    if str(protection.get("fallback_mode") or "FULL_CLOSE").upper() == "ALERT_ONLY":
        with _locked_protection(conn, protection_id) as (cur, fresh):
            if str(fresh["status"]).upper() == "RETRY_EXHAUSTED":
                _update_protection_row(cur, protection_id, status="ALERT_ONLY")
                _insert_event(
                    cur,
                    protection_id,
                    None,
                    "alert_only_accepted",
                    {"fallbackMode": "ALERT_ONLY", "source": "SYSTEM"},
                )
                counts["alert_only"] = counts.get("alert_only", 0) + 1
            conn.commit()
        return
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if str(fresh["status"]).upper() != "RETRY_EXHAUSTED":
            conn.commit()
            return
        reason = str(fresh.get("last_error") or "RETRY_EXHAUSTED")
        cur.execute(
            """
            INSERT INTO protection_actions (
                public_id, protection_id, action, actor, reason,
                idempotency_key, status, status_before, status_after,
                created_at
            ) VALUES (
                %s::uuid, %s, 'FALLBACK_CLOSE', 'SYSTEM', %s,
                %s, 'PENDING', %s, 'FALLBACK_CLOSE',
                NOW()
            )
            ON CONFLICT (protection_id, action, idempotency_key) DO NOTHING
            RETURNING id
            """,
            (
                str(uuid.uuid4()),
                protection_id,
                reason[:500],
                AUTO_FALLBACK_KEY,
                str(fresh["status"]),
            ),
        )
        inserted = cur.fetchone()
        action_id: int | None = int(inserted["id"]) if inserted else None
        if action_id is None:
            cur.execute(
                """
                SELECT id FROM protection_actions
                WHERE protection_id = %s
                  AND action = 'FALLBACK_CLOSE'
                  AND idempotency_key = %s
                """,
                (protection_id, AUTO_FALLBACK_KEY),
            )
            existing = cur.fetchone()
            action_id = int(existing["id"]) if existing else None
        _update_protection_row(
            cur,
            protection_id,
            status="FALLBACK_CLOSE",
            fallback_requested_at=(fresh.get("fallback_requested_at") or now),
        )
        if inserted is not None:
            _insert_event(
                cur,
                protection_id,
                None,
                "fallback_requested",
                {
                    "actionId": action_id,
                    "idempotencyKey": AUTO_FALLBACK_KEY,
                    "reason": reason,
                    "actor": "SYSTEM",
                },
            )
            counts["fallback_requested"] += 1
        conn.commit()


def _dispatch_fallback_action(
    conn: Any, protection_id: int, *, now: datetime, counts: dict[str, int]
) -> None:
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None or str(protection["status"]).upper() != "FALLBACK_CLOSE":
        return
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT * FROM protection_actions
            WHERE protection_id = %s
              AND action = 'FALLBACK_CLOSE'
              AND idempotency_key = %s
            """,
            (protection_id, AUTO_FALLBACK_KEY),
        )
        row = cur.fetchone()
    conn.commit()
    if row is None:
        return
    action = dict(row)
    if str(action["status"]).upper() != "PENDING":
        return
    meta = action.get("result") if isinstance(action.get("result"), dict) else {}
    next_at = _as_utc(meta.get("nextRetryAt")) if meta else None
    if next_at is not None and now < next_at:
        return
    attempts = int(meta.get("attempts") or 0)
    outcome = admission_api.request_protection_action(
        str(protection["public_id"]),
        "FALLBACK_CLOSE",
        reason=str(action.get("reason") or "AUTO_FALLBACK"),
        idempotency_key=AUTO_FALLBACK_KEY,
    )
    if outcome.unavailable:
        attempts += 1
        backoff = retry_backoff_seconds()
        delay = backoff[min(attempts - 1, len(backoff) - 1)] if backoff else 0.0
        next_retry = now + timedelta(seconds=delay)
        meta = {
            "attempts": attempts,
            "nextRetryAt": next_retry.isoformat(),
            "lastError": outcome.unavailable_reason,
            "updatedAt": now.isoformat(),
        }
        with _locked_protection(conn, protection_id) as (cur, _fresh):
            cur.execute(
                "SELECT id, status FROM protection_actions WHERE id = %s FOR UPDATE",
                (action["id"],),
            )
            arow = cur.fetchone()
            if arow is not None and str(arow["status"]).upper() == "PENDING":
                cur.execute(
                    """
                    UPDATE protection_actions
                    SET result = %s::jsonb
                    WHERE id = %s
                    """,
                    (json.dumps(meta, ensure_ascii=False), action["id"]),
                )
            conn.commit()
        counts["fallback_unavailable"] = counts.get("fallback_unavailable", 0) + 1
        logger.warning(
            "protection %s fallback action unavailable: %s",
            protection_id,
            outcome.unavailable_reason,
        )
        return
    if outcome.applied:
        applied_result = {
            "applied": True,
            "code": outcome.code,
            "statusBefore": outcome.status_before,
            "statusAfter": outcome.status_after,
            "orderPublicId": outcome.order_public_id,
            "attempts": attempts + 1,
            "response": outcome.raw,
        }
        with _locked_protection(conn, protection_id) as (cur, _fresh):
            cur.execute(
                "SELECT id, status FROM protection_actions WHERE id = %s FOR UPDATE",
                (action["id"],),
            )
            arow = cur.fetchone()
            if arow is not None and str(arow["status"]).upper() == "PENDING":
                cur.execute(
                    """
                    UPDATE protection_actions
                    SET status = 'APPLIED',
                        result = %s::jsonb,
                        applied_at = NOW()
                    WHERE id = %s
                    """,
                    (
                        json.dumps(applied_result, ensure_ascii=False),
                        action["id"],
                    ),
                )
            order_id: int | None = None
            order_pub = outcome.order_public_id
            if order_pub:
                try:
                    uuid.UUID(str(order_pub))
                except ValueError:
                    order_id = None
                else:
                    cur.execute(
                        "SELECT id FROM orders WHERE public_id = %s::uuid",
                        (str(order_pub),),
                    )
                    orow = cur.fetchone()
                    if orow is not None:
                        order_id = int(orow["id"])
            if order_id is not None:
                _update_protection_row(
                    cur, protection_id, fallback_order_id=order_id
                )
            _insert_event(
                cur,
                protection_id,
                None,
                "fallback_submitted",
                {
                    "actionId": int(action["id"]),
                    "orderPublicId": order_pub,
                    "ordersId": order_id,
                    "code": outcome.code,
                    "statusBefore": outcome.status_before,
                    "statusAfter": outcome.status_after,
                },
            )
            conn.commit()
        counts["fallbacks_submitted"] += 1
        return
    failed_result = {
        "applied": False,
        "code": outcome.code,
        "statusBefore": outcome.status_before,
        "statusAfter": outcome.status_after,
        "orderPublicId": outcome.order_public_id,
        "attempts": attempts + 1,
        "response": outcome.raw,
    }
    with _locked_protection(conn, protection_id) as (cur, _fresh):
        cur.execute(
            "SELECT id, status FROM protection_actions WHERE id = %s FOR UPDATE",
            (action["id"],),
        )
        arow = cur.fetchone()
        if arow is not None and str(arow["status"]).upper() == "PENDING":
            cur.execute(
                """
                UPDATE protection_actions
                SET status = 'FAILED',
                    result = %s::jsonb,
                    applied_at = NOW()
                WHERE id = %s
                """,
                (json.dumps(failed_result, ensure_ascii=False), action["id"]),
            )
        _update_protection_row(
            cur,
            protection_id,
            status="MANUAL_REVIEW",
            last_error="FALLBACK_REJECTED",
            last_detail=str(
                outcome.code or outcome.raw or "fallback rejected"
            )[:4000],
        )
        _insert_event(
            cur,
            protection_id,
            None,
            "fallback_failed",
            {
                "actionId": int(action["id"]),
                "code": outcome.code,
                "statusBefore": outcome.status_before,
                "statusAfter": outcome.status_after,
                "orderPublicId": outcome.order_public_id,
            },
        )
        conn.commit()
    counts["fallback_failed"] += 1


def _resolve_fallback_order_id(
    conn: Any, protection: dict[str, Any]
) -> int | None:
    fallback_order_id = protection.get("fallback_order_id")
    if fallback_order_id is not None:
        return int(fallback_order_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT result FROM protection_actions
            WHERE protection_id = %s
              AND action = 'FALLBACK_CLOSE'
              AND status = 'APPLIED'
            ORDER BY id DESC
            LIMIT 1
            """,
            (protection["id"],),
        )
        row = cur.fetchone()
    conn.commit()
    result = row.get("result") if row and isinstance(row.get("result"), dict) else {}
    order_pub = result.get("orderPublicId")
    if not order_pub:
        return None
    try:
        uuid.UUID(str(order_pub))
    except ValueError:
        return None
    with _locked_protection(conn, int(protection["id"])) as (cur, _fresh):
        cur.execute(
            "SELECT id FROM orders WHERE public_id = %s::uuid",
            (str(order_pub),),
        )
        orow = cur.fetchone()
        resolved = int(orow["id"]) if orow is not None else None
        if resolved is not None:
            _update_protection_row(
                cur, int(protection["id"]), fallback_order_id=resolved
            )
        conn.commit()
    return resolved


def _monitor_fallback(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    counts: dict[str, int],
) -> None:
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None or str(protection["status"]).upper() != "FALLBACK_CLOSE":
        return
    fallback_order_id = _resolve_fallback_order_id(conn, protection)
    intent: dict[str, Any] | None = None
    if fallback_order_id is not None:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, state, order_id, filled_contracts
                FROM order_submit_intents
                WHERE order_id = %s
                """,
                (fallback_order_id,),
            )
            row = cur.fetchone()
        conn.commit()
        intent = dict(row) if row is not None else None
        if intent is not None:
            intent_state = str(intent.get("state") or "").upper()
            if intent_state in ("REJECTED", "CANCELED"):
                _set_manual_review(
                    conn,
                    protection_id,
                    now=now,
                    error="FALLBACK_REJECTED",
                    detail=f"fallback intent state={intent_state}",
                    counts=counts,
                    event_type="fallback_failed",
                    event_detail={
                        "intentId": int(intent["id"]),
                        "intentState": intent_state,
                        "fallbackOrderId": fallback_order_id,
                    },
                )
                counts["fallback_failed"] += 1
                return
            if intent_state in ("UNKNOWN", "BOOKING_HELD", "MANUAL_REVIEW"):
                _set_manual_review(
                    conn,
                    protection_id,
                    now=now,
                    error="FALLBACK_UNKNOWN",
                    detail=f"fallback intent state={intent_state}",
                    counts=counts,
                    event_type="fallback_unknown",
                    event_detail={
                        "intentId": int(intent["id"]),
                        "intentState": intent_state,
                        "fallbackOrderId": fallback_order_id,
                    },
                )
                counts["fallback_unknown"] += 1
                return
    base = _as_utc(
        protection.get("fallback_requested_at")
        or protection.get("updated_at")
        or protection.get("created_at")
    )
    timeout = fallback_timeout_sec()
    if base is not None and (now - base).total_seconds() > timeout:
        last_alert = _as_utc(protection.get("last_naked_alert_at"))
        threshold_moment = base + timedelta(seconds=timeout)
        if last_alert is None or last_alert < threshold_moment:
            with _locked_protection(conn, protection_id) as (cur, fresh):
                if str(fresh["status"]).upper() == "FALLBACK_CLOSE":
                    cur.execute(
                        """
                        UPDATE position_protections
                        SET last_naked_alert_at = %s,
                            updated_at = NOW()
                        WHERE id = %s
                        """,
                        (now, protection_id),
                    )
                    _insert_event(
                        cur,
                        protection_id,
                        None,
                        "naked_alert",
                        {
                            "reason": "FALLBACK_TIMEOUT",
                            "fallbackOrderId": fallback_order_id,
                            "intentState": (
                                str(intent.get("state")) if intent else None
                            ),
                            "elapsedSec": (now - base).total_seconds(),
                            "timeoutSec": timeout,
                        },
                    )
                    counts["naked_alerts"] += 1
                conn.commit()


# ---------------------------------------------------------------------------
# 零持仓 / 终态 / 裸仓
# ---------------------------------------------------------------------------


def _clear_naked(conn: Any, protection: dict[str, Any], now: datetime) -> None:
    if (
        protection.get("naked_since") is None
        and protection.get("last_naked_alert_at") is None
    ):
        return
    with _locked_protection(conn, int(protection["id"])) as (cur, _fresh):
        cur.execute(
            """
            UPDATE position_protections
            SET naked_since = NULL,
                last_naked_alert_at = NULL,
                updated_at = NOW()
            WHERE id = %s
            """,
            (int(protection["id"]),),
        )
        conn.commit()


def _emit_fallback_filled_once(
    conn: Any, protection_id: int, *, now: datetime, counts: dict[str, int]
) -> None:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        cur.execute(
            """
            SELECT 1 FROM protection_events
            WHERE protection_id = %s AND event_type = 'fallback_filled'
            LIMIT 1
            """,
            (protection_id,),
        )
        if cur.fetchone() is None:
            _insert_event(
                cur,
                protection_id,
                None,
                "fallback_filled",
                {
                    "fallbackOrderId": fresh.get("fallback_order_id"),
                    "positionQuantity": "0",
                },
            )
            counts["fallback_filled"] += 1
        conn.commit()


def _transition_closed(
    conn: Any, protection_id: int, *, now: datetime, counts: dict[str, int]
) -> None:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        status = str(fresh["status"]).upper()
        if status in ("CLOSED", "VOIDED"):
            conn.commit()
            return
        previous = status
        _update_protection_row(
            cur,
            protection_id,
            status="CLOSED",
            closed_at=now,
            naked_since=None,
            last_naked_alert_at=None,
        )
        _insert_event(
            cur,
            protection_id,
            None,
            "closed",
            {"previousStatus": previous, "positionQuantity": "0"},
        )
        counts["closed"] += 1
        conn.commit()


def _transition_voided(
    conn: Any, protection_id: int, *, now: datetime, counts: dict[str, int]
) -> None:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if str(fresh["status"]).upper() not in ("PENDING", "ATTACHING"):
            conn.commit()
            return
        _update_protection_row(
            cur,
            protection_id,
            status="VOIDED",
            closed_at=now,
            naked_since=None,
            last_naked_alert_at=None,
        )
        _insert_event(
            cur,
            protection_id,
            None,
            "voided",
            {"reason": "ENTRY_TERMINAL_NOT_FILLED"},
        )
        counts["voided"] = counts.get("voided", 0) + 1
        conn.commit()


def _handle_zero_position(
    conn: Any,
    protection: dict[str, Any],
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
) -> None:
    protection_id = int(protection["id"])
    legs = _load_legs(conn, protection_id)
    conn.commit()
    for leg in legs:
        status = str(leg["status"]).upper()
        leg_id = int(leg["id"])
        if status == "PENDING":
            _mark_leg_cancelled_local(
                conn,
                protection_id,
                leg_id,
                now=now,
                counts=counts,
                reason="POSITION_ZERO",
            )
        elif status == "OPEN":
            if real_execution.send_allowed():
                _cancel_leg(
                    conn,
                    protection_id,
                    leg_id,
                    now=now,
                    client=client,
                    counts=counts,
                    reason="POSITION_ZERO",
                )
            else:
                counts["writes_blocked"] += 1
    protection = _load_protection(conn, protection_id)
    legs = _load_legs(conn, protection_id)
    conn.commit()
    if protection is None:
        return
    status = str(protection["status"]).upper()
    if status in ("CLOSED", "VOIDED"):
        return
    if status in ("PENDING", "ATTACHING") and not legs:
        entry_state = _entry_state(conn, protection)
        conn.commit()
        if entry_state == "NEVER_FILLED":
            _transition_voided(conn, protection_id, now=now, counts=counts)
            return
        if entry_state in ("IN_FLIGHT", "UNKNOWN"):
            _clear_naked(conn, protection, now)
            return
    blockers = [
        l
        for l in legs
        if str(l["status"]).upper()
        in (
            "OPEN",
            "PENDING",
            "SUBMITTING",
            "UNKNOWN",
            "CANCEL_UNKNOWN",
            "CANCEL_PENDING",
            "TRIGGERED",
        )
    ]
    if blockers:
        _clear_naked(conn, protection, now)
        return
    if status == "MANUAL_REVIEW":
        _clear_naked(conn, protection, now)
        return
    if status == "FALLBACK_CLOSE":
        _emit_fallback_filled_once(
            conn, protection_id, now=now, counts=counts
        )
    _transition_closed(conn, protection_id, now=now, counts=counts)


def _update_naked(
    conn: Any,
    protection_id: int,
    *,
    desired_contracts: int | None,
    now: datetime,
    counts: dict[str, int],
) -> None:
    protection = _load_protection(conn, protection_id)
    if protection is None:
        conn.rollback()
        return
    legs = _load_legs(conn, protection_id)
    pos_qty = _task_position_qty(conn, protection)
    conn.commit()
    status = str(protection["status"]).upper()
    if status in ("CLOSED", "VOIDED"):
        _clear_naked(conn, protection, now)
        return
    if protection.get("cancel_requested_at") is not None:
        _clear_naked(conn, protection, now)
        return
    if pos_qty <= 0:
        _clear_naked(conn, protection, now)
        return
    reasons = compute_naked_reasons(protection, legs, desired_contracts)
    if not reasons:
        _clear_naked(conn, protection, now)
        return
    if protection.get("naked_since") is None:
        with _locked_protection(conn, protection_id) as (cur, fresh):
            if str(fresh["status"]).upper() in ("CLOSED", "VOIDED"):
                conn.commit()
                return
            if fresh.get("naked_since") is None:
                cur.execute(
                    """
                    UPDATE position_protections
                    SET naked_since = %s,
                        last_naked_alert_at = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (now, now, protection_id),
                )
                _insert_event(
                    cur,
                    protection_id,
                    None,
                    "naked_detected",
                    {
                        "reasons": reasons,
                        "contracts": (
                            str(desired_contracts)
                            if desired_contracts is not None
                            else None
                        ),
                        "positionQuantity": str(pos_qty),
                        "status": fresh["status"],
                    },
                )
                counts["naked_detected"] += 1
            conn.commit()
        return
    last_alert = _as_utc(protection.get("last_naked_alert_at"))
    alert_sec = naked_alert_sec()
    due = last_alert is None or (
        (now - last_alert).total_seconds() >= alert_sec and now > last_alert
    )
    if not due:
        return
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if str(fresh["status"]).upper() in ("CLOSED", "VOIDED"):
            conn.commit()
            return
        cur.execute(
            """
            UPDATE position_protections
            SET last_naked_alert_at = %s,
                updated_at = NOW()
            WHERE id = %s
            """,
            (now, protection_id),
        )
        _insert_event(
            cur,
            protection_id,
            None,
            "naked_alert",
            {
                "reasons": reasons,
                "contracts": (
                    str(desired_contracts)
                    if desired_contracts is not None
                    else None
                ),
                "positionQuantity": str(pos_qty),
                "status": fresh["status"],
                "nakedSince": str(fresh.get("naked_since")),
            },
        )
        counts["naked_alerts"] += 1
        conn.commit()


# ---------------------------------------------------------------------------
# 单个保护处理与扫描入口
# ---------------------------------------------------------------------------


def _empty_counts() -> dict[str, int]:
    return {
        "processed": 0,
        "attach_started": 0,
        "attached": 0,
        "closed": 0,
        "voided": 0,
        "legs_created": 0,
        "legs_submitted": 0,
        "legs_accepted": 0,
        "legs_rejected": 0,
        "legs_unknown": 0,
        "legs_triggered": 0,
        "legs_cancelled": 0,
        "legs_cancelled_externally": 0,
        "legs_reconciled": 0,
        "leg_cancel_unknown": 0,
        "fills_booked": 0,
        "fills_duplicate": 0,
        "retry_scheduled": 0,
        "retry_exhausted": 0,
        "resize_started": 0,
        "naked_detected": 0,
        "naked_alerts": 0,
        "alert_only": 0,
        "fallback_requested": 0,
        "fallbacks_submitted": 0,
        "fallback_unavailable": 0,
        "fallback_failed": 0,
        "fallback_unknown": 0,
        "fallback_filled": 0,
        "oversell_detected": 0,
        "manual_review": 0,
        "writes_blocked": 0,
        "skipped_not_armed": 0,
        "errors": 0,
    }


def _process_protection(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    injected_client: Any,
    counts: dict[str, int],
) -> None:
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return
    client, owned = _client_for_protection(conn, protection, injected_client)
    conn.commit()
    try:
        if str(protection["status"]).upper() in ("CLOSED", "VOIDED"):
            _cleanup_terminal_legs(
                conn,
                protection_id,
                now=now,
                client=client,
                counts=counts,
            )
            _clear_naked(conn, protection, now)
            return

        _reconcile_scan_start_legs(
            conn, protection, now=now, client=client, counts=counts
        )
        protection = _load_protection(conn, protection_id)
        conn.commit()
        if protection is None:
            return
        cancel_requested = protection.get("cancel_requested_at") is not None
        if cancel_requested:
            _cancel_all_live_legs(
                conn,
                protection_id,
                now=now,
                client=client,
                counts=counts,
                reason="CANCEL_REQUESTED",
            )
            protection = _load_protection(conn, protection_id)
            conn.commit()
            if protection is None:
                return

        position_rows = _task_positions(conn, protection)
        pos_qty = sum(
            (Decimal(str(row["quantity"])) for row in position_rows),
            Decimal("0"),
        )
        conn.commit()
        if pos_qty <= 0:
            _handle_zero_position(
                conn, protection, now=now, client=client, counts=counts
            )
            return

        spec = _resolve_spec(conn, protection, client)
        conn.commit()
        contract_value = spec.get("contract_value")
        tick_sz = spec.get("tick_sz")
        desired_contracts: int | None = None
        invalid_reason: tuple[str, str] | None = None
        if contract_value is None or contract_value <= 0:
            invalid_reason = (
                "CONTRACT_VALUE_UNAVAILABLE",
                "protection contract_value / entry spec ctVal unavailable",
            )
        else:
            directions = {
                str(row["direction"]).upper() for row in position_rows
            }
            if directions and directions != {
                str(protection["direction"]).upper()
            }:
                invalid_reason = (
                    "POSITION_DIRECTION_MISMATCH",
                    f"positions directions={sorted(directions)} "
                    f"!= {protection['direction']}",
                )
            else:
                try:
                    raw_contracts = Decimal(str(pos_qty)) / contract_value
                except Exception:  # noqa: BLE001
                    raw_contracts = None
                if (
                    raw_contracts is None
                    or not raw_contracts.is_finite()
                    or raw_contracts <= 0
                ):
                    invalid_reason = (
                        "QTY_NOT_INTEGRAL",
                        f"posQty={pos_qty} contractValue={contract_value}",
                    )
                elif raw_contracts != raw_contracts.to_integral_value():
                    invalid_reason = (
                        "QTY_NOT_INTEGRAL",
                        f"posQty={pos_qty} contractValue={contract_value} "
                        f"contracts={raw_contracts}",
                    )
                else:
                    desired_contracts = int(raw_contracts)
        if invalid_reason is not None:
            _set_manual_review(
                conn,
                protection_id,
                now=now,
                error=invalid_reason[0],
                detail=invalid_reason[1],
                counts=counts,
            )
        else:
            _persist_contract_progress(
                conn,
                protection_id,
                desired_contracts or 0,
                contract_value,
                now,
            )
        protection = _load_protection(conn, protection_id)
        conn.commit()
        if protection is None:
            return

        if str(protection["status"]).upper() == "PENDING":
            _transition_attach_started(
                conn, protection_id, now=now, counts=counts
            )
            protection = _load_protection(conn, protection_id)
            conn.commit()
            if protection is None:
                return

        _monitor_legs(
            conn, protection, now=now, client=client, counts=counts
        )
        protection = _load_protection(conn, protection_id)
        conn.commit()
        if protection is None:
            return

        if str(protection["status"]).upper() == "RETRY_EXHAUSTED":
            _handle_retry_exhausted(
                conn, protection_id, now=now, counts=counts
            )
            protection = _load_protection(conn, protection_id)
            conn.commit()
            if protection is None:
                return

        if (
            not cancel_requested
            and desired_contracts is not None
            and str(protection["status"]).upper()
            in ("ATTACHING", "ATTACHED", "RETRY_WAIT")
        ):
            legs = _load_legs(conn, protection_id)
            conn.commit()
            _maybe_resize(
                conn,
                protection_id,
                protection,
                legs,
                desired_contracts,
                now=now,
                client=client,
                counts=counts,
            )
            protection = _load_protection(conn, protection_id)
            conn.commit()
            if protection is None:
                return
            status = str(protection["status"]).upper()
            allow_attach = True
            if status == "RETRY_WAIT":
                next_at = _as_utc(protection.get("next_retry_at"))
                if next_at is not None and now < next_at:
                    allow_attach = False
                else:
                    _transition_retry_to_attaching(
                        conn, protection_id, now=now, counts=counts
                    )
                    protection = _load_protection(conn, protection_id)
                    conn.commit()
                    if protection is None:
                        return
                    status = str(protection["status"]).upper()
            if allow_attach and status == "ATTACHING":
                _attach_missing_legs(
                    conn,
                    protection_id,
                    desired_contracts=desired_contracts,
                    contract_value=contract_value,
                    spec=spec,
                    now=now,
                    client=client,
                    counts=counts,
                )
                protection = _load_protection(conn, protection_id)
                conn.commit()
                if protection is None:
                    return
            if str(protection["status"]).upper() == "RETRY_EXHAUSTED":
                _handle_retry_exhausted(
                    conn, protection_id, now=now, counts=counts
                )
                protection = _load_protection(conn, protection_id)
                conn.commit()
                if protection is None:
                    return

        if str(protection["status"]).upper() == "FALLBACK_CLOSE":
            _dispatch_fallback_action(
                conn, protection_id, now=now, counts=counts
            )
            protection = _load_protection(conn, protection_id)
            conn.commit()
            if protection is None:
                return
            if str(protection["status"]).upper() == "FALLBACK_CLOSE":
                pos_after = _task_position_qty(conn, protection)
                conn.commit()
                if pos_after <= 0:
                    _handle_zero_position(
                        conn,
                        protection,
                        now=now,
                        client=client,
                        counts=counts,
                    )
                    return
                _monitor_fallback(
                    conn, protection_id, now=now, counts=counts
                )
                protection = _load_protection(conn, protection_id)
                conn.commit()
                if protection is None:
                    return

        pos_final = _task_position_qty(conn, protection)
        conn.commit()
        if pos_final <= 0:
            _handle_zero_position(
                conn, protection, now=now, client=client, counts=counts
            )
            return
        _update_naked(
            conn,
            protection_id,
            desired_contracts=desired_contracts,
            now=now,
            counts=counts,
        )
    finally:
        if owned is not None:
            try:
                owned.close()
            except Exception:  # noqa: BLE001
                pass


def _list_scan_protections(
    conn: Any, limit: int, *, after_id: int | None = None
) -> list[int]:
    clauses = [
        """(
            p.status NOT IN ('CLOSED', 'VOIDED')
            OR EXISTS (
                SELECT 1 FROM protection_legs l
                WHERE l.protection_id = p.id
                  AND l.status IN (
                      'PENDING', 'SUBMITTING', 'OPEN', 'TRIGGERED',
                      'CANCEL_PENDING', 'UNKNOWN', 'CANCEL_UNKNOWN'
                  )
            )
        )"""
    ]
    params: list[Any] = []
    if after_id is not None and int(after_id) > 0:
        clauses.append("p.id > %s")
        params.append(int(after_id))
    params.append(int(limit))
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT p.id
            FROM position_protections p
            WHERE {' AND '.join(clauses)}
            ORDER BY p.id
            LIMIT %s
            """,
            params,
        )
        return [int(row["id"]) for row in cur.fetchall()]


def run_protection_scan(
    conn: Any,
    *,
    now: datetime | None = None,
    client: Any = None,
    limit: int | None = None,
    time_budget_sec: float | None = None,
) -> dict[str, int]:
    """执行一轮保护扫描；返回处理计数。

    未武装（``real_execution.send_allowed()`` 为 False）时直接返回
    ``skipped_not_armed=1``：不创建/使用交易所客户端、不发起任何读写、
    不修改保护/腿/事件状态。已武装时按模块级轮转游标处理，每轮从上次处理的
    id 之后继续（到末尾回绕），避免靠后的保护被时间预算饿死。
    """
    global _protection_scan_cursor_id
    moment = _utc(now) if now is not None else datetime.now(timezone.utc)
    counts = _empty_counts()
    if not real_execution.send_allowed():
        counts["skipped_not_armed"] = 1
        logger.debug(
            "protection scan skipped: %s is not enabled", real_execution.ARMED_ENV_VAR
        )
        return counts
    budget = protection_scan_limit(limit)
    time_budget = protection_time_budget(time_budget_sec)
    cursor = _protection_scan_cursor_id
    protection_ids = _list_scan_protections(
        conn, budget, after_id=cursor if cursor > 0 else None
    )
    if len(protection_ids) < budget and cursor > 0:
        remaining = budget - len(protection_ids)
        head = _list_scan_protections(conn, remaining, after_id=None)
        for pid in head:
            if len(protection_ids) >= budget:
                break
            if pid <= cursor:
                protection_ids.append(pid)
    conn.commit()
    if not protection_ids:
        _protection_scan_cursor_id = 0
        return counts
    started_at = time.monotonic()
    processed = 0
    last_processed_id: int | None = None
    for protection_id in protection_ids:
        if processed > 0 and (time.monotonic() - started_at) >= time_budget:
            break
        processed += 1
        last_processed_id = protection_id
        try:
            _process_protection(
                conn,
                protection_id,
                now=moment,
                injected_client=client,
                counts=counts,
            )
            counts["processed"] += 1
        except Exception:  # noqa: BLE001 - 单个保护失败不影响其他保护
            counts["errors"] += 1
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            logger.exception("protection %s scan failed", protection_id)
        conn.commit()
    if last_processed_id is not None:
        _protection_scan_cursor_id = last_processed_id
    return counts
