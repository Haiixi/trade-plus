"""Crypto 5m candle ingest mirroring ``CryptoIngestService`` + rollups."""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_FLOOR, Decimal, InvalidOperation, localcontext
from typing import Any

from tradepulse_runtime.public_api.errors import ApiError, ErrorCode
from tradepulse_runtime.public_api.marketdata_service import iso_instant
from tradepulse_runtime.public_api.store import SqlAuthStore

INTERVAL = "5m"
MAX_BATCH_SIZE = 500
MAX_SYMBOLS = 100
GAP_LOOKBACK_HOURS = 72
BINANCE_SYMBOL = re.compile(r"^[A-Z0-9]{2,32}$")
OKX_SYMBOL = re.compile(r"^[A-Z0-9]+-[A-Z0-9]+(?:-SWAP)?$")
QUOTES = ("USDT", "USDC", "BUSD", "FDUSD", "BTC", "ETH", "BNB")
AGGREGATED_SOURCE = "AGGREGATED_5M"
INTRADAY_CHAIN = (
    ("5m", "15m", 300),
    ("15m", "1h", 900),
    ("1h", "4h", 3600),
    ("4h", "1d", 14400),
)
CALENDAR_ROLLUPS = (("1d", "1w", 86400), ("1d", "1M", 86400), ("1d", "1y", 86400))


@dataclass(frozen=True)
class _InstantValue:
    epoch_second: int
    nanos: int
    storage: datetime
    text: str


