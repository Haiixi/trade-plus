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


def test_database_priority_and_split_target_guards():
    env = {
        "TRADEPULSE_JWT_SECRET": SECRET,
        "SPRING_DATASOURCE_URL": "jdbc:postgresql://spring:5432/db",
        "DATABASE_URL": "postgresql://database/db",
        "PG_DSN": "postgresql://worker/db",
    }
    assert (
        Settings.from_env(env).database_url
        == "postgresql://tradepulse:tradepulse@spring:5432/db"
    )

    env.pop("SPRING_DATASOURCE_URL")
    assert Settings.from_env(env).database_url == "postgresql://database/db"

    env.pop("DATABASE_URL")
    assert Settings.from_env(env).database_url == "postgresql://worker/db"

    legacy_only = {
        "TRADEPULSE_JWT_SECRET": SECRET,
        "TRADEPULSE_PUBLIC_API_DSN": "postgresql://api/db",
    }
    assert Settings.from_env(legacy_only).database_url == "postgresql://api/db"

    # The old variable is still honored when it names the same database as Spring.
    same = {
        "TRADEPULSE_JWT_SECRET": SECRET,
        "TRADEPULSE_PUBLIC_API_DSN": "postgresql://api:5432/db",
        "SPRING_DATASOURCE_URL": "jdbc:postgresql://api:5432/db",
    }
    assert Settings.from_env(same).database_url == "postgresql://api:5432/db"

    conflict = {
        "TRADEPULSE_JWT_SECRET": SECRET,
        "TRADEPULSE_PUBLIC_API_DSN": "postgresql://api/db",
        "SPRING_DATASOURCE_URL": "jdbc:postgresql://spring:5432/db",
    }
    with pytest.raises(ConfigError, match="different databases"):
        Settings.from_env(conflict)


def test_worker_dsn_must_match_the_public_api_database():
    matching = {
        "TRADEPULSE_JWT_SECRET": SECRET,
        "SPRING_DATASOURCE_URL": "jdbc:postgresql://db:5432/tradepulse",
        "TRADEPULSE_WORKER_DSN": "postgresql://worker:secret@db:5432/tradepulse",
    }
    settings = Settings.from_env(matching)
    assert settings.database_url == "postgresql://tradepulse:tradepulse@db:5432/tradepulse"

    split = {
        "TRADEPULSE_JWT_SECRET": SECRET,
        "SPRING_DATASOURCE_URL": "jdbc:postgresql://db:5432/tradepulse",
        "TRADEPULSE_WORKER_DSN": "postgresql://worker:secret@other:5432/tradepulse",
    }
    with pytest.raises(ConfigError, match="different databases"):
        Settings.from_env(split)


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


def test_sub_second_durations_keep_java_precision():
    settings = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "TRADEPULSE_JWT_ACCESS_TTL": "1500ms",
            "TRADEPULSE_JWT_REFRESH_TTL": "500ms",
        }
    )
    assert settings.access_ttl_seconds == 1.5
    assert settings.refresh_ttl_seconds == 0.5

    iso = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "TRADEPULSE_JWT_ACCESS_TTL": "PT0.25S",
            "TRADEPULSE_JWT_REFRESH_TTL": "PT1,5S",
        }
    )
    assert iso.access_ttl_seconds == 0.25
    assert iso.refresh_ttl_seconds == 1.5

    signed = Settings.from_env(
        {"TRADEPULSE_JWT_SECRET": SECRET, "TRADEPULSE_JWT_ACCESS_TTL": "+500ms"}
    )
    assert signed.access_ttl_seconds == 0.5

    for raw in ("0ms", "PT0S", "0"):
        with pytest.raises(ConfigError, match="positive"):
            Settings.from_env({"TRADEPULSE_JWT_SECRET": SECRET, "TRADEPULSE_JWT_ACCESS_TTL": raw})


