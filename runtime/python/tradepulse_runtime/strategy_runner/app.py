"""Strategy runner app: LISTEN + sweep + registry refresh loops."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
from datetime import datetime, timedelta, timezone
from typing import Any

import psycopg
from psycopg import AsyncConnection

from tradepulse_runtime.analysis.trend_core import core_interval_seconds
from tradepulse_runtime.strategy_runner import db
from tradepulse_runtime.strategy_runner.engine import handle_candle
from tradepulse_runtime.strategy_runner.registry import StrategyRegistry

logger = logging.getLogger("strategy_runner")


def _now() -> datetime:
    """UTC now (module-level so tests can monkeypatch it)."""
    return datetime.now(timezone.utc)


def _env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, str(default)))


def _env_float(name: str, default: float) -> float:
    return float(os.environ.get(name, str(default)))


def _parse_json(payload: str | None) -> dict[str, Any]:
    if not payload:
        return {}
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _parse_open_time(value: str | datetime) -> datetime:
    """Parse a bar open_time (ISO string or datetime) into an aware datetime."""
    if isinstance(value, datetime):
        ot = value
    else:
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        ot = datetime.fromisoformat(text)
    if ot.tzinfo is None:
        ot = ot.replace(tzinfo=timezone.utc)
    return ot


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
        self.max_attempts = max(1, _env_int("SWEEP_MAX_ATTEMPTS", 10))
        # Cold start only: bars whose close is older than this are skipped (not
        # evaluated), recording progress instead. 0 disables the skip (full replay).
        # Direct construction defaults to 0 (tests / review scripts keep full
        # replay); the formal runner process enables 300 via run() →
        # _apply_runtime_defaults() unless RUNNER_COLD_START_MAX_AGE_SEC is set.
        self.cold_start_max_age = _env_int("RUNNER_COLD_START_MAX_AGE_SEC", 0)
        self.registry = StrategyRegistry()
        # The cursor is *contiguous completed progress*: it only crosses bars that
        # were actually processed. Anything after it is still owed a decision,
        # whether it failed, was never notified, or arrived out of order.
        self._cursors: dict[tuple[str, str], datetime] = {}
        # Failed attempts per (instrument, interval) and formally received bar.
        # Three kinds of entries:
        # * forward (cursor exists and bar is after it): both a fence and an
        #   owed retry; the sweep walk lists and retries it.
        # * behind (no cursor yet, or bar at/before the cursor): owed retry
        #   only; it never blocks the cursor and the sweep's owed pass retries
        #   it.
        # * tombstone (``max_attempts`` reached): given up; a walk may cross it
        #   and it is never executed again. Crossing the cursor removes it.
        # Forward entries reaching ``max_attempts`` stop fencing (one poisoned
        # bar must not wedge the sweep forever).
        self._attempts: dict[tuple[str, str], dict[datetime, int]] = {}
        self._stop = asyncio.Event()
        self._db_lock = asyncio.Lock()

    def _apply_runtime_defaults(self) -> None:
        """正式 runner 进程默认值：未设置环境变量时启用冷启动跳过。

        strategy_runner.main → run() 的正式进程默认不回溯停机期间的旧 K 线
        （300 秒，与 Java tradepulse.execution.signal-plan-max-age-seconds 默认同值）；
        直接构造 RunnerApp 的测试 / 评审脚本不经过 run()，保持全量回放，除非显式
        设置 RUNNER_COLD_START_MAX_AGE_SEC。
        """
        if "RUNNER_COLD_START_MAX_AGE_SEC" not in os.environ:
            self.cold_start_max_age = 300

    def _sync_conn(self) -> psycopg.Connection:
        return db.connect(self.dsn)

    def _refresh_registry_sync(self) -> None:
        with self._sync_conn() as conn:
            self.registry.refresh(conn)

    def _handle_candle_sync(
        self, instrument_id: str, interval: str, open_time: str | datetime
    ) -> int | None:
        with self._sync_conn() as conn:
            n = handle_candle(
                conn,
                self.registry,
                instrument_id,
                interval,
                open_time,
                bars_window=self.bars_window,
                runner_id=self.runner_id,
                exec_timeout=self.exec_timeout,
            )
            if n is not None:
                try:
                    db.record_runner_progress(
                        conn, instrument_id, interval, _parse_open_time(open_time)
                    )
                except Exception as exc:  # noqa: BLE001 — progress is diagnostic only
                    logger.warning(
                        "record_runner_progress failed for %s %s %s: %s",
                        instrument_id,
                        interval,
                        open_time,
                        exc,
                    )
            return n

    def _is_cold_start_stale(self, ot: datetime, interval: str) -> bool:
        """True when a cold-start bar closed before now - cold_start_max_age."""
        if self.cold_start_max_age <= 0:
            return False
        period = core_interval_seconds(interval)
        if period <= 0:
            return False
        ot = _parse_open_time(ot)
        cutoff = _now() - timedelta(seconds=self.cold_start_max_age)
        return ot + timedelta(seconds=period) < cutoff

    def _cold_start_after(self, interval: str) -> datetime | None:
        """Lower bound for a cold-start sweep walk (None = walk from the start)."""
        if self.cold_start_max_age <= 0:
            return None
        period = core_interval_seconds(interval)
        if period <= 0:
            return None
        return _now() - timedelta(seconds=self.cold_start_max_age + 2 * period)

    async def _record_progress(
        self, instrument_id: str, interval: str, ot: datetime
    ) -> None:
        def _write() -> None:
            with self._sync_conn() as conn:
                db.record_runner_progress(conn, instrument_id, interval, ot)

        try:
            async with self._db_lock:
                await asyncio.to_thread(_write)
        except Exception as exc:  # noqa: BLE001 — progress is diagnostic only
            logger.warning(
                "record_runner_progress failed for %s %s %s: %s",
                instrument_id,
                interval,
                ot,
                exc,
            )

    async def _open_times_after(
        self,
        instrument_id: str,
        interval: str,
        after: datetime | None,
        limit: int,
    ) -> list[datetime]:
        def _query() -> list[datetime]:
            with self._sync_conn() as conn:
                return db.fetch_open_times_after(
                    conn, instrument_id, interval, after, limit
                )

        async with self._db_lock:
            return await asyncio.to_thread(_query)

    async def _process(
        self,
        instrument_id: str,
        interval: str,
        ot: datetime,
        *,
        listed: bool,
        retry_raise: bool,
        advance: bool = True,
    ) -> int:
        """Run one bar, tracking every formally received bar as owed until done.

        A bar is formally received when a notification names it or a walk/sweep
        lists it. If its processing fails it is booked in ``_attempts`` no
        matter where it sits relative to the cursor; the position only decides
        how it is retried:

        * after the cursor: the entry also fences later advances and the sweep
          walk lists and retries it;
        * at/before the cursor (including a cold-start event a later
          notification leapfrogged while the cursor was still empty): the entry
          never blocks the cursor and the sweep's owed pass retries it.
        """
        key = (instrument_id, interval)
        tracked = self._attempts.setdefault(key, {})
        if tracked.get(ot, 0) >= self.max_attempts:
            # Given up earlier: let the cursor cross it and never execute again.
            self._advance(key, ot)
            return 0
        if self._cursors.get(key) is None and self._is_cold_start_stale(ot, interval):
            # Cold start: notifications missed while stopped must not replay old
            # signals. Record progress only; do not evaluate or advance the
            # in-memory cursor.
            await self._record_progress(instrument_id, interval, ot)
            logger.info(
                "cold start skip %s %s %s: closed more than %ss ago; not evaluated",
                instrument_id,
                interval,
                ot,
                self.cold_start_max_age,
            )
            return 0
        try:
            async with self._db_lock:
                n = await asyncio.to_thread(
                    self._handle_candle_sync, instrument_id, interval, ot
                )
        except Exception:
            # Every formally received bar that failed is booked, regardless of
            # its position relative to the cursor: a late event, or a first
            # event that a later notification leapfrogged, is already behind
            # the walk's lower bound and would otherwise never be retried.
            # Re-read the bookkeeping after the await too: a concurrent event for
            # the same key may have emptied and dropped the dict we saw above, so
            # writing into that stale reference would lose this failure.
            attempts = self._attempts.setdefault(key, {})
            failed = attempts.get(ot, 0) + 1
            attempts[ot] = failed
            if failed >= self.max_attempts:
                logger.exception(
                    "giving up on %s %s %s after %d failed attempts; "
                    "its signals are lost",
                    instrument_id,
                    interval,
                    ot,
                    failed,
                )
                # A behind entry is never listed by a walk again (the query
                # starts after the cursor), so prune it now instead of leaving
                # a tombstone nobody visits. Forward tombstones stay until the
                # cursor crosses them so a walk can skip them.
                cursor = self._cursors.get(key)
                if cursor is not None and ot <= cursor:
                    attempts.pop(ot, None)
                    if not attempts:
                        self._attempts.pop(key, None)
                return 0
            if retry_raise:
                raise
            logger.exception(
                "handle_candle failed for %s %s %s (attempt %d/%d); sweep will retry",
                instrument_id,
                interval,
                ot,
                failed,
                self.max_attempts,
            )
            return 0
        if n is None:
            # The bar vanished from the window. A persistently missing listed bar
            # must not block the cursor forever, so count it like a failure. A
            # notified (unlisted) bar that is missing is not counted.
            if listed:
                attempts = self._attempts.setdefault(key, {})
                failed = attempts.get(ot, 0) + 1
                attempts[ot] = failed
                if failed >= self.max_attempts:
                    logger.warning(
                        "giving up on %s %s %s: bar not found in window after "
                        "%d sweeps; cursor will cross it",
                        instrument_id,
                        interval,
                        ot,
                        failed,
                    )
                    cursor = self._cursors.get(key)
                    if cursor is not None and ot <= cursor:
                        attempts.pop(ot, None)
                        if not attempts:
                            self._attempts.pop(key, None)
            return 0
        # Re-read after the await before touching bookkeeping (see above).
        current = self._attempts.get(key)
        if current is not None:
            current.pop(ot, None)
        cursor = self._cursors.get(key)
        if advance:
            self._advance(key, ot)
        elif cursor is not None and ot > cursor:
            # Page was truncated before the event: leave a fence so the next
            # sweep still walks this event instead of skipping over it.
            self._attempts.setdefault(key, {}).setdefault(ot, 0)
        return n

    def _advance(self, key: tuple[str, str], ot: datetime) -> None:
        """Move the contiguous-completed cursor to ``ot`` if no gap remains.

        The cursor must only cross bars that are done. A forward tracked bar
        between the cursor and ``ot`` that has not been given up is still owed,
        so the cursor stops short of it and a later sweep retries it. Owed
        entries behind ``ot`` are kept: they are not covered by the cursor and
        the sweep's owed pass still has to retry them. Only the completed entry
        itself and given-up tombstones below ``ot`` are cleared.
        """
        cursor = self._cursors.get(key)
        attempts = self._attempts.get(key) or {}
        if cursor is not None and any(
            count < self.max_attempts and cursor < t < ot
            for t, count in attempts.items()
        ):
            return
        if cursor is not None and ot <= cursor:
            return
        self._cursors[key] = ot
        for t in [
            t
            for t, count in attempts.items()
            if t == ot or (count >= self.max_attempts and t < ot)
        ]:
            del attempts[t]
        if not attempts:
            self._attempts.pop(key, None)

    async def handle_candle_async(
        self, instrument_id: str, interval: str, open_time: str | datetime
    ) -> int:
        ot = _parse_open_time(open_time)
        key = (instrument_id, interval)
        frontier = self._cursors.get(key)
        # Cold start (no cursor yet): walk from the freshness-window lower bound
        # so fresh bars before this first notification are not lost if the
        # notification beats the first sweep. The bound is only the query start,
        # never written into _cursors; bars after it but outside the freshness
        # window take _process's cold-start skip path (progress only).
        after = frontier if frontier is not None else self._cold_start_after(interval)
        total = 0
        max_backfill = _env_int("SWEEP_BACKFILL_LIMIT", 50)
        capped = False
        if after is not None and ot > after:
            # A notification may leapfrog gaps (missed notifications, failed
            # writes). Walk them in ascending order first so stateful strategies
            # see every bar before this event, then run the event itself.
            page = await self._open_times_after(
                instrument_id, interval, after, max_backfill
            )
            missed = [t for t in page if t < ot]
            if missed:
                logger.info(
                    "backfill %s %s: %d bar(s) before %s after %s",
                    instrument_id,
                    interval,
                    len(missed),
                    ot,
                    after,
                )
            for t in missed:
                total += await self._process(
                    instrument_id, interval, t, listed=True, retry_raise=False
                )
            # A full page that ends before the event means there may be more
            # unlisted bars in (frontier, ot): fence the event until they are swept.
            capped = (
                bool(page)
                and len(missed) == len(page)
                and len(page) >= max_backfill
            )
        total += await self._process(
            instrument_id,
            interval,
            ot,
            listed=False,
            retry_raise=True,
            advance=not capped,
        )
        return total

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

        for instrument_id, interval in keys:
            # One broken key must not starve the others, and the two passes
            # below are independent: a failure in either is isolated and the
            # other still runs.
            key = (instrument_id, interval)
            cursor = self._cursors.get(key)
            # (a) Owed pass: retry formally received bars that failed and sit
            # at/before the cursor. The walk only lists bars *after* the
            # cursor, so late events and a cold-start event a later
            # notification leapfrogged can only be recovered here. With no
            # cursor yet this pass is unnecessary: a walk from the empty
            # cursor lists every persisted bar, including the failed one.
            if cursor is not None:
                try:
                    owed = sorted(
                        t
                        for t, count in self._attempts.get(key, {}).items()
                        if count < self.max_attempts and t <= cursor
                    )
                    if owed:
                        logger.info(
                            "sweep retry %s %s: %d owed bar(s) at/before %s: %s",
                            instrument_id,
                            interval,
                            len(owed),
                            cursor,
                            ", ".join(str(t) for t in owed),
                        )
                    for ot in owed:
                        await self._process(
                            instrument_id,
                            interval,
                            ot,
                            listed=True,
                            retry_raise=True,
                        )
                except Exception as exc:  # noqa: BLE001 — per-pass isolation
                    logger.exception(
                        "sweep retry failed for %s %s: %s",
                        instrument_id,
                        interval,
                        exc,
                    )
            # (b) Forward walk: bars after the cursor, whether failed earlier or
            # never notified.
            try:
                cursor = self._cursors.get(key)
                after = (
                    cursor if cursor is not None else self._cold_start_after(interval)
                )
                pending = await self._open_times_after(
                    instrument_id, interval, after, max_backfill
                )
                if not pending:
                    continue
                logger.info(
                    "sweep catch-up %s %s: %d bar(s) after %s",
                    instrument_id,
                    interval,
                    len(pending),
                    after,
                )
                for ot in pending:
                    await self._process(
                        instrument_id,
                        interval,
                        ot,
                        listed=True,
                        retry_raise=True,
                    )
            except Exception as exc:  # noqa: BLE001 — per-key isolation
                logger.exception(
                    "sweep failed for %s %s: %s",
                    instrument_id,
                    interval,
                    exc,
                )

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
        self._apply_runtime_defaults()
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
