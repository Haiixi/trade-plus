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
from psycopg import sql
from fastapi.testclient import TestClient
from pg_isolation import DisposableDatabaseGuard

from tradepulse_runtime.public_api.config import DEV_JWT_SECRET, Settings
from tradepulse_runtime.public_api.main import create_app
from tradepulse_runtime.public_api.security import hash_refresh_token

TEST_DSN = os.environ.get("TRADEPULSE_TEST_PG_DSN", "")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_DSN, reason="TRADEPULSE_TEST_PG_DSN not set"),
]


@pytest.fixture(scope="session", autouse=True)
def _disposable_database_guard():
    if not TEST_DSN:
        yield
        return
    with DisposableDatabaseGuard(TEST_DSN, os.environ.get("PG_DSN")):
        yield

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


def _token_version(email: str) -> int:
    with psycopg.connect(TEST_DSN) as conn:
        return conn.execute(
            "SELECT token_version FROM users WHERE email = %s", (email,)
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
        assert _token_version(email) == 1
    finally:
        _cleanup(email, (tokens, login_tokens, new_tokens))


def test_concurrent_logout_all_leaves_no_active_sessions():
    email = f"pir-logout-{uuid4()}@tradepulse.test"
    first: dict | None = None
    second: dict | None = None
    try:
        first = _client().post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        ).json()
        second = _client().post(
            "/api/v1/auth/login", json={"email": email, "password": "secret1"}
        ).json()
        assert _active_sessions(email) == 2
        barrier = threading.Barrier(2)

        def logout_all(tokens: dict):
            barrier.wait()
            return _client().post(
                "/api/v1/auth/logout-all",
                headers={"Authorization": f"Bearer {tokens['accessToken']}"},
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = [
                future.result()
                for future in (pool.submit(logout_all, first), pool.submit(logout_all, second))
            ]
        statuses = sorted(response.status_code for response in responses)
        # The second request may validate its token after the first commit bumped
        # token_version; 401 is then Java-correct.
        assert statuses in ([204, 204], [204, 401])
        assert _active_sessions(email) == 0
        # Tie the version to the number of committed logout-all calls.
        successes = sum(1 for status in statuses if status == 204)
        assert _token_version(email) == successes

        reused = _client().get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {first['accessToken']}"},
        )
        assert reused.status_code == 401
        assert reused.json()["code"] in {"TOKEN_VERSION_MISMATCH", "UNAUTHORIZED"}
    finally:
        _cleanup(email, (first, second))


def test_logout_all_after_first_commit_rejects_the_stale_token():
    email = f"pir-logout-seq-{uuid4()}@tradepulse.test"
    first: dict | None = None
    second: dict | None = None
    try:
        first = _client().post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        ).json()
        second = _client().post(
            "/api/v1/auth/login", json={"email": email, "password": "secret1"}
        ).json()
        committed = _client().post(
            "/api/v1/auth/logout-all",
            headers={"Authorization": f"Bearer {first['accessToken']}"},
        )
        assert committed.status_code == 204
        stale = _client().post(
            "/api/v1/auth/logout-all",
            headers={"Authorization": f"Bearer {second['accessToken']}"},
        )
        assert stale.status_code == 401
        assert stale.json()["code"] == "TOKEN_VERSION_MISMATCH"
        assert _active_sessions(email) == 0
    finally:
        _cleanup(email, (first, second))


