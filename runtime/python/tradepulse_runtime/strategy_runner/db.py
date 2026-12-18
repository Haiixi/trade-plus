"""PostgreSQL access for strategy_runner (runtime_sandbox role)."""

from __future__ import annotations

import json
import os
from datetime import datetime
from decimal import Decimal
from typing import Any, Iterable, Sequence

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Json

_ERROR_THRESHOLD = 5
_LAST_ERROR_MAX = 2000


def connect(dsn: str | None = None) -> psycopg.Connection:
    dsn = dsn or os.environ["PG_DSN"]
    return psycopg.connect(dsn, row_factory=dict_row)


def _dec_str(value: Any) -> str:
    if isinstance(value, Decimal):
        text = format(value, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text or "0"
    return str(value)


def tick_size_text(value: Any) -> str | None:
    """tick_size → 策略 ctx 与区域计算用的十进制串；None（未回填）原样返回 None。"""
    return None if value is None else _dec_str(value)


def _bar_from_row(row: dict[str, Any]) -> dict[str, str]:
    open_time = row["open_time"]
    if isinstance(open_time, datetime):
        open_time_s = open_time.isoformat().replace("+00:00", "Z")
    else:
        open_time_s = str(open_time)
    return {
        "open_time": open_time_s,
        "open": _dec_str(row["open"]),
        "high": _dec_str(row["high"]),
        "low": _dec_str(row["low"]),
        "close": _dec_str(row["close"]),
        "volume": _dec_str(row["volume"]),
    }


def fetch_bars(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
    limit: int,
    up_to: datetime | None = None,
) -> list[dict[str, str]]:
    """
    Return bars oldest→newest (numeric fields as decimal strings).

    One row per ``open_time`` (prefer latest ``as_of`` when multi-venue dupes),
    then the last ``limit`` unique times ascending. When ``up_to`` is given,
    bars with ``open_time`` after it are excluded (回放/补处理事件禁止未来数据).
    """
    where = "WHERE instrument_id = %s AND interval = %s"
    params: list[Any] = [instrument_id, interval]
    if up_to is not None:
        where += " AND open_time <= %s"
        params.append(up_to)
    # Over-fetch so post-dedupe still yields up to ``limit`` unique times
    # when the same open_time appears for multiple venues.
    params.append(max(limit * 8, limit))
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT open_time, open, high, low, close, volume, as_of
            FROM candles
            {where}
            ORDER BY open_time DESC, as_of DESC
            LIMIT %s
            """,
            tuple(params),
        )
        rows = list(cur.fetchall())

    # Prefer latest as_of per open_time (rows already ordered open_time DESC, as_of DESC).
    seen: set[Any] = set()
    unique_desc: list[dict[str, Any]] = []
    for row in rows:
        ot = row["open_time"]
        if ot in seen:
            continue
        seen.add(ot)
        unique_desc.append(row)
        if len(unique_desc) >= limit:
            break

    return [_bar_from_row(r) for r in reversed(unique_desc)]


def fetch_instrument_tick_size(
    conn: psycopg.Connection, instrument_id: str
) -> Any:
    """标的 tickSize（B14）；列不存在/未回填时返回 None，策略缓冲忽略该项。"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT tick_size FROM instruments WHERE instrument_id = %s",
            (instrument_id,),
        )
        row = cur.fetchone()
    if not row:
        return None
    return row["tick_size"] if isinstance(row, dict) else row[0]


def fetch_active_strategies(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
) -> list[dict[str, Any]]:
    """ACTIVE subscription + ACTIVE strategy bindings for (instrument, interval)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.id AS strategy_id,
                   s.user_id AS user_id,
                   COALESCE(sv.executable_source, sv.source_text) AS source_text,
                   sub.id AS subscription_id,
                   sub.public_id AS subscription_public_id
            FROM strategy_subscriptions sub
            JOIN strategies s ON s.id = sub.strategy_id
            JOIN LATERAL (
                SELECT source_text, executable_source
                FROM strategy_versions
                WHERE strategy_id = s.id
                ORDER BY version_no DESC
                LIMIT 1
            ) sv ON TRUE
            WHERE sub.status = 'ACTIVE'
              AND s.status = 'ACTIVE'
              AND sub.instrument_id = %s
              AND sub.interval = %s
            """,
            (instrument_id, interval),
        )
        rows = cur.fetchall()
    return [
        {
            "strategy_id": int(r["strategy_id"]),
            "user_id": int(r["user_id"]),
            "source_text": r["source_text"],
            "subscription_id": int(r["subscription_id"]),
            "subscription_public_id": str(r["subscription_public_id"]),
        }
        for r in rows
    ]


