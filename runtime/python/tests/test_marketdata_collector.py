from __future__ import annotations

import hashlib
import hmac
from pathlib import Path

import pytest

from tradepulse_runtime.marketdata_collector.models import Candle
from tradepulse_runtime.marketdata_collector.outbox import CandleOutbox
from tradepulse_runtime.marketdata_collector.signing import signed_headers


def candle(open_time_ms: int = 1_754_352_000_000, transport: str = "REST") -> Candle:
    if transport == "REST":
        return Candle.from_rest_row(
            "BTCUSDT",
            "1h",
            [open_time_ms, "114000", "115000", "113000", "114500", "123.45", open_time_ms + 3_599_999],
        )
    return Candle.from_ws_kline(
        {
            "s": "BTCUSDT",
            "i": "1h",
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
        "/internal/v1/marketdata/binance-futures/candles",
        body,
        timestamp=1_754_713_600,
        nonce="fixed-nonce",
    )
    canonical = "\n".join(
        (
            "1754713600",
            "fixed-nonce",
            "POST",
            "/internal/v1/marketdata/binance-futures/candles",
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
                "i": "1h",
                "t": 1_754_352_000_000,
                "o": "1",
                "h": "1",
                "l": "1",
                "c": "1",
                "v": "1",
                "x": False,
            }
        )


def test_outbox_is_idempotent_and_retains_failed_items(tmp_path: Path):
    outbox = CandleOutbox(tmp_path / "outbox.sqlite3")
    first = candle()
    updated = Candle(**{**first.__dict__, "transport": "WS"})

    outbox.enqueue_many([first])
    outbox.enqueue_many([updated])
    pending = outbox.pending()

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
