"""Round 21 marketdata scenarios: expectation-first read-only replay.

This module encodes the EXPECTED responses for the three GET mappings AND the
web-client consumption chain, all replayed on BOTH backends:

    GET /api/v1/marketdata/instruments            (Java + Python)
    GET /api/v1/marketdata/instruments/{id}       (Java + Python)
    GET /api/v1/marketdata/candles                (Java + Python, new in 021)
    CLIENT markets/api.ts search->detail->candles (Java + Python, new in 021)

BEFORE any request is made. Expectations are derived from the fixed SQL seed
constants below and from the Java sources (InstrumentController,
InstrumentService, InstrumentRepository.search, CandleController,
CandleService, CandleRepository, LatestCandleLookup, MoneyFormats, Intervals)
and the project test ``InstrumentCandleApiTest``:

- money strings: ``BigDecimal.stripTrailingZeros().toPlainString()``
- changePct: ``(close - open) * 100 / open`` rounded to 4 decimals HALF_UP,
  then money-formatted (``null`` when open is 0)
- instants: ISO-8601 with the fraction in groups of three digits, trailing
  zero-groups removed (Jackson ``ISO_INSTANT``)
- search: ``status <> 'DELISTED'``, ``ORDER BY symbol ASC``, q matches
  symbol/name/instrumentId case-insensitively, categoryId via EXISTS
- paging: page clamped to >= 0, size clamped to 1..200
- candles: ``to`` is strict (<), ``from``+``to`` are inclusive, limit takes
  the NEWEST ``limit`` bars and returns them ascending, default limit 300

The driver executes one scenario per backend. ``ctx`` is the shared
``baseline_common.ScenarioContext``; the driver additionally sets
``ctx.access_token`` (real token, memory only), ``ctx.bearer_alias``,
``ctx.skipped_steps`` (drop-step faults) and ``ctx.response_hooks``
(monkeypatch-style response transforms for reverse-items / mutate-value
faults) before calling :func:`run`.

Every step records: request, status, media type, the COMPLETE normalized
response body, an independent-connection SQL snapshot (row counts + md5
content digests of instruments / categories / instrument_categories / candles
plus targeted related rows) and the candle_updated notification delta.
Read-only is asserted at every step: the four-table snapshot must be
identical before and after the request and the notification delta must be 0.
"""

from __future__ import annotations

import copy
import json
import hashlib
import re
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, localcontext

MAPPING_LIST = "GET /api/v1/marketdata/instruments"
MAPPING_DETAIL = "GET /api/v1/marketdata/instruments/{instrumentId}"
MAPPING_CANDLES = "GET /api/v1/marketdata/candles"

MAPPINGS = (MAPPING_LIST, MAPPING_DETAIL, MAPPING_CANDLES)

LIST_STEPS = [
    "li01", "li02", "li03", "li04", "li05", "li06", "li07", "li08", "li09",
    "li10", "li11", "li12", "li13", "li14", "li15", "li16", "li17",
]
DETAIL_STEPS = ["de01", "de02", "de03", "de04", "de05"]
CANDLE_STEPS = ["ca01", "ca02", "ca03", "ca04", "ca05", "ca06", "ca07",
                "ca08", "ca09"]

# Round 21: the web client consumption chain (search -> detail -> candles)
# executed by the REAL apps/web module bundle. Each step is one exported
# function of apps/web/src/features/markets/api.ts driven through
# shared/http apiFetch with a runtime-bound token (see client/entry.mjs).
MAPPING_CLIENT = "CLIENT apps/web/src/features/markets/api.ts"
CLIENT_STEPS = ["cl01", "cl02", "cl03"]

REQUIRED_STEPS = {
    MAPPING_LIST: list(LIST_STEPS),
    MAPPING_DETAIL: list(DETAIL_STEPS),
    MAPPING_CANDLES: list(CANDLE_STEPS),
    MAPPING_CLIENT: list(CLIENT_STEPS),
}

# Round 21: the candles GET is REQUIRED on BOTH backends; every declared
# step (including the client chain) is a two-end zero-diff step.
BACKEND_PLAN = {
    "clone-java": (MAPPING_LIST, MAPPING_DETAIL, MAPPING_CANDLES, MAPPING_CLIENT),
    "clone-python": (MAPPING_LIST, MAPPING_DETAIL, MAPPING_CANDLES, MAPPING_CLIENT),
}

# Every declared step runs on BOTH backends with identical inputs.
TWO_END_STEPS = (set(LIST_STEPS) | set(DETAIL_STEPS) | set(CANDLE_STEPS)
                 | set(CLIENT_STEPS))

# Server-side mappings only: run() executes these; the client mapping is
# executed by the driver via the bundled web client (client/entry.mjs).
SERVER_MAPPINGS = (MAPPING_LIST, MAPPING_DETAIL, MAPPING_CANDLES)

# --------------------------------------------------------------------------
# Fixed seed constants (SQL-seeded into the base DB before cloning; every
# timestamp/decimal is literal so runs and cross-backend comparisons are
# deterministic).
# --------------------------------------------------------------------------

SEED_FIXED_TS = "2026-05-31T00:00:00Z"          # instruments/categories rows
SEED_CANDLE_CREATED = "2026-06-05T11:00:00Z"    # candles.created_at
SEED_CATEGORY = {
    "category_id": "SYS:CRYPTO:pir20-major",
    "scope": "SYSTEM",
    "asset_class": "CRYPTO",
    "name": "Pir20 Majors",
    "slug": "pir20-major",
}

BTC_ID = "BINANCE:SPOT:BTCUSDT"
ZEC_ID = "BINANCE:SPOT:ZECUSDT"
AAA_ID = "BINANCE:SPOT:AAAUSDT"
DEAD_ID = "BINANCE:SPOT:DEADUSDT"
CN_ID = "CN:SPOT:600000.SH"

