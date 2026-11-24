from __future__ import annotations

import pytest

from tradepulse_runtime.public_api.config import (
    DEV_JWT_SECRET,
    ConfigError,
    Settings,
)

SECRET = "test-secret-at-least-32-chars-long!!"


def test_requires_explicit_jwt_secret_unless_dev_defaults_are_enabled():
    with pytest.raises(ConfigError, match="TRADEPULSE_JWT_SECRET is required"):
        Settings.from_env({})

    local = Settings.from_env({"TRADEPULSE_ALLOW_DEV_DEFAULTS": "1"})
    assert local.jwt_secret == DEV_JWT_SECRET
    assert local.database_url is None
    assert local.startup_schema_check is False


def test_explicit_secret_wins_over_dev_defaults():
    settings = Settings.from_env(
        {"TRADEPULSE_ALLOW_DEV_DEFAULTS": "1", "TRADEPULSE_JWT_SECRET": SECRET}
    )
    assert settings.jwt_secret == SECRET


def test_database_priority_prefers_application_connection_over_worker_dsn():
    env = {
        "TRADEPULSE_JWT_SECRET": SECRET,
        "TRADEPULSE_PUBLIC_API_DSN": "postgresql://api/db",
        "SPRING_DATASOURCE_URL": "jdbc:postgresql://spring:5432/db",
        "DATABASE_URL": "postgresql://database/db",
        "PG_DSN": "postgresql://worker/db",
    }
    assert Settings.from_env(env).database_url == "postgresql://api/db"

    env.pop("TRADEPULSE_PUBLIC_API_DSN")
    assert (
        Settings.from_env(env).database_url
        == "postgresql://tradepulse:tradepulse@spring:5432/db"
    )

    env.pop("SPRING_DATASOURCE_URL")
    assert Settings.from_env(env).database_url == "postgresql://database/db"

    env.pop("DATABASE_URL")
    assert Settings.from_env(env).database_url == "postgresql://worker/db"


def test_jwt_secret_keeps_raw_bytes_and_rejects_blank_values():
    padded = "  " + SECRET + "  "
    settings = Settings.from_env({"TRADEPULSE_JWT_SECRET": padded})
    assert settings.jwt_secret == padded

    with pytest.raises(ConfigError, match="TRADEPULSE_JWT_SECRET is required"):
        Settings.from_env({"TRADEPULSE_JWT_SECRET": "   "})


def test_duration_follows_spring_style_binding():
    simple = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "TRADEPULSE_JWT_ACCESS_TTL": "15m",
            "TRADEPULSE_JWT_REFRESH_TTL": "30d",
        }
    )
    assert simple.access_ttl_seconds == 900
    assert simple.refresh_ttl_seconds == 2592000

    # No unit means milliseconds in Spring's simple DurationStyle.
    unitless = Settings.from_env(
        {"TRADEPULSE_JWT_SECRET": SECRET, "TRADEPULSE_JWT_ACCESS_TTL": "60000"}
    )
    assert unitless.access_ttl_seconds == 60

    iso = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "TRADEPULSE_JWT_ACCESS_TTL": "PT15M",
            "TRADEPULSE_JWT_REFRESH_TTL": "P1D",
        }
    )
    assert iso.access_ttl_seconds == 900
    assert iso.refresh_ttl_seconds == 86400

    with pytest.raises(ConfigError, match="invalid"):
        Settings.from_env({"TRADEPULSE_JWT_SECRET": SECRET, "TRADEPULSE_JWT_ACCESS_TTL": "soon"})


def test_jdbc_tls_flags_follow_pgjdbc_and_explicit_sslmode_wins():
    verify_full = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "SPRING_DATASOURCE_URL": "jdbc:postgresql://db:5432/trade?ssl=true",
        }
    )
    assert verify_full.database_url.endswith("?sslmode=verify-full")

    prefer = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "SPRING_DATASOURCE_URL": "jdbc:postgresql://db:5432/trade?ssl=false",
        }
    )
    assert prefer.database_url.endswith("?sslmode=prefer")

    explicit = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "SPRING_DATASOURCE_URL": "jdbc:postgresql://db:5432/trade?ssl=true&sslmode=require",
        }
    )
    assert explicit.database_url.endswith("?sslmode=require")


def test_schema_check_defaults_to_on_when_a_database_is_configured():
    with_db = Settings.from_env({"TRADEPULSE_JWT_SECRET": SECRET, "PG_DSN": "postgresql://db/db"})
    assert with_db.startup_schema_check is True

    disabled = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "PG_DSN": "postgresql://db/db",
            "TRADEPULSE_STARTUP_SCHEMA_CHECK": "0",
        }
    )
    assert disabled.startup_schema_check is False