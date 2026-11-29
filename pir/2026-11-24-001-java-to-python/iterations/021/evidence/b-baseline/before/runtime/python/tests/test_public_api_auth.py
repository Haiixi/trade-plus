from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID

from conftest import MemoryAuthStore, MemoryStoreFactory, make_user
import pytest
from fastapi.testclient import TestClient

from tradepulse_runtime.public_api.config import Settings
from tradepulse_runtime.public_api.main import create_app
from tradepulse_runtime.public_api.models import DISABLED
from tradepulse_runtime.public_api.security import (
    create_access_token,
    hash_password,
    hash_refresh_token,
)

SEED_EMAIL = "guojiawei@tradepulse.local"
SEED_HASH = "$2a$10$dKtVzC9uB8paEp6YvDqWX.95hQ1qVMgtKsTH4tdFDbaccP8S/er/y"


def _register(client: TestClient, email: str = "user@tradepulse.test", password: str = "secret1"):
    return client.post("/api/v1/auth/register", json={"email": email, "password": password})


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_register_returns_201_tokens_and_normalized_user(client: TestClient):
    response = _register(client, "  User@TradePulse.Test  ")

    assert response.status_code == 201
    body = response.json()
    assert body["accessToken"] and body["refreshToken"]
    assert body["tokenType"] == "Bearer"
    assert body["expiresIn"] == 900
    assert body["user"]["email"] == "user@tradepulse.test"
    assert body["user"]["role"] == "USER"
    assert body["user"]["status"] == "ACTIVE"
    UUID(body["user"]["publicId"])


def test_register_duplicate_email_returns_409(client: TestClient):
    assert _register(client).status_code == 201
    response = _register(client)
    assert response.status_code == 409
    assert response.json() == {"code": "EMAIL_TAKEN", "message": "Email already registered"}


def test_register_validation_messages_match_java(client: TestClient):
    blank = _register(client, email="   ")
    assert blank.status_code == 400
    assert blank.json() == {"code": "VALIDATION_ERROR", "message": "email must not be blank"}

    short = _register(client, password="12345")
    assert short.status_code == 400
    assert short.json() == {
        "code": "VALIDATION_ERROR",
        "message": "password size must be between 6 and 2147483647",
    }

    invalid = _register(client, email="no-at-sign")
    assert invalid.status_code == 400
    assert invalid.json() == {"code": "VALIDATION_ERROR", "message": "Invalid email"}


def test_login_seed_user_verifies_java_bcrypt_hash(client: TestClient, store):
    make_user(store, email=SEED_EMAIL, password_hash=SEED_HASH)

    response = client.post("/api/v1/auth/login", json={"email": SEED_EMAIL, "password": "123456"})
    assert response.status_code == 200
    assert response.json()["user"]["email"] == SEED_EMAIL


def test_login_rejects_wrong_password_and_unknown_user(client: TestClient, store):
    make_user(store, email=SEED_EMAIL, password_hash=SEED_HASH)

    wrong = client.post("/api/v1/auth/login", json={"email": SEED_EMAIL, "password": "bad"})
    assert wrong.status_code == 401
    assert wrong.json() == {"code": "UNAUTHORIZED", "message": "Invalid credentials"}

    unknown = client.post(
        "/api/v1/auth/login", json={"email": "nobody@tradepulse.test", "password": "secret1"}
    )
    assert unknown.status_code == 401
    assert unknown.json()["code"] == "UNAUTHORIZED"


def test_login_disabled_user_returns_user_disabled(client: TestClient, store):
    make_user(store, email=SEED_EMAIL, password_hash=SEED_HASH, status=DISABLED)

    response = client.post("/api/v1/auth/login", json={"email": SEED_EMAIL, "password": "123456"})
    assert response.status_code == 401
    assert response.json() == {"code": "USER_DISABLED", "message": "User is disabled"}


def test_me_requires_token_and_returns_profile(client: TestClient, store):
    anonymous = client.get("/api/v1/auth/me")
    assert anonymous.status_code == 401
    assert anonymous.json() == {"code": "UNAUTHORIZED", "message": "Authentication required"}

    tokens = _register(client, "me@tradepulse.test").json()
    response = client.get("/api/v1/auth/me", headers=_auth(tokens["accessToken"]))
    assert response.status_code == 200
    assert response.json()["email"] == "me@tradepulse.test"