def test_real_commit_failure_returns_500_and_persists_nothing():
    email = f"pir-commit-fail-{uuid4()}@tradepulse.test"
    suffix = uuid4().hex[:12]
    function_name = f"pir_fail_commit_{suffix}"
    trigger_name = f"pir_commit_fail_{suffix}"
    with psycopg.connect(TEST_DSN) as conn:
        conn.execute(
            sql.SQL(
                """
                CREATE FUNCTION {} () RETURNS trigger AS $$
                BEGIN
                  IF NEW.email LIKE 'pir-commit-fail-%' THEN
                    RAISE EXCEPTION 'simulated deferred commit failure';
                  END IF;
                  RETURN NEW;
                END $$ LANGUAGE plpgsql
                """
            ).format(sql.Identifier(function_name))
        )
        conn.execute(
            sql.SQL(
                """
                CREATE CONSTRAINT TRIGGER {}
                AFTER INSERT ON users
                DEFERRABLE INITIALLY DEFERRED
                FOR EACH ROW EXECUTE FUNCTION {} ()
                """
            ).format(sql.Identifier(trigger_name), sql.Identifier(function_name))
        )
    try:
        response = TestClient(create_app(_settings()), raise_server_exceptions=False).post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        )
        assert response.status_code == 500
        assert "accessToken" not in response.text
        with psycopg.connect(TEST_DSN) as conn:
            assert conn.execute(
                "SELECT count(*) FROM users WHERE email = %s", (email,)
            ).fetchone()[0] == 0
            assert conn.execute(
                "SELECT count(*) FROM refresh_sessions rs JOIN users u ON u.id = rs.user_id "
                "WHERE u.email = %s",
                (email,),
            ).fetchone()[0] == 0
    finally:
        with psycopg.connect(TEST_DSN) as conn:
            conn.execute(
                sql.SQL("DROP TRIGGER IF EXISTS {} ON users").format(
                    sql.Identifier(trigger_name)
                )
            )
            conn.execute(
                sql.SQL("DROP FUNCTION IF EXISTS {} ()").format(
                    sql.Identifier(function_name)
                )
            )


def test_second_test_run_on_the_same_database_is_rejected():
    with pytest.raises(RuntimeError, match="another PIR test run"):
        with DisposableDatabaseGuard(TEST_DSN):
            pass


def test_watchlist_group_writes_against_the_real_schema():
    email = f"pir-watch-{uuid4()}@tradepulse.test"
    instrument_id = f"TEST:{uuid4().hex[:12]}"
    tokens: dict | None = None
    group_id: str | None = None
    try:
        tokens = _client().post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        ).json()
        headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
        with psycopg.connect(TEST_DSN) as conn:
            conn.execute(
                """
                INSERT INTO instruments (instrument_id, asset_class, venue, symbol, name,
                    base_currency, quote_currency, product_type, status, created_at, updated_at)
                VALUES (%s, 'CRYPTO', 'TEST', %s, 'Watch Test', 'TST', 'USDT', 'SPOT',
                    'ACTIVE', now(), now())
                """,
                (instrument_id, instrument_id.split(":")[1]),
            )

        created = _client().post(
            "/api/v1/watchlists/groups",
            json={"name": "PIR Group", "sortOrder": 4},
            headers=headers,
        )
        assert created.status_code == 201, created.text
        group_id = created.json()["groupId"]

        duplicate = _client().post(
            "/api/v1/watchlists/groups", json={"name": "PIR Group"}, headers=headers
        )
        assert duplicate.status_code == 409
        assert duplicate.json()["code"] == "CONFLICT"

        added = _client().post(
            f"/api/v1/watchlists/groups/{group_id}/items",
            json={"instrumentId": instrument_id},
            headers=headers,
        )
        assert added.status_code == 201, added.text
        again = _client().post(
            f"/api/v1/watchlists/groups/{group_id}/items",
            json={"instrumentId": instrument_id},
            headers=headers,
        )
        assert again.status_code == 204

        listed = _client().get(
            f"/api/v1/watchlists/groups/{group_id}/items", headers=headers
        ).json()
        assert [item["instrumentId"] for item in listed["items"]] == [instrument_id]

        updated = _client().patch(
            f"/api/v1/watchlists/groups/{group_id}",
            json={"name": "PIR Group 2", "sortOrder": 9},
            headers=headers,
        )
        assert updated.status_code == 200
        assert updated.json()["name"] == "PIR Group 2"

        removed = _client().delete(
            f"/api/v1/watchlists/groups/{group_id}/items/{instrument_id}",
            headers=headers,
        )
        assert removed.status_code == 204
        assert (
            _client().get(f"/api/v1/watchlists/groups/{group_id}/items", headers=headers)
            .json()["items"]
            == []
        )

        deleted = _client().delete(
            f"/api/v1/watchlists/groups/{group_id}", headers=headers
        )
        assert deleted.status_code == 204
        group_id = None
    finally:
        with psycopg.connect(TEST_DSN) as conn:
            if group_id is not None:
                conn.execute("DELETE FROM watchlist_groups WHERE id = %s", (int(group_id),))
            conn.execute("DELETE FROM instruments WHERE instrument_id = %s", (instrument_id,))
        _cleanup(email, (tokens,))


