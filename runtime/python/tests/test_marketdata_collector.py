from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from pathlib import Path

import httpx
import pytest

from tradepulse_runtime.marketdata_collector.clients import (
    BinanceFuturesRestClient,
    OkxRestClient,
    TradePulseIngestClient,
)
from tradepulse_runtime.marketdata_collector.collector import CryptoMarketdataCollector
from tradepulse_runtime.marketdata_collector.config import CollectorConfig
from tradepulse_runtime.marketdata_collector.health import CollectorHealth, check_health
from tradepulse_runtime.marketdata_collector.models import Candle
from tradepulse_runtime.marketdata_collector.outbox import CandleOutbox
from tradepulse_runtime.marketdata_collector.signing import signed_headers


def candle(open_time_ms: int = 1_754_352_000_000, transport: str = "REST") -> Candle:
    if transport == "REST":
        return Candle.from_rest_row(
            "BTCUSDT",
            "5m",
            [open_time_ms, "114000", "115000", "113000", "114500", "123.45", open_time_ms + 299_999],
        )
    return Candle.from_ws_kline(
        {
            "s": "BTCUSDT",
            "i": "5m",
            "t": open_time_ms,
            "o": "114000",
            "h": "115000",
            "l": "113000",
            "c": "114500",
            "v": "123.45",
            "x": True,
        }
    )


def test_signed_headers_match_server_canonical_format():
    body = b'{"candles":[]}'
    headers = signed_headers(
        "shared-secret",
        "POST",
        "/internal/v1/marketdata/crypto/candles",
        body,
        timestamp=1_754_713_600,
        nonce="fixed-nonce",
    )
    canonical = "\n".join(
        (
            "1754713600",
            "fixed-nonce",
            "POST",
            "/internal/v1/marketdata/crypto/candles",
            hashlib.sha256(body).hexdigest(),
        )
    )
    expected = hmac.new(b"shared-secret", canonical.encode(), hashlib.sha256).hexdigest()

    assert headers["X-TradePulse-Signature"] == expected


def test_candle_parses_closed_kline_and_rejects_open_kline():
    parsed = candle(1_754_352_000_000, "WS")

    assert parsed.symbol == "BTCUSDT"
    assert parsed.open_time == "2025-08-05T00:00:00Z"
    assert parsed.transport == "WS"

    with pytest.raises(ValueError, match="not closed"):
        Candle.from_ws_kline(
            {
                "s": "BTCUSDT",
                "i": "5m",
                "t": 1_754_352_000_000,
                "o": "1",
                "h": "1",
                "l": "1",
                "c": "1",
                "v": "1",
                "x": False,
            }
        )

    with pytest.raises(ValueError, match="only accepts 5m"):
        Candle.from_rest_row(
            "BTCUSDT",
            "1h",
            [1_754_352_000_000, "1", "1", "1", "1", "1", 1_754_355_599_999],
        )


def test_outbox_is_idempotent_and_retains_failed_items(tmp_path: Path):
    outbox = CandleOutbox(tmp_path / "outbox.sqlite3")
    first = candle()
    updated = Candle(**{**first.__dict__, "transport": "WS"})

    outbox.enqueue_many([first])
    outbox.enqueue_many([updated])
    pending = outbox.pending()

    assert outbox.latest_pending_open_times() == {
        "BTCUSDT": datetime(2025, 8, 5, tzinfo=timezone.utc)
    }

    assert len(pending) == 1
    assert pending[0].payload["transport"] == "WS"

    outbox.fail(
        [pending[0].key],
        "temporary failure",
        retry_after_seconds=0,
        permanent=False,
    )
    assert outbox.counts() == (1, 0)
    pending = outbox.pending()
    outbox.acknowledge([pending[0].key])
    assert outbox.counts() == (0, 0)
    outbox.close()


def test_outbox_flushes_latest_candles_first(tmp_path: Path):
    outbox = CandleOutbox(tmp_path / "outbox.sqlite3")
    older = candle(1_754_352_000_000)
    newer = candle(1_754_352_300_000)

    outbox.enqueue_many([older, newer])

    assert outbox.pending(limit=1)[0].key == newer.key
    outbox.close()


def test_outbox_reports_oldest_pending_candle(tmp_path: Path):
    outbox = CandleOutbox(tmp_path / "outbox.sqlite3")
    older = candle(1_754_352_000_000)
    newer = candle(1_754_352_300_000)
    outbox.enqueue_many([newer, older])

    assert outbox.oldest_pending_open_times()["BTCUSDT"] == datetime(
        2025, 8, 5, tzinfo=timezone.utc
    )
    outbox.close()


