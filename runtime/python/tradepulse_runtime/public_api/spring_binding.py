"""Spring MVC / JDK scalar binding rules used by the public API.

The Java endpoints accept more than Python's ``int()``/``UUID()``: query
parameters are trimmed and support hex, path variables use ``Long.parseLong``
without trimming, and UUIDs allow shortened groups and optional braces.
"""

from __future__ import annotations

import re
from datetime import datetime
from uuid import UUID

_MASK64 = (1 << 64) - 1
_INT32_MIN = -(2**31)
_INT32_MAX = 2**31 - 1
_INT64_MIN = -(2**63)
_INT64_MAX = 2**63 - 1
_HEX = frozenset("0123456789abcdefABCDEF")
_LONG_MAX = (1 << 63) - 1
# DateTimeFormatter.ISO_DATE_TIME + Instant.from (the CandleController
# from/to binding): date T time with OPTIONAL seconds and an OPTIONAL
# fraction of up to 9 digits, then a REQUIRED offset ('Z' or '+hh:mm' with
# optional ':ss'). Case-sensitive literals (uppercase T/Z), no surrounding
# whitespace. Two-digit offsets ('+08') are NOT accepted by appendOffset.
_SPRING_INSTANT_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?"
    r"(?:Z|[+-]\d{2}:\d{2}(?::\d{2})?)$"
)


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
    """``@DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME) Instant`` binding.

    Java parses the text with ``DateTimeFormatter.ISO_DATE_TIME`` and reads
    the value through ``Instant.from`` (CandleController from/to), so:

    - an offset is REQUIRED and RESPECTED: ``...Z`` or ``...±hh:mm[:ss]``
      converts to the UTC instant it denotes (``2026-06-03T08:00+08:00`` is
      ``2026-06-03T00:00Z``);
    - a local date-time WITHOUT an offset is a binding failure
      (``Instant.from`` has no zone to resolve);
    - the predefined formatter's literals are case-sensitive: only an
      uppercase ``T`` separator and ``Z`` are accepted;
    - fractions carry up to 9 digits; digits beyond microsecond precision
      are truncated because Python datetimes have no nanosecond field (the
      sub-microsecond tail cannot flip a strict comparison against the
      microsecond-stored bar times);
    - whitespace is not trimmed and blank text is a binding failure (the
      router converts an EMPTY query value to null before calling this).
    """
    if not raw.strip():
        raise ValueError("blank instant")
    match = _SPRING_INSTANT_RE.match(raw)
    if match is None:
        raise ValueError(
            "invalid ISO date-time: offset is required (Z or +/-hh:mm), "
            "uppercase T/Z only, no surrounding whitespace")
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00", 1))
    except ValueError as ex:
        raise ValueError("invalid ISO date-time components") from ex
