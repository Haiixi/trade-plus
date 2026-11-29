from __future__ import annotations

import json
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from conftest import MemoryAuthStore, MemoryStoreFactory
from fastapi.testclient import TestClient

from tradepulse_runtime.marketdata_collector.signing import signed_headers
from tradepulse_runtime.public_api.config import Settings
from tradepulse_runtime.public_api.main import create_app

UTC = timezone.utc
SECRET = "ingest-secret-for-tests"
PATH = "/internal/v1/marketdata/crypto/candles"


def _settings() -> Settings:
    return Settings(
        database_url="postgresql://test/test",
        jwt_secret="test-secret-at-least-32-chars-long!!",
        bcrypt_rounds=4,
        crypto_ingest_secret=SECRET,
    )


def _closed_open_time(minutes_ago: int) -> datetime:
    now = int(time.time())
    aligned = now - (now % 300) - 300 * (minutes_ago + 1)
    return datetime.fromtimestamp(aligned, tz=UTC)


def _candle(
    open_time: datetime, open_: str = "100", close: str = "110", symbol: str = "BTCUSDT"
) -> dict:
    return {
        "symbol": symbol,
        "interval": "5m",
        "openTime": open_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "open": open_,
        "high": "115",
        "low": "95",
        "close": close,
        "volume": "12.5",
        "transport": "REST",
    }


def _post(client: TestClient, payload: dict, *, nonce: str | None = None, secret: str = SECRET):
    body = json.dumps(payload, separators=(",", ":")).encode()
    headers = signed_headers(
        secret,
        "POST",
        PATH,
        body,
        timestamp=int(time.time()),
        nonce=nonce or uuid4().hex,
    )
    headers["Content-Type"] = "application/json"
    return client.post(PATH, content=body, headers=headers)


