"""Persistence boundary for auth users and refresh sessions.

Callers pass an open store that is bound to one explicit transaction; the
factory commits when the context exits, so routes must finish the use case
(and let it commit) before returning a success response.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
from typing import Iterable, Iterator, Protocol
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from tradepulse_runtime.public_api.models import RefreshSession, User

REQUIRED_SCHEMA_VERSION = 28
REQUIRED_SCHEMA_VERSIONS = frozenset(range(1, REQUIRED_SCHEMA_VERSION + 1))
REQUIRED_TABLES = (
    "users",
    "refresh_sessions",
    "instruments",
    "candles",
    "categories",
    "instrument_categories",
    "watchlist_groups",
    "watchlist_items",
    "strategies",
    "strategy_versions",
    "strategy_subscriptions",
    "strategy_books",
    "strategy_book_members",
    "backtest_jobs",
    "backtest_results",
    "accounts",
    "orders",
    "positions",
    "fills",
    "exchange_connections",
    "exchange_secrets",
    "custom_indicators",
    "indicator_series",
    "indicator_recompute_jobs",
    "agent_chat_sessions",
    "agent_chat_messages",
    "user_agent_settings",
    "risk_rules",
    "signals",
    "cn_marketdata_sync_runs",
    "cn_marketdata_sync_missing",
    "cn_market_sessions",
)
EMAIL_UNIQUE_CONSTRAINT = "users_email_key"


def missing_schema_versions(installed: Iterable[str]) -> set[int]:
    """Return required Flyway versions absent from the installed history."""
    present: set[int] = set()
    for version in installed:
        try:
            present.add(int(str(version).split(".")[0]))
        except (TypeError, ValueError):
            continue
    return set(REQUIRED_SCHEMA_VERSIONS) - present


class DuplicateEmail(Exception):
    """The database rejected an insert because the email already exists."""


class AuthStore(Protocol):
    def find_user_by_email(self, email: str) -> User | None: ...

    def find_user_by_public_id(self, public_id: UUID) -> User | None: ...

    def find_user_by_id(self, user_id: int) -> User | None: ...

    def find_user_by_id_for_update(self, user_id: int) -> User | None: ...

    def insert_user(self, user: User) -> User: ...

    def update_password(self, user_id: int, password_hash: str, updated_at: datetime) -> None: ...

    def bump_token_version(self, user_id: int, updated_at: datetime) -> int: ...

    def insert_refresh(self, session: RefreshSession) -> RefreshSession: ...

    def find_refresh_by_hash(self, token_hash: str) -> RefreshSession | None: ...

    def find_refresh_by_hash_for_update(self, token_hash: str) -> RefreshSession | None: ...

    def revoke_refresh(self, session_id: int, revoked_at: datetime) -> None: ...

    def revoke_all_active(self, user_id: int, revoked_at: datetime) -> None: ...

    def ping(self) -> None: ...

    def schema_ready(self) -> bool: ...


class StoreFactory(Protocol):
    def open(self) -> Iterator[AuthStore]: ...


_USER_COLUMNS = (
    "id, public_id, email, password_hash, role, status, token_version, created_at, updated_at"
)
_REFRESH_COLUMNS = "id, user_id, token_hash, expires_at, revoked_at, created_at"
_INSTRUMENT_COLUMNS = (
    "instrument_id, asset_class, venue, symbol, name, base_currency, "
    "quote_currency, product_type, status"
)
_CANDLE_COLUMNS = (
    "instrument_id, venue, interval, open_time, open, high, low, close, "
    "volume, source, as_of"
)


def _user(row: dict) -> User:
    return User(
        id=row["id"],
        public_id=row["public_id"],
        email=row["email"],
        password_hash=row["password_hash"],
        role=row["role"],
        status=row["status"],
        token_version=row["token_version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _session(row: dict) -> RefreshSession:
    return RefreshSession(
        id=row["id"],
        user_id=row["user_id"],
        token_hash=row["token_hash"],
        expires_at=row["expires_at"],
        revoked_at=row["revoked_at"],
        created_at=row["created_at"],
    )


class SqlAuthStore:
    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def find_user_by_email(self, email: str) -> User | None:
        row = self._conn.execute(
            f"SELECT {_USER_COLUMNS} FROM users WHERE lower(email) = lower(%s)", (email,)
        ).fetchone()
        return _user(row) if row else None

    def find_user_by_public_id(self, public_id: UUID) -> User | None:
        row = self._conn.execute(
            f"SELECT {_USER_COLUMNS} FROM users WHERE public_id = %s", (public_id,)
        ).fetchone()
        return _user(row) if row else None

    def find_user_by_id(self, user_id: int) -> User | None:
        row = self._conn.execute(
            f"SELECT {_USER_COLUMNS} FROM users WHERE id = %s", (user_id,)
        ).fetchone()
        return _user(row) if row else None

    def find_user_by_id_for_update(self, user_id: int) -> User | None:
        row = self._conn.execute(
            f"SELECT {_USER_COLUMNS} FROM users WHERE id = %s FOR UPDATE", (user_id,)
        ).fetchone()
        return _user(row) if row else None

    def insert_user(self, user: User) -> User:
        try:
            row = self._conn.execute(
                """
                INSERT INTO users (public_id, email, password_hash, role, status, token_version, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    user.public_id,
                    user.email,
                    user.password_hash,
                    user.role,
                    user.status,
                    user.token_version,
                    user.created_at,
                    user.updated_at,
                ),
            ).fetchone()
        except psycopg.errors.UniqueViolation as ex:
            if ex.diag.constraint_name == EMAIL_UNIQUE_CONSTRAINT:
                raise DuplicateEmail(user.email) from ex
            raise
        user.id = row["id"]
        return user

    def update_password(self, user_id: int, password_hash: str, updated_at: datetime) -> None:
        self._conn.execute(
            "UPDATE users SET password_hash = %s, updated_at = %s WHERE id = %s",
            (password_hash, updated_at, user_id),
        )

    def bump_token_version(self, user_id: int, updated_at: datetime) -> int:
        row = self._conn.execute(
            """
            UPDATE users SET token_version = token_version + 1, updated_at = %s
            WHERE id = %s
            RETURNING token_version
            """,
            (updated_at, user_id),
        ).fetchone()
        return row["token_version"]

    def insert_refresh(self, session: RefreshSession) -> RefreshSession:
        row = self._conn.execute(
            """
            INSERT INTO refresh_sessions (user_id, token_hash, expires_at, revoked_at, created_at)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                session.user_id,
                session.token_hash,
                session.expires_at,
                session.revoked_at,
                session.created_at,
            ),
        ).fetchone()
        session.id = row["id"]
        return session

    def find_refresh_by_hash(self, token_hash: str) -> RefreshSession | None:
        row = self._conn.execute(
            f"SELECT {_REFRESH_COLUMNS} FROM refresh_sessions WHERE token_hash = %s", (token_hash,)
        ).fetchone()
        return _session(row) if row else None

    def find_refresh_by_hash_for_update(self, token_hash: str) -> RefreshSession | None:
        row = self._conn.execute(
            f"SELECT {_REFRESH_COLUMNS} FROM refresh_sessions WHERE token_hash = %s FOR UPDATE",
            (token_hash,),
        ).fetchone()
        return _session(row) if row else None

    def revoke_refresh(self, session_id: int, revoked_at: datetime) -> None:
        self._conn.execute(
            "UPDATE refresh_sessions SET revoked_at = %s WHERE id = %s", (revoked_at, session_id)
        )

    def revoke_all_active(self, user_id: int, revoked_at: datetime) -> None:
        self._conn.execute(
            "UPDATE refresh_sessions SET revoked_at = %s WHERE user_id = %s AND revoked_at IS NULL",
            (revoked_at, user_id),
        )

    def ping(self) -> None:
        self._conn.execute("SELECT 1")

    def schema_ready(self) -> bool:
        row = self._conn.execute(
            "SELECT to_regclass('public.flyway_schema_history') AS history"
        ).fetchone()
        if not row or row["history"] is None:
            return False

        installed = self._conn.execute(
            "SELECT version FROM flyway_schema_history WHERE success AND version IS NOT NULL"
        ).fetchall()
        if missing_schema_versions(row["version"] for row in installed):
            return False

        present = self._conn.execute(
            """
            SELECT count(*) AS present
            FROM unnest(%s::text[]) AS t(name)
            WHERE to_regclass('public.' || t.name) IS NOT NULL
            """,
            (list(REQUIRED_TABLES),),
        ).fetchone()
        return bool(present) and present["present"] == len(REQUIRED_TABLES)

    def search_instruments(
        self,
        asset_class: str,
        q: str | None,
        category_id: str | None,
        limit: int,
        offset: int,
    ) -> list[dict]:
        where, params = _instrument_filters(asset_class, q, category_id)
        rows = self._conn.execute(
            f"""
            SELECT {_INSTRUMENT_COLUMNS} FROM instruments i
            WHERE {where}
            ORDER BY symbol ASC
            LIMIT %s OFFSET %s
            """,
            (*params, limit, offset),
        ).fetchall()
        return list(rows)

    def count_instruments(
        self, asset_class: str, q: str | None, category_id: str | None
    ) -> int:
        where, params = _instrument_filters(asset_class, q, category_id)
        row = self._conn.execute(
            f"SELECT count(*) AS total FROM instruments i WHERE {where}", params
        ).fetchone()
        return int(row["total"])

    def find_instrument(self, instrument_id: str) -> dict | None:
        row = self._conn.execute(
            f"SELECT {_INSTRUMENT_COLUMNS} FROM instruments WHERE instrument_id = %s",
            (instrument_id,),
        ).fetchone()
        return row

    def find_categories_for_instrument(self, instrument_id: str) -> list[dict]:
        return list(
            self._conn.execute(
                """
                SELECT c.category_id, c.scope, c.asset_class, c.name, c.slug
                FROM instrument_categories ic
                JOIN categories c ON c.category_id = ic.category_id
                WHERE ic.instrument_id = %s
                ORDER BY ic.created_at ASC
                """,
                (instrument_id,),
            ).fetchall()
        )

    def latest_candles(self, instrument_ids: list[str], bar_interval: str) -> dict[str, dict]:
        if not instrument_ids:
            return {}
        rows = self._conn.execute(
            f"""
            SELECT DISTINCT ON (instrument_id) {_CANDLE_COLUMNS}
            FROM candles
            WHERE interval = %s AND instrument_id = ANY(%s)
            ORDER BY instrument_id, open_time DESC
            """,
            (bar_interval, instrument_ids),
        ).fetchall()
        return {row["instrument_id"]: row for row in rows}


def _instrument_filters(
    asset_class: str, q: str | None, category_id: str | None
) -> tuple[str, tuple]:
    clauses = ["asset_class = %s", "status <> 'DELISTED'"]
    params: list = [asset_class]
    if q:
        clauses.append(
            "(lower(symbol) LIKE %s OR lower(name) LIKE %s OR lower(instrument_id) LIKE %s)"
        )
        like = f"%{q.lower()}%"
        params.extend([like, like, like])
    if category_id:
        clauses.append(
            "EXISTS (SELECT 1 FROM instrument_categories ic "
            "WHERE ic.instrument_id = i.instrument_id AND ic.category_id = %s)"
        )
        params.append(category_id)
    return " AND ".join(clauses), tuple(params)


class SqlStoreFactory:
    def __init__(self, dsn: str | None) -> None:
        self._dsn = dsn

    @contextmanager
    def open(self) -> Iterator[SqlAuthStore]:
        if not self._dsn:
            raise RuntimeError(
                "database is not configured (set SPRING_DATASOURCE_URL, "
                "TRADEPULSE_PUBLIC_API_DSN or PG_DSN)"
            )
        with psycopg.connect(self._dsn, row_factory=dict_row) as conn:
            with conn.transaction():
                yield SqlAuthStore(conn)