# (open_time, open, high, low, close, volume, as_of) — all literals.
BTC_BARS = [
    ("2026-06-01T00:00:00Z", "100.10", "106.20", "99.0005", "105.50",
     "1234.5000", "2026-06-01T10:45:00.123456Z"),
    ("2026-06-02T00:00:00Z", "105.50", "107.25", "104.10", "106.75",
     "2000.1250", "2026-06-02T10:45:00.123456Z"),
    ("2026-06-03T00:00:00Z", "106.75", "108.50", "105.25", "107.80",
     "987.6543", "2026-06-03T10:45:00.123456Z"),
    ("2026-06-04T00:00:00Z", "107.80", "109.90", "106.30", "108.95",
     "3210.9876", "2026-06-04T10:45:00.123456Z"),
    ("2026-06-05T00:00:00Z", "108.95", "110.40", "108.05", "109.35",
     "4500.0001", "2026-06-05T10:45:00.123456Z"),
]
DEAD_BARS = [
    ("2026-06-01T00:00:00Z", "10.00", "11.00", "9.50", "10.50",
     "100.0000", "2026-06-01T15:00:00.500000Z"),
    ("2026-06-02T00:00:00Z", "10.50", "12.00", "10.20", "11.75",
     "150.2500", "2026-06-02T15:00:00.500000Z"),
]
CN_BARS = [
    ("2026-06-04T00:00:00Z", "12.3400", "12.9000", "12.1000", "12.7800",
     "88400.0000", "2026-06-04T07:00:00.000012Z"),
    ("2026-06-05T00:00:00Z", "12.7800", "13.0500", "12.5000", "12.9500",
     "76100.0000", "2026-06-05T07:00:00.000012Z"),
]
# AAA bulk series: 305 daily bars proving the default limit of 300.
AAA_BAR_COUNT = 305
AAA_BASE_DAY = "2026-01-01T00:00:00Z"
AAA_AS_OF = "2026-10-31T12:00:00.654321Z"

SEED_INSTRUMENTS = [
    # Insertion order is deliberately NOT the symbol order (ZEC before BTC
    # before AAA) so ORDER BY symbol ASC is observable in the responses.
    {"instrument_id": ZEC_ID, "asset_class": "CRYPTO", "venue": "BINANCE",
     "symbol": "ZECUSDT", "name": "Zcash Pir20", "base_currency": "ZEC",
     "quote_currency": "USDT", "product_type": "SPOT", "status": "ACTIVE"},
    {"instrument_id": BTC_ID, "asset_class": "CRYPTO", "venue": "BINANCE",
     "symbol": "BTCUSDT", "name": "Bitcoin Pir20", "base_currency": "BTC",
     "quote_currency": "USDT", "product_type": "SPOT", "status": "ACTIVE"},
    {"instrument_id": AAA_ID, "asset_class": "CRYPTO", "venue": "BINANCE",
     "symbol": "AAAUSDT", "name": "AlphaAAA Pir20", "base_currency": "AAA",
     "quote_currency": "USDT", "product_type": "SPOT", "status": "ACTIVE"},
    {"instrument_id": DEAD_ID, "asset_class": "CRYPTO", "venue": "BINANCE",
     "symbol": "DEADUSDT", "name": "Delisted Pir20", "base_currency": "DEAD",
     "quote_currency": "USDT", "product_type": "SPOT", "status": "DELISTED"},
    {"instrument_id": CN_ID, "asset_class": "CN_STOCK", "venue": "CN",
     "symbol": "600000.SH", "name": "Pudong Pir20", "base_currency": "CNY",
     "quote_currency": "CNY", "product_type": "SPOT", "status": "ACTIVE"},
]

SEED_CANDLE_TOTAL = (len(BTC_BARS) + len(DEAD_BARS) + len(CN_BARS)
                     + AAA_BAR_COUNT)
SEED_EXPECTED_COUNTS = {
    "instruments": len(SEED_INSTRUMENTS),
    "categories": 1,
    "instrument_categories": 1,
    "candles": SEED_CANDLE_TOTAL,
}

INTERVAL_ERROR_MESSAGE = ("interval must be one of 5m, 15m, 1h, 4h, 1d, "
                          "1w, 1M, 1y")

# Java default-error timestamp shape (F1a, expectation-first):
# Spring Boot 4.1.0 DefaultErrorAttributes stores java.util.Date (javap of the
# copy bundled in the baseline jar's BOOT-INF/lib/spring-boot-webmvc-4.1.0.jar:
# `new java.util.Date()`), and Jackson renders java.util.Date with
# WRITE_DATES_AS_TIMESTAMPS disabled via StdDateFormat: ALWAYS exactly 3
# millisecond digits + 'Z' (UTC); 0/3/6/9-digit rendering is the Instant rule,
# not the Date rule. Measured raw values in both official runs
# (run-20261127T092343Z-4ebe00: .067Z/.164Z; run-20261127T094602Z-964ca8:
# .864Z/.958Z) agree with this rule.
JAVA_TS_SHAPE = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$"
JAVA_TS_SHAPE_RE = re.compile(JAVA_TS_SHAPE)

# --------------------------------------------------------------------------
# Pure Java-mirroring formatters (the expectation language; no I/O).
# --------------------------------------------------------------------------

_TEN = Decimal(10)


