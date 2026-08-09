from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import json
import logging
import signal

import websockets

from .clients import BinanceFuturesRestClient, IngestClientError, TradePulseIngestClient
from .config import CollectorConfig
from .models import Candle
from .outbox import CandleOutbox


logger = logging.getLogger(__name__)


class BinanceFuturesCollector:
    def __init__(
        self,
        config: CollectorConfig,
        outbox: CandleOutbox,
        ingest_client: TradePulseIngestClient,
        binance_client: BinanceFuturesRestClient,
    ):
        self.config = config
        self.outbox = outbox
        self.ingest_client = ingest_client
        self.binance_client = binance_client
        self.stop_event = asyncio.Event()
        self.reconcile_lock = asyncio.Lock()

    async def run(self) -> None:
        tasks = [
            asyncio.create_task(self.reconcile_loop(), name="reconcile"),
            asyncio.create_task(self.websocket_loop(), name="websocket"),
            asyncio.create_task(self.flush_loop(), name="flush"),
            asyncio.create_task(self.status_loop(), name="status"),
        ]
        await self.stop_event.wait()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def reconcile_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                await self.reconcile_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("REST reconciliation failed")
            await self._wait(self.config.reconcile_interval_seconds)

    async def reconcile_once(self) -> None:
        async with self.reconcile_lock:
            checkpoints = await self.ingest_client.checkpoints()
            now = datetime.now(timezone.utc)
            for symbol in self.config.symbols:
                checkpoint = checkpoints.get(symbol)
                start_time = (
                    checkpoint - timedelta(hours=1)
                    if checkpoint is not None
                    else now - timedelta(hours=self.config.bootstrap_lookback_hours)
                )
                candles = await self.binance_client.closed_candles(
                    symbol, self.config.interval, start_time
                )
                self.outbox.enqueue_many(candles)
                logger.info(
                    "REST reconciled symbol=%s start=%s candles=%d",
                    symbol,
                    start_time.isoformat(),
                    len(candles),
                )

    async def websocket_loop(self) -> None:
        streams = "/".join(
            f"{symbol.lower()}@kline_{self.config.interval}" for symbol in self.config.symbols
        )
        url = f"{self.config.binance_ws_url}/stream?streams={streams}"
        backoff = 1.0
        while not self.stop_event.is_set():
            try:
                async with websockets.connect(
                    url,
                    ping_interval=20,
                    ping_timeout=20,
                    close_timeout=10,
                    max_queue=1000,
                ) as socket:
                    logger.info("Binance WebSocket connected streams=%s", streams)
                    backoff = 1.0
                    async for raw_message in socket:
                        message = json.loads(raw_message)
                        kline = message.get("data", {}).get("k", {})
                        if not kline.get("x"):
                            continue
                        candle = Candle.from_ws_kline(kline)
                        if candle.symbol in self.config.symbols and candle.interval == self.config.interval:
                            self.outbox.enqueue_many([candle])
                            logger.info(
                                "closed candle queued symbol=%s open_time=%s",
                                candle.symbol,
                                candle.open_time,
                            )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Binance WebSocket error: %s; reconnecting in %.1fs", exc, backoff)
                await self._wait(backoff)
                backoff = min(backoff * 2, 30.0)

    async def flush_loop(self) -> None:
        retry_delay = 1.0
        while not self.stop_event.is_set():
            items = self.outbox.pending(500)
            if not items:
                retry_delay = 1.0
                await self._wait(self.config.flush_interval_seconds)
                continue
            keys = [item.key for item in items]
            try:
                result = await self.ingest_client.ingest([item.payload for item in items])
                self.outbox.acknowledge(keys)
                retry_delay = 1.0
                logger.info(
                    "ingest acknowledged received=%s changed=%s unchanged=%s",
                    result.get("received"),
                    result.get("changed"),
                    result.get("unchanged"),
                )
            except asyncio.CancelledError:
                raise
            except IngestClientError as exc:
                self.outbox.fail(
                    keys,
                    str(exc),
                    retry_after_seconds=retry_delay,
                    permanent=not exc.retryable,
                )
                logger.warning(
                    "ingest failed retryable=%s items=%d error=%s",
                    exc.retryable,
                    len(items),
                    exc,
                )
                if exc.retryable:
                    retry_delay = min(retry_delay * 2, 60.0)
                await self._wait(min(retry_delay, 10.0))
            except Exception as exc:
                self.outbox.fail(
                    keys,
                    str(exc),
                    retry_after_seconds=retry_delay,
                    permanent=False,
                )
                logger.exception("unexpected ingest failure")
                retry_delay = min(retry_delay * 2, 60.0)
                await self._wait(min(retry_delay, 10.0))

    async def status_loop(self) -> None:
        while not self.stop_event.is_set():
            pending, dead = self.outbox.counts()
            logger.info("outbox status pending=%d dead=%d", pending, dead)
            await self._wait(60.0)

    async def _wait(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self.stop_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass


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
