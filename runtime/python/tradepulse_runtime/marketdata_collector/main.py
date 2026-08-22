"""Entrypoint: env → wire deps → run collector.

  python -m tradepulse_runtime.marketdata_collector.main
"""

from __future__ import annotations

import asyncio
from contextlib import suppress
import logging
import signal

from .clients import BinanceRestClient, OkxRestClient, TradePulseIngestClient
from .collector import CryptoMarketdataCollector
from .config import CollectorConfig
from .outbox import CandleOutbox


async def async_main() -> None:
    config = CollectorConfig.from_env()
    outbox = CandleOutbox(config.outbox_path, max_attempts=config.outbox_max_attempts)
    ingest_client = TradePulseIngestClient(
        config.ingest_base_url,
        config.ingest_secret,
        config.request_timeout_seconds,
        config.venue,
        config.product_type,
        config.ca_file,
    )
    rest_client = (
        OkxRestClient(config.rest_url, config.request_timeout_seconds)
        if config.venue == "OKX"
        else BinanceRestClient(
            config.rest_url,
            config.request_timeout_seconds,
            config.product_type,
        )
    )
    collector = CryptoMarketdataCollector(config, outbox, ingest_client, rest_client)

    loop = asyncio.get_running_loop()
    for signal_name in (signal.SIGINT, signal.SIGTERM):
        with suppress(NotImplementedError):
            loop.add_signal_handler(signal_name, collector.stop_event.set)

    try:
        await collector.run()
    finally:
        await ingest_client.close()
        await rest_client.close()
        outbox.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
