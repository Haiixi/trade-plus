"""Entrypoint for strategy_runner.

  PG_DSN=… RUNNER_ID=local-1 python -m tradepulse_runtime.strategy_runner.main
"""

from __future__ import annotations

import asyncio
import logging
import sys

from tradepulse_runtime.strategy_runner.app import RunnerApp


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    app = RunnerApp()
    try:
        asyncio.run(app.run())
    except KeyboardInterrupt:
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