def fetch_active_indicator_sources(
    conn: psycopg.Connection,
    user_id: int,
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """该用户的 ACTIVE 自定义指标（策略 ctx["indicator"] 引用源），按名称升序封顶 limit 条。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT name, source_text, series, params_schema
            FROM custom_indicators
            WHERE user_id = %s AND status = 'ACTIVE'
            ORDER BY name
            LIMIT %s
            """,
            (user_id, limit),
        )
        rows = cur.fetchall()
    return [
        {
            "name": r["name"],
            "source_text": r["source_text"],
            "series": r["series"] or [],
            "params_schema": r["params_schema"] or [],
        }
        for r in rows
    ]


def fetch_indicator_statuses(
    conn: psycopg.Connection,
    user_id: int,
) -> dict[str, dict[str, Any]]:
    """该用户全部自定义指标 name → {"status", "last_error"}（错误说明用）。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT name, status, last_error
            FROM custom_indicators
            WHERE user_id = %s
            """,
            (user_id,),
        )
        rows = cur.fetchall()
    return {
        r["name"]: {"status": r["status"], "last_error": r["last_error"]}
        for r in rows
    }


def runner_cursor_name(instrument_id: str, interval: str) -> str:
    """runner 进度游标名：strategy_runner:<instrument_id>:<interval>。"""
    return f"strategy_runner:{instrument_id}:{interval}"


def record_runner_progress(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
    open_time: datetime,
) -> None:
    """记录「最新一根已有结论的 K 线」开盘时间（epoch 秒）到任务游标表。

    last_id 只前进（GREATEST），updated_at 仅在前进时刷新。供 Java 交易运行诊断
    区分「无触发」与「尚未处理」。
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO execution_task_cursors (name, last_id, updated_at)
            VALUES (%s, %s, now())
            ON CONFLICT (name) DO UPDATE SET
                last_id = GREATEST(execution_task_cursors.last_id, EXCLUDED.last_id),
                updated_at = CASE
                    WHEN EXCLUDED.last_id > execution_task_cursors.last_id THEN now()
                    ELSE execution_task_cursors.updated_at
                END
            """,
            (runner_cursor_name(instrument_id, interval), int(open_time.timestamp())),
        )
    conn.commit()


def record_strategy_evaluation(
    conn: psycopg.Connection,
    strategy_id: int,
    instrument_id: str,
    interval: str,
    open_time: datetime,
    result: str,
) -> None:
    """记录某策略最近一次真正处理过的 K 线开盘时间与评估结果，只前进不回退。

    供交易运行诊断区分「该策略已评估」与「尚未评估」；仅在策略 ACTIVE 且
    实际执行 on_bar（成功或报错）后调用。result 为 SUCCESS 或 ERROR：
    更新 K 线才覆盖结果，同一根重放以最近一次结果为准，旧 K 线不回写。
    """
    if result not in ("SUCCESS", "ERROR"):
        raise ValueError(f"unsupported strategy evaluation result: {result!r}")
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO strategy_evaluations (
                strategy_id, instrument_id, interval, last_bar_open_time, last_result, last_evaluated_at
            ) VALUES (%s, %s, %s, %s, %s, now())
            ON CONFLICT (strategy_id, instrument_id, interval) DO UPDATE SET
                last_bar_open_time = GREATEST(
                    strategy_evaluations.last_bar_open_time, EXCLUDED.last_bar_open_time
                ),
                last_result = CASE
                    WHEN EXCLUDED.last_bar_open_time >= strategy_evaluations.last_bar_open_time
                    THEN EXCLUDED.last_result
                    ELSE strategy_evaluations.last_result
                END,
                last_evaluated_at = CASE
                    WHEN EXCLUDED.last_bar_open_time >= strategy_evaluations.last_bar_open_time
                    THEN now()
                    ELSE strategy_evaluations.last_evaluated_at
                END
            """,
            (int(strategy_id), instrument_id, interval, open_time, result),
        )
    conn.commit()


def fetch_all_active_bindings(
    conn: psycopg.Connection,
) -> list[dict[str, Any]]:
    """ACTIVE subscription + ACTIVE strategy bindings for registry/sweep."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.id AS strategy_id,
                   s.user_id AS user_id,
                   sub.instrument_id,
                   sub.interval,
                   COALESCE(sv.executable_source, sv.source_text) AS source_text,
                   sub.id AS subscription_id,
                   sub.public_id AS subscription_public_id
            FROM strategy_subscriptions sub
            JOIN strategies s ON s.id = sub.strategy_id
            JOIN LATERAL (
                SELECT source_text, executable_source
                FROM strategy_versions
                WHERE strategy_id = s.id
                ORDER BY version_no DESC
                LIMIT 1
            ) sv ON TRUE
            WHERE sub.status = 'ACTIVE'
              AND s.status = 'ACTIVE'
            """
        )
        rows = cur.fetchall()
    return [
        {
            "strategy_id": int(r["strategy_id"]),
            "user_id": int(r["user_id"]),
            "instrument_id": r["instrument_id"],
            "interval": r["interval"],
            "source_text": r["source_text"],
            "subscription_id": int(r["subscription_id"]),
            "subscription_public_id": str(r["subscription_public_id"]),
        }
        for r in rows
    ]


def fetch_max_open_time(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
) -> datetime | None:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT MAX(open_time) AS max_ot
            FROM candles
            WHERE instrument_id = %s AND interval = %s
            """,
            (instrument_id, interval),
        )
        row = cur.fetchone()
    if not row:
        return None
    return row["max_ot"]


