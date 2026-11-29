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
from psycopg import sql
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
    "backtest_equity_points",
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
WATCHLIST_GROUP_UNIQUE_CONSTRAINT = "watchlist_groups_user_id_name_key"


def missing_schema_versions(installed: Iterable[str]) -> set[int]:
    """Return required Flyway versions absent from the installed history.

    Only exact whole versions count: a ``28.1`` migration does not satisfy V28,
    and a failed row never satisfies its version.
    """
    present: set[int] = set()
    for version in installed:
        text = str(version).strip()
        if text.isdigit():
            present.add(int(text))
    return set(REQUIRED_SCHEMA_VERSIONS) - present


class DuplicateEmail(Exception):
    """The database rejected an insert because the email already exists."""


class DuplicateWatchlistGroup(Exception):
    """The database rejected a group insert because the name already exists."""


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
        schema_row = self._conn.execute("SELECT current_schema() AS schema").fetchone()
        schema = schema_row["schema"] if schema_row else None
        if not schema:
            return False

        history = self._conn.execute(
            "SELECT to_regclass(format('%%I.%%I', %s::text, 'flyway_schema_history')) AS history",
            (schema,),
        ).fetchone()
        if not history or history["history"] is None:
            return False

        rows = self._conn.execute(
            sql.SQL("SELECT version, success FROM {}.flyway_schema_history").format(
                sql.Identifier(schema)
            )
        ).fetchall()
        # Failed rows are fatal even when Flyway left the version NULL.
        if any(not row["success"] for row in rows):
            return False
        installed = [
            row["version"] for row in rows if row["success"] and row["version"] is not None
        ]
        if missing_schema_versions(installed):
            return False

        present = self._conn.execute(
            """
            SELECT count(*) AS present
            FROM unnest(%s::text[]) AS t(name)
            WHERE to_regclass(format('%%I.%%I', %s::text, t.name)) IS NOT NULL
            """,
            (list(REQUIRED_TABLES), schema),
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

    def list_categories(
        self, asset_class: str, scope: str | None, user_id: int
    ) -> list[dict]:
        clauses = ["c.asset_class = %s"]
        params: list = [asset_class]
        if scope == "SYSTEM":
            clauses.append("c.scope = 'SYSTEM'")
            order = "c.sort_order ASC, c.name ASC"
        elif scope == "USER":
            clauses.append("c.scope = 'USER' AND c.owner_user_id = %s")
            params.append(user_id)
            order = "c.sort_order ASC, c.name ASC"
        else:
            # No filter: Java appends the sorted SYSTEM list, then the sorted
            # USER list, so every system category precedes user categories.
            clauses.append(
                "(c.scope = 'SYSTEM' OR (c.scope = 'USER' AND c.owner_user_id = %s))"
            )
            params.append(user_id)
            order = "CASE WHEN c.scope = 'SYSTEM' THEN 0 ELSE 1 END, c.sort_order ASC, c.name ASC"
        rows = self._conn.execute(
            f"""
            SELECT c.category_id, c.scope, c.asset_class, c.name, c.slug,
                   c.description, c.sort_order,
                   (SELECT count(*) FROM instrument_categories ic
                    WHERE ic.category_id = c.category_id) AS instrument_count
            FROM categories c
            WHERE {' AND '.join(clauses)}
            ORDER BY {order}
            """,
            tuple(params),
        ).fetchall()
        return list(rows)

    def find_category(self, category_id: str) -> dict | None:
        return self._conn.execute(
            """
            SELECT category_id, scope, asset_class, owner_user_id, name, slug,
                   description, sort_order, created_at, updated_at
            FROM categories
            WHERE category_id = %s
            """,
            (category_id,),
        ).fetchone()

    def category_slug_exists(
        self, scope: str, asset_class: str, slug: str, user_id: int
    ) -> bool:
        if scope == "SYSTEM":
            row = self._conn.execute(
                """
                SELECT 1 FROM categories
                WHERE scope = 'SYSTEM' AND asset_class = %s AND slug = %s
                """,
                (asset_class, slug),
            ).fetchone()
        else:
            row = self._conn.execute(
                """
                SELECT 1 FROM categories
                WHERE owner_user_id = %s AND asset_class = %s AND slug = %s
                """,
                (user_id, asset_class, slug),
            ).fetchone()
        return row is not None

    def category_id_exists(self, category_id: str) -> bool:
        return (
            self._conn.execute(
                "SELECT 1 FROM categories WHERE category_id = %s", (category_id,)
            ).fetchone()
            is not None
        )

    def insert_category(
        self,
        category_id: str,
        scope: str,
        asset_class: str,
        owner_user_id: int | None,
        name: str,
        slug: str,
        description: str,
        sort_order: int,
        now: datetime,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO categories (category_id, scope, asset_class, owner_user_id,
                name, slug, description, sort_order, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                category_id,
                scope,
                asset_class,
                owner_user_id,
                name,
                slug,
                description,
                sort_order,
                now,
                now,
            ),
        )

    def update_category(
        self, category_id: str, name: str, description: str, sort_order: int, now: datetime
    ) -> None:
        self._conn.execute(
            """
            UPDATE categories
            SET name = %s, description = %s, sort_order = %s, updated_at = %s
            WHERE category_id = %s
            """,
            (name, description, sort_order, now, category_id),
        )

    def count_category_instruments(self, category_id: str) -> int:
        row = self._conn.execute(
            "SELECT count(*) AS n FROM instrument_categories WHERE category_id = %s",
            (category_id,),
        ).fetchone()
        return int(row["n"])

    def delete_category(self, category_id: str) -> None:
        self._conn.execute(
            "DELETE FROM instrument_categories WHERE category_id = %s", (category_id,)
        )
        self._conn.execute("DELETE FROM categories WHERE category_id = %s", (category_id,))

    def category_membership_exists(self, category_id: str, instrument_id: str) -> bool:
        return (
            self._conn.execute(
                """
                SELECT 1 FROM instrument_categories
                WHERE category_id = %s AND instrument_id = %s
                """,
                (category_id, instrument_id),
            ).fetchone()
            is not None
        )

    def insert_category_membership(
        self, category_id: str, instrument_id: str, now: datetime
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO instrument_categories (category_id, instrument_id, source, created_at)
            VALUES (%s, %s, 'API', %s)
            """,
            (category_id, instrument_id, now),
        )

    def delete_category_membership(self, category_id: str, instrument_id: str) -> None:
        self._conn.execute(
            "DELETE FROM instrument_categories WHERE category_id = %s AND instrument_id = %s",
            (category_id, instrument_id),
        )

    def find_category_for_user(self, category_id: str, user_id: int) -> dict | None:
        row = self._conn.execute(
            """
            SELECT c.category_id, c.scope, c.asset_class, c.owner_user_id
            FROM categories c
            WHERE c.category_id = %s
              AND (c.scope = 'SYSTEM' OR (c.scope = 'USER' AND c.owner_user_id = %s))
            """,
            (category_id, user_id),
        ).fetchone()
        return row

    def ensure_watchlist_group(self, user_id: int, name: str, now: datetime) -> None:
        self._conn.execute(
            """
            INSERT INTO watchlist_groups (user_id, name, sort_order, created_at, updated_at)
            VALUES (%s, %s, 0, %s, %s)
            ON CONFLICT (user_id, name) DO NOTHING
            """,
            (user_id, name, now, now),
        )

    def list_watchlist_groups(self, user_id: int) -> list[dict]:
        return list(
            self._conn.execute(
                """
                SELECT id, user_id, name, sort_order, created_at, updated_at
                FROM watchlist_groups
                WHERE user_id = %s
                ORDER BY sort_order ASC, name ASC
                """,
                (user_id,),
            ).fetchall()
        )

    def find_watchlist_group(self, user_id: int, group_id: int) -> dict | None:
        return self._conn.execute(
            """
            SELECT id, user_id, name, sort_order, created_at, updated_at
            FROM watchlist_groups
            WHERE id = %s AND user_id = %s
            """,
            (group_id, user_id),
        ).fetchone()

    def list_watchlist_items(self, group_id: int) -> list[dict]:
        return list(
            self._conn.execute(
                """
                SELECT id, group_id, instrument_id, added_at
                FROM watchlist_items
                WHERE group_id = %s
                ORDER BY added_at DESC
                """,
                (group_id,),
            ).fetchall()
        )

    def insert_watchlist_group(
        self, user_id: int, name: str, sort_order: int, now: datetime
    ) -> dict:
        try:
            return self._conn.execute(
                """
                INSERT INTO watchlist_groups (user_id, name, sort_order, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id, user_id, name, sort_order, created_at, updated_at
                """,
                (user_id, name, sort_order, now, now),
            ).fetchone()
        except psycopg.errors.UniqueViolation as ex:
            if ex.diag.constraint_name == WATCHLIST_GROUP_UNIQUE_CONSTRAINT:
                raise DuplicateWatchlistGroup(name) from ex
            raise

    def update_watchlist_group(
        self, group_id: int, name: str, sort_order: int, now: datetime
    ) -> dict:
        try:
            return self._conn.execute(
                """
                UPDATE watchlist_groups
                SET name = %s, sort_order = %s, updated_at = %s
                WHERE id = %s
                RETURNING id, user_id, name, sort_order, created_at, updated_at
                """,
                (name, sort_order, now, group_id),
            ).fetchone()
        except psycopg.errors.UniqueViolation as ex:
            if ex.diag.constraint_name == WATCHLIST_GROUP_UNIQUE_CONSTRAINT:
                raise DuplicateWatchlistGroup(name) from ex
            raise

    def delete_watchlist_group(self, group_id: int) -> None:
        self._conn.execute("DELETE FROM watchlist_groups WHERE id = %s", (group_id,))

    def find_watchlist_item(self, group_id: int, instrument_id: str) -> dict | None:
        return self._conn.execute(
            """
            SELECT id, group_id, instrument_id, added_at
            FROM watchlist_items
            WHERE group_id = %s AND instrument_id = %s
            """,
            (group_id, instrument_id),
        ).fetchone()

    def insert_watchlist_item(
        self, group_id: int, instrument_id: str, added_at: datetime
    ) -> dict:
        return self._conn.execute(
            """
            INSERT INTO watchlist_items (group_id, instrument_id, added_at)
            VALUES (%s, %s, %s)
            RETURNING id, group_id, instrument_id, added_at
            """,
            (group_id, instrument_id, added_at),
        ).fetchone()

    def delete_watchlist_item(self, group_id: int, instrument_id: str) -> None:
        self._conn.execute(
            "DELETE FROM watchlist_items WHERE group_id = %s AND instrument_id = %s",
            (group_id, instrument_id),
        )

    def instrument_exists(self, instrument_id: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM instruments WHERE instrument_id = %s", (instrument_id,)
        ).fetchone()
        return row is not None

    def find_instruments(self, instrument_ids: list[str]) -> dict[str, dict]:
        if not instrument_ids:
            return {}
        rows = self._conn.execute(
            f"SELECT {_INSTRUMENT_COLUMNS} FROM instruments WHERE instrument_id = ANY(%s)",
            (instrument_ids,),
        ).fetchall()
        return {row["instrument_id"]: row for row in rows}

    def insert_instrument(
        self,
        instrument_id: str,
        asset_class: str,
        venue: str,
        symbol: str,
        name: str,
        base_currency: str,
        quote_currency: str,
        product_type: str,
        status: str,
        now: datetime,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO instruments (instrument_id, asset_class, venue, symbol, name,
                base_currency, quote_currency, product_type, status, created_at, updated_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                instrument_id,
                asset_class,
                venue,
                symbol,
                name,
                base_currency,
                quote_currency,
                product_type,
                status,
                now,
                now,
            ),
        )

    def upsert_candle(
        self,
        instrument_id: str,
        venue: str,
        interval: str,
        open_time: datetime,
        values: tuple,
        source: str,
        as_of: datetime,
        *,
        compare_source: bool = False,
    ) -> bool:
        source_predicate = (
            "\n               OR candles.source IS DISTINCT FROM EXCLUDED.source"
            if compare_source
            else ""
        )
        row = self._conn.execute(
            f"""
            INSERT INTO candles (
                instrument_id, venue, interval, open_time, open, high, low, close,
                volume, source, as_of
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (instrument_id, venue, interval, open_time) DO UPDATE SET
                open = EXCLUDED.open,
                high = EXCLUDED.high,
                low = EXCLUDED.low,
                close = EXCLUDED.close,
                volume = EXCLUDED.volume,
                source = EXCLUDED.source,
                as_of = EXCLUDED.as_of
            WHERE candles.open IS DISTINCT FROM EXCLUDED.open
               OR candles.high IS DISTINCT FROM EXCLUDED.high
               OR candles.low IS DISTINCT FROM EXCLUDED.low
               OR candles.close IS DISTINCT FROM EXCLUDED.close
               OR candles.volume IS DISTINCT FROM EXCLUDED.volume{source_predicate}
            RETURNING id
            """,
            (instrument_id, venue, interval, open_time, *values, source, as_of),
        ).fetchone()
        return row is not None

    def latest_candle_open_time(
        self, instrument_id: str, venue: str, interval: str
    ) -> datetime | None:
        row = self._conn.execute(
            """
            SELECT open_time FROM candles
            WHERE instrument_id = %s AND venue = %s AND interval = %s
            ORDER BY open_time DESC LIMIT 1
            """,
            (instrument_id, venue, interval),
        ).fetchone()
        return row["open_time"] if row else None

    def count_candles(
        self,
        instrument_id: str,
        venue: str,
        interval: str,
        start: datetime,
        end: datetime,
    ) -> int:
        row = self._conn.execute(
            """
            SELECT count(*) AS n FROM candles
            WHERE instrument_id = %s AND venue = %s AND interval = %s
              AND open_time >= %s AND open_time <= %s
            """,
            (instrument_id, venue, interval, start, end),
        ).fetchone()
        return int(row["n"])

    def candles_between(
        self,
        instrument_id: str,
        venue: str,
        interval: str,
        start: datetime,
        end: datetime,
    ) -> list[dict]:
        return list(
            self._conn.execute(
                """
                SELECT open_time, open, high, low, close, volume, as_of
                FROM candles
                WHERE instrument_id = %s AND venue = %s AND interval = %s
                  AND open_time >= %s AND open_time < %s
                ORDER BY open_time ASC
                """,
                (instrument_id, venue, interval, start, end),
            ).fetchall()
        )

    # Read paths behind GET /api/v1/marketdata/candles (Java CandleRepository):
    # like Java, they filter by instrument_id and interval only, never venue.

    def candles_exist(self, instrument_id: str, bar_interval: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM candles WHERE instrument_id = %s AND interval = %s LIMIT 1",
            (instrument_id, bar_interval),
        ).fetchone()
        return row is not None

    def candles_ascending(self, instrument_id: str, bar_interval: str) -> list[dict]:
        return list(
            self._conn.execute(
                f"""
                SELECT {_CANDLE_COLUMNS} FROM candles
                WHERE instrument_id = %s AND interval = %s
                ORDER BY open_time ASC
                """,
                (instrument_id, bar_interval),
            ).fetchall()
        )

    def candles_newest(self, instrument_id: str, bar_interval: str, limit: int) -> list[dict]:
        # Newest-first page; callers reverse when ascending order is required.
        return list(
            self._conn.execute(
                f"""
                SELECT {_CANDLE_COLUMNS} FROM candles
                WHERE instrument_id = %s AND interval = %s
                ORDER BY open_time DESC
                LIMIT %s
                """,
                (instrument_id, bar_interval, limit),
            ).fetchall()
        )

    def candles_before(
        self, instrument_id: str, bar_interval: str, before_open_time: datetime, limit: int
    ) -> list[dict]:
        # Newest-first bars strictly before before_open_time; callers reverse.
        return list(
            self._conn.execute(
                f"""
                SELECT {_CANDLE_COLUMNS} FROM candles
                WHERE instrument_id = %s AND interval = %s AND open_time < %s
                ORDER BY open_time DESC
                LIMIT %s
                """,
                (instrument_id, bar_interval, before_open_time, limit),
            ).fetchall()
        )

    def candles_between_inclusive(
        self,
        instrument_id: str,
        bar_interval: str,
        from_time: datetime,
        to_time: datetime,
    ) -> list[dict]:
        # Spring Data OpenTimeBetween includes both endpoints.
        return list(
            self._conn.execute(
                f"""
                SELECT {_CANDLE_COLUMNS} FROM candles
                WHERE instrument_id = %s AND interval = %s
                  AND open_time >= %s AND open_time <= %s
                ORDER BY open_time ASC
                """,
                (instrument_id, bar_interval, from_time, to_time),
            ).fetchall()
        )

    def notify(self, channel: str, payload: str) -> None:
        self._conn.execute("SELECT pg_notify(%s, %s)", (channel, payload))

    def list_backtest_jobs(self, user_id: int, status: str | None) -> list[dict]:
        clauses = ["j.user_id = %s"]
        params: list = [user_id]
        if status:
            clauses.append("j.status = %s")
            params.append(status)
        return list(
            self._conn.execute(
                f"""
                SELECT j.id, j.public_id, j.instrument_id, j.interval, j.start_time,
                       j.end_time, j.initial_cash, j.allow_gaps, j.follow_live, j.status,
                       j.params_hash, j.data_as_of, j.bar_count, j.error_message,
                       j.created_at, j.updated_at, s.public_id AS strategy_public_id
                FROM backtest_jobs j
                LEFT JOIN strategies s ON s.id = j.strategy_id
                WHERE {' AND '.join(clauses)}
                ORDER BY j.created_at DESC
                """,
                tuple(params),
            ).fetchall()
        )

    def find_backtest_job(self, user_id: int, public_id: UUID) -> dict | None:
        return self._conn.execute(
            """
            SELECT j.id, j.public_id, j.instrument_id, j.interval, j.start_time,
                   j.end_time, j.initial_cash, j.allow_gaps, j.follow_live, j.status,
                   j.params_hash, j.data_as_of, j.bar_count, j.error_message,
                   j.created_at, j.updated_at, s.public_id AS strategy_public_id
            FROM backtest_jobs j
            LEFT JOIN strategies s ON s.id = j.strategy_id
            WHERE j.user_id = %s AND j.public_id = %s
            """,
            (user_id, public_id),
        ).fetchone()

    def list_custom_indicators(self, user_id: int) -> list[dict]:
        return list(
            self._conn.execute(
                """
                SELECT id, public_id, name, description, overlay, warmup,
                       params_schema, series, status, last_error, source_text,
                       created_at, updated_at
                FROM custom_indicators
                WHERE user_id = %s
                ORDER BY updated_at DESC
                """,
                (user_id,),
            ).fetchall()
        )

    def find_custom_indicator(self, user_id: int, public_id: UUID) -> dict | None:
        return self._conn.execute(
            """
            SELECT id, public_id, name, description, overlay, warmup,
                   params_schema, series, status, last_error, source_text,
                   created_at, updated_at
            FROM custom_indicators
            WHERE user_id = %s AND public_id = %s
            """,
            (user_id, public_id),
        ).fetchone()

    def list_strategies(self, user_id: int) -> list[dict]:
        return list(
            self._conn.execute(
                """
                SELECT id, public_id, name, asset_class, instrument_id, interval, status,
                       error_count, last_error, execution_json, created_at, updated_at
                FROM strategies
                WHERE user_id = %s
                ORDER BY updated_at DESC
                """,
                (user_id,),
            ).fetchall()
        )

    def find_strategy_by_public_id(self, public_id: UUID) -> dict | None:
        return self._conn.execute(
            """
            SELECT id, public_id, user_id, name, asset_class, instrument_id, interval, status,
                   error_count, last_error, execution_json, created_at, updated_at
            FROM strategies
            WHERE public_id = %s
            """,
            (public_id,),
        ).fetchone()

    def latest_strategy_versions(self, strategy_ids: list[int]) -> dict[int, dict]:
        if not strategy_ids:
            return {}
        rows = self._conn.execute(
            """
            SELECT DISTINCT ON (strategy_id)
                   id, strategy_id, version_no, dialect, source_text, executable_source,
                   transpile_status, transpile_error, created_at
            FROM strategy_versions
            WHERE strategy_id = ANY(%s)
            ORDER BY strategy_id, version_no DESC
            """,
            (strategy_ids,),
        ).fetchall()
        return {row["strategy_id"]: row for row in rows}

    def list_subscriptions_for_strategy(self, strategy_id: int) -> list[dict]:
        return list(
            self._conn.execute(
                """
                SELECT public_id, instrument_id, interval, status, execution_json
                FROM strategy_subscriptions
                WHERE strategy_id = %s
                ORDER BY created_at ASC
                """,
                (strategy_id,),
            ).fetchall()
        )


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