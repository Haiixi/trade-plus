"""Guards that keep destructive integration tests on a disposable database."""

from __future__ import annotations

import os
import re
import socket
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict

DISPOSABLE_TOKENS = {"test", "tests", "pir", "tmp", "temp", "disposable", "sandbox"}


def is_disposable_database_name(name: str) -> bool:
    return bool(DISPOSABLE_TOKENS & set(re.split(r"[^a-z0-9]+", name.lower())))


def _hosts(host: str) -> tuple[str, ...]:
    if not host or host.startswith("/"):
        return ("local",)
    resolved: set[str] = set()
    for item in host.split(","):
        item = item.strip()
        if not item or item.startswith("/"):
            resolved.add("local")
            continue
        try:
            addresses = {info[4][0] for info in socket.getaddrinfo(item, None)}
        except OSError:
            resolved.add(item.lower())
            continue
        if addresses and all(
            address in {"127.0.0.1", "::1"} for address in addresses
        ):
            resolved.add("local")
        else:
            resolved.update(addresses)
    return tuple(sorted(resolved))


def connection_identity(dsn: str) -> tuple[tuple[str, ...], int, str]:
    info = conninfo_to_dict(dsn)
    user = str(info.get("user") or "")
    return (
        _hosts(str(info.get("hostaddr") or info.get("host") or "")),
        int(info.get("port") or 5432),
        str(info.get("dbname") or user),
    )


def _connected_server(dsn: str) -> tuple:
    with psycopg.connect(dsn, connect_timeout=5) as conn:
        row = conn.execute(
            """
            SELECT current_database(), current_schema(),
                   COALESCE(host(inet_server_addr()), 'local'),
                   COALESCE(inet_server_port(), 0),
                   pg_postmaster_start_time()
            """
        ).fetchone()
    dbname, schema, address, port, started = row
    if address and (address in {"127.0.0.1", "::1"}):
        address = "local"
    return dbname, schema, address, port, started


class DisposableDatabaseGuard:
    """Session-wide ownership, name, and exclusivity checks for test DDL."""

    def __init__(self, dsn: str, shared_dsn: str | None = None) -> None:
        self._dsn = dsn
        self._shared_dsn = (shared_dsn or "").strip()
        self._conn: psycopg.Connection | None = None
        self._lock_key: str | None = None
        self._marker: str | None = None

    def __enter__(self) -> "DisposableDatabaseGuard":
        if self._shared_dsn:
            if connection_identity(self._dsn) == connection_identity(self._shared_dsn):
                raise RuntimeError(
                    "TRADEPULSE_TEST_PG_DSN must not target the worker/application database"
                )
            try:
                shared = _connected_server(self._shared_dsn)
            except Exception as ex:  # noqa: BLE001
                raise RuntimeError(
                    "cannot verify that the test database differs from PG_DSN"
                ) from ex
            if _connected_server(self._dsn) == shared:
                raise RuntimeError(
                    "TRADEPULSE_TEST_PG_DSN resolves to the worker/application database"
                )
        conn = psycopg.connect(self._dsn, autocommit=True)
        try:
            row = conn.execute(
                """
                SELECT current_database() AS name,
                       pg_get_userbyid(d.datdba) AS owner
                FROM pg_database d
                WHERE d.datname = current_database()
                """
            ).fetchone()
            name, owner = row
            if not is_disposable_database_name(name):
                raise RuntimeError(
                    f"refusing to write to {name!r}: database name must contain one of "
                    f"{sorted(DISPOSABLE_TOKENS)}"
                )
            # Ownership is the isolation contract; a superuser that does not own
            # the database must not run destructive DDL against it.
            if owner != conn.info.user:
                raise RuntimeError(
                    f"refusing to run DDL in {name!r}: connected role does not own the database"
                )
            lock_key = f"pir-public-api-tests:{name}"
            locked = conn.execute(
                "SELECT pg_try_advisory_lock(hashtext(%s)::bigint)", (lock_key,)
            ).fetchone()[0]
            if not locked:
                raise RuntimeError(
                    f"another PIR test run is using {name!r}; use a separate database"
                )
            # Prove this run can create and clean its own objects in the target.
            self._marker = uuid4().hex
            conn.execute("CREATE TABLE IF NOT EXISTS pir_test_guard (token text NOT NULL)")
            conn.execute("DELETE FROM pir_test_guard")
            conn.execute("INSERT INTO pir_test_guard (token) VALUES (%s)", (self._marker,))
        except BaseException:
            try:
                conn.execute("DROP TABLE IF EXISTS pir_test_guard")
            except Exception:  # noqa: BLE001 - best effort during failure
                pass
            conn.close()
            raise
        self._conn = conn
        self._lock_key = lock_key
        return self

    def __exit__(self, *exc_info) -> None:
        if self._conn is not None:
            if self._lock_key is not None:
                self._conn.execute(
                    "SELECT pg_advisory_unlock(hashtext(%s)::bigint)", (self._lock_key,)
                )
            self._conn.close()
            self._conn = None


def test_dsn() -> str:
    return os.environ.get("TRADEPULSE_TEST_PG_DSN", "")