def jmoney(value: Decimal | str) -> str:
    """BigDecimal.stripTrailingZeros().toPlainString()."""
    decimal = value if isinstance(value, Decimal) else Decimal(str(value))
    if decimal == 0:
        return "0"
    text = format(decimal, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def jpct(open_value: Decimal | str, close_value: Decimal | str) -> str | None:
    """Java InstrumentService.computeChangePct, then MoneyFormats.toPlain."""
    opened = open_value if isinstance(open_value, Decimal) else Decimal(open_value)
    closed = close_value if isinstance(close_value, Decimal) else Decimal(close_value)
    if opened == 0:
        return None
    with localcontext() as context:
        context.prec = 100
        pct = ((closed - opened) * Decimal(100) / opened).quantize(
            Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return jmoney(pct)


def jiso(instant_text: str) -> str:
    """Jackson ISO_INSTANT rendering of a fixed UTC instant literal.

    Fraction digits in groups of three, trailing zero groups removed; a zero
    fraction is omitted entirely."""
    if "." not in instant_text:
        return instant_text
    head, tail = instant_text.split(".")
    fraction = (tail.rstrip("Z") + "000000000")[:9]
    if int(fraction) == 0:
        return head + "Z"
    if fraction.endswith("000000"):
        return f"{head}.{fraction[:3]}Z"
    if fraction.endswith("000"):
        return f"{head}.{fraction[:6]}Z"
    return f"{head}.{fraction}Z"


# Import-time self-checks: the expectation language must agree with the fixed
# literals before any measurement happens.
assert jmoney(Decimal("1234.5000")) == "1234.5"
assert jmoney(Decimal("4500.0001")) == "4500.0001"
assert jmoney(Decimal("76100.0000")) == "76100"
assert jpct("108.95", "109.35") == "0.3671"
assert jpct("0", "100") is None
assert jiso("2026-06-02T15:00:00.500000Z") == "2026-06-02T15:00:00.500Z"
assert jiso("2026-06-05T10:45:00.123456Z") == "2026-06-05T10:45:00.123456Z"
assert jiso("2026-06-05T07:00:00.000012Z") == "2026-06-05T07:00:00.000012Z"
assert jiso("2026-06-01T00:00:00Z") == "2026-06-01T00:00:00Z"

# --------------------------------------------------------------------------
# Expected documents, built once at import (BEFORE any request is possible).
# --------------------------------------------------------------------------


def _instrument_head(row: dict) -> dict:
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
    }


def _no_market_fields() -> dict:
    return {"lastPrice": None, "changePct": None, "volume": None,
            "asOf": None, "categories": []}


def _bar_aaa(index: int) -> dict:
    opened = Decimal(50) + Decimal(index) / Decimal(100)
    closed = opened + Decimal(1)
    high = closed
    low = opened
    volume = Decimal(7) + Decimal(index) / Decimal(1000)
    day = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=index)
    open_time = day.strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "instrumentId": AAA_ID,
        "venue": "BINANCE",
        "interval": "1d",
        "openTime": open_time,
        "open": jmoney(opened),
        "high": jmoney(high),
        "low": jmoney(low),
        "close": jmoney(closed),
        "volume": jmoney(volume),
        "source": "CSV_IMPORT",
        "asOf": jiso(AAA_AS_OF),
    }


def _bar_btc(index: int) -> dict:
    open_time, opened, high, low, closed, volume, as_of = BTC_BARS[index]
    return {
        "instrumentId": BTC_ID,
        "venue": "BINANCE",
        "interval": "1d",
        "openTime": open_time,
        "open": jmoney(opened),
        "high": jmoney(high),
        "low": jmoney(low),
        "close": jmoney(closed),
        "volume": jmoney(volume),
        "source": "CSV_IMPORT",
        "asOf": jiso(as_of),
    }


def _list_item(row: dict, latest: dict | None) -> dict:
    item = _instrument_head(row)
    if latest is None:
        item.update(_no_market_fields())
        return item
    item.update({
        "lastPrice": latest["lastPrice"],
        "changePct": latest["changePct"],
        "volume": latest["volume"],
        "asOf": latest["asOf"],
        "categories": [],
    })
    return item


def build_expected() -> dict[str, dict]:
    """Full expected (status, body) per step; computed before measurement."""
    by_id = {row["instrument_id"]: row for row in SEED_INSTRUMENTS}
    cat_summary = {
        "categoryId": SEED_CATEGORY["category_id"],
        "scope": SEED_CATEGORY["scope"],
        "assetClass": SEED_CATEGORY["asset_class"],
        "name": SEED_CATEGORY["name"],
        "slug": SEED_CATEGORY["slug"],
    }

    btc_latest = {
        "lastPrice": jmoney(BTC_BARS[-1][4]),
        "changePct": jpct(BTC_BARS[-1][1], BTC_BARS[-1][4]),
        "volume": jmoney(BTC_BARS[-1][5]),
        "asOf": jiso(BTC_BARS[-1][6]),
    }
    aaa_latest = {
        "lastPrice": _bar_aaa(AAA_BAR_COUNT - 1)["close"],
        "changePct": jpct(_bar_aaa(AAA_BAR_COUNT - 1)["open"],
                          _bar_aaa(AAA_BAR_COUNT - 1)["close"]),
        "volume": _bar_aaa(AAA_BAR_COUNT - 1)["volume"],
        "asOf": jiso(AAA_AS_OF),
    }
    dead_latest = {
        "lastPrice": jmoney(DEAD_BARS[-1][4]),
        "changePct": jpct(DEAD_BARS[-1][1], DEAD_BARS[-1][4]),
        "volume": jmoney(DEAD_BARS[-1][5]),
        "asOf": jiso(DEAD_BARS[-1][6]),
    }
    cn_latest = {
        "lastPrice": jmoney(CN_BARS[-1][4]),
        "changePct": jpct(CN_BARS[-1][1], CN_BARS[-1][4]),
        "volume": jmoney(CN_BARS[-1][5]),
        "asOf": jiso(CN_BARS[-1][6]),
    }

    item_zec = _list_item(by_id[ZEC_ID], None)
    item_aaa = _list_item(by_id[AAA_ID], aaa_latest)
    item_btc = _list_item(by_id[BTC_ID], btc_latest)
    item_cn = _list_item(by_id[CN_ID], cn_latest)

    detail_btc = {**_instrument_head(by_id[BTC_ID]), **btc_latest,
                  "categories": [cat_summary]}
    detail_zec = {**_instrument_head(by_id[ZEC_ID]), **_no_market_fields()}
    detail_dead = {**_instrument_head(by_id[DEAD_ID]), **dead_latest,
                   "categories": []}

    crypto_sorted = [item_aaa, item_btc, item_zec]  # symbol ASC

    def list_body(items: list[dict], page: int, size: int, total: int) -> dict:
        return {"items": items, "page": page, "size": size, "total": total}

    expected: dict[str, dict] = {}
    expected["li01"] = {"status": 200, "body": list_body(crypto_sorted, 0, 50, 3)}
    expected["li02"] = {"status": 200, "body": list_body(crypto_sorted, 0, 50, 3)}
    expected["li03"] = {"status": 200, "body": list_body([item_btc], 0, 50, 1)}
    expected["li04"] = {"status": 200, "body": list_body([item_aaa], 0, 50, 1)}
    expected["li05"] = {"status": 200, "body": list_body([item_zec], 0, 50, 1)}
    expected["li06"] = {"status": 200, "body": list_body([item_btc], 0, 50, 1)}
    expected["li07"] = {"status": 200, "body": list_body([item_btc], 0, 50, 1)}
    expected["li08"] = {"status": 200,
                        "body": list_body([item_aaa, item_btc], 0, 2, 3)}
    expected["li09"] = {"status": 200, "body": list_body([item_zec], 1, 2, 3)}
    expected["li10"] = {"status": 200, "body": list_body([], 5, 2, 3)}
    expected["li11"] = {"status": 200, "body": list_body([], 0, 50, 0)}
    expected["li12"] = {"status": 200, "body": list_body([item_cn], 0, 50, 1)}
    expected["li13"] = {"status": 200, "body": list_body([item_aaa], 0, 1, 3)}
    expected["li14"] = {"status": 200, "body": list_body(crypto_sorted, 0, 200, 3)}
    expected["li15"] = {"status": 400,
                        "body": {"timestamp": "<ts>", "status": 400,
                                 "error": "Bad Request",
                                 "path": "/api/v1/marketdata/instruments"}}
    expected["li16"] = {"status": 400,
                        "body": {"timestamp": "<ts>", "status": 400,
                                 "error": "Bad Request",
                                 "path": "/api/v1/marketdata/instruments"}}
    expected["li17"] = {"status": 401,
                        "body": {"code": "UNAUTHORIZED",
                                 "message": "Authentication required"}}

    expected["de01"] = {"status": 200, "body": detail_btc}
    expected["de02"] = {"status": 200, "body": detail_zec}
    expected["de03"] = {"status": 200, "body": detail_dead}
    expected["de04"] = {"status": 404,
                        "body": {"code": "NOT_FOUND",
                                 "message": "Instrument not found"}}
    # de05 (F2): the client's fetchInstrument actually puts
    # encodeURIComponent(instrumentId) on the wire (BINANCE%3ASPOT%3ABTCUSDT);
    # both servers must decode it and answer EXACTLY like de01.
    expected["de05"] = {"status": 200, "body": copy.deepcopy(detail_btc)}

    def candle_body(bars: list[dict]) -> dict:
        return {"items": bars,
                "source": bars[-1]["source"] if bars else None,
                "asOf": bars[-1]["asOf"] if bars else None}

    btc_bars = [_bar_btc(i) for i in range(len(BTC_BARS))]
    expected["ca01"] = {"status": 200, "body": candle_body(btc_bars)}
    expected["ca02"] = {"status": 200, "body": candle_body(btc_bars[-3:])}
    expected["ca03"] = {"status": 200, "body": candle_body(btc_bars[:2])}
    expected["ca04"] = {"status": 200, "body": candle_body(btc_bars[1:4])}
    expected["ca05"] = {"status": 200,
                        "body": {"items": [], "source": None, "asOf": None}}
    expected["ca06"] = {"status": 400,
                        "body": {"code": "VALIDATION_ERROR",
                                 "message": INTERVAL_ERROR_MESSAGE}}
    expected["ca07"] = {"status": 404,
                        "body": {"code": "NOT_FOUND",
                                 "message": "Instrument not found"}}
    aaa_bars_all = [_bar_aaa(i) for i in range(AAA_BAR_COUNT)]
    expected["ca08"] = {"status": 200, "body": candle_body(aaa_bars_all[5:])}
    expected["ca09"] = {"status": 200, "body": candle_body(aaa_bars_all)}
    return expected