def test_strategy_runner_consumes_the_same_database():
    from psycopg.rows import dict_row

    from tradepulse_runtime.strategy_runner.engine import handle_candle
    from tradepulse_runtime.strategy_runner.registry import StrategyRegistry

    email = f"pir-runner-{uuid4()}@tradepulse.test"
    suffix = uuid4().hex[:12]
    instrument_id = f"TEST:RUN{suffix}"
    tokens: dict | None = None
    try:
        tokens = _client().post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        ).json()
        with psycopg.connect(TEST_DSN, row_factory=dict_row) as conn:
            user_id = conn.execute(
                "SELECT id FROM users WHERE email = %s", (email,)
            ).fetchone()["id"]
            strategy_id = conn.execute(
                """
                INSERT INTO strategies (public_id, user_id, name, asset_class, instrument_id,
                    interval, status, error_count, execution_json, created_at, updated_at)
                VALUES (%s, %s, %s, 'CRYPTO', %s, '1h', 'ACTIVE', 0, '{"mode":"OFF"}', now(), now())
                RETURNING id
                """,
                (uuid4(), user_id, f"Runner {suffix}", instrument_id),
            ).fetchone()["id"]
            source = """
def on_bar(ctx):
    b = ctx["bar"]
    if float(b["close"]) > float(b["open"]):
        return {"side": "BUY", "strength": "1.0", "reason": "up-bar"}
    return {"side": "FLAT"}
"""
            conn.execute(
                """
                INSERT INTO strategy_versions (strategy_id, version_no, dialect, source_text,
                    executable_source, transpile_status, created_at)
                VALUES (%s, 1, 'PYTHON', %s, %s, 'OK', now())
                """,
                (strategy_id, source, source),
            )
            conn.execute(
                """
                INSERT INTO strategy_subscriptions (public_id, strategy_id, user_id,
                    instrument_id, interval, status, execution_json, created_at, updated_at)
                VALUES (%s, %s, %s, %s, '1h', 'ACTIVE', '{"mode":"OFF"}', now(), now())
                """,
                (uuid4(), strategy_id, user_id, instrument_id),
            )
            conn.execute(
                """
                INSERT INTO candles (instrument_id, venue, interval, open_time,
                    open, high, low, close, volume, source, as_of, created_at)
                VALUES (%s, 'TEST', '1h', '2024-01-02T00:00:00Z', 100, 110, 95, 108, 1,
                    'TEST', '2024-01-02T00:00:00Z', now())
                """,
                (instrument_id,),
            )
            conn.execute(
                """
                INSERT INTO instruments (instrument_id, asset_class, venue, symbol, name,
                    base_currency, quote_currency, product_type, status, created_at, updated_at)
                VALUES (%s, 'CRYPTO', 'TEST', %s, 'Runner Test', 'TST', 'USDT', 'SPOT',
                    'ACTIVE', now(), now())
                """,
                (instrument_id, f"RUN{suffix}"),
            )

            registry = StrategyRegistry()
            registry.refresh(conn)
            handle_candle(
                conn,
                registry,
                instrument_id,
                "1h",
                "2024-01-02T00:00:00Z",
                runner_id="pir-pg-test",
            )
            first = conn.execute(
                "SELECT count(*) AS n FROM signals WHERE strategy_id = %s",
                (strategy_id,),
            ).fetchone()["n"]
            handle_candle(
                conn,
                registry,
                instrument_id,
                "1h",
                "2024-01-02T00:00:00Z",
                runner_id="pir-pg-test",
            )
            second = conn.execute(
                "SELECT count(*) AS n FROM signals WHERE strategy_id = %s",
                (strategy_id,),
            ).fetchone()["n"]
        assert first == 1
        assert second == 1
    finally:
        with psycopg.connect(TEST_DSN) as conn:
            conn.execute(
                "DELETE FROM signals WHERE strategy_id IN "
                "(SELECT id FROM strategies WHERE name = %s)",
                (f"Runner {suffix}",),
            )
            conn.execute(
                "DELETE FROM strategy_subscriptions WHERE strategy_id IN "
                "(SELECT id FROM strategies WHERE name = %s)",
                (f"Runner {suffix}",),
            )
            conn.execute(
                "DELETE FROM strategy_versions WHERE strategy_id IN "
                "(SELECT id FROM strategies WHERE name = %s)",
                (f"Runner {suffix}",),
            )
            conn.execute("DELETE FROM strategies WHERE name = %s", (f"Runner {suffix}",))
            conn.execute("DELETE FROM candles WHERE instrument_id = %s", (instrument_id,))
            conn.execute("DELETE FROM instruments WHERE instrument_id = %s", (instrument_id,))
        _cleanup(email, (tokens,))


