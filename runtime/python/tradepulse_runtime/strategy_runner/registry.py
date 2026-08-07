"""In-memory cache of ACTIVE strategies."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

import psycopg

from tradepulse_runtime.strategy_runner import db

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ActiveStrategy:
    strategy_id: int
    instrument_id: str
    interval: str
    source_text: str


class StrategyRegistry:
    """Thread-safe ACTIVE strategy cache refreshed from PG."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._by_key: dict[tuple[str, str], list[ActiveStrategy]] = {}
        self._all: list[ActiveStrategy] = []

    def refresh(self, conn: psycopg.Connection) -> None:
        rows = db.fetch_all_active_bindings(conn)
        by_key: dict[tuple[str, str], list[ActiveStrategy]] = {}
        all_items: list[ActiveStrategy] = []
        for strategy_id, instrument_id, interval, source_text in rows:
            item = ActiveStrategy(strategy_id, instrument_id, interval, source_text)
            all_items.append(item)
            by_key.setdefault((instrument_id, interval), []).append(item)
        with self._lock:
            self._by_key = by_key
            self._all = all_items
        logger.info("registry refreshed: %d ACTIVE strategies", len(all_items))

    def for_instrument(self, instrument_id: str, interval: str) -> list[ActiveStrategy]:
        with self._lock:
            return list(self._by_key.get((instrument_id, interval), []))

    def active_keys(self) -> list[tuple[str, str]]:
        with self._lock:
            return list(self._by_key.keys())

    def all_active(self) -> list[ActiveStrategy]:
        with self._lock:
            return list(self._all)