EXPECTED = build_expected()

# Step request catalog: step -> (path-with-query, needs_auth_header).
STEP_REQUESTS = {
    "li01": ("/api/v1/marketdata/instruments?assetClass=CRYPTO", True),
    "li02": ("/api/v1/marketdata/instruments?assetClass=CRYPTO&page=0&size=50", True),
    "li03": ("/api/v1/marketdata/instruments?assetClass=CRYPTO&q=Bit", True),
    "li04": ("/api/v1/marketdata/instruments?assetClass=CRYPTO&q=aaa", True),
    "li05": ("/api/v1/marketdata/instruments?assetClass=CRYPTO&q=SPOT:ZEC", True),
    "li06": ("/api/v1/marketdata/instruments?assetClass=CRYPTO"
             "&categoryId=SYS:CRYPTO:pir20-major", True),
    "li07": ("/api/v1/marketdata/instruments?assetClass=CRYPTO&q=binance"
             "&categoryId=SYS:CRYPTO:pir20-major", True),
    "li08": ("/api/v1/marketdata/instruments?assetClass=CRYPTO&page=0&size=2", True),
    "li09": ("/api/v1/marketdata/instruments?assetClass=CRYPTO&page=1&size=2", True),
    "li10": ("/api/v1/marketdata/instruments?assetClass=CRYPTO&page=5&size=2", True),
    "li11": ("/api/v1/marketdata/instruments?assetClass=CRYPTO&q=zzz-nomatch-pir20", True),
    "li12": ("/api/v1/marketdata/instruments?assetClass=CN_STOCK", True),
    "li13": ("/api/v1/marketdata/instruments?assetClass=CRYPTO&page=-3&size=0", True),
    "li14": ("/api/v1/marketdata/instruments?assetClass=CRYPTO&size=500", True),
    "li15": ("/api/v1/marketdata/instruments", True),
    "li16": ("/api/v1/marketdata/instruments?assetClass=FOO", True),
    "li17": ("/api/v1/marketdata/instruments?assetClass=CRYPTO", False),
    "de01": (f"/api/v1/marketdata/instruments/{BTC_ID}", True),
    "de02": (f"/api/v1/marketdata/instruments/{ZEC_ID}", True),
    "de03": (f"/api/v1/marketdata/instruments/{DEAD_ID}", True),
    "de04": ("/api/v1/marketdata/instruments/BINANCE:SPOT:NOPE-PIR20", True),
    # F2: the exact bytes the web client puts on the wire -
    # encodeURIComponent("BINANCE:SPOT:BTCUSDT") encodes ':' to %3A, so
    # fetchInstrument requests /instruments/BINANCE%3ASPOT%3ABTCUSDT.
    "de05": ("/api/v1/marketdata/instruments/BINANCE%3ASPOT%3ABTCUSDT", True),
    "ca01": (f"/api/v1/marketdata/candles?instrumentId={BTC_ID}&interval=1d", True),
    "ca02": (f"/api/v1/marketdata/candles?instrumentId={BTC_ID}&interval=1d&limit=3", True),
    "ca03": (f"/api/v1/marketdata/candles?instrumentId={BTC_ID}&interval=1d"
             "&to=2026-06-03T00:00:00Z", True),
    "ca04": (f"/api/v1/marketdata/candles?instrumentId={BTC_ID}&interval=1d"
             "&from=2026-06-02T00:00:00Z&to=2026-06-04T00:00:00Z", True),
    "ca05": (f"/api/v1/marketdata/candles?instrumentId={ZEC_ID}&interval=1d", True),
    "ca06": (f"/api/v1/marketdata/candles?instrumentId={BTC_ID}&interval=2h", True),
    "ca07": ("/api/v1/marketdata/candles?instrumentId=BINANCE:SPOT:NOPE-PIR20"
             "&interval=1d", True),
    "ca08": (f"/api/v1/marketdata/candles?instrumentId={AAA_ID}&interval=1d", True),
    "ca09": (f"/api/v1/marketdata/candles?instrumentId={AAA_ID}&interval=1d&limit=305", True),
}

