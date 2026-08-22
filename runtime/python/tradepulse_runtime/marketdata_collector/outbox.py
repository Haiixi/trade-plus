from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import time

from .models import Candle


@dataclass(frozen=True)
class OutboxItem:
    key: tuple[str, str, str]
    payload: dict[str, str]


DEFAULT_MAX_ATTEMPTS = 20


class CandleOutbox:
    def __init__(self, path: Path, *, max_attempts: int = DEFAULT_MAX_ATTEMPTS):
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        path.parent.mkdir(parents=True, exist_ok=True)
        self._max_attempts = max_attempts
        self._connection = sqlite3.connect(path)
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA synchronous=FULL")
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS candle_outbox (
                symbol TEXT NOT NULL,
                interval TEXT NOT NULL,
                open_time TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                attempts INTEGER NOT NULL DEFAULT 0,
                next_attempt_at REAL NOT NULL DEFAULT 0,
                last_error TEXT,
                queued_at REAL NOT NULL,
                PRIMARY KEY (symbol, interval, open_time)
            )
            """
        )
        self._connection.commit()

    def close(self) -> None:
        self._connection.close()

    def enqueue_many(self, candles: list[Candle]) -> int:
        if not candles:
            return 0
        now = time.time()
        rows = [
            (
                candle.symbol,
                candle.interval,
                candle.open_time,
                json.dumps(candle.to_payload(), separators=(",", ":"), sort_keys=True),
                now,
            )
            for candle in candles
        ]
        with self._connection:
            self._connection.executemany(
                """
                INSERT INTO candle_outbox (
                    symbol, interval, open_time, payload_json, queued_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (symbol, interval, open_time) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    status = 'PENDING',
                    next_attempt_at = 0,
                    last_error = NULL,
                    queued_at = excluded.queued_at
                """,
                rows,
            )
        return len(rows)

    def pending(self, limit: int = 500) -> list[OutboxItem]:
        rows = self._connection.execute(
            """
            SELECT symbol, interval, open_time, payload_json
            FROM candle_outbox
            WHERE status = 'PENDING' AND next_attempt_at <= ?
            ORDER BY open_time DESC, symbol
            LIMIT ?
            """,
            (time.time(), limit),
        ).fetchall()
        return [
            OutboxItem(
                (str(row[0]), str(row[1]), str(row[2])),
                json.loads(str(row[3])),
            )
            for row in rows
        ]

    def acknowledge(self, keys: list[tuple[str, str, str]]) -> None:
        with self._connection:
            self._connection.executemany(
                "DELETE FROM candle_outbox WHERE symbol = ? AND interval = ? AND open_time = ?",
                keys,
            )

    def fail(
        self,
        keys: list[tuple[str, str, str]],
        error: str,
        *,
        retry_after_seconds: float,
        permanent: bool,
    ) -> None:
        """Record a failed flush.

        Non-permanent failures stay PENDING with backoff until the item has failed
        ``max_attempts`` times, then escalate to DEAD instead of retrying forever.
        """
        with self._connection:
            if permanent:
                self._connection.executemany(
                    """
                    UPDATE candle_outbox
                    SET status = 'DEAD', attempts = attempts + 1, next_attempt_at = 0,
                        last_error = ?
                    WHERE symbol = ? AND interval = ? AND open_time = ?
                    """,
                    [(error[:1000], *key) for key in keys],
                )
                return
            next_attempt_at = time.time() + retry_after_seconds
            self._connection.executemany(
                """
                UPDATE candle_outbox
                SET status = CASE WHEN attempts + 1 >= ? THEN 'DEAD' ELSE 'PENDING' END,
                    attempts = attempts + 1,
                    next_attempt_at = CASE WHEN attempts + 1 >= ? THEN 0 ELSE ? END,
                    last_error = ?
                WHERE symbol = ? AND interval = ? AND open_time = ?
                """,
                [
                    (self._max_attempts, self._max_attempts, next_attempt_at, error[:1000], *key)
                    for key in keys
                ],
            )

    def counts(self) -> tuple[int, int]:
        rows = dict(
            self._connection.execute(
                "SELECT status, COUNT(*) FROM candle_outbox GROUP BY status"
            ).fetchall()
        )
        return int(rows.get("PENDING", 0)), int(rows.get("DEAD", 0))

    def latest_pending_open_times(self) -> dict[str, datetime]:
        rows = self._connection.execute(
            """
            SELECT symbol, MAX(open_time)
            FROM candle_outbox
            WHERE status = 'PENDING'
            GROUP BY symbol
            """
        ).fetchall()
        return {
            str(symbol): datetime.fromisoformat(str(open_time).replace("Z", "+00:00"))
            for symbol, open_time in rows
        }

    def oldest_pending_open_times(self) -> dict[str, datetime]:
        rows = self._connection.execute(
            """
            SELECT symbol, MIN(open_time)
            FROM candle_outbox
            WHERE status = 'PENDING'
            GROUP BY symbol
            """
        ).fetchall()
        return {
            str(symbol): datetime.fromisoformat(str(open_time).replace("Z", "+00:00"))
            for symbol, open_time in rows
        }
