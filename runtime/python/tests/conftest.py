from __future__ import annotations

import copy
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from typing import Iterator
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

# The module-level `app` in public_api.main must be importable without deploying
# secrets; these tests always build apps with explicit Settings.
os.environ.setdefault("TRADEPULSE_ALLOW_DEV_DEFAULTS", "1")

from tradepulse_runtime.public_api.config import Settings
from tradepulse_runtime.public_api.main import create_app
from tradepulse_runtime.public_api.models import RefreshSession, User
from tradepulse_runtime.public_api.store import (
    AuthStore,
    DuplicateEmail,
    DuplicateWatchlistGroup,
)

TEST_JWT_SECRET = "test-secret-at-least-32-chars-long!!"


class MemoryAuthStore:
    """In-process AuthStore; transaction semantics are modelled by the factory."""

    def __init__(self) -> None:
        self.users: dict[int, User] = {}
        self.sessions: dict[int, RefreshSession] = {}
        self._user_seq = 0
        self._session_seq = 0
        self.ping_error: Exception | None = None
        self.schema_ready_flag = True
        self.insert_raises_duplicate = False
        self.instruments: list[dict] = []
        self.instrument_categories: list[tuple[str, str, datetime]] = []
        self.categories: dict[str, dict] = {}
        self.candles: list[dict] = []
        self.watchlist_groups: list[dict] = []
        self.watchlist_items: list[dict] = []
        self._group_seq = 0
        self._item_seq = 0
        self.query_counts = {"find_instrument": 0, "find_instruments": 0}
        self.strategies: list[dict] = []
        self.strategy_versions: list[dict] = []
        self.strategy_subscriptions: list[dict] = []
        self.custom_indicators: list[dict] = []
        self.backtest_jobs: list[dict] = []
        self.notifications: list[tuple[str, str]] = []

    def add_user(self, user: User) -> User:
        self._user_seq += 1
        user.id = self._user_seq
        self.users[user.id] = user
        return user

    def find_user_by_email(self, email: str) -> User | None:
        return next((u for u in self.users.values() if u.email.lower() == email.lower()), None)

    def find_user_by_public_id(self, public_id: UUID) -> User | None:
        return next((u for u in self.users.values() if u.public_id == public_id), None)

    def find_user_by_id(self, user_id: int) -> User | None:
        return self.users.get(user_id)

    def find_user_by_id_for_update(self, user_id: int) -> User | None:
        return self.users.get(user_id)

    def insert_user(self, user: User) -> User:
        if self.insert_raises_duplicate:
            raise DuplicateEmail(user.email)
        return self.add_user(user)

    def update_password(self, user_id: int, password_hash: str, updated_at: datetime) -> None:
        self.users[user_id].password_hash = password_hash
        self.users[user_id].updated_at = updated_at

    def bump_token_version(self, user_id: int, updated_at: datetime) -> int:
        user = self.users[user_id]
        user.token_version += 1
        user.updated_at = updated_at
        return user.token_version

    def insert_refresh(self, session: RefreshSession) -> RefreshSession:
        self._session_seq += 1
        session.id = self._session_seq
        self.sessions[session.id] = session
        return session

    def find_refresh_by_hash(self, token_hash: str) -> RefreshSession | None:
        return next((s for s in self.sessions.values() if s.token_hash == token_hash), None)

    def find_refresh_by_hash_for_update(self, token_hash: str) -> RefreshSession | None:
        return self.find_refresh_by_hash(token_hash)

    def revoke_refresh(self, session_id: int, revoked_at: datetime) -> None:
        self.sessions[session_id].revoked_at = revoked_at

    def revoke_all_active(self, user_id: int, revoked_at: datetime) -> None:
        for session in self.sessions.values():
            if session.user_id == user_id and session.revoked_at is None:
                session.revoked_at = revoked_at

    def ping(self) -> None:
        if self.ping_error is not None:
            raise self.ping_error

    def schema_ready(self) -> bool:
        return self.schema_ready_flag

    def _filtered_instruments(self, asset_class: str, q: str | None, category_id: str | None):
        rows = [
            item
            for item in self.instruments
            if item["asset_class"] == asset_class and item["status"] != "DELISTED"
        ]
        if q:
            needle = q.lower()
            rows = [
                item
                for item in rows
                if needle in item["symbol"].lower()
                or needle in item["name"].lower()
                or needle in item["instrument_id"].lower()
            ]
        if category_id:
            linked = {
                instrument_id
                for linked_category, instrument_id, _ in self.instrument_categories
                if linked_category == category_id
            }
            rows = [item for item in rows if item["instrument_id"] in linked]
        return sorted(rows, key=lambda item: item["symbol"])

    def search_instruments(self, asset_class, q, category_id, limit, offset):
        return self._filtered_instruments(asset_class, q, category_id)[offset : offset + limit]

    def count_instruments(self, asset_class, q, category_id):
        return len(self._filtered_instruments(asset_class, q, category_id))

    def find_instrument(self, instrument_id: str):
        self.query_counts["find_instrument"] += 1
        return next(
            (item for item in self.instruments if item["instrument_id"] == instrument_id), None
        )

    def find_instruments(self, instrument_ids: list[str]):
        self.query_counts["find_instruments"] += 1
        wanted = set(instrument_ids)
        return {
            item["instrument_id"]: item
            for item in self.instruments
            if item["instrument_id"] in wanted
        }

    def insert_instrument(
        self, instrument_id, asset_class, venue, symbol, name, base_currency,
        quote_currency, product_type, status, now,
    ):
        self.instruments.append(
            {
                "instrument_id": instrument_id,
                "asset_class": asset_class,
                "venue": venue,
                "symbol": symbol,
                "name": name,
                "base_currency": base_currency,
                "quote_currency": quote_currency,
                "product_type": product_type,
                "status": status,
            }
        )

    def upsert_candle(
        self, instrument_id, venue, interval, open_time, values, source, as_of,
        *, compare_source=False
    ):
        existing = next(
            (
                candle
                for candle in self.candles
                if candle["instrument_id"] == instrument_id
                and candle["venue"] == venue
                and candle["interval"] == interval
                and candle["open_time"] == open_time
            ),
            None,
        )
        opened, high, low, close, volume = values
        if existing is not None:
            if (
                existing["open"] == opened
                and existing["high"] == high
                and existing["low"] == low
                and existing["close"] == close
                and existing["volume"] == volume
                and (not compare_source or existing["source"] == source)
            ):
                return False
            existing.update(
                open=opened, high=high, low=low, close=close, volume=volume,
                source=source, as_of=as_of,
            )
            return True
        self.candles.append(
            {
                "instrument_id": instrument_id,
                "venue": venue,
                "interval": interval,
                "open_time": open_time,
                "open": opened,
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
                "source": source,
                "as_of": as_of,
            }
        )
        return True

    def latest_candle_open_time(self, instrument_id, venue, interval):
        values = [
            candle["open_time"]
            for candle in self.candles
            if candle["instrument_id"] == instrument_id
            and candle["venue"] == venue
            and candle["interval"] == interval
        ]
        return max(values) if values else None

    def count_candles(self, instrument_id, venue, interval, start, end):
        return sum(
            1
            for candle in self.candles
            if candle["instrument_id"] == instrument_id
            and candle["venue"] == venue
            and candle["interval"] == interval
            and start <= candle["open_time"] <= end
        )

    def candles_between(self, instrument_id, venue, interval, start, end):
        rows = [
            candle
            for candle in self.candles
            if candle["instrument_id"] == instrument_id
            and candle["venue"] == venue
            and candle["interval"] == interval
            and start <= candle["open_time"] < end
        ]
        return sorted(rows, key=lambda candle: candle["open_time"])

    def notify(self, channel, payload):
        self.notifications.append((channel, payload))

    def instrument_exists(self, instrument_id: str) -> bool:
        return any(item["instrument_id"] == instrument_id for item in self.instruments)

    def find_categories_for_instrument(self, instrument_id: str) -> list[dict]:
        links = sorted(
            (link for link in self.instrument_categories if link[1] == instrument_id),
            key=lambda link: link[2],
        )
        return [self.categories[category_id] for category_id, _, _ in links]

    def latest_candles(self, instrument_ids: list[str], bar_interval: str) -> dict[str, dict]:
        latest: dict[str, dict] = {}
        for candle in self.candles:
            if candle["interval"] != bar_interval or candle["instrument_id"] not in instrument_ids:
                continue
            current = latest.get(candle["instrument_id"])
            if current is None or candle["open_time"] > current["open_time"]:
                latest[candle["instrument_id"]] = candle
        return latest

    def candles_exist(self, instrument_id: str, bar_interval: str) -> bool:
        return any(
            candle["instrument_id"] == instrument_id and candle["interval"] == bar_interval
            for candle in self.candles
        )

    def candles_ascending(self, instrument_id: str, bar_interval: str) -> list[dict]:
        rows = [
            candle
            for candle in self.candles
            if candle["instrument_id"] == instrument_id
            and candle["interval"] == bar_interval
        ]
        return sorted(rows, key=lambda candle: candle["open_time"])

    def candles_newest(self, instrument_id: str, bar_interval: str, limit: int) -> list[dict]:
        rows = [
            candle
            for candle in self.candles
            if candle["instrument_id"] == instrument_id
            and candle["interval"] == bar_interval
        ]
        return sorted(rows, key=lambda candle: candle["open_time"], reverse=True)[:limit]

    def candles_before(
        self, instrument_id: str, bar_interval: str, before_open_time: datetime, limit: int
    ) -> list[dict]:
        rows = [
            candle
            for candle in self.candles
            if candle["instrument_id"] == instrument_id
            and candle["interval"] == bar_interval
            and candle["open_time"] < before_open_time
        ]
        return sorted(rows, key=lambda candle: candle["open_time"], reverse=True)[:limit]

    def candles_between_inclusive(
        self,
        instrument_id: str,
        bar_interval: str,
        from_time: datetime,
        to_time: datetime,
    ) -> list[dict]:
        rows = [
            candle
            for candle in self.candles
            if candle["instrument_id"] == instrument_id
            and candle["interval"] == bar_interval
            and from_time <= candle["open_time"] <= to_time
        ]
        return sorted(rows, key=lambda candle: candle["open_time"])

    def _category_rows(self, asset_class: str, scope: str | None, user_id: int):
        rows = [
            category
            for category in self.categories.values()
            if category["asset_class"] == asset_class
        ]
        if scope == "SYSTEM":
            rows = [row for row in rows if row["scope"] == "SYSTEM"]
        elif scope == "USER":
            rows = [
                row
                for row in rows
                if row["scope"] == "USER" and row.get("owner_user_id") == user_id
            ]
        else:
            rows = [
                row
                for row in rows
                if row["scope"] == "SYSTEM"
                or (row["scope"] == "USER" and row.get("owner_user_id") == user_id)
            ]
        for row in rows:
            row["instrument_count"] = sum(
                1
                for category_id, _, _ in self.instrument_categories
                if category_id == row["category_id"]
            )
        if scope:
            return sorted(rows, key=lambda row: (row["sort_order"], row["name"]))
        # Java concatenates the sorted SYSTEM list then the sorted USER list.
        return sorted(rows, key=lambda row: (row["scope"] != "SYSTEM", row["sort_order"], row["name"]))

    def list_categories(self, asset_class, scope, user_id):
        return self._category_rows(asset_class, scope, user_id)

    def find_category_for_user(self, category_id, user_id):
        category = self.categories.get(category_id)
        if category is None:
            return None
        if category["scope"] == "SYSTEM" or category.get("owner_user_id") == user_id:
            return category
        return None

    def find_category(self, category_id):
        return self.categories.get(category_id)

    def category_slug_exists(self, scope, asset_class, slug, user_id):
        return any(
            category["scope"] == scope
            and category["asset_class"] == asset_class
            and category["slug"] == slug
            and (scope == "SYSTEM" or category.get("owner_user_id") == user_id)
            for category in self.categories.values()
        )

    def category_id_exists(self, category_id):
        return category_id in self.categories

    def insert_category(self, category_id, scope, asset_class, owner_user_id, name, slug,
                        description, sort_order, now):
        self.categories[category_id] = {
            "category_id": category_id,
            "scope": scope,
            "asset_class": asset_class,
            "owner_user_id": owner_user_id,
            "name": name,
            "slug": slug,
            "description": description,
            "sort_order": sort_order,
            "created_at": now,
        }

    def update_category(self, category_id, name, description, sort_order, now):
        self.categories[category_id].update(
            name=name, description=description, sort_order=sort_order
        )

    def count_category_instruments(self, category_id):
        return sum(1 for link in self.instrument_categories if link[0] == category_id)

    def delete_category(self, category_id):
        self.categories.pop(category_id, None)
        self.instrument_categories = [
            link for link in self.instrument_categories if link[0] != category_id
        ]

    def category_membership_exists(self, category_id, instrument_id):
        return any(
            link[0] == category_id and link[1] == instrument_id
            for link in self.instrument_categories
        )

    def insert_category_membership(self, category_id, instrument_id, now):
        self.instrument_categories.append((category_id, instrument_id, now))

    def delete_category_membership(self, category_id, instrument_id):
        self.instrument_categories = [
            link
            for link in self.instrument_categories
            if not (link[0] == category_id and link[1] == instrument_id)
        ]

    def ensure_watchlist_group(self, user_id, name, now):
        if any(
            group["user_id"] == user_id and group["name"] == name
            for group in self.watchlist_groups
        ):
            return
        self._group_seq += 1
        self.watchlist_groups.append(
            {
                "id": self._group_seq,
                "user_id": user_id,
                "name": name,
                "sort_order": 0,
                "created_at": now,
                "updated_at": now,
            }
        )

    def list_watchlist_groups(self, user_id):
        rows = [group for group in self.watchlist_groups if group["user_id"] == user_id]
        return sorted(rows, key=lambda group: (group["sort_order"], group["name"]))

    def find_watchlist_group(self, user_id, group_id):
        return next(
            (
                group
                for group in self.watchlist_groups
                if group["id"] == group_id and group["user_id"] == user_id
            ),
            None,
        )

    def list_watchlist_items(self, group_id):
        rows = [item for item in self.watchlist_items if item["group_id"] == group_id]
        return sorted(rows, key=lambda item: item["added_at"], reverse=True)

    def insert_watchlist_group(self, user_id, name, sort_order, now):
        if any(
            group["user_id"] == user_id and group["name"] == name
            for group in self.watchlist_groups
        ):
            raise DuplicateWatchlistGroup(name)
        self._group_seq += 1
        row = {
            "id": self._group_seq,
            "user_id": user_id,
            "name": name,
            "sort_order": sort_order,
            "created_at": now,
            "updated_at": now,
        }
        self.watchlist_groups.append(row)
        return row

    def update_watchlist_group(self, group_id, name, sort_order, now):
        row = next(group for group in self.watchlist_groups if group["id"] == group_id)
        if any(
            group["id"] != group_id
            and group["user_id"] == row["user_id"]
            and group["name"] == name
            for group in self.watchlist_groups
        ):
            raise DuplicateWatchlistGroup(name)
        row.update(name=name, sort_order=sort_order, updated_at=now)
        return row

    def delete_watchlist_group(self, group_id):
        self.watchlist_groups = [
            group for group in self.watchlist_groups if group["id"] != group_id
        ]
        self.watchlist_items = [
            item for item in self.watchlist_items if item["group_id"] != group_id
        ]

    def find_watchlist_item(self, group_id, instrument_id):
        return next(
            (
                item
                for item in self.watchlist_items
                if item["group_id"] == group_id and item["instrument_id"] == instrument_id
            ),
            None,
        )

    def insert_watchlist_item(self, group_id, instrument_id, added_at):
        self._item_seq += 1
        row = {
            "id": self._item_seq,
            "group_id": group_id,
            "instrument_id": instrument_id,
            "added_at": added_at,
        }
        self.watchlist_items.append(row)
        return row

    def delete_watchlist_item(self, group_id, instrument_id):
        self.watchlist_items = [
            item
            for item in self.watchlist_items
            if not (item["group_id"] == group_id and item["instrument_id"] == instrument_id)
        ]

    def list_strategies(self, user_id):
        rows = [row for row in self.strategies if row["user_id"] == user_id]
        return sorted(rows, key=lambda row: row["updated_at"], reverse=True)

    def find_strategy_by_public_id(self, public_id):
        return next((row for row in self.strategies if row["public_id"] == public_id), None)

    def latest_strategy_versions(self, strategy_ids):
        latest: dict[int, dict] = {}
        for version in self.strategy_versions:
            if version["strategy_id"] not in strategy_ids:
                continue
            current = latest.get(version["strategy_id"])
            if current is None or version["version_no"] > current["version_no"]:
                latest[version["strategy_id"]] = version
        return latest

    def list_subscriptions_for_strategy(self, strategy_id):
        rows = [
            row for row in self.strategy_subscriptions if row["strategy_id"] == strategy_id
        ]
        return sorted(rows, key=lambda row: row["created_at"])

    def list_backtest_jobs(self, user_id, status):
        rows = [row for row in self.backtest_jobs if row["user_id"] == user_id]
        if status:
            rows = [row for row in rows if row["status"] == status]
        return sorted(rows, key=lambda row: row["created_at"], reverse=True)

    def find_backtest_job(self, user_id, public_id):
        return next(
            (
                row
                for row in self.backtest_jobs
                if row["user_id"] == user_id and row["public_id"] == public_id
            ),
            None,
        )

    def list_custom_indicators(self, user_id):
        rows = [row for row in self.custom_indicators if row["user_id"] == user_id]
        return sorted(rows, key=lambda row: row["updated_at"], reverse=True)

    def find_custom_indicator(self, user_id, public_id):
        return next(
            (
                row
                for row in self.custom_indicators
                if row["user_id"] == user_id and row["public_id"] == public_id
            ),
            None,
        )