STEP_MAPPING = {**{s: MAPPING_LIST for s in LIST_STEPS},
                **{s: MAPPING_DETAIL for s in DETAIL_STEPS},
                **{s: MAPPING_CANDLES for s in CANDLE_STEPS}}

# --------------------------------------------------------------------------
# Round 21 exploratory parameter-binding probes on GET /api/v1/marketdata/
# candles (NOT part of the 31 declared steps, NOT gated, sent once per
# backend while that backend is live). Status + complete body are recorded
# to exploratory-binding.json and the two-end differences are listed there;
# observed differences are recorded, never fixed from this evidence.
# --------------------------------------------------------------------------

EXPLORATORY_BASE = (f"/api/v1/marketdata/candles?instrumentId={BTC_ID}"
                    "&interval=1d")
EXPLORATORY_REQUESTS = [
    ("ex01", "to-unzoned", f"{EXPLORATORY_BASE}&to=2026-06-03T00:00:00"),
    ("ex02", "to-offset-plus0800",
     f"{EXPLORATORY_BASE}&to=2026-06-03T08:00:00%2B08:00"),
    ("ex03", "to-fraction-500ms",
     f"{EXPLORATORY_BASE}&to=2026-06-03T00:00:00.500Z"),
    ("ex04", "to-empty", f"{EXPLORATORY_BASE}&to="),
    ("ex05", "from-only-no-to",
     f"/api/v1/marketdata/candles?instrumentId={BTC_ID}"
     "&interval=1d&from=2026-06-02T00:00:00Z"),
    ("ex06", "limit-0", f"{EXPLORATORY_BASE}&limit=0"),
    ("ex07", "limit-negative-5", f"{EXPLORATORY_BASE}&limit=-5"),
    ("ex08", "limit-2001", f"{EXPLORATORY_BASE}&limit=2001"),
    ("ex09", "interval-uppercase-1D",
     f"/api/v1/marketdata/candles?instrumentId={BTC_ID}&interval=1D"),
    ("ex10", "instrumentId-empty",
     "/api/v1/marketdata/candles?instrumentId=&interval=1d"),
    ("ex11", "to-repeated",
     f"{EXPLORATORY_BASE}&to=2026-06-02T00:00:00Z&to=2026-06-03T00:00:00Z"),
    # ex12-ex18: appended after the instant-binding fix (main-session
    # decision); still exploratory only - differences are recorded, never
    # fixed from them.
    ("ex12", "to-offset-plus0000",
     f"{EXPLORATORY_BASE}&to=2026-06-03T00:00:00%2B00:00"),
    ("ex13", "to-offset-minus0500",
     f"{EXPLORATORY_BASE}&to=2026-06-03T00:00:00-05:00"),
    ("ex14", "to-fraction-9digits",
     f"{EXPLORATORY_BASE}&to=2026-06-03T00:00:00.123456789Z"),
    ("ex15", "to-no-seconds",
     f"{EXPLORATORY_BASE}&to=2026-06-03T00:00Z"),
    ("ex16", "to-lowercase-t-z",
     f"{EXPLORATORY_BASE}&to=2026-06-03t00:00:00z"),
    ("ex17", "from-empty", f"{EXPLORATORY_BASE}&from="),
    ("ex18", "to-leading-space",
     f"{EXPLORATORY_BASE}&to=%202026-06-03T00:00:00Z"),
]

# --------------------------------------------------------------------------
# SQL snapshots (independent connections; GUC-independent formatting).
# --------------------------------------------------------------------------

_DIGEST_SQL = {
    "instruments": """
        SELECT count(*), coalesce(md5(string_agg(line, E'\\n' ORDER BY id)), 'empty')
        FROM (SELECT id, concat_ws(';', id, instrument_id, asset_class, venue,
               symbol, name, coalesce(base_currency,''), coalesce(quote_currency,''),
               product_type, status,
               to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US'),
               to_char(updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US')) AS line
              FROM instruments) t""",
    "categories": """
        SELECT count(*), coalesce(md5(string_agg(line, E'\\n' ORDER BY id)), 'empty')
        FROM (SELECT id, concat_ws(';', id, category_id, scope, asset_class,
               coalesce(owner_user_id::text,''), name, slug, description,
               sort_order::text,
               to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US'),
               to_char(updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US')) AS line
              FROM categories) t""",
    "instrument_categories": """
        SELECT count(*), coalesce(md5(string_agg(line, E'\\n' ORDER BY id)), 'empty')
        FROM (SELECT id, concat_ws(';', id, category_id, instrument_id, source,
               to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US')) AS line
              FROM instrument_categories) t""",
    "candles": """
        SELECT count(*), coalesce(md5(string_agg(line, E'\\n' ORDER BY id)), 'empty')
        FROM (SELECT id, concat_ws(';', id, instrument_id, venue, interval,
               to_char(open_time AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US'),
               open::text, high::text, low::text, close::text, volume::text,
               source,
               to_char(as_of AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US'),
               to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US')) AS line
              FROM candles) t""",
}

SNAPSHOT_TABLES = ("instruments", "categories", "instrument_categories", "candles")


def table_snapshot_dsn(suite, dsn: str) -> dict:
    counts, digests = {}, {}
    for table in SNAPSHOT_TABLES:
        count, digest = suite.query(dsn, _DIGEST_SQL[table])[0]
        counts[table] = int(count)
        digests[table] = str(digest)
    return {"counts": counts, "digests": digests}


def table_snapshot(ctx) -> dict:
    return table_snapshot_dsn(ctx.suite, ctx.dsn)


