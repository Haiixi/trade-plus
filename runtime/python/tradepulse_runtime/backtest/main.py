"""Long-running backtest worker: claim PENDING jobs and replay.

  PG_DSN=… RUNNER_ID=bt-1 python -m tradepulse_runtime.backtest.main
"""

from __future__ import annotations

import logging
import os
import time

from tradepulse_runtime.backtest import db
from tradepulse_runtime.backtest.engine import run_job

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("tradepulse.backtest")


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return float(raw)


def main() -> None:
    runner_id = os.environ.get("RUNNER_ID", "backtest-1")
    poll = _env_float("CLAIM_POLL_SEC", 2.0)
    stale = _env_float("HEARTBEAT_TIMEOUT_SEC", 60.0)
    logger.info("backtest worker starting runner_id=%s", runner_id)

    while True:
        try:
            with db.connect() as conn:
                db.reset_stale_running(conn, timeout_sec=stale)
                job = db.claim_one(conn, runner_id)
                if job is None:
                    time.sleep(poll)
                    continue
                logger.info("claimed job id=%s public_id=%s", job["id"], job["public_id"])
                try:
                    run_job(conn, job, runner_id=runner_id)
                except Exception:  # noqa: BLE001
                    logger.exception("job %s crashed", job["id"])
                    try:
                        db.fail_job(conn, int(job["id"]), "worker internal error")
                    except Exception:  # noqa: BLE001
                        logger.exception("failed to mark job FAILED")
        except Exception:  # noqa: BLE001
            logger.exception("worker loop error; sleeping")
            time.sleep(poll)


if __name__ == "__main__":
    main()
