"""Read-only marketdata queries mirroring the Java instrument endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any, Protocol

from tradepulse_runtime.public_api.errors import ApiError, ErrorCode

ASSET_CLASSES = frozenset({"CN_STOCK", "CRYPTO"})
CATEGORY_SCOPES = frozenset({"SYSTEM", "USER"})
DAILY_INTERVAL = "1d"
# Java Intervals.SUPPORTED; values are case-sensitive ("1M" is a month).
SUPPORTED_INTERVALS = frozenset({"5m", "15m", "1h", "4h", "1d", "1w", "1M", "1y"})
# Intervals aggregated from daily bars when no native bars exist (Java
# CandleAggregator.isDerivedInterval). Aggregation itself is delivered in a
# later round, so requests hitting it fail loudly instead of returning fake data.
DERIVED_INTERVALS = frozenset({"1w", "1M", "1y"})
INTERVAL_ERROR_MESSAGE = "interval must be one of 5m, 15m, 1h, 4h, 1d, 1w, 1M, 1y"
# Java CandleService defaults and clamping for the optional limit param.
DEFAULT_CANDLE_LIMIT = 300
MAX_CANDLE_LIMIT = 2000
# Financial columns are NUMERIC(36,18); keep more digits than any legal value so
# Decimal arithmetic never rounds the stored price before formatting.
DECIMAL_PRECISION = 100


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

    def candles_exist(self, instrument_id: str, bar_interval: str) -> bool: ...

    def candles_ascending(self, instrument_id: str, bar_interval: str) -> list[dict]: ...

    def candles_newest(self, instrument_id: str, bar_interval: str, limit: int) -> list[dict]: ...

    def candles_before(
        self, instrument_id: str, bar_interval: str, before_open_time: datetime, limit: int
    ) -> list[dict]: ...

    def candles_between_inclusive(
        self,
        instrument_id: str,
        bar_interval: str,
        from_time: datetime,
        to_time: datetime,
    ) -> list[dict]: ...

    def list_categories(
        self, asset_class: str, scope: str | None, user_id: int
    ) -> list[dict]: ...

    def find_category_for_user(self, category_id: str, user_id: int) -> dict | None: ...

    def find_category(self, category_id: str) -> dict | None: ...

    def category_slug_exists(
        self, scope: str, asset_class: str, slug: str, user_id: int
    ) -> bool: ...

    def category_id_exists(self, category_id: str) -> bool: ...

    def insert_category(
        self,
        category_id: str,
        scope: str,
        asset_class: str,
        owner_user_id: int | None,
        name: str,
        slug: str,
        description: str,
        sort_order: int,
        now: datetime,
    ) -> None: ...

    def update_category(
        self, category_id: str, name: str, description: str, sort_order: int, now: datetime
    ) -> None: ...

    def count_category_instruments(self, category_id: str) -> int: ...

    def delete_category(self, category_id: str) -> None: ...

    def category_membership_exists(self, category_id: str, instrument_id: str) -> bool: ...

    def insert_category_membership(
        self, category_id: str, instrument_id: str, now: datetime
    ) -> None: ...

    def delete_category_membership(self, category_id: str, instrument_id: str) -> None: ...

    def ensure_watchlist_group(self, user_id: int, name: str, now: datetime) -> None: ...

    def list_watchlist_groups(self, user_id: int) -> list[dict]: ...

    def find_watchlist_group(self, user_id: int, group_id: int) -> dict | None: ...

    def list_watchlist_items(self, group_id: int) -> list[dict]: ...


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

    def list_candles(
        self,
        instrument_id: str,
        interval: str,
        from_time: datetime | None,
        to_time: datetime | None,
        limit: int | None,
    ) -> dict[str, Any]:
        # Java CandleService.list: interval first, then instrument existence.
        require_supported_interval(interval)
        if self._store.find_instrument(instrument_id) is None:
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Instrument not found")
        safe_limit = _clamp_limit(limit)
        candles = self._resolve_bars(instrument_id, interval, from_time, to_time, safe_limit)
        items = [_candle_response(candle) for candle in candles]
        return {
            "items": items,
            "source": items[-1]["source"] if items else None,
            "asOf": items[-1]["asOf"] if items else None,
        }

    def _resolve_bars(
        self,
        instrument_id: str,
        interval: str,
        from_time: datetime | None,
        to_time: datetime | None,
        safe_limit: int,
    ) -> list[dict]:
        has_range = from_time is not None and to_time is not None
        before_only = from_time is None and to_time is not None
        has_native = (
            interval != DAILY_INTERVAL and self._store.candles_exist(instrument_id, interval)
        )
        if interval == DAILY_INTERVAL or interval not in DERIVED_INTERVALS or has_native:
            return self._load_native(
                instrument_id, interval, from_time, to_time, safe_limit, has_range, before_only
            )
        # Java aggregates these from daily bars via CandleAggregator; that path
        # is delivered in a later round, so fail loudly instead of returning an
        # empty success that would mask missing behavior.
        raise ApiError(
            ErrorCode.NOT_IMPLEMENTED,
            501,
            f"interval {interval} is aggregated from 1d and not implemented yet",
        )

    def _load_native(
        self,
        instrument_id: str,
        interval: str,
        from_time: datetime | None,
        to_time: datetime | None,
        limit_or_null: int | None,
        has_range: bool,
        before_only: bool,
    ) -> list[dict]:
        # Java CandleService.loadNative.
        if has_range:
            candles = self._store.candles_between_inclusive(
                instrument_id, interval, from_time, to_time
            )
            return _trim_tail(candles, limit_or_null)
        if before_only:
            limit = DEFAULT_CANDLE_LIMIT if limit_or_null is None else limit_or_null
            return _ascending(self._store.candles_before(instrument_id, interval, to_time, limit))
        if limit_or_null is None:
            return self._store.candles_ascending(instrument_id, interval)
        return _ascending(self._store.candles_newest(instrument_id, interval, limit_or_null))

    def list_categories(
        self, user_id: int, asset_class: str, scope: str | None
    ) -> dict[str, Any]:
        rows = self._store.list_categories(asset_class, scope, user_id)
        return {"items": [_category_response(row) for row in rows]}

    def list_category_instruments(
        self, user_id: int, category_id: str, page: int, size: int
    ) -> dict[str, Any]:
        category = self._store.find_category_for_user(category_id, user_id)
        if category is None:
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Category not found")
        return self.list_instruments(
            category["asset_class"], None, category_id, page, size
        )

    def create_category(
        self,
        user_id: int,
        scope: str,
        asset_class: str,
        name: str,
        slug: str,
        description: str | None,
        sort_order: int | None,
    ) -> dict[str, Any]:
        if self._store.category_slug_exists(scope, asset_class, slug, user_id):
            raise ApiError(ErrorCode.CONFLICT, 409, "Category slug already exists")
        category_id = (
            f"SYS:{asset_class}:{slug}" if scope == "SYSTEM" else f"USR:{user_id}:{slug}"
        )
        if self._store.category_id_exists(category_id):
            raise ApiError(ErrorCode.CONFLICT, 409, "Category already exists")
        now = datetime.now(timezone.utc)
        self._store.insert_category(
            category_id,
            scope,
            asset_class,
            user_id if scope == "USER" else None,
            name,
            slug,
            description or "",
            0 if sort_order is None else sort_order,
            now,
        )
        row = self._store.find_category(category_id)
        return _category_response({**row, "instrument_count": 0})

    def update_category(
        self,
        user_id: int,
        category_id: str,
        name: str | None,
        description: str | None,
        sort_order: int | None,
    ) -> dict[str, Any]:
        category = self._require_category(user_id, category_id)
        self._store.update_category(
            category_id,
            category["name"] if name is None else name,
            category["description"] if description is None else description,
            category["sort_order"] if sort_order is None else sort_order,
            datetime.now(timezone.utc),
        )
        row = self._store.find_category(category_id)
        count = self._store.count_category_instruments(category_id)
        return _category_response({**row, "instrument_count": count})

    def delete_category(self, user_id: int, category_id: str) -> None:
        self._require_category(user_id, category_id)
        self._store.delete_category(category_id)

    def add_category_instruments(
        self, user_id: int, category_id: str, instrument_ids: list[str]
    ) -> None:
        category = self._require_category(user_id, category_id)
        now = datetime.now(timezone.utc)
        for instrument_id in instrument_ids:
            instrument = self._store.find_instrument(instrument_id)
            if instrument is None:
                raise ApiError(ErrorCode.NOT_FOUND, 404, "Instrument not found")
            if instrument["asset_class"] != category["asset_class"]:
                raise ApiError(
                    ErrorCode.VALIDATION_ERROR, 400, "Instrument asset class does not match category"
                )
            if not self._store.category_membership_exists(category_id, instrument_id):
                self._store.insert_category_membership(category_id, instrument_id, now)

    def remove_category_instrument(
        self, user_id: int, category_id: str, instrument_id: str
    ) -> None:
        self._require_category(user_id, category_id)
        if not self._store.category_membership_exists(category_id, instrument_id):
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Membership not found")
        self._store.delete_category_membership(category_id, instrument_id)

    def _require_category(self, user_id: int, category_id: str) -> dict:
        category = self._store.find_category(category_id)
        if category is None:
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Category not found")
        if category["scope"] == "USER" and category["owner_user_id"] != user_id:
            raise ApiError(ErrorCode.NOT_FOUND, 404, "Category not found")
        return category


def _instrument_response(
    row: dict, categories: list[dict], latest: dict | None
) -> dict[str, Any]:
    last_price = change_pct_text = volume = as_of = None
    if latest is not None:
        last_price = money_text(latest["close"])
        volume = money_text(latest["volume"])
        change_pct_text = change_pct(latest)
        as_of = iso_instant(latest["as_of"])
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
        "changePct": change_pct_text,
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


def _category_response(row: dict) -> dict[str, Any]:
    return {
        "categoryId": row["category_id"],
        "scope": row["scope"],
        "assetClass": row["asset_class"],
        "name": row["name"],
        "slug": row["slug"],
        "description": row["description"],
        "sortOrder": row["sort_order"],
        "instrumentCount": int(row["instrument_count"]),
    }


def require_supported_interval(interval: str) -> str:
    """Java ``Intervals.requireSupported``; values are case-sensitive."""
    if interval not in SUPPORTED_INTERVALS:
        raise ApiError(ErrorCode.VALIDATION_ERROR, 400, INTERVAL_ERROR_MESSAGE)
    return interval


def _candle_response(candle: dict) -> dict[str, Any]:
    # Java CandleResponse record key order; money strings and instants use the
    # Java BigDecimal / ISO_INSTANT renderings (money_text, iso_instant).
    return {
        "instrumentId": candle["instrument_id"],
        "venue": candle["venue"],
        "interval": candle["interval"],
        "openTime": iso_instant(candle["open_time"]),
        "open": money_text(candle["open"]),
        "high": money_text(candle["high"]),
        "low": money_text(candle["low"]),
        "close": money_text(candle["close"]),
        "volume": money_text(candle["volume"]),
        "source": candle["source"],
        "asOf": iso_instant(candle["as_of"]),
    }


def _clamp_limit(limit: int | None) -> int:
    # Java CandleService.clampLimit: null -> 300, otherwise clamp into [1, 2000].
    if limit is None:
        return DEFAULT_CANDLE_LIMIT
    return min(max(limit, 1), MAX_CANDLE_LIMIT)


def _trim_tail(candles: list[dict], limit_or_null: int | None) -> list[dict]:
    # Java CandleService.trimTail: keep the newest limit_or_null bars.
    if limit_or_null is None or len(candles) <= limit_or_null:
        return candles
    return candles[-limit_or_null:]


def _ascending(newest_first: list[dict]) -> list[dict]:
    # The newest-first pages reverse into ascending order, like the Java callers.
    return list(reversed(newest_first))


def money_text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    decimal = Decimal(value)
    if decimal == 0:
        return "0"
    # BigDecimal.stripTrailingZeros().toPlainString() never rounds significant
    # digits; Decimal.normalize() would apply the 28-digit context precision.
    text = format(decimal, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def change_pct(candle: dict) -> str | None:
    opened = Decimal(candle["open"])
    if opened == 0:
        return None
    with localcontext() as context:
        context.prec = DECIMAL_PRECISION
        pct = (
            (Decimal(candle["close"]) - opened)
            * Decimal(100)
            / opened
        ).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return money_text(pct)


def iso_instant(value: datetime) -> str:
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