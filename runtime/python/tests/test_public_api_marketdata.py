from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from conftest import link_category, seed_candle, seed_category, seed_instrument
from fastapi.testclient import TestClient

UTC = timezone.utc


def _auth(client: TestClient) -> dict[str, str]:
    tokens = client.post(
        "/api/v1/auth/register",
        json={"email": "market@tradepulse.test", "password": "secret1"},
    ).json()
    return {"Authorization": f"Bearer {tokens['accessToken']}"}


@pytest.fixture
def market(store):
    seed_instrument(store, instrument_id="CRYPTO:BTCUSDT", symbol="BTCUSDT", name="Bitcoin")
    seed_instrument(store, instrument_id="CRYPTO:ETHUSDT", symbol="ETHUSDT", name="Ethereum")
    seed_instrument(
        store, instrument_id="CRYPTO:OLDUSDT", symbol="OLDUSDT", name="Old", status="DELISTED"
    )
    seed_instrument(
        store,
        instrument_id="CN_STOCK:600000",
        asset_class="CN_STOCK",
        venue="SSE",
        symbol="600000",
        name="Pudong Bank",
        base_currency="CNY",
        quote_currency="CNY",
        product_type="STOCK",
    )
    seed_category(store, category_id="cat-major", name="Majors", slug="majors")
    link_category(store, "cat-major", "CRYPTO:BTCUSDT")
    seed_candle(
        store,
        instrument_id="CRYPTO:BTCUSDT",
        open_time=datetime(2024, 1, 2, tzinfo=UTC),
        open=Decimal("100"),
        close=Decimal("110"),
        volume=Decimal("12.50"),
        as_of=datetime(2024, 1, 2, 0, 0, 0, 123000, tzinfo=UTC),
    )
    return store


