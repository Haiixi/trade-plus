"""Read-only marketdata queries mirroring the Java instrument endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Protocol

from tradepulse_runtime.public_api.errors import ApiError, ErrorCode

ASSET_CLASSES = frozenset({"CN_STOCK", "CRYPTO"})
DAILY_INTERVAL = "1d"


class MarketDataStore(Protocol):
    def search_instruments(
        self, asset_class: str, q: str | None, category_id: str | None, limit: int, offset: int
    ) -> list[dict]: ...

    def count_instruments(
        self, asset_class: str, q: str | None, category_id: str | None
    ) -> int: ...

    def find_instrument(self, instrument_id: str) -> dict | None: ...

    def find_categories_for_instrument(self, instrument_id: str) -> list[dict]: ...

    def latest_candles(self, instrument_ids: list[str], bar_interval: str) -> dict[str, dict]: ...


class MarketDataService:
    def __init__(self, store: MarketDataStore) -> None:
        self._store = store

    def list_instruments(
        self,
        asset_class: str,
        q: str | None,
        category_id: str | None,
        page: int,
        size: int,
    ) -> dict[str, Any]:
        safe_page = max(page, 0)
        safe_size = min(max(size, 1), 200)
        query = _blank_to_null(q)
        category = _blank_to_null(category_id)

        rows = self._store.search_instruments(
            asset_class, query, category, safe_size, safe_page * safe_size
        )
        latest = self._store.latest_candles(
            [row["instrument_id"] for row in rows], DAILY_INTERVAL
        )
        items = [
            _instrument_response(row, [], latest.get(row["instrument_id"])) for row in rows
        ]
        total = self._store.count_instruments(asset_class, query, category)
        return {"items": items, "page": safe_page, "size": safe_size, "total": total}

    def get_instrument(self, instrument_id: str) -> dict[str, Any]:
        row = self._store.find_instrument(instrument_id)
        if row is None:
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Instrument not found")
        categories = self._store.find_categories_for_instrument(instrument_id)
        latest = self._store.latest_candles([instrument_id], DAILY_INTERVAL).get(instrument_id)
        return _instrument_response(row, categories, latest)


def _instrument_response(
    row: dict, categories: list[dict], latest: dict | None
) -> dict[str, Any]:
    last_price = change_pct = volume = as_of = None
    if latest is not None:
        last_price = _money(latest["close"])
        volume = _money(latest["volume"])
        change_pct = _change_pct(latest)
        as_of = _iso_instant(latest["as_of"])
    return {
        "instrumentId": row["instrument_id"],
        "assetClass": row["asset_class"],
        "venue": row["venue"],
        "symbol": row["symbol"],
        "name": row["name"],
        "baseCurrency": row["base_currency"],
        "quoteCurrency": row["quote_currency"],
        "productType": row["product_type"],
        "status": row["status"],
        "lastPrice": last_price,
        "changePct": change_pct,
        "volume": volume,
        "asOf": as_of,
        "categories": [
            {
                "categoryId": category["category_id"],
                "scope": category["scope"],
                "assetClass": category["asset_class"],
                "name": category["name"],
                "slug": category["slug"],
            }
            for category in categories
        ],
    }


def _money(value: Decimal | None) -> str | None:
    if value is None:
        return None
    decimal = Decimal(value)
    if decimal == 0:
        return "0"
    # BigDecimal.stripTrailingZeros().toPlainString()
    return format(decimal.normalize(), "f")


def _change_pct(candle: dict) -> str | None:
    opened = Decimal(candle["open"])
    if opened == 0:
        return None
    pct = (
        (Decimal(candle["close"]) - opened)
        * Decimal(100)
        / opened
    ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return _money(pct)


def _iso_instant(value: datetime) -> str:
    moment = value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    nanos = moment.microsecond * 1000
    if nanos == 0:
        fraction = ""
    elif nanos % 1_000_000 == 0:
        fraction = f".{nanos // 1_000_000:03d}"
    elif nanos % 1_000 == 0:
        fraction = f".{nanos // 1_000:06d}"
    else:
        fraction = f".{nanos:09d}"
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + fraction + "Z"


def _blank_to_null(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return value.strip()