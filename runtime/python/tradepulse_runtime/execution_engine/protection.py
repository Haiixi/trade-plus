"""持仓保护执行器（R28-3 / R28-4 + 第 29/30 轮返修）：两腿互斥、成交入账、裸仓检测与自动兜底。

职责：
- 对 ``position_protections`` 中需要保护的 REAL 交易任务持仓（**仅本交易**
  ``trade_task_id`` + ``instrument_id`` 的真实持仓，D3 不放宽）挂止损/止盈
  触发单（先 STOP_LOSS 再 TAKE_PROFIT），追踪腿状态并做两腿互斥；
- 任一腿出现成交（含部分成交）后撤兄弟腿、撤该触发腿剩余未成交委托，再把
  全部成交按 ``tradeId`` 去重并经 ``db.apply_protection_fill`` 入既有永续账本；
  入账前按「可入账量 = min(成交数量, 当前任务持仓)」校验，超卖显式记录
  ``oversell_detected`` 并转 ``MANUAL_REVIEW``，持仓绝不写负；
- ``CLOSED`` 前必须全部保护腿处于终态（FILLED/CANCELLED/REJECTED）；
  ``UNKNOWN``/``CANCEL_UNKNOWN``/陈旧 ``SUBMITTING`` 只在挂单/历史按
  ``clOrdId`` 回显匹配、已知 ``venue_order_id`` 的明确撤销/成交证据、创建时
  明确 Rejected，或完整分页且覆盖提交时刻的否定证据下收敛，否则保持未决并在
  超期后转 ``MANUAL_REVIEW``；撤单被拒后的复核同样只在明确否定证据下判
  ``CANCELLED``，空列表/无回显/窗口未尽/查询失败保持 ``CANCEL_UNKNOWN``；
- 历史 ``CLOSED``/``VOIDED`` 保护（含零持仓，统一先走终态处理再进入零持仓
  分支）若仍有非终态腿、正持仓或成交/超卖：先 ``_monitor_legs`` 做成交查询/
  残余撤单/``_book_collected_fills`` 入账或超卖升级，再按结果显式重开
  ``MANUAL_REVIEW``（``TERMINAL_LEGS_UNRESOLVED``、``CLOSED_WITH_OPEN_POSITION``
  或 ``OVERSELL_DETECTED``）并持续裸仓告警，不静默撤活腿、不清裸仓告警字段；
  同任务同标的同方向存在其它非终态保护行时保持 ``CLOSED`` 不误报；
- 零持仓分支：当前周期存在 ``APPLIED`` 且绑定订单/意图非终态的兜底全平单时
  不得 ``CLOSED``/发 ``fallback_filled``，保持 ``FALLBACK_CLOSE`` 并写节流
  ``naked_alert``（reason ``FALLBACK_IN_FLIGHT_ON_ZERO``），由后续轮次收敛：
  意图 ``CANCELED``/``REJECTED`` → ``MANUAL_REVIEW/FALLBACK_REJECTED``；意图在
  持仓已归零后变为 ``FILLED`` 且 ``filled_contracts > 0`` →
  ``MANUAL_REVIEW/FALLBACK_FILLED_ON_ZERO`` + 事件 ``fallback_filled_on_zero``
  + ``naked_alert``（绝不发 ``fallback_filled``）；只有当前周期兜底单确为
  ``FILLED`` 且 ``filled_contracts > 0`` 才发 ``fallback_filled``，否则正常
  ``CLOSED`` 并在 ``closed`` 事件 detail 写 ``positionClosedBy=OTHER``；
- 裸仓检测与告警事件（闩锁不得静默裸仓；闩锁在无在途平仓单时自愈）、可重试
  失败退避与重试耗尽、FULL_CLOSE 自动兜底（先撤全部活腿确认终态，再按周期
  幂等键 ``auto-fallback-<n>`` 经 Java 内部接口创建全平单，Python 绝不自行建
  orders/intents）、ALERT_ONLY、MANUAL_REVIEW 与人工动作后的新代次重挂；
- 兜底可重试结果分类（R30 F-77）：
  冲突型码 ``VENUE_POSITION_MISMATCH`` / ``POSITION_CHANGED`` / ``BUCKET_CHANGED`` /
  ``UNKNOWN_ORDER_PENDING``；等待型码 ``PARTIAL_CLOSE_IN_FLIGHT`` /
  ``CLOSE_CANCEL_IN_FLIGHT`` / ``RESTING_ORDER_PENDING``。对同一动作行连续
  冲突型结果计数（等待型结果归零，其它不可用/未知码保持计数不变），达到
  ``TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT``（默认 10，解析失败或 < 1 用默认）
  时升级：动作行 → ``FAILED``（``error_code=RETRYABLE_CONFLICT_LIMIT``，``result``
  保留最后码与 attempts，不写 ``applied_at``），保护 → ``MANUAL_REVIEW``
  （``last_error=FALLBACK_RETRY_LIMIT``），写事件 ``fallback_retry_exhausted`` +
  ``naked_alert``（reason ``FALLBACK_RETRY_LIMIT``），此后不再派发；等待型沿用
  既有退避、节流 ``fallback_retry_scheduled`` 与超时裸仓告警，不计入阈值；
- 当前兜底周期 = ``id`` 大于最近一条 ``action='REARM' AND status='APPLIED'`` 动作
  （无则全部）的动作，且解析当前周期 ``APPLIED`` 兜底动作时要求保护行
  ``fallback_requested_at`` 非空、动作 ``created_at >= fallback_requested_at``；
  不满足视为无当前周期证据（不回填旧 ``fallback_order_id``）；
- 并发安全：每个保护处理整体持有会话级 advisory try-lock；锁内创建腿前检查
  该保护该腿类型是否已有非终态腿，已存在则不得创建新代次；
- ``_set_manual_review`` 写前在行锁内重读并按「调用方开头快照状态 == 当前状态」
  与周期令牌（最近一条 APPLIED REARM 动作 id，由 ``_process_protection`` 在
  任何业务写之前捕获并沿调用链传递）守卫（不用 ``updated_at`` 做空校验，避免
  同轮数据更新自失效）：未传快照 fail-closed；``ATTACHING`` 不在静态白名单中，
  仅当调用方快照与锁内状态均为 ``ATTACHING`` 且调用方周期令牌等于锁内当前周期
  令牌时才允许升级为 ``MANUAL_REVIEW``（旧令牌/缺失令牌/状态不一致均拒绝）；
  其他合法源状态保持既有白名单与状态一致性守卫，若调用方提供令牌则额外校验
  锁内周期一致；已 ``CLOSED``/``VOIDED``（显式重开路径除外）不写；拒绝时写节流
  事件 ``manual_review_skipped_state_changed`` 并返回 False；每次新事故按
  「错误码 + 排序腿 id 集合 + tradeId/intentId/attempt 等关键 detail」去重，
  新键必写事件；
- 所有交易所写（创建/撤触发单/撤触发后残余委托）必须先通过
  ``real_execution.send_allowed()``；``run_protection_scan`` 需要独立开关
  ``TRADEPULSE_PROTECTION_SCAN_ARMED``（默认 false）**且**
  ``real_execution.send_allowed()``（真实执行主开关）同时成立才执行扫描；只开
  保护开关时返回 ``skipped_not_armed=1`` 且不访问数据库与交易所。自动 FULL_CLOSE
  另受 ``TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED``（默认 false）控制；HTTP 绝不
  在持有门锁的事务内执行；
- 事件归属：Python 只写 ``fallback_requested`` / ``fallback_dispatch_outcome`` /
  ``fallback_retry_scheduled`` / ``fallback_retry_exhausted`` /
  ``fallback_dispatch_failed`` / ``fallback_filled`` / ``fallback_filled_on_zero`` /
  ``fallback_disabled`` / ``cancel_latch_cleared`` / ``fallback_close_failed`` /
  ``fallback_close_cancelled`` / ``manual_review_skipped_state_changed`` 等本地事件，
  不重复写 Java 的 ``fallback_submitted`` / ``fallback_failed`` /
  ``fallback_existing_close`` 等；其中 ``fallback_dispatch_outcome`` 只描述 Python
  对 Java 动作接口的那次调用，兜底平仓单后续在交易所被拒/撤销用独立的
  ``fallback_close_failed`` 审计；持仓已归零时尚未派发的 PENDING 自动兜底动作
  由 ``fallback_close_cancelled`` 本地终结。

触发单字段依据 CCXT 源码 ``e6fea731`` 推断并附加 clOrdId；真实触发单行为、
clOrdId 是否被接受/回显与触发后成交查询均未在真实环境验证（AC-7 真实环境验证前
不视为已验证）。

环境变量（默认值）：
- ``PROTECTION_SCAN_SEC``（5.0，仅 main 循环节拍）
- ``TRADEPULSE_PROTECTION_SCAN_ARMED``（false，保护扫描总开关；需与
  ``real_execution.send_allowed()`` 同时为 true 才扫描）
- ``TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED``（false，自动 FULL_CLOSE 开关）
- ``TRADEPULSE_PROTECTION_RETRY_BACKOFF_SEC``（``5,15,60``，末值重复）
- ``TRADEPULSE_PROTECTION_MAX_RETRIES``（3，仅新建保护行缺省，实际以行值为准）
- ``TRADEPULSE_PROTECTION_UNKNOWN_MANUAL_REVIEW_AFTER_SEC``（300）
- ``TRADEPULSE_PROTECTION_NAKED_ALERT_SEC``（300）
- ``TRADEPULSE_PROTECTION_FALLBACK_TIMEOUT_SEC``（120）
- ``TRADEPULSE_PROTECTION_SUBMITTING_STALE_SEC``（30）
- ``TRADEPULSE_PROTECTION_SCAN_LIMIT``（50）
- ``TRADEPULSE_PROTECTION_SCAN_TIME_BUDGET_SEC``（10）
- ``TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT``（10，连续冲突型兜底重试上限）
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
FALLBACK_CONFLICT_LIMIT_ENV_VAR = (
    "TRADEPULSE_PROTECTION_FALLBACK_CONFLICT_LIMIT"
)
FALLBACK_CONFLICT_LIMIT_DEFAULT = 10
# R30 F-77：兜底可重试结果分类。
FALLBACK_CONFLICT_CODES = frozenset(
    {
        "VENUE_POSITION_MISMATCH",
        "POSITION_CHANGED",
        "BUCKET_CHANGED",
        "UNKNOWN_ORDER_PENDING",
    }
)
FALLBACK_WAIT_CODES = frozenset(
    {
        "PARTIAL_CLOSE_IN_FLIGHT",
        "CLOSE_CANCEL_IN_FLIGHT",
        "RESTING_ORDER_PENDING",
    }
)
HTTP_TIMEOUT_SEC = 5.0
SCAN_ARMED_ENV_VAR = "TRADEPULSE_PROTECTION_SCAN_ARMED"
AUTO_FALLBACK_ARMED_ENV_VAR = "TRADEPULSE_PROTECTION_AUTO_FALLBACK_ARMED"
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
# R31 F-84 / R32 F-94：可升级 MANUAL_REVIEW 的合法源状态白名单。ATTACHING 不
# 在此静态名单中：并发 REARM 刚开启的新周期不得被旧快照/旧周期令牌覆盖，但当前
# 周期合法的 ATTACHING 失败升级由 _set_manual_review 的周期令牌分支允许；
# CLOSED/VOIDED 仅允许显式重开。
_MANUAL_REVIEW_SOURCE_STATUSES = frozenset(
    {
        "PENDING",
        "ATTACHED",
        "TRIGGERED",
        "RETRY_WAIT",
        "RETRY_EXHAUSTED",
        "ALERT_ONLY",
        "FALLBACK_CLOSE",
        "MANUAL_REVIEW",
    }
)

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


def _env_truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )


def protection_scan_armed() -> bool:
    """保护扫描独立开关（默认关闭）。

    注意：``run_protection_scan`` 实际要求本开关 **且**
    ``real_execution.send_allowed()``（真实执行主开关）同时为 true 才扫描。
    只开本开关时返回 ``skipped_not_armed=1``，不访问数据库与交易所。
    """
    return _env_truthy(SCAN_ARMED_ENV_VAR)


def protection_auto_fallback_armed() -> bool:
    """自动 FULL_CLOSE 兜底开关（默认关闭；关闭时重试耗尽转 MANUAL_REVIEW）。"""
    return _env_truthy(AUTO_FALLBACK_ARMED_ENV_VAR)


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


def fallback_conflict_limit() -> int:
    """连续冲突型兜底重试上限（默认 10；非法/小于 1 用默认）。"""
    raw = os.environ.get(FALLBACK_CONFLICT_LIMIT_ENV_VAR, "").strip()
    if not raw:
        return FALLBACK_CONFLICT_LIMIT_DEFAULT
    try:
        value = int(raw)
    except ValueError:
        return FALLBACK_CONFLICT_LIMIT_DEFAULT
    return value if value >= 1 else FALLBACK_CONFLICT_LIMIT_DEFAULT


def classify_fallback_retry_code(code: Any) -> str:
    """兜底 retryable 结果分类：返回 ``conflict`` / ``wait`` / ``other``。"""
    text = str(code or "").strip().upper()
    if text in FALLBACK_CONFLICT_CODES:
        return "conflict"
    if text in FALLBACK_WAIT_CODES:
        return "wait"
    return "other"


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


def bookable_fill_qty(
    fill_qty: Decimal, position_remaining: Decimal
) -> tuple[Decimal, Decimal]:
    """可入账量校验纯函数：返回 (可入账量, 超出量)。

    可入账量 = min(成交数量, 当前任务持仓)，且永不小于 0；超出部分不得入账。
    """
    qty = Decimal(fill_qty)
    remaining = Decimal(position_remaining)
    if remaining <= 0:
        return Decimal("0"), max(qty, Decimal("0"))
    if qty <= remaining:
        return max(qty, Decimal("0")), Decimal("0")
    return remaining, qty - remaining


def _fill_qty(fill: Any) -> Decimal:
    if not isinstance(fill, dict):
        return Decimal("0")
    raw = fill.get("fillSz")
    if raw is None:
        raw = fill.get("sz")
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return Decimal("0")
    if not value.is_finite() or value <= 0:
        return Decimal("0")
    return value


def _merge_fills(
    existing: list[dict[str, Any]], incoming: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    seen: set[str] = set()
    merged: list[dict[str, Any]] = []
    for fill in [*existing, *incoming]:
        if not isinstance(fill, dict):
            continue
        trade_id = str(fill.get("tradeId") or "")
        if trade_id:
            if trade_id in seen:
                continue
            seen.add(trade_id)
        merged.append(fill)
    return merged


def _row_client_order_id_echoed(row: Any) -> bool:
    if not isinstance(row, dict):
        return False
    raw = row.get("clOrdId")
    return isinstance(raw, str) and bool(raw.strip())


def _row_c_time_ms(row: dict[str, Any]) -> int | None:
    raw = row.get("cTime")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return None


def _leg_submitted_at_ms(leg: dict[str, Any]) -> int | None:
    moment = _as_utc(leg.get("submitted_at"))
    if moment is None:
        return None
    return int(moment.timestamp() * 1000)


def should_clear_cancel_latch(
    protection: dict[str, Any], *, has_in_flight_close_order: bool
) -> bool:
    """C1 闩锁自愈纯判定：闩锁非空且无在途平仓单时应清除。"""
    return (
        protection.get("cancel_requested_at") is not None
        and not has_in_flight_close_order
    )


def auto_fallback_idempotency_key(cycle: int) -> str:
    """自动兜底周期幂等键：auto-fallback-<n>（n 从 1 开始）。"""
    value = int(cycle)
    if value < 1:
        raise ValueError("fallback cycle must be >= 1")
    return f"auto-fallback-{value}"


def unknown_evidence(
    leg: dict[str, Any],
    *,
    pending: list[dict[str, Any]] | None,
    history: list[dict[str, Any]] | None,
    pending_complete: bool = True,
    history_complete: bool = True,
    fills: list[dict[str, Any]] | None = None,
    order_state: str | None = None,
    creation_outcome: str | None = None,
) -> str:
    """UNKNOWN/CANCEL_UNKNOWN 证据判定纯函数。

    返回 ``FOUND_OPEN`` / ``FOUND_FILLED`` / ``FOUND_CANCELLED`` /
    ``PROVEN_NOT_CREATED`` / ``INCONCLUSIVE``。口径（R29 C4/F-51）：

    - 只有正向证据或「完整分页 + 每行回显 clOrdId + 覆盖到提交时刻」的否定
      证据才能收敛；空列表、无回显、分页/窗口未尽、查询失败/超时、无匹配一律
      ``INCONCLUSIVE``（保持 UNKNOWN，绝不自动置 REJECTED）；
    - ``creation_outcome`` 为 ``REJECTED`` 表示创建时已拿到明确业务拒绝（实际
      路径直接落 REJECTED，不进入 UNKNOWN），这里按确定未创建返回；
    - 已知 ``venue_order_id`` 的明确成交/撤销状态（``fills`` / ``order_state``）
      也可直接收敛。
    """
    if isinstance(creation_outcome, str) and creation_outcome.strip().upper() == "REJECTED":
        return "PROVEN_NOT_CREATED"
    if leg.get("venue_order_id") and fills:
        return "FOUND_FILLED"
    state = str(order_state or "").strip().lower()
    if state in ("filled", "partially_filled"):
        return "FOUND_FILLED"
    if state == "canceled":
        return "FOUND_CANCELLED"
    if state == "live":
        return "FOUND_OPEN"
    if state == "rejected":
        return "PROVEN_NOT_CREATED"
    if pending is not None:
        if _match_trigger_row(pending, leg) is not None:
            return "FOUND_OPEN"
    if history is not None:
        row = _match_trigger_row(history, leg)
        if row is not None:
            return "FOUND_CANCELLED" if _history_row_cancelled(row) else "FOUND_FILLED"
    # 否定证据（唯一例外）：挂单与历史均完整分页、每行回显 clOrdId，且最小
    # cTime <= 腿 submitted_at，仍无匹配 -> 证明在查询窗口内未创建。
    if (
        pending is None
        or history is None
        or not pending_complete
        or not history_complete
    ):
        return "INCONCLUSIVE"
    rows = [row for row in [*pending, *history] if isinstance(row, dict)]
    if not rows:
        return "INCONCLUSIVE"
    if not all(_row_client_order_id_echoed(row) for row in rows):
        return "INCONCLUSIVE"
    submitted_ms = _leg_submitted_at_ms(leg)
    if submitted_ms is None:
        return "INCONCLUSIVE"
    times = [_row_c_time_ms(row) for row in rows]
    if any(value is None for value in times):
        return "INCONCLUSIVE"
    if min(value for value in times if value is not None) > submitted_ms:
        return "INCONCLUSIVE"
    return "PROVEN_NOT_CREATED"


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


def _protection_contract_value(
    conn: Any, protection: dict[str, Any]
) -> Decimal | None:
    raw = protection.get("contract_value")
    if raw is not None:
        try:
            value = Decimal(str(raw))
        except (InvalidOperation, ValueError):
            value = None
        if value is not None and value.is_finite() and value > 0:
            return value
    entry_order_id = protection.get("entry_order_id")
    if entry_order_id is not None:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT spec_json->>'ctVal' AS ct_val
                FROM order_submit_intents
                WHERE order_id = %s
                """,
                (entry_order_id,),
            )
            row = cur.fetchone()
        if row is not None and row.get("ct_val"):
            try:
                value = Decimal(str(row["ct_val"]))
            except (InvalidOperation, ValueError):
                value = None
            if value is not None and value.is_finite() and value > 0:
                return value
    return None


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