def test_custom_indicator_reads_against_the_real_schema():
    email = f"pir-indicator-{uuid4()}@tradepulse.test"
    public_id = uuid4()
    tokens: dict | None = None
    try:
        tokens = _client().post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        ).json()
        headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
        with psycopg.connect(TEST_DSN) as conn:
            conn.execute(
                """
                INSERT INTO custom_indicators (public_id, user_id, name, description, overlay,
                    warmup, params_schema, series, source_text, status, last_error, created_at, updated_at)
                SELECT %s, id, 'PG Indicator', 'desc', true, 20,
                    '[{"key":"fast","type":"int","default":9}]'::jsonb,
                    '[{"key":"line","type":"line","color":"#fff"}]'::jsonb,
                    'def compute(ctx): return {}', 'ACTIVE', NULL, now(), now()
                FROM users WHERE email = %s
                """,
                (public_id, email),
            )

        listed = _client().get("/api/v1/custom-indicators", headers=headers)
        assert listed.status_code == 200, listed.text
        assert [item["publicId"] for item in listed.json()] == [str(public_id)]

        detail = _client().get(
            f"/api/v1/custom-indicators/{public_id}", headers=headers
        )
        assert detail.status_code == 200
        body = detail.json()
        assert body["name"] == "PG Indicator"
        assert body["overlay"] is True
        assert body["warmup"] == 20
        assert body["params"] == [{"key": "fast", "type": "int", "default": 9}]

        shortened = _client().get(
            f"/api/v1/custom-indicators/{public_id.int}", headers=headers
        )
        assert shortened.status_code == 400
    finally:
        with psycopg.connect(TEST_DSN) as conn:
            conn.execute("DELETE FROM custom_indicators WHERE public_id = %s", (public_id,))
        _cleanup(email, (tokens,))



def test_refresh_and_logout_all_orders():
    email = f"pir-refresh-order-{uuid4()}@tradepulse.test"
    tokens: dict | None = None
    rotated: dict | None = None
    try:
        tokens = _client().post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        ).json()

        # Order A: refresh commits a new session, then logout-all revokes everything.
        rotated = _client().post(
            "/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]}
        ).json()
        logout = _client().post(
            "/api/v1/auth/logout-all",
            headers={"Authorization": f"Bearer {tokens['accessToken']}"},
        )
        assert logout.status_code == 204
        assert _active_sessions(email) == 0
        assert _token_version(email) == 1
        assert _client().post(
            "/api/v1/auth/refresh", json={"refreshToken": rotated["refreshToken"]}
        ).status_code == 401

        # Order B: logout-all first, then the older refresh is already revoked.
        tokens = _client().post(
            "/api/v1/auth/login", json={"email": email, "password": "secret1"}
        ).json()
        assert _client().post(
            "/api/v1/auth/logout-all",
            headers={"Authorization": f"Bearer {tokens['accessToken']}"},
        ).status_code == 204
        stale = _client().post(
            "/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]}
        )
        assert stale.status_code == 401
        assert stale.json()["code"] == "REFRESH_REVOKED"
        assert _active_sessions(email) == 0
        assert _token_version(email) == 2
    finally:
        _cleanup(email, (tokens, rotated))