def test_bare_and_empty_jdbc_ssl_flags_are_verify_full():
    for jdbc in (
        "jdbc:postgresql://db:5432/trade?ssl",
        "jdbc:postgresql://db:5432/trade?ssl=",
        "jdbc:postgresql://db:5432/trade?ssl=true",
        "jdbc:postgresql://db:5432/trade?ssl=TRUE",
    ):
        settings = Settings.from_env(
            {"TRADEPULSE_JWT_SECRET": SECRET, "SPRING_DATASOURCE_URL": jdbc}
        )
        assert settings.database_url.endswith("?sslmode=verify-full"), jdbc

    # pgJDBC parses anything other than exact "true" (case-insensitive) as false,
    # and does not trim the value.
    for raw in ("ssl=yes", "ssl=1", "ssl= true "):
        weird = Settings.from_env(
            {
                "TRADEPULSE_JWT_SECRET": SECRET,
                "SPRING_DATASOURCE_URL": f"jdbc:postgresql://db:5432/trade?{raw}",
            }
        )
        assert weird.database_url.endswith("?sslmode=prefer"), raw

    # pgJDBC property names are case-sensitive; unknown variants are ignored.
    for raw in ("SSL=true", "SSLMODE=require", "sslMode=require"):
        unknown = Settings.from_env(
            {
                "TRADEPULSE_JWT_SECRET": SECRET,
                "SPRING_DATASOURCE_URL": f"jdbc:postgresql://db:5432/trade?{raw}",
            }
        )
        assert "sslmode" not in unknown.database_url, raw

    ignored_explicit = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "SPRING_DATASOURCE_URL": "jdbc:postgresql://db:5432/trade?SSLMODE=require&ssl=true",
        }
    )
    assert ignored_explicit.database_url.endswith("?sslmode=verify-full")

    explicit = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "SPRING_DATASOURCE_URL": "jdbc:postgresql://db:5432/trade?ssl&sslmode=require",
        }
    )
    assert explicit.database_url.endswith("?sslmode=require")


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

def test_spring_duration_signed_components_and_empty_time_rejection():
    settings = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "TRADEPULSE_JWT_ACCESS_TTL": "PT1M-30S",
            "TRADEPULSE_JWT_REFRESH_TTL": "P1D",
        }
    )
    assert settings.access_ttl_seconds == 30
    assert settings.refresh_ttl_seconds == 86400

    for raw in ("P1DT", "PT-1S", "-PT1S", "P", "PT0.1234567890S", "PT1,0000000000S"):
        with pytest.raises(ConfigError, match="invalid|positive"):
            Settings.from_env({"TRADEPULSE_JWT_SECRET": SECRET, "TRADEPULSE_JWT_ACCESS_TTL": raw})

    fractional = Settings.from_env(
        {"TRADEPULSE_JWT_SECRET": SECRET, "TRADEPULSE_JWT_ACCESS_TTL": "PT1.S"}
    )
    assert fractional.access_ttl_seconds == 1


def test_sslmode_values_are_case_insensitive_and_current_schema_maps_to_options():
    uppercase = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "SPRING_DATASOURCE_URL": "jdbc:postgresql://db:5432/trade?sslmode=REQUIRE",
        }
    )
    assert uppercase.database_url.endswith("?sslmode=require")

    schema = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "SPRING_DATASOURCE_URL": "jdbc:postgresql://db:5432/trade?currentSchema=alt",
        }
    )
    assert "options=-c%20search_path%3Dalt" in schema.database_url
    assert "currentSchema" not in schema.database_url


def test_identity_uses_libpq_defaults_for_missing_database_and_socket_alias():
    matching = {
        "TRADEPULSE_JWT_SECRET": SECRET,
        "SPRING_DATASOURCE_URL": "jdbc:postgresql://db:5432/tradepulse",
        "TRADEPULSE_WORKER_DSN": "postgresql://tradepulse@db",
    }
    assert Settings.from_env(matching).database_url is not None

    local = Settings.from_env(
        {
            "TRADEPULSE_JWT_SECRET": SECRET,
            "TRADEPULSE_PUBLIC_API_DSN": "postgresql://u@/db",
            "SPRING_DATASOURCE_URL": "jdbc:postgresql://localhost/db",
        }
    )
    assert local.database_url == "postgresql://u@/db"
