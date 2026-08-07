"""strategy_runner entry: asyncio LISTEN + sweep loop."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
from datetime import datetime, timezone
from typing import Any

import psycopg
from psycopg import AsyncConnection

from tradepulse_runtime.strategy_runner import db
from tradepulse_runtime.strategy_runner.engine import handle_candle
from tradepulse_runtime.strategy_runner.registry import StrategyRegistry

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("strategy_runner")


def _env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, str(default)))


def _env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, str(default)))


class RunnerApp:
    def __init__(self) -> None:
        self.dsn = os.environ.get("PG_DSN")
        if not self.dsn:
            raise SystemExit("PG_DSN is required")
        self.runner_id = os.environ.get("RUNNER_ID", "local")
        self.bars_window = _env_int("BARS_WINDOW", 300)
        self.exec_timeout = _env_float("EXEC_TIMEOUT", 2.0)
        self.sweep_interval = _env_float("SWEEP_INTERVAL_SEC", 30.0)
        self.registry_refresh_sec = _env_float("REGISTRY_REFRESH_SEC", 60.0)
        self.registry = StrategyRegistry()
        self._cursors: dict[tuple[str, str], datetime] = {}
        self._stop = asyncio.Event()
        self._db_lock = asyncio.Lock()

    def _sync_conn(self) -> psycopg.Connection:
        return db.connect(self.dsn)

    def _refresh_registry_sync(self) -> None:
        with self._sync_conn() as conn:
            self.registry.refresh(conn)

    def _handle_candle_sync(
        self, instrument_id: str, interval: str, open_time: str | datetime
    ) -> int | None:
        with self._sync_conn() as conn:
            return handle_candle(
                conn,
                self.registry,
                instrument_id,
                interval,
                open_time,
                bars_window=self.bars_window,
                runner_id=self.runner_id,
                exec_timeout=self.exec_timeout,
            )

    async def handle_candle_async(
        self, instrument_id: str, interval: str, open_time: str | datetime
    ) -> int:
        async with self._db_lock:
            n = await asyncio.to_thread(
                self._handle_candle_sync, instrument_id, interval, open_time
            )
        # Only advance cursor when the bar was actually found/processed.
        if n is None:
            return 0
        ot = open_time
        if isinstance(ot, str):
            text = ot.strip()
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            ot = datetime.fromisoformat(text)
            if ot.tzinfo is None:
                ot = ot.replace(tzinfo=timezone.utc)
        self._cursors[(instrument_id, interval)] = ot  # type: ignore[assignment]
        return n

    async def refresh_registry(self) -> None:
        async with self._db_lock:
            await asyncio.to_thread(self._refresh_registry_sync)

    async def listen_loop(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                async with await AsyncConnection.connect(
                    self.dsn, autocommit=True
                ) as aconn:
                    await aconn.execute("LISTEN candle_updated")
                    await aconn.execute("LISTEN strategy_changed")
                    logger.info("LISTEN candle_updated, strategy_changed")
                    backoff = 1.0
                    while not self._stop.is_set():
                        # timeout lets us observe stop without reconnecting
                        async for notify in aconn.notifies(timeout=1.0):
                            if self._stop.is_set():
                                return
                            await self._on_notify(notify.channel, notify.payload)
            except Exception as exc:  # noqa: BLE001
                if self._stop.is_set():
                    break
                logger.warning("listen loop error: %s; reconnect in %.1fs", exc, backoff)
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2, 30.0)

    async def _on_notify(self, channel: str, payload: str | None) -> None:
        data = _parse_json(payload)
        if channel == "strategy_changed":
            logger.info("strategy_changed: %s", data)
            await self.refresh_registry()
            return
        if channel != "candle_updated":
            return
        instrument_id = data.get("instrumentId") or data.get("instrument_id")
        interval = data.get("interval")
        open_time = data.get("openTime") or data.get("open_time")
        if not instrument_id or not interval or not open_time:
            logger.warning("malformed candle_updated payload: %s", payload)
            return
        logger.info(
            "candle_updated %s %s %s", instrument_id, interval, open_time
        )
        try:
            await self.handle_candle_async(instrument_id, interval, open_time)
        except Exception as exc:  # noqa: BLE001
            logger.exception("handle_candle failed: %s", exc)

    async def sweep_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.sweep_interval)
                break
            except asyncio.TimeoutError:
                pass
            try:
                await self._sweep_once()
            except Exception as exc:  # noqa: BLE001
                logger.exception("sweep failed: %s", exc)

    async def _sweep_once(self) -> None:
        keys = self.registry.active_keys()
        if not keys:
            await self.refresh_registry()
            keys = self.registry.active_keys()

        max_backfill = _env_int("SWEEP_BACKFILL_LIMIT", 50)

        async def open_times_after(
            instrument_id: str, interval: str, after: datetime | None
        ) -> list[datetime]:
            def _q() -> list[datetime]:
                with self._sync_conn() as conn:
                    return db.fetch_open_times_after(
                        conn, instrument_id, interval, after, max_backfill
                    )

            async with self._db_lock:
                return await asyncio.to_thread(_q)

        for instrument_id, interval in keys:
            cursor = self._cursors.get((instrument_id, interval))
            pending = await open_times_after(instrument_id, interval, cursor)
            if not pending:
                continue
            logger.info(
                "sweep catch-up %s %s: %d bar(s) after %s",
                instrument_id,
                interval,
                len(pending),
                cursor,
            )
            for ot in pending:
                await self.handle_candle_async(instrument_id, interval, ot)

    async def registry_refresh_loop(self) -> None:
        while not self._stop.is_set():
            try:
                await asyncio.wait_for(
                    self._stop.wait(), timeout=self.registry_refresh_sec
                )
                break
            except asyncio.TimeoutError:
                pass
            try:
                await self.refresh_registry()
            except Exception as exc:  # noqa: BLE001
                logger.warning("registry refresh failed: %s", exc)

    def request_stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        await self.refresh_registry()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, self.request_stop)
            except NotImplementedError:
                signal.signal(sig, lambda *_: self.request_stop())

        tasks = [
            asyncio.create_task(self.listen_loop(), name="listen"),
            asyncio.create_task(self.sweep_loop(), name="sweep"),
            asyncio.create_task(self.registry_refresh_loop(), name="registry"),
        ]
        logger.info(
            "strategy_runner started runner_id=%s bars_window=%s exec_timeout=%s",
            self.runner_id,
            self.bars_window,
            self.exec_timeout,
        )
        await self._stop.wait()
        logger.info("shutting down…")
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        # Allow in-flight DB work a short grace period
        try:
            await asyncio.wait_for(self._db_lock.acquire(), timeout=5.0)
            self._db_lock.release()
        except asyncio.TimeoutError:
            logger.warning("timed out waiting for in-flight DB work")
        logger.info("strategy_runner stopped")


def _parse_json(payload: str | None) -> dict[str, Any]:
    if not payload:
        return {}
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def main() -> None:
    app = RunnerApp()
    try:
        asyncio.run(app.run())
    except KeyboardInterrupt:
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
