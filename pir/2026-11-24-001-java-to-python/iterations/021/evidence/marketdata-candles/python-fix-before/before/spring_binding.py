"""Spring MVC / JDK scalar binding rules used by the public API.

The Java endpoints accept more than Python's ``int()``/``UUID()``: query
parameters are trimmed and support hex, path variables use ``Long.parseLong``
without trimming, and UUIDs allow shortened groups and optional braces.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

_MASK64 = (1 << 64) - 1
_INT32_MIN = -(2**31)
_INT32_MAX = 2**31 - 1
_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1
_HEX = frozenset("0123456789abcdefABCDEF")
_LONG_MAX = (1 << 63) - 1
# ISO date-time formatters start with an ASCII year, not a Unicode digit.
_ISO_YEAR_START = frozenset("0123456789")


def _decimal_digit(ch: str) -> int | None:
    if "0" <= ch <= "9":
        return ord(ch) - ord("0")
    if "\uff10" <= ch <= "\uff19":
        return ord(ch) - ord("\uff10")
    return None


def _hex_digit(ch: str) -> int | None:
    if ch in _HEX:
        return int(ch, 16)
    if "\uff10" <= ch <= "\uff19":
        return ord(ch) - ord("\uff10")
    if "\uff21" <= ch <= "\uff26":
        return ord(ch) - ord("\uff21") + 10
    if "\uff41" <= ch <= "\uff46":
        return ord(ch) - ord("\uff41") + 10
    return None
# Character.isWhitespace excludes the non-breaking spaces Python reports.
_NON_JAVA_SPACE = frozenset("\u00a0\u2007\u202f")


def trim_all_whitespace(text: str) -> str:
    """``StringUtils.trimAllWhitespace``: remove every Character.isWhitespace."""
    return "".join(ch for ch in text if not (ch.isspace() and ch not in _NON_JAVA_SPACE))


def parse_spring_int(raw: str) -> int:
    """``NumberUtils.parseNumber(String, Integer.class)`` for request params."""
    text = trim_all_whitespace(raw)
    if not text:
        raise ValueError("empty integer")
    sign = 1
    body = text
    had_plus = body.startswith("+")
    if body.startswith("-"):
        sign = -1
        body = body[1:]
    elif had_plus:
        body = body[1:]
    if body.startswith(("0x", "0X")) or body.startswith("#"):
        if had_plus:
            raise ValueError("sign before hex prefix")
        digits = body[2:] if body.startswith(("0x", "0X")) else body[1:]
        value = sign * _hex_value(digits)
        if not _INT32_MIN <= value <= _INT32_MAX:
            raise ValueError("integer out of 32-bit range")
        return value
    if not body or not all(ch.isdecimal() for ch in body):
        raise ValueError("invalid integer")
    value = sign * int(body, 10)
    if not _INT32_MIN <= value <= _INT32_MAX:
        raise ValueError("integer out of 32-bit range")
    return value


def _hex_value(digits: str) -> int:
    if not digits or not all(ch in _HEX for ch in digits):
        raise ValueError("invalid hex integer")
    value = int(digits, 16)
    if value > _INT32_MAX + 1:
        raise ValueError("hex integer out of 32-bit range")
    return value


def parse_java_long(raw: str) -> int:
    """``Long.parseLong``: Unicode decimal digits, ASCII sign, no whitespace."""
    if not raw:
        raise ValueError("empty long")
    sign = -1 if raw.startswith("-") else 1
    body = raw[1:] if raw[0] in "+-" else raw
    if not body:
        raise ValueError("invalid long")
    digits = [_decimal_digit(ch) for ch in body]
    if any(digit is None for digit in digits):
        raise ValueError("invalid long")
    value = sign * int("".join(str(digit) for digit in digits), 10)
    if not _INT64_MIN <= value <= _INT64_MAX:
        raise ValueError("long out of range")
    return value


def parse_spring_uuid(raw: str) -> UUID:
    """``UUID.fromString``: shortened groups, Unicode digits, 64-bit group cap."""
    if len(raw) > 36:
        raise ValueError("invalid UUID")
    parts = raw.split("-")
    if len(parts) != 5 or any(not part or len(part) > 16 for part in parts):
        raise ValueError("invalid UUID")
    values = []
    for part in parts:
        digits = [_hex_digit(ch) for ch in part]
        if any(digit is None for digit in digits):
            raise ValueError("invalid UUID")
        value = 0
        for digit in digits:
            value = value * 16 + digit
        if value > _LONG_MAX:  # Long.parseLong overflow, even though 16 digits parse
            raise ValueError("invalid UUID")
        values.append(value)
    most = ((values[0] & 0xFFFFFFFF) << 32) | ((values[1] & 0xFFFF) << 16) | (values[2] & 0xFFFF)
    least = ((values[3] & 0xFFFF) << 48) | (values[4] & 0xFFFFFFFFFFFF)
    return UUID(int=((most << 64) | least))


def parse_spring_enum(raw: str | None, allowed: frozenset[str]) -> str | None:
    """Enum query params: outer trim only, empty -> null, otherwise exact."""
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    if text not in allowed:
        raise ValueError("invalid enum value")
    return text


def parse_spring_uuid_param(raw: str) -> UUID:
    """Spring MVC ``@PathVariable UUID``: trim all whitespace, then the JDK parser.

    Unlike the service-side ``UUID.fromString`` call used by the strategy
    controller, Spring's converter removes inner and outer whitespace.
    """
    return parse_spring_uuid(trim_all_whitespace(raw))


def parse_spring_instant(raw: str) -> datetime:
    """``InstantFormatter`` for ``@RequestParam Instant``.

    Text ending in ``Z`` parses as an ISO-8601 instant; anything else parses as
    an ISO local date-time read at UTC. Blank or unparseable text is a binding
    failure. Both ISO formatters require a ``T``-separated time part, so a bare
    date or a space separator is rejected. Only ``...T00:00:00Z``-shaped values
    are pinned by frozen samples so far; other shapes follow the formatters.
    """
    if not raw.strip():
        raise ValueError("blank instant")
    if raw[:1] not in _ISO_YEAR_START or "T" not in raw:
        raise ValueError("invalid ISO date-time")
    if raw.endswith("Z"):
        try:
            return datetime.fromisoformat(raw[:-1] + "+00:00")
        except ValueError as ex:
            raise ValueError("invalid ISO instant") from ex
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError as ex:
        raise ValueError("invalid ISO local date-time") from ex
    if moment.tzinfo is not None:
        # ISO_LOCAL_DATE_TIME rejects offset-bearing text.
        raise ValueError("local date-time must not carry an offset")
    return moment.replace(tzinfo=timezone.utc)