class MemoryStoreFactory:
    """Models commit-on-context-exit plus rollback of uncommitted mutations."""

    def __init__(self, store: AuthStore) -> None:
        self.store = store
        self.events: list[str] = []
        self.commit_error: BaseException | None = None

    @contextmanager
    def open(self) -> Iterator[AuthStore]:
        snapshot = (
            copy.deepcopy(self.store.users),
            copy.deepcopy(self.store.sessions),
            self.store._user_seq,
            self.store._session_seq,
            copy.deepcopy(self.store.watchlist_groups),
            copy.deepcopy(self.store.watchlist_items),
            self.store._group_seq,
            self.store._item_seq,
        )
        try:
            yield self.store
        except BaseException:
            self._restore(snapshot)
            raise
        if self.commit_error is not None:
            error = self.commit_error
            self._restore(snapshot)
            raise error
        self.events.append("commit")

    def _restore(self, snapshot) -> None:
        (
            users,
            sessions,
            user_seq,
            session_seq,
            watchlist_groups,
            watchlist_items,
            group_seq,
            item_seq,
        ) = snapshot
        self.store.users = users
        self.store.sessions = sessions
        self.store._user_seq = user_seq
        self.store._session_seq = session_seq
        self.store.watchlist_groups = watchlist_groups
        self.store.watchlist_items = watchlist_items
        self.store._group_seq = group_seq
        self.store._item_seq = item_seq


