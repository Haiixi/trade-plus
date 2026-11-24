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
from tradepulse_runtime.public_api.store import AuthStore, DuplicateEmail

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
        return next(
            (item for item in self.instruments if item["instrument_id"] == instrument_id), None
        )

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
        users, sessions, user_seq, session_seq = snapshot
        self.store.users = users
        self.store.sessions = sessions
        self.store._user_seq = user_seq
        self.store._session_seq = session_seq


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
    created_at: datetime | None = None,
) -> dict:
    row = {
        "category_id": category_id,
        "scope": scope,
        "asset_class": asset_class,
        "name": name,
        "slug": slug,
        "created_at": created_at or datetime.now(timezone.utc),
    }
    store.categories[category_id] = row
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