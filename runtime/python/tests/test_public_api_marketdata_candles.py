"""Round 21 delivery: GET /api/v1/marketdata/candles in the Python public API.

Expectations are frozen literals mirroring the Java-measured evidence in
``pir/2026-11-24-001-java-to-python/iterations/020/evidence/marketdata-read``
(scenario_marketdata.py steps ca01-ca09 and its expectations.json); this file
is offline and never reads the pir/ tree. The behavioral source of truth is
CandleController.list, CandleService (list / resolveBars / loadNative /
trimTail / clampLimit / requireInstrument), Intervals and MoneyFormats:

- money strings: BigDecimal.stripTrailingZeros().toPlainString()
- instants: Jackson ISO_INSTANT (fraction in groups of three digits, trailing
  zero groups removed)
- ``to``-only is strict (<), ``from``+``to`` is inclusive on both ends, limit
  takes the NEWEST ``limit`` bars and returns them ascending, default limit
  300 (so an untruncated series only looks "full" while it has <= 300 bars)
- validation order: binding failures (400 default error body) first, then the
  case-sensitive interval whitelist (400 VALIDATION_ERROR), then instrument
  existence (404)
- derived intervals (1w/1M/1y) without native bars aggregate from daily bars
  in Java; aggregation is delivered in a later round, so the Python API
  answers 501 NOT_IMPLEMENTED instead of faking an empty success.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from conftest import seed_candle, seed_instrument
from fastapi.testclient import TestClient

from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.marketdata_service import MarketDataService
from tradepulse_runtime.public_api.spring_binding import parse_spring_instant

UTC = timezone.utc

# Frozen seed constants from scenario_marketdata.py (all literals).
BTC_ID = "BINANCE:SPOT:BTCUSDT"
ZEC_ID = "BINANCE:SPOT:ZECUSDT"
AAA_ID = "BINANCE:SPOT:AAAUSDT"
BIG_ID = "BINANCE:SPOT:BIGUSDT"

# (open_time, open, high, low, close, volume, as_of)
BTC_BARS = [
    ("2026-06-01T00:00:00Z", "100.10", "106.20", "99.0005", "105.50",
     "1234.5000", "2026-06-01T10:45:00.123456Z"),
    ("2026-06-02T00:00:00Z", "105.50", "107.25", "104.10", "106.75",
     "2000.1250", "2026-06-02T10:45:00.123456Z"),
    ("2026-06-03T00:00:00Z", "106.75", "108.50", "105.25", "107.80",
     "987.6543", "2026-06-03T10:45:00.123456Z"),
    ("2026-06-04T00:00:00Z", "107.80", "109.90", "106.30", "108.95",
     "3210.9876", "2026-06-04T10:45:00.123456Z"),
    ("2026-06-05T00:00:00Z", "108.95", "110.40", "108.05", "109.35",
     "4500.0001", "2026-06-05T10:45:00.123456Z"),
]

INTERVAL_ERROR_MESSAGE = "interval must be one of 5m, 15m, 1h, 4h, 1d, 1w, 1M, 1y"
JAVA_TIMESTAMP_SHAPE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")

# Expected response items, byte-identical to the Java-measured bodies in
# candles-java-expected-vs-actual.json (ca01).
BTC_EXPECTED_BARS = [
    {
        "instrumentId": BTC_ID,
        "venue": "BINANCE",
        "interval": "1d",
        "openTime": "2026-06-01T00:00:00Z",
        "open": "100.1",
        "high": "106.2",
        "low": "99.0005",
        "close": "105.5",
        "volume": "1234.5",
        "source": "CSV_IMPORT",
        "asOf": "2026-06-01T10:45:00.123456Z",
    },
    {
        "instrumentId": BTC_ID,
        "venue": "BINANCE",
        "interval": "1d",
        "openTime": "2026-06-02T00:00:00Z",
        "open": "105.5",
        "high": "107.25",
        "low": "104.1",
        "close": "106.75",
        "volume": "2000.125",
        "source": "CSV_IMPORT",
        "asOf": "2026-06-02T10:45:00.123456Z",
    },
    {
        "instrumentId": BTC_ID,
        "venue": "BINANCE",
        "interval": "1d",
        "openTime": "2026-06-03T00:00:00Z",
        "open": "106.75",
        "high": "108.5",
        "low": "105.25",
        "close": "107.8",
        "volume": "987.6543",
        "source": "CSV_IMPORT",
        "asOf": "2026-06-03T10:45:00.123456Z",
    },
    {
        "instrumentId": BTC_ID,
        "venue": "BINANCE",
        "interval": "1d",
        "openTime": "2026-06-04T00:00:00Z",
        "open": "107.8",
        "high": "109.9",
        "low": "106.3",
        "close": "108.95",
        "volume": "3210.9876",
        "source": "CSV_IMPORT",
        "asOf": "2026-06-04T10:45:00.123456Z",
    },
    {
        "instrumentId": BTC_ID,
        "venue": "BINANCE",
        "interval": "1d",
        "openTime": "2026-06-05T00:00:00Z",
        "open": "108.95",
        "high": "110.4",
        "low": "108.05",
        "close": "109.35",
        "volume": "4500.0001",
        "source": "CSV_IMPORT",
        "asOf": "2026-06-05T10:45:00.123456Z",
    },
]

# AAA bulk series: 305 daily bars proving the default limit of 300 (ca08/ca09).
AAA_BAR_COUNT = 305
AAA_BASE_DAY = datetime(2026, 1, 1, tzinfo=UTC)
AAA_AS_OF = datetime(2026, 10, 31, 12, 0, 0, 654321, tzinfo=UTC)
BIG_BAR_COUNT = 2001


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _jmoney(value: Decimal) -> str:
    """BigDecimal.stripTrailingZeros().toPlainString() (frozen jmoney rule)."""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _expected_aaa_bar(index: int) -> dict:
    # scenario_marketdata._bar_aaa: open=50+i/100, close=open+1, high=close,
    # low=open, volume=7+i/1000, open_time=2026-01-01 + i days.
    opened = Decimal(50) + Decimal(index) / Decimal(100)
    closed = opened + Decimal(1)
    volume = Decimal(7) + Decimal(index) / Decimal(1000)
    open_time = (AAA_BASE_DAY + timedelta(days=index)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "instrumentId": AAA_ID,
        "venue": "BINANCE",
        "interval": "1d",
        "openTime": open_time,
        "open": _jmoney(opened),
        "high": _jmoney(closed),
        "low": _jmoney(opened),
        "close": _jmoney(closed),
        "volume": _jmoney(volume),
        "source": "CSV_IMPORT",
        "asOf": "2026-10-31T12:00:00.654321Z",
    }


# Literal anchors for the AAA generator (first and last frozen bars).
assert _expected_aaa_bar(0) == {
    "instrumentId": AAA_ID,
    "venue": "BINANCE",
    "interval": "1d",
    "openTime": "2026-01-01T00:00:00Z",
    "open": "50",
    "high": "51",
    "low": "50",
    "close": "51",
    "volume": "7",
    "source": "CSV_IMPORT",
    "asOf": "2026-10-31T12:00:00.654321Z",
}
assert _expected_aaa_bar(AAA_BAR_COUNT - 1) == {
    "instrumentId": AAA_ID,
    "venue": "BINANCE",
    "interval": "1d",
    "openTime": "2026-11-01T00:00:00Z",
    "open": "53.04",
    "high": "54.04",
    "low": "53.04",
    "close": "54.04",
    "volume": "7.304",
    "source": "CSV_IMPORT",
    "asOf": "2026-10-31T12:00:00.654321Z",
}

AAA_EXPECTED_BARS = [_expected_aaa_bar(index) for index in range(AAA_BAR_COUNT)]


def _seed_market_bars(store) -> None:
    seed_instrument(store, instrument_id=BTC_ID, symbol="BTCUSDT", name="Bitcoin Pir20")
    seed_instrument(store, instrument_id=ZEC_ID, symbol="ZECUSDT", name="Zcash Pir20")
    seed_instrument(store, instrument_id=AAA_ID, symbol="AAAUSDT", name="AlphaAAA Pir20")
    for open_time, opened, high, low, closed, volume, as_of in BTC_BARS:
        seed_candle(
            store,
            instrument_id=BTC_ID,
            open_time=_moment(open_time),
            open=Decimal(opened),
            high=Decimal(high),
            low=Decimal(low),
            close=Decimal(closed),
            volume=Decimal(volume),
            source="CSV_IMPORT",
            as_of=_moment(as_of),
        )
    for index in range(AAA_BAR_COUNT):
        opened = Decimal(50) + Decimal(index) / Decimal(100)
        seed_candle(
            store,
            instrument_id=AAA_ID,
            open_time=AAA_BASE_DAY + timedelta(days=index),
            open=opened,
            high=opened + Decimal(1),
            low=opened,
            close=opened + Decimal(1),
            volume=Decimal(7) + Decimal(index) / Decimal(1000),
            source="CSV_IMPORT",
            as_of=AAA_AS_OF,
        )


@pytest.fixture
def market_bars(store):
    _seed_market_bars(store)
    return store


@pytest.fixture
def candles_client(app, market_bars) -> TestClient:
    return TestClient(app)


def _auth(client: TestClient) -> dict[str, str]:
    tokens = client.post(
        "/api/v1/auth/register",
        json={"email": "candles@tradepulse.test", "password": "secret1"},
    ).json()
    return {"Authorization": f"Bearer {tokens['accessToken']}"}


def _get(client: TestClient, query: str, headers: dict[str, str] | None = None):
    return client.get(f"/api/v1/marketdata/candles?{query}", headers=headers)


def _assert_default_error(response, path: str) -> None:
    assert response.status_code == 400
    body = response.json()
    assert body["status"] == 400
    assert body["error"] == "Bad Request"
    assert body["path"] == path
    assert JAVA_TIMESTAMP_SHAPE.match(body["timestamp"]), body["timestamp"]


# ---------------------------------------------------------------------------
# Service layer (Java CandleService.list semantics)
# ---------------------------------------------------------------------------


def test_service_full_series_is_ascending_with_last_bar_meta(market_bars):
    body = MarketDataService(market_bars).list_candles(BTC_ID, "1d", None, None, None)
    assert body == {
        "items": BTC_EXPECTED_BARS,
        "source": "CSV_IMPORT",
        "asOf": "2026-06-05T10:45:00.123456Z",
    }


def test_service_limit_keeps_newest_bars_ascending(market_bars):
    body = MarketDataService(market_bars).list_candles(BTC_ID, "1d", None, None, 3)
    assert body == {
        "items": BTC_EXPECTED_BARS[-3:],
        "source": "CSV_IMPORT",
        "asOf": "2026-06-05T10:45:00.123456Z",
    }


def test_service_to_only_is_strictly_before(market_bars):
    body = MarketDataService(market_bars).list_candles(
        BTC_ID, "1d", None, _moment("2026-06-03T00:00:00Z"), None
    )
    assert [item["openTime"] for item in body["items"]] == [
        "2026-06-01T00:00:00Z",
        "2026-06-02T00:00:00Z",
    ]


def test_service_from_and_to_are_inclusive(market_bars):
    body = MarketDataService(market_bars).list_candles(
        BTC_ID,
        "1d",
        _moment("2026-06-02T00:00:00Z"),
        _moment("2026-06-04T00:00:00Z"),
        None,
    )
    assert [item["openTime"] for item in body["items"]] == [
        "2026-06-02T00:00:00Z",
        "2026-06-03T00:00:00Z",
        "2026-06-04T00:00:00Z",
    ]


def test_service_from_only_is_ignored_like_java(market_bars):
    # Java hasRange requires both ends; from alone falls through to the
    # unbounded path (newest 300, ascending).
    body = MarketDataService(market_bars).list_candles(
        BTC_ID, "1d", _moment("2026-06-02T00:00:00Z"), None, None
    )
    assert body["items"] == BTC_EXPECTED_BARS


def test_service_range_with_explicit_limit_trims_tail(market_bars):
    body = MarketDataService(market_bars).list_candles(
        BTC_ID,
        "1d",
        _moment("2026-06-01T00:00:00Z"),
        _moment("2026-06-05T00:00:00Z"),
        2,
    )
    assert body["items"] == BTC_EXPECTED_BARS[-2:]


def test_service_clamps_limit_to_one_and_two_thousand(store):
    seed_instrument(store, instrument_id=BIG_ID, symbol="BIGUSDT", name="Big")
    for index in range(BIG_BAR_COUNT):
        day = datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=index)
        seed_candle(
            store,
            instrument_id=BIG_ID,
            open_time=day,
            open=Decimal(index),
            close=Decimal(index),
            volume=Decimal(1),
        )
    service = MarketDataService(store)

    clamped_high = service.list_candles(BIG_ID, "1d", None, None, 2001)
    assert len(clamped_high["items"]) == 2000
    assert clamped_high["items"][0]["openTime"] == "2020-01-02T00:00:00Z"
    assert clamped_high["items"][-1]["openTime"] == "2025-06-23T00:00:00Z"

    zero = service.list_candles(BIG_ID, "1d", None, None, 0)
    assert [item["openTime"] for item in zero["items"]] == ["2025-06-23T00:00:00Z"]

    negative = service.list_candles(BIG_ID, "1d", None, None, -7)
    assert [item["openTime"] for item in negative["items"]] == ["2025-06-23T00:00:00Z"]


def test_service_empty_series_has_null_meta(market_bars):
    body = MarketDataService(market_bars).list_candles(ZEC_ID, "1d", None, None, None)
    assert body == {"items": [], "source": None, "asOf": None}


def test_service_unknown_instrument_is_not_found(market_bars):
    with pytest.raises(ApiError) as excinfo:
        MarketDataService(market_bars).list_candles("BINANCE:SPOT:NOPE", "1d", None, None, None)
    assert excinfo.value.status == 404
    assert excinfo.value.code.value == "NOT_FOUND"
    assert excinfo.value.message == "Instrument not found"


def test_service_interval_validation_precedes_instrument_lookup(market_bars):
    with pytest.raises(ApiError) as excinfo:
        MarketDataService(market_bars).list_candles("BINANCE:SPOT:NOPE", "2h", None, None, None)
    assert excinfo.value.status == 400
    assert excinfo.value.message == INTERVAL_ERROR_MESSAGE


def test_service_derived_interval_without_native_bars_is_not_implemented(market_bars):
    # Java aggregates 1w/1M/1y from daily bars; that path ships in a later
    # round and must not masquerade as an empty success here.
    with pytest.raises(ApiError) as excinfo:
        MarketDataService(market_bars).list_candles(BTC_ID, "1w", None, None, None)
    assert excinfo.value.status == 501
    assert excinfo.value.code.value == "NOT_IMPLEMENTED"


def test_service_derived_interval_with_native_bars_serves_native_path(market_bars):
    seed_candle(
        market_bars,
        instrument_id=BTC_ID,
        open_time=datetime(2026, 6, 1, tzinfo=UTC),
        open=Decimal("100"),
        close=Decimal("110"),
        volume=Decimal("1234.5"),
        interval="1w",
        source="BINANCE_REST",
        as_of=datetime(2026, 6, 7, 23, 0, 0, 500000, tzinfo=UTC),
    )
    body = MarketDataService(market_bars).list_candles(BTC_ID, "1w", None, None, None)
    assert body["items"] == [
        {
            "instrumentId": BTC_ID,
            "venue": "BINANCE",
            "interval": "1w",
            "openTime": "2026-06-01T00:00:00Z",
            "open": "100",
            "high": "110",
            "low": "100",
            "close": "110",
            "volume": "1234.5",
            "source": "BINANCE_REST",
            "asOf": "2026-06-07T23:00:00.500Z",
        }
    ]
    assert body["source"] == "BINANCE_REST"
    assert body["asOf"] == "2026-06-07T23:00:00.500Z"


def test_service_non_native_interval_without_bars_is_an_empty_success(market_bars):
    # A non-derived interval simply has no bars; unlike derived intervals this
    # is Java's empty loadNative result.
    body = MarketDataService(market_bars).list_candles(BTC_ID, "5m", None, None, None)
    assert body == {"items": [], "source": None, "asOf": None}


# ---------------------------------------------------------------------------
# Instant binding: Spring @DateTimeFormat(iso = ISO.DATE_TIME) + Instant.from
# (CandleController from/to, measured in the round 21 Java/Python replay):
# an offset is REQUIRED and RESPECTED, a local date-time without an offset
# is a binding failure, literals are case-sensitive (uppercase T/Z), and an
# EMPTY query value binds to null at the route layer.
# ---------------------------------------------------------------------------


def test_parse_spring_instant_accepts_z_offset_and_fraction_forms():
    assert parse_spring_instant("2026-06-03T00:00:00Z") == datetime(2026, 6, 3, tzinfo=UTC)
    assert parse_spring_instant("2026-06-03T00:00:00+00:00") == datetime(2026, 6, 3, tzinfo=UTC)
    assert parse_spring_instant("2026-06-03T00:00:00.500Z") == datetime(
        2026, 6, 3, 0, 0, 0, 500000, tzinfo=UTC
    )
    # Seconds are optional.
    assert parse_spring_instant("2026-06-03T00:00Z") == datetime(2026, 6, 3, tzinfo=UTC)
    # Up to 9 fraction digits; beyond microseconds is truncated.
    assert parse_spring_instant("2026-06-03T00:00:00.123456789Z") == datetime(
        2026, 6, 3, 0, 0, 0, 123456, tzinfo=UTC
    )


def test_parse_spring_instant_respects_the_offset():
    assert parse_spring_instant("2026-06-03T08:00:00+08:00") == datetime(
        2026, 6, 3, 0, 0, tzinfo=UTC
    )
    assert parse_spring_instant("2026-06-03T00:00:00-05:00") == datetime(
        2026, 6, 3, 5, 0, tzinfo=UTC
    )


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "2026-06-03",
        "2026-06-03 00:00:00",
        "not-a-date",
        # A local date-time without an offset is a binding failure
        # (Instant.from has no zone to resolve) - Java-measured deviation.
        "2026-06-03T00:00:00",
        # Case-sensitive formatter literals.
        "2026-06-03t00:00:00Z",
        "2026-06-03T00:00:00z",
        # No surrounding whitespace and no two-digit offsets.
        " 2026-06-03T00:00:00Z",
        "2026-06-03T00:00:00+08",
    ],
)
def test_parse_spring_instant_rejects_non_iso_date_time_input(raw):
    with pytest.raises(ValueError):
        parse_spring_instant(raw)


# ---------------------------------------------------------------------------
# Route layer: the frozen ca01-ca09 sample plus binding/auth/501 edges
# ---------------------------------------------------------------------------


def test_ca01_full_series_with_exact_money_precision(candles_client: TestClient):
    response = _get(candles_client, f"instrumentId={BTC_ID}&interval=1d", _auth(candles_client))
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    body = response.json()
    assert body == {"items": BTC_EXPECTED_BARS, "source": "CSV_IMPORT",
                    "asOf": "2026-06-05T10:45:00.123456Z"}
    # Java record key order is part of the contract.
    assert list(body.keys()) == ["items", "source", "asOf"]
    assert list(body["items"][0].keys()) == [
        "instrumentId", "venue", "interval", "openTime", "open", "high", "low",
        "close", "volume", "source", "asOf",
    ]
    open_times = [item["openTime"] for item in body["items"]]
    assert open_times == sorted(open_times)


def test_ca02_limit_three_keeps_newest_bars(candles_client: TestClient):
    response = _get(
        candles_client, f"instrumentId={BTC_ID}&interval=1d&limit=3", _auth(candles_client)
    )
    assert response.status_code == 200
    assert response.json() == {
        "items": BTC_EXPECTED_BARS[-3:],
        "source": "CSV_IMPORT",
        "asOf": "2026-06-05T10:45:00.123456Z",
    }


def test_ca03_to_is_strictly_before(candles_client: TestClient):
    response = _get(
        candles_client,
        f"instrumentId={BTC_ID}&interval=1d&to=2026-06-03T00:00:00Z",
        _auth(candles_client),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["items"] == BTC_EXPECTED_BARS[:2]
    assert all(item["openTime"] < "2026-06-03T00:00:00Z" for item in body["items"])


def test_ca04_from_and_to_are_both_inclusive(candles_client: TestClient):
    response = _get(
        candles_client,
        f"instrumentId={BTC_ID}&interval=1d"
        "&from=2026-06-02T00:00:00Z&to=2026-06-04T00:00:00Z",
        _auth(candles_client),
    )
    assert response.status_code == 200
    assert response.json() == {
        "items": BTC_EXPECTED_BARS[1:4],
        "source": "CSV_IMPORT",
        "asOf": "2026-06-04T10:45:00.123456Z",
    }


def test_empty_to_binds_to_null_and_returns_full_series(candles_client: TestClient):
    # Java-measured: `to=` binds to null -> unfiltered full series.
    response = _get(
        candles_client,
        f"instrumentId={BTC_ID}&interval=1d&to=",
        _auth(candles_client),
    )
    assert response.status_code == 200
    assert response.json() == {
        "items": BTC_EXPECTED_BARS,
        "source": "CSV_IMPORT",
        "asOf": "2026-06-05T10:45:00.123456Z",
    }


def test_empty_from_binds_to_null_and_returns_full_series(candles_client: TestClient):
    # Same null binding for `from=`; from alone stays ignored like Java.
    response = _get(
        candles_client,
        f"instrumentId={BTC_ID}&interval=1d&from=",
        _auth(candles_client),
    )
    assert response.status_code == 200
    assert response.json() == {
        "items": BTC_EXPECTED_BARS,
        "source": "CSV_IMPORT",
        "asOf": "2026-06-05T10:45:00.123456Z",
    }


def test_offset_to_is_respected_in_utc_conversion(candles_client: TestClient):
    # 2026-06-03T08:00+08:00 == 2026-06-03T00:00Z: strict < keeps [06-01, 06-02].
    response = _get(
        candles_client,
        f"instrumentId={BTC_ID}&interval=1d&to=2026-06-03T08:00:00%2B08:00",
        _auth(candles_client),
    )
    assert response.status_code == 200
    assert [item["openTime"] for item in response.json()["items"]] == [
        "2026-06-01T00:00:00Z",
        "2026-06-02T00:00:00Z",
    ]


def test_plus0000_to_behaves_like_z(candles_client: TestClient):
    response = _get(
        candles_client,
        f"instrumentId={BTC_ID}&interval=1d&to=2026-06-03T00:00:00%2B00:00",
        _auth(candles_client),
    )
    assert response.status_code == 200
    assert [item["openTime"] for item in response.json()["items"]] == [
        "2026-06-01T00:00:00Z",
        "2026-06-02T00:00:00Z",
    ]


def test_negative_offset_to_converts_to_later_instant(candles_client: TestClient):
    # 2026-06-03T00:00-05:00 == 2026-06-03T05:00Z: strict < keeps [06-01..06-03].
    response = _get(
        candles_client,
        f"instrumentId={BTC_ID}&interval=1d&to=2026-06-03T00:00:00-05:00",
        _auth(candles_client),
    )
    assert response.status_code == 200
    assert [item["openTime"] for item in response.json()["items"]] == [
        "2026-06-01T00:00:00Z",
        "2026-06-02T00:00:00Z",
        "2026-06-03T00:00:00Z",
    ]


def test_local_to_without_offset_fails_binding(candles_client: TestClient):
    # Java-measured deviation: ISO_DATE_TIME + Instant.from has no zone to
    # resolve, so a local date-time fails binding with the default error body.
    response = _get(
        candles_client,
        f"instrumentId={BTC_ID}&interval=1d&to=2026-06-03T00:00:00",
        _auth(candles_client),
    )
    _assert_default_error(response, "/api/v1/marketdata/candles")


def test_ca05_instrument_without_bars_is_empty_with_null_meta(candles_client: TestClient):
    response = _get(candles_client, f"instrumentId={ZEC_ID}&interval=1d", _auth(candles_client))
    assert response.status_code == 200
    assert response.json() == {"items": [], "source": None, "asOf": None}


def test_ca06_unsupported_interval_is_a_validation_error(candles_client: TestClient):
    response = _get(
        candles_client, f"instrumentId={BTC_ID}&interval=2h", _auth(candles_client)
    )
    assert response.status_code == 400
    assert response.json() == {"code": "VALIDATION_ERROR", "message": INTERVAL_ERROR_MESSAGE}


def test_ca07_unknown_instrument_is_not_found(candles_client: TestClient):
    response = _get(
        candles_client, "instrumentId=BINANCE:SPOT:NOPE-PIR20&interval=1d", _auth(candles_client)
    )
    assert response.status_code == 404
    assert response.json() == {"code": "NOT_FOUND", "message": "Instrument not found"}


def test_ca08_default_limit_is_300_of_305_bars(candles_client: TestClient):
    response = _get(candles_client, f"instrumentId={AAA_ID}&interval=1d", _auth(candles_client))
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 300
    # The newest 300 bars, ascending.
    assert body["items"] == AAA_EXPECTED_BARS[5:]
    assert body["items"][0]["openTime"] == "2026-01-06T00:00:00Z"
    assert body["source"] == "CSV_IMPORT"
    assert body["asOf"] == "2026-10-31T12:00:00.654321Z"


def test_ca09_explicit_limit_305_returns_all_bars(candles_client: TestClient):
    response = _get(
        candles_client, f"instrumentId={AAA_ID}&interval=1d&limit=305", _auth(candles_client)
    )
    assert response.status_code == 200
    body = response.json()
    assert body == {"items": AAA_EXPECTED_BARS, "source": "CSV_IMPORT",
                    "asOf": "2026-10-31T12:00:00.654321Z"}


def test_missing_required_instrument_id_fails_binding(candles_client: TestClient):
    response = _get(candles_client, "interval=1d", _auth(candles_client))
    _assert_default_error(response, "/api/v1/marketdata/candles")


def test_missing_required_interval_fails_binding(candles_client: TestClient):
    response = _get(candles_client, f"instrumentId={BTC_ID}", _auth(candles_client))
    _assert_default_error(response, "/api/v1/marketdata/candles")


def test_empty_instrument_id_reaches_business_as_not_found(candles_client: TestClient):
    response = _get(candles_client, "instrumentId=&interval=1d", _auth(candles_client))
    assert response.status_code == 404
    assert response.json() == {"code": "NOT_FOUND", "message": "Instrument not found"}


def test_empty_interval_reaches_interval_validation(candles_client: TestClient):
    response = _get(candles_client, f"instrumentId={BTC_ID}&interval=", _auth(candles_client))
    assert response.status_code == 400
    assert response.json() == {"code": "VALIDATION_ERROR", "message": INTERVAL_ERROR_MESSAGE}


def test_non_integer_limit_fails_binding(candles_client: TestClient):
    response = _get(
        candles_client, f"instrumentId={BTC_ID}&interval=1d&limit=abc", _auth(candles_client)
    )
    _assert_default_error(response, "/api/v1/marketdata/candles")


def test_empty_limit_defaults_to_300(candles_client: TestClient):
    response = _get(
        candles_client, f"instrumentId={BTC_ID}&interval=1d&limit=", _auth(candles_client)
    )
    assert response.status_code == 200
    assert len(response.json()["items"]) == 5


def test_interval_validation_precedes_instrument_lookup(candles_client: TestClient):
    response = _get(
        candles_client, "instrumentId=BINANCE:SPOT:NOPE&interval=2h", _auth(candles_client)
    )
    assert response.status_code == 400
    assert response.json() == {"code": "VALIDATION_ERROR", "message": INTERVAL_ERROR_MESSAGE}


def test_unsupported_time_parameter_fails_binding(candles_client: TestClient):
    response = _get(
        candles_client,
        f"instrumentId={BTC_ID}&interval=1d&from=not-a-date",
        _auth(candles_client),
    )
    _assert_default_error(response, "/api/v1/marketdata/candles")


def test_candles_require_authentication(candles_client: TestClient):
    response = _get(candles_client, f"instrumentId={BTC_ID}&interval=1d")
    assert response.status_code == 401
    assert response.json() == {"code": "UNAUTHORIZED", "message": "Authentication required"}


def test_derived_interval_without_native_bars_answers_501(candles_client: TestClient):
    response = _get(candles_client, f"instrumentId={BTC_ID}&interval=1w", _auth(candles_client))
    assert response.status_code == 501
    assert response.json() == {
        "code": "NOT_IMPLEMENTED",
        "message": "interval 1w is aggregated from 1d and not implemented yet",
    }