def fetch_open_times_after(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
    after: datetime | None,
    limit: int,
) -> list[datetime]:
    """
    Unique open_times strictly after ``after`` (or all if after is None),
    ascending, capped at ``limit``.
    """
    with conn.cursor() as cur:
        if after is None:
            cur.execute(
                """
                SELECT DISTINCT open_time
                FROM candles
                WHERE instrument_id = %s AND interval = %s
                ORDER BY open_time ASC
                LIMIT %s
                """,
                (instrument_id, interval, limit),
            )
        else:
            cur.execute(
                """
                SELECT DISTINCT open_time
                FROM candles
                WHERE instrument_id = %s AND interval = %s AND open_time > %s
                ORDER BY open_time ASC
                LIMIT %s
                """,
                (instrument_id, interval, after, limit),
            )
        rows = cur.fetchall()
    return [r["open_time"] for r in rows if r["open_time"] is not None]


def insert_signals(conn: psycopg.Connection, rows: Sequence[dict[str, Any]]) -> int:
    """
    Batch-insert signals. ON CONFLICT DO NOTHING against uq_signals_strategy.
    Returns number of rows attempted (not necessarily inserted).
    """
    if not rows:
        return 0
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(
                """
                INSERT INTO signals (
                    strategy_id, book_id, instrument_id, interval,
                    side, strength, bar_time, payload, runner_id, subscription_id,
                    zone_id
                ) VALUES (
                    %s, NULL, %s, %s, %s, %s, %s, %s, %s, %s,
                    (SELECT id FROM zones WHERE public_id = %s)
                )
                ON CONFLICT (strategy_id, instrument_id, interval, bar_time)
                    WHERE strategy_id IS NOT NULL
                DO NOTHING
                """,
                (
                    row["strategy_id"],
                    row["instrument_id"],
                    row["interval"],
                    row["side"],
                    row.get("strength"),
                    row["bar_time"],
                    Json(row.get("payload") or {}),
                    row.get("runner_id"),
                    row.get("subscription_id"),
                    row.get("zone_public_id"),
                ),
            )
    conn.commit()
    return len(rows)


