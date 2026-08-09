"""Entrypoint: env → wire deps → run collector.

  python -m tradepulse_runtime.marketdata_collector.main
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
import logging
import signal

from .clients import BinanceFuturesRestClient, TradePulseIngestClient
from .collector import BinanceFuturesCollector
from .config import CollectorConfig
from .outbox import CandleOutbox


async def async_main() -> None:
    config = CollectorConfig.from_env()
    outbox = CandleOutbox(config.outbox_path)
    ingest_client = TradePulseIngestClient(
        config.ingest_base_url,
        config.ingest_secret,
        config.request_timeout_seconds,
        config.ca_file,
    )
    binance_client = BinanceFuturesRestClient(
        config.binance_rest_url, config.request_timeout_seconds
    )
    collector = BinanceFuturesCollector(config, outbox, ingest_client, binance_client)

    loop = asyncio.get_running_loop()
    for signal_name in (signal.SIGINT, signal.SIGTERM):
        with suppress(NotImplementedError):
            loop.add_signal_handler(signal_name, collector.stop_event.set)

    try:
        await collector.run()
    finally:
        await ingest_client.close()
        await binance_client.close()
        outbox.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