def _fetch_instruments(ctx, instrument_ids: list[str]) -> list[list]:
    if not instrument_ids:
        return []
    placeholders = ", ".join(["%s"] * len(instrument_ids))
    return ctx.suite.query(
        ctx.dsn,
        "SELECT instrument_id, asset_class, venue, symbol, name, base_currency,"
        " quote_currency, product_type, status,"
        " to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US'),"
        " to_char(updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US')"
        f" FROM instruments WHERE instrument_id IN ({placeholders})"
        " ORDER BY instrument_id",
        tuple(instrument_ids),
    )


def _fetch_memberships(ctx) -> list[list]:
    return ctx.suite.query(
        ctx.dsn,
        "SELECT category_id, instrument_id, source,"
        " to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US')"
        " FROM instrument_categories ORDER BY category_id, instrument_id")


def _fetch_categories(ctx) -> list[list]:
    return ctx.suite.query(
        ctx.dsn,
        "SELECT category_id, scope, asset_class, coalesce(owner_user_id::text,''),"
        " name, slug, description, sort_order"
        " FROM categories ORDER BY category_id")


def _fetch_candles(ctx, instrument_id: str) -> list[list]:
    return ctx.suite.query(
        ctx.dsn,
        "SELECT instrument_id, venue, interval,"
        " to_char(open_time AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US'),"
        " open::text, high::text, low::text, close::text, volume::text,"
        " source, to_char(as_of AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US')"
        " FROM candles WHERE instrument_id = %s AND interval = '1d'"
        " ORDER BY open_time",
        (instrument_id,),
    )


RELATED_FETCHERS = {
    "li01": lambda ctx: {"instruments": _fetch_instruments(ctx, [ZEC_ID, BTC_ID, AAA_ID]),
                         "categories": _fetch_categories(ctx),
                         "instrument_categories": _fetch_memberships(ctx)},
    "li06": lambda ctx: {"instrument_categories": _fetch_memberships(ctx)},
    "li07": lambda ctx: {"instrument_categories": _fetch_memberships(ctx)},
    "li12": lambda ctx: {"instruments": _fetch_instruments(ctx, [CN_ID])},
    "li13": lambda ctx: {"instruments": _fetch_instruments(ctx, [AAA_ID])},
    "de01": lambda ctx: {"instruments": _fetch_instruments(ctx, [BTC_ID]),
                         "instrument_categories": _fetch_memberships(ctx),
                         "categories": _fetch_categories(ctx),
                         "candles_1d": _fetch_candles(ctx, BTC_ID)},
    "de05": lambda ctx: {"instruments": _fetch_instruments(ctx, [BTC_ID]),
                         "instrument_categories": _fetch_memberships(ctx),
                         "categories": _fetch_categories(ctx),
                         "candles_1d": _fetch_candles(ctx, BTC_ID)},
    "de02": lambda ctx: {"instruments": _fetch_instruments(ctx, [ZEC_ID]),
                         "candles_1d": _fetch_candles(ctx, ZEC_ID)},
    "de03": lambda ctx: {"instruments": _fetch_instruments(ctx, [DEAD_ID]),
                         "candles_1d": _fetch_candles(ctx, DEAD_ID)},
    "ca01": lambda ctx: {"candles_1d": _fetch_candles(ctx, BTC_ID)},
    "ca02": lambda ctx: {"candles_1d": _fetch_candles(ctx, BTC_ID)},
    "ca03": lambda ctx: {"candles_1d": _fetch_candles(ctx, BTC_ID)},
    "ca04": lambda ctx: {"candles_1d": _fetch_candles(ctx, BTC_ID)},
    "ca08": lambda ctx: {
        "candles_1d_count": int(ctx.suite.query(
            ctx.dsn,
            "SELECT count(*) FROM candles WHERE instrument_id = %s AND interval='1d'",
            (AAA_ID,))[0][0]),
        "candles_1d_first": _fetch_candles(ctx, AAA_ID)[:1],
        "candles_1d_last": _fetch_candles(ctx, AAA_ID)[-1:],
    },
    "ca09": lambda ctx: {
        "candles_1d_count": int(ctx.suite.query(
            ctx.dsn,
            "SELECT count(*) FROM candles WHERE instrument_id = %s AND interval='1d'",
            (AAA_ID,))[0][0]),
        "candles_1d_first": _fetch_candles(ctx, AAA_ID)[:1],
        "candles_1d_last": _fetch_candles(ctx, AAA_ID)[-1:],
    },
}


def related_snapshot(ctx, step_id: str) -> dict:
    fetcher = RELATED_FETCHERS.get(step_id)
    if fetcher is None:
        return {}
    return fetcher(ctx)


# --------------------------------------------------------------------------
# Response monkeypatch hooks (fault injection, real transforms applied to the
# real parsed response BEFORE the scenario computes any expectation/actual).
# --------------------------------------------------------------------------


def hook_reverse_items(body):
    if isinstance(body, dict) and isinstance(body.get("items"), list):
        body["items"] = list(reversed(body["items"]))
    return body


def hook_mutate_value(body):
    """Change exactly one monetary string in the response body."""
    for key in ("close", "lastPrice"):
        if isinstance(body, dict) and isinstance(body.get(key), str):
            value = body[key]
            body[key] = value[:-1] + ("9" if value[-1] != "9" else "8")
            return body
        items = body.get("items") if isinstance(body, dict) else None
        if items and isinstance(items[0], dict) and isinstance(items[0].get(key), str):
            value = items[0][key]
            items[0][key] = value[:-1] + ("9" if value[-1] != "9" else "8")
            return body
    return body


def hook_regress_ts_format(body):
    """F1a fault: rewrite a default-error timestamp to the OLD (+00:00) shape,
    simulating the pre-F1b Python behavior. The timestamp-shape assertion and
    (via raw-preservation) the cross-backend/reference comparison must both
    reject this."""
    if isinstance(body, dict) and isinstance(body.get("timestamp"), str):
        body["timestamp"] = body["timestamp"].replace("Z", "+00:00")
    return body


HOOKS = {"reverse-items": hook_reverse_items, "mutate-value": hook_mutate_value,
         "regress-ts-format": hook_regress_ts_format}


# --------------------------------------------------------------------------
# Step runner
# --------------------------------------------------------------------------