def test_outbox_escalates_to_dead_after_max_attempts(tmp_path: Path):
    outbox = CandleOutbox(tmp_path / "outbox.sqlite3", max_attempts=3)
    outbox.enqueue_many([candle()])
    key = outbox.pending()[0].key

    outbox.fail([key], "flaky 5xx", retry_after_seconds=0, permanent=False)
    outbox.fail([key], "flaky 5xx", retry_after_seconds=0, permanent=False)
    assert outbox.counts() == (1, 0)

    outbox.fail([key], "flaky 5xx", retry_after_seconds=0, permanent=False)
    assert outbox.counts() == (0, 1)
    assert outbox.pending() == []
    outbox.close()


def test_healthcheck_rejects_detected_marketdata_gap(tmp_path: Path):
    path = tmp_path / "health.json"
    health = CollectorHealth(path, "BINANCE", "SPOT")
    health.reconcile_succeeded()
    health.data_quality({"BTCUSDT": {"missingBarsIn72h": 2, "lagSeconds": 60}})

    healthy, message = check_health(path, 900)

    assert not healthy
    assert message == "missing bars in 72h=2"


def test_rest_client_requests_only_the_latest_closed_five_minute_bar():
    now = datetime.now(timezone.utc)
    boundary = now.replace(minute=now.minute - now.minute % 5, second=0, microsecond=0)
    open_time = boundary - timedelta(minutes=5)
    open_time_ms = int(open_time.timestamp() * 1000)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["interval"] == "5m"
        assert request.url.params["limit"] == "499"
        assert request.url.params["endTime"] == str(open_time_ms + 299_999)
        return httpx.Response(
            200,
            json=[
                [
                    open_time_ms,
                    "114000",
                    "115000",
                    "113000",
                    "114500",
                    "123.45",
                    open_time_ms + 299_999,
                ]
            ],
        )

    async def run() -> list[Candle]:
        client = BinanceFuturesRestClient(
            "https://fapi.binance.com",
            1,
            transport=httpx.MockTransport(handler),
        )
        try:
            return await client.closed_candles("BTCUSDT", "5m", open_time)
        finally:
            await client.close()

    candles = asyncio.run(run())
    assert len(candles) == 1
    assert candles[0].open_time_ms == open_time_ms


def test_okx_rest_client_drops_unconfirmed_and_paginates_backwards():
    start = datetime(2025, 8, 5, tzinfo=timezone.utc)
    start_ms = int(start.timestamp() * 1000)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v5/market/history-candles"
        return httpx.Response(
            200,
            json={
                "code": "0",
                "data": [
                    [str(start_ms + 300_000), "1", "2", "0.5", "1.5", "10", "0", "0", "0"],
                    [str(start_ms), "1", "2", "0.5", "1.5", "10", "0", "0", "1"],
                ],
            },
        )

    async def run() -> list[Candle]:
        client = OkxRestClient(
            "https://www.okx.com",
            1,
            transport=httpx.MockTransport(handler),
        )
        try:
            return await client.closed_candles("BTC-USDT", "5m", start)
        finally:
            await client.close()

    candles = asyncio.run(run())
    assert [item.open_time_ms for item in candles] == [start_ms]


def test_okx_rest_client_retries_rate_limit_response():
    start = datetime(2025, 8, 5, tzinfo=timezone.utc)
    start_ms = int(start.timestamp() * 1000)
    requests = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        if requests == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(
            200,
            json={
                "code": "0",
                "data": [
                    [str(start_ms), "1", "2", "0.5", "1.5", "10", "0", "0", "1"]
                ],
            },
        )

    async def run() -> list[Candle]:
        client = OkxRestClient(
            "https://www.okx.com",
            1,
            transport=httpx.MockTransport(handler),
        )
        try:
            return await client.closed_candles("BTC-USDT", "5m", start)
        finally:
            await client.close()

    candles = asyncio.run(run())

    assert requests == 2
    assert [item.open_time_ms for item in candles] == [start_ms]


