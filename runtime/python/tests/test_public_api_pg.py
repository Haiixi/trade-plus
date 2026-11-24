"""End-to-end auth against a migrated PostgreSQL database.

Runs only when ``TRADEPULSE_TEST_PG_DSN`` points at a disposable database with
V1-V28 applied. A shared ``PG_DSN`` (worker/application) is deliberately ignored
so a normal test run never writes to a real environment.
"""

from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from tradepulse_runtime.public_api.config import DEV_JWT_SECRET, Settings
from tradepulse_runtime.public_api.main import create_app
from tradepulse_runtime.public_api.security import hash_refresh_token

TEST_DSN = os.environ.get("TRADEPULSE_TEST_PG_DSN", "")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DSN, reason="TRADEPULSE_TEST_PG_DSN not set"),
]

SEED_EMAIL = "guojiawei@tradepulse.local"


def _settings(**overrides) -> Settings:
    values = {
        "database_url": TEST_DSN,
        "jwt_secret": DEV_JWT_SECRET,
        "bcrypt_rounds": 4,
        "startup_schema_check": True,
    }
    values.update(overrides)
    return Settings(**values)


def _client() -> TestClient:
    return TestClient(create_app(_settings()))


def _refresh_hashes(*tokens: dict | None) -> list[str]:
    return [hash_refresh_token(t["refreshToken"]) for t in tokens if t]


def _session_count(token_hash: str) -> int:
    with psycopg.connect(TEST_DSN) as conn:
        return conn.execute(
            "SELECT count(*) FROM refresh_sessions WHERE token_hash = %s", (token_hash,)
        ).fetchone()[0]


def _active_sessions(email: str) -> int:
    with psycopg.connect(TEST_DSN) as conn:
        return conn.execute(
            """
            SELECT count(*) FROM refresh_sessions rs
            JOIN users u ON u.id = rs.user_id
            WHERE u.email = %s AND rs.revoked_at IS NULL
            """,
            (email,),
        ).fetchone()[0]


def _cleanup(email: str, tokens: tuple[dict | None, ...] = ()) -> None:
    """Always runs: sessions by hash, then everything owned by the test email."""
    with psycopg.connect(TEST_DSN) as conn:
        for token_hash in _refresh_hashes(*tokens):
            conn.execute("DELETE FROM refresh_sessions WHERE token_hash = %s", (token_hash,))
        conn.execute(
            "DELETE FROM refresh_sessions WHERE user_id IN (SELECT id FROM users WHERE email = %s)",
            (email,),
        )
        conn.execute("DELETE FROM users WHERE email = %s", (email,))


def test_health_and_seed_login_against_migrated_database():
    client = _client()
    assert client.get("/actuator/health").json() == {"status": "UP"}

    response = client.post("/api/v1/auth/login", json={"email": SEED_EMAIL, "password": "123456"})
    assert response.status_code == 200, response.text
    tokens = response.json()
    try:
        assert _session_count(hash_refresh_token(tokens["refreshToken"])) == 1
    finally:
        with psycopg.connect(TEST_DSN) as conn:
            conn.execute(
                "DELETE FROM refresh_sessions WHERE token_hash = %s",
                (hash_refresh_token(tokens["refreshToken"]),),
            )


def test_register_rotate_and_cleanup():
    email = f"pir-auth-{uuid4()}@tradepulse.test"
    client = _client()
    tokens: dict | None = None
    rotated: dict | None = None
    try:
        registered = client.post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        )
        assert registered.status_code == 201, registered.text
        tokens = registered.json()

        # Commit happens before the 2xx response: another connection sees the row.
        with psycopg.connect(TEST_DSN) as conn:
            visible = conn.execute(
                "SELECT count(*) FROM users WHERE email = %s", (email,)
            ).fetchone()[0]
        assert visible == 1

        me = client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {tokens['accessToken']}"}
        )
        assert me.status_code == 200
        assert me.json()["email"] == email

        rotated_response = client.post(
            "/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]}
        )
        assert rotated_response.status_code == 200
        rotated = rotated_response.json()
        assert rotated["refreshToken"] != tokens["refreshToken"]

        replay = client.post(
            "/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]}
        )
        assert replay.status_code == 401
        assert replay.json()["code"] == "REFRESH_REVOKED"
    finally:
        _cleanup(email, (tokens, rotated))


def test_concurrent_refresh_produces_exactly_one_successor():
    email = f"pir-race-{uuid4()}@tradepulse.test"
    tokens: dict | None = None
    try:
        tokens = _client().post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        ).json()
        barrier = threading.Barrier(2)

        def refresh_once():
            barrier.wait()
            return _client().post(
                "/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]}
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(refresh_once) for _ in range(2)]
            responses = [future.result() for future in futures]

        statuses = sorted(response.status_code for response in responses)
        assert statuses == [200, 401]
        rejected = next(response for response in responses if response.status_code == 401)
        assert rejected.json()["code"] == "REFRESH_REVOKED"
        assert _active_sessions(email) == 1
    finally:
        _cleanup(email, (tokens,))


