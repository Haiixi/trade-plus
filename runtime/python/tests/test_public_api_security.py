from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from datetime import datetime, timezone
from uuid import UUID

import pytest

from tradepulse_runtime.public_api.config import ConfigError, Settings
from tradepulse_runtime.public_api.security import (
    TokenError,
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    parse_access_token,
    verify_password,
)

TEST_JWT_SECRET = "test-secret-at-least-32-chars-long!!"

# Produced by Java BCryptPasswordEncoder strength 10 for the V2 seed user.
JAVA_SEED_HASH = "$2a$10$dKtVzC9uB8paEp6YvDqWX.95hQ1qVMgtKsTH4tdFDbaccP8S/er/y"
SUBJECT = UUID("550e8400-e29b-41d4-a716-446655440000")


def _settings(**overrides) -> Settings:
    values = {
        "database_url": None,
        "jwt_secret": TEST_JWT_SECRET,
        "bcrypt_rounds": 4,
    }
    values.update(overrides)
    return Settings(**values)


def test_java_bcrypt_hash_verifies_and_python_hash_uses_2a_prefix():
    assert verify_password("123456", JAVA_SEED_HASH)
    assert not verify_password("wrong", JAVA_SEED_HASH)

    generated = hash_password("secret1", rounds=4)
    assert generated.startswith("$2a$")
    assert verify_password("secret1", generated)


def test_bcrypt_rejects_invalid_hash_without_raising():
    assert not verify_password("secret1", "not-a-hash")


def test_new_password_encoding_rejects_over_72_utf8_bytes():
    with pytest.raises(ValueError, match="72 bytes"):
        hash_password("a" * 73, rounds=4)
    with pytest.raises(ValueError, match="72 bytes"):
        hash_password("密" * 25, rounds=4)  # 75 bytes

    assert hash_password("密" * 24, rounds=4)  # exactly 72 bytes


def test_password_verification_truncates_at_72_bytes_like_spring_matches():
    hashed = hash_password("a" * 72, rounds=4)
    assert verify_password("a" * 100, hashed)
    assert not verify_password("a" * 71 + "b", hashed)


def test_access_token_round_trip_and_claim_types():
    settings = _settings()
    token = create_access_token(settings, SUBJECT, "user@example.com", "USER", 3)
    parsed = parse_access_token(settings, token)

    assert parsed.subject == SUBJECT
    assert parsed.email == "user@example.com"
    assert parsed.role == "USER"
    assert parsed.token_version == 3
    assert parsed.exp > datetime.now(timezone.utc)

    header = json.loads(base64.urlsafe_b64decode(token.split(".")[0] + "=="))
    payload = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
    assert header["alg"] == "HS256"
    assert isinstance(payload["ver"], int)
    assert isinstance(payload["exp"], int)


def test_token_signed_by_an_independent_hs256_implementation_is_accepted():
    """Nimbus (Java) signs the same wire format; verify with a hand-rolled HMAC."""
    settings = _settings()
    now = int(time.time())
    header = _b64url(json.dumps({"alg": "HS256"}).encode())
    payload = _b64url(
        json.dumps(
            {
                "sub": str(SUBJECT),
                "email": "user@example.com",
                "role": "USER",
                "ver": 1,
                "iat": now,
                "exp": now + 900,
            }
        ).encode()
    )
    signing_input = f"{header}.{payload}".encode()
    signature = _b64url(hmac.new(TEST_JWT_SECRET.encode(), signing_input, hashlib.sha256).digest())
    token = f"{header}.{payload}.{signature}"

    parsed = parse_access_token(settings, token)
    assert parsed.subject == SUBJECT
    assert parsed.token_version == 1


def test_tampered_token_is_rejected():
    settings = _settings()
    token = create_access_token(settings, SUBJECT, "user@example.com", "USER", 0)
    header, payload, signature = token.split(".")
    with pytest.raises(TokenError):
        parse_access_token(settings, f"{header}.{payload}.{signature[:-2]}AA")


def test_alg_none_token_is_rejected():
    settings = _settings()
    header = _b64url(json.dumps({"alg": "none"}).encode())
    payload = _b64url(json.dumps({"sub": str(SUBJECT), "email": "a", "role": "USER", "ver": 0, "exp": 9999999999}).encode())
    with pytest.raises(TokenError):
        parse_access_token(settings, f"{header}.{payload}.")


def test_expired_token_still_parses_so_callers_choose_the_error_message():
    settings = _settings(access_ttl_seconds=-5)
    token = create_access_token(settings, SUBJECT, "user@example.com", "USER", 0)
    parsed = parse_access_token(settings, token)
    assert parsed.exp < datetime.now(timezone.utc)


def test_refresh_tokens_are_url_safe_and_hashed_with_sha256():
    token = generate_refresh_token()
    assert len(token) == 43
    assert re.fullmatch(r"[A-Za-z0-9_-]+", token)
    assert hash_refresh_token(token) == hashlib.sha256(token.encode()).hexdigest()
    assert hash_refresh_token(token) != token


def test_short_jwt_secret_is_rejected():
    with pytest.raises(ConfigError):
        _settings(jwt_secret="too-short")


def test_spring_jdbc_url_is_translated_for_psycopg():
    settings = Settings.from_env(
        {
            "SPRING_DATASOURCE_URL": "jdbc:postgresql://db:5432/tradepulse?ssl=false",
            "SPRING_DATASOURCE_USERNAME": "user",
            "SPRING_DATASOURCE_PASSWORD": "p@ss",
            "TRADEPULSE_JWT_SECRET": TEST_JWT_SECRET,
        }
    )
    assert settings.database_url == "postgresql://user:p%40ss@db:5432/tradepulse?sslmode=prefer"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()