def test_invalid_bearer_on_public_login_path_does_not_block_the_request(client: TestClient, store):
    make_user(store, email=SEED_EMAIL, password_hash=SEED_HASH)

    response = client.post(
        "/api/v1/auth/login",
        headers={"Authorization": "Bearer not-a-jwt"},
        json={"email": SEED_EMAIL, "password": "123456"},
    )
    assert response.status_code == 200

    rejected = client.post(
        "/api/v1/auth/login",
        headers={"Authorization": "Bearer not-a-jwt"},
        json={"email": SEED_EMAIL, "password": "wrong"},
    )
    assert rejected.json() == {"code": "UNAUTHORIZED", "message": "Invalid credentials"}


def test_protected_path_rejects_invalid_and_expired_tokens(client: TestClient, store, settings):
    invalid = client.get("/api/v1/auth/me", headers=_auth("not-a-jwt"))
    assert invalid.status_code == 401
    assert invalid.json() == {"code": "UNAUTHORIZED", "message": "Invalid access token"}

    user = make_user(store, email=SEED_EMAIL, password_hash=SEED_HASH)
    expired_settings = replace(settings, access_ttl_seconds=-5)
    token = create_access_token(expired_settings, user.public_id, user.email, user.role, 0)
    expired = client.get("/api/v1/auth/me", headers=_auth(token))
    assert expired.status_code == 401
    assert expired.json() == {"code": "UNAUTHORIZED", "message": "Access token expired"}


def test_refresh_rotates_and_old_token_is_revoked(client: TestClient):
    initial = _register(client).json()

    rotated = client.post("/api/v1/auth/refresh", json={"refreshToken": initial["refreshToken"]})
    assert rotated.status_code == 200
    assert rotated.json()["refreshToken"] != initial["refreshToken"]

    replay = client.post("/api/v1/auth/refresh", json={"refreshToken": initial["refreshToken"]})
    assert replay.status_code == 401
    assert replay.json() == {"code": "REFRESH_REVOKED", "message": "Refresh token revoked"}


