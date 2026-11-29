from __future__ import annotations

import pytest

from tradepulse_runtime.public_api.spring_binding import (
    parse_java_long,
    parse_spring_enum,
    parse_spring_int,
    parse_spring_uuid,
    trim_all_whitespace,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1", 1),
        (" 1 ", 1),
        ("1 2", 12),
        ("\uff11\uff12", 12),
        ("0x10", 16),
        ("0X10", 16),
        ("#10", 16),
        ("+1", 1),
        ("-1", -1),
        ("-0x10", -16),
        ("010", 10),
        ("08", 8),
    ],
)
def test_spring_int_accepts_what_number_utils_accepts(raw, expected):
    assert parse_spring_int(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["", "abc", "1_0", "+0x10", "1.5", " ", "2147483648", "-2147483649", "\uff0b1"],
)
def test_spring_int_rejects_what_number_utils_rejects(raw):
    with pytest.raises(ValueError):
        parse_spring_int(raw)


def test_java_long_rejects_underscores_and_whitespace():
    assert parse_java_long("+10") == 10
    assert parse_java_long("-10") == -10
    assert parse_java_long("\uff11\uff10") == 10
    assert parse_java_long("+\uff11\uff10") == 10
    for raw in ("1_0", " 10", "10 ", "", "abc", "9223372036854775808"):
        with pytest.raises(ValueError):
            parse_java_long(raw)


def test_spring_uuid_accepts_short_groups_but_not_braces_or_whitespace():
    expected = "00000001-0001-0001-0001-000000000001"
    assert str(parse_spring_uuid("1-1-1-1-1")) == expected
    assert str(parse_spring_uuid("00000001-0001-0001-0001-00000000001")) == expected
    # JDK masks each component to its width and accepts fullwidth digits.
    assert (
        str(parse_spring_uuid("0-10000-0-0-1"))
        == "00000000-0000-0000-0000-000000000001"
    )
    assert str(parse_spring_uuid("1-1-1-1-1".translate(str.maketrans("0123456789", "０１２３４５６７８９")))) == expected
    assert str(parse_spring_uuid("ffffffff-ffff-ffff-ffff-ffffffffffff")) == "ffffffff-ffff-ffff-ffff-ffffffffffff"
    for raw in (
        "00000001000100010001000000000001",
        "{1-1-1-1-1}",
        " 1-1-1-1-1 ",
        "1-1-1-1",
        "1-1-1-1-1-1",
        "1-1-1-1-xyz",
        "0-0-0-0-ffffffffffffffff",
        "00000000-0000-0000-0000-0000000000000",
        "",
    ):
        with pytest.raises(ValueError):
            parse_spring_uuid(raw)


def test_spring_enum_trims_and_treats_empty_as_null():
    allowed = frozenset({"CRYPTO", "CN_STOCK"})
    assert parse_spring_enum(None, allowed) is None
    assert parse_spring_enum("", allowed) is None
    assert parse_spring_enum("   ", allowed) is None
    assert parse_spring_enum(" CRYPTO ", allowed) == "CRYPTO"
    with pytest.raises(ValueError):
        parse_spring_enum("C RYPTO", allowed)
    with pytest.raises(ValueError):
        parse_spring_enum("crypto", allowed)


def test_trim_all_whitespace_keeps_non_breaking_spaces():
    assert trim_all_whitespace(" a\tb\nc ") == "abc"
    assert trim_all_whitespace("\u00a0") == "\u00a0"