def upsert_zones(conn: psycopg.Connection, rows: Sequence[dict[str, Any]]) -> int:
    """按 (instrument, interval, zone_type, anchor_time, source) 幂等落库区域快照。

    同一段 K 线重跑时几何/状态/有效期被覆盖，``public_id`` 保持稳定（确定性 UUIDv5）。
    """
    if not rows:
        return 0
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(
                """
                INSERT INTO zones (
                    public_id, instrument_id, interval, zone_type, direction,
                    top, bottom, anchor_time, confirmed_at, status, source,
                    strength, meta, anchor_index, confirm_index,
                    expires_at, invalidated_at
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s
                )
                ON CONFLICT (instrument_id, interval, zone_type, anchor_time, source)
                DO UPDATE SET
                    direction = EXCLUDED.direction,
                    top = EXCLUDED.top,
                    bottom = EXCLUDED.bottom,
                    confirmed_at = EXCLUDED.confirmed_at,
                    -- 状态只能前进：回放旧窗口不得把 INVALIDATED/EXPIRED 打回 ACTIVE。
                    status = CASE
                        WHEN (CASE EXCLUDED.status
                                  WHEN 'PROVISIONAL' THEN 0
                                  WHEN 'ACTIVE' THEN 1
                                  WHEN 'MITIGATED' THEN 2
                                  WHEN 'EXPIRED' THEN 3
                                  WHEN 'INVALIDATED' THEN 4
                                  ELSE 0 END)
                             >= (CASE zones.status
                                  WHEN 'PROVISIONAL' THEN 0
                                  WHEN 'ACTIVE' THEN 1
                                  WHEN 'MITIGATED' THEN 2
                                  WHEN 'EXPIRED' THEN 3
                                  WHEN 'INVALIDATED' THEN 4
                                  ELSE 0 END)
                        THEN EXCLUDED.status
                        ELSE zones.status
                    END,
                    strength = EXCLUDED.strength,
                    meta = EXCLUDED.meta,
                    anchor_index = EXCLUDED.anchor_index,
                    confirm_index = EXCLUDED.confirm_index,
                    expires_at = EXCLUDED.expires_at,
                    invalidated_at = CASE
                        WHEN zones.status = 'INVALIDATED'
                             AND EXCLUDED.status <> 'INVALIDATED'
                        THEN zones.invalidated_at
                        ELSE EXCLUDED.invalidated_at
                    END,
                    updated_at = NOW()
                """,
                (
                    row["public_id"],
                    row["instrument_id"],
                    row["interval"],
                    row["zone_type"],
                    row["direction"],
                    row["top"],
                    row["bottom"],
                    row["anchor_time"],
                    row["confirmed_at"],
                    row["status"],
                    row["source"],
                    row.get("strength"),
                    Json(row.get("meta") or {}),
                    row.get("anchor_index"),
                    row.get("confirm_index"),
                    row.get("expires_at"),
                    row.get("invalidated_at"),
                ),
            )
    conn.commit()
    return len(rows)


def expire_stale_zones(
    conn: psycopg.Connection,
    instrument_id: str,
    interval: str,
    as_of: datetime,
) -> int:
    """把有效期已过但未被最新快照覆盖的区域标记为 EXPIRED（按事件 bar 时间，不按墙钟）。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE zones
            SET status = 'EXPIRED', updated_at = NOW()
            WHERE instrument_id = %s
              AND interval = %s
              AND status IN ('PROVISIONAL', 'ACTIVE', 'MITIGATED')
              AND expires_at IS NOT NULL
              AND expires_at < %s
            """,
            (instrument_id, interval, as_of),
        )
        count = cur.rowcount or 0
    conn.commit()
    return count


def notify_signal_created(
    conn: psycopg.Connection,
    payloads: Iterable[dict[str, Any]],
) -> None:
    with conn.cursor() as cur:
        for payload in payloads:
            cur.execute(
                "SELECT pg_notify('signal_created', %s)",
                (json.dumps(payload, default=str),),
            )
    conn.commit()


def bump_error(conn: psycopg.Connection, strategy_id: int, message: str) -> bool:
    """
    Increment consecutive error_count; set status=ERROR at threshold.

    Returns True if the strategy transitioned to (or is already) ERROR.
    """
    truncated = (message or "")[:_LAST_ERROR_MAX]
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE strategies
            SET error_count = error_count + 1,
                last_error = %s,
                updated_at = now(),
                status = CASE
                    WHEN error_count + 1 >= %s THEN 'ERROR'
                    ELSE status
                END
            WHERE id = %s
            RETURNING status
            """,
            (truncated, _ERROR_THRESHOLD, strategy_id),
        )
        row = cur.fetchone()
    conn.commit()
    return bool(row and row["status"] == "ERROR")


def clear_error(conn: psycopg.Connection, strategy_id: int) -> None:
    """Reset consecutive error_count after a successful on_bar (incl. FLAT)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE strategies
            SET error_count = 0,
                last_error = NULL,
                updated_at = now()
            WHERE id = %s AND status = 'ACTIVE' AND error_count > 0
            """,
            (strategy_id,),
        )
    conn.commit()


def notify_strategy_changed(
    conn: psycopg.Connection,
    strategy_id: int,
    status: str,
) -> None:
    payload = json.dumps({"strategyId": strategy_id, "status": status})
    with conn.cursor() as cur:
        cur.execute("SELECT pg_notify('strategy_changed', %s)", (payload,))
    conn.commit()