def seed_instrument(
    store: MemoryAuthStore,
    *,
    instrument_id: str,
    asset_class: str = "CRYPTO",
    venue: str = "BINANCE",
    symbol: str | None = None,
    name: str | None = None,
    base_currency: str = "BTC",
    quote_currency: str = "USDT",
    product_type: str = "SPOT",
    status: str = "ACTIVE",
) -> dict:
    row = {
        "instrument_id": instrument_id,
        "asset_class": asset_class,
        "venue": venue,
        "symbol": symbol or instrument_id.split(":")[-1],
        "name": name or instrument_id,
        "base_currency": base_currency,
        "quote_currency": quote_currency,
        "product_type": product_type,
        "status": status,
    }
    store.instruments.append(row)
    return row


def seed_category(
    store: MemoryAuthStore,
    *,
    category_id: str,
    name: str,
    slug: str,
    scope: str = "SYSTEM",
    asset_class: str = "CRYPTO",
    description: str = "",
    sort_order: int = 0,
    owner_user_id: int | None = None,
    created_at: datetime | None = None,
) -> dict:
    row = {
        "category_id": category_id,
        "scope": scope,
        "asset_class": asset_class,
        "owner_user_id": owner_user_id,
        "name": name,
        "slug": slug,
        "description": description,
        "sort_order": sort_order,
        "created_at": created_at or datetime.now(timezone.utc),
    }
    store.categories[category_id] = row
    return row


