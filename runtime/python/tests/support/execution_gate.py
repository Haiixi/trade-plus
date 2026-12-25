"""构建与 Java RealExecutionPermitService.buildGate 完全同形的 gate 快照。

供单元测试与集成测试共用：字段名、嵌套结构、十进制字符串与微秒时间戳均
按 Java 契约输出，避免 Python 测试夹具自造键或键名漂移。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

_MISSING = object()


def _get(obj: Any, *names: str, default: Any = _MISSING) -> Any:
    if isinstance(obj, Mapping):
        for name in names:
            if name in obj:
                return obj[name]
    return default


def _micros(value: Any) -> int | None:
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
        number = int(value)
        magnitude = abs(number)
        if magnitude >= 10**14:
            return number
        if magnitude >= 10**11:
            return number * 1000
        return number * 1_000_000
    if isinstance(value, str):
        text = value.strip()
        if text.lstrip("-").isdigit():
            return _micros(int(text))
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.astimezone(timezone.utc).timestamp() * 1_000_000)
    raise ValueError(f"invalid timestamp: {value!r}")


def _dec_string(value: Any) -> str:
    if value is None:
        return "0"
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError) as ex:
        raise ValueError(f"invalid decimal: {value!r}") from ex
    if not dec.is_finite():
        raise ValueError(f"invalid decimal: {value!r}")
    if dec == 0:
        return "0"
    text = format(dec.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _direction(value: Any) -> str:
    return "SHORT" if str(value or "").strip().upper() == "SHORT" else "LONG"


def build_java_gate_fixture(
    *,
    task: Mapping[str, Any],
    account: Mapping[str, Any],
    connection: Mapping[str, Any],
    subscription: Mapping[str, Any],
    strategy: Mapping[str, Any],
    risk_state: Mapping[str, Any] | None = None,
    risk_limits: list[Mapping[str, Any]] | None = None,
    allocation: Mapping[str, Any] | None = None,
    bucket: Mapping[str, Any] | None = None,
    execution_mode: Mapping[str, Any] | None = None,
    price: Mapping[str, Any] | None = None,
    local_positions: list[Mapping[str, Any]] | None = None,
    exchange: Mapping[str, Any] | None = None,
    issued_at: Any = None,
    expires_at: Any = None,
) -> dict[str, Any]:
    task_id = _get(task, "id", "task_id", default=None)
    user_id = _get(task, "user_id", "userId", default=None)
    account_id = _get(task, "account_id", "accountId", default=None)
    strategy_id = _get(task, "strategy_id", "strategyId", default=None)
    subscription_id = _get(task, "subscription_id", "subscriptionId", default=None)
    connection_id = _get(
        task, "execution_connection_id", "executionConnectionId", default=None
    )
    allocation_id = _get(task, "allocation_id", "allocationId", default=None)
    instrument_id = _get(task, "instrument_id", "instrumentId", default="")
    interval = _get(task, "bar_interval", "interval", default="")
    amount = _dec_string(_get(task, "amount", default="0"))
    task_updated = _get(task, "updated_at", "updatedAt", "updatedAtMicros", default=None)
    if issued_at is None:
        issued_at = datetime.now(timezone.utc)
    if expires_at is None:
        expires_at = issued_at + timedelta(seconds=30)

    task_map = {
        "id": task_id,
        "userId": user_id,
        "accountId": account_id,
        "strategyId": strategy_id,
        "subscriptionId": subscription_id,
        "instrumentId": instrument_id,
        "interval": interval,
        "amount": amount,
        "enabled": bool(_get(task, "enabled", default=False)),
        "suspendedReason": _get(task, "suspended_reason", "suspendedReason", default=None),
        "archived": bool(_get(task, "archived", default=False)),
        "executionChannel": _get(
            task, "execution_channel", "executionChannel", default=None
        ),
        "executionConnectionId": connection_id,
        "allocationId": allocation_id,
        "updatedAtMicros": _micros(task_updated),
    }

    account_map = {
        "id": _get(account, "id", default=account_id),
        "status": _get(account, "status", default=None),
        "mode": _get(account, "mode", default=None),
        "assetClass": _get(account, "asset_class", "assetClass", default=None),
    }

    connection_map = {
        "id": _get(connection, "id", default=connection_id),
        "userId": _get(connection, "user_id", "userId", default=user_id),
        "accountId": _get(connection, "account_id", "accountId", default=account_id),
        "venue": _get(connection, "venue", default=None),
        "network": _get(connection, "network", default=None),
        "status": _get(connection, "status", default=None),
        "statusReason": _get(
            connection, "status_reason", "statusReason", default=None
        ),
        "lastVerifiedAtMicros": _micros(
            _get(
                connection,
                "last_verified_at",
                "lastVerifiedAt",
                "lastVerifiedAtMicros",
                default=None,
            )
        ),
    }

    exec_json = _get(subscription, "execution_json", "executionJson", default={})
    if isinstance(exec_json, str):
        try:
            exec_json = json.loads(exec_json)
        except ValueError:
            pass
    subscription_map = {
        "id": _get(subscription, "id", default=subscription_id),
        "status": _get(subscription, "status", default=None),
        "executionJson": exec_json,
        "updatedAtMicros": _micros(
            _get(subscription, "updated_at", "updatedAt", "updatedAtMicros", default=None)
        ),
    }

    strategy_map = {
        "id": _get(strategy, "id", default=strategy_id),
        "userId": _get(strategy, "user_id", "userId", default=user_id),
        "status": _get(strategy, "status", default=None),
        "assetClass": _get(strategy, "asset_class", "assetClass", default=None),
        "updatedAtMicros": _micros(
            _get(strategy, "updated_at", "updatedAt", "updatedAtMicros", default=None)
        ),
    }

    risk_state_map: dict[str, Any] | None = None
    if risk_state is not None:
        risk_state_map = {
            "killTriggeredAtMicros": _micros(
                _get(
                    risk_state,
                    "kill_triggered_at",
                    "killTriggeredAt",
                    "killTriggeredAtMicros",
                    default=None,
                )
            ),
            "cooldownUntilMicros": _micros(
                _get(
                    risk_state,
                    "cooldown_until",
                    "cooldownUntil",
                    "cooldownUntilMicros",
                    default=None,
                )
            ),
            "updatedAtMicros": _micros(
                _get(risk_state, "updated_at", "updatedAt", "updatedAtMicros", default=None)
            ),
        }

    limits = []
    for item in risk_limits or []:
        limits.append(
            {
                "scope": _get(item, "scope", default=None),
                "ownerId": _get(item, "owner_id", "ownerId", default=None),
                "updatedAtMicros": _micros(
                    _get(item, "updated_at", "updatedAt", "updatedAtMicros", default=None)
                ),
            }
        )

    allocation_map: dict[str, Any] | None = None
    bucket_map: dict[str, Any] | None = None
    if allocation is not None:
        alloc_id = _get(allocation, "id", default=allocation_id)
        alloc_amount = _dec_string(
            _get(allocation, "allocated_amount", "allocatedAmount", default="0")
        )
        alloc_status = _get(allocation, "status", default=None)
        alloc_updated = _micros(
            _get(allocation, "updated_at", "updatedAt", "updatedAtMicros", default=None)
        )
        allocation_map = {
            "id": alloc_id,
            "allocatedAmount": alloc_amount,
            "status": alloc_status,
            "updatedAtMicros": alloc_updated,
        }
        bucket_src = bucket if bucket is not None else allocation
        bucket_map = {
            "allocationId": _get(bucket_src, "allocation_id", "allocationId", default=alloc_id),
            "allocatedAmount": _dec_string(
                _get(bucket_src, "allocated_amount", "allocatedAmount", default=alloc_amount)
            ),
            "status": _get(bucket_src, "status", default=alloc_status),
        }

    execution_mode_map: dict[str, Any] | None = None
    if execution_mode is not None:
        execution_mode_map = {
            "mode": _get(execution_mode, "mode", default=None),
            "updatedAtMicros": _micros(
                _get(execution_mode, "updated_at", "updatedAt", "updatedAtMicros", default=None)
            ),
        }

    price_map: dict[str, Any] | None = None
    if price is not None:
        price_map = {
            "instrumentId": _get(
                price, "instrument_id", "instrumentId", default=instrument_id
            ),
            "interval": _get(price, "interval", "bar_interval", default=interval),
            "openTimeMicros": _micros(
                _get(price, "open_time", "openTime", "openTimeMicros", default=None)
            ),
            "close": _dec_string(_get(price, "close", default="0")),
        }

    local_positions_list = []
    for row in local_positions or []:
        local_positions_list.append(
            {
                "id": _get(row, "id", default=None),
                "direction": _direction(_get(row, "direction", default="LONG")),
                "quantity": _dec_string(_get(row, "quantity", default="0")),
            }
        )

    exchange_map: dict[str, Any] | None = None
    if exchange is not None:
        exchange_positions = []
        for row in _get(exchange, "positions", default=[]) or []:
            contracts = Decimal(
                str(_get(row, "contracts", "pos", "size", "quantity", default="0"))
            )
            contracts = abs(contracts)
            if contracts == 0:
                continue
            pos_side = str(
                _get(row, "posSide", "pos_side", "side", "direction", default="long")
            ).lower()
            exchange_positions.append(
                {
                    "instId": str(
                        _get(row, "instId", "inst_id", "instrumentId", default="")
                    ),
                    "posSide": pos_side,
                    "contracts": _dec_string(contracts),
                    "notional": _dec_string(
                        _get(row, "notional", default="0")
                    ),
                }
            )
        pending_orders = []
        for row in _get(exchange, "pendingOrders", "pending_orders", default=[]) or []:
            if isinstance(row, Mapping):
                cl = str(_get(row, "clOrdId", "cl_ord_id", default="") or "").strip()
                inst = str(_get(row, "instId", "inst_id", default="") or "")
                notional = _dec_string(_get(row, "notional", default="0"))
            else:
                cl = str(row or "").strip()
                inst = ""
                notional = "0"
            if not cl:
                continue
            pending_orders.append(
                {"instId": inst, "clOrdId": cl, "notional": notional}
            )
        exchange_map = {
            "equity": _dec_string(_get(exchange, "equity", default="0")),
            "available": _dec_string(
                _get(exchange, "available", "availBal", "avail_bal", default="0")
            ),
            "positions": exchange_positions,
            "pendingOrders": pending_orders,
        }

    return {
        "version": 1,
        "taskId": task_id,
        "userId": user_id,
        "accountId": account_id,
        "connectionId": connection_id,
        "subscriptionId": subscription_id,
        "strategyId": strategy_id,
        "allocationId": allocation_id,
        "instrumentId": instrument_id,
        "interval": interval,
        "amount": amount,
        "issuedAtMicros": _micros(issued_at),
        "expiresAtMicros": _micros(expires_at),
        "task": task_map,
        "account": account_map,
        "connection": connection_map,
        "subscription": subscription_map,
        "strategy": strategy_map,
        "riskState": risk_state_map,
        "riskLimits": limits,
        "allocation": allocation_map,
        "bucket": bucket_map,
        "executionMode": execution_mode_map,
        "price": price_map,
        "localPositions": local_positions_list,
        "exchange": exchange_map,
    }


__all__ = ["build_java_gate_fixture"]
