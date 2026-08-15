from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
from typing import Any, Protocol

import httpx

from .models import Candle
from .signing import signed_headers


CHECKPOINTS_PATH = "/internal/v1/marketdata/crypto/checkpoints"
INGEST_PATH = "/internal/v1/marketdata/crypto/candles"
FIVE_MINUTES_MS = 300_000
KLINE_PAGE_LIMIT = 499
OKX_PAGE_LIMIT = 100
OKX_PAGE_DELAY_SECONDS = 0.3
OKX_MAX_ATTEMPTS = 6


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
        venue: str = "BINANCE",
        product_type: str = "SWAP",
        ca_file: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._base_url = base_url.rstrip("/")
        self._secret = secret
        self._venue = venue
        self._product_type = product_type
        self.last_quality: dict[str, dict[str, int]] = {}
        self._client = httpx.AsyncClient(
            timeout=timeout_seconds,
            verify=ca_file or True,
            transport=transport,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def checkpoints(self, symbols: tuple[str, ...]) -> dict[str, datetime | None]:
        body = json.dumps(
            {
                "venue": self._venue,
                "productType": self._product_type,
                "symbols": list(symbols),
            },
            separators=(",", ":"),
        ).encode()
        response = await self._request("POST", CHECKPOINTS_PATH, body)
        result: dict[str, datetime | None] = {}
        for item in response.json().get("items", []):
            raw_time = item.get("latestOpenTime")
            result[str(item["symbol"])] = (
                datetime.fromisoformat(raw_time.replace("Z", "+00:00")) if raw_time else None
            )
            self.last_quality[str(item["symbol"])] = {
                "missingBarsIn72h": int(item.get("missingBarsIn72h", 0)),
                "lagSeconds": int(item.get("lagSeconds", -1)),
            }
        return result

    async def ingest(self, candles: list[dict[str, str]]) -> dict[str, Any]:
        body = json.dumps(
            {
                "venue": self._venue,
                "productType": self._product_type,
                "candles": candles,
            },
            separators=(",", ":"),
        ).encode()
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


class CandleRestClient(Protocol):
    async def close(self) -> None: ...

    async def closed_candles(
        self, symbol: str, interval: str, start_time: datetime
    ) -> list[Candle]: ...


class BinanceRestClient:
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float,
        product_type: str = "SWAP",
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._base_url = base_url.rstrip("/")
        self._path = "/fapi/v1/klines" if product_type == "SWAP" else "/api/v3/klines"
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
                self._base_url + self._path,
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


class BinanceFuturesRestClient(BinanceRestClient):
    def __init__(
        self,
        base_url: str,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        super().__init__(base_url, timeout_seconds, "SWAP", transport)


class OkxRestClient:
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
        start_ms = int(start_time.timestamp() * 1000)
        after_ms: int | None = None
        candles: dict[int, Candle] = {}

        while True:
            params: dict[str, str | int] = {
                "instId": symbol,
                "bar": interval,
                "limit": OKX_PAGE_LIMIT,
            }
            if after_ms is not None:
                params["after"] = after_ms
            payload = await self._history_page(params)
            rows = payload.get("data") or []
            if not rows:
                break
            oldest_ms = min(int(row[0]) for row in rows)
            for row in rows:
                open_time_ms = int(row[0])
                if open_time_ms >= start_ms and len(row) >= 9 and str(row[8]) == "1":
                    candles[open_time_ms] = Candle.from_okx_row(symbol, interval, row, "REST")
            if oldest_ms <= start_ms or len(rows) < OKX_PAGE_LIMIT:
                break
            if after_ms is not None and oldest_ms >= after_ms:
                raise RuntimeError("OKX REST pagination did not advance")
            after_ms = oldest_ms
            await asyncio.sleep(OKX_PAGE_DELAY_SECONDS)
        return [candles[key] for key in sorted(candles)]

    async def _history_page(self, params: dict[str, str | int]) -> dict[str, Any]:
        retry_delay = 1.0
        for attempt in range(OKX_MAX_ATTEMPTS):
            response = await self._client.get(
                self._base_url + "/api/v5/market/history-candles", params=params
            )
            retryable_status = response.status_code in {408, 425, 429} or response.status_code >= 500
            if retryable_status:
                if attempt + 1 == OKX_MAX_ATTEMPTS:
                    response.raise_for_status()
                await asyncio.sleep(_retry_after_seconds(response, retry_delay))
                retry_delay = min(retry_delay * 2, 30.0)
                continue
            response.raise_for_status()
            payload = response.json()
            code = str(payload.get("code"))
            if code == "0":
                return payload
            if code in {"50011", "50040"} and attempt + 1 < OKX_MAX_ATTEMPTS:
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 30.0)
                continue
            raise RuntimeError(f"OKX candles returned code={code}")
        raise RuntimeError("OKX candles retry attempts exhausted")


def _retry_after_seconds(response: httpx.Response, fallback: float) -> float:
    raw_value = response.headers.get("Retry-After")
    if raw_value:
        try:
            return min(max(float(raw_value), 0.0), 30.0)
        except ValueError:
            pass
    return fallback