def test_signed_ingest_persists_candle_checkpoint_and_notification():
    store = MemoryAuthStore()
    client = TestClient(create_app(_settings(), MemoryStoreFactory(store)))
    open_time = _closed_open_time(0)
    payload = {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [_candle(open_time)],
    }

    response = _post(client, payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["received"] == 1
    assert body["changed"] == 1
    assert body["unchanged"] == 0
    assert body["checkpoints"][0]["instrumentId"] == "BINANCE:SPOT:BTCUSDT"
    assert body["checkpoints"][0]["latestOpenTime"] == open_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert store.candles[0]["close"] == 110
    assert store.notifications == [
        (
            "candle_updated",
            json.dumps(
                {
                    "instrumentId": "BINANCE:SPOT:BTCUSDT",
                    "interval": "5m",
                    "openTime": open_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
                separators=(",", ":"),
            ),
        )
    ]

    again = _post(client, payload)
    assert again.status_code == 200
    assert again.json()["changed"] == 0
    assert again.json()["unchanged"] == 1
    assert len(store.notifications) == 1


def test_ingest_rejects_bad_credentials_replay_and_invalid_bodies():
    store = MemoryAuthStore()
    client = TestClient(create_app(_settings(), MemoryStoreFactory(store)))
    open_time = _closed_open_time(1)
    payload = {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [_candle(open_time)],
    }

    bad = _post(client, payload, secret="wrong-secret")
    assert bad.status_code == 401
    assert bad.json()["code"] == "UNAUTHORIZED"

    nonce = uuid4().hex
    first = _post(client, payload, nonce=nonce)
    assert first.status_code == 200
    replay = _post(client, payload, nonce=nonce)
    assert replay.status_code == 401

    unaligned = {
        **payload,
        "candles": [_candle(open_time + timedelta(seconds=1))],
    }
    assert _post(client, unaligned).status_code == 400

    body = b"{not json"
    headers = signed_headers(SECRET, "POST", PATH, body, timestamp=int(time.time()))
    headers["Content-Type"] = "application/json"
    invalid = client.post(PATH, content=body, headers=headers)
    assert invalid.status_code == 400
    assert invalid.json()["code"] == "VALIDATION_ERROR"

    text = client.post(PATH, content=b"{}", headers={**headers, "Content-Type": "text/plain"})
    assert text.status_code == 415


def test_three_consecutive_bars_roll_up_to_one_15m_bar():
    store = MemoryAuthStore()
    client = TestClient(create_app(_settings(), MemoryStoreFactory(store)))
    now = int(time.time())
    base = datetime.fromtimestamp((now // 900) * 900 - 900, tz=UTC)
    candles = [
        _candle(base, "100", "101"),
        _candle(base + timedelta(minutes=5), "101", "102"),
        _candle(base + timedelta(minutes=10), "102", "103"),
    ]
    response = _post(
        client,
        {"venue": "BINANCE", "productType": "SPOT", "candles": candles},
    )
    assert response.status_code == 200, response.text
    assert response.json()["changed"] == 3

    aggregated = [
        candle for candle in store.candles if candle["interval"] == "15m"
    ]
    assert len(aggregated) == 1
    assert aggregated[0]["source"] == "AGGREGATED_5M"
    assert aggregated[0]["open"] == 100
    assert aggregated[0]["close"] == 103
    assert aggregated[0]["volume"] == 37.5
    assert any(
        json.loads(payload)["interval"] == "15m"
        for channel, payload in store.notifications
        if channel == "candle_updated"
    )



def test_time_binding_matches_jackson_instant_and_postgres_precision():
    from tradepulse_runtime.public_api.crypto_ingest_service import _parse_instant

    integer = _parse_instant(1704067200)
    assert integer is not None
    assert integer.text == "2024-01-01T00:00:00Z"
    assert integer.storage.isoformat() == "2024-01-01T00:00:00+00:00"

    assert _parse_instant("2024-01-01T00:00:00") is None
    nanos = _parse_instant("2024-01-01T00:00:00.123456789Z")
    assert nanos is not None
    assert nanos.text == "2024-01-01T00:00:00.123456789Z"
    assert nanos.storage.microsecond == 123457

    carry = _parse_instant("2024-01-01T00:00:00.999999900Z")
    assert carry is not None
    assert carry.text == "2024-01-01T00:00:00.999999900Z"
    assert carry.storage.isoformat() == "2024-01-01T00:00:01+00:00"
    before = _parse_instant("2024-01-01T00:09:59.999999900Z")
    assert before is not None
    assert before.epoch_second % 300 != 0


def test_rollup_corrects_stale_source_and_notifies_once():
    store = MemoryAuthStore()
    client = TestClient(create_app(_settings(), MemoryStoreFactory(store)))
    now = int(time.time())
    base = datetime.fromtimestamp((now // 900) * 900 - 900, tz=UTC)
    from conftest import seed_candle

    seed_candle(
        store,
        instrument_id="BINANCE:SPOT:BTCUSDT",
        open_time=base,
        open=100,
        close=103,
        volume="37.5",
        high=104,
        low=99,
        interval="15m",
        venue="BINANCE",
        source="LEGACY",
    )
    payload = {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [
            _candle(base, "100", "101"),
            _candle(base + timedelta(minutes=5), "101", "102"),
            _candle(base + timedelta(minutes=10), "102", "103"),
        ],
    }
    response = _post(client, payload)
    assert response.status_code == 200, response.text
    stale = next(candle for candle in store.candles if candle["interval"] == "15m")
    assert stale["source"] == "AGGREGATED_5M"
    assert any(
        json.loads(payload_text)["interval"] == "15m"
        for channel, payload_text in store.notifications
        if channel == "candle_updated"
    )
    repeat = _post(client, payload)
    assert repeat.json()["changed"] == 0


def test_integer_and_nanosecond_open_times_bind_like_java():
    store = MemoryAuthStore()
    client = TestClient(create_app(_settings(), MemoryStoreFactory(store)))
    integer = int(datetime(2025, 6, 4, tzinfo=UTC).timestamp())
    response = _post(
        client,
        {
            "venue": "BINANCE",
            "productType": "SPOT",
            "candles": [{**_candle(_closed_open_time(0)), "openTime": integer}],
        },
    )
    assert response.status_code == 200
    nanos = _post(
        client,
        {
            "venue": "BINANCE",
            "productType": "SPOT",
            "candles": [
                {**_candle(_closed_open_time(0)), "openTime": "2025-06-04T00:10:00.123456789Z"}
            ],
        },
    )
    assert nanos.status_code == 200
    candle = next(item for item in store.candles if item["open_time"].minute == 10)
    assert candle["open_time"].microsecond == 123457


def test_service_failure_maps_to_java_validation_body(monkeypatch):
    store = MemoryAuthStore()
    client = TestClient(create_app(_settings(), MemoryStoreFactory(store)))

    def boom(*args, **kwargs):
        raise RuntimeError("forced constraint")

    monkeypatch.setattr(store, "upsert_candle", boom)
    response = _post(
        client,
        {
            "venue": "BINANCE",
            "productType": "SPOT",
            "candles": [_candle(_closed_open_time(0))],
        },
    )
    assert response.status_code == 400
    assert response.json() == {
        "code": "VALIDATION_ERROR",
        "message": "Invalid crypto marketdata JSON",
    }


def _ns(*args) -> int:
    return int(datetime(*args, tzinfo=UTC).timestamp()) * 1_000_000_000


def _freeze_clock(monkeypatch, now_ns) -> list[int]:
    """Freeze the ingest reference clock; a list repeats its last value."""
    import tradepulse_runtime.public_api.crypto_ingest_service as crypto_ingest

    sequence = now_ns if isinstance(now_ns, list) else [now_ns]
    reads: list[int] = []

    def fake_clock_ns() -> int:
        value = sequence[min(len(reads), len(sequence) - 1)]
        reads.append(value)
        return value

    monkeypatch.setattr(crypto_ingest, "_clock_ns", fake_clock_ns)
    return reads


def _ingest_payload(open_time, symbol: str = "BTCUSDT") -> dict:
    return {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [_candle(open_time, symbol=symbol)],
    }


def test_frozen_clock_rejects_bucket_before_close_plus_grace(monkeypatch):
    store = MemoryAuthStore()
    client = TestClient(create_app(_settings(), MemoryStoreFactory(store)))
    reads = _freeze_clock(monkeypatch, _ns(2025, 6, 4, 0, 10, 1))

    response = _post(client, _ingest_payload(datetime(2025, 6, 4, 0, 10, tzinfo=UTC)))

    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert "not a closed 5m candle" in response.json()["message"]
    assert "checkpoints" not in response.json()
    assert store.candles == []
    assert store.notifications == []
    assert len(reads) == 1


def test_frozen_clock_boundary_accepts_and_one_nanosecond_over_rejects(monkeypatch):
    store = MemoryAuthStore()
    client = TestClient(create_app(_settings(), MemoryStoreFactory(store)))
    reads = _freeze_clock(monkeypatch, _ns(2025, 6, 4, 0, 14, 55))

    accepted = _post(client, _ingest_payload(datetime(2025, 6, 4, 0, 10, tzinfo=UTC)))
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["changed"] == 1
    assert accepted.json()["checkpoints"][0]["latestOpenTime"] == "2025-06-04T00:10:00Z"

    rejected = _post(
        client,
        {
            "venue": "BINANCE",
            "productType": "SPOT",
            "candles": [
                {
                    **_candle(datetime(2025, 6, 4, 0, 10, tzinfo=UTC), symbol="ETHUSDT"),
                    "openTime": "2025-06-04T00:10:00.000000001Z",
                }
            ],
        },
    )
    assert rejected.status_code == 400
    assert rejected.json()["code"] == "VALIDATION_ERROR"

    assert len(reads) == 2
    assert len(store.notifications) == 1
    assert [candle["instrument_id"] for candle in store.candles] == ["BINANCE:SPOT:BTCUSDT"]


def test_mixed_batch_validates_against_single_reference_moment(monkeypatch):
    store = MemoryAuthStore()
    client = TestClient(create_app(_settings(), MemoryStoreFactory(store)))
    # A second, five-minutes-later clock read would accept the unclosed candle;
    # the batch must be judged against one reference moment instead.
    reads = _freeze_clock(
        monkeypatch,
        [_ns(2025, 6, 4, 0, 14, 56), _ns(2025, 6, 4, 0, 19, 56)],
    )
    candles = [
        _candle(datetime(2025, 6, 4, 0, 10, tzinfo=UTC)),
        _candle(datetime(2025, 6, 4, 0, 15, tzinfo=UTC), symbol="ETHUSDT"),
    ]

    response = _post(
        client, {"venue": "BINANCE", "productType": "SPOT", "candles": candles}
    )

    assert response.status_code == 400
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert "checkpoints" not in response.json()
    assert store.candles == []
    assert store.notifications == []
    assert len(reads) == 1


def _frozen_ingest_as_of(monkeypatch, now_ns):
    """Signed POST of a legal closed 5m candle under a frozen clock."""
    store = MemoryAuthStore()
    client = TestClient(create_app(_settings(), MemoryStoreFactory(store)))
    reads = _freeze_clock(monkeypatch, now_ns)
    response = _post(client, _ingest_payload(datetime(2025, 6, 4, 0, 10, tzinfo=UTC)))
    return response, store, reads


def test_as_of_rounds_half_up_to_storage_microseconds(monkeypatch):
    # now = 2025-06-04T00:14:55.123456789Z: the DB-boundary as_of must bind as
    # .123457, matching the Java pgJDBC 42.7.11 Timestamp binding (round-11
    # reference values and the suite's real storage rows).
    response, store, reads = _frozen_ingest_as_of(
        monkeypatch, _ns(2025, 6, 4, 0, 14, 55) + 123_456_789
    )

    assert response.status_code == 200, response.text
    assert store.candles[0]["as_of"] == datetime(
        2025, 6, 4, 0, 14, 55, 123457, tzinfo=UTC
    )
    assert len(reads) == 1  # one ingest, one clock read


def test_as_of_carries_into_next_second_at_rounding_boundary(monkeypatch):
    # now = 2025-06-04T00:14:55.999999900Z: the DB-boundary as_of must carry
    # into 00:14:56 exactly like the Java binding, while the closed-candle
    # decision still used the raw nanosecond instant.
    response, store, reads = _frozen_ingest_as_of(
        monkeypatch, _ns(2025, 6, 4, 0, 14, 55) + 999_999_900
    )

    assert response.status_code == 200, response.text
    assert store.candles[0]["as_of"] == datetime(2025, 6, 4, 0, 14, 56, tzinfo=UTC)
    assert store.candles[0]["as_of"].microsecond == 0
    assert len(reads) == 1
    # The notification keeps the original openTime text untouched.
    assert json.loads(store.notifications[0][1])["openTime"] == "2025-06-04T00:10:00Z"
