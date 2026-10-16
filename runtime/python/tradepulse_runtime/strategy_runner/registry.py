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
    subscription_id: int | None = None
    subscription_public_id: str | None = None
    # 策略属主（ctx["indicator"] 只能引用其自定义指标的隔离边界；置于末尾不破坏既有按位传参）
    user_id: int | None = None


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
        for row in rows:
            item = ActiveStrategy(
                int(row["strategy_id"]),
                row["instrument_id"],
                row["interval"],
                row["source_text"],
                row.get("subscription_id"),
                row.get("subscription_public_id"),
                user_id=int(row["user_id"]),
            )
            all_items.append(item)
            by_key.setdefault((item.instrument_id, item.interval), []).append(item)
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

    def remove(self, strategy_id: int) -> None:
        """Evict a strategy immediately (e.g. after auto-ERROR)."""
        with self._lock:
            self._all = [s for s in self._all if s.strategy_id != strategy_id]
            self._by_key = {
                key: [s for s in items if s.strategy_id != strategy_id]
                for key, items in self._by_key.items()
                if any(s.strategy_id != strategy_id for s in items)
            }
            # Drop empty keys
            self._by_key = {k: v for k, v in self._by_key.items() if v}
