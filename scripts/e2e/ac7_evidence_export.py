#!/usr/bin/env python3
"""AC-7 脱敏证据导出器（离线、只读数据库、无网络）。

用途：在真实 Deepcoin Testnet/Demo 环境（已另行授权）完成操作后，操作者只读本地业务库
并提供脱敏的外部事实快照 JSON，导出符合 ``scripts/e2e/ac7_acceptance_check.py --verify``
的 ``ac7-evidence.json``。本工具也可在隔离 PostgreSQL + 本地回环替身上做离线演练；
离线演练产物明确不是真实 AC-7 证据。

安全与边界：
- 不导入/使用任何网络模块，不解析或请求交易所 URL；只通过 ``psycopg`` 连接
  ``--dsn-env`` 指定的环境变量所指向的数据库（默认 ``PG_DSN``），不接受命令行明文 DSN。
- 连接后强制只读事务（``conn.read_only = True`` 并在事务内校验
  ``SHOW transaction_read_only = on``），设置 UTC 时区；只执行 SELECT，不执行 DDL/DML。
- 只查询必要列/表；不读取 ``exchange_secrets``、``raw_last_response``、
  ``raw_last_detail``、保护事件 ``detail``/``reason`` 等原始或敏感字段。
- 输出 JSON 只含 ``ac7_acceptance_evidence_sample.json`` 允许的字段，数值为十进制字符串；
  不输出凭据/密钥/令牌/DSN/密码/Authorization/DC-ACCESS/原始请求响应/内部备注。
- stdout/stderr 只输出安全摘要；异常只报告错误类别或安全字段，不打印 DSN、环境变量值
  或数据库原始参数/行值。任何缺失、冲突或无法证明来源的必填字段都 fail-closed（非零退出、
  不写半成品）。

快照 JSON（脱敏外部事实；真实环境由操作者从测试环境页面/只读 API 填入，本工具不联网）：
  {
    "environment": "TESTNET_ALIAS",
    "accountPublicId": "<account public uuid>",
    "venueBalanceBefore": "1000",
    "venueBalanceAfter": "1029.811",
    "cashBefore": "1000",
    "positionQuantityBefore": "0.003",
    "positionQuantityAfter": "0",
    "disabledAt": "2026-12-22T00:06:00Z",
    "note": "可选脱敏说明"
  }
  - ``environment`` 必须与 ``--environment`` 一致；``accountPublicId`` 必须与任务所属账户一致。
  - ``positionQuantityBefore``/``positionQuantityAfter`` 为本次交易开仓后/平仓后的基础持仓数量，
    必须与数据库 ``fills`` 的开平汇总一致；``cashBefore``/交易所余额前后必须与本地账本及
    ``fills`` 的算术关系一致（否则 fail-closed）。
  - ``disabledAt`` 可省略：存在 ``trade_task_logs`` 最近 ``event='DISABLED'`` 日志时以 DB
    日志时间为权威值；快照若同时提供必须与 DB 日志相差不超过 1 秒（否则 fail-closed）；
    无 DB 日志时回退到快照值并注明限制；两者皆无则 fail-closed。
  - 禁止出现凭据类字段或值；未知字段/敏感字段/凭据样式值会被拒绝（不输出具体值）。

字段映射（V1..V72）：
  - task/account：``trade_tasks`` + ``accounts`` + ``exchange_connections``
  - orders：``orders`` + 匹配 ``order_submit_intents``（contracts/contract_value/client_order_id）
    或 ``protection_legs``+``position_protections``；证据 ``clientOrderId`` 使用外部客户单号
    （有 intent 取 ``order_submit_intents.client_order_id``；仅有保护腿取
    ``protection_legs.client_order_id`` 且须与 ``orders.client_order_id`` 一致），不输出
    ``plan-...`` 等内部幂等号；非 PROTECTION 订单 ``quantity`` 为计划基础量，允许大于
    ``contracts*contractValue``（实际成交基础量），PROTECTION 订单须满足
    ``quantity == contracts*contractValue``；成交量/手续费/均价/已实现盈亏以该订单 ``fills``
    十进制汇总为准并与意图/腿累计字段核对（intent 核对 filled/fee/avg/feeCcy；leg 核对
    filled/fee/avg/feeCcy/realized_pnl）
  - fills：``fills``（经 ``orders.trade_task_id`` 归属）；side/posSide 按方向与开平推导；
    成交 ``clientOrderId`` 与所属订单的外部客户单号一致
  - protections：``position_protections`` + ``protection_legs`` + ``protection_events``；
    ``positionQuantity`` 取实际 ``position_protections.contracts * contract_value`` 并校验
    等于入场订单 ``fills`` 基础量合计；``planned_quantity`` 仅作登记计划量参考（不用于
    ``positionQuantity``，也不要求等于 ``contracts*contractValue``）
  - accounting：``accounts.cash`` + ``fills`` 汇总 + 快照 cashBefore
  - disableCheck：``trade_tasks.enabled`` + ``trade_task_logs`` + 停用后按
    ``orders.created_at`` 与 ``order_submit_intents.created_at/last_submitted_at/submit_started_at``
    统计的去重订单数
  - 数值输出：``Decimal`` 规范十进制字符串（无科学计数法、去掉多余尾零；零输出 ``"0"``）。

用法：
  runtime/python/.venv/bin/python scripts/e2e/ac7_evidence_export.py \\
    --task-public-id <UUID> --environment TESTNET_ALIAS \\
    --snapshot /path/to/snapshot.json --out /path/to/ac7-evidence.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

_SCRIPT_DIR = Path(__file__).resolve().parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

import ac7_acceptance_check as ac7  # noqa: E402  (sibling offline script, stdlib only)

SCHEMA_VERSION = ac7.SCHEMA_VERSION
EVIDENCE_KIND = ac7.EVIDENCE_KIND

ALLOWED_EVIDENCE_KEYS = frozenset(
    {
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
)
ALLOWED_SNAPSHOT_KEYS = frozenset(
    {
        "environment",
        "accountPublicId",
        "venueBalanceBefore",
        "venueBalanceAfter",
        "cashBefore",
        "positionQuantityBefore",
        "positionQuantityAfter",
        "disabledAt",
        "note",
    }
)
SNAPSHOT_REQUIRED_KEYS = (
    "environment",
    "accountPublicId",
    "venueBalanceBefore",
    "venueBalanceAfter",
    "cashBefore",
    "positionQuantityBefore",
    "positionQuantityAfter",
)

# 与 runtime/python/tradepulse_runtime/execution_engine/deepcoin.py 的 INSTRUMENT_MAP 保持一致。
# 本脚本不导入 deepcoin/httpx，避免引入网络模块。
INSTRUMENT_INST_ID_MAP = {
    "BINANCE:SWAP:BTC-USDT": "BTC-USDT-SWAP",
    "BINANCE:SWAP:ETH-USDT": "ETH-USDT-SWAP",
}

ENV_ALIAS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")
ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
URL_RE = re.compile(r"(?i)https?://")
FORBIDDEN_SECRET_VALUE_RE = re.compile(
    r"(?i)(postgres(?:ql)?://|mysql://|authorization\s*:|dc-access-|"
    r"bearer\s+\S+|-----begin [a-z ]*private key-----|api[_-]?key\s*[:=])"
)

REL_TOL = Decimal("1e-12")
DEFAULT_NOTE = (
    "Redacted AC-7 evidence exported offline by scripts/e2e/ac7_evidence_export.py "
    "from the local database and an operator-provided redacted snapshot; no network access."
)
DISABLE_NOTE = (
    "newSubmissionsAfterDisable counts distinct task orders created after disabledAt plus "
    "orders whose order_submit_intents row was created, last_submitted_at, or submit_started_at "
    "after disabledAt. When trade_task_logs has a DISABLED event, that DB timestamp is the "
    "authoritative disabledAt; a snapshot disabledAt must agree within 1 second. Snapshot "
    "disabledAt is only a fallback when no DISABLED log exists (and the note states that limitation)."
)
DISABLE_FALLBACK_LIMITATION = (
    " LIMITATION: no trade_task_logs DISABLED event exists for this task; disabledAt fell back "
    "to the operator-provided snapshot value."
)


class ExportError(Exception):
    """fail-closed 错误：只携带错误类别代码和安全的字段/计数描述。"""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


# ---------------------------------------------------------------------------
# 通用数值/时间工具
# ---------------------------------------------------------------------------


def _close(left: Decimal, right: Decimal) -> bool:
    if left == right:
        return True
    scale = max(Decimal(1), abs(left), abs(right))
    return abs(left - right) <= REL_TOL * scale


def _dec_str(value: Decimal) -> str:
    """规范十进制字符串：无科学计数法、去掉多余尾零，零为 "0"。"""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("", "-0"):
        text = "0"
    return text


def _as_decimal(value: Any, code: str, detail: str = "") -> Decimal:
    if value is None or isinstance(value, bool):
        raise ExportError(code, detail or "decimal value missing")
    try:
        text = str(value).strip()
        if not text:
            raise ExportError(code, detail or "decimal value empty")
        result = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ExportError(code, detail or "decimal value invalid") from exc
    if not result.is_finite():
        raise ExportError(code, detail or "decimal value not finite")
    return result


def _require_text(value: Any, code: str, detail: str = "") -> str:
    if not isinstance(value, str) or not value.strip():
        raise ExportError(code, detail or "required text field missing")
    return value.strip()


def _contains_secret_like_value(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_contains_secret_like_value(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_secret_like_value(item) for item in value)
    if isinstance(value, str):
        return bool(FORBIDDEN_SECRET_VALUE_RE.search(value))
    return False


def _format_utc(value: datetime | None, code: str = "TIMESTAMP_INVALID") -> str | None:
    if value is None:
        return None
    if not isinstance(value, datetime):
        raise ExportError(code, "timestamp is not a datetime")
    if value.tzinfo is None:
        raise ExportError(code, "timestamp has no timezone")
    utc = value.astimezone(timezone.utc)
    text = utc.strftime("%Y-%m-%dT%H:%M:%S")
    if utc.microsecond:
        text += f".{utc.microsecond:06d}"
    return text + "Z"


def _parse_iso_utc(value: Any, code: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ExportError(code, "timestamp field must be a non-empty string")
    raw = value.strip()
    if raw.endswith(("Z", "z")):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ExportError(code, "timestamp is not valid ISO-8601") from exc
    if parsed.tzinfo is None:
        raise ExportError(code, "timestamp must include a timezone")
    return parsed.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# 快照校验（纯函数，可在无 DB 情况下单测）
# ---------------------------------------------------------------------------


def validate_environment_alias(environment: Any) -> str:
    if not isinstance(environment, str) or not environment.strip():
        raise ExportError("ARG_INVALID_ENVIRONMENT", "environment alias is required")
    text = environment.strip()
    if not ENV_ALIAS_RE.fullmatch(text):
        raise ExportError("ARG_INVALID_ENVIRONMENT", "environment alias has invalid format")
    return text


def validate_snapshot(data: Any, expected_environment: str) -> dict[str, Any]:
    """校验并规范化脱敏快照；任何非法/敏感/未知内容 fail-closed。"""
    if not isinstance(data, dict):
        raise ExportError("SNAPSHOT_INVALID", "snapshot JSON must be an object")
    forbidden = ac7._scan_forbidden(data)
    if forbidden or _contains_secret_like_value(data):
        raise ExportError(
            "SNAPSHOT_FORBIDDEN",
            "snapshot contains forbidden credential-like fields or values (details redacted)",
        )
    unknown = sorted(set(data.keys()) - ALLOWED_SNAPSHOT_KEYS)
    if unknown:
        raise ExportError(
            "SNAPSHOT_UNKNOWN_FIELD",
            f"snapshot contains {len(unknown)} unexpected field(s) (names redacted)",
        )
    missing = [
        key
        for key in SNAPSHOT_REQUIRED_KEYS
        if key not in data or data.get(key) is None
    ]
    if missing:
        raise ExportError(
            "SNAPSHOT_FIELD_MISSING",
            "missing required snapshot field(s): " + ", ".join(missing),
        )

    env_raw = data.get("environment")
    if not isinstance(env_raw, str) or not env_raw.strip():
        raise ExportError("SNAPSHOT_FIELD_MISSING", "environment is empty")
    environment = env_raw.strip()
    if environment != expected_environment:
        raise ExportError(
            "SNAPSHOT_ENVIRONMENT_MISMATCH",
            "snapshot environment does not match --environment",
        )

    account_raw = data.get("accountPublicId")
    if not isinstance(account_raw, str) or not account_raw.strip():
        raise ExportError("SNAPSHOT_FIELD_MISSING", "accountPublicId is empty")
    try:
        account_public_id = str(uuid.UUID(account_raw.strip()))
    except (ValueError, AttributeError) as exc:
        raise ExportError("SNAPSHOT_FIELD_INVALID", "accountPublicId is not a UUID") from exc

    snapshot: dict[str, Any] = {
        "environment": environment,
        "accountPublicId": account_public_id,
        "venueBalanceBefore": _as_decimal(
            data.get("venueBalanceBefore"),
            "SNAPSHOT_FIELD_INVALID",
            "venueBalanceBefore is invalid",
        ),
        "venueBalanceAfter": _as_decimal(
            data.get("venueBalanceAfter"),
            "SNAPSHOT_FIELD_INVALID",
            "venueBalanceAfter is invalid",
        ),
        "cashBefore": _as_decimal(
            data.get("cashBefore"),
            "SNAPSHOT_FIELD_INVALID",
            "cashBefore is invalid",
        ),
        "positionQuantityBefore": _as_decimal(
            data.get("positionQuantityBefore"),
            "SNAPSHOT_FIELD_INVALID",
            "positionQuantityBefore is invalid",
        ),
        "positionQuantityAfter": _as_decimal(
            data.get("positionQuantityAfter"),
            "SNAPSHOT_FIELD_INVALID",
            "positionQuantityAfter is invalid",
        ),
    }

    disabled_raw = data.get("disabledAt")
    if disabled_raw is None:
        snapshot["disabledAt"] = None
    else:
        snapshot["disabledAt"] = _parse_iso_utc(disabled_raw, "SNAPSHOT_FIELD_INVALID")

    note_raw = data.get("note")
    if note_raw is not None and not isinstance(note_raw, str):
        raise ExportError("SNAPSHOT_FIELD_INVALID", "note must be a string")
    snapshot["note"] = note_raw
    return snapshot


def load_snapshot(path: Path, expected_environment: str) -> dict[str, Any]:
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ExportError("SNAPSHOT_READ_FAILED", type(exc).__name__) from exc
    try:
        data = json.loads(raw_text, parse_float=Decimal)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ExportError("SNAPSHOT_INVALID_JSON", type(exc).__name__) from exc
    return validate_snapshot(data, expected_environment)


# ---------------------------------------------------------------------------
# 数据库只读查询（显式列，不读取敏感列）
# ---------------------------------------------------------------------------


def _read_dsn(dsn_env_name: str) -> str:
    name = str(dsn_env_name or "").strip()
    if not name or not ENV_NAME_RE.fullmatch(name):
        raise ExportError("ARG_INVALID_DSN_ENV", "dsn env var name has invalid format")
    dsn = os.environ.get(name, "").strip()
    if not dsn:
        raise ExportError("DB_DSN_MISSING", f"environment variable {name} is unset or empty")
    return dsn


def _fetch_rows(cur: Any, task_uuid: str) -> dict[str, Any]:
    cur.execute(
        """
        SELECT t.id, t.public_id, t.user_id, t.account_id, t.instrument_id,
               t.execution_channel, t.execution_connection_id, t.enabled,
               a.public_id AS account_public_id,
               a.mode AS account_mode,
               a.asset_class AS account_asset_class,
               a.currency AS account_currency,
               a.cash AS account_cash,
               c.public_id AS connection_public_id,
               c.venue AS connection_venue,
               c.status AS connection_status,
               c.account_id AS connection_account_id
        FROM trade_tasks t
        JOIN accounts a ON a.id = t.account_id
        LEFT JOIN exchange_connections c ON c.id = t.execution_connection_id
        WHERE t.public_id = %s::uuid
        """,
        (task_uuid,),
    )
    task_row = cur.fetchone()
    rows: dict[str, Any] = {
        "task": dict(task_row) if task_row is not None else None,
        "orders": [],
        "intents": [],
        "fills": [],
        "protections": [],
        "legs": [],
        "events": [],
        "open_positions": [],
        "latest_disabled": None,
    }
    if rows["task"] is None:
        return rows
    task_id = int(rows["task"]["id"])

    cur.execute(
        """
        SELECT id, public_id, account_id, instrument_id, side, quantity, price,
               status, client_order_id, venue, venue_order_id, order_type,
               allocation_id, trade_task_id, direction, position_effect,
               leverage, order_source, created_at
        FROM orders
        WHERE trade_task_id = %s
        ORDER BY created_at, id
        """,
        (task_id,),
    )
    rows["orders"] = [dict(r) for r in cur.fetchall()]
    order_ids = [int(r["id"]) for r in rows["orders"]]

    cur.execute(
        """
        SELECT order_id, client_order_id, venue_order_id, contracts, contract_value,
               filled_contracts, avg_fill_px, fee_total, fee_ccy, realized_pnl,
               created_at, last_submitted_at, submit_started_at, direction,
               position_effect, order_type, inst_id, trade_task_id, account_id, venue
        FROM order_submit_intents
        WHERE trade_task_id = %s OR order_id = ANY(%s::bigint[])
        ORDER BY id
        """,
        (task_id, order_ids),
    )
    rows["intents"] = [dict(r) for r in cur.fetchall()]

    cur.execute(
        """
        SELECT f.id, f.order_id, f.quantity, f.price, f.fee, f.created_at,
               f.direction, f.position_effect, f.venue, f.venue_trade_id,
               f.fee_ccy, f.contracts, f.realized_pnl
        FROM fills f
        JOIN orders o ON o.id = f.order_id
        WHERE o.trade_task_id = %s
        ORDER BY f.created_at, f.id
        """,
        (task_id,),
    )
    rows["fills"] = [dict(r) for r in cur.fetchall()]

    cur.execute(
        """
        SELECT id, public_id, account_id, trade_task_id, entry_order_id,
               connection_id, instrument_id, inst_id, venue, direction,
               entry_price, stop_price, take_profit_price, planned_quantity,
               contracts, contract_value, status, fallback_mode,
               fallback_order_id, closed_at, created_at
        FROM position_protections
        WHERE trade_task_id = %s
        ORDER BY created_at, id
        """,
        (task_id,),
    )
    rows["protections"] = [dict(r) for r in cur.fetchall()]
    protection_ids = [int(r["id"]) for r in rows["protections"]]

    if protection_ids:
        cur.execute(
            """
            SELECT id, protection_id, leg_type, attempt_no, client_order_id,
                   order_id, venue_order_id, trigger_price, contracts,
                   base_quantity, side, pos_side, status, filled_contracts,
                   avg_fill_px, fee_total, fee_ccy, realized_pnl, error_code,
                   last_error, submitted_at, opened_at, triggered_at, filled_at,
                   cancelled_at
            FROM protection_legs
            WHERE protection_id = ANY(%s::bigint[])
            ORDER BY id
            """,
            (protection_ids,),
        )
        rows["legs"] = [dict(r) for r in cur.fetchall()]
        cur.execute(
            """
            SELECT id, protection_id, event_type, actor
            FROM protection_events
            WHERE protection_id = ANY(%s::bigint[])
            ORDER BY id
            """,
            (protection_ids,),
        )
        rows["events"] = [dict(r) for r in cur.fetchall()]

    cur.execute(
        """
        SELECT id, quantity
        FROM positions
        WHERE trade_task_id = %s AND COALESCE(quantity, 0) <> 0
        ORDER BY id
        """,
        (task_id,),
    )
    rows["open_positions"] = [dict(r) for r in cur.fetchall()]

    cur.execute(
        """
        SELECT created_at
        FROM trade_task_logs
        WHERE trade_task_id = %s AND event = 'DISABLED'
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (task_id,),
    )
    disabled_row = cur.fetchone()
    rows["latest_disabled"] = dict(disabled_row) if disabled_row is not None else None
    return rows