def test_refresh_expired_token_reports_refresh_expired(client: TestClient, store):
    tokens = _register(client).json()
    session = store.find_refresh_by_hash(hash_refresh_token(tokens["refreshToken"]))
    session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    response = client.post("/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]})
    assert response.status_code == 401
    assert response.json() == {"code": "REFRESH_EXPIRED", "message": "Refresh token expired"}


def test_logout_revokes_refresh_but_keeps_access_token(client: TestClient):
    tokens = _register(client).json()

    logout = client.post(
        "/api/v1/auth/logout",
        headers=_auth(tokens["accessToken"]),
        json={"refreshToken": tokens["refreshToken"]},
    )
    assert logout.status_code == 204

    assert client.get("/api/v1/auth/me", headers=_auth(tokens["accessToken"])).status_code == 200
    refreshed = client.post("/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]})
    assert refreshed.json()["code"] == "REFRESH_REVOKED"


def test_logout_without_body_is_a_noop(client: TestClient):
    tokens = _register(client).json()
    response = client.post("/api/v1/auth/logout", headers=_auth(tokens["accessToken"]))
    assert response.status_code == 204


def test_logout_all_bumps_token_version(client: TestClient):
    tokens = _register(client).json()

    response = client.post("/api/v1/auth/logout-all", headers=_auth(tokens["accessToken"]))
    assert response.status_code == 204

    me = client.get("/api/v1/auth/me", headers=_auth(tokens["accessToken"]))
    assert me.status_code == 401
    assert me.json() == {"code": "TOKEN_VERSION_MISMATCH", "message": "Token version mismatch"}

    refresh = client.post("/api/v1/auth/refresh", json={"refreshToken": tokens["refreshToken"]})
    assert refresh.json()["code"] == "REFRESH_REVOKED"


def test_change_password_validates_old_password_and_invalidates_sessions(client: TestClient):
    tokens = _register(client, password="secret1").json()

    wrong = client.post(
        "/api/v1/auth/change-password",
        headers=_auth(tokens["accessToken"]),
        json={"oldPassword": "nope", "newPassword": "secret2"},
    )
    assert wrong.status_code == 401
    assert wrong.json() == {"code": "UNAUTHORIZED", "message": "Invalid credentials"}

    short = client.post(
        "/api/v1/auth/change-password",
        headers=_auth(tokens["accessToken"]),
        json={"oldPassword": "secret1", "newPassword": "12345"},
    )
    assert short.status_code == 400
    assert short.json()["message"] == "newPassword size must be between 6 and 2147483647"

    changed = client.post(
        "/api/v1/auth/change-password",
        headers=_auth(tokens["accessToken"]),
        json={"oldPassword": "secret1", "newPassword": "secret2"},
    )
    assert changed.status_code == 204

    stale = client.get("/api/v1/auth/me", headers=_auth(tokens["accessToken"]))
    assert stale.json()["code"] == "TOKEN_VERSION_MISMATCH"

    assert client.post(
        "/api/v1/auth/login", json={"email": "user@tradepulse.test", "password": "secret1"}
    ).status_code == 401
    assert client.post(
        "/api/v1/auth/login", json={"email": "user@tradepulse.test", "password": "secret2"}
    ).status_code == 200


def test_unknown_api_path_requires_auth_before_404(client: TestClient):
    anonymous = client.get("/api/v1/not-implemented")
    assert anonymous.status_code == 401
    assert anonymous.json()["code"] == "UNAUTHORIZED"

    tokens = _register(client).json()
    authenticated = client.get("/api/v1/not-implemented", headers=_auth(tokens["accessToken"]))
    assert authenticated.status_code == 404
    assert authenticated.json()["path"] == "/api/v1/not-implemented"


def test_logout_ignores_refresh_token_belonging_to_another_user(client: TestClient):
    first = _register(client, "first@tradepulse.test").json()
    second = _register(client, "second@tradepulse.test").json()

    logout = client.post(
        "/api/v1/auth/logout",
        headers=_auth(first["accessToken"]),
        json={"refreshToken": second["refreshToken"]},
    )
    assert logout.status_code == 204

    assert client.post(
        "/api/v1/auth/refresh", json={"refreshToken": second["refreshToken"]}
    ).status_code == 200
    assert client.post(
        "/api/v1/auth/refresh", json={"refreshToken": first["refreshToken"]}
    ).status_code == 200


def test_duplicate_email_uniqueness_violation_maps_to_409(client: TestClient, store):
    store.insert_raises_duplicate = True
    response = _register(client, "race@tradepulse.test")
    assert response.status_code == 409
    assert response.json() == {"code": "EMAIL_TAKEN", "message": "Email already registered"}


def test_register_rejects_password_over_72_bytes_like_spring(app):
    client = TestClient(app, raise_server_exceptions=False)

    boundary = _register(client, "boundary@tradepulse.test", "密" * 24)  # 72 UTF-8 bytes
    assert boundary.status_code == 201

    too_long = _register(client, "too-long@tradepulse.test", "密" * 25)  # 75 bytes
    assert too_long.status_code == 500


def test_register_counts_utf16_units_like_java_size(client: TestClient):
    # Three astral code points are 6 UTF-16 units in Java, so @Size(min=6) passes.
    response = _register(client, "astral@tradepulse.test", "\U0001D54F" * 3)
    assert response.status_code == 201


class _MutatingStore(MemoryAuthStore):
    """Simulates a committed password change landing before the user-row lock."""

    def __init__(self) -> None:
        super().__init__()
        self.mutate_on_lock = False

    def find_user_by_id_for_update(self, user_id: int):
        user = super().find_user_by_id_for_update(user_id)
        if self.mutate_on_lock and user is not None:
            self.mutate_on_lock = False
            user.password_hash = hash_password("newsecret", rounds=4)
        return user


def test_login_verifies_password_under_the_user_row_lock(settings):
    store = _MutatingStore()
    make_user(store, email="locked@tradepulse.test", password_hash=hash_password("secret1", rounds=4))
    app = create_app(settings, MemoryStoreFactory(store))
    client = TestClient(app)

    store.mutate_on_lock = True
    response = client.post(
        "/api/v1/auth/login", json={"email": "locked@tradepulse.test", "password": "secret1"}
    )
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHORIZED"


def test_cors_preflight_is_allowed(client: TestClient):
    response = client.options(
        "/api/v1/auth/me",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"

def test_sub_second_ttls_keep_storage_precision_and_truncate_expires_in():
    store = MemoryAuthStore()
    settings = Settings(
        database_url="postgresql://test/test",
        jwt_secret="test-secret-at-least-32-chars-long!!",
        bcrypt_rounds=4,
        access_ttl_seconds=1.5,
        refresh_ttl_seconds=0.5,
    )
    client = TestClient(create_app(settings, MemoryStoreFactory(store)))

    body = _register(client, "subsecond@tradepulse.test").json()
    # Duration.toSeconds() truncates for the response.
    assert body["expiresIn"] == 1

    session = next(iter(store.sessions.values()))
    assert (session.expires_at - session.created_at).total_seconds() == pytest.approx(0.5)
