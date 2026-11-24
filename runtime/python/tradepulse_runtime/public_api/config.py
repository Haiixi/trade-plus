"""Environment mapping for the public API.

Key names mirror the Spring Boot application so one deployment file can serve
either implementation. Semantics follow the Java side: the JWT secret keeps its
raw UTF-8 bytes, durations use Spring's DurationStyle, and pgJDBC's ``ssl`` flag
maps to the SslMode values chosen by pgJDBC 42.7.11.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

DEV_JWT_SECRET = "tradepulse-dev-jwt-secret-change-me-32bytes!!"
DEV_AES_KEY = "tradepulse-dev-aes-key-32bytes!!"
DEFAULT_CORS_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")

ACCESS_TTL_SECONDS = 15 * 60
REFRESH_TTL_SECONDS = 30 * 24 * 60 * 60
_TRUTHY = {"1", "true", "yes", "on"}
_SIMPLE_DURATION = re.compile(r"^(\d+)(ns|us|ms|s|m|h|d)?$", re.IGNORECASE)
_ISO_DURATION = re.compile(
    r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?$", re.IGNORECASE
)
_UNIT_MILLIS = {"ns": 0.000001, "us": 0.001, "ms": 1, "s": 1000, "m": 60_000, "h": 3_600_000, "d": 86_400_000}
# pgJDBC 42.7.11: ssl=true -> verify-full, ssl=false -> prefer.
_JDBC_SSL_MODES = {"true": "verify-full", "false": "prefer"}


class ConfigError(RuntimeError):
    """Invalid or missing public API configuration."""


@dataclass(frozen=True)
class Settings:
    database_url: str | None
    jwt_secret: str
    access_ttl_seconds: int = ACCESS_TTL_SECONDS
    refresh_ttl_seconds: int = REFRESH_TTL_SECONDS
    cors_allowed_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    contract_version: str = "1"
    bcrypt_rounds: int = 10
    startup_schema_check: bool = False

    def __post_init__(self) -> None:
        if len(self.jwt_secret.encode("utf-8")) < 32:
            # Nimbus MACSigner rejects HS256 keys shorter than 256 bits.
            raise ConfigError("TRADEPULSE_JWT_SECRET must be at least 32 UTF-8 bytes")

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        source = os.environ if env is None else env
        database_url = (
            (source.get("TRADEPULSE_PUBLIC_API_DSN") or "").strip()
            or _spring_dsn(source)
            or (source.get("DATABASE_URL") or "").strip()
            or (source.get("PG_DSN") or "").strip()
        )
        raw_secret = source.get("TRADEPULSE_JWT_SECRET")
        if raw_secret is None or not raw_secret.strip():
            if not _flag(source.get("TRADEPULSE_ALLOW_DEV_DEFAULTS")):
                raise ConfigError(
                    "TRADEPULSE_JWT_SECRET is required; set TRADEPULSE_ALLOW_DEV_DEFAULTS=1 "
                    "only for explicit local development"
                )
            secret = DEV_JWT_SECRET
        else:
            # Java uses the raw UTF-8 bytes, including leading/trailing spaces.
            secret = raw_secret

        origins = tuple(
            item.strip()
            for item in (source.get("TRADEPULSE_CORS_ALLOWED_ORIGINS") or "").split(",")
            if item.strip()
        ) or DEFAULT_CORS_ORIGINS

        startup_raw = source.get("TRADEPULSE_STARTUP_SCHEMA_CHECK")
        if startup_raw is None:
            startup_schema_check = bool(database_url)
        else:
            startup_schema_check = _flag(startup_raw)

        return cls(
            database_url=database_url or None,
            jwt_secret=secret,
            access_ttl_seconds=_duration_seconds(
                source.get("TRADEPULSE_JWT_ACCESS_TTL"), ACCESS_TTL_SECONDS
            ),
            refresh_ttl_seconds=_duration_seconds(
                source.get("TRADEPULSE_JWT_REFRESH_TTL"), REFRESH_TTL_SECONDS
            ),
            cors_allowed_origins=origins,
            contract_version=(source.get("TRADEPULSE_CONTRACT_VERSION") or "").strip() or "1",
            startup_schema_check=startup_schema_check,
        )


def _flag(value: str | None) -> bool:
    return (value or "").strip().lower() in _TRUTHY


def _duration_seconds(raw: str | None, default: int) -> int:
    """Parse Spring's DurationStyle: ISO-8601 or simple style.

    Simple style without a unit means milliseconds (``60000`` -> 60s), matching
    Spring Boot's ``Duration`` binding.
    """
    if raw is None or not str(raw).strip():
        return default
    text = str(raw).strip()
    if text[:1] in {"P", "p"}:
        match = _ISO_DURATION.match(text)
        if not match or not any(match.groups()):
            raise ConfigError(f"invalid ISO-8601 duration: {raw!r}")
        days, hours, minutes, seconds = match.groups()
        total = (
            int(days or 0) * 86_400
            + int(hours or 0) * 3_600
            + int(minutes or 0) * 60
            + float(seconds or 0)
        )
    else:
        match = _SIMPLE_DURATION.match(text)
        if not match:
            raise ConfigError(f"invalid duration: {raw!r} (use e.g. 60000, 15m, 30d, PT15M)")
        amount = int(match.group(1))
        unit = (match.group(2) or "ms").lower()
        total = amount * _UNIT_MILLIS[unit] / 1000
    seconds = int(total)
    if seconds <= 0:
        raise ConfigError("JWT TTLs must be positive")
    return seconds


def _spring_dsn(env: dict[str, str]) -> str:
    """Translate the JDBC URL used by the Java service into a libpq DSN."""
    raw = (env.get("SPRING_DATASOURCE_URL") or "").strip()
    if not raw:
        return ""
    prefix = "jdbc:postgresql://"
    if not raw.startswith(prefix):
        raise ConfigError("SPRING_DATASOURCE_URL must be a jdbc:postgresql:// URL")
    parsed = urlsplit("postgresql://" + raw[len(prefix) :])
    user = env.get("SPRING_DATASOURCE_USERNAME") or "tradepulse"
    password = env.get("SPRING_DATASOURCE_PASSWORD") or "tradepulse"
    netloc = f"{quote(user, safe='')}:{quote(password, safe='')}@{parsed.netloc}"
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    has_explicit_sslmode = any(key.lower() == "sslmode" for key, _ in pairs)
    query = []
    for key, value in pairs:
        if key.lower() == "ssl":
            if has_explicit_sslmode:
                # libpq rejects JDBC's `ssl` parameter; explicit sslmode wins.
                continue
            key = "sslmode"
            value = _JDBC_SSL_MODES.get(value.lower(), value)
        query.append((key, value))
    return urlunsplit(("postgresql", netloc, parsed.path, urlencode(query), ""))