def seed_watchlist_group(
    store: MemoryAuthStore,
    *,
    user_id: int,
    name: str,
    sort_order: int = 0,
    created_at: datetime | None = None,
) -> dict:
    store._group_seq += 1
    now = created_at or datetime.now(timezone.utc)
    row = {
        "id": store._group_seq,
        "user_id": user_id,
        "name": name,
        "sort_order": sort_order,
        "created_at": now,
        "updated_at": now,
    }
    store.watchlist_groups.append(row)
    return row


def add_watchlist_item(
    store: MemoryAuthStore,
    *,
    group_id: int,
    instrument_id: str,
    added_at: datetime,
) -> dict:
    row = {
        "id": len(store.watchlist_items) + 1,
        "group_id": group_id,
        "instrument_id": instrument_id,
        "added_at": added_at,
    }
    store.watchlist_items.append(row)
    return row


def seed_strategy(
    store: MemoryAuthStore,
    *,
    user_id: int,
    public_id: UUID,
    name: str,
    created_at: datetime,
    updated_at: datetime,
    instrument_id: str = "CRYPTO:BTCUSDT",
    asset_class: str = "CRYPTO",
    interval: str = "1h",
    status: str = "ACTIVE",
    error_count: int = 0,
    last_error: str | None = None,
    execution_json: dict | None = None,
) -> dict:
    row = {
        "id": len(store.strategies) + 1,
        "public_id": public_id,
        "user_id": user_id,
        "name": name,
        "asset_class": asset_class,
        "instrument_id": instrument_id,
        "interval": interval,
        "status": status,
        "error_count": error_count,
        "last_error": last_error,
        "execution_json": execution_json or {"mode": "OFF"},
        "created_at": created_at,
        "updated_at": updated_at,
    }
    store.strategies.append(row)
    return row