# ---------------------------------------------------------------------------
# 证据构建
# ---------------------------------------------------------------------------


def _safe_error_text(value: Any, code: str, detail: str) -> str | None:
    """保护腿 last_error 只允许安全短文本；含 URL/凭据样式/换行或过长即 fail-closed。"""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ExportError(code, detail)
    text = value.strip()
    if not text:
        return None
    if len(text) > 500 or "\n" in text or "\r" in text or URL_RE.search(text):
        raise ExportError(code, detail)
    if ac7._scan_forbidden({"lastError": text}):
        raise ExportError(code, detail)
    return text


def _build_order_meta(
    order: dict[str, Any],
    *,
    task: dict[str, Any],
    intent: dict[str, Any] | None,
    leg: dict[str, Any] | None,
    protection: dict[str, Any] | None,
) -> dict[str, Any]:
    code_missing = "ORDER_FIELD_MISSING"
    for key in (
        "public_id",
        "client_order_id",
        "venue_order_id",
        "order_source",
        "order_type",
        "position_effect",
        "direction",
        "side",
        "status",
        "venue",
        "instrument_id",
        "created_at",
    ):
        if order.get(key) is None or (isinstance(order.get(key), str) and not order[key].strip()):
            raise ExportError(code_missing, f"order required field missing: {key}")
    if str(order["venue"]).upper() != "DEEPCOIN":
        raise ExportError("ORDER_FIELD_CONFLICT", "order venue is not DEEPCOIN")
    if int(order["account_id"]) != int(task["account_id"]):
        raise ExportError("ORDER_FIELD_CONFLICT", "order account differs from task account")
    if str(order["instrument_id"]) != str(task["instrument_id"]):
        raise ExportError("ORDER_FIELD_CONFLICT", "order instrument differs from task instrument")

    direction = str(order["direction"]).upper()
    effect = str(order["position_effect"]).upper()
    combo = ac7.EXPECTED_ORDER_SIDE.get((direction, effect))
    if combo is None:
        raise ExportError("ORDER_FIELD_CONFLICT", "order direction/positionEffect invalid")
    if str(order["side"]).upper() != combo:
        raise ExportError("ORDER_FIELD_CONFLICT", "order side does not match direction/positionEffect")

    quantity = _as_decimal(order["quantity"], code_missing, "order quantity missing")
    price = _as_decimal(order["price"], code_missing, "order price missing")
    if quantity <= 0 or price <= 0:
        raise ExportError("ORDER_FIELD_CONFLICT", "order quantity/price must be positive")

    candidates: list[tuple[Decimal, Decimal]] = []
    # 外部客户单号（交易所 clOrdId）：真实 Java 计划单 orders.client_order_id 为内部
    # ``plan-<uuid>``，外部 clOrdId（TP...）写在 order_submit_intents.client_order_id；
    # 保护腿订单的 orders.client_order_id 与 protection_legs.client_order_id 相同（TPP...）。
    external_client_order_id: str | None = None
    if intent is not None:
        intent_client_id = str(intent.get("client_order_id") or "").strip()
        if not intent_client_id:
            raise ExportError("ORDER_CONTRACT_CONFLICT", "intent clientOrderId missing")
        external_client_order_id = intent_client_id
        if str(intent.get("direction") or "").upper() != direction:
            raise ExportError("ORDER_CONTRACT_CONFLICT", "intent direction differs from order")
        if str(intent.get("position_effect") or "").upper() != effect:
            raise ExportError("ORDER_CONTRACT_CONFLICT", "intent positionEffect differs from order")
        if str(intent.get("order_type") or "").upper() != str(order["order_type"]).upper():
            raise ExportError("ORDER_CONTRACT_CONFLICT", "intent orderType differs from order")
        intent_venue = str(intent.get("venue_order_id") or "").strip()
        order_venue = str(order["venue_order_id"]).strip()
        if intent_venue and order_venue and intent_venue != order_venue:
            raise ExportError("ORDER_CONTRACT_CONFLICT", "intent venueOrderId differs from order")
        intent_contracts = _as_decimal(
            intent.get("contracts"), "ORDER_FIELD_MISSING", "intent contracts missing"
        )
        intent_cv = _as_decimal(
            intent.get("contract_value"), "ORDER_FIELD_MISSING", "intent contract_value missing"
        )
        if intent_contracts <= 0 or intent_contracts != intent_contracts.to_integral_value():
            raise ExportError("ORDER_FIELD_CONFLICT", "intent contracts not positive integer")
        if intent_cv <= 0:
            raise ExportError("ORDER_FIELD_CONFLICT", "intent contractValue not positive")
        candidates.append((intent_contracts, intent_cv))

    if leg is not None:
        if protection is None:
            raise ExportError("ORDER_CONTRACT_SOURCE_MISSING", "protection leg has no protection row")
        leg_client_id = str(leg.get("client_order_id") or "").strip()
        if not leg_client_id:
            raise ExportError("ORDER_CONTRACT_CONFLICT", "protection leg clientOrderId missing")
        if leg_client_id != str(order["client_order_id"]).strip():
            raise ExportError(
                "ORDER_CONTRACT_CONFLICT", "protection leg clientOrderId differs from order"
            )
        if external_client_order_id is None:
            external_client_order_id = leg_client_id
        leg_contracts = _as_decimal(
            leg.get("contracts"), "ORDER_FIELD_MISSING", "protection leg contracts missing"
        )
        prot_cv = _as_decimal(
            protection.get("contract_value"),
            "ORDER_FIELD_MISSING",
            "protection contract_value missing",
        )
        if leg_contracts <= 0 or leg_contracts != leg_contracts.to_integral_value():
            raise ExportError("ORDER_FIELD_CONFLICT", "leg contracts not positive integer")
        if prot_cv <= 0:
            raise ExportError("ORDER_FIELD_CONFLICT", "protection contractValue not positive")
        if str(protection.get("direction") or "").upper() != direction:
            raise ExportError("ORDER_CONTRACT_CONFLICT", "protection direction differs from order")
        candidates.append((leg_contracts, prot_cv))

    if not candidates:
        raise ExportError(
            "ORDER_CONTRACT_SOURCE_MISSING",
            "order has neither order_submit_intents nor protection_legs contract source",
        )
    if external_client_order_id is None:
        raise ExportError("ORDER_CONTRACT_SOURCE_MISSING", "order has no external clientOrderId")
    contracts, contract_value = candidates[0]
    for other_contracts, other_cv in candidates[1:]:
        if not _close(contracts, other_contracts) or not _close(contract_value, other_cv):
            raise ExportError("ORDER_CONTRACT_CONFLICT", "order contract sources conflict")

    is_protection_order = str(order.get("order_source") or "").upper() == "PROTECTION"
    if is_protection_order:
        # 保护订单由保护模块按腿 base_quantity 写入，必须严格等于 contracts * contractValue。
        if leg is None:
            raise ExportError("ORDER_CONTRACT_SOURCE_MISSING", "protection order has no protection leg")
        if not _close(quantity, contracts * contract_value):
            raise ExportError(
                "ORDER_QUANTITY_CONFLICT",
                "protection order quantity does not equal contracts * contractValue",
            )
    else:
        # 非保护订单的 quantity 是原计划基础量（真实 Java 不回写张数），允许大于实际成交基础量
        # contracts * contractValue；小于该值则合同矛盾（成交基础量不可能超过计划量）。
        if quantity < contracts * contract_value and not _close(
            quantity, contracts * contract_value
        ):
            raise ExportError(
                "ORDER_QUANTITY_CONFLICT",
                "order quantity is less than contracts * contractValue",
            )

    return {
        "contracts": contracts,
        "contract_value": contract_value,
        "quantity": quantity,
        "price": price,
        "direction": direction,
        "position_effect": effect,
        "client_order_id": external_client_order_id,
    }


