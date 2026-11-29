"""POST /internal/v1/marketdata/crypto/checkpoints against the Java contract.

Validation order, error messages, window math and the read-only guarantee
mirror ``CryptoIngestService.checkpoints`` and ``CryptoIngestController``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from conftest import MemoryAuthStore, MemoryStoreFactory
from fastapi.testclient import TestClient

from tradepulse_runtime.marketdata_collector.signing import signed_headers
from tradepulse_runtime.public_api.config import Settings
from tradepulse_runtime.public_api.main import create_app

UTC = timezone.utc
SECRET = "ingest-secret-for-tests"
PATH = "/internal/v1/marketdata/crypto/checkpoints"
CANDLES_PATH = "/internal/v1/marketdata/crypto/candles"
CHECKPOINT_FIELDS = {
    "symbol",
    "instrumentId",
    "interval",
    "latestOpenTime",
    "missingBarsIn72h",
    "lagSeconds",
}


def _settings() -> Settings:
    return Settings(
        database_url="postgresql://test/test",
        jwt_secret="test-secret-at-least-32-chars-long!!",
        bcrypt_rounds=4,
        crypto_ingest_secret=SECRET,
    )


def _client() -> tuple[TestClient, MemoryAuthStore]:
    store = MemoryAuthStore()
    return TestClient(create_app(_settings(), MemoryStoreFactory(store))), store


def _post(client: TestClient, payload, *, path: str = PATH, nonce: str | None = None,
          secret: str = SECRET, timestamp: int | None = None, content_type: str | None = "application/json",
          raw_body: bytes | None = None):
    if raw_body is None:
        body = json.dumps(payload, separators=(",", ":")).encode()
    else:
        body = raw_body
    headers = signed_headers(
        secret,
        "POST",
        path,
        body,
        timestamp=int(time.time()) if timestamp is None else timestamp,
        nonce=nonce or uuid4().hex,
    )
    if content_type is not None:
        headers["Content-Type"] = content_type
    return client.post(path, content=body, headers=headers)


def _closed_open_time(minutes_ago: int) -> datetime:
    now = int(time.time())
    aligned = now - (now % 300) - 300 * (minutes_ago + 1)
    return datetime.fromtimestamp(aligned, tz=UTC)


def _candle(open_time: datetime, symbol: str = "BTCUSDT") -> dict:
    return {
        "symbol": symbol,
        "interval": "5m",
        "openTime": open_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "open": "100",
        "high": "115",
        "low": "95",
        "close": "110",
        "volume": "12.5",
        "transport": "REST",
    }


def test_empty_query_is_read_only_and_reports_whole_window_missing():
    client, store = _client()
    response = _post(
        client,
        {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT", "SOLUSDT"]},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert list(body.keys()) == ["items"]
    assert [item["symbol"] for item in body["items"]] == ["BTCUSDT", "SOLUSDT"]
    for item in body["items"]:
        assert set(item.keys()) == CHECKPOINT_FIELDS
        assert item["instrumentId"] == f"BINANCE:SPOT:{item['symbol']}"
        assert item["interval"] == "5m"
        assert item["latestOpenTime"] is None
        assert item["missingBarsIn72h"] == 864
        assert item["lagSeconds"] == -1
    # Read-only: unknown symbols must not create instruments, candles or events.
    assert store.instruments == []
    assert store.candles == []
    assert store.notifications == []


def test_checkpoint_after_ingest_reports_latest_missing_and_lag():
    client, store = _client()
    open_time = _closed_open_time(0)
    ingest = _post(
        client,
        {"venue": "BINANCE", "productType": "SPOT", "candles": [_candle(open_time)]},
        path=CANDLES_PATH,
    )
    assert ingest.status_code == 200, ingest.text

    response = _post(
        client, {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT"]}
    )
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["instrumentId"] == "BINANCE:SPOT:BTCUSDT"
    assert item["latestOpenTime"] == open_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert item["missingBarsIn72h"] == 863
    assert 0 <= item["lagSeconds"] <= 300 + 5
    # The query itself stayed read-only (one instrument, one candle, ingest
    # notifications only).
    assert len(store.instruments) == 1
    assert len(store.candles) == 1


def test_venue_product_identifiers_across_binance_and_okx():
    client, store = _client()
    cases = [
        ("BINANCE", "SPOT", ["BTCUSDT"], "BINANCE:SPOT:BTCUSDT"),
        ("BINANCE", "SWAP", ["BTCUSDT"], "BINANCE:SWAP:BTC-USDT"),
        ("OKX", "SPOT", ["BTC-USDT"], "OKX:SPOT:BTC-USDT"),
        ("OKX", "SWAP", ["BTC-USDT-SWAP"], "OKX:SWAP:BTC-USDT-SWAP"),
    ]
    for venue, product, symbols, instrument_id in cases:
        response = _post(client, {"venue": venue, "productType": product, "symbols": symbols})
        assert response.status_code == 200, response.text
        item = response.json()["items"][0]
        assert item["instrumentId"] == instrument_id
        assert item["latestOpenTime"] is None
        assert item["missingBarsIn72h"] == 864
        assert item["lagSeconds"] == -1
    assert store.instruments == []
    assert store.candles == []


def test_validation_order_and_messages_match_java():
    client, _ = _client()

    def message(payload):
        response = _post(client, payload)
        assert response.status_code == 400, response.text
        assert response.json()["code"] == "VALIDATION_ERROR"
        return response.json()["message"]

    # venue is checked before productType and before symbols.
    assert message({"venue": "NOPE", "productType": "NOPE", "symbols": []}) == (
        "venue must be BINANCE or OKX"
    )
    assert message({"venue": "BINANCE", "productType": "NOPE", "symbols": []}) == (
        "productType must be SPOT or SWAP"
    )
    for symbols in ([], None):
        assert message({"venue": "BINANCE", "productType": "SPOT", "symbols": symbols}) == (
            "symbols must contain between 1 and 100 items"
        )
    assert message(
        {"venue": "BINANCE", "productType": "SPOT", "symbols": [f"S{i}USDT" for i in range(101)]}
    ) == "symbols must contain between 1 and 100 items"
    # Per-symbol validation precedes the duplicate check.
    assert message({"venue": "BINANCE", "productType": "SPOT", "symbols": ["bad!"]}) == (
        "invalid BINANCE symbol: BAD!"
    )
    assert message({"venue": "BINANCE", "productType": "SPOT", "symbols": ["TPTEST"]}) == (
        "unsupported BINANCE quote currency: TPTEST"
    )
    assert message({"venue": "OKX", "productType": "SPOT", "symbols": ["BTC-USDT-SWAP"]}) == (
        "OKX symbol does not match productType: BTC-USDT-SWAP"
    )
    # Duplicates are detected on normalized symbols.
    assert message(
        {"venue": "BINANCE", "productType": "SPOT", "symbols": [" btcusdt ", "BTCUSDT"]}
    ) == "symbols contains duplicate: BTCUSDT"


def test_unreadable_and_wrongly_typed_bodies_match_java():
    client, _ = _client()

    # Java: Spring rejects a missing body before the controller (and its
    # signature verification) runs, so credentials never matter here.
    response = _post(client, None, raw_body=b"")
    assert response.status_code == 400
    body = response.json()
    assert body["status"] == 400
    assert body["error"] == "Bad Request"

    response = _post(client, None, raw_body=b"", secret="wrong-secret")
    assert response.status_code == 400
    assert response.json()["error"] == "Bad Request"

    response = _post(client, None, raw_body=b"", timestamp=int(time.time()) - 3600)
    assert response.status_code == 400
    assert response.json()["error"] == "Bad Request"

    # JSON null binds as the null request object and reaches the service.
    response = _post(client, None, raw_body=b"null")
    assert response.status_code == 400
    assert response.json() == {
        "code": "VALIDATION_ERROR",
        "message": "venue must be BINANCE or OKX",
    }

    response = _post(client, None, raw_body=b"{not json")
    assert response.status_code == 400
    assert response.json() == {
        "code": "VALIDATION_ERROR",
        "message": "Invalid crypto marketdata JSON",
    }

    # Non-object JSON bodies cannot bind to CryptoCheckpointRequest.
    response = _post(client, None, raw_body=b"[1,2]")
    assert response.status_code == 400
    assert response.json()["message"] == "Invalid crypto marketdata JSON"

    response = _post(client, None, raw_body=b'"BTCUSDT"')
    assert response.headers["content-type"].startswith("application/json")
    assert response.status_code == 400

    response = _post(client, {}, content_type="text/plain")
    assert response.status_code == 415

    response = _post(client, {}, content_type=None)
    assert response.status_code == 415


def test_symbols_of_wrong_json_shape_match_java():
    # Java probes: a string/object/number under ``symbols`` fails Jackson
    # binding and is reported as an unreadable request body, while scalar
    # elements are coerced to strings and reach the service validation.
    client, _ = _client()
    for symbols in ("BTCUSDT", {}, 42, True):
        response = _post(
            client, {"venue": "BINANCE", "productType": "SPOT", "symbols": symbols}
        )
        assert response.status_code == 400, (symbols, response.text)
        assert response.json()["code"] == "VALIDATION_ERROR"
        assert response.json()["message"] == "Invalid crypto marketdata JSON"


def test_symbol_elements_are_coerced_like_jackson():
    client, _ = _client()

    def message(symbols):
        response = _post(client, {"venue": "BINANCE", "productType": "SPOT", "symbols": symbols})
        assert response.status_code == 400, response.text
        assert response.json()["code"] == "VALIDATION_ERROR"
        return response.json()["message"]

    # Jackson coerces scalar elements to their string form; structured
    # elements fail binding.
    assert message([None]) == "invalid BINANCE symbol: "
    assert message([123]) == "unsupported BINANCE quote currency: 123"
    assert message([True]) == "unsupported BINANCE quote currency: TRUE"
    assert message([{"a": 1}]) == "Invalid crypto marketdata JSON"
    assert message([["BTCUSDT"]]) == "Invalid crypto marketdata JSON"


def _ns(*args) -> int:
    return int(datetime(*args, tzinfo=UTC).timestamp()) * 1_000_000_000


def _freeze_ingest_clock(monkeypatch, now_ns) -> None:
    import tradepulse_runtime.public_api.crypto_ingest_service as crypto_ingest

    monkeypatch.setattr(crypto_ingest, "_clock_ns", lambda: now_ns)


def _freeze_now(monkeypatch, moment: datetime) -> None:
    import tradepulse_runtime.public_api.crypto_ingest_service as crypto_ingest

    monkeypatch.setattr(crypto_ingest, "_now", lambda: moment)


def test_fixed_clock_window_bounds_are_inclusive(monkeypatch):
    client, store = _client()
    reference = datetime(2026, 11, 26, 9, 14, 55, tzinfo=UTC)
    _freeze_ingest_clock(monkeypatch, _ns(2026, 11, 26, 9, 14, 55))
    _freeze_now(monkeypatch, reference)
    # Exactly the window edges: start 2026-11-23T09:10Z, end 2026-11-26T09:05Z;
    # one symbol with one matching bar on each edge.
    edges = [datetime(2026, 11, 23, 9, 10, tzinfo=UTC), datetime(2026, 11, 26, 9, 5, tzinfo=UTC)]
    ingest = _post(
        client,
        {
            "venue": "BINANCE",
            "productType": "SPOT",
            "candles": [_candle(edge, symbol="EDGEUSDT") for edge in edges],
        },
        path=CANDLES_PATH,
    )
    assert ingest.status_code == 200, ingest.text

    response = _post(
        client,
        {
            "venue": "BINANCE",
            "productType": "SPOT",
            "symbols": ["EDGEUSDT", "EMPTYUSDT"],
        },
    )
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["symbol"] for item in items] == ["EDGEUSDT", "EMPTYUSDT"]
    edge, empty = items
    # Both edge candles count: 864 - 2 = 862 missing; the latest bar is the
    # right window edge and its lag is 295 seconds.
    assert edge["latestOpenTime"] == "2026-11-26T09:05:00Z"
    assert edge["missingBarsIn72h"] == 862
    assert edge["lagSeconds"] == 295  # 09:14:55 - (09:05 + 5m)
    assert empty["latestOpenTime"] is None
    assert empty["missingBarsIn72h"] == 864
    assert empty["lagSeconds"] == -1


def test_fixed_clock_window_excludes_one_bucket_outside(monkeypatch):
    client, store = _client()
    reference = datetime(2026, 11, 26, 9, 14, 55, tzinfo=UTC)
    _freeze_ingest_clock(monkeypatch, _ns(2026, 11, 26, 9, 14, 55))
    _freeze_now(monkeypatch, reference)
    before_start = datetime(2026, 11, 23, 9, 5, tzinfo=UTC)
    ingest = _post(
        client,
        {
            "venue": "BINANCE",
            "productType": "SPOT",
            "candles": [_candle(before_start, symbol="OLDUSDT")],
        },
        path=CANDLES_PATH,
    )
    assert ingest.status_code == 200, ingest.text

    response = _post(client, {"venue": "BINANCE", "productType": "SPOT", "symbols": ["OLDUSDT"]})
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    # History outside the window is still reported as the latest bar, but the
    # window itself stays fully missing.
    assert item["latestOpenTime"] == "2026-11-23T09:05:00Z"
    assert item["missingBarsIn72h"] == 864
    assert item["lagSeconds"] == int((reference - (before_start + timedelta(minutes=5))).total_seconds())


def test_signature_expiry_and_shared_nonce_replay():
    client, store = _client()
    payload = {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT"]}

    ok = _post(client, payload)
    assert ok.status_code == 200

    wrong = _post(client, payload, secret="wrong-secret")
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "UNAUTHORIZED"

    expired = _post(client, payload, timestamp=int(time.time()) - 3600)
    assert expired.status_code == 401

    # A nonce burned on /candles must be rejected on /checkpoints.
    candle_payload = {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [_candle(_closed_open_time(0), symbol="ETHUSDT")],
    }
    shared = uuid4().hex
    first = _post(client, candle_payload, path=CANDLES_PATH, nonce=shared)
    assert first.status_code == 200, first.text
    replay = _post(client, payload, nonce=shared)
    assert replay.status_code == 401

    # And the reverse direction: burned on /checkpoints, reused on /candles.
    shared_reverse = uuid4().hex
    first_cp = _post(client, payload, nonce=shared_reverse)
    assert first_cp.status_code == 200, first_cp.text
    replay_candles = _post(client, candle_payload, path=CANDLES_PATH, nonce=shared_reverse)
    assert replay_candles.status_code == 401


def _signed_raw_timestamp_headers(
    path: str, body: bytes, timestamp_text: str, *, nonce: str | None = None, secret: str = SECRET
) -> dict:
    """Sign like Java: the canonical string carries the raw header text."""
    nonce_value = nonce or uuid4().hex
    body_hash = hashlib.sha256(body).hexdigest()
    canonical = "\n".join((timestamp_text, nonce_value, "POST", path, body_hash))
    signature = hmac.new(secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()
    return {
        "X-TradePulse-Timestamp": timestamp_text,
        "X-TradePulse-Nonce": nonce_value,
        "X-TradePulse-Signature": signature,
        "Content-Type": "application/json",
    }


def test_timestamp_header_raw_text_is_signed_like_java():
    client, store = _client()
    payload = {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT"]}
    body = json.dumps(payload, separators=(",", ":")).encode()

    # Java signs the raw header text: leading zeros and a sign prefix parse
    # via Long.parseLong and must verify on /checkpoints.
    for text in (f"0{int(time.time())}", f"+{int(time.time())}"):
        response = client.post(
            PATH, content=body, headers=_signed_raw_timestamp_headers(PATH, body, text)
        )
        assert response.status_code == 200, (text, response.text)

    # Same raw-text acceptance on /candles; the future candle proves the
    # signature passed verification and the service ran (no write happens).
    future = {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [_candle(_closed_open_time(0) + timedelta(days=3650), symbol="FUTUSDT")],
    }
    future_body = json.dumps(future, separators=(",", ":")).encode()
    for text in (f"0{int(time.time())}", f"+{int(time.time())}"):
        response = client.post(
            CANDLES_PATH,
            content=future_body,
            headers=_signed_raw_timestamp_headers(CANDLES_PATH, future_body, text),
        )
        assert response.status_code == 400, (text, response.text)
        assert response.json()["message"] == "candles[0] is not a closed 5m candle"

    # Unparseable timestamp text is still unauthorized on both routes.
    for path, content in ((PATH, body), (CANDLES_PATH, future_body)):
        response = client.post(
            path, content=content, headers=_signed_raw_timestamp_headers(path, content, "abc")
        )
        assert response.status_code == 401, (path, response.text)
        assert response.json()["code"] == "UNAUTHORIZED"

    assert store.candles == []


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


class _NaiveMemoryStore(MemoryAuthStore):
    """Serves candle open times without tzinfo, like ``timestamp`` columns.

    The real engine compares window bounds server-side, so a naive stored
    value never explodes there; the in-memory comparison must normalize the
    same way to let the service handle naive input.
    """

    def count_candles(self, instrument_id, venue, interval, start, end):
        return sum(
            1
            for candle in self.candles
            if candle["instrument_id"] == instrument_id
            and candle["venue"] == venue
            and candle["interval"] == interval
            and _as_utc(start) <= _as_utc(candle["open_time"]) <= _as_utc(end)
        )


def _naive_client() -> tuple[TestClient, _NaiveMemoryStore]:
    store = _NaiveMemoryStore()
    return TestClient(create_app(_settings(), MemoryStoreFactory(store))), store


def _seed_btc_candle(store, open_time: datetime) -> None:
    """Insert one 5m row directly, mirroring what the database hands back."""
    store.candles.append(
        {
            "instrument_id": "BINANCE:SPOT:BTCUSDT",
            "venue": "BINANCE",
            "interval": "5m",
            "open_time": open_time,
            "open": "100",
            "high": "105",
            "low": "95",
            "close": "101",
            "volume": "12.5",
            "source": "BINANCE_SPOT_REST",
            "as_of": datetime(2026, 11, 1, 6, 20, tzinfo=UTC),
        }
    )


def _checkpoint_item(client: TestClient) -> dict:
    response = _post(
        client, {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT"]}
    )
    assert response.status_code == 200, response.text
    return response.json()["items"][0]


def test_lag_ignores_session_timezone_across_dst_fall_back(monkeypatch):
    # psycopg returns the timestamptz in the session zone; wall-clock math on
    # a fall-back fold resets `fold` and moved the lag by an hour. Java adds
    # five minutes to an Instant, so the answer must come from the UTC instant.
    client, store = _client()
    stored = datetime(2026, 11, 1, 6, 25, tzinfo=UTC).astimezone(
        ZoneInfo("America/New_York")
    )
    assert stored.fold == 1  # second pass of the repeated 01:00-01:59 hour
    assert stored.utcoffset() == timedelta(hours=-5)
    _seed_btc_candle(store, stored)
    _freeze_now(monkeypatch, datetime(2026, 11, 1, 6, 40, tzinfo=UTC))

    item = _checkpoint_item(client)
    assert item["latestOpenTime"] == "2026-11-01T06:25:00Z"
    assert item["lagSeconds"] == 600


def test_lag_uses_the_utc_instant_of_an_aware_latest_open_time(monkeypatch):
    client, store = _client()
    _seed_btc_candle(store, datetime(2026, 11, 1, 6, 25, tzinfo=UTC))
    _freeze_now(monkeypatch, datetime(2026, 11, 1, 6, 40, tzinfo=UTC))

    item = _checkpoint_item(client)
    assert item["latestOpenTime"] == "2026-11-01T06:25:00Z"
    assert item["lagSeconds"] == 600


def test_lag_treats_a_naive_latest_open_time_as_utc(monkeypatch):
    client, store = _naive_client()
    _seed_btc_candle(store, datetime(2026, 11, 1, 6, 25))
    _freeze_now(monkeypatch, datetime(2026, 11, 1, 6, 40, tzinfo=UTC))

    item = _checkpoint_item(client)
    assert item["latestOpenTime"] == "2026-11-01T06:25:00Z"
    assert item["lagSeconds"] == 600


def test_future_latest_open_time_keeps_the_zero_lag_floor(monkeypatch):
    client, store = _client()
    _seed_btc_candle(store, datetime(2026, 11, 1, 7, 30, tzinfo=UTC))
    _freeze_now(monkeypatch, datetime(2026, 11, 1, 6, 40, tzinfo=UTC))

    item = _checkpoint_item(client)
    assert item["lagSeconds"] == 0


def test_structured_venue_and_product_fail_binding_like_jackson():
    client, _ = _client()
    for field, value in (
        ("venue", {}),
        ("venue", {"a": 1}),
        ("venue", []),
        ("productType", ["SPOT"]),
        ("productType", {"x": []}),
        ("productType", []),
    ):
        payload = {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT"]}
        payload[field] = value
        response = _post(client, payload)
        assert response.status_code == 400, (field, value, response.text)
        assert response.json() == {
            "code": "VALIDATION_ERROR",
            "message": "Invalid crypto marketdata JSON",
        }


def test_binding_failures_precede_service_validation():
    # Java binds the whole DTO first: any unbindable field is rejected before
    # the service's venue/product/symbols messages can run.
    client, _ = _client()
    for raw in (
        b'{"venue":{},"productType":"NOPE","symbols":[]}',
        b'{"venue":"NOPE","productType":"SPOT","symbols":[{}]}',
        b'{"venue":"NOPE","productType":"SPOT","symbols":"BTCUSDT"}',
        b'{"venue":[],"productType":"SPOT","symbols":["BTCUSDT"]}',
        b'{"venue":"BINANCE","productType":[],"symbols":["BTCUSDT"]}',
        b'{"venue":"BINANCE","productType":"SPOT","symbols":[[]]}',
        b'{"venue":"BINANCE","productType":"SPOT","symbols":[{}]}',
    ):
        response = _post(client, None, raw_body=raw)
        assert response.status_code == 400, (raw, response.text)
        assert response.json()["message"] == "Invalid crypto marketdata JSON"


def test_scalar_venue_and_product_coerce_like_jackson():
    client, _ = _client()

    def message(raw: bytes) -> str:
        response = _post(client, None, raw_body=raw)
        assert response.status_code == 400, response.text
        assert response.json()["code"] == "VALIDATION_ERROR"
        return response.json()["message"]

    assert message(b'{"venue":1,"productType":"SPOT","symbols":["BTCUSDT"]}') == (
        "venue must be BINANCE or OKX"
    )
    assert message(b'{"venue":true,"productType":"SPOT","symbols":["BTCUSDT"]}') == (
        "venue must be BINANCE or OKX"
    )
    assert message(b'{"venue":null,"productType":"SPOT","symbols":["BTCUSDT"]}') == (
        "venue must be BINANCE or OKX"
    )
    assert message(b'{"venue":1e2,"productType":"SPOT","symbols":["BTCUSDT"]}') == (
        "venue must be BINANCE or OKX"
    )
    assert message(b'{"venue":"BINANCE","productType":5,"symbols":["BTCUSDT"]}') == (
        "productType must be SPOT or SWAP"
    )


def test_number_tokens_reach_the_service_with_java_lexical_form():
    # Jackson coerces numbers from the original token text, so 1e2 stays
    # "1e2" (-> "1E2") and -0 stays "-0"; Decimal re-rendering said "1E+2".
    client, _ = _client()

    def message(raw: bytes) -> str:
        response = _post(client, None, raw_body=raw)
        assert response.status_code == 400, response.text
        return response.json()["message"]

    head = b'{"venue":"BINANCE","productType":"SPOT","symbols":'
    assert message(head + b"[1e2]}") == "unsupported BINANCE quote currency: 1E2"
    assert message(head + b"[1E2]}") == "unsupported BINANCE quote currency: 1E2"
    assert message(head + b"[1.50]}") == "invalid BINANCE symbol: 1.50"
    assert message(head + b"[-0]}") == "invalid BINANCE symbol: -0"
    assert message(head + b"[0]}") == "invalid BINANCE symbol: 0"
    assert message(head + b"[1e400]}") == "unsupported BINANCE quote currency: 1E400"
    assert message(head + b"[1234567890123456789012345]}") == (
        "unsupported BINANCE quote currency: 1234567890123456789012345"
    )


def test_non_standard_numeric_tokens_are_unreadable_like_jackson():
    client, _ = _client()
    head = b'{"venue":"BINANCE","productType":"SPOT","symbols":'
    for raw in (head + b"[NaN]}", head + b"[Infinity]}", head + b"[-Infinity]}"):
        response = _post(client, None, raw_body=raw)
        assert response.status_code == 400, (raw, response.text)
        assert response.json()["message"] == "Invalid crypto marketdata JSON"


def test_trim_matches_java_string_trim():
    # String.trim strips code points <= U+0020 only: Unicode whitespace above
    # that survives and the symbol pattern rejects it, while control
    # characters around the symbol are stripped like Java.
    client, _ = _client()

    def outcome(symbols):
        response = _post(
            client, {"venue": "BINANCE", "productType": "SPOT", "symbols": symbols}
        )
        if response.status_code == 200:
            return response.status_code, response.json()["items"][0]["symbol"]
        return response.status_code, response.json()["message"]

    assert outcome(["\u00a0BTCUSDT\u00a0"]) == (
        400,
        "invalid BINANCE symbol: \u00a0BTCUSDT\u00a0",
    )
    assert outcome(["BTC\u00a0USDT"]) == (400, "invalid BINANCE symbol: BTC\u00a0USDT")
    assert outcome(["\u0085BTCUSDT\u0085"]) == (
        400,
        "invalid BINANCE symbol: \u0085BTCUSDT\u0085",
    )
    assert outcome(["\u3000BTCUSDT\u3000"]) == (
        400,
        "invalid BINANCE symbol: \u3000BTCUSDT\u3000",
    )
    assert outcome(["\t\n\u0000BTCUSDT\r\u000b\f"]) == (200, "BTCUSDT")
    assert outcome(["\u001fBTCUSDT\u001c"]) == (200, "BTCUSDT")
    assert outcome(["BTCUSDT\u00a0", "BTCUSDT"]) == (
        400,
        "invalid BINANCE symbol: BTCUSDT\u00a0",
    )


def _duplicate_outcome(client: TestClient, raw: bytes):
    response = _post(client, None, raw_body=raw)
    if response.status_code == 200:
        return response.status_code, response.json()["items"][0]["symbol"]
    return response.status_code, response.json()["message"]


def test_reviewer_duplicate_field_inputs_match_java():
    # Round 16 review raw bodies: an early unbindable value must not be
    # masked by a later legal one, while legal repeats take the final value.
    client, _ = _client()
    assert _duplicate_outcome(
        client, b'{"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'
    ) == (200, "BTCUSDT")
    assert _duplicate_outcome(
        client,
        b'{"venue":"OKX","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (200, "BTCUSDT")
    assert _duplicate_outcome(
        client,
        b'{"venue":{},"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (400, "Invalid crypto marketdata JSON")
    assert _duplicate_outcome(
        client,
        b'{"symbols":"BTCUSDT","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (400, "Invalid crypto marketdata JSON")
    assert _duplicate_outcome(
        client,
        b'{"venue":"BINANCE","venue":{},"productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (400, "Invalid crypto marketdata JSON")
    assert _duplicate_outcome(
        client,
        b'{"venue":"OKX","productType":"SPOT","symbols":["BTCUSDT"],"venue":"BINANCE"}',
    ) == (200, "BTCUSDT")


def test_every_duplicate_occurrence_binds_before_the_service_runs():
    # Java binds each occurrence of venue/productType/symbols as it streams:
    # any single unbindable occurrence makes the body unreadable even when a
    # later value would pass, and the binding failure also precedes the
    # service's venue/product/symbols messages (no "venue must be ..." text).
    client, _ = _client()
    for raw in (
        b'{"productType":["SPOT"],"productType":"SPOT","venue":"BINANCE","symbols":["BTCUSDT"]}',
        b'{"productType":"SPOT","productType":{},"venue":"BINANCE","symbols":["BTCUSDT"]}',
        b'{"symbols":[{}],"symbols":["BTCUSDT"],"venue":"BINANCE","productType":"SPOT"}',
        b'{"symbols":["BTCUSDT"],"symbols":[["BTCUSDT"]],"venue":"BINANCE","productType":"SPOT"}',
        b'{"symbols":["BTCUSDT",{}],"symbols":["BTCUSDT"],"venue":"BINANCE","productType":"SPOT"}',
        b'{"venue":{},"venue":"NOPE","productType":"SPOT","symbols":["BTCUSDT"]}',
        b'{"venue":"NOPE","venue":{},"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
        b'{"venue":{},"venue":"OKX","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
        b'{"venue":[],"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
        b'{"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"],"productType":[]}',
        b'{"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"],"symbols":{}}',
    ):
        assert _duplicate_outcome(client, raw) == (
            400,
            "Invalid crypto marketdata JSON",
        ), raw


def test_duplicate_scalars_take_the_final_value_like_jackson():
    # With every occurrence bindable the service validates only the final
    # values, keeping the measured number lexicals and business messages.
    client, _ = _client()
    assert _duplicate_outcome(
        client,
        b'{"venue":"BINANCE","venue":"OKX","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (200, "BTCUSDT")
    assert _duplicate_outcome(
        client,
        b'{"symbols":["bad!"],"symbols":["BTCUSDT"],"venue":"BINANCE","productType":"SPOT"}',
    ) == (200, "BTCUSDT")
    assert _duplicate_outcome(
        client,
        b'{"symbols":["BTCUSDT"],"symbols":["bad!"],"venue":"BINANCE","productType":"SPOT"}',
    ) == (400, "invalid BINANCE symbol: BAD!")
    assert _duplicate_outcome(
        client,
        b'{"venue":"NOPE","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT","BTCUSDT"]}',
    ) == (400, "symbols contains duplicate: BTCUSDT")
    assert _duplicate_outcome(
        client,
        b'{"venue":null,"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (200, "BTCUSDT")
    assert _duplicate_outcome(
        client,
        b'{"symbols":null,"symbols":["BTCUSDT"],"venue":"BINANCE","productType":"SPOT"}',
    ) == (200, "BTCUSDT")
    assert _duplicate_outcome(
        client,
        b'{"venue":"BINANCE","venue":null,"productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (400, "venue must be BINANCE or OKX")
    # The final occurrence keeps its own lexical form (1e2 first, 1E2 last).
    assert _duplicate_outcome(
        client,
        b'{"symbols":[1e2],"venue":"BINANCE","productType":"SPOT","symbols":[1E2]}',
    ) == (400, "unsupported BINANCE quote currency: 1E2")
    assert _duplicate_outcome(
        client,
        b'{"venue":" binance\\t","venue":"BINANCE ","productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (200, "BTCUSDT")


def test_unknown_members_and_key_case_variants_stay_ignored_like_jackson():
    # Unknown keys are skipped whatever their value, and key case variants
    # are NOT the known fields (measured Jackson 3 binding is case-sensitive:
    # Venue/VENUE stay unknown and bind nothing), so the \u0075-escaped key
    # decodes to "venue" while the variants fall through as nulls to the
    # service validation.
    client, _ = _client()
    assert _duplicate_outcome(
        client,
        b'{"extra":{"venue":{}},"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (200, "BTCUSDT")
    assert _duplicate_outcome(
        client,
        b'{"x":1,"x":2,"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (200, "BTCUSDT")
    assert _duplicate_outcome(
        client,
        b'{"Venue":"BINANCE","ProductType":"SPOT","Symbols":["BTCUSDT"]}',
    ) == (400, "venue must be BINANCE or OKX")
    assert _duplicate_outcome(
        client,
        b'{"VENUE":"BINANCE","PRODUCTTYPE":"SPOT","SYMBOLS":["BTCUSDT"]}',
    ) == (400, "venue must be BINANCE or OKX")
    assert _duplicate_outcome(
        client,
        b'{"venue":"NOPE","Venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (400, "venue must be BINANCE or OKX")
    assert _duplicate_outcome(
        client,
        b'{"venue":{},"Venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (400, "Invalid crypto marketdata JSON")
    assert _duplicate_outcome(
        client,
        b'{"venue":"BINANCE","venue":{},"Venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (400, "Invalid crypto marketdata JSON")
    assert _duplicate_outcome(
        client,
        b'{"ven\\u0075e":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ) == (200, "BTCUSDT")