def seed_strategy_version(
    store: MemoryAuthStore,
    *,
    strategy: dict,
    version_no: int,
    created_at: datetime,
    dialect: str = "PYTHON",
    source_text: str = "def on_bar(ctx):\n    return 0\n",
    executable_source: str | None = None,
    transpile_status: str = "OK",
    transpile_error: str | None = None,
) -> dict:
    row = {
        "id": len(store.strategy_versions) + 1,
        "strategy_id": strategy["id"],
        "version_no": version_no,
        "dialect": dialect,
        "source_text": source_text,
        "executable_source": executable_source if executable_source is not None else source_text,
        "transpile_status": transpile_status,
        "transpile_error": transpile_error,
        "created_at": created_at,
    }
    store.strategy_versions.append(row)
    return row


def seed_backtest_job(
    store: MemoryAuthStore,
    *,
    user_id: int,
    public_id: UUID,
    created_at: datetime,
    updated_at: datetime,
    strategy_public_id: UUID | None = None,
    instrument_id: str = "CRYPTO:BTCUSDT",
    interval: str = "1h",
    status: str = "SUCCEEDED",
    initial_cash: Decimal = Decimal("10000"),
    **overrides,
) -> dict:
    row = {
        "id": len(store.backtest_jobs) + 1,
        "public_id": public_id,
        "user_id": user_id,
        "strategy_public_id": strategy_public_id,
        "instrument_id": instrument_id,
        "interval": interval,
        "start_time": datetime(2024, 1, 1, tzinfo=timezone.utc),
        "end_time": datetime(2024, 2, 1, tzinfo=timezone.utc),
        "initial_cash": initial_cash,
        "allow_gaps": False,
        "follow_live": False,
        "status": status,
        "params_hash": "hash",
        "data_as_of": datetime(2024, 2, 1, tzinfo=timezone.utc),
        "bar_count": 744,
        "error_message": None,
        "created_at": created_at,
        "updated_at": updated_at,
    }
    row.update(overrides)
    store.backtest_jobs.append(row)
    return row


