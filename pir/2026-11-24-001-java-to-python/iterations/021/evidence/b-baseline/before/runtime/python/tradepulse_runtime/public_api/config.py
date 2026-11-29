"""Environment mapping for the public API.

Key names mirror the Spring Boot application so one deployment file can serve
either implementation. Semantics follow the Java side: the JWT secret keeps its
raw UTF-8 bytes, durations use Spring's DurationStyle, and pgJDBC's ``ssl`` flag
maps to the SslMode values chosen by pgJDBC 42.7.11.
"""

from __future__ import annotations

import getpass
import os
import re
import socket
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import psycopg
from psycopg.conninfo import conninfo_to_dict

DEV_JWT_SECRET = "tradepulse-dev-jwt-secret-change-me-32bytes!!"
DEV_AES_KEY = "tradepulse-dev-aes-key-32bytes!!"
DEFAULT_CORS_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")

ACCESS_TTL_SECONDS = 15 * 60
REFRESH_TTL_SECONDS = 30 * 24 * 60 * 60
_TRUTHY = {"1", "true", "yes", "on"}
_SIMPLE_DURATION = re.compile(r"^([+-]?\d+)(ns|us|ms|s|m|h|d)?$", re.IGNORECASE)
_ISO_DURATION = re.compile(
    r"^([+-])?P(?:([+-]?\d+)D)?"
    r"(?:T(?:([+-]?\d+)H)?(?:([+-]?\d+)M)?(?:([+-]?\d+(?:[.,]\d{0,9})?)S)?)?$",
    re.IGNORECASE,
)
_UNIT_MILLIS = {"ns": 0.000001, "us": 0.001, "ms": 1, "s": 1000, "m": 60_000, "h": 3_600_000, "d": 86_400_000}
# pgJDBC 42.7.11 parses a bare/empty `ssl` as true and any non-"true" value as
# false: ssl -> verify-full, ssl=false -> prefer.
_JDBC_SSL_TRUE = "verify-full"
_JDBC_SSL_FALSE = "prefer"


class ConfigError(RuntimeError):
    """Invalid or missing public API configuration."""


@dataclass(frozen=True)
class Settings:
    database_url: str | None
    jwt_secret: str
    # Fractional seconds: Java Duration keeps sub-second precision even though
    # the response exposes whole seconds.
    access_ttl_seconds: float = ACCESS_TTL_SECONDS
    refresh_ttl_seconds: float = REFRESH_TTL_SECONDS
    cors_allowed_origins: tuple[str, ...] = DEFAULT_CORS_ORIGINS
    contract_version: str = "1"
    bcrypt_rounds: int = 10
    startup_schema_check: bool = False
    worker_dsn: str | None = None
    crypto_ingest_secret: str = ""
    crypto_ingest_max_skew_seconds: int = 300

    def __post_init__(self) -> None:
        if len(self.jwt_secret.encode("utf-8")) < 32:
            # Nimbus MACSigner rejects HS256 keys shorter than 256 bits.
            raise ConfigError("TRADEPULSE_JWT_SECRET must be at least 32 UTF-8 bytes")

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        source = os.environ if env is None else env
        legacy_dsn = (source.get("TRADEPULSE_PUBLIC_API_DSN") or "").strip()
        spring_dsn = _spring_dsn(source)
        if legacy_dsn and spring_dsn:
            _require_same_database(
                "TRADEPULSE_PUBLIC_API_DSN", legacy_dsn, "SPRING_DATASOURCE_URL", spring_dsn
            )
        database_url = (
            legacy_dsn
            or spring_dsn
            or (source.get("DATABASE_URL") or "").strip()
            or (source.get("PG_DSN") or "").strip()
        )
        worker_dsn = (source.get("TRADEPULSE_WORKER_DSN") or "").strip()
        if database_url and worker_dsn:
            # Compose sets both for the API and the four workers; starting with
            # split databases would enqueue work nobody consumes.
            _require_same_database(
                "public API database", database_url, "TRADEPULSE_WORKER_DSN", worker_dsn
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
            worker_dsn=worker_dsn or None,
            crypto_ingest_secret=(
                source.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET")
                or source.get("TRADEPULSE_BINANCE_FUTURES_INGEST_SECRET")
                or ""
            ),
        )


def _flag(value: str | None) -> bool:
    return (value or "").strip().lower() in _TRUTHY