def test_login_and_password_change_orders():
    email = f"pir-pw-order-{uuid4()}@tradepulse.test"
    tokens: dict | None = None
    login_tokens: dict | None = None
    new_tokens: dict | None = None
    try:
        tokens = _client().post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        ).json()

        # Order A: login with the old password, then change it.
        login_tokens = _client().post(
            "/api/v1/auth/login", json={"email": email, "password": "secret1"}
        ).json()
        changed = _client().post(
            "/api/v1/auth/change-password",
            headers={"Authorization": f"Bearer {tokens['accessToken']}"},
            json={"oldPassword": "secret1", "newPassword": "secret2"},
        )
        assert changed.status_code == 204
        assert _active_sessions(email) == 0
        assert _token_version(email) == 1
        assert _client().get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {login_tokens['accessToken']}"},
        ).json()["code"] == "TOKEN_VERSION_MISMATCH"
        assert _client().post(
            "/api/v1/auth/login", json={"email": email, "password": "secret1"}
        ).status_code == 401

        # Order B: change first, then log in with the new password only.
        new_tokens = _client().post(
            "/api/v1/auth/login", json={"email": email, "password": "secret2"}
        ).json()
        assert new_tokens["user"]["email"] == email
        assert _active_sessions(email) == 1
        assert _token_version(email) == 1
    finally:
        _cleanup(email, (tokens, login_tokens, new_tokens))


