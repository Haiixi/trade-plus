"""Long-running PAPER/LIVE execution worker: signals → NEW orders, then claim/fill.

  PG_DSN=… RUNNER_ID=exec-1 python -m tradepulse_runtime.execution_engine.main

Listens on PostgreSQL channel ``signal_created`` (from strategy_runner) and
falls back to short poll so missed notifies still drain.
"""

from __future__ import annotations

import logging
import os
import time

import psycopg

from tradepulse_runtime.execution_engine import db
from tradepulse_runtime.execution_engine.engine import process_order
from tradepulse_runtime.execution_engine.liquidation import run_liquidation_scan
from tradepulse_runtime.execution_engine.protection import (
    SCAN_ARMED_ENV_VAR,
    protection_auto_fallback_armed,
    protection_scan_armed,
    protection_scan_interval,
    run_protection_scan,
)
from tradepulse_runtime.execution_engine.real_execution import (
    reconcile_real_intents,
    send_allowed as real_execution_send_allowed,
)
from tradepulse_runtime.execution_engine.reconcile import reconcile_submitted_live_orders
from tradepulse_runtime.execution_engine.signal_flow import drain_book_signals, drain_signals
from tradepulse_runtime.execution_engine.signal_route import (
    ROUTE_LEGACY,
    signal_execution_route,
)
from tradepulse_runtime.execution_engine.okx_user_stream import (
    maybe_start_okx_user_stream_thread,
)
from tradepulse_runtime.execution_engine.user_stream import maybe_start_user_stream_thread

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("tradepulse.execution")


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return float(raw)


_LIQUIDATION_SCAN_SEC_DEFAULT = 5.0


def _liquidation_scan_interval() -> float:
    """Liquidation cadence; ``LIQUIDATION_SCAN_SEC`` overrides the 5s default."""
    try:
        return _env_float("LIQUIDATION_SCAN_SEC", _LIQUIDATION_SCAN_SEC_DEFAULT)
    except ValueError:
        logger.warning(
            "invalid LIQUIDATION_SCAN_SEC=%r; using %ss",
            os.environ.get("LIQUIDATION_SCAN_SEC"),
            _LIQUIDATION_SCAN_SEC_DEFAULT,
        )
        return _LIQUIDATION_SCAN_SEC_DEFAULT


def _maybe_run_liquidation_scan(
    conn: psycopg.Connection,
    now: float,
    last_scan: float,
    interval: float,
) -> float:
    """Run the liquidation scan when due; never raises.

    Returns the updated last-scan monotonic time. Any scan failure is logged
    and rolled back so the worker keeps processing orders.
    """
    if now - last_scan < interval:
        return last_scan
    try:
        n = run_liquidation_scan(conn)
        if n:
            logger.info("liquidated %s position(s)", n)
    except Exception:  # noqa: BLE001
        logger.exception("liquidation scan failed")
        conn.rollback()
    return now


_REAL_RECONCILE_SEC_DEFAULT = 5.0


def _real_reconcile_interval() -> float:
    """Deepcoin 真实执行对账节拍；``REAL_RECONCILE_SEC`` 覆盖 5 秒默认值。"""
    try:
        return _env_float("REAL_RECONCILE_SEC", _REAL_RECONCILE_SEC_DEFAULT)
    except ValueError:
        logger.warning(
            "invalid REAL_RECONCILE_SEC=%r; using %ss",
            os.environ.get("REAL_RECONCILE_SEC"),
            _REAL_RECONCILE_SEC_DEFAULT,
        )
        return _REAL_RECONCILE_SEC_DEFAULT


def _maybe_run_protection_scan(
    conn: psycopg.Connection,
    now: float,
    last_scan: float,
    interval: float,
) -> float:
    """Run the protection scan when due; never raises.

    ``PROTECTION_SCAN_SEC`` 覆盖 5 秒默认值；单轮失败只记日志并回滚，不退出 worker。
    实际扫描需要 ``TRADEPULSE_PROTECTION_SCAN_ARMED`` 与
    ``real_execution.send_allowed()`` 同时为 true；只开保护开关时
    ``run_protection_scan`` 返回 ``skipped_not_armed=1`` 且不访问数据库/交易所。
    """
    if now - last_scan < interval:
        return last_scan
    try:
        counts = run_protection_scan(conn)
        if counts.get("processed"):
            logger.info(
                "protection scan processed=%s attached=%s closed=%s",
                counts.get("processed"),
                counts.get("attached"),
                counts.get("closed"),
            )
    except Exception:  # noqa: BLE001
        logger.exception("protection scan failed")
        conn.rollback()
    return now


def _drain_and_claim(conn: psycopg.Connection, runner_id: str) -> dict | None:
    try:
        n = drain_signals(conn)
        if n:
            logger.info("drained %s recent signal(s)", n)
    except Exception:  # noqa: BLE001
        logger.exception("drain_signals failed")
        conn.rollback()

    try:
        n = drain_book_signals(conn)
        if n:
            logger.info("drained %s recent book signal(s)", n)
    except Exception:  # noqa: BLE001
        logger.exception("drain_book_signals failed")
        conn.rollback()

    return db.claim_one(conn, runner_id)