_ACTIVE_LEG_STATUS_SQL = (
    "('PENDING','SUBMITTING','OPEN','TRIGGERED','CANCEL_PENDING',"
    "'UNKNOWN','CANCEL_UNKNOWN')"
)


def _close_order_in_flight_cur(cur: Any, protection: dict[str, Any]) -> bool:
    """该任务该标的是否存在非 PROTECTION 的在途平仓单。

    口径（R29 C1）：``position_effect='CLOSE'``、``order_source <> 'PROTECTION'``，
    且订单仍为 ``NEW`` 或其提交意图非终态（FILLED/REJECTED/CANCELED 之外）。
    """
    cur.execute(
        """
        SELECT 1
        FROM orders o
        LEFT JOIN order_submit_intents i ON i.order_id = o.id
        WHERE o.trade_task_id = %s
          AND o.instrument_id = %s
          AND o.position_effect = 'CLOSE'
          AND COALESCE(o.order_source, '') <> 'PROTECTION'
          AND (
              o.status = 'NEW'
              OR (
                  i.id IS NOT NULL
                  AND UPPER(COALESCE(i.state, '')) NOT IN (
                      'FILLED', 'REJECTED', 'CANCELED'
                  )
              )
          )
        LIMIT 1
        """,
        (protection["trade_task_id"], protection["instrument_id"]),
    )
    return cur.fetchone() is not None


def _has_in_flight_close_order(conn: Any, protection: dict[str, Any]) -> bool:
    with conn.cursor() as cur:
        return _close_order_in_flight_cur(cur, protection)


def _active_leg_for_type_cur(
    cur: Any, protection_id: int, leg_type: str
) -> dict[str, Any] | None:
    cur.execute(
        f"""
        SELECT id, status
        FROM protection_legs
        WHERE protection_id = %s
          AND leg_type = %s
          AND status IN {_ACTIVE_LEG_STATUS_SQL}
        ORDER BY id
        LIMIT 1
        """,
        (int(protection_id), str(leg_type)),
    )
    row = cur.fetchone()
    return dict(row) if row is not None else None


def _legs_all_terminal(legs: list[dict[str, Any]]) -> bool:
    return all(
        str(leg.get("status") or "").upper() in _TERMINAL_LEG_STATUSES
        for leg in legs
    )


def _protection_lock_key(protection_id: int) -> str:
    return f"tradepulse:protection-scan:v1:{int(protection_id)}"


def _try_advisory_lock(conn: Any, protection_id: int) -> bool:
    key = _protection_lock_key(protection_id)
    with conn.cursor() as cur:
        cur.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS locked",
            (key,),
        )
        row = cur.fetchone()
    try:
        conn.commit()
    except Exception:  # noqa: BLE001
        pass
    return bool(row["locked"]) if isinstance(row, dict) else bool(row[0])


def _release_advisory_lock(conn: Any, protection_id: int) -> None:
    key = _protection_lock_key(protection_id)
    for attempt in (1, 2):
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT pg_advisory_unlock(hashtextextended(%s, 0))",
                    (key,),
                )
            try:
                conn.commit()
            except Exception:  # noqa: BLE001
                pass
            return
        except Exception:  # noqa: BLE001
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            if attempt == 2:
                logger.warning(
                    "protection %s advisory unlock failed", protection_id
                )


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


def _manual_review_leg_ids(
    leg_id: int | None, event_detail: dict[str, Any] | None
) -> list[int]:
    ids: set[int] = set()
    if leg_id is not None:
        try:
            ids.add(int(leg_id))
        except (TypeError, ValueError):
            pass
    detail = event_detail if isinstance(event_detail, dict) else {}
    value = detail.get("legId")
    if value is not None and not isinstance(value, bool):
        try:
            ids.add(int(value))
        except (TypeError, ValueError):
            pass
    for key in ("legIds", "blockerLegIds"):
        values = detail.get(key)
        if isinstance(values, (list, tuple, set, frozenset)):
            for item in values:
                if item is None or isinstance(item, bool):
                    continue
                try:
                    ids.add(int(item))
                except (TypeError, ValueError):
                    pass
    return sorted(ids)


def _manual_review_incident_key(
    error: str,
    leg_id: int | None,
    event_detail: dict[str, Any] | None,
) -> str:
    """R30 F-80 事故键：错误码 + 排序后的腿 id 集合 + 关键 detail 标识。"""
    detail = event_detail if isinstance(event_detail, dict) else {}
    payload: dict[str, Any] = {
        "error": str(error),
        "legIds": _manual_review_leg_ids(leg_id, event_detail),
    }
    for key in (
        "tradeId",
        "attempt",
        "attemptNo",
        "intentId",
        "fallbackOrderId",
        "orderId",
        "clientOrderId",
        "code",
        "closedAt",
    ):
        value = detail.get(key)
        if value is not None and not isinstance(value, (dict, list)):
            payload[key] = str(value)
    return json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )


def _insert_manual_review_skipped_event(
    cur: Any,
    protection_id: int,
    *,
    now: datetime,
    observed_status: str | None,
    fresh_status: str,
    error: str,
    detail: str | None,
    leg_id: int | None,
    counts: dict[str, int],
) -> None:
    """F-84 乐观校验跳过事件（按同一 observed/fresh/error 节流）。"""
    cur.execute(
        """
        SELECT created_at FROM protection_events
        WHERE protection_id = %s
          AND event_type = 'manual_review_skipped_state_changed'
          AND COALESCE(detail->>'observedStatus', '') = %s
          AND COALESCE(detail->>'freshStatus', '') = %s
          AND COALESCE(detail->>'error', '') = %s
        ORDER BY id DESC
        LIMIT 1
        """,
        (
            int(protection_id),
            str(observed_status or ""),
            str(fresh_status or ""),
            str(error),
        ),
    )
    row = cur.fetchone()
    last = _as_utc(row["created_at"]) if row is not None else None
    alert_sec = naked_alert_sec()
    due = last is None or (
        (now - last).total_seconds() >= alert_sec and now > last
    )
    if not due:
        return
    _insert_event(
        cur,
        protection_id,
        leg_id,
        "manual_review_skipped_state_changed",
        {
            "error": str(error),
            "observedStatus": observed_status,
            "freshStatus": fresh_status,
            "detail": (detail or "")[:500],
        },
        reason=(detail or error)[:500],
    )
    counts["manual_review_skipped"] = (
        counts.get("manual_review_skipped", 0) + 1
    )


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
    observed_status: str | None = None,
    allow_reopen_from_closed: bool = False,
    clear_closed_at: bool = False,
    cycle_token: int | None = None,
) -> bool:
    """升级 ``MANUAL_REVIEW``（R30 F-80/F-84/R32 F-94）。

    - 调用方快照状态与锁内 fresh 状态不一致（并发 REARM/迁移）时跳过并写节流
      事件 ``manual_review_skipped_state_changed``（不使用 ``updated_at`` 比较，
      避免同轮数据更新自失效）；
    - fresh 为 ``CLOSED``/``VOIDED`` 时除显式重开（``allow_reopen_from_closed`` 且
      ``observed_status == fresh_status``）外一律不写；
    - 每次新事故按事故键（错误码 + 排序腿 id 集合 + 关键 detail）去重，新键必写事件。
    - R31 F-84：调用方必须传入其开头快照 ``observed_status``；未传时 fail-closed
      只写 ``manual_review_skipped_state_changed`` 诊断事件并拒绝写入。锁内源状态
      白名单保留既有合法来源，静态排除 ``ATTACHING``。
    - R32 F-94：``ATTACHING`` 仅当 ``observed_status == "ATTACHING"`` 且调用方
      ``cycle_token``（``_current_cycle_rearm_floor_id``）非空且等于锁内当前周期
      令牌时才允许转为 ``MANUAL_REVIEW``（正常同周期挂腿/resize 等失败升级）；
      旧令牌、缺失令牌或状态不一致一律写 skipped 事件并返回 False，防止并发
      REARM 新周期被旧扫描覆盖。其他白名单源状态若调用方提供 ``cycle_token`` 也
      校验锁内周期一致（不一致按旧周期跳过）；未提供时保持既有行为。
    """
    observed_norm = (
        str(observed_status).upper() if observed_status is not None else None
    )
    with _locked_protection(conn, protection_id) as (cur, fresh):
        fresh_status = str(fresh["status"]).upper()
        current_cycle_token: int | None = None
        if cycle_token is not None:
            current_cycle_token = _current_cycle_rearm_floor_id(
                cur, protection_id
            )
        cycle_matches = (
            cycle_token is not None
            and current_cycle_token is not None
            and int(cycle_token) == current_cycle_token
        )
        if observed_norm is None:
            _insert_manual_review_skipped_event(
                cur,
                protection_id,
                now=now,
                observed_status=None,
                fresh_status=fresh_status,
                error=error,
                detail=detail,
                leg_id=leg_id,
                counts=counts,
            )
            conn.commit()
            return False
        if fresh_status in ("CLOSED", "VOIDED"):
            reopen = (
                allow_reopen_from_closed
                and observed_norm in ("CLOSED", "VOIDED")
                and observed_norm == fresh_status
            )
            if not reopen:
                _insert_manual_review_skipped_event(
                    cur,
                    protection_id,
                    now=now,
                    observed_status=observed_norm,
                    fresh_status=fresh_status,
                    error=error,
                    detail=detail,
                    leg_id=leg_id,
                    counts=counts,
                )
                conn.commit()
                return False
        elif fresh_status == "ATTACHING":
            if not (observed_norm == "ATTACHING" and cycle_matches):
                _insert_manual_review_skipped_event(
                    cur,
                    protection_id,
                    now=now,
                    observed_status=observed_norm,
                    fresh_status=fresh_status,
                    error=error,
                    detail=detail,
                    leg_id=leg_id,
                    counts=counts,
                )
                conn.commit()
                return False
        elif fresh_status not in _MANUAL_REVIEW_SOURCE_STATUSES:
            _insert_manual_review_skipped_event(
                cur,
                protection_id,
                now=now,
                observed_status=observed_norm,
                fresh_status=fresh_status,
                error=error,
                detail=detail,
                leg_id=leg_id,
                counts=counts,
            )
            conn.commit()
            return False
        elif fresh_status != observed_norm:
            _insert_manual_review_skipped_event(
                cur,
                protection_id,
                now=now,
                observed_status=observed_norm,
                fresh_status=fresh_status,
                error=error,
                detail=detail,
                leg_id=leg_id,
                counts=counts,
            )
            conn.commit()
            return False
        elif cycle_token is not None and not cycle_matches:
            _insert_manual_review_skipped_event(
                cur,
                protection_id,
                now=now,
                observed_status=observed_norm,
                fresh_status=fresh_status,
                error=error,
                detail=detail,
                leg_id=leg_id,
                counts=counts,
            )
            conn.commit()
            return False
        transitioned = fresh_status != "MANUAL_REVIEW"
        fields: dict[str, Any] = {
            "status": "MANUAL_REVIEW",
            "last_error": error,
            "last_detail": detail,
        }
        if clear_closed_at:
            fields["closed_at"] = None
        _update_protection_row(cur, protection_id, **fields)
        incident_key = _manual_review_incident_key(error, leg_id, event_detail)
        cur.execute(
            """
            SELECT 1 FROM protection_events
            WHERE protection_id = %s
              AND detail->>'incidentKey' = %s
            LIMIT 1
            """,
            (int(protection_id), incident_key),
        )
        already = cur.fetchone() is not None
        if not already:
            payload: dict[str, Any] = {"error": error}
            if event_detail:
                payload.update(event_detail)
            payload["incidentKey"] = incident_key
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
        # 保持未决由证据口径/超期处理（R29 C4）；不在此直接假收敛为终态。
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
                error_code = 'PROVEN_NOT_CREATED',
                last_error = 'PROVEN_NOT_CREATED',
                raw_last_response = %s::jsonb,
                updated_at = NOW()
            WHERE id = %s
            """,
            (
                json.dumps(
                    {"verification": "proven_not_created", "verifiedAt": now.isoformat()},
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
                "outcome": "proven_not_created",
                "clientOrderId": leg["client_order_id"],
                "errorCode": "PROVEN_NOT_CREATED",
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
                last_error="PROVEN_NOT_CREATED",
                last_detail=f"legId={leg_id} proven not created by complete snapshot; REARM required",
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
    """UNKNOWN/CANCEL_UNKNOWN 超期升级 MANUAL_REVIEW（R30 F-79）。

    只在状态/错码变化时写一次事件并更新 ``last_error``（首次升级后不再每轮
    覆盖）；原始错误（保护行 ``last_error`` 或腿 ``error_code``/``last_error``）
    保存在事件 detail 的 ``previousError`` 里。
    """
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
        fresh_error = str(fresh.get("last_error") or "")
        transitioned = p_status != "MANUAL_REVIEW"
        error_changed = fresh_error != "LEG_UNKNOWN_TIMEOUT"
        if not transitioned and not error_changed:
            # 已升级且错码未变：不重复写事件、不覆盖 last_error/updated_at。
            conn.commit()
            return
        leg_status = str(leg_row["status"]).upper()
        detail_text = (
            f"legId={leg_id} status={leg_status} elapsedSec={int(elapsed)}"
        )
        previous_error = (
            fresh_error
            or str(leg_row.get("error_code") or "")
            or str(leg_row.get("last_error") or "")
            or None
        )
        _update_protection_row(
            cur,
            protection_id,
            status="MANUAL_REVIEW",
            last_error="LEG_UNKNOWN_TIMEOUT",
            last_detail=detail_text,
        )
        payload: dict[str, Any] = {
            "unresolved": True,
            "legId": leg_id,
            "status": leg_status,
            "kind": kind,
            "elapsedSec": elapsed,
            "afterSec": unknown_manual_review_after_sec(),
        }
        if previous_error:
            payload["previousError"] = previous_error
        leg_original_error = str(
            leg_row.get("error_code") or leg_row.get("last_error") or ""
        )
        if leg_original_error and leg_original_error != previous_error:
            payload["legPreviousError"] = leg_original_error
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_reconciled",
            payload,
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
    pending = reads.pending()
    history = reads.history()
    venue = str(leg.get("venue_order_id") or "")
    fills = _fetch_fills(client, inst_id, leg) if venue else None
    order_state = _get_order_state(client, inst_id, venue) if venue else None
    evidence = unknown_evidence(
        leg,
        pending=pending,
        history=history,
        pending_complete=True,
        history_complete=True,
        fills=fills,
        order_state=order_state,
    )

    if status == "CANCEL_UNKNOWN":
        if evidence == "FOUND_FILLED":
            ord_id = venue
            if fills:
                ord_id = str(fills[0].get("ordId") or venue) or venue
            _mark_leg_triggered(
                conn,
                pid,
                leg_id,
                ord_id=ord_id,
                now=now,
                source="reconcile_cancel_unknown_evidence",
                counts=counts,
            )
            return
        if evidence == "FOUND_CANCELLED":
            _resolve_cancel_unknown_cancelled(
                conn, pid, leg_id, now=now, counts=counts
            )
            return
        if evidence == "PROVEN_NOT_CREATED":
            _resolve_cancel_unknown_cancelled(
                conn, pid, leg_id, now=now, counts=counts
            )
            return
        # FOUND_OPEN（仍挂单）或 INCONCLUSIVE：不重复撤、不重下，等待超期/人工
        _check_unknown_timeout(
            conn, pid, leg, now=now, counts=counts, kind="CANCEL_UNKNOWN"
        )
        return

    # UNKNOWN
    if evidence == "FOUND_OPEN":
        row = _match_trigger_row(pending if pending is not None else [], leg)
        if row is None and venue:
            row = {"ordId": venue}
        if row is not None:
            _resolve_unknown_open(
                conn, pid, leg_id, row, now=now, counts=counts
            )
            return
    elif evidence == "FOUND_FILLED":
        ord_id = venue
        if fills:
            ord_id = str(fills[0].get("ordId") or venue) or venue
        elif history:
            row = _match_trigger_row(history, leg)
            if row is not None:
                ord_id = str(row.get("ordId") or venue) or venue
        if ord_id:
            _mark_leg_triggered(
                conn,
                pid,
                leg_id,
                ord_id=ord_id,
                now=now,
                source="reconcile_unknown_evidence",
                counts=counts,
            )
            return
    elif evidence == "FOUND_CANCELLED":
        _resolve_unknown_cancelled(conn, pid, leg_id, now=now, counts=counts)
        return
    elif evidence == "PROVEN_NOT_CREATED":
        _resolve_unknown_not_created(conn, pid, leg_id, now=now, counts=counts)
        return
    _check_unknown_timeout(
        conn, pid, leg, now=now, counts=counts, kind="UNKNOWN"
    )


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
    """撤单被拒后的复核（R30 F-70）。

    只有明确证据才返回终态/开仓状态：
    - 正向证据：挂单/成交/历史仍存在，或已知 ``venue_order_id`` 状态；
    - 已撤证据：历史行 ``clOrdId`` 回显匹配且已撤（``triggerTime=0``），或
      订单状态明确 ``canceled``；
    - 否定证据：挂单与历史均完整分页、每行回显 ``clOrdId``、窗口覆盖提交时刻
      且该腿 ``clOrdId`` 不在其中（复用 F-51 ``unknown_evidence`` 口径）。
    其余（空列表、无回显、窗口未尽、结果不完整、查询失败/异常）返回 ``None``，
    调用方保持 ``CANCEL_UNKNOWN``（不落终态、不允许新代次）。
    """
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
    if order_state in ("canceled", "cancelled"):
        return "CANCELLED", []
    if order_state == "live":
        return "OPEN", []
    evidence = unknown_evidence(
        leg,
        pending=pending,
        history=history,
        pending_complete=True,
        history_complete=True,
        fills=fills,
        order_state=order_state,
    )
    if evidence in ("PROVEN_NOT_CREATED", "FOUND_CANCELLED"):
        return "CANCELLED", []
    if evidence == "FOUND_OPEN":
        return "OPEN", []
    if evidence == "FOUND_FILLED":
        return "TRIGGERED", []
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
    extra_event_detail: dict[str, Any] | None = None,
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
        requested_detail = {
            "ordId": leg_row.get("venue_order_id"),
            "reason": reason,
        }
        if extra_event_detail:
            requested_detail.update(extra_event_detail)
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_cancel_requested",
            requested_detail,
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
                cancelled_detail = {
                    "legId": leg_id,
                    "legType": leg_row["leg_type"],
                    "ordId": leg_row.get("venue_order_id"),
                    "reason": reason,
                }
                if extra_event_detail:
                    cancelled_detail.update(extra_event_detail)
                _insert_event(
                    cur,
                    protection_id,
                    leg_id,
                    "leg_cancelled",
                    cancelled_detail,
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
                rejected_cancelled_detail = {
                    "legId": leg_id,
                    "legType": leg_row["leg_type"],
                    "ordId": leg_row.get("venue_order_id"),
                    "reason": "CANCEL_REJECTED_CONFIRMED_TERMINAL",
                    "code": result.code,
                    "source_reason": reason,
                }
                if extra_event_detail:
                    rejected_cancelled_detail.update(extra_event_detail)
                _insert_event(
                    cur,
                    protection_id,
                    leg_id,
                    "leg_cancelled",
                    rejected_cancelled_detail,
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
            if verify_state == "OPEN":
                # 明确证据仍在挂单：恢复 OPEN，不重复撤单/不重下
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
            # F-70：无明确证据（空列表/无回显/窗口未尽/查询失败）→ 保持
            # CANCEL_UNKNOWN，不落终态、不恢复 OPEN、不重复撤单/重下。
            cur.execute(
                """
                UPDATE protection_legs
                SET status = 'CANCEL_UNKNOWN',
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
                "leg_cancel_unknown",
                {
                    "legId": leg_id,
                    "legType": leg_row["leg_type"],
                    "ordId": leg_row.get("venue_order_id"),
                    "reason": "CANCEL_REJECTED_UNVERIFIED",
                    "code": result.code,
                    "msg": str(result.msg)[:500],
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
            conn.commit()
            return "CANCEL_UNKNOWN"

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
            # 撤单结果未知：腿保持 CANCEL_UNKNOWN，按证据口径收敛；超
            # UNKNOWN_MANUAL_REVIEW_AFTER_SEC 仍无法证实才转 MANUAL_REVIEW。
        conn.commit()
    return "CANCEL_UNKNOWN"


def _attempt_cancel_triggered_residual(
    client: Any, inst_id: str, leg: dict[str, Any]
) -> str:
    """撤触发后残余市价委托（同 ordId）；返回 CANCELLED/FILLED/UNRESOLVED。

    只在拿到明确撤单受理、或订单状态明确 canceled/filled 时收敛；Unknown/
    Rejected 且无法证实一律 UNRESOLVED（不假收敛）。
    """
    venue = str(leg.get("venue_order_id") or "")
    if client is None or not venue:
        return "UNRESOLVED"
    try:
        result = client.cancel_order(str(inst_id), venue)
    except Exception:  # noqa: BLE001
        result = deepcoin.Unknown("CLIENT_ERROR")
    if isinstance(result, deepcoin.Accepted):
        return "CANCELLED"
    if isinstance(result, deepcoin.Rejected):
        state = _get_order_state(client, inst_id, venue)
        if state == "canceled":
            return "CANCELLED"
        if state == "filled":
            return "FILLED"
        return "UNRESOLVED"
    return "UNRESOLVED"


def _finalize_residual_cancelled(
    conn: Any,
    protection_id: int,
    leg_id: int,
    *,
    now: datetime,
    counts: dict[str, int],
    reason: str,
    error_code: str = "RESIDUAL_CANCELLED",
) -> bool:
    """触发腿残余已确认撤销且非全成：落终态 CANCELLED（保留已入账成交）。"""
    with _locked_protection(conn, protection_id) as (cur, _fresh):
        leg_row = _lock_leg_row(cur, leg_id)
        if leg_row is None or str(leg_row["status"]).upper() != "TRIGGERED":
            conn.commit()
            return False
        cur.execute(
            """
            UPDATE protection_legs
            SET status = 'CANCELLED',
                cancelled_at = COALESCE(cancelled_at, %s),
                error_code = COALESCE(error_code, %s),
                updated_at = NOW()
            WHERE id = %s
            """,
            (now, error_code, leg_id),
        )
        _update_leg_order_status(cur, leg_row, "CANCELLED")
        _insert_event(
            cur,
            protection_id,
            leg_id,
            "leg_residual_cancelled",
            {
                "legId": leg_id,
                "legType": leg_row["leg_type"],
                "ordId": leg_row.get("venue_order_id"),
                "outcome": "CANCELLED",
                "reason": reason,
                "filledContracts": str(leg_row.get("filled_contracts") or 0),
                "contracts": str(leg_row.get("contracts")),
            },
            reason=reason,
        )
        counts["legs_residual_cancelled"] = (
            counts.get("legs_residual_cancelled", 0) + 1
        )
        conn.commit()
        return True


def _maybe_self_heal_cancel_latch(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    counts: dict[str, int],
) -> bool:
    """闩锁自愈：闩锁非空且无在途平仓单 -> 清闩锁并写 cancel_latch_cleared。"""
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None or protection.get("cancel_requested_at") is None:
        return False
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if fresh.get("cancel_requested_at") is None:
            conn.commit()
            return False
        in_flight = _close_order_in_flight_cur(cur, fresh)
        if not should_clear_cancel_latch(
            fresh, has_in_flight_close_order=in_flight
        ):
            conn.commit()
            return False
        _update_protection_row(cur, protection_id, cancel_requested_at=None)
        _insert_event(
            cur,
            protection_id,
            None,
            "cancel_latch_cleared",
            {"reason": "NO_IN_FLIGHT_CLOSE_ORDER"},
        )
        counts["cancel_latch_cleared"] = counts.get("cancel_latch_cleared", 0) + 1
        conn.commit()
        return True


def _transition_attached_to_attaching_if_missing(
    conn: Any, protection_id: int, *, counts: dict[str, int]
) -> bool:
    """ATTACHED 但所需腿均无有效 OPEN（且无在途腿）时回到 ATTACHING 重挂。"""
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None or str(protection["status"]).upper() != "ATTACHED":
        return False
    if protection.get("cancel_requested_at") is not None:
        return False
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if str(fresh["status"]).upper() != "ATTACHED":
            conn.commit()
            return False
        if fresh.get("cancel_requested_at") is not None:
            conn.commit()
            return False
        cur.execute(
            "SELECT * FROM protection_legs WHERE protection_id = %s ORDER BY id",
            (protection_id,),
        )
        legs = [dict(r) for r in cur.fetchall()]
        can_reattach = False
        for leg_type, _price in _required_legs(fresh):
            type_legs = [l for l in legs if l["leg_type"] == leg_type]
            if not type_legs:
                can_reattach = True
                continue
            latest = max(type_legs, key=lambda l: int(l["attempt_no"]))
            if str(latest["status"]).upper() == "OPEN":
                continue
            if str(latest["status"]).upper() in _ACTIVE_LEG_STATUSES:
                conn.commit()
                return False
            can_reattach = True
        if not can_reattach:
            conn.commit()
            return False
        _update_protection_row(cur, protection_id, status="ATTACHING")
        _insert_event(
            cur,
            protection_id,
            None,
            "attach_started",
            {"retry": False, "reason": "REATTACH_MISSING_LEGS"},
        )
        counts["attach_started"] = counts.get("attach_started", 0) + 1
        conn.commit()
        return True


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
    """终态收敛清理：覆盖全部非终态腿，不跳 TRIGGERED/UNKNOWN。

    PENDING -> CANCELLED（本地）；OPEN -> 撤单并确认；CANCEL_PENDING 转
    CANCEL_UNKNOWN 后按证据口径；TRIGGERED -> 撤残余并确认（已入账成交保留）。
    SUBMITTING/UNKNOWN/CANCEL_UNKNOWN 只能经证据口径或 Java 人工确认收敛，
    此处不假收敛。
    """
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return
    inst_id = str(protection["inst_id"])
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
        elif status == "CANCEL_PENDING":
            _convert_cancel_pending_to_unknown(
                conn, protection_id, leg_id, now, counts
            )
        elif status == "SUBMITTING":
            # 终态保护不应残留 SUBMITTING；转 UNKNOWN 交由证据口径处理，绝不假收敛。
            _convert_submitting_to_unknown(
                conn, protection_id, leg_id, now, counts
            )
        elif status == "TRIGGERED":
            if not real_execution.send_allowed():
                counts["writes_blocked"] += 1
                continue
            fresh_leg = _load_leg(conn, leg_id)
            conn.commit()
            if fresh_leg is None or str(fresh_leg["status"]).upper() != "TRIGGERED":
                continue
            outcome = _attempt_cancel_triggered_residual(client, inst_id, fresh_leg)
            if outcome == "CANCELLED":
                _finalize_residual_cancelled(
                    conn,
                    protection_id,
                    leg_id,
                    now=now,
                    counts=counts,
                    reason="TERMINAL_CLEANUP",
                )
            # FILLED / UNRESOLVED：不能凭空置终态；保持非终态待证据/人工
        # SUBMITTING / UNKNOWN / CANCEL_UNKNOWN：保持未决，不做假收敛


def _emit_manual_review_naked_alert(
    conn: Any,
    protection_id: int,
    *,
    reason: str,
    detail: dict[str, Any] | None,
    now: datetime,
    counts: dict[str, int],
    force: bool = False,
) -> bool:
    """MANUAL_REVIEW 裸仓告警（节流；``force`` 时强制写一次）。"""
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if str(fresh["status"]).upper() != "MANUAL_REVIEW":
            conn.commit()
            return False
        last = _as_utc(fresh.get("last_naked_alert_at"))
        alert_sec = naked_alert_sec()
        due = force or last is None or (
            (now - last).total_seconds() >= alert_sec and now > last
        )
        if not due:
            if fresh.get("naked_since") is None:
                _update_protection_row(cur, protection_id, naked_since=now)
            conn.commit()
            return False
        cur.execute(
            """
            UPDATE position_protections
            SET naked_since = COALESCE(naked_since, %s),
                last_naked_alert_at = %s,
                updated_at = NOW()
            WHERE id = %s
            """,
            (now, now, int(protection_id)),
        )
        payload: dict[str, Any] = {"reason": reason}
        if detail:
            for key, value in detail.items():
                if value is not None:
                    payload[key] = value
        _insert_event(cur, protection_id, None, "naked_alert", payload)
        counts["naked_alerts"] += 1
        conn.commit()
        return True


def _reopen_closed_to_manual_review(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    counts: dict[str, int],
    error: str,
    outcome: str,
    event_detail: dict[str, Any],
    reason: str,
    cycle_token: int | None = None,
) -> bool:
    """F-69：历史 CLOSED/VOIDED 显式重开 MANUAL_REVIEW（不清裸仓告警字段）。"""
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return False
    observed = str(protection["status"]).upper()
    if observed not in ("CLOSED", "VOIDED"):
        return False
    changed = _set_manual_review(
        conn,
        protection_id,
        now=now,
        error=error,
        detail=reason,
        counts=counts,
        event_type="leg_reconciled",
        event_detail={
            "error": error,
            "outcome": outcome,
            "previousStatus": observed,
            "reopenedFrom": observed,
            "closedAt": str(protection.get("closed_at")),
            **event_detail,
        },
        observed_status=observed,
        allow_reopen_from_closed=True,
        clear_closed_at=True,
        cycle_token=cycle_token,
    )
    if not changed:
        return False
    _emit_manual_review_naked_alert(
        conn,
        protection_id,
        reason=error,
        detail={
            "previousStatus": observed,
            "reopenedFrom": observed,
            "legIds": event_detail.get("legIds"),
            "blockers": event_detail.get("blockers"),
            "fillsBooked": event_detail.get("fillsBooked"),
            "positionQuantity": event_detail.get("positionQuantity"),
        },
        now=now,
        counts=counts,
    )
    return True


def _escalate_terminal_unresolved_legs(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    counts: dict[str, int],
    cycle_token: int | None = None,
) -> bool:
    """F-53/F-69：CLOSED/VOIDED 若仍残留非终态腿，显式重开 MANUAL_REVIEW 并告警。"""
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None or str(protection["status"]).upper() not in (
        "CLOSED",
        "VOIDED",
    ):
        return False
    legs = _load_legs(conn, protection_id)
    conn.commit()
    blockers = [
        l
        for l in legs
        if str(l["status"]).upper() not in _TERMINAL_LEG_STATUSES
    ]
    if not blockers:
        return False
    statuses = sorted({str(l["status"]).upper() for l in blockers})
    leg_ids = [int(l["id"]) for l in blockers]
    reason = (
        f"stale {protection['status']} has unresolved legs "
        f"statuses={statuses} ids={leg_ids}"
    )
    return _reopen_closed_to_manual_review(
        conn,
        protection_id,
        now=now,
        counts=counts,
        error="TERMINAL_LEGS_UNRESOLVED",
        outcome="terminal_legs_unresolved",
        event_detail={
            "blockers": statuses,
            "legIds": leg_ids,
            "fillsBooked": 0,
            "legStatuses": {
                str(l["id"]): str(l["status"]) for l in legs
            },
        },
        reason=reason,
        cycle_token=cycle_token,
    )


def _handle_terminal_protection(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
    cycle_token: int | None = None,
) -> None:
    """F-69/F-82/R31 F-93：历史 CLOSED/VOIDED 分支（含零持仓统一分派）。

    先对 TRIGGERED/OPEN 腿做监控、成交入账与终态收敛，再按结果处理：
    - 仍有非终态腿 -> 显式重开 MANUAL_REVIEW（TERMINAL_LEGS_UNRESOLVED），
      不静默撤活腿、不清裸仓告警字段；
    - 监控期间发现成交/超卖 -> ``_book_collected_fills`` 按终态显式重开
      MANUAL_REVIEW（OVERSELL_DETECTED）+ 告警；
    - 腿全终态且持仓 > 0 -> 同任务同标的同方向无其它非终态保护行时重开
      MANUAL_REVIEW（CLOSED_WITH_OPEN_POSITION）+ 裸仓告警；存在其它非终态
      保护行时保持 CLOSED 不误报；
    - 监控期间成交把持仓归零且腿全终态 -> 正常收敛，清裸仓告警字段。
    """
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return
    prior_status = str(protection["status"]).upper()
    if prior_status not in ("CLOSED", "VOIDED"):
        return
    fills_before = int(counts.get("fills_booked", 0))
    _monitor_legs(
        conn,
        protection,
        now=now,
        client=client,
        counts=counts,
        cycle_token=cycle_token,
    )
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return
    if str(protection["status"]).upper() not in ("CLOSED", "VOIDED"):
        return
    legs = _load_legs(conn, protection_id)
    positions = _task_positions(conn, protection)
    conn.commit()
    pos_qty = sum(
        (Decimal(str(row["quantity"])) for row in positions), Decimal("0")
    )
    fills_delta = int(counts.get("fills_booked", 0)) - fills_before
    leg_statuses = {str(l["id"]): str(l["status"]) for l in legs}
    blockers = [
        l
        for l in legs
        if str(l["status"]).upper() not in _TERMINAL_LEG_STATUSES
    ]
    if blockers:
        blocker_statuses = sorted({str(l["status"]).upper() for l in blockers})
        leg_ids = [int(l["id"]) for l in blockers]
        reason = (
            f"stale {prior_status} positionQty={pos_qty} has unresolved legs "
            f"statuses={blocker_statuses} ids={leg_ids} fillsBooked={fills_delta}"
        )
        _reopen_closed_to_manual_review(
            conn,
            protection_id,
            now=now,
            counts=counts,
            error="TERMINAL_LEGS_UNRESOLVED",
            outcome="terminal_legs_unresolved",
            event_detail={
                "blockers": blocker_statuses,
                "legIds": leg_ids,
                "fillsBooked": fills_delta,
                "positionQuantity": str(pos_qty),
                "legStatuses": leg_statuses,
            },
            reason=reason,
            cycle_token=cycle_token,
        )
        return
    if pos_qty <= 0:
        _clear_naked(conn, protection, now)
        return
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, status FROM position_protections
            WHERE trade_task_id = %s
              AND instrument_id = %s
              AND UPPER(direction) = %s
              AND id <> %s
              AND status NOT IN ('CLOSED', 'VOIDED')
            ORDER BY id DESC
            LIMIT 1
            """,
            (
                protection["trade_task_id"],
                protection["instrument_id"],
                str(protection["direction"]).upper(),
                int(protection_id),
            ),
        )
        other = cur.fetchone()
    conn.commit()
    if other is not None:
        if isinstance(other, dict):
            other_id, other_status = other.get("id"), other.get("status")
        else:
            other_id, other_status = other[0], other[1]
        logger.debug(
            "protection %s stale %s with position %s left CLOSED: "
            "other active protection id=%s status=%s",
            protection_id,
            prior_status,
            pos_qty,
            other_id,
            other_status,
        )
        return
    leg_ids = [int(l["id"]) for l in legs]
    reason = (
        f"stale {prior_status} has open position qty={pos_qty} "
        f"without active protection legs={leg_ids} fillsBooked={fills_delta}"
    )
    _reopen_closed_to_manual_review(
        conn,
        protection_id,
        now=now,
        counts=counts,
        error="CLOSED_WITH_OPEN_POSITION",
        outcome="closed_with_open_position",
        event_detail={
            "blockers": [],
            "legIds": leg_ids,
            "fillsBooked": fills_delta,
            "positionQuantity": str(pos_qty),
            "legStatuses": leg_statuses,
        },
        reason=reason,
        cycle_token=cycle_token,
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
    cycle_token: int | None = None,
) -> None:
    if not real_execution.send_allowed():
        counts["writes_blocked"] += 1
        return
    # R31 F-84 / R32 F-94：在调用开头取快照，后续 _set_manual_review 显式回传
    # 该状态与当前扫描周期令牌，防止并发 REARM 置 ATTACHING 后被旧周期写回覆盖；
    # 同周期合法 ATTACHING 失败升级由锁内令牌校验放行。
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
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
            observed_status=protection["status"],
            cycle_token=cycle_token,
        )
        return
    for leg_type, trigger_price in _required_legs(protection):
        protection = _load_protection(conn, protection_id)
        conn.commit()
        if protection is None:
            return
        if (
            protection.get("cancel_requested_at") is not None
            and _has_in_flight_close_order(conn, protection)
        ):
            # 闩锁仅在确有在途平仓单时阻止挂腿；陈旧闩锁由自愈清除。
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
                observed_status=protection["status"],
                cycle_token=cycle_token,
            )
            return
        base_quantity = Decimal(desired_contracts) * contract_value
        new_leg_id: int | None = None
        with _locked_protection(conn, protection_id) as (cur, fresh):
            if str(fresh["status"]).upper() not in ("ATTACHING", "RETRY_WAIT"):
                conn.commit()
                return
            if (
                fresh.get("cancel_requested_at") is not None
                and _close_order_in_flight_cur(cur, fresh)
            ):
                conn.commit()
                return
            # R29 F-47：同一保护同一腿类型已有非终态腿时不得创建新代次。
            active = _active_leg_for_type_cur(cur, protection_id, leg_type)
            if active is not None:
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
    cycle_token: int | None = None,
) -> bool:
    if desired_contracts is None:
        return False
    status = str(protection["status"]).upper()
    if status not in ("ATTACHING", "ATTACHED", "RETRY_WAIT"):
        return False
    if (
        protection.get("cancel_requested_at") is not None
        and _has_in_flight_close_order(conn, protection)
    ):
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
        if (
            fresh.get("cancel_requested_at") is not None
            and _close_order_in_flight_cur(cur, fresh)
        ):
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
                leg_id=int(leg["id"]),
                observed_status=protection["status"],
                cycle_token=cycle_token,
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


def _cancel_oversized_legs_in_review(
    conn: Any,
    protection_id: int,
    legs: list[dict[str, Any]],
    desired_contracts: int,
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
    cycle_token: int | None = None,
) -> None:
    """F-49/R29 返工 3：MANUAL_REVIEW/ALERT_ONLY 下只缩不放，撤超大 OPEN 腿。

    这些异常状态下不自动创建新腿；若撤单结果未知则升级 MANUAL_REVIEW 并
    记录 OVERSIZED_CANCEL_UNKNOWN，由人工处置。
    """
    # R31 F-84：撤单 HTTP 窗口前记录调用开头快照状态，窗口期间并发 REARM
    # 置 ATTACHING 时由 _set_manual_review 守卫拒绝旧快照写回。
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return
    observed_status = str(protection["status"]).upper()
    desired = Decimal(desired_contracts)
    oversized: list[tuple[dict[str, Any], Decimal]] = []
    for leg in legs:
        if str(leg.get("status") or "").upper() != "OPEN":
            continue
        try:
            leg_contracts = Decimal(str(leg.get("contracts")))
        except (InvalidOperation, ValueError):
            continue
        if leg_contracts > desired:
            oversized.append((leg, leg_contracts))
    for leg, leg_contracts in oversized:
        leg_id = int(leg["id"])
        leg_contracts_text = deepcoin.decimal_string(leg_contracts)
        desired_contracts_text = str(int(desired_contracts))
        extra_detail = {
            "legId": leg_id,
            "legContracts": leg_contracts_text,
            "desiredContracts": desired_contracts_text,
        }
        outcome = _cancel_leg(
            conn,
            protection_id,
            leg_id,
            now=now,
            client=client,
            counts=counts,
            reason="OVERSIZED",
            extra_event_detail=extra_detail,
        )
        if outcome == "CANCEL_UNKNOWN":
            _set_manual_review(
                conn,
                protection_id,
                now=now,
                error="OVERSIZED_CANCEL_UNKNOWN",
                detail=(
                    f"legId={leg_id} legContracts={leg_contracts_text} "
                    f"desiredContracts={desired_contracts_text} cancel unknown"
                ),
                counts=counts,
                event_type="leg_reconciled",
                event_detail={
                    "outcome": "oversized_cancel_unknown",
                    **extra_detail,
                },
                leg_id=leg_id,
                observed_status=observed_status,
                cycle_token=cycle_token,
            )
            return
        if outcome is None:
            return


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
    cycle_token: int | None = None,
) -> None:
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return
    terminal_status = str(protection["status"]).upper()
    terminal_reopen = terminal_status in ("CLOSED", "VOIDED")
    terminal_detail: dict[str, Any] = {}
    if terminal_reopen:
        terminal_detail = {
            "previousStatus": terminal_status,
            "reopenedFrom": terminal_status,
            "closedAt": str(protection.get("closed_at")),
        }

    def _escalate_fill(
        *,
        error: str,
        detail_text: str,
        event_type: str,
        event_detail: dict[str, Any],
        leg_id: int,
        alert_detail: dict[str, Any] | None = None,
    ) -> None:
        payload = dict(event_detail)
        payload.update(terminal_detail)
        changed = _set_manual_review(
            conn,
            protection_id,
            now=now,
            error=error,
            detail=detail_text,
            counts=counts,
            event_type=event_type,
            event_detail=payload,
            leg_id=leg_id,
            observed_status=protection["status"],
            allow_reopen_from_closed=terminal_reopen,
            clear_closed_at=terminal_reopen,
            cycle_token=cycle_token,
        )
        if terminal_reopen and changed:
            alert_payload: dict[str, Any] = {
                "previousStatus": terminal_status,
                "reopenedFrom": terminal_status,
                "legId": leg_id,
            }
            if alert_detail:
                alert_payload.update(alert_detail)
            _emit_manual_review_naked_alert(
                conn,
                protection_id,
                reason=error,
                detail=alert_payload,
                now=now,
                counts=counts,
            )

    leg_order = sorted(triggered_ids)
    for leg_id in leg_order:
        fills = fills_by_leg.get(leg_id) or []
        if not fills:
            continue
        for fill in fills:
            trade_id = str(fill.get("tradeId") or "") if isinstance(fill, dict) else ""
            if trade_id:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT 1 FROM fills
                        WHERE venue = 'DEEPCOIN' AND venue_trade_id = %s
                        LIMIT 1
                        """,
                        (trade_id,),
                    )
                    already = cur.fetchone() is not None
                conn.commit()
                if already:
                    counts["fills_duplicate"] += 1
                    continue
            fill_qty = _fill_qty(fill)
            if fill_qty > 0:
                remaining_base = _task_position_qty(conn, protection)
                conn.commit()
                contract_value = _protection_contract_value(conn, protection)
                remaining_contracts = (
                    max(remaining_base, Decimal("0")) / contract_value
                    if contract_value is not None
                    else None
                )
                if remaining_contracts is None:
                    bookable, excess = fill_qty, Decimal("0")
                else:
                    bookable, excess = bookable_fill_qty(
                        fill_qty, remaining_contracts
                    )
                if excess > 0:
                    remaining_text = str(
                        remaining_contracts
                        if remaining_contracts is not None
                        else Decimal("0")
                    )
                    detail = {
                        "legId": leg_id,
                        "tradeId": trade_id,
                        "ordId": (
                            str(fill.get("ordId") or "")
                            if isinstance(fill, dict)
                            else ""
                        ),
                        "fillQty": str(fill_qty),
                        "positionRemaining": remaining_text,
                        "excess": str(excess),
                        "bookable": str(bookable),
                    }
                    if trade_id:
                        with conn.cursor() as cur:
                            cur.execute(
                                """
                                SELECT 1 FROM protection_events
                                WHERE protection_id = %s
                                  AND event_type = 'oversell_detected'
                                  AND detail->>'tradeId' = %s
                                LIMIT 1
                                """,
                                (protection_id, trade_id),
                            )
                            already_flagged = cur.fetchone() is not None
                        conn.commit()
                        if already_flagged:
                            return
                    _escalate_fill(
                        error="OVERSELL_DETECTED",
                        detail_text=(
                            f"legId={leg_id} tradeId={trade_id} "
                            f"fillQty={fill_qty} remaining={remaining_text} "
                            f"excess={excess}"
                        ),
                        event_type="oversell_detected",
                        event_detail=detail,
                        leg_id=leg_id,
                        alert_detail={
                            "tradeId": trade_id,
                            "fillQty": str(fill_qty),
                            "positionRemaining": remaining_text,
                            "excess": str(excess),
                        },
                    )
                    counts["oversell_detected"] += 1
                    return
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
            if result == "HELD" and error_code in (
                "OVERCLOSE",
                "POSITION_MISSING",
                "OVERFILL",
            ):
                remaining_base = _task_position_qty(conn, protection)
                conn.commit()
                contract_value = _protection_contract_value(conn, protection)
                remaining_text = str(
                    max(remaining_base, Decimal("0")) / contract_value
                    if contract_value is not None
                    else Decimal("0")
                )
                _escalate_fill(
                    error="OVERSELL_DETECTED",
                    detail_text=f"legId={leg_id} tradeId={trade_id} code={error_code}",
                    event_type="oversell_detected",
                    event_detail={
                        "legId": leg_id,
                        "tradeId": trade_id,
                        "code": error_code,
                        "fillQty": str(fill_qty),
                        "positionRemaining": remaining_text,
                        "excess": str(fill_qty),
                        "detail": str(leg.get("last_error") or "") if leg else "",
                    },
                    leg_id=leg_id,
                    alert_detail={
                        "tradeId": trade_id,
                        "code": error_code,
                        "fillQty": str(fill_qty),
                        "positionRemaining": remaining_text,
                        "excess": str(fill_qty),
                    },
                )
                counts["oversell_detected"] += 1
                return
            fill_error = (
                "FILL_BOOKING_FAILED" if result == "HELD" else "FILL_CONFLICT"
            )
            _escalate_fill(
                error=fill_error,
                detail_text=(
                    f"legId={leg_id} tradeId={trade_id} result={result} "
                    f"code={error_code}"
                ),
                event_type="leg_reconciled",
                event_detail={
                    "outcome": "fill_held" if result == "HELD" else "fill_conflict",
                    "legId": leg_id,
                    "tradeId": trade_id,
                    "code": error_code,
                },
                leg_id=leg_id,
                alert_detail={
                    "tradeId": trade_id,
                    "code": error_code,
                    "fillQty": str(fill_qty),
                    "result": result,
                },
            )
            return


