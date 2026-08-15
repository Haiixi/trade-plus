"""Crypto candle collector (REST reconciliation + WS + durable outbox)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging

import websockets

from .clients import CandleRestClient, IngestClientError, TradePulseIngestClient
from .config import CollectorConfig
from .health import CollectorHealth
from .models import Candle
from .outbox import CandleOutbox

logger = logging.getLogger(__name__)


class CryptoMarketdataCollector:
    def __init__(
        self,
        config: CollectorConfig,
        outbox: CandleOutbox,
        ingest_client: TradePulseIngestClient,
        rest_client: CandleRestClient,
    ):
        self.config = config
        self.outbox = outbox
        self.ingest_client = ingest_client
        self.rest_client = rest_client
        self.stop_event = asyncio.Event()
        self.reconcile_lock = asyncio.Lock()
        self.health = CollectorHealth(
            config.health_path, config.venue, config.product_type
        )

    async def run(self) -> None:
        tasks = [
            asyncio.create_task(self.flush_loop(), name="flush"),
            asyncio.create_task(self.status_loop(), name="status"),
            asyncio.create_task(self.websocket_loop(), name="websocket"),
        ]
        try:
            await self.reconcile_once()
        except Exception as exc:
            self.health.failed(exc)
            logger.exception("initial REST reconciliation failed; WS and retry loops will continue")
        tasks.append(asyncio.create_task(self.reconcile_loop(), name="reconcile"))
        await self.stop_event.wait()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def reconcile_loop(self) -> None:
        # Let the initial backfill enqueue and flush before the first scheduled
        # checkpoint; otherwise a cold start can launch the same large backfill twice.
        await self._wait(self.config.reconcile_interval_seconds)
        while not self.stop_event.is_set():
            started_at = asyncio.get_running_loop().time()
            try:
                await self.reconcile_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                self.health.failed("REST reconciliation failed")
                logger.exception("REST reconciliation failed")
            elapsed = asyncio.get_running_loop().time() - started_at
            await self._wait(max(0.0, self.config.reconcile_interval_seconds - elapsed))

    async def reconcile_once(self) -> None:
        async with self.reconcile_lock:
            checkpoints = await self.ingest_client.checkpoints(self.config.symbols)
            quality_by_symbol = getattr(self.ingest_client, "last_quality", {})
            self.health.data_quality(quality_by_symbol)
            for symbol, quality in quality_by_symbol.items():
                if quality["missingBarsIn72h"] or quality["lagSeconds"] > 900:
                    logger.warning(
                        "marketdata quality symbol=%s missing_72h=%s lag_seconds=%s",
                        symbol,
                        quality["missingBarsIn72h"],
                        quality["lagSeconds"],
                    )
            now = datetime.now(timezone.utc)
            for symbol in self.config.symbols:
                checkpoint = checkpoints.get(symbol)
                if checkpoint is None:
                    start_time = now - timedelta(hours=self.config.bootstrap_lookback_hours)
                else:
                    start_time = checkpoint - timedelta(hours=self.config.reconcile_lookback_hours)
                candles = await self.rest_client.closed_candles(
                    symbol, self.config.interval, start_time
                )
                self.outbox.enqueue_many(candles)
                logger.info(
                    "REST reconciled symbol=%s start=%s candles=%d",
                    symbol,
                    start_time.isoformat(),
                    len(candles),
                )
            self.health.reconcile_succeeded()

    async def websocket_loop(self) -> None:
        if self.config.venue == "OKX":
            await self._okx_websocket_loop()
            return
        await self._binance_websocket_loop()

    async def _binance_websocket_loop(self) -> None:
        streams = "/".join(
            f"{symbol.lower()}@kline_{self.config.interval}" for symbol in self.config.symbols
        )
        url = f"{self.config.ws_url}/stream?streams={streams}"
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
                    logger.info(
                        "Binance WebSocket connected product=%s streams=%s",
                        self.config.product_type,
                        streams,
                    )
                    backoff = 1.0
                    async for raw_message in socket:
                        message = json.loads(raw_message)
                        self.health.ws_message_received()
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

    async def _okx_websocket_loop(self) -> None:
        subscription = {
            "op": "subscribe",
            "args": [
                {"channel": "candle5m", "instId": symbol}
                for symbol in self.config.symbols
            ],
        }
        backoff = 1.0
        while not self.stop_event.is_set():
            try:
                async with websockets.connect(
                    self.config.ws_url,
                    ping_interval=None,
                    close_timeout=10,
                    max_queue=1000,
                ) as socket:
                    await socket.send(json.dumps(subscription, separators=(",", ":")))
                    logger.info(
                        "OKX WebSocket connected product=%s symbols=%s",
                        self.config.product_type,
                        ",".join(self.config.symbols),
                    )
                    backoff = 1.0
                    while not self.stop_event.is_set():
                        try:
                            raw_message = await asyncio.wait_for(socket.recv(), timeout=20.0)
                        except asyncio.TimeoutError:
                            await socket.send("ping")
                            continue
                        if raw_message == "pong":
                            continue
                        message = json.loads(raw_message)
                        self.health.ws_message_received()
                        if message.get("event") == "error":
                            raise RuntimeError(f"OKX subscription failed: {message}")
                        symbol = str(message.get("arg", {}).get("instId", ""))
                        for row in message.get("data") or []:
                            if symbol not in self.config.symbols or len(row) < 9 or str(row[8]) != "1":
                                continue
                            candle = Candle.from_okx_row(
                                symbol, self.config.interval, row, "WS"
                            )
                            self.outbox.enqueue_many([candle])
                            logger.info(
                                "closed candle queued symbol=%s open_time=%s",
                                candle.symbol,
                                candle.open_time,
                            )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("OKX WebSocket error: %s; reconnecting in %.1fs", exc, backoff)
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
                self.health.ingest_succeeded()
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
                self.health.failed(exc)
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
                self.health.failed(exc)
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
            self.health.outbox_status(pending, dead)
            logger.info("outbox status pending=%d dead=%d", pending, dead)
            await self._wait(60.0)

    async def _wait(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self.stop_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass


BinanceFuturesCollector = CryptoMarketdataCollector
