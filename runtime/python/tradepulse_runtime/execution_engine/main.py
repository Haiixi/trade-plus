"""Long-running PAPER execution worker: signals → NEW orders, then claim/fill.

  PG_DSN=… RUNNER_ID=exec-1 python -m tradepulse_runtime.execution_engine.main
"""

from __future__ import annotations

import logging
import os
import time

from tradepulse_runtime.execution_engine import db
from tradepulse_runtime.execution_engine.engine import process_order
from tradepulse_runtime.execution_engine.reconcile import reconcile_submitted_live_orders
from tradepulse_runtime.execution_engine.signal_flow import drain_book_signals, drain_signals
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


def main() -> None:
    runner_id = os.environ.get("RUNNER_ID", "execution-1")
    poll = _env_float("CLAIM_POLL_SEC", 2.0)
    reconcile_sec = _env_float("LIVE_RECONCILE_SEC", 60.0)
    last_reconcile = 0.0
    logger.info(
        "execution worker starting runner_id=%s live_reconcile_sec=%s",
        runner_id,
        reconcile_sec,
    )
    maybe_start_user_stream_thread()
    maybe_start_okx_user_stream_thread()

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

                order = db.claim_one(conn, runner_id)
                if order is None:
                    time.sleep(poll)
                    continue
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
        except Exception:  # noqa: BLE001
            logger.exception("worker loop error; sleeping")
            time.sleep(poll)


if __name__ == "__main__":
    main()