def test_category_writes_against_the_real_schema():
    email = f"pir-category-{uuid4()}@tradepulse.test"
    suffix = uuid4().hex[:12]
    instrument_id = f"TEST:CAT{suffix}"
    tokens: dict | None = None
    category_id = f"SYS:CRYPTO:cat-{suffix}"
    try:
        tokens = _client().post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        ).json()
        headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
        with psycopg.connect(TEST_DSN) as conn:
            conn.execute(
                """
                INSERT INTO instruments (instrument_id, asset_class, venue, symbol, name,
                    base_currency, quote_currency, product_type, status, created_at, updated_at)
                VALUES (%s, 'CRYPTO', 'TEST', %s, 'Category Test', 'TST', 'USDT', 'SPOT',
                    'ACTIVE', now(), now())
                """,
                (instrument_id, f"CAT{suffix}"),
            )

        created = _client().post(
            "/api/v1/marketdata/categories",
            json={
                "scope": "SYSTEM",
                "assetClass": "CRYPTO",
                "name": "PG Category",
                "slug": f"cat-{suffix}",
                "sortOrder": 2,
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text
        assert created.json()["categoryId"] == category_id

        duplicate = _client().post(
            "/api/v1/marketdata/categories",
            json={
                "scope": "SYSTEM",
                "assetClass": "CRYPTO",
                "name": "Dup",
                "slug": f"cat-{suffix}",
            },
            headers=headers,
        )
        assert duplicate.status_code == 409

        added = _client().post(
            f"/api/v1/marketdata/categories/{category_id}/instruments",
            json={"instrumentIds": [instrument_id]},
            headers=headers,
        )
        assert added.status_code == 204
        again = _client().post(
            f"/api/v1/marketdata/categories/{category_id}/instruments",
            json={"instrumentIds": [instrument_id]},
            headers=headers,
        )
        assert again.status_code == 204

        listed = _client().get(
            f"/api/v1/marketdata/categories/{category_id}/instruments", headers=headers
        ).json()
        assert [item["instrumentId"] for item in listed["items"]] == [instrument_id]

        updated = _client().patch(
            f"/api/v1/marketdata/categories/{category_id}",
            json={"name": "PG Category 2", "sortOrder": 7},
            headers=headers,
        )
        assert updated.status_code == 200
        assert updated.json()["name"] == "PG Category 2"
        assert updated.json()["instrumentCount"] == 1

        removed = _client().delete(
            f"/api/v1/marketdata/categories/{category_id}/instruments/{instrument_id}",
            headers=headers,
        )
        assert removed.status_code == 204
        missing = _client().delete(
            f"/api/v1/marketdata/categories/{category_id}/instruments/{instrument_id}",
            headers=headers,
        )
        assert missing.status_code == 404

        deleted = _client().delete(
            f"/api/v1/marketdata/categories/{category_id}", headers=headers
        )
        assert deleted.status_code == 204
        category_id = ""
    finally:
        with psycopg.connect(TEST_DSN) as conn:
            if category_id:
                conn.execute(
                    "DELETE FROM instrument_categories WHERE category_id = %s", (category_id,)
                )
                conn.execute("DELETE FROM categories WHERE category_id = %s", (category_id,))
            conn.execute("DELETE FROM instruments WHERE instrument_id = %s", (instrument_id,))
        _cleanup(email, (tokens,))


def test_worker_target_verification_compares_schema_and_alias():
    from tradepulse_runtime.public_api.config import ConfigError, verify_worker_database_target

    base = TEST_DSN
    same_via_hostaddr = base + "?hostaddr=127.0.0.1"
    verify_worker_database_target(base, same_via_hostaddr)

    with psycopg.connect(TEST_DSN, autocommit=True) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS pir_verify_alt")
    try:
        alt_schema = TEST_DSN + "?options=-c%20search_path%3Dpir_verify_alt%2Cpublic"
        with pytest.raises(ConfigError, match="different databases/schemas/instances"):
            verify_worker_database_target(alt_schema, base)
    finally:
        with psycopg.connect(TEST_DSN, autocommit=True) as conn:
            conn.execute("DROP SCHEMA IF EXISTS pir_verify_alt CASCADE")


def test_backtest_reads_against_the_real_schema():
    email = f"pir-backtest-{uuid4()}@tradepulse.test"
    suffix = uuid4().hex[:10]
    job_public_id = uuid4()
    tokens: dict | None = None
    try:
        tokens = _client().post(
            "/api/v1/auth/register", json={"email": email, "password": "secret1"}
        ).json()
        headers = {"Authorization": f"Bearer {tokens['accessToken']}"}
        with psycopg.connect(TEST_DSN) as conn:
            user_id = conn.execute(
                "SELECT id FROM users WHERE email = %s", (email,)
            ).fetchone()[0]
            strategy_public_id = uuid4()
            strategy_id = conn.execute(
                """
                INSERT INTO strategies (public_id, user_id, name, asset_class, instrument_id,
                    interval, status, error_count, execution_json, created_at, updated_at)
                VALUES (%s, %s, %s, 'CRYPTO', 'TEST:BACK', '1h', 'ACTIVE', 0, '{"mode":"OFF"}', now(), now())
                RETURNING id
                """,
                (strategy_public_id, user_id, f"Backtest {suffix}"),
            ).fetchone()[0]
            conn.execute(
                """
                INSERT INTO backtest_jobs (public_id, user_id, strategy_id, instrument_id,
                    interval, start_time, end_time, initial_cash, allow_gaps, follow_live,
                    status, params_hash, data_as_of, bar_count, error_message, created_at, updated_at)
                VALUES (%s, %s, %s, 'TEST:BACK', '1h', '2024-01-01T00:00:00Z',
                    '2024-02-01T00:00:00Z', 10000.50, false, false, 'SUCCEEDED', 'h',
                    '2024-02-01T00:00:00Z', 10, NULL, now(), now())
                """,
                (job_public_id, user_id, strategy_id),
            )

        listed = _client().get("/api/v1/backtests", headers=headers)
        assert listed.status_code == 200, listed.text
        assert [item["publicId"] for item in listed.json()["items"]] == [str(job_public_id)]

        detail = _client().get(f"/api/v1/backtests/{job_public_id}", headers=headers)
        assert detail.status_code == 200
        body = detail.json()
        assert body["strategyPublicId"] == str(strategy_public_id)
        assert body["initialCash"] == "10000.5"
        assert body["barCount"] == 10
        assert body["status"] == "SUCCEEDED"
    finally:
        with psycopg.connect(TEST_DSN) as conn:
            conn.execute("DELETE FROM backtest_jobs WHERE public_id = %s", (job_public_id,))
            conn.execute(
                "DELETE FROM strategies WHERE name = %s", (f"Backtest {suffix}",)
            )
        _cleanup(email, (tokens,))
