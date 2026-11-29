from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from conftest import (
    add_watchlist_item,
    link_category,
    seed_candle,
    seed_category,
    seed_instrument,
    seed_watchlist_group,
)
from fastapi.testclient import TestClient

UTC = timezone.utc


def _auth(client: TestClient, email: str = "lists@tradepulse.test") -> dict[str, str]:
    tokens = client.post(
        "/api/v1/auth/register", json={"email": email, "password": "secret1"}
    ).json()
    return {"Authorization": f"Bearer {tokens['accessToken']}"}


def test_categories_include_system_and_own_user_scope_only(client: TestClient, store):
    headers = _auth(client)
    owner_id = next(iter(store.users))
    seed_category(store, category_id="sys", name="Majors", slug="majors", sort_order=2)
    seed_category(
        store,
        category_id="mine",
        name="Mine",
        slug="mine",
        scope="USER",
        sort_order=1,
        owner_user_id=owner_id,
        description="private",
    )
    seed_category(
        store,
        category_id="other",
        name="Other",
        slug="other",
        scope="USER",
        sort_order=0,
        owner_user_id=owner_id + 1,
    )
    seed_instrument(store, instrument_id="CRYPTO:BTCUSDT", symbol="BTCUSDT")
    link_category(store, "sys", "CRYPTO:BTCUSDT")

    response = client.get(
        "/api/v1/marketdata/categories",
        params={"assetClass": "CRYPTO"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [
            {
                "categoryId": "sys",
                "scope": "SYSTEM",
                "assetClass": "CRYPTO",
                "name": "Majors",
                "slug": "majors",
                "description": "",
                "sortOrder": 2,
                "instrumentCount": 1,
            },
            {
                "categoryId": "mine",
                "scope": "USER",
                "assetClass": "CRYPTO",
                "name": "Mine",
                "slug": "mine",
                "description": "private",
                "sortOrder": 1,
                "instrumentCount": 0,
            },
        ]
    }

    system_only = client.get(
        "/api/v1/marketdata/categories",
        params={"assetClass": "CRYPTO", "scope": "SYSTEM"},
        headers=headers,
    ).json()
    assert [item["categoryId"] for item in system_only["items"]] == ["sys"]


def test_category_instruments_enforce_owner_visibility_and_paging(client: TestClient, store):
    headers = _auth(client)
    owner_id = next(iter(store.users))
    seed_category(store, category_id="sys", name="Majors", slug="majors")
    seed_category(
        store,
        category_id="other",
        name="Other",
        slug="other",
        scope="USER",
        owner_user_id=owner_id + 1,
    )
    for instrument_id, symbol in (("CRYPTO:BTCUSDT", "BTCUSDT"), ("CRYPTO:ETHUSDT", "ETHUSDT")):
        seed_instrument(store, instrument_id=instrument_id, symbol=symbol)
        link_category(store, "sys", instrument_id)

    response = client.get(
        "/api/v1/marketdata/categories/sys/instruments",
        params={"page": "", "size": "1"},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["page"] == 0
    assert body["size"] == 1
    assert body["total"] == 2
    assert [item["symbol"] for item in body["items"]] == ["BTCUSDT"]

    hidden = client.get(
        "/api/v1/marketdata/categories/other/instruments", headers=headers
    )
    assert hidden.status_code == 404
    assert hidden.json() == {"code": "NOT_FOUND", "message": "Category not found"}


def test_watchlist_default_group_is_created_and_items_are_projected(client: TestClient, store):
    headers = _auth(client)
    user_id = next(iter(store.users))

    groups = client.get("/api/v1/watchlists/groups", headers=headers)
    assert groups.status_code == 200
    default_group = groups.json()["items"][0]
    assert default_group["name"] == "默认"
    assert default_group["sortOrder"] == 0

    extra = seed_watchlist_group(store, user_id=user_id, name="Zeta", sort_order=1)
    seed_instrument(store, instrument_id="CRYPTO:BTCUSDT", symbol="BTCUSDT", name="Bitcoin")
    seed_candle(
        store,
        instrument_id="CRYPTO:BTCUSDT",
        open_time=datetime(2024, 1, 2, tzinfo=UTC),
        open=Decimal("100"),
        close=Decimal("110"),
        volume=Decimal("12.50"),
        as_of=datetime(2024, 1, 2, 0, 0, 0, 123000, tzinfo=UTC),
    )
    add_watchlist_item(
        store,
        group_id=extra["id"],
        instrument_id="CRYPTO:BTCUSDT",
        added_at=datetime(2024, 1, 3, tzinfo=UTC),
    )
    add_watchlist_item(
        store,
        group_id=extra["id"],
        instrument_id="CRYPTO:MISSING",
        added_at=datetime(2024, 1, 2, tzinfo=UTC),
    )

    listed = client.get("/api/v1/watchlists/groups", headers=headers).json()
    assert [item["name"] for item in listed["items"]] == ["默认", "Zeta"]

    items = client.get(f"/api/v1/watchlists/groups/{extra['id']}/items", headers=headers)
    assert items.status_code == 200
    assert items.json() == {
        "items": [
            {
                "instrumentId": "CRYPTO:BTCUSDT",
                "symbol": "BTCUSDT",
                "name": "Bitcoin",
                "assetClass": "CRYPTO",
                "venue": "BINANCE",
                "addedAt": "2024-01-03T00:00:00Z",
                "lastPrice": "110",
                "changePct": "10",
                "volume": "12.5",
                "asOf": "2024-01-02T00:00:00.123Z",
            },
            {
                "instrumentId": "CRYPTO:MISSING",
                "symbol": None,
                "name": None,
                "assetClass": None,
                "venue": None,
                "addedAt": "2024-01-02T00:00:00Z",
                "lastPrice": None,
                "changePct": None,
                "volume": None,
                "asOf": None,
            },
        ]
    }


def test_watchlist_rejects_foreign_or_malformed_group_ids(client: TestClient, store):
    headers = _auth(client)
    user_id = next(iter(store.users))
    foreign = seed_watchlist_group(store, user_id=user_id + 1, name="Foreign")

    foreign_response = client.get(
        f"/api/v1/watchlists/groups/{foreign['id']}/items", headers=headers
    )
    assert foreign_response.status_code == 404
    assert foreign_response.json() == {
        "code": "NOT_FOUND",
        "message": "Watchlist group not found",
    }

    malformed = client.get("/api/v1/watchlists/groups/not-a-number/items", headers=headers)
    assert malformed.status_code == 404
    assert malformed.json()["message"] == "Watchlist group not found"

def test_watchlist_group_create_update_delete_and_duplicates(client: TestClient, store):
    headers = _auth(client)
    created = client.post(
        "/api/v1/watchlists/groups", json={"name": "Tech", "sortOrder": 3}, headers=headers
    )
    assert created.status_code == 201, created.text
    group = created.json()
    assert group["name"] == "Tech"
    assert group["sortOrder"] == 3

    duplicate = client.post(
        "/api/v1/watchlists/groups", json={"name": "Tech"}, headers=headers
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "CONFLICT"

    blank = client.post(
        "/api/v1/watchlists/groups", json={"name": "   "}, headers=headers
    )
    assert blank.status_code == 400
    assert blank.json()["code"] == "VALIDATION_ERROR"

    updated = client.patch(
        f"/api/v1/watchlists/groups/{group['groupId']}",
        json={"name": "Tech2", "sortOrder": 7},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Tech2"
    assert updated.json()["sortOrder"] == 7

    default = client.get("/api/v1/watchlists/groups", headers=headers).json()["items"][0]
    rename_default = client.patch(
        f"/api/v1/watchlists/groups/{default['groupId']}",
        json={"name": "Renamed"},
        headers=headers,
    )
    assert rename_default.status_code == 400
    assert rename_default.json()["code"] == "DEFAULT_GROUP_IMMUTABLE"
    delete_default = client.delete(
        f"/api/v1/watchlists/groups/{default['groupId']}", headers=headers
    )
    assert delete_default.status_code == 400
    assert delete_default.json()["code"] == "DEFAULT_GROUP_IMMUTABLE"

    deleted = client.delete(
        f"/api/v1/watchlists/groups/{group['groupId']}", headers=headers
    )
    assert deleted.status_code == 204
    remaining = client.get("/api/v1/watchlists/groups", headers=headers).json()["items"]
    assert [item["name"] for item in remaining] == ["默认"]


def test_watchlist_items_add_is_idempotent_and_remove_requires_membership(
    client: TestClient, store
):
    headers = _auth(client)
    seed_instrument(store, instrument_id="CRYPTO:BTCUSDT", symbol="BTCUSDT", name="Bitcoin")
    group = client.get("/api/v1/watchlists/groups", headers=headers).json()["items"][0]

    first = client.post(
        f"/api/v1/watchlists/groups/{group['groupId']}/items",
        json={"instrumentId": "CRYPTO:BTCUSDT"},
        headers=headers,
    )
    assert first.status_code == 201
    assert first.json()["instrumentId"] == "CRYPTO:BTCUSDT"

    again = client.post(
        f"/api/v1/watchlists/groups/{group['groupId']}/items",
        json={"instrumentId": "CRYPTO:BTCUSDT"},
        headers=headers,
    )
    assert again.status_code == 204

    missing_instrument = client.post(
        f"/api/v1/watchlists/groups/{group['groupId']}/items",
        json={"instrumentId": "CRYPTO:NOPE"},
        headers=headers,
    )
    assert missing_instrument.status_code == 404
    assert missing_instrument.json()["message"] == "Instrument not found"

    removed = client.delete(
        f"/api/v1/watchlists/groups/{group['groupId']}/items/CRYPTO:BTCUSDT",
        headers=headers,
    )
    assert removed.status_code == 204
    removed_again = client.delete(
        f"/api/v1/watchlists/groups/{group['groupId']}/items/CRYPTO:BTCUSDT",
        headers=headers,
    )
    assert removed_again.status_code == 404
    assert removed_again.json()["message"] == "Watchlist item not found"


def test_watchlist_group_ids_follow_long_parse_long(client: TestClient, store):
    headers = _auth(client)
    default_id = client.get("/api/v1/watchlists/groups", headers=headers).json()["items"][0][
        "groupId"
    ]
    for raw in (default_id, "+" + default_id, "0" + default_id):
        assert (
            client.get(f"/api/v1/watchlists/groups/{raw}/items", headers=headers).status_code
            == 200
        ), raw
    for raw in ("1_0", "%201%20"):
        response = client.get(f"/api/v1/watchlists/groups/{raw}/items", headers=headers)
        assert response.status_code == 404


def test_watchlist_items_use_one_batch_instrument_lookup(client: TestClient, store):
    headers = _auth(client)
    for index in range(3):
        instrument_id = f"CRYPTO:ITEM{index}"
        seed_instrument(store, instrument_id=instrument_id, symbol=f"ITEM{index}")
    group = client.get("/api/v1/watchlists/groups", headers=headers).json()["items"][0]
    for index in range(3):
        add_watchlist_item(
            store,
            group_id=int(group["groupId"]),
            instrument_id=f"CRYPTO:ITEM{index}",
            added_at=datetime(2024, 1, 2 + index, tzinfo=UTC),
        )

    store.query_counts.update(find_instrument=0, find_instruments=0)
    items = client.get(
        f"/api/v1/watchlists/groups/{group['groupId']}/items", headers=headers
    ).json()["items"]
    assert [item["instrumentId"] for item in items] == [
        "CRYPTO:ITEM2",
        "CRYPTO:ITEM1",
        "CRYPTO:ITEM0",
    ]
    assert store.query_counts["find_instrument"] == 0
    assert store.query_counts["find_instruments"] == 1


def test_category_visibility_for_two_users_matches_the_java_baseline(client: TestClient, store):
    headers_a = _auth(client, "alice@tradepulse.test")
    client.post(
        "/api/v1/auth/register",
        json={"email": "bob@tradepulse.test", "password": "secret1"},
    )
    alice_id = next(iter(store.users))
    bob_id = list(store.users)[1]
    seed_category(
        store,
        category_id="bob-private",
        name="Bob Private",
        slug="bob-private",
        scope="USER",
        owner_user_id=bob_id,
    )
    seed_instrument(store, instrument_id="CRYPTO:SHARED", symbol="SHARED", name="Shared")
    link_category(store, "bob-private", "CRYPTO:SHARED")

    listed = client.get(
        "/api/v1/marketdata/categories",
        params={"assetClass": "CRYPTO"},
        headers=headers_a,
    ).json()
    assert listed["items"] == []

    hidden_category = client.get(
        "/api/v1/marketdata/categories/bob-private/instruments", headers=headers_a
    )
    assert hidden_category.status_code == 404

    # Baseline parity: InstrumentService does not filter category bindings by owner.
    detail = client.get(
        "/api/v1/marketdata/instruments/CRYPTO:SHARED", headers=headers_a
    ).json()
    assert [item["categoryId"] for item in detail["categories"]] == ["bob-private"]

    filtered = client.get(
        "/api/v1/marketdata/instruments",
        params={"assetClass": "CRYPTO", "categoryId": "bob-private"},
        headers=headers_a,
    ).json()
    assert [item["instrumentId"] for item in filtered["items"]] == ["CRYPTO:SHARED"]
    assert alice_id != bob_id


def test_watchlist_write_media_type_and_scalar_coercion(client: TestClient, store):
    headers = _auth(client)
    before = client.get("/api/v1/watchlists/groups", headers=headers).json()["items"]

    unsupported = client.post(
        "/api/v1/watchlists/groups",
        content='{"name":"WrongMedia"}',
        headers={**headers, "Content-Type": "text/plain"},
    )
    assert unsupported.status_code == 415
    assert unsupported.json()["error"] == "Unsupported Media Type"
    after = client.get("/api/v1/watchlists/groups", headers=headers).json()["items"]
    assert after == before

    string_sort = client.post(
        "/api/v1/watchlists/groups",
        json={"name": "StringSort", "sortOrder": "8"},
        headers=headers,
    )
    assert string_sort.status_code == 201
    assert string_sort.json()["sortOrder"] == 8

    float_sort = client.post(
        "/api/v1/watchlists/groups",
        json={"name": "FloatSort", "sortOrder": 5.75},
        headers=headers,
    )
    assert float_sort.status_code == 201
    assert float_sort.json()["sortOrder"] == 5

    bool_name = client.post(
        "/api/v1/watchlists/groups", json={"name": True}, headers=headers
    )
    assert bool_name.status_code == 201
    assert bool_name.json()["name"] == "true"

    number_name = client.post(
        "/api/v1/watchlists/groups", json={"name": 5.75}, headers=headers
    )
    assert number_name.status_code == 201
    assert number_name.json()["name"] == "5.75"

    patch_unsupported = client.patch(
        f"/api/v1/watchlists/groups/{float_sort.json()['groupId']}",
        content='{"name":"Nope"}',
        headers={**headers, "Content-Type": "text/plain"},
    )
    assert patch_unsupported.status_code == 415
    unchanged = client.get("/api/v1/watchlists/groups", headers=headers).json()["items"]
    assert any(
        item["groupId"] == float_sort.json()["groupId"] and item["name"] == "FloatSort"
        for item in unchanged
    )

    item_unsupported = client.post(
        f"/api/v1/watchlists/groups/{float_sort.json()['groupId']}/items",
        content='{"instrumentId":"CRYPTO:BTCUSDT"}',
        headers={**headers, "Content-Type": "text/plain"},
    )
    assert item_unsupported.status_code == 415


def test_category_writes_follow_java_ids_permissions_and_membership(client: TestClient, store):
    headers = _auth(client)
    user_id = next(iter(store.users))
    seed_instrument(store, instrument_id="CRYPTO:BTCUSDT", symbol="BTCUSDT")
    seed_instrument(
        store,
        instrument_id="CN_STOCK:600000",
        asset_class="CN_STOCK",
        venue="SSE",
        symbol="600000",
        base_currency="CNY",
        quote_currency="CNY",
    )
    seed_category(
        store,
        category_id="foreign",
        name="Foreign",
        slug="foreign",
        scope="USER",
        owner_user_id=user_id + 1,
    )

    created = client.post(
        "/api/v1/marketdata/categories",
        json={
            "scope": "SYSTEM",
            "assetClass": "CRYPTO",
            "name": "Majors",
            "slug": "majors-new",
            "description": "top",
            "sortOrder": "3",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["categoryId"] == "SYS:CRYPTO:majors-new"
    assert body["sortOrder"] == 3
    assert body["instrumentCount"] == 0

    duplicate = client.post(
        "/api/v1/marketdata/categories",
        json={
            "scope": "SYSTEM",
            "assetClass": "CRYPTO",
            "name": "Other",
            "slug": "majors-new",
        },
        headers=headers,
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["message"] == "Category slug already exists"

    user_category = client.post(
        "/api/v1/marketdata/categories",
        json={"scope": "USER", "assetClass": "CRYPTO", "name": "Mine", "slug": "mine"},
        headers=headers,
    )
    assert user_category.status_code == 201
    assert user_category.json()["categoryId"] == f"USR:{user_id}:mine"

    foreign_update = client.patch(
        "/api/v1/marketdata/categories/foreign", json={"name": "Nope"}, headers=headers
    )
    assert foreign_update.status_code == 404

    updated = client.patch(
        "/api/v1/marketdata/categories/SYS:CRYPTO:majors-new",
        json={"name": "Majors 2", "description": "updated", "sortOrder": 9},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Majors 2"
    assert updated.json()["sortOrder"] == 9

    added = client.post(
        "/api/v1/marketdata/categories/SYS:CRYPTO:majors-new/instruments",
        json={"instrumentIds": ["CRYPTO:BTCUSDT"]},
        headers=headers,
    )
    assert added.status_code == 204
    again = client.post(
        "/api/v1/marketdata/categories/SYS:CRYPTO:majors-new/instruments",
        json={"instrumentIds": ["CRYPTO:BTCUSDT"]},
        headers=headers,
    )
    assert again.status_code == 204
    listed = client.get(
        "/api/v1/marketdata/categories/SYS:CRYPTO:majors-new/instruments", headers=headers
    ).json()
    assert [item["instrumentId"] for item in listed["items"]] == ["CRYPTO:BTCUSDT"]

    wrong_asset = client.post(
        "/api/v1/marketdata/categories/SYS:CRYPTO:majors-new/instruments",
        json={"instrumentIds": ["CN_STOCK:600000"]},
        headers=headers,
    )
    assert wrong_asset.status_code == 400
    missing_instrument = client.post(
        "/api/v1/marketdata/categories/SYS:CRYPTO:majors-new/instruments",
        json={"instrumentIds": ["CRYPTO:NOPE"]},
        headers=headers,
    )
    assert missing_instrument.status_code == 404

    removed = client.delete(
        "/api/v1/marketdata/categories/SYS:CRYPTO:majors-new/instruments/CRYPTO:BTCUSDT",
        headers=headers,
    )
    assert removed.status_code == 204
    removed_again = client.delete(
        "/api/v1/marketdata/categories/SYS:CRYPTO:majors-new/instruments/CRYPTO:BTCUSDT",
        headers=headers,
    )
    assert removed_again.status_code == 404

    unsupported = client.post(
        "/api/v1/marketdata/categories",
        content='{"scope":"SYSTEM"}',
        headers={**headers, "Content-Type": "text/plain"},
    )
    assert unsupported.status_code == 415

    deleted = client.delete(
        "/api/v1/marketdata/categories/SYS:CRYPTO:majors-new", headers=headers
    )
    assert deleted.status_code == 204
    remaining = client.get(
        "/api/v1/marketdata/categories", params={"assetClass": "CRYPTO"}, headers=headers
    ).json()["items"]
    assert [item["categoryId"] for item in remaining] == [f"USR:{user_id}:mine"]


def test_category_json_binding_edges(client: TestClient, store):
    headers = _auth(client)
    user_id = next(iter(store.users))
    base = {"scope": "SYSTEM", "assetClass": "CRYPTO", "name": "Edge", "slug": "edge-1"}

    empty_sort = client.post(
        "/api/v1/marketdata/categories",
        json={**base, "sortOrder": ""},
        headers=headers,
    )
    assert empty_sort.status_code == 201
    assert empty_sort.json()["sortOrder"] == 0

    padded_scope = client.post(
        "/api/v1/marketdata/categories",
        json={
            "scope": " USER ",
            "assetClass": " CRYPTO ",
            "name": "Padded",
            "slug": "padded",
        },
        headers=headers,
    )
    assert padded_scope.status_code == 201
    assert padded_scope.json()["categoryId"] == f"USR:{user_id}:padded"
    assert padded_scope.json()["scope"] == "USER"

    null_scope = client.post(
        "/api/v1/marketdata/categories",
        json={**base, "slug": "edge-null", "scope": None},
        headers=headers,
    )
    assert null_scope.status_code == 400
    assert null_scope.json() == {"code": "VALIDATION_ERROR", "message": "scope must not be null"}

    huge_number = client.post(
        "/api/v1/marketdata/categories",
        content='{"scope":"SYSTEM","assetClass":"CRYPTO","name":"Huge","slug":"huge","sortOrder":1e999}',
        headers={**headers, "Content-Type": "application/json"},
    )
    assert huge_number.status_code == 400

    vendor_json = client.post(
        "/api/v1/marketdata/categories",
        json={**base, "slug": "vendor"},
        headers={**headers, "Content-Type": "application/vnd.api+json"},
    )
    assert vendor_json.status_code == 201
    text_json = client.post(
        "/api/v1/marketdata/categories",
        json={**base, "slug": "text-json"},
        headers={**headers, "Content-Type": "text/foo+json"},
    )
    assert text_json.status_code == 415

    instrument = seed_instrument(store, instrument_id="CRYPTO:LIST", symbol="LIST")
    numeric = client.post(
        "/api/v1/marketdata/categories/SYS:CRYPTO:edge-1/instruments",
        json={"instrumentIds": [123]},
        headers=headers,
    )
    assert numeric.status_code == 404
    blank = client.post(
        "/api/v1/marketdata/categories/SYS:CRYPTO:edge-1/instruments",
        json={"instrumentIds": [""]},
        headers=headers,
    )
    assert blank.status_code == 400
    assert blank.json()["message"] == "instrumentIds[0] must not be blank"
    null_item = client.post(
        "/api/v1/marketdata/categories/SYS:CRYPTO:edge-1/instruments",
        json={"instrumentIds": [None]},
        headers=headers,
    )
    assert null_item.status_code == 400
    empty = client.post(
        "/api/v1/marketdata/categories/SYS:CRYPTO:edge-1/instruments",
        json={"instrumentIds": []},
        headers=headers,
    )
    assert empty.status_code == 400
    assert empty.json()["message"] == "instrumentIds must not be empty"
    assert instrument["instrument_id"] == "CRYPTO:LIST"


def test_watchlist_empty_sort_and_vendor_json(client: TestClient, store):
    headers = _auth(client)
    empty_sort = client.post(
        "/api/v1/watchlists/groups",
        json={"name": "Empty Sort", "sortOrder": ""},
        headers=headers,
    )
    assert empty_sort.status_code == 201
    assert empty_sort.json()["sortOrder"] == 0

    vendor = client.post(
        "/api/v1/watchlists/groups",
        json={"name": "Vendor"},
        headers={**headers, "Content-Type": "application/vnd.api+json"},
    )
    assert vendor.status_code == 201
    text_json = client.post(
        "/api/v1/watchlists/groups",
        json={"name": "TextJson"},
        headers={**headers, "Content-Type": "text/foo+json"},
    )
    assert text_json.status_code == 415