def _normalize_fills(
    fill_rows: list[dict[str, Any]],
    orders_by_id: dict[int, dict[str, Any]],
    order_meta: dict[int, dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[int, list[dict[str, Any]]]]:
    normalized: list[dict[str, Any]] = []
    by_order: dict[int, list[dict[str, Any]]] = defaultdict(list)
    seen_trade_ids: set[str] = set()
    for row in fill_rows:
        order_id = int(row["order_id"])
        order = orders_by_id.get(order_id)
        if order is None:
            raise ExportError("FILL_FIELD_MISSING", "fill references unknown task order")
        meta = order_meta.get(order_id)
        if meta is None:
            raise ExportError("FILL_FIELD_MISSING", "fill order metadata missing")
        if str(row.get("venue") or "").upper() != "DEEPCOIN":
            raise ExportError("FILL_VENUE_INVALID", "fill venue is not DEEPCOIN")
        trade_id = _require_text(
            row.get("venue_trade_id"), "FILL_FIELD_MISSING", "fill venueTradeId missing"
        )
        if trade_id in seen_trade_ids:
            raise ExportError("FILL_FIELD_INVALID", "duplicate venueTradeId in fills")
        seen_trade_ids.add(trade_id)
        direction = str(row.get("direction") or "").strip().upper()
        effect = str(row.get("position_effect") or "").strip().upper()
        if not direction or not effect:
            raise ExportError("FILL_FIELD_MISSING", "fill direction/positionEffect missing")
        combo = ac7.EXPECTED_SIDE_POS_SIDE.get((direction, effect))
        if combo is None:
            raise ExportError("FILL_DIRECTION_INVALID", "fill direction/positionEffect unsupported")
        if direction != meta["direction"] or effect != meta["position_effect"]:
            raise ExportError("FILL_DIRECTION_INVALID", "fill direction/positionEffect differs from order")
        contracts = _as_decimal(
            row.get("contracts"), "FILL_FIELD_MISSING", "fill contracts missing"
        )
        base = _as_decimal(row.get("quantity"), "FILL_FIELD_MISSING", "fill quantity missing")
        price = _as_decimal(row.get("price"), "FILL_FIELD_MISSING", "fill price missing")
        fee = _as_decimal(row.get("fee"), "FILL_FIELD_MISSING", "fill fee missing")
        realized = _as_decimal(
            row.get("realized_pnl"), "FILL_FIELD_MISSING", "fill realizedPnl missing"
        )
        if contracts <= 0 or contracts != contracts.to_integral_value():
            raise ExportError("FILL_FIELD_INVALID", "fill contracts must be a positive integer")
        if base <= 0 or price <= 0 or fee < 0:
            raise ExportError("FILL_FIELD_INVALID", "fill base/price/fee out of range")
        if not _close(base, contracts * meta["contract_value"]):
            raise ExportError(
                "FILL_BASE_CONFLICT",
                "fill baseQuantity does not equal contracts * contractValue",
            )
        fee_ccy = str(row.get("fee_ccy") or "").strip().upper()
        if fee_ccy != "USDT":
            raise ExportError("FILL_FEE_CCY_INVALID", "fill feeCcy must be USDT")
        created_at = row.get("created_at")
        if created_at is None:
            raise ExportError("FILL_FIELD_MISSING", "fill tradeTime missing")
        side, pos_side = combo
        item = {
            "order_id": order_id,
            "order": order,
            "venue": "DEEPCOIN",
            "venue_trade_id": trade_id,
            "direction": direction,
            "position_effect": effect,
            "side": side,
            "pos_side": pos_side,
            "contracts": contracts,
            "base": base,
            "price": price,
            "fee": fee,
            "fee_ccy": fee_ccy,
            "realized_pnl": realized,
            "created_at": created_at,
        }
        normalized.append(item)
        by_order[order_id].append(item)
    return normalized, by_order


def _summarize_order(
    order: dict[str, Any],
    meta: dict[str, Any],
    fill_items: list[dict[str, Any]],
    *,
    intent: dict[str, Any] | None,
    leg: dict[str, Any] | None,
    task_currency: str,
) -> dict[str, Any]:
    sum_contracts = Decimal("0")
    sum_base = Decimal("0")
    sum_fee = Decimal("0")
    sum_realized = Decimal("0")
    weighted = Decimal("0")
    for item in fill_items:
        sum_contracts += item["contracts"]
        sum_base += item["base"]
        sum_fee += item["fee"]
        sum_realized += item["realized_pnl"]
        weighted += item["contracts"] * item["price"]
    avg_fill = (weighted / sum_contracts) if sum_contracts > 0 else None

    if sum_base > meta["quantity"] and not _close(sum_base, meta["quantity"]):
        raise ExportError("ORDER_QUANTITY_CONFLICT", "order fills base exceeds order quantity")

    if fill_items:
        ccys = {item["fee_ccy"] for item in fill_items}
        if len(ccys) != 1:
            raise ExportError("FILL_FEE_CCY_INVALID", "order fills have mixed feeCcy")
        fee_ccy = next(iter(ccys))
    else:
        candidates: list[str] = []
        if intent is not None:
            raw_ccy = str(intent.get("fee_ccy") or "").strip().upper()
            if raw_ccy:
                candidates.append(raw_ccy)
        if leg is not None:
            raw_ccy = str(leg.get("fee_ccy") or "").strip().upper()
            if raw_ccy:
                candidates.append(raw_ccy)
        if candidates:
            if len(set(candidates)) != 1:
                raise ExportError("FILL_FEE_CCY_INVALID", "order feeCcy sources conflict")
            fee_ccy = candidates[0]
        else:
            fee_ccy = str(task_currency).upper()
    if fee_ccy != "USDT":
        raise ExportError("FILL_FEE_CCY_INVALID", "order feeCcy must be USDT")

    if intent is not None:
        intent_filled = _as_decimal(
            intent.get("filled_contracts"),
            "ORDER_TOTALS_CONFLICT",
            "intent filled_contracts missing",
        )
        if not _close(intent_filled, sum_contracts):
            raise ExportError("ORDER_TOTALS_CONFLICT", "order filledContracts differs from intent")
        intent_fee = _as_decimal(
            intent.get("fee_total"), "ORDER_TOTALS_CONFLICT", "intent fee_total missing"
        )
        if not _close(intent_fee, sum_fee):
            raise ExportError("ORDER_TOTALS_CONFLICT", "order feeTotal differs from intent")
        intent_avg_raw = intent.get("avg_fill_px")
        if sum_contracts > 0:
            if intent_avg_raw is None:
                raise ExportError("ORDER_TOTALS_CONFLICT", "intent avg_fill_px missing")
            intent_avg = _as_decimal(
                intent_avg_raw, "ORDER_TOTALS_CONFLICT", "intent avg_fill_px invalid"
            )
            if not _close(intent_avg, avg_fill):
                raise ExportError("ORDER_TOTALS_CONFLICT", "order avgFillPx differs from intent")
        elif intent_avg_raw is not None:
            raise ExportError("ORDER_TOTALS_CONFLICT", "intent avg_fill_px set without fills")
        intent_ccy = str(intent.get("fee_ccy") or "").strip().upper()
        if (sum_contracts > 0 or sum_fee > 0) and intent_ccy != fee_ccy:
            raise ExportError("ORDER_TOTALS_CONFLICT", "order feeCcy differs from intent")

    if leg is not None:
        leg_filled = _as_decimal(
            leg.get("filled_contracts"),
            "PROTECTION_LEG_FILL_CONFLICT",
            "leg filled_contracts missing",
        )
        if not _close(leg_filled, sum_contracts):
            raise ExportError(
                "PROTECTION_LEG_FILL_CONFLICT", "leg filledContracts differs from fills"
            )
        leg_fee = _as_decimal(
            leg.get("fee_total"), "PROTECTION_LEG_FILL_CONFLICT", "leg fee_total missing"
        )
        if not _close(leg_fee, sum_fee):
            raise ExportError("PROTECTION_LEG_FILL_CONFLICT", "leg feeTotal differs from fills")
        leg_realized = _as_decimal(
            leg.get("realized_pnl"),
            "PROTECTION_LEG_FILL_CONFLICT",
            "leg realized_pnl missing",
        )
        if not _close(leg_realized, sum_realized):
            raise ExportError("PROTECTION_LEG_FILL_CONFLICT", "leg realizedPnl differs from fills")
        leg_avg_raw = leg.get("avg_fill_px")
        if sum_contracts > 0:
            if leg_avg_raw is None:
                raise ExportError("PROTECTION_LEG_FILL_CONFLICT", "leg avg_fill_px missing")
            leg_avg = _as_decimal(
                leg_avg_raw,
                "PROTECTION_LEG_FILL_CONFLICT",
                "leg avg_fill_px invalid",
            )
            if not _close(leg_avg, avg_fill):
                raise ExportError(
                    "PROTECTION_LEG_FILL_CONFLICT", "leg avgFillPx differs from fills"
                )
        elif leg_avg_raw is not None:
            raise ExportError("PROTECTION_LEG_FILL_CONFLICT", "leg avg_fill_px set without fills")
        leg_ccy = str(leg.get("fee_ccy") or "").strip().upper()
        if (sum_contracts > 0 or sum_fee > 0) and leg_ccy != fee_ccy:
            raise ExportError(
                "PROTECTION_LEG_FILL_CONFLICT", "leg feeCcy differs from fills"
            )

    return {
        "sum_contracts": sum_contracts,
        "sum_base": sum_base,
        "sum_fee": sum_fee,
        "sum_realized": sum_realized,
        "avg_fill": avg_fill,
        "fee_ccy": fee_ccy,
    }


def _derive_close_path(
    *,
    event_types: set[str],
    leg_fill_items: list[dict[str, Any]],
    protection_contracts: Decimal,
    position_qty: Decimal,
    non_protection_close_base: Decimal,
    fallback_order_id: int | None,
) -> str:
    leg_base = sum((item["base"] for item in leg_fill_items), Decimal("0"))
    leg_contracts = sum((item["contracts"] for item in leg_fill_items), Decimal("0"))
    fallback_evidence = fallback_order_id is not None or "fallback_filled" in event_types
    leg_event_evidence = bool(leg_fill_items) or bool(
        event_types & {"leg_triggered", "fill_booked"}
    )

    if fallback_evidence:
        if leg_base > 0:
            raise ExportError(
                "PROTECTION_CLOSE_EVIDENCE_CONFLICT",
                "fallback close evidence conflicts with protection leg fill evidence",
            )
        if non_protection_close_base > 0:
            raise ExportError(
                "PROTECTION_CLOSE_EVIDENCE_CONFLICT",
                "fallback close evidence conflicts with other non-protection close fills",
            )
        return "FALLBACK_CLOSE"

    if leg_event_evidence:
        if non_protection_close_base > 0:
            raise ExportError(
                "PROTECTION_CLOSE_EVIDENCE_CONFLICT",
                "protection leg close evidence conflicts with non-protection close fills",
            )
        if not (
            _close(leg_base, position_qty)
            and _close(leg_contracts, protection_contracts)
        ):
            raise ExportError(
                "PROTECTION_CLOSE_EVIDENCE_CONFLICT",
                "protection leg fill total does not match protected quantity",
            )
        return "PROTECTION_LEG"

    if non_protection_close_base > 0:
        if not _close(non_protection_close_base, position_qty):
            raise ExportError(
                "PROTECTION_CLOSE_EVIDENCE_CONFLICT",
                "non-protection close fills do not match protected quantity",
            )
        return "MANUAL_CLOSE"

    return "NONE"


def build_evidence(
    task_uuid: str,
    environment: str,
    snapshot: dict[str, Any],
    rows: dict[str, Any],
) -> dict[str, Any]:
    task = rows.get("task")
    if task is None:
        raise ExportError("TASK_NOT_FOUND", "task public_id not found")
    if str(task.get("execution_channel") or "").upper() != "REAL":
        raise ExportError("TASK_NOT_REAL", "task execution_channel is not REAL")
    if task.get("execution_connection_id") is None or task.get("connection_public_id") is None:
        raise ExportError("TASK_CONNECTION_INVALID", "task has no execution connection")
    if str(task.get("connection_venue") or "").upper() != "DEEPCOIN":
        raise ExportError("TASK_CONNECTION_INVALID", "execution connection venue is not DEEPCOIN")
    if str(task.get("connection_status") or "").upper() != "ACTIVE":
        raise ExportError("TASK_CONNECTION_INVALID", "execution connection status is not ACTIVE")
    if task.get("connection_account_id") is None or int(task["connection_account_id"]) != int(
        task["account_id"]
    ):
        raise ExportError("TASK_CONNECTION_INVALID", "connection is not bound to task account")
    if str(task.get("account_mode") or "").upper() != "LIVE":
        raise ExportError("TASK_ACCOUNT_INVALID", "account mode is not LIVE")
    if str(task.get("account_asset_class") or "").upper() != "CRYPTO":
        raise ExportError("TASK_ACCOUNT_INVALID", "account assetClass is not CRYPTO")
    if str(task.get("account_currency") or "").upper() != "USDT":
        raise ExportError("TASK_ACCOUNT_INVALID", "account currency is not USDT")
    account_public_id = str(task["account_public_id"])
    if snapshot["accountPublicId"] != account_public_id:
        raise ExportError("SNAPSHOT_MISMATCH", "snapshot accountPublicId differs from task account")

    orders_rows: list[dict[str, Any]] = rows.get("orders") or []
    if not orders_rows:
        raise ExportError("NO_ORDERS", "task has no orders")
    fills_rows: list[dict[str, Any]] = rows.get("fills") or []
    if not fills_rows:
        raise ExportError("NO_FILLS", "task has no fills")
    protections_rows: list[dict[str, Any]] = rows.get("protections") or []
    if not protections_rows:
        raise ExportError("NO_PROTECTIONS", "task has no position_protections")

    if rows.get("open_positions"):
        raise ExportError("OPEN_POSITION_PRESENT", "task still has an open position row")
    if task.get("enabled") is not False:
        raise ExportError("TASK_STILL_ENABLED", "task is still enabled")

    # 停用时间：DB 最近 DISABLED 日志为权威值；快照若提供须与 DB 日志一致（≤1 秒截断差），
    # 否则 fail-closed（防止用更晚的快照掩盖停用后新单）；无 DB 日志时才回退快照并注明限制。
    latest_disabled = rows.get("latest_disabled")
    db_disabled_at: datetime | None = None
    if latest_disabled is not None:
        raw_disabled = latest_disabled.get("created_at")
        if raw_disabled is not None:
            if not isinstance(raw_disabled, datetime) or raw_disabled.tzinfo is None:
                raise ExportError("DISABLED_AT_MISSING", "DISABLED log timestamp invalid")
            db_disabled_at = raw_disabled
    snapshot_disabled_at = snapshot.get("disabledAt")
    disabled_at_source = "db_log"
    if db_disabled_at is not None:
        if snapshot_disabled_at is not None:
            delta = abs((snapshot_disabled_at - db_disabled_at).total_seconds())
            if delta > 1:
                raise ExportError(
                    "DISABLED_AT_CONFLICT",
                    "snapshot disabledAt differs from DB DISABLED log by more than 1 second",
                )
        disabled_at = db_disabled_at
    elif snapshot_disabled_at is not None:
        disabled_at = snapshot_disabled_at
        disabled_at_source = "snapshot_fallback"
    else:
        raise ExportError("DISABLED_AT_MISSING", "no snapshot disabledAt and no DISABLED log")

    orders_by_id = {int(row["id"]): row for row in orders_rows}
    if len(orders_by_id) != len(orders_rows):
        raise ExportError("ORDER_FIELD_CONFLICT", "duplicate order ids in query result")

    intents_by_order: dict[int, dict[str, Any]] = {}
    for intent in rows.get("intents") or []:
        oid = int(intent["order_id"])
        if oid not in orders_by_id:
            raise ExportError(
                "ORDER_FIELD_CONFLICT", "order_submit_intent references non-task order"
            )
        if intent.get("trade_task_id") is not None and int(intent["trade_task_id"]) != int(
            task["id"]
        ):
            raise ExportError("ORDER_FIELD_CONFLICT", "intent trade_task_id differs from task")
        if oid in intents_by_order:
            raise ExportError("ORDER_FIELD_CONFLICT", "duplicate order_submit_intent rows")
        intents_by_order[oid] = intent

    protections_by_id = {int(row["id"]): row for row in protections_rows}
    if len(protections_by_id) != len(protections_rows):
        raise ExportError("PROTECTION_FIELD_CONFLICT", "duplicate protection ids")

    for protection in protections_rows:
        if str(protection.get("venue") or "").upper() != "DEEPCOIN":
            raise ExportError("PROTECTION_FIELD_INVALID", "protection venue is not DEEPCOIN")
        if int(protection["account_id"]) != int(task["account_id"]):
            raise ExportError("PROTECTION_FIELD_CONFLICT", "protection account differs from task")
        if str(protection.get("instrument_id") or "") != str(task["instrument_id"]):
            raise ExportError("PROTECTION_FIELD_CONFLICT", "protection instrument differs from task")
        if int(protection["connection_id"]) != int(task["execution_connection_id"]):
            raise ExportError(
                "PROTECTION_FIELD_CONFLICT", "protection connection differs from task"
            )

    legs_by_protection: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for leg in rows.get("legs") or []:
        pid = int(leg["protection_id"])
        if pid not in protections_by_id:
            raise ExportError("PROTECTION_FIELD_CONFLICT", "protection leg has unknown protection")
        legs_by_protection[pid].append(leg)
    if any(not legs_by_protection.get(pid) for pid in protections_by_id):
        raise ExportError("PROTECTION_FIELD_MISSING", "a protection has no protection_legs rows")

    leg_by_order_id: dict[int, dict[str, Any]] = {}
    for leg in rows.get("legs") or []:
        if leg.get("order_id") is not None:
            oid = int(leg["order_id"])
            if oid in leg_by_order_id:
                raise ExportError("PROTECTION_FIELD_CONFLICT", "multiple legs share one order")
            if oid not in orders_by_id:
                raise ExportError("PROTECTION_FIELD_MISSING", "leg order not found in task orders")
            leg_by_order_id[oid] = leg

    events_by_protection: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for event in rows.get("events") or []:
        pid = int(event["protection_id"])
        if pid not in protections_by_id:
            raise ExportError("PROTECTION_FIELD_CONFLICT", "event has unknown protection")
        event_type = _require_text(
            event.get("event_type"), "PROTECTION_EVENT_INVALID", "eventType missing"
        )
        actor = _require_text(event.get("actor"), "PROTECTION_EVENT_INVALID", "actor missing")
        events_by_protection[pid].append({"eventType": event_type, "actor": actor})
    if any(not events_by_protection.get(pid) for pid in protections_by_id):
        raise ExportError("PROTECTION_FIELD_MISSING", "a protection has no protection_events rows")

    open_order_dirs = {
        str(o.get("direction") or "").upper()
        for o in orders_rows
        if str(o.get("position_effect") or "").upper() == "OPEN"
    }
    if not open_order_dirs:
        raise ExportError("TASK_DIRECTION_INVALID", "task has no OPEN order")
    if len(open_order_dirs) != 1 or next(iter(open_order_dirs)) not in ("LONG", "SHORT"):
        raise ExportError("TASK_DIRECTION_INVALID", "OPEN order direction is inconsistent")
    task_direction = next(iter(open_order_dirs))
    for protection in protections_rows:
        if str(protection.get("direction") or "").upper() != task_direction:
            raise ExportError("TASK_DIRECTION_INVALID", "protection direction differs from task")

    inst_ids: set[str] = set()
    for intent in intents_by_order.values():
        val = str(intent.get("inst_id") or "").strip()
        if not val:
            raise ExportError("TASK_INST_ID_INVALID", "intent inst_id missing")
        inst_ids.add(val)
    for protection in protections_rows:
        val = str(protection.get("inst_id") or "").strip()
        if not val:
            raise ExportError("TASK_INST_ID_INVALID", "protection inst_id missing")
        inst_ids.add(val)
    if len(inst_ids) != 1:
        raise ExportError("TASK_INST_ID_INVALID", "task inst_id is missing or inconsistent")
    inst_id = next(iter(inst_ids))
    expected_inst = INSTRUMENT_INST_ID_MAP.get(str(task["instrument_id"]))
    if expected_inst is not None and inst_id != expected_inst:
        raise ExportError("TASK_INST_ID_INVALID", "inst_id does not match instrument mapping")

    order_meta: dict[int, dict[str, Any]] = {}
    for order in orders_rows:
        oid = int(order["id"])
        leg = leg_by_order_id.get(oid)
        protection = protections_by_id.get(int(leg["protection_id"])) if leg else None
        order_meta[oid] = _build_order_meta(
            order,
            task=task,
            intent=intents_by_order.get(oid),
            leg=leg,
            protection=protection,
        )

    normalized_fills, fills_by_order = _normalize_fills(fills_rows, orders_by_id, order_meta)

    order_summaries: dict[int, dict[str, Any]] = {}
    output_orders: list[dict[str, Any]] = []
    for order in orders_rows:
        oid = int(order["id"])
        meta = order_meta[oid]
        intent = intents_by_order.get(oid)
        leg = leg_by_order_id.get(oid)
        summary = _summarize_order(
            order,
            meta,
            fills_by_order.get(oid, []),
            intent=intent,
            leg=leg,
            task_currency=str(task["account_currency"]),
        )
        order_summaries[oid] = summary
        avg_text = (
            _dec_str(summary["avg_fill"]) if summary["avg_fill"] is not None else None
        )
        output_orders.append(
            {
                "orderPublicId": str(order["public_id"]),
                "clientOrderId": meta["client_order_id"],
                "venueOrderId": str(order["venue_order_id"]),
                "orderSource": str(order["order_source"]).upper(),
                "orderType": str(order["order_type"]).upper(),
                "positionEffect": meta["position_effect"],
                "direction": meta["direction"],
                "side": str(order["side"]).upper(),
                "status": str(order["status"]).upper(),
                "contracts": _dec_str(meta["contracts"]),
                "contractValue": _dec_str(meta["contract_value"]),
                "quantity": _dec_str(meta["quantity"]),
                "filledContracts": _dec_str(summary["sum_contracts"]),
                "price": _dec_str(meta["price"]),
                "avgFillPx": avg_text,
                "feeTotal": _dec_str(summary["sum_fee"]),
                "feeCcy": summary["fee_ccy"],
                "createdAt": _format_utc(order.get("created_at")),
            }
        )

    output_fills: list[dict[str, Any]] = []
    for item in normalized_fills:
        order = item["order"]
        fill_meta = order_meta[int(order["id"])]
        output_fills.append(
            {
                "venue": item["venue"],
                "venueTradeId": item["venue_trade_id"],
                "orderPublicId": str(order["public_id"]),
                "clientOrderId": fill_meta["client_order_id"],
                "venueOrderId": str(order["venue_order_id"]),
                "direction": item["direction"],
                "positionEffect": item["position_effect"],
                "side": item["side"],
                "posSide": item["pos_side"],
                "contracts": _dec_str(item["contracts"]),
                "baseQuantity": _dec_str(item["base"]),
                "price": _dec_str(item["price"]),
                "fee": _dec_str(item["fee"]),
                "feeCcy": item["fee_ccy"],
                "realizedPnl": _dec_str(item["realized_pnl"]),
                "tradeTime": _format_utc(item["created_at"]),
            }
        )

    # 保护与平仓路径
    task_manual_close_base = Decimal("0")
    for oid, order in orders_by_id.items():
        if str(order.get("position_effect") or "").upper() != "CLOSE":
            continue
        if str(order.get("order_source") or "").upper() == "PROTECTION":
            continue
        task_manual_close_base += sum(
            (f["base"] for f in fills_by_order.get(oid, [])), Decimal("0")
        )

    output_protections: list[dict[str, Any]] = []
    for protection in protections_rows:
        pid = int(protection["id"])
        public_id = protection.get("public_id")
        if public_id is None:
            raise ExportError("PROTECTION_FIELD_MISSING", "protection publicId missing")
        for key in ("status", "fallback_mode", "direction", "entry_price", "planned_quantity"):
            if protection.get(key) is None or (
                isinstance(protection.get(key), str) and not protection[key].strip()
            ):
                raise ExportError("PROTECTION_FIELD_MISSING", f"protection field missing: {key}")
        contracts = _as_decimal(
            protection.get("contracts"),
            "PROTECTION_FIELD_MISSING",
            "protection contracts missing",
        )
        contract_value = _as_decimal(
            protection.get("contract_value"),
            "PROTECTION_FIELD_MISSING",
            "protection contract_value missing",
        )
        # planned_quantity 仅为登记时计划量参考（Java 登记写入入场订单 quantity），不作为
        # 证据 positionQuantity，也不要求等于 contracts * contractValue。
        planned_quantity = _as_decimal(
            protection.get("planned_quantity"),
            "PROTECTION_FIELD_MISSING",
            "protection planned_quantity missing",
        )
        if contracts <= 0 or contracts != contracts.to_integral_value():
            raise ExportError("PROTECTION_FIELD_INVALID", "protection contracts invalid")
        if contract_value <= 0:
            raise ExportError("PROTECTION_FIELD_INVALID", "protection contractValue invalid")
        if planned_quantity <= 0:
            raise ExportError("PROTECTION_FIELD_INVALID", "protection planned_quantity invalid")
        # 证据 positionQuantity 取实际持仓换算：执行器 _persist_contract_progress 按实际持仓
        # 更新 position_protections.contracts/contract_value，不更新 planned_quantity。
        position_qty = contracts * contract_value
        if position_qty <= 0:
            raise ExportError("PROTECTION_FIELD_INVALID", "protection positionQuantity invalid")
        if position_qty > planned_quantity and not _close(position_qty, planned_quantity):
            raise ExportError(
                "PROTECTION_QUANTITY_CONFLICT",
                "actual protection quantity exceeds planned_quantity",
            )

        entry_order_id = protection.get("entry_order_id")
        entry_order = orders_by_id.get(int(entry_order_id)) if entry_order_id is not None else None
        if entry_order is None:
            raise ExportError("PROTECTION_FIELD_MISSING", "protection entry order not found")
        if str(entry_order.get("position_effect") or "").upper() != "OPEN":
            raise ExportError("PROTECTION_FIELD_CONFLICT", "protection entry order is not OPEN")
        if str(entry_order.get("direction") or "").upper() != str(
            protection.get("direction") or ""
        ).upper():
            raise ExportError(
                "PROTECTION_FIELD_CONFLICT", "protection direction differs from entry order"
            )
        entry_base = sum(
            (f["base"] for f in fills_by_order.get(int(entry_order["id"]), [])),
            Decimal("0"),
        )
        if not _close(entry_base, position_qty):
            raise ExportError(
                "PROTECTION_QUANTITY_CONFLICT",
                "protection positionQuantity != entry fills base",
            )

        fallback_order_id = protection.get("fallback_order_id")
        fallback_order_public_id = None
        if fallback_order_id is not None:
            fallback_order = orders_by_id.get(int(fallback_order_id))
            if fallback_order is None:
                raise ExportError(
                    "PROTECTION_FIELD_MISSING", "protection fallback_order_id not found in task orders"
                )
            fallback_order_public_id = str(fallback_order["public_id"])

        protection_legs_rows = legs_by_protection.get(pid, [])
        output_legs: list[dict[str, Any]] = []
        leg_fill_items: list[dict[str, Any]] = []
        for leg in protection_legs_rows:
            leg_type = _require_text(
                leg.get("leg_type"), "PROTECTION_FIELD_MISSING", "legType missing"
            )
            if leg_type not in ("STOP_LOSS", "TAKE_PROFIT"):
                raise ExportError("PROTECTION_FIELD_INVALID", "legType invalid")
            attempt_no = leg.get("attempt_no")
            if not isinstance(attempt_no, int) or isinstance(attempt_no, bool) or attempt_no < 1:
                raise ExportError("PROTECTION_FIELD_INVALID", "leg attemptNo invalid")
            client_order_id = _require_text(
                leg.get("client_order_id"),
                "PROTECTION_FIELD_MISSING",
                "leg clientOrderId missing",
            )
            leg_order_id = leg.get("order_id")
            if leg_order_id is None:
                raise ExportError("PROTECTION_FIELD_MISSING", "leg order_id missing")
            leg_order = orders_by_id.get(int(leg_order_id))
            if leg_order is None:
                raise ExportError("PROTECTION_FIELD_MISSING", "leg order not found")
            if str(leg_order.get("order_source") or "").upper() != "PROTECTION":
                raise ExportError("PROTECTION_FIELD_CONFLICT", "leg order source is not PROTECTION")
            if str(leg_order.get("position_effect") or "").upper() != "CLOSE":
                raise ExportError("PROTECTION_FIELD_CONFLICT", "leg order effect is not CLOSE")
            if str(leg_order.get("order_type") or "").upper() != "MARKET":
                raise ExportError("PROTECTION_FIELD_CONFLICT", "leg order type is not MARKET")
            if str(leg_order.get("direction") or "").upper() != str(
                protection.get("direction") or ""
            ).upper():
                raise ExportError(
                    "PROTECTION_FIELD_CONFLICT", "leg order direction differs from protection"
                )
            leg_venue_id = str(leg.get("venue_order_id") or "").strip()
            order_venue_id = str(leg_order.get("venue_order_id") or "").strip()
            if leg_venue_id and order_venue_id and leg_venue_id != order_venue_id:
                raise ExportError("PROTECTION_FIELD_CONFLICT", "leg venueOrderId differs from order")
            venue_order_id = leg_venue_id or order_venue_id
            if not venue_order_id:
                raise ExportError("PROTECTION_FIELD_MISSING", "leg venueOrderId missing")

            trigger_price = _as_decimal(
                leg.get("trigger_price"),
                "PROTECTION_FIELD_MISSING",
                "leg triggerPrice missing",
            )
            leg_contracts = _as_decimal(
                leg.get("contracts"), "PROTECTION_FIELD_MISSING", "leg contracts missing"
            )
            base_quantity = _as_decimal(
                leg.get("base_quantity"),
                "PROTECTION_FIELD_MISSING",
                "leg baseQuantity missing",
            )
            filled_contracts = _as_decimal(
                leg.get("filled_contracts"),
                "PROTECTION_FIELD_MISSING",
                "leg filledContracts missing",
            )
            fee_total = _as_decimal(
                leg.get("fee_total"), "PROTECTION_FIELD_MISSING", "leg feeTotal missing"
            )
            realized_pnl = _as_decimal(
                leg.get("realized_pnl"), "PROTECTION_FIELD_MISSING", "leg realizedPnl missing"
            )
            if leg_contracts <= 0 or leg_contracts != leg_contracts.to_integral_value():
                raise ExportError("PROTECTION_FIELD_INVALID", "leg contracts invalid")
            if not _close(base_quantity, leg_contracts * contract_value):
                raise ExportError(
                    "PROTECTION_LEG_FILL_CONFLICT", "leg baseQuantity != contracts * contractValue"
                )
            if filled_contracts < 0 or filled_contracts > leg_contracts:
                raise ExportError("PROTECTION_LEG_FILL_CONFLICT", "leg filledContracts out of range")
            if fee_total < 0:
                raise ExportError("PROTECTION_LEG_FILL_CONFLICT", "leg feeTotal negative")

            leg_avg_raw = leg.get("avg_fill_px")
            leg_avg = (
                _as_decimal(
                    leg_avg_raw, "PROTECTION_FIELD_INVALID", "leg avgFillPx invalid"
                )
                if leg_avg_raw is not None
                else None
            )
            leg_fee_ccy_raw = str(leg.get("fee_ccy") or "").strip().upper()
            if leg_fee_ccy_raw and leg_fee_ccy_raw != "USDT":
                raise ExportError("FILL_FEE_CCY_INVALID", "leg feeCcy must be USDT")
            leg_error_code = (
                str(leg.get("error_code")).strip() if leg.get("error_code") is not None else None
            )
            if leg_error_code == "":
                leg_error_code = None
            leg_last_error = _safe_error_text(
                leg.get("last_error"),
                "PROTECTION_LEG_ERROR_UNSAFE",
                "leg lastError contains URL/credential-like/long raw content",
            )

            leg_order_id_int = int(leg_order["id"])
            summary = order_summaries[leg_order_id_int]
            if leg.get("status") is None or not str(leg.get("status")).strip():
                raise ExportError("PROTECTION_FIELD_MISSING", "leg status missing")
            leg_fill_items.extend(fills_by_order.get(leg_order_id_int, []))
            output_legs.append(
                {
                    "legType": leg_type,
                    "attemptNo": attempt_no,
                    "clientOrderId": client_order_id,
                    "venueOrderId": venue_order_id,
                    "orderPublicId": str(leg_order["public_id"]),
                    "status": str(leg["status"]).strip().upper(),
                    "triggerPrice": _dec_str(trigger_price),
                    "contracts": _dec_str(leg_contracts),
                    "baseQuantity": _dec_str(base_quantity),
                    "filledContracts": _dec_str(filled_contracts),
                    "avgFillPx": _dec_str(leg_avg) if leg_avg is not None else None,
                    "feeTotal": _dec_str(fee_total),
                    "feeCcy": leg_fee_ccy_raw or None,
                    "realizedPnl": _dec_str(realized_pnl),
                    "errorCode": leg_error_code,
                    "lastError": leg_last_error,
                    "submittedAt": _format_utc(leg.get("submitted_at")),
                    "openedAt": _format_utc(leg.get("opened_at")),
                    "triggeredAt": _format_utc(leg.get("triggered_at")),
                    "filledAt": _format_utc(leg.get("filled_at")),
                    "cancelledAt": _format_utc(leg.get("cancelled_at")),
                }
            )
            # _summarize_order 已逐订单核对腿累计字段，这里再确认与腿自身字段一致。
            if not _close(summary["sum_contracts"], filled_contracts):
                raise ExportError(
                    "PROTECTION_LEG_FILL_CONFLICT", "leg filledContracts differs from order fills"
                )

        event_outputs = events_by_protection.get(pid, [])
        event_types = {event["eventType"] for event in event_outputs}
        non_protection_close_base = task_manual_close_base
        if fallback_order_id is not None:
            non_protection_close_base -= sum(
                (f["base"] for f in fills_by_order.get(int(fallback_order_id), [])),
                Decimal("0"),
            )
        close_path = _derive_close_path(
            event_types=event_types,
            leg_fill_items=leg_fill_items,
            protection_contracts=contracts,
            position_qty=position_qty,
            non_protection_close_base=non_protection_close_base,
            fallback_order_id=int(fallback_order_id) if fallback_order_id is not None else None,
        )

        stop_raw = protection.get("stop_price")
        tp_raw = protection.get("take_profit_price")
        stop = _as_decimal(stop_raw, "PROTECTION_FIELD_INVALID", "stopPrice invalid") if stop_raw is not None else None
        take_profit = (
            _as_decimal(tp_raw, "PROTECTION_FIELD_INVALID", "takeProfitPrice invalid")
            if tp_raw is not None
            else None
        )
        output_protections.append(
            {
                "publicId": str(public_id),
                "status": str(protection["status"]).strip().upper(),
                "fallbackMode": str(protection["fallback_mode"]).strip().upper(),
                "direction": str(protection["direction"]).strip().upper(),
                "entryOrderPublicId": str(entry_order["public_id"]),
                "entryPrice": _dec_str(_as_decimal(protection["entry_price"], "PROTECTION_FIELD_INVALID")),
                "stopPrice": _dec_str(stop) if stop is not None else None,
                "takeProfitPrice": _dec_str(take_profit) if take_profit is not None else None,
                "positionQuantity": _dec_str(position_qty),
                "contracts": _dec_str(contracts),
                "contractValue": _dec_str(contract_value),
                "closePath": close_path,
                "fallbackOrderPublicId": fallback_order_public_id,
                "createdAt": _format_utc(protection.get("created_at")),
                "closedAt": _format_utc(protection.get("closed_at")),
                "legs": output_legs,
                "events": event_outputs,
            }
        )

    # 账务与快照核对
    open_base = Decimal("0")
    close_base = Decimal("0")
    fees_total = Decimal("0")
    realized_total = Decimal("0")
    for item in normalized_fills:
        if item["position_effect"] == "OPEN":
            open_base += item["base"]
        else:
            close_base += item["base"]
        fees_total += item["fee"]
        realized_total += item["realized_pnl"]

    if not _close(snapshot["positionQuantityBefore"], open_base):
        raise ExportError(
            "SNAPSHOT_POSITION_MISMATCH", "snapshot positionQuantityBefore != OPEN fills base"
        )
    if not _close(snapshot["positionQuantityAfter"], Decimal("0")):
        raise ExportError("SNAPSHOT_POSITION_MISMATCH", "snapshot positionQuantityAfter != 0")
    if not _close(open_base - close_base, snapshot["positionQuantityAfter"]):
        raise ExportError(
            "SNAPSHOT_POSITION_MISMATCH", "openBase - closeBase != snapshot positionQuantityAfter"
        )

    cash_after = _as_decimal(
        task.get("account_cash"), "TASK_ACCOUNT_INVALID", "account cash missing"
    )
    expected_cash = snapshot["cashBefore"] + realized_total - fees_total
    if not _close(cash_after, expected_cash):
        raise ExportError(
            "SNAPSHOT_CASH_MISMATCH", "snapshot cashBefore does not reconcile with account cash/fills"
        )
    venue_delta = snapshot["venueBalanceAfter"] - snapshot["venueBalanceBefore"]
    cash_delta = cash_after - snapshot["cashBefore"]
    if not _close(venue_delta, cash_delta):
        raise ExportError(
            "SNAPSHOT_VENUE_MISMATCH", "venue balance delta != local cash delta"
        )

    new_order_ids: set[int] = set()
    for order in orders_rows:
        created_at = order.get("created_at")
        if isinstance(created_at, datetime) and created_at > disabled_at:
            new_order_ids.add(int(order["id"]))
    for intent in intents_by_order.values():
        kicked = False
        created_at = intent.get("created_at")
        last_submitted = intent.get("last_submitted_at")
        submit_started = intent.get("submit_started_at")
        if isinstance(created_at, datetime) and created_at > disabled_at:
            kicked = True
        if isinstance(last_submitted, datetime) and last_submitted > disabled_at:
            kicked = True
        if isinstance(submit_started, datetime) and submit_started > disabled_at:
            kicked = True
        if kicked:
            new_order_ids.add(int(intent["order_id"]))

    note = snapshot.get("note")
    if note is None:
        note = DEFAULT_NOTE

    evidence = {
        "schemaVersion": SCHEMA_VERSION,
        "kind": EVIDENCE_KIND,
        "generatedAt": _format_utc(datetime.now(timezone.utc)),
        "environment": environment,
        "note": note,
        "account": {
            "accountPublicId": account_public_id,
            "mode": str(task["account_mode"]).upper(),
            "assetClass": str(task["account_asset_class"]).upper(),
            "currency": str(task["account_currency"]).upper(),
            "venueBalanceBefore": _dec_str(snapshot["venueBalanceBefore"]),
            "venueBalanceAfter": _dec_str(snapshot["venueBalanceAfter"]),
            "positionQuantityBefore": _dec_str(snapshot["positionQuantityBefore"]),
            "positionQuantityAfter": _dec_str(snapshot["positionQuantityAfter"]),
        },
        "task": {
            "publicId": str(task["public_id"]),
            "instrumentId": str(task["instrument_id"]),
            "instId": inst_id,
            "direction": task_direction,
            "executionChannel": "REAL",
            "executionConnectionPublicId": str(task["connection_public_id"]),
        },
        "orders": output_orders,
        "fills": output_fills,
        "protections": output_protections,
        "accounting": {
            "cashBefore": _dec_str(snapshot["cashBefore"]),
            "cashAfter": _dec_str(cash_after),
            "feesTotal": _dec_str(fees_total),
            "realizedPnlTotal": _dec_str(realized_total),
            "marginNetChange": "0",
        },
        "disableCheck": {
            "disabledAt": _format_utc(disabled_at),
            "newSubmissionsAfterDisable": len(new_order_ids),
            "note": DISABLE_NOTE
            + (DISABLE_FALLBACK_LIMITATION if disabled_at_source == "snapshot_fallback" else ""),
        },
    }

    if set(evidence.keys()) != ALLOWED_EVIDENCE_KEYS:
        raise ExportError("EVIDENCE_FORBIDDEN", "evidence top-level keys outside allowlist")
    forbidden = ac7._scan_forbidden(evidence)
    if forbidden or _contains_secret_like_value(evidence):
        raise ExportError(
            "EVIDENCE_FORBIDDEN",
            "built evidence contains forbidden credential-like fields or values",
        )
    return evidence


def export_evidence(
    task_public_id: str,
    environment: str,
    snapshot: dict[str, Any],
    dsn_env_name: str,
) -> dict[str, Any]:
    try:
        task_uuid = str(uuid.UUID(str(task_public_id)))
    except (ValueError, AttributeError) as exc:
        raise ExportError("ARG_INVALID_TASK_ID", "task public id is not a UUID") from exc
    dsn = _read_dsn(dsn_env_name)
    try:
        conn = psycopg.connect(dsn, row_factory=dict_row)
    except Exception as exc:  # noqa: BLE001 - fail-closed; never echo DSN/exception text
        raise ExportError("DB_CONNECTION_FAILED", type(exc).__name__) from exc
    try:
        conn.read_only = True
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SET LOCAL TIME ZONE 'UTC'")
                cur.execute("SHOW transaction_read_only")
                ro_row = cur.fetchone()
                ro_value = None
                if isinstance(ro_row, dict):
                    ro_value = next(iter(ro_row.values()), None)
                elif ro_row is not None:
                    ro_value = ro_row[0]
                if str(ro_value).lower() != "on":
                    raise ExportError(
                        "DB_READ_ONLY_REQUIRED", "transaction is not read-only"
                    )
                rows = _fetch_rows(cur, task_uuid)
        return build_evidence(task_uuid, environment, snapshot, rows)
    except ExportError:
        raise
    except Exception as exc:  # noqa: BLE001 - fail-closed; never echo SQL/params/DSN
        raise ExportError("DB_QUERY_FAILED", type(exc).__name__) from exc
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------------------
# 原子写出与 CLI
# ---------------------------------------------------------------------------


def atomic_write_json(path: Path, evidence: dict[str, Any]) -> None:
    try:
        text = json.dumps(evidence, ensure_ascii=False, indent=2) + "\n"
    except (TypeError, ValueError) as exc:
        raise ExportError("EVIDENCE_SERIALIZE_FAILED", type(exc).__name__) from exc
    parent = path.parent
    if not parent.exists() or not parent.is_dir():
        raise ExportError("EVIDENCE_WRITE_FAILED", "output parent directory does not exist")
    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=".ac7-evidence-", suffix=".tmp", dir=str(parent)
        )
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    except Exception as exc:  # noqa: BLE001 - fail-closed; temp removed below
        raise ExportError("EVIDENCE_WRITE_FAILED", type(exc).__name__) from exc
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "AC-7 offline redacted evidence exporter: read-only local PostgreSQL + "
            "operator-provided redacted snapshot -> ac7-evidence.json. No network."
        )
    )
    parser.add_argument("--task-public-id", required=True, help="trade_tasks.public_id (UUID)")
    parser.add_argument(
        "--environment",
        required=True,
        help="environment alias (e.g. TESTNET_ALIAS / DEMO_ALIAS); no secrets",
    )
    parser.add_argument("--snapshot", required=True, help="redacted external facts snapshot JSON")
    parser.add_argument("--out", required=True, help="output evidence JSON path (atomic replace)")
    parser.add_argument(
        "--dsn-env",
        default="PG_DSN",
        help="name of environment variable holding PostgreSQL DSN (default: PG_DSN)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        environment = validate_environment_alias(args.environment)
        try:
            task_uuid = str(uuid.UUID(str(args.task_public_id)))
        except (ValueError, AttributeError) as exc:
            raise ExportError("ARG_INVALID_TASK_ID", "task public id is not a UUID") from exc
        snapshot = load_snapshot(Path(args.snapshot), environment)
        evidence = export_evidence(task_uuid, environment, snapshot, args.dsn_env)
        atomic_write_json(Path(args.out), evidence)
    except ExportError as exc:
        message = f"[FAIL] {exc.code}"
        if exc.detail:
            message += f": {exc.detail}"
        print(message, file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - fail-closed; never echo raw values
        print(f"[FAIL] EXPORT_FAILED: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(
        "[OK] exported redacted AC-7 evidence "
        f"(schemaVersion={evidence['schemaVersion']}, kind={evidence['kind']})"
    )
    print(
        "[OK] "
        f"orders={len(evidence['orders'])} fills={len(evidence['fills'])} "
        f"protections={len(evidence['protections'])} "
        f"newSubmissionsAfterDisable={evidence['disableCheck']['newSubmissionsAfterDisable']}"
    )
    print(
        "[INFO] offline export only; verify with: "
        "scripts/e2e/ac7_acceptance_check.py --verify <out>"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