def test_ingest_client_uses_generic_feed_contract():
    requests: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append({"path": request.url.path, "json": __import__("json").loads(request.content)})
        return httpx.Response(
            200,
            json={"items": [{"symbol": "BTC-USDT", "latestOpenTime": None}]},
        )

    async def run() -> dict[str, datetime | None]:
        client = TradePulseIngestClient(
            "http://tradepulse",
            "secret",
            1,
            "OKX",
            "SPOT",
            transport=httpx.MockTransport(handler),
        )
        try:
            return await client.checkpoints(("BTC-USDT",))
        finally:
            await client.close()

    assert asyncio.run(run()) == {"BTC-USDT": None}
    assert requests == [
        {
            "path": "/internal/v1/marketdata/crypto/checkpoints",
            "json": {"venue": "OKX", "productType": "SPOT", "symbols": ["BTC-USDT"]},
        }
    ]


def test_reconcile_uses_lookback_window_even_when_checkpoint_has_advanced(tmp_path: Path):
    checkpoint = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    starts: list[datetime] = []

    class FakeIngest:
        async def checkpoints(self, _symbols):
            return {"BTCUSDT": checkpoint}

    class FakeRest:
        async def closed_candles(self, _symbol, _interval, start_time):
            starts.append(start_time)
            return []

    config = CollectorConfig(
        ingest_base_url="http://tradepulse",
        ingest_secret="secret",
        outbox_path=tmp_path / "outbox.sqlite3",
        venue="BINANCE",
        product_type="SPOT",
        symbols=("BTCUSDT",),
        interval="5m",
        rest_url="https://api.binance.com",
        ws_url="wss://stream.binance.com:9443",
        bootstrap_lookback_hours=100,
        reconcile_lookback_hours=72,
        reconcile_interval_seconds=300,
        flush_interval_seconds=2,
        request_timeout_seconds=20,
        ca_file=None,
        health_path=tmp_path / "health.json",
        health_max_reconcile_age_seconds=900,
    )
    outbox = CandleOutbox(config.outbox_path)
    collector = CryptoMarketdataCollector(config, outbox, FakeIngest(), FakeRest())

    asyncio.run(collector.reconcile_once())

    assert starts == [checkpoint - timedelta(hours=72)]
    outbox.close()


def test_collector_defaults_to_five_minute_fixed_rate_and_two_year_bootstrap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    monkeypatch.setenv("TRADEPULSE_INGEST_BASE_URL", "http://localhost:8080")
    monkeypatch.setenv("TRADEPULSE_BINANCE_FUTURES_INGEST_SECRET", "test-secret")
    monkeypatch.setenv("COLLECTOR_OUTBOX_PATH", str(tmp_path / "outbox.sqlite3"))
    monkeypatch.delenv("BINANCE_FUTURES_INTERVAL", raising=False)
    monkeypatch.delenv("BOOTSTRAP_LOOKBACK_HOURS", raising=False)
    monkeypatch.delenv("RECONCILE_INTERVAL_SECONDS", raising=False)
    monkeypatch.delenv("CRYPTO_MARKETDATA_VENUE", raising=False)
    monkeypatch.delenv("CRYPTO_MARKETDATA_PRODUCT_TYPE", raising=False)
    monkeypatch.delenv("CRYPTO_MARKETDATA_SYMBOLS", raising=False)
    monkeypatch.delenv("RECONCILE_LOOKBACK_HOURS", raising=False)

    config = CollectorConfig.from_env()

    assert config.interval == "5m"
    assert config.venue == "BINANCE"
    assert config.product_type == "SWAP"
    assert config.reconcile_interval_seconds == 300
    assert config.bootstrap_lookback_hours == 17_568
    assert config.reconcile_lookback_hours == 72


def test_collector_accepts_dynamic_okx_swap_symbols(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("TRADEPULSE_INGEST_BASE_URL", "http://localhost:8080")
    monkeypatch.setenv("TRADEPULSE_BINANCE_FUTURES_INGEST_SECRET", "test-secret")
    monkeypatch.setenv("COLLECTOR_OUTBOX_PATH", str(tmp_path / "outbox.sqlite3"))
    monkeypatch.setenv("CRYPTO_MARKETDATA_VENUE", "OKX")
    monkeypatch.setenv("CRYPTO_MARKETDATA_PRODUCT_TYPE", "SWAP")
    monkeypatch.setenv("CRYPTO_MARKETDATA_SYMBOLS", "SOL-USDT-SWAP,DOGE-USDT-SWAP")

    config = CollectorConfig.from_env()

    assert config.symbols == ("SOL-USDT-SWAP", "DOGE-USDT-SWAP")
    assert config.rest_url == "https://www.okx.com"
