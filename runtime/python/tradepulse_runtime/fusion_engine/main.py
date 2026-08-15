"""Long-running StrategyBook fusion worker.

  PG_DSN=… RUNNER_ID=fusion-1 FUSION_POLL_SEC=5 \\
    python -m tradepulse_runtime.fusion_engine.main
"""

from __future__ import annotations

import logging
import os
import time

from tradepulse_runtime.fusion_engine import db
from tradepulse_runtime.fusion_engine.engine import run_once

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("tradepulse.fusion")


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return float(raw)


def main() -> None:
    runner_id = os.environ.get("RUNNER_ID", "fusion-1")
    poll = _env_float("FUSION_POLL_SEC", 5.0)
    logger.info("fusion worker starting runner_id=%s poll_sec=%s", runner_id, poll)

    while True:
        try:
            with db.connect() as conn:
                n = run_once(conn, runner_id=runner_id)
                if n:
                    logger.info("inserted %s fusion signal(s)", n)
        except Exception:  # noqa: BLE001
            logger.exception("fusion cycle failed; sleeping")
        time.sleep(poll)


if __name__ == "__main__":
    main()