def _summary_of(body, expected):
    """Lean assertion payload for the 300/305-bar steps (full docs stay in
    the step record and expectations.json)."""
    items = body.get("items") if isinstance(body, dict) else None
    exp_items = expected.get("items") if isinstance(expected, dict) else None
    return {
        "expect": {"count": len(exp_items or []),
                   "first_openTime": (exp_items[0]["openTime"] if exp_items else None),
                   "last": (exp_items[-1] if exp_items else None)},
        "actual": {"count": len(items or []),
                   "first_openTime": (items[0]["openTime"] if items else None),
                   "last": (items[-1] if items else None)},
    }


def execute_step(ctx, step_id: str) -> None:
    import httpx

    from baseline_common import check_content_type, finish_step

    mapping = STEP_MAPPING[step_id]
    path, needs_auth = STEP_REQUESTS[step_id]
    spec = EXPECTED[step_id]

    before_snapshot = table_snapshot(ctx)
    before_notifications = ctx.notifications_before()

    headers = {}
    if needs_auth:
        headers["Authorization"] = f"Bearer {ctx.access_token}"
    response = httpx.get(f"http://127.0.0.1:{ctx.port}{path}",
                         headers=headers, timeout=30)
    body = response.json()
    hook = getattr(ctx, "response_hooks", {}).get(step_id)
    if hook is not None:
        body = hook(body)
    delta = len(ctx.listener.payloads) - before_notifications
    after_snapshot = table_snapshot(ctx)
    related = related_snapshot(ctx, step_id)

    expected_status = spec["status"]
    ctx.asserter.check(step_id, mapping, "http", expected_status,
                       response.status_code,
                       response.status_code == expected_status)

    # The body assertion and the recorded step both use the SAME normalized
    # document: dynamic timestamps are normalized here (shape-gated, see
    # below) and finish_step is told ts_bounds=None so it does NOT
    # re-normalize - what we record is exactly what the assertions and the
    # cross-backend/reference comparisons see.
    response_doc = {"status": response.status_code,
                    "contentType": response.headers.get("content-type"),
                    "body": body}
    normalized_response = ctx.normalizer.normalize(
        response_doc, ts_bounds=getattr(ctx, "ts_bounds", None))
    normalized_body = normalized_response["body"]

    # F1a: the dynamic default-error timestamp SHAPE is part of the contract.
    # Java: DefaultErrorAttributes stores java.util.Date, Jackson renders it
    # as exactly 3 millisecond digits + 'Z'. Assert the RAW shape before
    # normalization; when the shape deviates, keep the RAW value in the
    # RECORDED body so cross-backend and reference comparisons can never
    # treat differently-shaped timestamps as equal.
    raw_timestamp = body.get("timestamp") if isinstance(body, dict) else None
    if isinstance(expected_body := spec["body"], dict) \
            and expected_body.get("timestamp") == "<ts>":
        shape_ok = bool(isinstance(raw_timestamp, str)
                        and JAVA_TS_SHAPE_RE.match(raw_timestamp))
        ctx.asserter.check(
            step_id, mapping, "timestamp-shape",
            {"pattern": JAVA_TS_SHAPE,
             "matches": True,
             "basis": "DefaultErrorAttributes stores java.util.Date (javap of "
                      "spring-boot-webmvc-4.1.0.jar bundled in the baseline "
                      "jar); Jackson renders Date as 3ms digits + Z; measured "
                      ".067Z/.164Z and .864Z/.958Z in the official runs"},
            {"timestamp": raw_timestamp, "matches": shape_ok},
            shape_ok)
        if isinstance(raw_timestamp, str) and not shape_ok:
            normalized_body = dict(normalized_body)
            normalized_body["timestamp"] = raw_timestamp
            normalized_response = {**normalized_response, "body": normalized_body}

    expected_body = spec["body"]
    body_matches = _normalize_cmp(normalized_body, expected_body)
    summary = (_summary_of(normalized_body, expected_body)
               if step_id in ("ca08", "ca09")
               else {"expect": expected_body, "actual": normalized_body})
    ctx.asserter.check(step_id, mapping, "body", summary["expect"],
                       summary["actual"], body_matches)

    if step_id == "li01":
        symbols = [item.get("symbol") for item in body.get("items", [])]
        expected_symbols = [item["symbol"] for item in expected_body["items"]]
        ctx.asserter.check(step_id, mapping, "order",
                           expected_symbols, symbols, symbols == expected_symbols)
    if step_id == "ca01":
        open_times = [item.get("openTime") for item in body.get("items", [])]
        ascending = all(a < b for a, b in zip(open_times, open_times[1:]))
        ctx.asserter.check(step_id, mapping, "order",
                           {"ascending": True, "count": len(expected_body["items"])},
                           {"ascending": ascending, "count": len(open_times)},
                           ascending and len(open_times) == len(expected_body["items"]))
    if step_id == "ca03":
        open_times = [item.get("openTime") for item in body.get("items", [])]
        strict = all(t < "2026-06-03T00:00:00Z" for t in open_times)
        ctx.asserter.check(step_id, mapping, "boundary",
                           {"all_strictly_before_to": True,
                            "open_times": ["2026-06-01T00:00:00Z",
                                           "2026-06-02T00:00:00Z"]},
                           {"all_strictly_before_to": strict,
                            "open_times": open_times},
                           strict and open_times == [
                               "2026-06-01T00:00:00Z", "2026-06-02T00:00:00Z"])
    if step_id == "ca04":
        open_times = [item.get("openTime") for item in body.get("items", [])]
        inclusive = (open_times
                     == ["2026-06-02T00:00:00Z", "2026-06-03T00:00:00Z",
                         "2026-06-04T00:00:00Z"])
        ctx.asserter.check(step_id, mapping, "boundary",
                           {"from_and_to_included":
                            ["2026-06-02T00:00:00Z", "2026-06-03T00:00:00Z",
                             "2026-06-04T00:00:00Z"]},
                           {"open_times": open_times}, inclusive)
    if step_id == "ca08":
        ctx.asserter.check(step_id, mapping, "limit",
                           {"default_limit_300": True},
                           {"items_returned": len(body.get("items", []))},
                           len(body.get("items", [])) == 300)
    if step_id == "ca09":
        ctx.asserter.check(step_id, mapping, "limit",
                           {"limit_305_all_bars": True},
                           {"items_returned": len(body.get("items", []))},
                           len(body.get("items", [])) == 305)

    sql_ok = before_snapshot == after_snapshot
    ctx.asserter.check(step_id, mapping, "sql", before_snapshot, after_snapshot,
                       sql_ok)
    ctx.asserter.check(step_id, mapping, "notification", 0, delta, delta == 0)

    notes = None
    if step_id not in ("ca08", "ca09"):
        # Pre-normalization evidence (e.g. Java renders default-error
        # timestamps with "Z", Python with "+00:00" before the F1b fix).
        notes = {"raw_response_body": body}
    if step_id == "de05":
        # F2 evidence: the actual bytes httpx put on the wire (the encoded
        # instrument id) and the decoded instrument id both ends must see.
        notes = {**notes, "wire_request_url": str(response.request.url),
                 "expected_same_as": "de01"}

    step = finish_step(
        ctx,
        step_id=step_id,
        mapping=mapping,
        request={"method": "GET", "path": path,
                 "headers": ({"Authorization": f"Bearer {getattr(ctx, 'bearer_alias', '<bearer>')}"}
                             if needs_auth else {})},
        http_response=response,
        response=normalized_response,
        ts_bounds=None,
        sql_snapshot={"tables": after_snapshot, "related": related},
        notifications_delta=delta,
        notes=notes,
    )
    # F3: every recorded step carries its backend so mappings[].steps,
    # reference entries and samples are attributable per backend.
    step["backend"] = ctx.clone