def seed_custom_indicator(
    store: MemoryAuthStore,
    *,
    user_id: int,
    public_id: UUID,
    name: str,
    created_at: datetime,
    updated_at: datetime,
    description: str = "",
    overlay: bool = False,
    warmup: int = 250,
    params: list[dict] | None = None,
    series: list[dict] | None = None,
    status: str = "ACTIVE",
    last_error: str | None = None,
    source_text: str = "def compute(ctx):\n    return {}\n",
) -> dict:
    row = {
        "id": len(store.custom_indicators) + 1,
        "public_id": public_id,
        "user_id": user_id,
        "name": name,
        "description": description,
        "overlay": overlay,
        "warmup": warmup,
        "params_schema": params or [],
        "series": series or [],
        "status": status,
        "last_error": last_error,
        "source_text": source_text,
        "created_at": created_at,
        "updated_at": updated_at,
    }
    store.custom_indicators.append(row)
    return row


def seed_strategy_subscription(
    store: MemoryAuthStore,
    *,
    strategy: dict,
    public_id: UUID,
    created_at: datetime,
    instrument_id: str = "CRYPTO:ETHUSDT",
    interval: str = "4h",
    status: str = "PAUSED",
    execution_json: dict | None = None,
) -> dict:
    row = {
        "id": len(store.strategy_subscriptions) + 1,
        "strategy_id": strategy["id"],
        "public_id": public_id,
        "instrument_id": instrument_id,
        "interval": interval,
        "status": status,
        "execution_json": execution_json or {"mode": "OFF"},
        "created_at": created_at,
    }
    store.strategy_subscriptions.append(row)
    return row