def _duration_seconds(raw: str | None, default: float) -> float:
    """Parse Spring's DurationStyle: ISO-8601 or simple style.

    Simple style without a unit means milliseconds (``60000`` -> 60s), matching
    Spring Boot's ``Duration`` binding. Sub-second values are preserved because
    Java stores a full ``Duration`` in the refresh-session expiry.
    """
    if raw is None or not str(raw).strip():
        return default
    text = str(raw).strip()
    if text[:1] in {"P", "p", "+", "-"} and not _SIMPLE_DURATION.match(text):
        match = _ISO_DURATION.match(text)
        if not match or not any(match.groups()):
            raise ConfigError(f"invalid ISO-8601 duration: {raw!r}")
        overall, days, hours, minutes, seconds = match.groups()
        if "T" in text.upper() and not any((hours, minutes, seconds)):
            raise ConfigError(f"invalid ISO-8601 duration: {raw!r}")
        if not any((days, hours, minutes, seconds)):
            raise ConfigError(f"invalid ISO-8601 duration: {raw!r}")
        total = (
            int(days or "0") * 86_400
            + int(hours or "0") * 3_600
            + int(minutes or "0") * 60
            + float((seconds or "0").replace(",", "."))
        )
        if overall == "-":
            total = -total
    else:
        match = _SIMPLE_DURATION.match(text)
        if not match:
            raise ConfigError(f"invalid duration: {raw!r} (use e.g. 60000, 15m, 30d, PT15M)")
        amount = int(match.group(1))
        unit = (match.group(2) or "ms").lower()
        total = amount * _UNIT_MILLIS[unit] / 1000
    if total <= 0:
        raise ConfigError("JWT TTLs must be positive")
    # Keep whole-second values as ints (same representation as the Java long
    # sample) while preserving sub-second fractions.
    return int(total) if float(total).is_integer() else total


def _host_token(host: str) -> tuple[str, ...]:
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
        if addresses and all(address in {"127.0.0.1", "::1"} for address in addresses):
            resolved.add("local")
        else:
            resolved.update(addresses)
    return tuple(sorted(resolved))


def _database_identity(dsn: str) -> tuple[tuple[str, ...], int, str]:
    try:
        info = conninfo_to_dict(dsn)
        user = str(info.get("user") or getpass.getuser())
        # libpq defaults: missing host means Unix socket; missing dbname means user.
        host = _host_token(str(info.get("hostaddr") or info.get("host") or ""))
        port = int(info.get("port") or 5432)
        dbname = str(info.get("dbname") or user)
    except Exception as ex:  # noqa: BLE001 - report the configuration key, not the DSN
        raise ConfigError("invalid database URL in public API configuration") from ex
    return host, port, dbname


def _require_same_database(
    left_name: str, left_dsn: str, right_name: str, right_dsn: str
) -> None:
    if _database_identity(left_dsn) != _database_identity(right_dsn):
        raise ConfigError(
            f"{left_name} and {right_name} point to different databases; "
            "refusing to start with split API/worker/Flyway targets"
        )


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
    # pgJDBC property names are case-sensitive; only exact `ssl` and `sslmode`
    # are recognized. Everything else would be an unknown driver property.
    has_explicit_sslmode = any(key == "sslmode" for key, _ in pairs)
    query = []
    current_schema = None
    for key, value in pairs:
        if key == "currentSchema":
            current_schema = value
            continue
        if key == "ssl":
            if has_explicit_sslmode:
                # libpq rejects JDBC's `ssl` parameter; explicit sslmode wins.
                continue
            key = "sslmode"
            # pgJDBC: bare/empty ssl and case-insensitive "true" -> verify-full;
            # whitespace or any other value is false -> prefer.
            value = _JDBC_SSL_TRUE if value == "" or value.lower() == "true" else _JDBC_SSL_FALSE
        elif key == "sslmode":
            value = value.lower()
        elif key != "sslmode" and key.lower() in {"ssl", "sslmode"}:
            # Differently-cased variants are unknown to pgJDBC; libpq would
            # reject them, so drop them and fall back to the driver default.
            continue
        query.append((key, value))
    if current_schema:
        query = _with_search_path(query, current_schema)
    return urlunsplit(("postgresql", netloc, parsed.path, urlencode(query, quote_via=quote), ""))


def _with_search_path(query: list[tuple[str, str]], schema: str) -> list[tuple[str, str]]:
    setting = "-c search_path=" + schema.replace("\\", "\\\\").replace(" ", "\\ ")
    result = []
    merged = False
    for key, value in query:
        if key == "options":
            result.append((key, f"{value} {setting}".strip()))
            merged = True
        else:
            result.append((key, value))
    if not merged:
        result.append(("options", setting))
    return result



def _normalized_server(conn) -> tuple:
    row = conn.execute(
        """
        SELECT current_database(),
               current_schema(),
               COALESCE(host(inet_server_addr()), 'local'),
               COALESCE(inet_server_port(), 0),
               pg_postmaster_start_time()
        """
    ).fetchone()
    dbname, schema, address, port, started = row
    if address and (address in {"127.0.0.1", "::1"}):
        address = "local"
    return dbname, schema, address, port, started


def verify_worker_database_target(api_dsn: str, worker_dsn: str) -> None:
    """Compare the *connected* API and worker targets before serving traffic.

    String DSNs can differ while pointing at the same database (hostaddr,
    socket/TCP, aliases) or look equal while landing on different instances.
    """
    try:
        with psycopg.connect(api_dsn, connect_timeout=5) as api_conn:
            api_target = _normalized_server(api_conn)
        with psycopg.connect(worker_dsn, connect_timeout=5) as worker_conn:
            worker_target = _normalized_server(worker_conn)
    except Exception as ex:  # noqa: BLE001 - never print the DSN or credentials
        raise ConfigError(
            "unable to verify the public API and worker database targets"
        ) from ex
    if api_target != worker_target:
        raise ConfigError(
            "public API and worker connect to different databases/schemas/instances; "
            "refusing to start"
        )