def _normalize_cmp(actual, expected) -> bool:
    """Deep equality that tolerates the '<ts>' marker and key order."""
    return json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)


def run(ctx) -> None:
    """Execute this backend's declared SERVER steps in client call order.

    The CLIENT mapping is NOT executed here: the driver drives the real web
    bundle (client/entry.mjs) against the live backend and records those
    steps itself."""
    backend = ctx.clone
    skipped = getattr(ctx, "skipped_steps", set())
    for mapping in BACKEND_PLAN[backend]:
        if mapping == MAPPING_CLIENT:
            continue
        for step_id in REQUIRED_STEPS[mapping]:
            if step_id in skipped:
                continue
            execute_step(ctx, step_id)


def seed_marketdata(suite, dsn: str) -> dict:
    """Insert the fixed market data seed into the base DB; returns the row
    counts + digests recorded into the run record."""
    from decimal import Decimal

    import psycopg

    day = datetime.fromisoformat(SEED_FIXED_TS.replace("Z", "+00:00"))
    candle_created = datetime.fromisoformat(
        SEED_CANDLE_CREATED.replace("Z", "+00:00"))
    with psycopg.connect(dsn, autocommit=True) as conn:
        for row in SEED_INSTRUMENTS:
            conn.execute(
                """
                INSERT INTO instruments (instrument_id, asset_class, venue, symbol,
                    name, base_currency, quote_currency, product_type, status,
                    created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (row["instrument_id"], row["asset_class"], row["venue"],
                 row["symbol"], row["name"], row["base_currency"],
                 row["quote_currency"], row["product_type"], row["status"],
                 day, day),
            )
        conn.execute(
            """
            INSERT INTO categories (category_id, scope, asset_class, owner_user_id,
                name, slug, description, sort_order, created_at, updated_at)
            VALUES (%s, %s, %s, NULL, %s, %s, '', 0, %s, %s)
            """,
            (SEED_CATEGORY["category_id"], SEED_CATEGORY["scope"],
             SEED_CATEGORY["asset_class"], SEED_CATEGORY["name"],
             SEED_CATEGORY["slug"], day, day),
        )
        conn.execute(
            """
            INSERT INTO instrument_categories (category_id, instrument_id, source,
                created_at) VALUES (%s, %s, 'SQL_IMPORT', %s)
            """,
            (SEED_CATEGORY["category_id"], BTC_ID, day),
        )
        rows = []
        for open_time, opened, high, low, closed, volume, as_of in BTC_BARS:
            rows.append((BTC_ID, "BINANCE", "1d", _instant(open_time),
                         Decimal(opened), Decimal(high), Decimal(low),
                         Decimal(closed), Decimal(volume), "CSV_IMPORT",
                         _instant(as_of)))
        for open_time, opened, high, low, closed, volume, as_of in DEAD_BARS:
            rows.append((DEAD_ID, "BINANCE", "1d", _instant(open_time),
                         Decimal(opened), Decimal(high), Decimal(low),
                         Decimal(closed), Decimal(volume), "CSV_IMPORT",
                         _instant(as_of)))
        for open_time, opened, high, low, closed, volume, as_of in CN_BARS:
            rows.append((CN_ID, "CN", "1d", _instant(open_time),
                         Decimal(opened), Decimal(high), Decimal(low),
                         Decimal(closed), Decimal(volume), "CSV_IMPORT",
                         _instant(as_of)))
        base_day = datetime(2026, 1, 1, tzinfo=timezone.utc)
        aaa_as_of = datetime.fromisoformat(AAA_AS_OF.replace("Z", "+00:00"))
        for index in range(AAA_BAR_COUNT):
            opened = Decimal(50) + Decimal(index) / Decimal(100)
            closed = opened + Decimal(1)
            volume = Decimal(7) + Decimal(index) / Decimal(1000)
            rows.append((AAA_ID, "BINANCE", "1d",
                         base_day + timedelta(days=index),
                         opened, closed, opened, closed, volume,
                         "CSV_IMPORT", aaa_as_of))
        for row in rows:
            conn.execute(
                """
                INSERT INTO candles (instrument_id, venue, interval, open_time,
                    open, high, low, close, volume, source, as_of, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (*row, candle_created),
            )

    digest_counts = {}
    digests = {}
    for table, sql in _DIGEST_SQL.items():
        count, digest = suite.query(dsn, sql)[0]
        digest_counts[table] = int(count)
        digests[table] = str(digest)
    snapshot = {"counts": digest_counts, "digests": digests}
    if digest_counts != SEED_EXPECTED_COUNTS:
        raise RuntimeError(
            f"market data seed row counts wrong: {digest_counts} "
            f"!= {SEED_EXPECTED_COUNTS}")
    return snapshot


def _instant(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def content_digest(snapshot: dict) -> str:
    return hashlib.sha256(
        json.dumps(snapshot, sort_keys=True).encode("utf-8")).hexdigest()