def link_category(
    store: MemoryAuthStore,
    category_id: str,
    instrument_id: str,
    created_at: datetime | None = None,
) -> None:
    store.instrument_categories.append(
        (category_id, instrument_id, created_at or datetime.now(timezone.utc))
    )


def seed_candle(
    store: MemoryAuthStore,
    *,
    instrument_id: str,
    open_time: datetime,
    open: Decimal,
    close: Decimal,
    volume: Decimal,
    high: Decimal | None = None,
    low: Decimal | None = None,
    interval: str = "1d",
    venue: str = "BINANCE",
    source: str = "test",
    as_of: datetime | None = None,
) -> dict:
    row = {
        "instrument_id": instrument_id,
        "venue": venue,
        "interval": interval,
        "open_time": open_time,
        "open": open,
        "high": high if high is not None else max(open, close),
        "low": low if low is not None else min(open, close),
        "close": close,
        "volume": volume,
        "source": source,
        "as_of": as_of or open_time,
    }
    store.candles.append(row)
    return row


def make_user(
    store: MemoryAuthStore,
    *,
    email: str = "seed@tradepulse.local",
    password_hash: str,
    status: str = "ACTIVE",
    public_id: UUID | None = None,
    token_version: int = 0,
) -> User:
    now = datetime.now(timezone.utc)
    return store.add_user(
        User(
            id=None,
            public_id=public_id or UUID("11111111-1111-1111-1111-111111111111"),
            email=email,
            password_hash=password_hash,
            role="USER",
            status=status,
            token_version=token_version,
            created_at=now,
            updated_at=now,
        )
    )


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url="postgresql://test/test",
        jwt_secret=TEST_JWT_SECRET,
        bcrypt_rounds=4,
    )


@pytest.fixture
def store() -> MemoryAuthStore:
    return MemoryAuthStore()


@pytest.fixture
def app(settings: Settings, store: MemoryAuthStore):
    return create_app(settings, MemoryStoreFactory(store))


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)