def main() -> None:
    runner_id = os.environ.get("RUNNER_ID", "execution-1")
    poll = _env_float("CLAIM_POLL_SEC", 2.0)
    reconcile_sec = _env_float("LIVE_RECONCILE_SEC", 60.0)
    real_reconcile_sec = _real_reconcile_interval()
    protection_sec = protection_scan_interval()
    last_reconcile = 0.0
    last_real_reconcile = 0.0
    last_protection_scan = 0.0
    last_liquidation = 0.0
    logger.info(
        "execution worker starting runner_id=%s live_reconcile_sec=%s "
        "real_reconcile_sec=%s protection_scan_sec=%s "
        "protection_scan_armed=%s protection_auto_fallback_armed=%s "
        "real_execution_send_allowed=%s "
        "protection_scan_gate=%s+real_execution.send_allowed() "
        "listen=signal_created",
        runner_id,
        reconcile_sec,
        real_reconcile_sec,
        protection_sec,
        str(protection_scan_armed()).lower(),
        str(protection_auto_fallback_armed()).lower(),
        str(real_execution_send_allowed()).lower(),
        SCAN_ARMED_ENV_VAR,
    )
    logger.info(
        "protection scan gate: 仅当 %s=true 且 real_execution.send_allowed()=true "
        "两者同时成立才扫描；只开保护开关时 run_protection_scan 返回 "
        "skipped_not_armed=1，不访问数据库与交易所",
        SCAN_ARMED_ENV_VAR,
    )
    if signal_execution_route() == ROUTE_LEGACY:
        logger.warning(
            "signal execution route=legacy: 旧行为（按订阅固定数量为信号直接建单）已启用，"
            "可能与后端计划链路对同一信号重复下单，仅应用于回滚"
        )
    else:
        logger.info(
            "signal execution route=plan: 信号下单由后端计划链路处理，"
            "本引擎只负责订单撮合与直接下单"
        )
    maybe_start_user_stream_thread()
    maybe_start_okx_user_stream_thread()

    listen_conn = db.connect()
    listen_conn.autocommit = True
    with listen_conn.cursor() as cur:
        cur.execute("LISTEN signal_created")
    logger.info("LISTEN signal_created armed")

    while True:
        try:
            with db.connect() as conn:
                now = time.monotonic()
                if now - last_reconcile >= reconcile_sec:
                    try:
                        n = reconcile_submitted_live_orders(conn)
                        if n:
                            logger.info("reconciled %s submitted live order(s)", n)
                    except Exception:  # noqa: BLE001
                        logger.exception("live reconcile failed")
                        conn.rollback()
                    last_reconcile = time.monotonic()

                if now - last_real_reconcile >= real_reconcile_sec:
                    try:
                        n = reconcile_real_intents(conn)
                        if n:
                            logger.info("reconciled %s real execution intent(s)", n)
                    except Exception:  # noqa: BLE001
                        logger.exception("real execution reconcile failed")
                        conn.rollback()
                    last_real_reconcile = time.monotonic()

                order = _drain_and_claim(conn, runner_id)
                while order is not None:
                    logger.info(
                        "claimed order id=%s public_id=%s side=%s",
                        order["id"],
                        order["public_id"],
                        order["side"],
                    )
                    try:
                        process_order(conn, order)
                    except Exception:  # noqa: BLE001
                        logger.exception("order %s crashed", order["id"])
                        conn.rollback()
                    finally:
                        # 会话级认领租约不随 commit/rollback 释放；订单仍为 NEW
                        # （如 consume busy 回滚）时也必须释放，避免同一 session
                        # 重复重入或阻塞其他 worker。
                        try:
                            db.release_order_claim(conn, int(order["id"]))
                        except Exception:  # noqa: BLE001
                            logger.exception(
                                "order %s claim lease release failed", order["id"]
                            )
                    order = db.claim_one(conn, runner_id)

                # 保护扫描（R28）：与真实执行对账同进程按节拍运行；未武装时
                # 不访问数据库与交易所、不改变保护状态，整轮直接跳过。
                last_protection_scan = _maybe_run_protection_scan(
                    conn,
                    time.monotonic(),
                    last_protection_scan,
                    protection_scan_interval(),
                )

                # 强平扫描：订单处理完之后、等待通知之前。用 LIQUIDATION_SCAN_SEC
                # 节流（缺省 5 秒）。任何异常只记日志并回滚，worker 不退出。
                last_liquidation = _maybe_run_liquidation_scan(
                    conn,
                    time.monotonic(),
                    last_liquidation,
                    _liquidation_scan_interval(),
                )

            # Wait for NOTIFY or poll timeout (fallback).
            # psycopg 3：notifies() 是生成器，超时前持续产出通知；超时仍无通知则正常返回，
            # 由下一轮轮询兜底。连接断开时抛出的异常由外层 except 处理（重连 + 重新 LISTEN）。
            for notify in listen_conn.notifies(timeout=poll):
                logger.debug(
                    "signal_created notify channel=%s payload=%s",
                    notify.channel,
                    notify.payload,
                )
        except Exception:  # noqa: BLE001
            logger.exception("worker loop error; sleeping")
            time.sleep(poll)
            try:
                listen_conn.close()
            except Exception:  # noqa: BLE001
                pass
            listen_conn = db.connect()
            listen_conn.autocommit = True
            with listen_conn.cursor() as cur:
                cur.execute("LISTEN signal_created")


if __name__ == "__main__":
    main()
