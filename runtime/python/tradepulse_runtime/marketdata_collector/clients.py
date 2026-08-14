from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any

import httpx

from .models import Candle
from .signing import signed_headers


CHECKPOINTS_PATH = "/internal/v1/marketdata/binance-futures/checkpoints"
INGEST_PATH = "/internal/v1/marketdata/binance-futures/candles"
FIVE_MINUTES_MS = 300_000
KLINE_PAGE_LIMIT = 499


class IngestClientError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool):
        super().__init__(message)
        self.retryable = retryable


class TradePulseIngestClient:
    def __init__(
        self,
        base_url: str,
        secret: str,
        timeout_seconds: float,
        ca_file: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._base_url = base_url.rstrip("/")
        self._secret = secret
        self._client = httpx.AsyncClient(
            timeout=timeout_seconds,
            verify=ca_file or True,
            transport=transport,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def checkpoints(self) -> dict[str, datetime | None]:
        response = await self._request("GET", CHECKPOINTS_PATH)
        result: dict[str, datetime | None] = {}
        for item in response.json().get("items", []):
            raw_time = item.get("latestOpenTime")
            result[str(item["symbol"])] = (
                datetime.fromisoformat(raw_time.replace("Z", "+00:00")) if raw_time else None
            )
        return result

    async def ingest(self, candles: list[dict[str, str]]) -> dict[str, Any]:
        body = json.dumps({"candles": candles}, separators=(",", ":")).encode()
        response = await self._request("POST", INGEST_PATH, body)
        return response.json()

    async def _request(self, method: str, path: str, body: bytes = b"") -> httpx.Response:
        headers = signed_headers(self._secret, method, path, body)
        if body:
            headers["Content-Type"] = "application/json"
        try:
            response = await self._client.request(
                method, self._base_url + path, content=body or None, headers=headers
            )
        except httpx.HTTPError as exc:
            raise IngestClientError(str(exc), retryable=True) from exc
        if response.is_success:
            return response
        retryable = response.status_code in {408, 425, 429} or response.status_code >= 500
        detail = response.text[:1000]
        raise IngestClientError(
            f"ingest API returned {response.status_code}: {detail}", retryable=retryable
        )


class BinanceFuturesRestClient:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(timeout=timeout_seconds, transport=transport)

    async def close(self) -> None:
        await self._client.aclose()

    async def closed_candles(
        self, symbol: str, interval: str, start_time: datetime
    ) -> list[Candle]:
        now = datetime.now(timezone.utc)
        current_boundary = now.replace(
            minute=now.minute - now.minute % 5,
            second=0,
            microsecond=0,
        )
        latest_closed = current_boundary - timedelta(minutes=5)
        cursor_ms = int(start_time.timestamp() * 1000)
        latest_closed_ms = int(latest_closed.timestamp() * 1000)
        candles: dict[int, Candle] = {}

        while cursor_ms <= latest_closed_ms:
            response = await self._client.get(
                self._base_url + "/fapi/v1/klines",
                params={
                    "symbol": symbol,
                    "interval": interval,
                    "startTime": cursor_ms,
                    "endTime": latest_closed_ms + FIVE_MINUTES_MS - 1,
                    "limit": KLINE_PAGE_LIMIT,
                },
            )
            response.raise_for_status()
            rows = response.json()
            if not rows:
                break
            for row in rows:
                open_time_ms = int(row[0])
                if open_time_ms <= latest_closed_ms:
                    candles[open_time_ms] = Candle.from_rest_row(symbol, interval, row)
            next_cursor = int(rows[-1][0]) + FIVE_MINUTES_MS
            if next_cursor <= cursor_ms:
                raise RuntimeError("Binance REST pagination did not advance")
            cursor_ms = next_cursor
            if len(rows) < KLINE_PAGE_LIMIT:
                break
        return [candles[key] for key in sorted(candles)]