class CryptoIngestService:
    def __init__(self, store: SqlAuthStore) -> None:
        self._store = store

    def checkpoints(self, request: Any) -> dict[str, Any]:
        """Read-only checkpoint query mirroring ``CryptoIngestService.checkpoints``.

        Like the Java method this never creates instrument rows, never writes
        candles and never publishes notifications; validation order and
        messages match the Java service.
        """
        feed = _require_feed(_field(request, "venue"), _field(request, "productType"))
        symbols = _field(request, "symbols")
        if not isinstance(symbols, list) or not symbols or len(symbols) > MAX_SYMBOLS:
            raise _validation(f"symbols must contain between 1 and {MAX_SYMBOLS} items")
        specs: dict[str, _InstrumentSpec] = {}
        for symbol in symbols:
            spec = _require_spec(feed, symbol)
            if spec.api_symbol in specs:
                raise _validation(f"symbols contains duplicate: {spec.api_symbol}")
            specs[spec.api_symbol] = spec
        return {"items": self._checkpoints(feed, specs.values())}

    def ingest(self, request: Any) -> dict[str, Any]:
        feed = _require_feed(_field(request, "venue"), _field(request, "productType"))
        candles = _field(request, "candles")
        if not isinstance(candles, list) or not candles or len(candles) > MAX_BATCH_SIZE:
            raise _validation(
                f"candles must contain between 1 and {MAX_BATCH_SIZE} items"
            )
        now_ns = _clock_ns()
        # Java takes one Instant at ingest entry and validates the whole batch
        # against it; derive the microsecond `as_of` from the same moment.
        now = _datetime_from_ns(now_ns)
        unique: set[tuple[str, datetime]] = set()
        validated = []
        specs: dict[str, _InstrumentSpec] = {}
        for index, raw in enumerate(candles):
            candle = _validate(feed, raw, now_ns, index)
            instant = candle["instant"]
            key = (candle["spec"].api_symbol, instant.epoch_second, instant.nanos)
            if key in unique:
                raise _validation(
                    "candles contains duplicate symbol/openTime: "
                    f"{key[0]}|{instant.text}"
                )
            unique.add(key)
            specs.setdefault(candle["spec"].api_symbol, candle["spec"])
            validated.append(candle)

        for spec in specs.values():
            self._ensure_instrument(feed, spec)

        changed_times: dict[_InstrumentSpec, list[datetime]] = {}
        changed = 0
        for candle in validated:
            input_ = candle["input"]
            if self._store.upsert_candle(
                candle["spec"].instrument_id,
                feed.venue,
                INTERVAL,
                candle["instant"].storage,
                (
                    input_["open"],
                    input_["high"],
                    input_["low"],
                    input_["close"],
                    input_["volume"],
                ),
                candle["source"],
                now,
            ):
                changed += 1
                changed_times.setdefault(candle["spec"], []).append(
                    datetime.fromtimestamp(candle["instant"].epoch_second, tz=timezone.utc)
                )
                self._notify(
                    candle["spec"].instrument_id, INTERVAL, candle["instant"].text
                )

        for spec, open_times in changed_times.items():
            self._rollup(spec.instrument_id, feed.venue, open_times)

        return {
            "received": len(candles),
            "changed": changed,
            "unchanged": len(candles) - changed,
            "checkpoints": self._checkpoints(feed, specs.values()),
        }

    def _ensure_instrument(self, feed: _Feed, spec: _InstrumentSpec) -> None:
        instrument = self._store.find_instrument(spec.instrument_id)
        if instrument is not None:
            if (
                instrument["asset_class"] != "CRYPTO"
                or instrument["venue"] != feed.venue
                or instrument["product_type"] != feed.product_type
            ):
                raise ApiError(
                    ErrorCode.CONFLICT,
                    409,
                    f"Existing instrument is incompatible: {spec.instrument_id}",
                )
            return
        now = datetime.now(timezone.utc)
        self._store.insert_instrument(
            spec.instrument_id,
            "CRYPTO",
            feed.venue,
            spec.database_symbol,
            spec.database_symbol,
            spec.base_currency,
            spec.quote_currency,
            feed.product_type,
            "ACTIVE",
            now,
        )

    def _checkpoints(self, feed: _Feed, specs) -> list[dict[str, Any]]:
        # Java reads a fresh Instant.now() per checkpoint computation, both for
        # ingest responses and for the public query; one read per call here.
        now = _now()
        latest_expected = _truncate(now, 300) - timedelta(minutes=5)
        window_start = latest_expected - timedelta(hours=GAP_LOOKBACK_HOURS) + timedelta(minutes=5)
        expected = GAP_LOOKBACK_HOURS * 12
        items = []
        for spec in specs:
            latest = self._store.latest_candle_open_time(
                spec.instrument_id, feed.venue, INTERVAL
            )
            actual = self._store.count_candles(
                spec.instrument_id, feed.venue, INTERVAL, window_start, latest_expected
            )
            lag_seconds = -1
            if latest is not None:
                # psycopg returns the timestamptz in the session timezone and
                # wall-clock arithmetic inside one zone resets `fold`, which
                # shifted the lag across DST fall-back. Java computes on
                # Instants, so normalize to UTC before the absolute-time math
                # (naive values are stored UTC, like iso_instant assumes).
                if latest.tzinfo is None:
                    latest = latest.replace(tzinfo=timezone.utc)
                else:
                    latest = latest.astimezone(timezone.utc)
                lag_seconds = max(
                    0, int((now - (latest + timedelta(minutes=5))).total_seconds())
                )
            items.append(
                {
                    "symbol": spec.api_symbol,
                    "instrumentId": spec.instrument_id,
                    "interval": INTERVAL,
                    "latestOpenTime": iso_instant(latest) if latest else None,
                    "missingBarsIn72h": max(0, expected - actual),
                    "lagSeconds": lag_seconds,
                }
            )
        return items

    def _notify(self, instrument_id: str, interval: str, open_time: str) -> None:
        payload = (
            '{"instrumentId":"'
            + instrument_id
            + '","interval":"'
            + interval
            + '","openTime":"'
            + open_time
            + '"}'
        )
        self._store.notify("candle_updated", payload)

    def _rollup(
        self, instrument_id: str, venue: str, changed: list[datetime]
    ) -> None:
        source_changes = changed
        for source_interval, target_interval, step in INTRADAY_CHAIN:
            source_changes = self._rollup_level(
                instrument_id, venue, source_interval, target_interval, step, source_changes
            )
            if not source_changes:
                return
        for source_interval, target_interval, step in CALENDAR_ROLLUPS:
            self._rollup_level(
                instrument_id, venue, source_interval, target_interval, step, source_changes
            )

    def _rollup_level(
        self,
        instrument_id: str,
        venue: str,
        source_interval: str,
        target_interval: str,
        source_step_seconds: int,
        changed_source: list[datetime],
    ) -> list[datetime]:
        if not changed_source:
            return []
        buckets = {_bucket_start(value, target_interval) for value in changed_source}
        range_start = min(buckets)
        range_end = max(_bucket_end(value, target_interval) for value in buckets)
        bars = self._store.candles_between(
            instrument_id, venue, source_interval, range_start, range_end
        )
        grouped: dict[datetime, list[dict]] = {}
        for bar in bars:
            start = _bucket_start(bar["open_time"], target_interval)
            if start in buckets:
                grouped.setdefault(start, []).append(bar)

        changed_targets = []
        for bucket in sorted(buckets):
            bucket_bars = grouped.get(bucket, [])
            end = _bucket_end(bucket, target_interval)
            expected = int((end - bucket).total_seconds() // source_step_seconds)
            if len(bucket_bars) != expected:
                continue
            if any(
                bar["open_time"] != bucket + timedelta(seconds=source_step_seconds * index)
                for index, bar in enumerate(bucket_bars)
            ):
                continue
            high = max(bar["high"] for bar in bucket_bars)
            low = min(bar["low"] for bar in bucket_bars)
            with localcontext() as context:
                context.prec = 80
                volume = sum((bar["volume"] for bar in bucket_bars), Decimal(0))
            as_of = max(bar["as_of"] for bar in bucket_bars)
            if self._store.upsert_candle(
                instrument_id,
                venue,
                target_interval,
                bucket,
                (
                    bucket_bars[0]["open"],
                    high,
                    low,
                    bucket_bars[-1]["close"],
                    volume,
                ),
                AGGREGATED_SOURCE,
                as_of,
                compare_source=True,
            ):
                changed_targets.append(bucket)
                self._notify(instrument_id, target_interval, iso_instant(bucket))
        return changed_targets


class _Feed:
    def __init__(self, venue: str, product_type: str) -> None:
        self.venue = venue
        self.product_type = product_type


class _InstrumentSpec:
    def __init__(
        self,
        api_symbol: str,
        instrument_id: str,
        database_symbol: str,
        base_currency: str,
        quote_currency: str,
    ) -> None:
        self.api_symbol = api_symbol
        self.instrument_id = instrument_id
        self.database_symbol = database_symbol
        self.base_currency = base_currency
        self.quote_currency = quote_currency


def _field(obj: Any, name: str) -> Any:
    return obj.get(name) if isinstance(obj, dict) else None


def _normalize(value: Any) -> str:
    """Java ``String.trim().toUpperCase(Locale.ROOT)`` semantics.

    ``trim`` strips only the leading/trailing code points <= U+0020; other
    Unicode whitespace (NBSP, U+3000, ...) survives and the symbol patterns
    reject it, so ``str.strip()`` would wrongly accept such symbols.
    """
    if value is None:
        return ""
    text = str(value)
    start = 0
    end = len(text)
    while start < end and ord(text[start]) <= 0x20:
        start += 1
    while end > start and ord(text[end - 1]) <= 0x20:
        end -= 1
    return text[start:end].upper()


def _require_feed(raw_venue: Any, raw_product: Any) -> _Feed:
    venue = _normalize(raw_venue)
    product = _normalize(raw_product)
    if venue not in {"BINANCE", "OKX"}:
        raise _validation("venue must be BINANCE or OKX")
    if product not in {"SPOT", "SWAP"}:
        raise _validation("productType must be SPOT or SWAP")
    return _Feed(venue, product)


def _require_spec(feed: _Feed, raw_symbol: Any) -> _InstrumentSpec:
    symbol = _normalize(raw_symbol)
    if feed.venue == "BINANCE":
        if not BINANCE_SYMBOL.fullmatch(symbol):
            raise _validation(f"invalid BINANCE symbol: {symbol}")
        quote = next(
            (
                value
                for value in QUOTES
                if symbol.endswith(value) and len(symbol) > len(value)
            ),
            None,
        )
        if quote is None:
            raise _validation(f"unsupported BINANCE quote currency: {symbol}")
        base = symbol[: -len(quote)]
        database_symbol = f"{base}-{quote}" if feed.product_type == "SWAP" else symbol
        return _InstrumentSpec(
            symbol,
            f"{feed.venue}:{feed.product_type}:{database_symbol}",
            database_symbol,
            base,
            quote,
        )
    if not OKX_SYMBOL.fullmatch(symbol):
        raise _validation(f"invalid OKX symbol: {symbol}")
    parts = symbol.split("-")
    swap = len(parts) == 3 and parts[2] == "SWAP"
    if (feed.product_type == "SWAP" and not swap) or (
        feed.product_type == "SPOT" and (len(parts) != 2 or swap)
    ):
        raise _validation(f"OKX symbol does not match productType: {symbol}")
    return _InstrumentSpec(
        symbol,
        f"{feed.venue}:{feed.product_type}:{symbol}",
        symbol,
        parts[0],
        parts[1],
    )


def _clock_ns() -> int:
    return time.time_ns()


def _now() -> datetime:
    """Wall-clock read used by checkpoint windows and lag; test seam."""
    return datetime.now(timezone.utc)


def _datetime_from_ns(value_ns: int) -> datetime:
    """Reference instant as the database binds it (pgJDBC Timestamp semantics).

    Java binds ``Timestamp.from(instant)`` through pgJDBC 42.7.11, which
    rounds the 9-digit nanosecond field to the storage's 6 microseconds
    (half-up, carrying into the next second), e.g. .999999900Z binds as
    00:14:56. Closed-candle decisions and notifications keep the raw
    nanosecond instant; only this DB-boundary conversion rounds.
    """
    seconds, nanos = divmod(value_ns, 1_000_000_000)
    micros, remainder = divmod(nanos, 1_000)
    if remainder >= 500:
        micros += 1
    extra_second, micros = divmod(micros, 1_000_000)
    return datetime.fromtimestamp(seconds + extra_second, tz=timezone.utc).replace(
        microsecond=micros
    )


def _validate(feed: _Feed, raw: Any, now_ns: int, index: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise _validation(f"candles[{index}] is required")
    spec = _require_spec(feed, raw.get("symbol"))
    if raw.get("interval") != INTERVAL:
        raise _validation(f"candles[{index}].interval must be 5m")
    instant = _parse_instant(raw.get("openTime"))
    if instant is None:
        raise _validation("Invalid crypto marketdata JSON")
    if instant.epoch_second % 300 != 0:
        raise _validation(
            f"candles[{index}].openTime must be aligned to a UTC 5-minute boundary"
        )
    # Java: openTime.plus(5, MINUTES).isAfter(now.plusSeconds(5)) rejects, i.e.
    # the candle is only closed once its end lies at or before now + 5s grace.
    if (
        (instant.epoch_second + 300) * 1_000_000_000 + instant.nanos
        > now_ns + 5_000_000_000
    ):
        raise _validation(f"candles[{index}] is not a closed 5m candle")
    values = {}
    for field in ("open", "high", "low", "close"):
        values[field] = _require_decimal(raw.get(field), field, index, True)
    values["volume"] = _require_decimal(raw.get("volume"), "volume", index, False)
    max_body = max(values["open"], values["close"])
    min_body = min(values["open"], values["close"])
    if values["high"] < max_body or values["low"] > min_body or values["high"] < values["low"]:
        raise _validation(f"candles[{index}] has inconsistent OHLC values")
    transport = _normalize(raw.get("transport"))
    if transport not in {"REST", "WS"}:
        raise _validation(f"candles[{index}].transport must be REST or WS")
    return {
        "spec": spec,
        "instant": instant,
        "input": values,
        "source": f"{feed.venue}_{feed.product_type}_{transport}",
    }


_FRACTION = re.compile(
    r"^(?P<base>.*?)(?:\.(?P<fraction>\d+))?(?P<offset>Z|[+-]\d{2}:?\d{2})$"
)


def _format_instant(epoch_second: int, nanos: int) -> str:
    moment = datetime.fromtimestamp(epoch_second, tz=timezone.utc)
    if nanos == 0:
        fraction = ""
    elif nanos % 1_000_000 == 0:
        fraction = f".{nanos // 1_000_000:03d}"
    elif nanos % 1_000 == 0:
        fraction = f".{nanos // 1_000:06d}"
    else:
        fraction = f".{nanos:09d}"
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + fraction + "Z"


def _storage_instant(epoch_second: int, nanos: int) -> tuple[datetime, str]:
    micros, remainder = divmod(nanos, 1000)
    if remainder >= 500:
        micros += 1
    extra_second, micros = divmod(micros, 1_000_000)
    storage = datetime.fromtimestamp(epoch_second + extra_second, tz=timezone.utc).replace(
        microsecond=micros
    )
    return storage, _format_instant(epoch_second, nanos)


def _parse_instant(value: Any) -> _InstantValue | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            seconds = Decimal(str(value))
        except InvalidOperation:
            return None
        if not seconds.is_finite():
            return None
        whole = int(seconds.to_integral_value(rounding=ROUND_FLOOR))
        nanos = int((seconds - whole) * Decimal(1_000_000_000))
        if nanos < 0:
            nanos = 0
        if nanos > 999_999_999:
            nanos = 999_999_999
        storage, text = _storage_instant(whole, nanos)
        return _InstantValue(whole, nanos, storage, text)
    if not isinstance(value, str):
        return None
    match = _FRACTION.fullmatch(value.strip())
    if not match:
        return None
    base, fraction, offset = match.group("base"), match.group("fraction"), match.group("offset")
    if fraction and len(fraction) > 9:
        return None
    if not offset:
        return None
    normalized = offset
    if offset != "Z" and ":" not in offset:
        normalized = offset[:3] + ":" + offset[3:]
    try:
        parsed = datetime.fromisoformat(base + (normalized or "Z").replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    epoch_second = int(parsed.timestamp())
    nanos = int((fraction or "0").ljust(9, "0")) if fraction else 0
    storage, text = _storage_instant(epoch_second, nanos)
    return _InstantValue(epoch_second, nanos, storage, text)

def _require_decimal(value: Any, field: str, index: int, strictly_positive: bool) -> Decimal:
    if isinstance(value, bool):
        raise _validation(f"candles[{index}].{field} is invalid")
    try:
        decimal = Decimal(str(value)) if not isinstance(value, Decimal) else value
    except (InvalidOperation, ValueError):
        raise _validation(f"candles[{index}].{field} is invalid") from None
    if not decimal.is_finite():
        raise _validation(f"candles[{index}].{field} is invalid")
    if strictly_positive and decimal <= 0:
        raise _validation(f"candles[{index}].{field} is invalid")
    if not strictly_positive and decimal < 0:
        raise _validation(f"candles[{index}].{field} is invalid")
    scale = max(0, -decimal.as_tuple().exponent)
    integer_digits = 0 if decimal == 0 else decimal.adjusted() + 1
    if scale > 18 or integer_digits > 18:
        raise _validation(f"candles[{index}].{field} is invalid")
    return decimal


def _truncate(value: datetime, step_seconds: int) -> datetime:
    return datetime.fromtimestamp(
        (int(value.timestamp()) // step_seconds) * step_seconds, tz=timezone.utc
    )


def _bucket_start(value: datetime, interval: str) -> datetime:
    value = value.astimezone(timezone.utc)
    if interval == "15m":
        return _truncate(value, 900)
    if interval == "1h":
        return _truncate(value, 3600)
    if interval == "4h":
        return _truncate(value, 14400)
    if interval == "1d":
        return value.replace(hour=0, minute=0, second=0, microsecond=0)
    if interval == "1w":
        day = value.replace(hour=0, minute=0, second=0, microsecond=0)
        return day - timedelta(days=day.weekday())
    if interval == "1M":
        return value.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if interval == "1y":
        return value.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    raise ValueError(f"unsupported rollup interval: {interval}")


def _bucket_end(start: datetime, interval: str) -> datetime:
    start = start.astimezone(timezone.utc)
    if interval == "15m":
        return start + timedelta(minutes=15)
    if interval == "1h":
        return start + timedelta(hours=1)
    if interval == "4h":
        return start + timedelta(hours=4)
    if interval == "1d":
        return start + timedelta(days=1)
    if interval == "1w":
        return start + timedelta(days=7)
    if interval == "1M":
        year = start.year + (1 if start.month == 12 else 0)
        month = 1 if start.month == 12 else start.month + 1
        return start.replace(year=year, month=month)
    if interval == "1y":
        return start.replace(year=start.year + 1)
    raise ValueError(f"unsupported rollup interval: {interval}")


def _validation(message: str) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_ERROR, 400, message)