def test_concurrent_registration_maps_unique_violation_to_409():
    email = f"pir-dup-{uuid4()}@tradepulse.test"
    barrier = threading.Barrier(2)

    def register_once():
        barrier.wait()
        return _client().post("/api/v1/auth/register", json={"email": email, "password": "secret1"})

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(register_once) for _ in range(2)]
            responses = [future.result() for future in futures]

        statuses = sorted(response.status_code for response in responses)
        assert statuses == [201, 409]
        rejected = next(response for response in responses if response.status_code == 409)
        assert rejected.json()["code"] == "EMAIL_TAKEN"
    finally:
        _cleanup(email)


def test_instrument_endpoints_read_the_real_schema():
    suffix = uuid4().hex[:12]
    instrument_id = f"TEST:{suffix}"
    category_id = f"test-cat-{suffix}"
    client = _client()
    tokens = client.post(
        "/api/v1/auth/login", json={"email": SEED_EMAIL, "password": "123456"}
    ).json()
    headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
    try:
        with psycopg.connect(TEST_DSN) as conn:
            conn.execute(
                """
                INSERT INTO instruments (instrument_id, asset_class, venue, symbol, name,
                    base_currency, quote_currency, product_type, status, created_at, updated_at)
                VALUES (%s, 'CRYPTO', 'TEST', %s, 'Test Instrument', 'TST', 'USDT', 'SPOT',
                    'ACTIVE', now(), now())
                """,
                (instrument_id, f"TST{suffix}"),
            )
            conn.execute(
                """
                INSERT INTO categories (category_id, scope, asset_class, owner_user_id, name, slug,
                    description, sort_order, created_at, updated_at)
                VALUES (%s, 'SYSTEM', 'CRYPTO', NULL, 'Test Cat', %s, '', 0, now(), now())
                """,
                (category_id, f"test-cat-{suffix}"),
            )
            conn.execute(
                """
                INSERT INTO instrument_categories (category_id, instrument_id, source, created_at)
                VALUES (%s, %s, 'TEST', now())
                """,
                (category_id, instrument_id),
            )
            conn.execute(
                """
                INSERT INTO candles (instrument_id, venue, interval, open_time,
                    open, high, low, close, volume, source, as_of, created_at)
                VALUES (%s, 'TEST', '1d', '2024-01-02T00:00:00Z',
                    100, 110, 95, 108, 12.5, 'TEST', '2024-01-02T00:00:00Z', now())
                """,
                (instrument_id,),
            )

        listing = client.get(
            "/api/v1/marketdata/instruments",
            params={"assetClass": "CRYPTO", "q": suffix},
            headers=headers,
        )
        assert listing.status_code == 200, listing.text
        body = listing.json()
        assert body["total"] == 1
        assert body["items"][0]["instrumentId"] == instrument_id
        assert body["items"][0]["lastPrice"] == "108"
        assert body["items"][0]["changePct"] == "8"

        detail = client.get(
            f"/api/v1/marketdata/instruments/{instrument_id}", headers=headers
        )
        assert detail.status_code == 200
        assert detail.json()["categories"] == [
            {
                "categoryId": category_id,
                "scope": "SYSTEM",
                "assetClass": "CRYPTO",
                "name": "Test Cat",
                "slug": f"test-cat-{suffix}",
            }
        ]
    finally:
        with psycopg.connect(TEST_DSN) as conn:
            conn.execute("DELETE FROM candles WHERE instrument_id = %s", (instrument_id,))
            conn.execute(
                "DELETE FROM instrument_categories WHERE instrument_id = %s", (instrument_id,)
            )
            conn.execute("DELETE FROM categories WHERE category_id = %s", (category_id,))
            conn.execute("DELETE FROM instruments WHERE instrument_id = %s", (instrument_id,))
            conn.execute(
                "DELETE FROM refresh_sessions WHERE token_hash = %s",
                (hash_refresh_token(tokens["refreshToken"]),),
            )


def test_concurrent_login_and_password_change_has_no_stale_session():
    email = f"pir-pw-{uuid4()}@tradepulse.test"
    tokens: dict | None = None
    login_tokens: dict | None = None
    new_tokens: dict | None = None
    try:
        registration = _client().post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        )
        assert registration.status_code == 201, registration.text
        tokens = registration.json()
        authorization = {"Authorization": f"Bearer {tokens['accessToken']}"}
        barrier = threading.Barrier(2)

        def login_old():
            barrier.wait()
            return _client().post(
                "/api/v1/auth/login", json={"email": email, "password": "secret1"}
            )

        def change_password():
            barrier.wait()
            return _client().post(
                "/api/v1/auth/change-password",
                headers=authorization,
                json={"oldPassword": "secret1", "newPassword": "secret2"},
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            login_future = pool.submit(login_old)
            change_future = pool.submit(change_password)
            login_response = login_future.result()
            change_response = change_future.result()

        assert change_response.status_code == 204
        assert login_response.status_code in (200, 401)
        if login_response.status_code == 200:
            login_tokens = login_response.json()

        # A login that raced the change must not leave a valid old-password session.
        assert _active_sessions(email) == 0
        assert _client().post(
            "/api/v1/auth/login", json={"email": email, "password": "secret1"}
        ).status_code == 401

        new_login = _client().post(
            "/api/v1/auth/login", json={"email": email, "password": "secret2"}
        )
        assert new_login.status_code == 200
        new_tokens = new_login.json()
        assert _active_sessions(email) == 1
    finally:
        _cleanup(email, (tokens, login_tokens, new_tokens))