def _monitor_legs(
    conn: Any,
    protection: dict[str, Any],
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
    cycle_token: int | None = None,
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
    fills_known: set[int] = set()

    for leg in monitorable:
        leg_id = int(leg["id"])
        status = str(leg["status"]).upper()
        if status == "TRIGGERED":
            triggered_ids.add(leg_id)
            fills = _fetch_fills(client, inst_id, leg)
            if fills is not None:
                fills_by_leg[leg_id] = fills
                fills_known.add(leg_id)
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
            fills_known.add(leg_id)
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
                fills_known.add(leg_id)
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
                fills_known.add(leg_id)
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
                        fills_known.add(leg_id)

    # F-49：任一腿出现成交（含部分）或已触发后，撤该触发腿自身残余委托并
    # 在撤单后刷新成交，避免残余继续成交造成超卖。
    legs_after = _load_legs(conn, protection_id)
    conn.commit()
    residual_outcomes: dict[int, str] = {}
    leg_map = {int(l["id"]): l for l in legs_after}
    for leg_id in sorted(triggered_ids):
        leg = leg_map.get(leg_id)
        if leg is None or str(leg["status"]).upper() != "TRIGGERED":
            continue
        if not real_execution.send_allowed():
            counts["writes_blocked"] += 1
            continue
        if not leg.get("venue_order_id"):
            continue
        if leg_id not in fills_known:
            # 成交查询失败/超时：无法判断残余量，保持 TRIGGERED 待证据
            continue
        known_fills = fills_by_leg.get(leg_id) or []
        known_qty = sum(
            (_fill_qty(f) for f in known_fills), Decimal("0")
        )
        contracts_total = Decimal(str(leg["contracts"]))
        if known_qty < contracts_total:
            outcome = _attempt_cancel_triggered_residual(client, inst_id, leg)
            if outcome != "UNRESOLVED":
                fresh_fills = _fetch_fills(client, inst_id, leg)
                if fresh_fills is None:
                    outcome = "UNRESOLVED"
                else:
                    fills_by_leg[leg_id] = _merge_fills(
                        fills_by_leg.get(leg_id) or [], fresh_fills
                    )
                    fills_known.add(leg_id)
            residual_outcomes[leg_id] = outcome
        else:
            residual_outcomes[leg_id] = "FILLED"

    _book_collected_fills(
        conn,
        protection_id,
        triggered_ids=triggered_ids,
        fills_by_leg=fills_by_leg,
        now=now,
        counts=counts,
        cycle_token=cycle_token,
    )

    protection_after = _load_protection(conn, protection_id)
    conn.commit()
    if protection_after is None:
        return
    if str(protection_after["status"]).upper() == "MANUAL_REVIEW":
        return
    for leg_id, outcome in residual_outcomes.items():
        if outcome != "CANCELLED":
            continue
        leg_after = _load_leg(conn, leg_id)
        conn.commit()
        if (
            leg_after is not None
            and str(leg_after["status"]).upper() == "TRIGGERED"
        ):
            _finalize_residual_cancelled(
                conn,
                protection_id,
                leg_id,
                now=now,
                counts=counts,
                reason="RESIDUAL_CANCELLED_AFTER_FILL",
            )


# ---------------------------------------------------------------------------
# 兜底（FULL_CLOSE 内部动作）与 ALERT_ONLY
# ---------------------------------------------------------------------------


def _prepare_legs_for_fallback(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
) -> bool:
    """进入自动兜底前：撤全部活腿并确认终态（R29 C3/F-48）。"""
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return False
    inst_id = str(protection["inst_id"])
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
                reason="FALLBACK_PREP",
            )
        elif status == "OPEN":
            _cancel_leg(
                conn,
                protection_id,
                leg_id,
                now=now,
                client=client,
                counts=counts,
                reason="FALLBACK_PREP",
            )
        elif status == "TRIGGERED":
            if not real_execution.send_allowed():
                counts["writes_blocked"] += 1
                continue
            fresh_leg = _load_leg(conn, leg_id)
            conn.commit()
            if fresh_leg is None or str(fresh_leg["status"]).upper() != "TRIGGERED":
                continue
            outcome = _attempt_cancel_triggered_residual(client, inst_id, fresh_leg)
            if outcome == "CANCELLED":
                _finalize_residual_cancelled(
                    conn,
                    protection_id,
                    leg_id,
                    now=now,
                    counts=counts,
                    reason="FALLBACK_PREP",
                )
        elif status in ("UNKNOWN", "CANCEL_UNKNOWN"):
            _check_unknown_timeout(
                conn, protection_id, leg, now=now, counts=counts, kind=status
            )
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return False
    if str(protection["status"]).upper() != "RETRY_EXHAUSTED":
        return False
    legs = _load_legs(conn, protection_id)
    conn.commit()
    if not _legs_all_terminal(legs):
        return False
    return True