def test_list_instruments_returns_page_and_latest_daily_bar(client: TestClient, market):
    response = client.get(
        "/api/v1/marketdata/instruments",
        params={"assetClass": "CRYPTO"},
        headers=_auth(client),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["page"] == 0
    assert body["size"] == 50
    assert body["total"] == 2
    assert [item["symbol"] for item in body["items"]] == ["BTCUSDT", "ETHUSDT"]

    bitcoin = body["items"][0]
    assert bitcoin == {
        "instrumentId": "CRYPTO:BTCUSDT",
        "assetClass": "CRYPTO",
        "venue": "BINANCE",
        "symbol": "BTCUSDT",
        "name": "Bitcoin",
        "baseCurrency": "BTC",
        "quoteCurrency": "USDT",
        "productType": "SPOT",
        "status": "ACTIVE",
        "lastPrice": "110",
        "changePct": "10",
        "volume": "12.5",
        "asOf": "2024-01-02T00:00:00.123Z",
        "categories": [],
    }
    ethereum = body["items"][1]
    assert ethereum["lastPrice"] is None
    assert ethereum["changePct"] is None
    assert ethereum["asOf"] is None


def test_list_filters_by_query_and_category(client: TestClient, market):
    headers = _auth(client)

    by_symbol = client.get(
        "/api/v1/marketdata/instruments",
        params={"assetClass": "CRYPTO", "q": "eth"},
        headers=headers,
    ).json()
    assert [item["symbol"] for item in by_symbol["items"]] == ["ETHUSDT"]

    by_name = client.get(
        "/api/v1/marketdata/instruments",
        params={"assetClass": "CRYPTO", "q": "bitcoin"},
        headers=headers,
    ).json()
    assert [item["symbol"] for item in by_name["items"]] == ["BTCUSDT"]

    by_category = client.get(
        "/api/v1/marketdata/instruments",
        params={"assetClass": "CRYPTO", "categoryId": "cat-major"},
        headers=headers,
    ).json()
    assert by_category["total"] == 1
    assert by_category["items"][0]["symbol"] == "BTCUSDT"


def test_list_clamps_page_and_size_like_java(client: TestClient, market):
    headers = _auth(client)

    clamped_low = client.get(
        "/api/v1/marketdata/instruments",
        params={"assetClass": "CRYPTO", "page": -3, "size": 0},
        headers=headers,
    ).json()
    assert clamped_low["page"] == 0
    assert clamped_low["size"] == 1
    assert len(clamped_low["items"]) == 1

    clamped_high = client.get(
        "/api/v1/marketdata/instruments",
        params={"assetClass": "CRYPTO", "size": 500},
        headers=headers,
    ).json()
    assert clamped_high["size"] == 200


def test_get_instrument_returns_categories_and_rejects_unknown(client: TestClient, market):
    headers = _auth(client)
    response = client.get("/api/v1/marketdata/instruments/CRYPTO:BTCUSDT", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["lastPrice"] == "110"
    assert body["categories"] == [
        {
            "categoryId": "cat-major",
            "scope": "SYSTEM",
            "assetClass": "CRYPTO",
            "name": "Majors",
            "slug": "majors",
        }
    ]

    delisted = client.get("/api/v1/marketdata/instruments/CRYPTO:OLDUSDT", headers=headers)
    assert delisted.status_code == 200
    assert delisted.json()["status"] == "DELISTED"

    missing = client.get("/api/v1/marketdata/instruments/NOPE", headers=headers)
    assert missing.status_code == 404
    assert missing.json() == {"code": "NOT_FOUND", "message": "Instrument not found"}


def test_marketdata_requires_authentication_and_valid_asset_class(client: TestClient, market):
    assert client.get("/api/v1/marketdata/instruments", params={"assetClass": "CRYPTO"}).status_code == 401

    headers = _auth(client)
    missing = client.get("/api/v1/marketdata/instruments", headers=headers)
    assert missing.status_code == 400
    assert missing.json()["status"] == 400

    empty = client.get(
        "/api/v1/marketdata/instruments", params={"assetClass": ""}, headers=headers
    )
    assert empty.status_code == 400

    invalid = client.get(
        "/api/v1/marketdata/instruments",
        params={"assetClass": "crypto"},
        headers=headers,
    )
    assert invalid.status_code == 400

    trimmed = client.get(
        "/api/v1/marketdata/instruments",
        params={"assetClass": " CRYPTO "},
        headers=headers,
    )
    assert trimmed.status_code == 200


def test_zero_change_and_zero_volume_format_as_java_bigdecimal(client: TestClient, store):
    seed_instrument(store, instrument_id="CRYPTO:FLATUSDT", symbol="FLATUSDT", name="Flat")
    seed_candle(
        store,
        instrument_id="CRYPTO:FLATUSDT",
        open_time=datetime(2024, 1, 2, tzinfo=UTC),
        open=Decimal("100.00"),
        close=Decimal("100.00"),
        volume=Decimal("0.0000"),
    )
    response = client.get(
        "/api/v1/marketdata/instruments/CRYPTO:FLATUSDT", headers=_auth(client)
    )
    body = response.json()
    assert body["lastPrice"] == "100"
    assert body["changePct"] == "0"
    assert body["volume"] == "0"


def test_extreme_numeric_36_18_values_keep_every_significant_digit(client: TestClient, store):
    seed_instrument(store, instrument_id="CRYPTO:EDGEUSDT", symbol="EDGEUSDT", name="Edge")
    seed_candle(
        store,
        instrument_id="CRYPTO:EDGEUSDT",
        open_time=datetime(2024, 1, 2, tzinfo=UTC),
        open=Decimal("0.000000000000000001"),
        close=Decimal("999999999999999999.999999999999999999"),
        volume=Decimal("123456789012345678.123456789123456789"),
    )
    response = client.get(
        "/api/v1/marketdata/instruments/CRYPTO:EDGEUSDT", headers=_auth(client)
    )
    assert response.status_code == 200, response.text
    body = response.json()
    # BigDecimal.stripTrailingZeros().toPlainString() over NUMERIC(36,18).
    assert body["lastPrice"] == "999999999999999999.999999999999999999"
    assert body["volume"] == "123456789012345678.123456789123456789"
    # Java divides with 38+ digits of precision and rounds HALF_UP to 4 decimals.
    assert body["changePct"] == "99999999999999999999999999999999999800"


def test_list_keeps_high_precision_price_and_volume(client: TestClient, store):
    seed_instrument(store, instrument_id="CRYPTO:BIGUSDT", symbol="BIGUSDT", name="Big")
    seed_candle(
        store,
        instrument_id="CRYPTO:BIGUSDT",
        open_time=datetime(2024, 1, 2, tzinfo=UTC),
        open=Decimal("100"),
        close=Decimal("123456789012345678.123456789123456789"),
        volume=Decimal("123456789012345678.123456789123456789"),
    )
    items = client.get(
        "/api/v1/marketdata/instruments",
        params={"assetClass": "CRYPTO"},
        headers=_auth(client),
    ).json()["items"]
    assert items[0]["lastPrice"] == "123456789012345678.123456789123456789"
    assert items[0]["volume"] == "123456789012345678.123456789123456789"


def test_change_pct_rounds_half_up_at_the_fourth_decimal(client: TestClient, store):
    seed_instrument(store, instrument_id="CRYPTO:ROUNDUSDT", symbol="ROUNDUSDT", name="Round")
    seed_candle(
        store,
        instrument_id="CRYPTO:ROUNDUSDT",
        open_time=datetime(2024, 1, 2, tzinfo=UTC),
        open=Decimal("3"),
        close=Decimal("3.00015"),
        volume=Decimal("1"),
    )
    body = client.get(
        "/api/v1/marketdata/instruments/CRYPTO:ROUNDUSDT", headers=_auth(client)
    ).json()
    assert body["changePct"] == "0.005"


def test_pagination_matches_spring_default_and_int_binding(client: TestClient, market):
    headers = _auth(client)
    url = "/api/v1/marketdata/instruments"

    empty_values = client.get(
        url, params={"assetClass": "CRYPTO", "page": "", "size": ""}, headers=headers
    )
    assert empty_values.status_code == 200
    assert empty_values.json()["page"] == 0
    assert empty_values.json()["size"] == 50

    # Values observed from the real Spring MVC 4.1 app (NumberUtils.trimAllWhitespace
    # + hex prefix + Unicode decimal digits).
    accepted = {
        "1": 1,
        " 1 ": 1,
        "1 2": 12,
        "\u0661\u0662": 12,
        "\uff11\uff12": 12,
        "0x10": 16,
        "#10": 16,
        "+1": 1,
        "-1": 0,
        "-0x10": 0,
        "010": 10,
        "08": 8,
    }
    for raw, expected in accepted.items():
        response = client.get(
            url, params={"assetClass": "CRYPTO", "page": raw, "size": 1}, headers=headers
        )
        assert response.status_code == 200, f"page={raw!r}: {response.text}"
        assert response.json()["page"] == expected, raw

    for raw in ("abc", "2147483648", "-2147483649", "1.5", "1_0", "+0x10", " "):
        response = client.get(
            url, params={"assetClass": "CRYPTO", "page": raw}, headers=headers
        )
        assert response.status_code == 400, f"page={raw!r} should fail binding"

    lowest = client.get(
        url, params={"assetClass": "CRYPTO", "page": -2147483648}, headers=headers
    )
    assert lowest.status_code == 200
    assert lowest.json()["page"] == 0

    duplicate = client.get(
        url,
        params=[("assetClass", "CRYPTO"), ("page", "1"), ("page", "2"), ("size", "1")],
        headers=headers,
    )
    assert duplicate.status_code == 200
    assert duplicate.json()["page"] == 1

def test_repeated_string_filters_are_comma_joined_like_spring(client: TestClient, store):
    headers = _auth(client)
    seed_instrument(store, instrument_id="CRYPTO:ALPHA", symbol="ALPHA", name="Alpha Beta")
    seed_category(store, category_id="catA", name="A", slug="a")
    seed_category(store, category_id="catB", name="B", slug="b")
    link_category(store, "catA", "CRYPTO:ALPHA")

    by_category = client.get(
        "/api/v1/marketdata/instruments",
        params=[("assetClass", "CRYPTO"), ("categoryId", "catA"), ("categoryId", "catB")],
        headers=headers,
    ).json()
    assert by_category["total"] == 0

    by_query = client.get(
        "/api/v1/marketdata/instruments",
        params=[("assetClass", "CRYPTO"), ("q", "Alpha"), ("q", "NoSuch")],
        headers=headers,
    ).json()
    assert by_query["total"] == 0