def _handle_retry_exhausted(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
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
    if not protection_auto_fallback_armed():
        with _locked_protection(conn, protection_id) as (cur, fresh):
            if str(fresh["status"]).upper() != "RETRY_EXHAUSTED":
                conn.commit()
                return
            _update_protection_row(
                cur,
                protection_id,
                status="MANUAL_REVIEW",
                last_error="RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED",
                last_detail=(
                    "auto FULL_CLOSE disabled by "
                    f"{AUTO_FALLBACK_ARMED_ENV_VAR}; manual fallback/REARM required"
                ),
                last_naked_alert_at=now,
            )
            _insert_event(
                cur,
                protection_id,
                None,
                "fallback_disabled",
                {
                    "reason": str(fresh.get("last_error") or "RETRY_EXHAUSTED"),
                    "switch": AUTO_FALLBACK_ARMED_ENV_VAR,
                    "armed": False,
                },
            )
            _insert_event(
                cur,
                protection_id,
                None,
                "naked_alert",
                {
                    "reason": "RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED",
                    "switch": AUTO_FALLBACK_ARMED_ENV_VAR,
                    "armed": False,
                    "code": "RETRY_EXHAUSTED_AUTO_FALLBACK_DISABLED",
                },
                reason="auto FULL_CLOSE disabled; position unprotected",
            )
            counts["fallback_disabled"] = counts.get("fallback_disabled", 0) + 1
            counts["manual_review"] += 1
            counts["naked_alerts"] += 1
            conn.commit()
        return
    if not _prepare_legs_for_fallback(
        conn, protection_id, now=now, client=client, counts=counts
    ):
        return
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if str(fresh["status"]).upper() != "RETRY_EXHAUSTED":
            conn.commit()
            return
        cur.execute(
            "SELECT * FROM protection_legs WHERE protection_id = %s",
            (protection_id,),
        )
        legs = [dict(r) for r in cur.fetchall()]
        if not _legs_all_terminal(legs):
            conn.commit()
            return
        reason = str(fresh.get("last_error") or "RETRY_EXHAUSTED")
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM protection_actions
            WHERE protection_id = %s
              AND action = 'FALLBACK_CLOSE'
              AND actor = 'SYSTEM'
            """,
            (protection_id,),
        )
        cycle = int(cur.fetchone()["n"]) + 1
        idempotency_key = auto_fallback_idempotency_key(cycle)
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
            RETURNING id
            """,
            (
                str(uuid.uuid4()),
                protection_id,
                reason[:500],
                idempotency_key,
                str(fresh["status"]),
            ),
        )
        action_id = int(cur.fetchone()["id"])
        _update_protection_row(
            cur,
            protection_id,
            status="FALLBACK_CLOSE",
            fallback_requested_at=(fresh.get("fallback_requested_at") or now),
        )
        _insert_event(
            cur,
            protection_id,
            None,
            "fallback_requested",
            {
                "actionId": action_id,
                "idempotencyKey": idempotency_key,
                "reason": reason,
                "actor": "SYSTEM",
            },
        )
        counts["fallback_requested"] += 1
        conn.commit()


def _fallback_result_payload(
    outcome: admission_api.ProtectionActionOutcome,
    *,
    applied: bool,
    attempts: int,
) -> dict[str, Any]:
    return {
        "applied": applied,
        "code": outcome.code,
        "retryable": bool(outcome.retryable),
        "statusBefore": outcome.status_before,
        "statusAfter": outcome.status_after,
        "orderPublicId": outcome.order_public_id,
        "attempts": attempts,
        "response": outcome.raw,
    }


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
              AND actor = 'SYSTEM'
            ORDER BY id DESC
            LIMIT 1
            """,
            (protection_id,),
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
    idempotency_key = str(action.get("idempotency_key") or "")
    try:
        outcome = admission_api.request_protection_action(
            str(protection["public_id"]),
            "FALLBACK_CLOSE",
            reason=str(action.get("reason") or "AUTO_FALLBACK"),
            idempotency_key=idempotency_key,
        )
    except Exception as ex:  # noqa: BLE001 - 防御性分类（与 5xx 同类语义）
        outcome = admission_api.protection_action_outcome_from_exception(ex)

    # (1)/(2) 不可用（网络/超时/5xx）或 200+retryable=true：动作保持 PENDING 退避；
    # F-77 冲突型连续达到上限时升级 FAILED + MANUAL_REVIEW + 告警。
    if outcome.unavailable or (
        outcome.is_contract_response and not outcome.applied and outcome.retryable
    ):
        attempts += 1
        retry_kind = (
            classify_fallback_retry_code(outcome.code)
            if (outcome.is_contract_response and outcome.retryable)
            else "other"
        )
        consecutive_conflicts = int(meta.get("consecutiveConflicts") or 0)
        if retry_kind == "conflict":
            consecutive_conflicts += 1
        elif retry_kind == "wait":
            consecutive_conflicts = 0
        conflict_limit = fallback_conflict_limit()
        if retry_kind == "conflict" and consecutive_conflicts >= conflict_limit:
            last_code = (
                outcome.code or outcome.unavailable_reason or "UNKNOWN"
            )
            exhausted_meta = {
                "attempts": attempts,
                "consecutiveConflicts": consecutive_conflicts,
                "lastError": outcome.unavailable_reason,
                "lastCode": outcome.code,
                "lastRetryable": bool(outcome.retryable),
                "conflictLimit": conflict_limit,
                "updatedAt": now.isoformat(),
            }
            with _locked_protection(conn, protection_id) as (cur, fresh):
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
                            error_code = %s,
                            result = %s::jsonb
                        WHERE id = %s
                        """,
                        (
                            "RETRYABLE_CONFLICT_LIMIT",
                            json.dumps(
                                exhausted_meta, ensure_ascii=False, default=str
                            ),
                            action["id"],
                        ),
                    )
                fresh_status = str(fresh["status"]).upper()
                if fresh_status == "FALLBACK_CLOSE":
                    _update_protection_row(
                        cur,
                        protection_id,
                        status="MANUAL_REVIEW",
                        last_error="FALLBACK_RETRY_LIMIT",
                        last_detail=(
                            f"consecutiveConflicts={consecutive_conflicts} "
                            f"limit={conflict_limit} lastCode={last_code}"
                        )[:4000],
                        naked_since=fresh.get("naked_since") or now,
                        last_naked_alert_at=now,
                    )
                    counts["manual_review"] += 1
                _insert_event(
                    cur,
                    protection_id,
                    None,
                    "fallback_retry_exhausted",
                    {
                        "actionId": int(action["id"]),
                        "idempotencyKey": idempotency_key,
                        "code": outcome.code,
                        "lastCode": last_code,
                        "attempts": attempts,
                        "consecutiveConflicts": consecutive_conflicts,
                        "limit": conflict_limit,
                        "lastRetryable": bool(outcome.retryable),
                    },
                    reason=f"conflict retry limit reached: {last_code}",
                )
                _insert_event(
                    cur,
                    protection_id,
                    None,
                    "naked_alert",
                    {
                        "reason": "FALLBACK_RETRY_LIMIT",
                        "actionId": int(action["id"]),
                        "idempotencyKey": idempotency_key,
                        "code": outcome.code,
                        "attempts": attempts,
                        "consecutiveConflicts": consecutive_conflicts,
                        "limit": conflict_limit,
                    },
                )
                counts["fallback_retry_exhausted"] = (
                    counts.get("fallback_retry_exhausted", 0) + 1
                )
                counts["naked_alerts"] += 1
                conn.commit()
            return
        backoff = retry_backoff_seconds()
        retry_after_sec = getattr(outcome, "retry_after_sec", None)
        if retry_after_sec is not None:
            delay = max(float(retry_after_sec), 0.0)
        else:
            delay = (
                backoff[min(attempts - 1, len(backoff) - 1)]
                if backoff
                else 0.0
            )
        next_retry = now + timedelta(seconds=delay)
        retry_event_key = json.dumps(
            [outcome.code, outcome.unavailable_reason], ensure_ascii=False
        )
        last_event_at = _as_utc(meta.get("lastRetryEventAt"))
        last_event_key = meta.get("lastRetryEventKey")
        throttle_sec = naked_alert_sec()
        emit_retry_event = (
            attempts == 1
            or last_event_at is None
            or str(last_event_key or "") != retry_event_key
            or (now - last_event_at).total_seconds() > throttle_sec
        )
        if emit_retry_event:
            last_event_at = now
            last_event_key = retry_event_key
        meta_new = {
            "attempts": attempts,
            "consecutiveConflicts": consecutive_conflicts,
            "nextRetryAt": next_retry.isoformat(),
            "lastError": outcome.unavailable_reason,
            "lastCode": outcome.code,
            "lastRetryable": bool(outcome.retryable),
            "retryAfterSec": retry_after_sec,
            "updatedAt": now.isoformat(),
            "lastRetryEventAt": (
                last_event_at.isoformat() if last_event_at is not None else None
            ),
            "lastRetryEventKey": last_event_key,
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
                    SET result = %s::jsonb,
                        error_code = %s
                    WHERE id = %s
                    """,
                    (
                        json.dumps(meta_new, ensure_ascii=False),
                        (outcome.code or outcome.unavailable_reason or "")[:64]
                        or None,
                        action["id"],
                    ),
                )
                if emit_retry_event:
                    _insert_event(
                        cur,
                        protection_id,
                        None,
                        "fallback_retry_scheduled",
                        {
                            "actionId": int(action["id"]),
                            "idempotencyKey": idempotency_key,
                            "attempts": attempts,
                            "nextRetryAt": next_retry.isoformat(),
                            "code": outcome.code,
                            "retryable": bool(outcome.retryable),
                            "unavailable": outcome.unavailable,
                            "reason": outcome.unavailable_reason or outcome.code,
                            "consecutiveConflicts": consecutive_conflicts,
                        },
                        reason=(outcome.unavailable_reason or outcome.code),
                    )
                    counts["fallback_retry_scheduled"] = (
                        counts.get("fallback_retry_scheduled", 0) + 1
                    )
            conn.commit()
        if outcome.unavailable:
            counts["fallback_unavailable"] = (
                counts.get("fallback_unavailable", 0) + 1
            )
            logger.warning(
                "protection %s fallback action unavailable: %s",
                protection_id,
                outcome.unavailable_reason,
            )
        return

    # (4) NO_POSITION / ALREADY_CLOSED：绝不记 APPLIED、绝不发 fallback_filled
    if outcome.is_contract_response and outcome.code in (
        "NO_POSITION",
        "ALREADY_CLOSED",
    ):
        local_pos = _task_position_qty(conn, protection)
        conn.commit()
        result_payload = _fallback_result_payload(
            outcome, applied=False, attempts=attempts + 1
        )
        with _locked_protection(conn, protection_id) as (cur, fresh):
            cur.execute(
                "SELECT id, status FROM protection_actions WHERE id = %s FOR UPDATE",
                (action["id"],),
            )
            arow = cur.fetchone()
            if arow is not None and str(arow["status"]).upper() == "PENDING":
                cur.execute(
                    """
                    UPDATE protection_actions
                    SET status = 'REJECTED',
                        error_code = %s,
                        result = %s::jsonb
                    WHERE id = %s
                    """,
                    (
                        str(outcome.code)[:64],
                        json.dumps(result_payload, ensure_ascii=False, default=str),
                        action["id"],
                    ),
                )
            _insert_event(
                cur,
                protection_id,
                None,
                "fallback_dispatch_outcome",
                {
                    "actionId": int(action["id"]),
                    "idempotencyKey": idempotency_key,
                    "applied": False,
                    "code": outcome.code,
                    "orderPublicId": outcome.order_public_id,
                    "localPosition": str(max(local_pos, Decimal("0"))),
                    "attempts": attempts + 1,
                },
            )
            if local_pos > 0 and str(fresh["status"]).upper() not in (
                "CLOSED",
                "VOIDED",
            ):
                _update_protection_row(
                    cur,
                    protection_id,
                    status="MANUAL_REVIEW",
                    last_error="POSITION_VIEW_MISMATCH",
                    last_detail=(
                        f"code={outcome.code} localPosition={local_pos}"
                    )[:4000],
                )
                if str(fresh["status"]).upper() != "MANUAL_REVIEW":
                    counts["manual_review"] += 1
            conn.commit()
        return

    # (5a) F-56 永久失败（4xx / 200 响应体不合约 / 配置错误）
    if outcome.permanent_failure:
        failure_code = (
            outcome.code
            or (
                f"HTTP_{outcome.http_status}"
                if outcome.http_status is not None
                else "FALLBACK_DISPATCH_FAILED"
            )
        )
        result_payload = _fallback_result_payload(
            outcome, applied=False, attempts=attempts + 1
        )
        with _locked_protection(conn, protection_id) as (cur, fresh):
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
                        error_code = %s,
                        result = %s::jsonb
                    WHERE id = %s
                    """,
                    (
                        str(failure_code)[:64],
                        json.dumps(result_payload, ensure_ascii=False, default=str),
                        action["id"],
                    ),
                )
            if str(fresh["status"]).upper() not in ("CLOSED", "VOIDED"):
                _update_protection_row(
                    cur,
                    protection_id,
                    status="MANUAL_REVIEW",
                    last_error="FALLBACK_REJECTED",
                    last_detail=str(
                        outcome.permanent_failure_reason or failure_code
                    )[:4000],
                )
                if str(fresh["status"]).upper() != "MANUAL_REVIEW":
                    counts["manual_review"] += 1
            _insert_event(
                cur,
                protection_id,
                None,
                "fallback_dispatch_failed",
                {
                    "actionId": int(action["id"]),
                    "idempotencyKey": idempotency_key,
                    "code": failure_code,
                    "reason": outcome.permanent_failure_reason,
                    "httpStatus": outcome.http_status,
                    "attempts": attempts + 1,
                },
                reason=str(outcome.permanent_failure_reason or "")[:500] or None,
            )
            cur.execute(
                """
                UPDATE position_protections
                SET last_naked_alert_at = %s,
                    updated_at = NOW()
                WHERE id = %s
                  AND status NOT IN ('CLOSED', 'VOIDED')
                """,
                (now, protection_id),
            )
            _insert_event(
                cur,
                protection_id,
                None,
                "naked_alert",
                {
                    "reason": "FALLBACK_DISPATCH_FAILED",
                    "code": failure_code,
                    "idempotencyKey": idempotency_key,
                },
            )
            counts["fallback_dispatch_failed"] = (
                counts.get("fallback_dispatch_failed", 0) + 1
            )
            counts["naked_alerts"] += 1
            conn.commit()
        return

    # (5b) 200 + applied=false + retryable=false（明确失败）：Java 已持久化
    # FAILED + MANUAL_REVIEW；Python 只写本地结果事件并幂等确保 MANUAL_REVIEW
    if not outcome.applied:
        result_payload = _fallback_result_payload(
            outcome, applied=False, attempts=attempts + 1
        )
        with _locked_protection(conn, protection_id) as (cur, fresh):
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
                        error_code = %s,
                        result = %s::jsonb
                    WHERE id = %s
                    """,
                    (
                        str(outcome.code or "FALLBACK_REJECTED")[:64],
                        json.dumps(result_payload, ensure_ascii=False, default=str),
                        action["id"],
                    ),
                )
            if str(fresh["status"]).upper() not in ("CLOSED", "VOIDED"):
                _update_protection_row(
                    cur,
                    protection_id,
                    status="MANUAL_REVIEW",
                    last_error="FALLBACK_REJECTED",
                    last_detail=str(
                        outcome.code or outcome.raw or "fallback rejected"
                    )[:4000],
                )
                if str(fresh["status"]).upper() != "MANUAL_REVIEW":
                    counts["manual_review"] += 1
            _insert_event(
                cur,
                protection_id,
                None,
                "fallback_dispatch_outcome",
                {
                    "actionId": int(action["id"]),
                    "idempotencyKey": idempotency_key,
                    "applied": False,
                    "code": outcome.code,
                    "statusBefore": outcome.status_before,
                    "statusAfter": outcome.status_after,
                    "orderPublicId": outcome.order_public_id,
                    "attempts": attempts + 1,
                },
            )
            counts["fallback_failed"] += 1
            conn.commit()
        return

    # (3) applied=true：APPLIED + 按 orderPublicId 回填 fallback_order_id
    applied_result = _fallback_result_payload(
        outcome, applied=True, attempts=attempts + 1
    )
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
                    json.dumps(applied_result, ensure_ascii=False, default=str),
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
            _update_protection_row(cur, protection_id, fallback_order_id=order_id)
        _insert_event(
            cur,
            protection_id,
            None,
            "fallback_dispatch_outcome",
            {
                "actionId": int(action["id"]),
                "idempotencyKey": idempotency_key,
                "applied": True,
                "code": outcome.code,
                "orderPublicId": order_pub,
                "ordersId": order_id,
                "statusBefore": outcome.status_before,
                "statusAfter": outcome.status_after,
                "attempts": attempts + 1,
            },
        )
        conn.commit()
    counts["fallbacks_submitted"] += 1


def _current_cycle_rearm_floor_id(cur: Any, protection_id: int) -> int:
    """当前兜底周期边界：最近一条 APPLIED REARM 动作的 id（无则为 0）。"""
    cur.execute(
        """
        SELECT COALESCE(MAX(id), 0) AS max_id
        FROM protection_actions
        WHERE protection_id = %s
          AND action = 'REARM'
          AND status = 'APPLIED'
        """,
        (int(protection_id),),
    )
    row = cur.fetchone()
    if row is None:
        return 0
    value = row["max_id"] if isinstance(row, dict) else row[0]
    return int(value or 0)


def _current_cycle_applied_fallback_actions(
    conn: Any, protection: dict[str, Any], *, status: str = "APPLIED"
) -> list[dict[str, Any]]:
    """当前周期的 FALLBACK_CLOSE 动作（R30 F-71）。

    当前周期 = ``id`` 大于最近一条 APPLIED REARM 动作的全部动作；并且必须满足
    保护行 ``fallback_requested_at`` 非空、动作 ``created_at >= fallback_requested_at``，
    作为 REARM 动作行缺失时的防御性二次校验。
    """
    with conn.cursor() as cur:
        floor = _current_cycle_rearm_floor_id(cur, int(protection["id"]))
        fallback_at = _as_utc(protection.get("fallback_requested_at"))
        if fallback_at is None:
            conn.commit()
            return []
        cur.execute(
            """
            SELECT * FROM protection_actions
            WHERE protection_id = %s
              AND action = 'FALLBACK_CLOSE'
              AND status = %s
              AND id > %s
              AND created_at >= %s
            ORDER BY id DESC
            """,
            (int(protection["id"]), str(status), floor, fallback_at),
        )
        rows = [dict(row) for row in cur.fetchall()]
    conn.commit()
    return rows


def _resolve_fallback_order_id(
    conn: Any, protection: dict[str, Any]
) -> int | None:
    """解析当前周期兜底全平单 id（不回填旧周期 APPLIED 动作）。"""
    fallback_order_id = protection.get("fallback_order_id")
    if fallback_order_id is not None:
        return int(fallback_order_id)
    actions = _current_cycle_applied_fallback_actions(conn, protection)
    if not actions:
        return None
    result = (
        actions[0].get("result")
        if isinstance(actions[0].get("result"), dict)
        else {}
    )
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


def _current_cycle_fallback_state(
    conn: Any, protection: dict[str, Any]
) -> dict[str, Any] | None:
    """当前周期最新 APPLIED 兜底动作及其绑定订单/意图状态（F-68/F-71 共用）。"""
    actions = _current_cycle_applied_fallback_actions(conn, protection)
    if not actions:
        return None
    action = actions[0]
    action_id = int(action["id"])
    result = action.get("result") if isinstance(action.get("result"), dict) else {}
    order_id: int | None = None
    order_pub = result.get("orderPublicId")
    if order_pub:
        try:
            uuid.UUID(str(order_pub))
        except ValueError:
            order_pub = None
    with conn.cursor() as cur:
        if order_pub:
            cur.execute(
                "SELECT id FROM orders WHERE public_id = %s::uuid",
                (str(order_pub),),
            )
            orow = cur.fetchone()
            if orow is not None:
                order_id = int(orow["id"])
        if order_id is None and protection.get("fallback_order_id") is not None:
            order_id = int(protection["fallback_order_id"])
        intent: dict[str, Any] | None = None
        if order_id is not None:
            cur.execute(
                """
                SELECT id, state, order_id, filled_contracts
                FROM order_submit_intents
                WHERE order_id = %s
                """,
                (order_id,),
            )
            irow = cur.fetchone()
            intent = dict(irow) if irow is not None else None
    conn.commit()
    intent_state = (
        str(intent.get("state") or "").upper() if intent is not None else None
    )
    try:
        filled = (
            Decimal(str(intent.get("filled_contracts") or 0))
            if intent is not None
            else Decimal("0")
        )
    except (InvalidOperation, ValueError):
        filled = Decimal("0")
    order_missing = order_id is None or intent is None
    in_flight = order_missing or intent_state not in (
        "FILLED",
        "CANCELED",
        "REJECTED",
    )
    return {
        "action": action,
        "actionId": action_id,
        "fallbackOrderId": order_id,
        "intent": intent,
        "intentState": intent_state,
        "filledContracts": filled,
        "orderMissing": order_missing,
        "inFlight": in_flight,
    }


def _fallback_zero_observed(
    cur: Any, protection_id: int, action_id: int
) -> bool:
    """该兜底动作是否曾在持仓归零且订单未终态时被观测到（F-68 标记）。"""
    cur.execute(
        """
        SELECT 1 FROM protection_events
        WHERE protection_id = %s
          AND event_type = 'naked_alert'
          AND detail->>'reason' = 'FALLBACK_IN_FLIGHT_ON_ZERO'
          AND detail->>'actionId' = %s
        LIMIT 1
        """,
        (int(protection_id), str(int(action_id))),
    )
    return cur.fetchone() is not None


def _emit_fallback_in_flight_on_zero_alert(
    conn: Any,
    protection_id: int,
    *,
    action_id: int,
    fallback_order_id: int | None,
    intent_state: str | None,
    now: datetime,
    counts: dict[str, int],
) -> None:
    """零持仓 + 在途 APPLIED 兜底单：保持 FALLBACK_CLOSE，写节流 naked_alert。"""
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if str(fresh["status"]).upper() != "FALLBACK_CLOSE":
            conn.commit()
            return
        cur.execute(
            """
            SELECT created_at FROM protection_events
            WHERE protection_id = %s
              AND event_type = 'naked_alert'
              AND detail->>'reason' = 'FALLBACK_IN_FLIGHT_ON_ZERO'
            ORDER BY id DESC
            LIMIT 1
            """,
            (int(protection_id),),
        )
        last_row = cur.fetchone()
        already_for_action = _fallback_zero_observed(cur, protection_id, action_id)
        last_alert = _as_utc(last_row["created_at"]) if last_row is not None else None
        alert_sec = naked_alert_sec()
        due = (
            not already_for_action
            or last_alert is None
            or ((now - last_alert).total_seconds() >= alert_sec and now > last_alert)
        )
        if not due:
            conn.commit()
            return
        cur.execute(
            """
            UPDATE position_protections
            SET last_naked_alert_at = %s,
                updated_at = NOW()
            WHERE id = %s
            """,
            (now, int(protection_id)),
        )
        _insert_event(
            cur,
            protection_id,
            None,
            "naked_alert",
            {
                "reason": "FALLBACK_IN_FLIGHT_ON_ZERO",
                "actionId": int(action_id),
                "fallbackOrderId": fallback_order_id,
                "intentState": intent_state,
            },
        )
        counts["naked_alerts"] += 1
        conn.commit()


def _handle_fallback_filled_on_zero(
    conn: Any,
    protection: dict[str, Any],
    fallback_state: dict[str, Any],
    *,
    now: datetime,
    counts: dict[str, int],
    cycle_token: int | None = None,
) -> None:
    """F-68：持仓已归零后兜底单才 FILLED（filled>0）→ MANUAL_REVIEW + 审计事件。"""
    protection_id = int(protection["id"])
    intent = fallback_state.get("intent") or {}
    detail = {
        "fallbackOrderId": fallback_state.get("fallbackOrderId"),
        "actionId": int(fallback_state["actionId"]),
        "intentId": int(intent["id"]) if intent.get("id") is not None else None,
        "intentState": "FILLED",
        "filledContracts": str(fallback_state.get("filledContracts")),
        "positionQuantity": "0",
    }
    text = (
        f"fallbackOrderId={detail['fallbackOrderId']} "
        f"filledContracts={detail['filledContracts']} "
        "position was zero before fallback order reached FILLED"
    )
    _set_manual_review(
        conn,
        protection_id,
        now=now,
        error="FALLBACK_FILLED_ON_ZERO",
        detail=text,
        counts=counts,
        event_type="fallback_filled_on_zero",
        event_detail=detail,
        observed_status=protection["status"],
        cycle_token=cycle_token,
    )
    _emit_manual_review_naked_alert(
        conn,
        protection_id,
        reason="FALLBACK_FILLED_ON_ZERO",
        detail={
            "fallbackOrderId": detail["fallbackOrderId"],
            "actionId": detail["actionId"],
            "intentId": detail["intentId"],
            "intentState": "FILLED",
            "filledContracts": detail["filledContracts"],
            "positionQuantity": "0",
        },
        now=now,
        counts=counts,
        force=True,
    )

def _monitor_fallback(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    counts: dict[str, int],
    cycle_token: int | None = None,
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
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT public_id FROM orders WHERE id = %s",
                        (int(fallback_order_id),),
                    )
                    order_row = cur.fetchone()
                conn.commit()
                fallback_order_public_id = (
                    str(order_row["public_id"]) if order_row is not None else None
                )
                _set_manual_review(
                    conn,
                    protection_id,
                    now=now,
                    error="FALLBACK_REJECTED",
                    detail=f"fallback intent state={intent_state}",
                    counts=counts,
                    event_type="fallback_close_failed",
                    event_detail={
                        "code": intent_state,
                        "source": "intent_monitor",
                        "intentId": int(intent["id"]),
                        "intentState": intent_state,
                        "fallbackOrderId": fallback_order_id,
                        "fallbackOrderIdPublicId": fallback_order_public_id,
                    },
                    observed_status=protection["status"],
                    cycle_token=cycle_token,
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
                    observed_status=protection["status"],
                    cycle_token=cycle_token,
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
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT created_at FROM protection_events
                WHERE protection_id = %s
                  AND event_type = 'naked_alert'
                  AND detail->>'reason' = 'FALLBACK_TIMEOUT'
                ORDER BY id DESC
                LIMIT 1
                """,
                (protection_id,),
            )
            last_row = cur.fetchone()
        conn.commit()
        last_alert = _as_utc(last_row["created_at"]) if last_row else None
        alert_sec = naked_alert_sec()
        due = last_alert is None or (
            (now - last_alert).total_seconds() >= alert_sec and now > last_alert
        )
        if due:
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


def _fallback_order_filled_info(
    conn: Any, protection: dict[str, Any]
) -> dict[str, Any] | None:
    """兜底全平单确有成交入账：intent 终态 FILLED 且 filled_contracts > 0。"""
    order_id = _resolve_fallback_order_id(conn, protection)
    if order_id is None:
        return None
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, state, filled_contracts
            FROM order_submit_intents
            WHERE order_id = %s
            """,
            (int(order_id),),
        )
        row = cur.fetchone()
    conn.commit()
    if row is None:
        return None
    state = str(row.get("state") or "").upper()
    try:
        filled = Decimal(str(row.get("filled_contracts") or 0))
    except (InvalidOperation, ValueError):
        filled = Decimal("0")
    if state != "FILLED" or filled <= 0:
        return None
    return {
        "fallbackOrderId": int(order_id),
        "intentId": int(row["id"]),
        "intentState": state,
        "filledContracts": str(filled),
    }


def _emit_fallback_filled_once(
    conn: Any, protection_id: int, *, now: datetime, counts: dict[str, int]
) -> dict[str, Any] | None:
    """仅在当前周期兜底单确有成交证据时发 ``fallback_filled``（F-68）。"""
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return None
    info = _fallback_order_filled_info(conn, protection)
    if info is None:
        # 无真实兜底成交入账（含 NO_POSITION/ALREADY_CLOSED/外部平仓归零）：
        # 只写通用 closed，不发 fallback_filled。
        return None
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
                    **info,
                    "fallbackOrderId": fresh.get("fallback_order_id")
                    or info.get("fallbackOrderId"),
                    "positionQuantity": "0",
                },
            )
            counts["fallback_filled"] += 1
        conn.commit()
    return info


def _transition_closed(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
    counts: dict[str, int],
    detail: dict[str, Any] | None = None,
) -> bool:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        status = str(fresh["status"]).upper()
        if status in ("CLOSED", "VOIDED"):
            conn.commit()
            return False
        # F-53：CLOSED 前必须全部腿终态（FILLED/CANCELLED/REJECTED）
        cur.execute(
            "SELECT status FROM protection_legs WHERE protection_id = %s",
            (int(protection_id),),
        )
        leg_statuses = [
            str(row["status"]).upper() for row in cur.fetchall()
        ]
        if any(item not in _TERMINAL_LEG_STATUSES for item in leg_statuses):
            conn.commit()
            return False
        previous = status
        _update_protection_row(
            cur,
            protection_id,
            status="CLOSED",
            closed_at=now,
            naked_since=None,
            last_naked_alert_at=None,
        )
        closed_payload: dict[str, Any] = {
            "previousStatus": previous,
            "positionQuantity": "0",
        }
        if detail:
            closed_payload.update(detail)
        _insert_event(
            cur,
            protection_id,
            None,
            "closed",
            closed_payload,
        )
        counts["closed"] += 1
        conn.commit()
        return True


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


def _emit_unresolved_on_zero_alert(
    conn: Any,
    protection_id: int,
    blockers: list[dict[str, Any]],
    *,
    now: datetime,
    counts: dict[str, int],
) -> None:
    with _locked_protection(conn, protection_id) as (cur, fresh):
        if str(fresh["status"]).upper() in ("CLOSED", "VOIDED"):
            conn.commit()
            return
        last = _as_utc(fresh.get("last_naked_alert_at"))
        alert_sec = naked_alert_sec()
        due = last is None or (
            (now - last).total_seconds() >= alert_sec and now > last
        )
        if not due:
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
                "reason": "LEGS_UNRESOLVED_ON_ZERO",
                "blockers": sorted(
                    {str(l["status"]).upper() for l in blockers}
                ),
                "legIds": [int(l["id"]) for l in blockers],
            },
        )
        counts["naked_alerts"] += 1
        conn.commit()


def _cancel_pending_fallback_action_on_zero(
    conn: Any,
    protection_id: int,
    *,
    now: datetime,
) -> bool:
    """返工 5：零持仓无 blockers 时本地终结最新 PENDING 的自动兜底动作。

    只处理最新一条 SYSTEM/FALLBACK_CLOSE 动作；APPLIED/FAILED/REJECTED 行
    不触碰，不调用 Java，也不写 applied_at。
    """
    with _locked_protection(conn, protection_id) as (cur, _fresh):
        cur.execute(
            """
            SELECT * FROM protection_actions
            WHERE protection_id = %s
              AND actor = 'SYSTEM'
              AND action = 'FALLBACK_CLOSE'
            ORDER BY id DESC
            LIMIT 1
            FOR UPDATE
            """,
            (int(protection_id),),
        )
        row = cur.fetchone()
        if row is None or str(row["status"]).upper() != "PENDING":
            conn.commit()
            return False
        existing = row.get("result") if isinstance(row.get("result"), dict) else {}
        merged = dict(existing)
        merged.update(
            {
                "applied": False,
                "code": "POSITION_ZERO",
                "cancelledAt": now.isoformat(),
            }
        )
        cur.execute(
            """
            UPDATE protection_actions
            SET status = 'REJECTED',
                error_code = 'POSITION_ZERO',
                result = %s::jsonb
            WHERE id = %s
              AND status = 'PENDING'
            """,
            (
                json.dumps(merged, ensure_ascii=False, default=str),
                int(row["id"]),
            ),
        )
        if cur.rowcount == 0:
            conn.commit()
            return False
        _insert_event(
            cur,
            protection_id,
            None,
            "fallback_close_cancelled",
            {
                "actionId": int(row["id"]),
                "idempotencyKey": row.get("idempotency_key"),
                "reason": "POSITION_ZERO",
                "cancelledAt": now.isoformat(),
            },
        )
        conn.commit()
        return True


def _handle_zero_position(
    conn: Any,
    protection: dict[str, Any],
    *,
    now: datetime,
    client: Any,
    counts: dict[str, int],
    cycle_token: int | None = None,
) -> None:
    protection_id = int(protection["id"])
    # R31 F-93：CLOSED/VOIDED 走终态分派，先核腿/成交/超卖并显式重开人工复核，
    # 不得在本函数内静默撤销 OPEN/PENDING 活腿。
    if str(protection["status"]).upper() in ("CLOSED", "VOIDED"):
        _handle_terminal_protection(
            conn,
            protection_id,
            now=now,
            client=client,
            counts=counts,
            cycle_token=cycle_token,
        )
        return
    # F-46：零持仓也必须先对 TRIGGERED / 可能已成交腿做成交查询、残余撤单、
    # 入账与终态收敛，再判断是否允许 CLOSED。
    _monitor_legs(
        conn,
        protection,
        now=now,
        client=client,
        counts=counts,
        cycle_token=cycle_token,
    )
    protection = _load_protection(conn, protection_id)
    conn.commit()
    if protection is None:
        return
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
        # R31 F-93：终态不得无条件 return 跳过 blockers/告警/人工升级。
        _handle_terminal_protection(
            conn,
            protection_id,
            now=now,
            client=client,
            counts=counts,
            cycle_token=cycle_token,
        )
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
        if str(l["status"]).upper() in _ACTIVE_LEG_STATUSES
    ]
    if blockers:
        blocker_statuses = sorted(
            {str(l["status"]).upper() for l in blockers}
        )
        if status != "MANUAL_REVIEW":
            _set_manual_review(
                conn,
                protection_id,
                now=now,
                error="LEGS_UNRESOLVED_ON_ZERO",
                detail=f"blockers={blocker_statuses}",
                counts=counts,
                event_type="leg_reconciled",
                event_detail={
                    "outcome": "unresolved_on_zero",
                    "blockers": blocker_statuses,
                    "legIds": [int(l["id"]) for l in blockers],
                },
                observed_status=status,
                cycle_token=cycle_token,
            )
        _emit_unresolved_on_zero_alert(
            conn, protection_id, blockers, now=now, counts=counts
        )
        return
    # F-68：零持仓且无 blockers，先检查当前周期 APPLIED 兜底动作是否仍在途。
    fallback_state = (
        _current_cycle_fallback_state(conn, protection)
        if status == "FALLBACK_CLOSE"
        else None
    )
    if fallback_state is not None and fallback_state["intentState"] in (
        "CANCELED",
        "REJECTED",
    ):
        # 既有 _monitor_fallback 收敛：MANUAL_REVIEW/FALLBACK_REJECTED。
        _monitor_fallback(
            conn,
            protection_id,
            now=now,
            counts=counts,
            cycle_token=cycle_token,
        )
        return
    if fallback_state is not None and fallback_state["inFlight"]:
        intent_state = fallback_state["intentState"]
        _emit_fallback_in_flight_on_zero_alert(
            conn,
            protection_id,
            action_id=int(fallback_state["actionId"]),
            fallback_order_id=fallback_state["fallbackOrderId"],
            intent_state=intent_state,
            now=now,
            counts=counts,
        )
        return
    if (
        fallback_state is not None
        and fallback_state["intentState"] == "FILLED"
        and fallback_state["filledContracts"] > 0
    ):
        with conn.cursor() as cur:
            zero_seen = _fallback_zero_observed(
                cur, protection_id, int(fallback_state["actionId"])
            )
        conn.commit()
        if zero_seen:
            _handle_fallback_filled_on_zero(
                conn,
                protection,
                fallback_state,
                now=now,
                counts=counts,
                cycle_token=cycle_token,
            )
            return
    # R29 返工 5：零持仓且无 blockers，先本地终结仍未派发的 PENDING 自动兜底
    # 动作（不调用 Java），再按既有状态分支发 fallback_filled/零持仓收敛。
    _cancel_pending_fallback_action_on_zero(
        conn, protection_id, now=now
    )
    if status == "MANUAL_REVIEW":
        _clear_naked(conn, protection, now)
        return
    closed_detail = {"positionClosedBy": "OTHER"}
    if status == "FALLBACK_CLOSE":
        filled_info = _emit_fallback_filled_once(
            conn, protection_id, now=now, counts=counts
        )
        if filled_info is not None:
            closed_detail = {"positionClosedBy": "FALLBACK_FILLED"}
    _transition_closed(
        conn,
        protection_id,
        now=now,
        counts=counts,
        detail=closed_detail,
    )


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
        "skipped_scan_disabled": 0,
        "skipped_locked": 0,
        "cancel_latch_cleared": 0,
        "fallback_retry_scheduled": 0,
        "fallback_retry_exhausted": 0,
        "fallback_disabled": 0,
        "fallback_dispatch_failed": 0,
        "legs_residual_cancelled": 0,
        "manual_review_skipped": 0,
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
    protection_id = int(protection_id)
    # F-47：每个保护处理整体持有会话级 advisory try-lock；拿不到本轮跳过。
    if not _try_advisory_lock(conn, protection_id):
        counts["skipped_locked"] = counts.get("skipped_locked", 0) + 1
        return
    try:
        protection = _load_protection(conn, protection_id)
        conn.commit()
        if protection is None:
            return
        # R32 F-94：在任何业务写之前捕获当前周期令牌（最近一条 APPLIED REARM
        # 动作 id，无则 0），沿调用链传给 _set_manual_review 区分同周期合法
        # ATTACHING 升级与并发 REARM 后旧扫描写回。
        with conn.cursor() as cur:
            cycle_token = _current_cycle_rearm_floor_id(cur, protection_id)
        conn.commit()
        client, owned = _client_for_protection(conn, protection, injected_client)
        conn.commit()
        try:
            _reconcile_scan_start_legs(
                conn, protection, now=now, client=client, counts=counts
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
            # R31 F-93：CLOSED/VOIDED（含零持仓）统一先走终态处理，核腿/成交/
            # 超卖并显式重开人工复核，不得先进入零持仓静默清理分支。
            if str(protection["status"]).upper() in ("CLOSED", "VOIDED"):
                _handle_terminal_protection(
                    conn,
                    protection_id,
                    now=now,
                    client=client,
                    counts=counts,
                    cycle_token=cycle_token,
                )
                return
            if pos_qty <= 0:
                _handle_zero_position(
                    conn,
                    protection,
                    now=now,
                    client=client,
                    counts=counts,
                    cycle_token=cycle_token,
                )
                return

            if protection.get("cancel_requested_at") is not None:
                if _has_in_flight_close_order(conn, protection):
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
                else:
                    # C1 闩锁自愈：无在途平仓单 -> 清除闩锁并恢复正常保护
                    if _maybe_self_heal_cancel_latch(
                        conn,
                        protection_id,
                        now=now,
                        counts=counts,
                    ):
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
                    conn,
                    protection,
                    now=now,
                    client=client,
                    counts=counts,
                    cycle_token=cycle_token,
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
                    observed_status=protection["status"],
                    cycle_token=cycle_token,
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
                conn,
                protection,
                now=now,
                client=client,
                counts=counts,
                cycle_token=cycle_token,
            )
            protection = _load_protection(conn, protection_id)
            conn.commit()
            if protection is None:
                return

            if str(protection["status"]).upper() == "RETRY_EXHAUSTED":
                _handle_retry_exhausted(
                    conn,
                    protection_id,
                    now=now,
                    client=client,
                    counts=counts,
                )
                protection = _load_protection(conn, protection_id)
                conn.commit()
                if protection is None:
                    return

            cancel_requested = protection.get("cancel_requested_at") is not None
            if (
                not cancel_requested
                and desired_contracts is not None
                and str(protection["status"]).upper()
                in ("MANUAL_REVIEW", "ALERT_ONLY")
            ):
                legs_now = _load_legs(conn, protection_id)
                conn.commit()
                _cancel_oversized_legs_in_review(
                    conn,
                    protection_id,
                    legs_now,
                    desired_contracts,
                    now=now,
                    client=client,
                    counts=counts,
                    cycle_token=cycle_token,
                )
                protection = _load_protection(conn, protection_id)
                conn.commit()
                if protection is None:
                    return
            if not cancel_requested and str(protection["status"]).upper() == "ATTACHED":
                _transition_attached_to_attaching_if_missing(
                    conn, protection_id, counts=counts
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
                    cycle_token=cycle_token,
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
                        cycle_token=cycle_token,
                    )
                    protection = _load_protection(conn, protection_id)
                    conn.commit()
                    if protection is None:
                        return
                if str(protection["status"]).upper() == "RETRY_EXHAUSTED":
                    _handle_retry_exhausted(
                        conn,
                        protection_id,
                        now=now,
                        client=client,
                        counts=counts,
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
                            cycle_token=cycle_token,
                        )
                        return
                    _monitor_fallback(
                        conn,
                        protection_id,
                        now=now,
                        counts=counts,
                        cycle_token=cycle_token,
                    )
                    protection = _load_protection(conn, protection_id)
                    conn.commit()
                    if protection is None:
                        return

            pos_final = _task_position_qty(conn, protection)
            conn.commit()
            if pos_final <= 0:
                _handle_zero_position(
                    conn,
                    protection,
                    now=now,
                    client=client,
                    counts=counts,
                    cycle_token=cycle_token,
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
    finally:
        _release_advisory_lock(conn, protection_id)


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
            OR EXISTS (
                SELECT 1 FROM positions pos
                WHERE pos.trade_task_id = p.trade_task_id
                  AND pos.instrument_id = p.instrument_id
                  AND pos.quantity > 0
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

    **扫描门控（R30 F-83，代码行为不变）**：必须同时满足两个条件才扫描——
    ``TRADEPULSE_PROTECTION_SCAN_ARMED`` 为 true **且**
    ``real_execution.send_allowed()``（真实执行主开关）为 true。保护挂单是真实
    订单，必须受真实执行主开关约束；本轮不提供只观察模式。

    - 保护开关关闭（默认 false）：整轮跳过，``skipped_scan_disabled=1``，不访问
      数据库/交易所、不修改任何状态；
    - 只开保护开关而主开关关闭：``skipped_not_armed=1``，同样不访问数据库与交易所；
    - 两者同时成立：按模块级轮转游标处理，每轮从上次处理的 id 之后继续（到末尾
      回绕），避免靠后的保护被时间预算饿死；每个保护处理整体持有会话级 advisory
      try-lock，拿不到则本轮跳过。
    """
    global _protection_scan_cursor_id
    moment = _utc(now) if now is not None else datetime.now(timezone.utc)
    counts = _empty_counts()
    if not protection_scan_armed():
        counts["skipped_scan_disabled"] = 1
        logger.debug(
            "protection scan skipped: %s is not enabled", SCAN_ARMED_ENV_VAR
        )
        return counts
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
            skipped_before = counts.get("skipped_locked", 0)
            _process_protection(
                conn,
                protection_id,
                now=moment,
                injected_client=client,
                counts=counts,
            )
            if counts.get("skipped_locked", 0) == skipped_before:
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
