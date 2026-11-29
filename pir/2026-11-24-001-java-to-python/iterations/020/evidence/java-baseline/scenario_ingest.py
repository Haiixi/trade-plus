"""Marketdata ingest scenario: the two crypto POST endpoints and the legacy
Binance Futures GET/POST pair, replayed against one clone.

Covers the empty-state query, closed-candle write + read-back, idempotent
resend, applicable auth/validation rejections, failed-batch rollback, the
legacy GET contract-shape behavior (Map.copyOf order recorded, stable within
one process, compared by symbol across clones) and the legacy history
interpretation seeded via SQL with fixed business times.

Round 19: the raw ordered item array is the PRIMARY record for every
checkpoint query; the by-symbol dict is only a derived view built after
checking symbol uniqueness. Assertions cover the raw entry count, symbol
uniqueness/set and every item's business values, so duplicates, missing or
extra entries and value changes fail. ``REQUIRED_STEPS`` declares the step
IDs each mapping must produce on every clone (the coverage gate).

Round 20 (order contracts read from the Java sources, review finding P1
"generic-order"):

- ``POST /internal/v1/marketdata/crypto/checkpoints`` (m01 empty-state and
  m09 after-write) returns ``items`` in REQUEST order:
  ``CryptoIngestService.checkpoints`` fills a ``LinkedHashMap`` keyed by
  apiSymbol in request order (CryptoIngestService.java:79) and
  ``currentCheckpoints`` iterates ``specs.values()``. Assertions compare the
  raw array ENTRY BY ENTRY against the request; a BTC/ETH swap fails.
- New declared steps prove the response FOLLOWS the input: m33 queries the
  empty clone with ``symbols=["ETHUSDT","BTCUSDT"]`` (after m01, before any
  write), m34 repeats the after-write query in reversed order (after m09).
- The ``checkpoints`` array embedded in the crypto candles response follows
  the FIRST-APPEARANCE order of the request candles (the ``LinkedHashMap``
  built in ``CryptoIngestService.ingest``, CryptoIngestService.java:130);
  asserted on m02.
- ``GET /internal/v1/marketdata/binance-futures/checkpoints`` (m10/m11/m14/
  h02) serves ``Map.copyOf(contracts)`` (BinanceFuturesIngestService.java:235):
  NO cross-JVM order contract. Raw order is still recorded and in-process
  stability across three calls is still asserted (m10), but cross-clone /
  cross-run / reference comparison accepts any legal permutation of the same
  multiset (``order_contract`` / ``ORDER_CONTRACTS`` are consulted by
  ``run_java_baseline.comparable_step``).
"""

from __future__ import annotations

import json
import sys
import time
from datetime import timezone

import httpx
import psycopg

from baseline_common import check_content_type, ensure_runtime_on_path, finish_step

MAPPING_CRYPTO_CHECKPOINTS = "POST /internal/v1/marketdata/crypto/checkpoints"
MAPPING_CRYPTO_CANDLES = "POST /internal/v1/marketdata/crypto/candles"
MAPPING_BF_CHECKPOINTS = "GET /internal/v1/marketdata/binance-futures/checkpoints"
MAPPING_BF_CANDLES = "POST /internal/v1/marketdata/binance-futures/candles"

CHECKPOINT_FIELDS = ["symbol", "instrumentId", "interval", "latestOpenTime",
                     "missingBarsIn72h", "lagSeconds"]
BF_FIELDS = ["symbol", "instrumentId", "interval", "latestOpenTime"]
SYMBOLS = ["BTCUSDT", "ETHUSDT"]
REVERSED_SYMBOLS = ["ETHUSDT", "BTCUSDT"]

# Round 20 declared order contracts (see module docstring for the Java
# source lines). ``order_contract`` is consulted by
# run_java_baseline.comparable_step: request-order arrays are compared in
# their raw order, Map.copyOf arrays accept legal permutations.
ORDER_CONTRACT_REQUEST = "request-order"
ORDER_CONTRACT_NONE = "no-cross-jvm-order-contract"
ORDER_CONTRACTS = {
    MAPPING_CRYPTO_CHECKPOINTS: ORDER_CONTRACT_REQUEST,
    MAPPING_CRYPTO_CANDLES: ORDER_CONTRACT_REQUEST,
    MAPPING_BF_CHECKPOINTS: ORDER_CONTRACT_NONE,
    MAPPING_BF_CANDLES: ORDER_CONTRACT_NONE,
}


def order_contract(mapping: str) -> str:
    """The declared cross-JVM array order contract for one mapping."""
    return ORDER_CONTRACTS.get(mapping, ORDER_CONTRACT_NONE)


# Coverage declaration consumed by run_java_baseline.build_mappings.
# Round 20 adds m33 (empty-state reversed request, before any write) and
# m34 (after-write reversed request) under the crypto checkpoints mapping.
REQUIRED_STEPS = {
    MAPPING_CRYPTO_CHECKPOINTS: ["m01", "m33", "m06", "m09", "m34", "m26", "m27", "m28"],
    MAPPING_CRYPTO_CANDLES: ["m02", "m03", "m04", "m05", "m07", "m08", "m29", "m30"],
    MAPPING_BF_CHECKPOINTS: ["m10", "m11", "m14", "m31", "m32", "h01", "h02"],
    MAPPING_BF_CANDLES: ["m12", "m13", "m15", "m16", "m17", "m18", "m19", "m20",
                         "m21", "m22", "m23", "m24", "m25"],
}


def _load_signing():
    # Round 19: the current checkout's runtime/python goes first on sys.path
    # and the resolved package must live inside this workspace, so a copied
    # venv cannot silently import the sender tree through its editable finder.
    ensure_runtime_on_path()
    from tradepulse_runtime.marketdata_collector.signing import signed_headers

    return signed_headers


signed_headers = _load_signing()


def ingest_snapshot(ctx) -> dict:
    instruments = int(ctx.suite.query(ctx.dsn, "SELECT count(*) FROM instruments")[0][0])
    candles = int(ctx.suite.query(ctx.dsn, "SELECT count(*) FROM candles")[0][0])
    return {"instruments": instruments, "candles": candles,
            "candles_by_interval": ctx.candle_counts_by_interval()}


def signed_request(ctx, method: str, path: str, body: bytes, *, secret: str | None = None,
                   nonce: str | None = None, timestamp: int | None = None,
                   content_type: str | None = "application/json", query: str = "",
                   register_nonce_as: str | None = None):
    headers = signed_headers(
        secret if secret is not None else ctx.ingest_secret,
        method,
        path,
        body,
        timestamp=timestamp,
        nonce=nonce,
    )
    if register_nonce_as:
        ctx.redactor.register(register_nonce_as, headers["X-TradePulse-Nonce"])
    if content_type is not None:
        headers["Content-Type"] = content_type
    url = f"http://127.0.0.1:{ctx.port}{path}{query}"
    started = time.time()
    with httpx.Client(timeout=30) as client:
        response = client.request(method, url, content=body, headers=headers)
    return response, (started, time.time())


def register_business_times(ctx) -> None:
    from baseline_common import iso

    f15 = ctx.aligned - ctx.aligned % 900
    for value, alias in (
        (ctx.aligned - 600, "<open:main>"),
        (ctx.aligned - 300, "<open:hist-okx>"),
        (ctx.aligned - 3300, "<open:hist-eth>"),
        (ctx.aligned - 3600, "<open:hist-eth-old>"),
        (f15, "<open:hist-15m>"),
        (ctx.aligned - 541, "<open:unaligned>"),
        (ctx.aligned, "<open:current>"),
        (ctx.aligned + 300, "<open:future>"),
    ):
        ctx.normalizer.register_value(iso(value), alias)


def lag_bounds_for(bounds, ctx) -> tuple[int, int]:
    low, high = bounds
    anchor = ctx.aligned - 300  # latest open_time + 5m
    return (int(low) - anchor, int(high) - anchor)


def _raw_item_view(items: list) -> dict:
    """Round 19 view over a checkpoint item array: the raw ordered list is the
    primary record (entry count included); the by-symbol dict is derived only
    when symbols are unique."""
    symbols = [item.get("symbol") for item in items]
    duplicates = sorted({symbol for symbol in symbols if symbols.count(symbol) > 1})
    by_symbol = None
    if items and not duplicates:
        by_symbol = {item["symbol"]: item for item in items}
    return {
        "items": items,
        "count": len(items),
        "symbols": symbols,
        "duplicate_symbols": duplicates,
        "items_by_symbol": by_symbol,
        "field_order": list(items[0].keys()) if items else [],
        "order": symbols,
    }


def checkpoint_view(ctx, response, bounds, lag_bounds) -> dict:
    data = response.json()
    items = ctx.normalizer.normalize(data["items"], bounds, lag_bounds)
    return _raw_item_view(items)


def run(ctx) -> None:
    assert_ctx = ctx.asserter
    register_business_times(ctx)
    open_iso = _iso_of(ctx, ctx.aligned - 600)

    crypto_body = json.dumps(
        {"venue": "BINANCE", "productType": "SPOT", "symbols": SYMBOLS},
        separators=(",", ":"),
    ).encode()

    # m01: crypto checkpoints on the empty clone.
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(ctx, "POST",
                                      "/internal/v1/marketdata/crypto/checkpoints",
                                      crypto_body)
    delta = len(ctx.listener.payloads) - before
    view = checkpoint_view(ctx, response, bounds, None)
    assert_ctx.check("m01", MAPPING_CRYPTO_CHECKPOINTS, "http", 200, response.status_code,
                     response.status_code == 200)
    assert_ctx.check("m01", MAPPING_CRYPTO_CHECKPOINTS, "http",
                     {"order": SYMBOLS, "field_order": CHECKPOINT_FIELDS},
                     {"order": view["order"], "field_order": view["field_order"]},
                     view["order"] == SYMBOLS and view["field_order"] == CHECKPOINT_FIELDS)
    assert_ctx.check("m01", MAPPING_CRYPTO_CHECKPOINTS, "normalized-diff",
                     _empty_checkpoint_expect(),
                     _view_rows_actual(view, ("instrumentId", "interval", "latestOpenTime",
                                              "missingBarsIn72h", "lagSeconds")),
                     _empty_checkpoint_assert(view))
    assert_ctx.check("m01", MAPPING_CRYPTO_CHECKPOINTS, "sql",
                     {"instruments": 0, "candles": 0, "candles_by_interval": {}}, counts_before,
                     counts_before == {"instruments": 0, "candles": 0,
                                       "candles_by_interval": {}})
    assert_ctx.check("m01", MAPPING_CRYPTO_CHECKPOINTS, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m01", mapping=MAPPING_CRYPTO_CHECKPOINTS,
                request={"method": "POST", "path": "/internal/v1/marketdata/crypto/checkpoints",
                         "headers": {"Content-Type": "application/json",
                                     "X-TradePulse-Signature": "<ingest-signature>"},
                         "body": json.loads(crypto_body)},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": view},
                notifications_delta=delta)

    # m33 (round 20): the empty-state contract query with the REVERSED
    # request order. The items array must follow THIS request (ETHUSDT
    # first, BTCUSDT second) with each item's empty-state business values.
    reversed_body = json.dumps(
        {"venue": "BINANCE", "productType": "SPOT", "symbols": REVERSED_SYMBOLS},
        separators=(",", ":"),
    ).encode()
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(ctx, "POST",
                                      "/internal/v1/marketdata/crypto/checkpoints",
                                      reversed_body)
    delta = len(ctx.listener.payloads) - before
    view = checkpoint_view(ctx, response, bounds, None)
    snapshot_after = ingest_snapshot(ctx)
    assert_ctx.check("m33", MAPPING_CRYPTO_CHECKPOINTS, "http", 200, response.status_code,
                     response.status_code == 200)
    assert_ctx.check("m33", MAPPING_CRYPTO_CHECKPOINTS, "http",
                     {"request_symbols": REVERSED_SYMBOLS,
                      "items_order": REVERSED_SYMBOLS,
                      "field_order": CHECKPOINT_FIELDS},
                     {"request_symbols": REVERSED_SYMBOLS,
                      "items_order": view["order"],
                      "field_order": view["field_order"]},
                     view["order"] == REVERSED_SYMBOLS
                     and view["field_order"] == CHECKPOINT_FIELDS)
    assert_ctx.check("m33", MAPPING_CRYPTO_CHECKPOINTS, "normalized-diff",
                     {"count": 2, "duplicate_symbols": [],
                      "rows": _request_order_rows(
                          _empty_state_items_in_order(REVERSED_SYMBOLS),
                          CHECKPOINT_EMPTY_FIELDS)},
                     {"count": view["count"], "duplicate_symbols": view["duplicate_symbols"],
                      "rows": _request_order_rows(view["items"], CHECKPOINT_EMPTY_FIELDS)},
                     _request_order_checkpoint_assert(view["items"], REVERSED_SYMBOLS,
                                                      CHECKPOINT_EMPTY_VALUES,
                                                      CHECKPOINT_EMPTY_FIELDS))
    assert_ctx.check("m33", MAPPING_CRYPTO_CHECKPOINTS, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("m33", MAPPING_CRYPTO_CHECKPOINTS, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m33", mapping=MAPPING_CRYPTO_CHECKPOINTS,
                request={"method": "POST", "path": "/internal/v1/marketdata/crypto/checkpoints",
                         "headers": {"Content-Type": "application/json",
                                     "X-TradePulse-Signature": "<ingest-signature>"},
                         "body": json.loads(reversed_body)},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": view},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # m02: write one closed, aligned BTCUSDT SPOT 5m candle.
    candle = {"symbol": "BTCUSDT", "interval": "5m", "openTime": open_iso,
              "open": "100", "high": "105", "low": "95", "close": "101",
              "volume": "12.5", "transport": "REST"}
    write_body = json.dumps({"venue": "BINANCE", "productType": "SPOT",
                             "candles": [candle]}, separators=(",", ":")).encode()
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(ctx, "POST",
                                      "/internal/v1/marketdata/crypto/candles", write_body)
    wait_notify(ctx, open_iso, before)
    delta = len(ctx.listener.payloads) - before
    lag_bounds = lag_bounds_for(bounds, ctx)
    data = response.json()
    norm = ctx.normalizer.normalize(data, bounds, lag_bounds)
    snapshot_after = ingest_snapshot(ctx)
    instrument_rows = ctx.suite.query(
        ctx.dsn,
        "SELECT instrument_id, asset_class, venue, symbol, base_currency,"
        " quote_currency, product_type, status FROM instruments")
    candle_rows = ctx.suite.query(
        ctx.dsn,
        "SELECT instrument_id, venue, interval, open_time, open, high, low, close,"
        " volume, source FROM candles")
    assert_ctx.check("m02", MAPPING_CRYPTO_CANDLES, "http", 200, response.status_code,
                     response.status_code == 200)
    assert_ctx.check("m02", MAPPING_CRYPTO_CANDLES, "http",
                     {"received": 1, "changed": 1, "unchanged": 0},
                     {"received": norm.get("received"), "changed": norm.get("changed"),
                      "unchanged": norm.get("unchanged")},
                     (norm.get("received"), norm.get("changed"), norm.get("unchanged"))
                     == (1, 1, 0))
    assert_ctx.check("m02", MAPPING_CRYPTO_CANDLES, "http",
                     {"candle_request_order": ["BTCUSDT"],
                      "checkpoints_symbols": ["BTCUSDT"],
                      "BTCUSDT": {"latestOpenTime": "<open:main>", "missingBarsIn72h": 863,
                                  "lagSeconds": "<lag>"}},
                     {"candle_request_order": [candle["symbol"]],
                      "checkpoints_symbols": [item["symbol"] for item in norm.get("checkpoints", [])],
                      "BTCUSDT": {key: norm["checkpoints"][0][key]
                                  for key in ("latestOpenTime", "missingBarsIn72h", "lagSeconds")}
                      if norm.get("checkpoints") else None},
                     _after_write_checkpoint_assert(norm.get("checkpoints", []),
                                                    [candle["symbol"]]))
    assert_ctx.check("m02", MAPPING_CRYPTO_CANDLES, "sql",
                     [("BINANCE:SPOT:BTCUSDT", "CRYPTO", "BINANCE", "BTCUSDT", "BTC",
                       "USDT", "SPOT", "ACTIVE")],
                     [tuple(str(cell) for cell in row) for row in instrument_rows],
                     [tuple(str(cell) for cell in row) for row in instrument_rows]
                     == [("BINANCE:SPOT:BTCUSDT", "CRYPTO", "BINANCE", "BTCUSDT", "BTC",
                          "USDT", "SPOT", "ACTIVE")])
    assert_ctx.check("m02", MAPPING_CRYPTO_CANDLES, "sql",
                     [("BINANCE:SPOT:BTCUSDT", "BINANCE", "5m", open_iso,
                       "100", "105", "95", "101", "12.5", "BINANCE_SPOT_REST")],
                     [_sql_row_view(row) for row in candle_rows],
                     [_sql_row_view(row) for row in candle_rows]
                     == [("BINANCE:SPOT:BTCUSDT", "BINANCE", "5m", open_iso,
                          "100", "105", "95", "101", "12.5", "BINANCE_SPOT_REST")])
    assert_ctx.check("m02", MAPPING_CRYPTO_CANDLES, "notification",
                     [{"instrumentId": "BINANCE:SPOT:BTCUSDT", "interval": "5m",
                       "openTime": "<open:main>"}],
                     _new_payloads_normalized(ctx, before),
                     _new_payloads_normalized(ctx, before)
                     == [{"instrumentId": "BINANCE:SPOT:BTCUSDT", "interval": "5m",
                          "openTime": "<open:main>"}])
    assert_ctx.check("m02", MAPPING_CRYPTO_CANDLES, "notification", 1, delta, delta == 1)
    finish_step(ctx, step_id="m02", mapping=MAPPING_CRYPTO_CANDLES,
                request={"method": "POST", "path": "/internal/v1/marketdata/crypto/candles",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"venue": "BINANCE", "productType": "SPOT",
                                  "candles": [{**candle, "openTime": "<open:main>"}]}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # m03: resending the same sample is idempotent.
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(ctx, "POST",
                                      "/internal/v1/marketdata/crypto/candles", write_body)
    delta = len(ctx.listener.payloads) - before
    lag_bounds = lag_bounds_for(bounds, ctx)
    norm = ctx.normalizer.normalize(response.json(), bounds, lag_bounds)
    snapshot_after = ingest_snapshot(ctx)
    assert_ctx.check("m03", MAPPING_CRYPTO_CANDLES, "http",
                     {"received": 1, "changed": 0, "unchanged": 1},
                     {"received": norm.get("received"), "changed": norm.get("changed"),
                      "unchanged": norm.get("unchanged")},
                     (norm.get("received"), norm.get("changed"), norm.get("unchanged"))
                     == (1, 0, 1))
    assert_ctx.check("m03", MAPPING_CRYPTO_CANDLES, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("m03", MAPPING_CRYPTO_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m03", mapping=MAPPING_CRYPTO_CANDLES,
                request={"method": "POST", "path": "/internal/v1/marketdata/crypto/candles",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"venue": "BINANCE", "productType": "SPOT",
                                  "candles": [{**candle, "openTime": "<open:main>"}]}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # m04: wrong signature -> 401 "Invalid ingest credentials".
    before = ctx.notifications_before()
    response, bounds = signed_request(ctx, "POST",
                                      "/internal/v1/marketdata/crypto/candles", write_body,
                                      secret="pir19-wrong-ingest-secret-000")
    delta = len(ctx.listener.payloads) - before
    assert_ctx.check("m04", MAPPING_CRYPTO_CANDLES, "http",
                     [401, "UNAUTHORIZED", "Invalid ingest credentials"],
                     [response.status_code] + list(_error_view(ctx, response).values()),
                     _error_check(ctx, response, 401, "UNAUTHORIZED",
                                  "Invalid ingest credentials"))
    assert_ctx.check("m04", MAPPING_CRYPTO_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m04", mapping=MAPPING_CRYPTO_CANDLES,
                request={"method": "POST", "path": "/internal/v1/marketdata/crypto/candles",
                         "headers": {"Content-Type": "application/json",
                                     "X-TradePulse-Signature": "<wrong-signature>"},
                         "body": json.loads(write_body)},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": _error_norm(ctx, response, bounds)},
                notifications_delta=delta)

    # m05: timestamp one hour old -> 401 expired.
    before = ctx.notifications_before()
    response, bounds = signed_request(ctx, "POST",
                                      "/internal/v1/marketdata/crypto/candles", write_body,
                                      timestamp=int(time.time()) - 3600)
    delta = len(ctx.listener.payloads) - before
    assert_ctx.check("m05", MAPPING_CRYPTO_CANDLES, "http",
                     [401, "UNAUTHORIZED", "Invalid ingest credentials"],
                     _error_actual(ctx, response),
                     _error_check(ctx, response, 401, "UNAUTHORIZED",
                                  "Invalid ingest credentials"))
    assert_ctx.check("m05", MAPPING_CRYPTO_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m05", mapping=MAPPING_CRYPTO_CANDLES,
                request={"method": "POST", "path": "/internal/v1/marketdata/crypto/candles",
                         "headers": {"Content-Type": "application/json",
                                     "X-TradePulse-Timestamp": "<expired-ts>"},
                         "body": json.loads(write_body)},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": _error_norm(ctx, response, bounds)},
                notifications_delta=delta)

    # m06: nonce burned on /crypto/candles must be rejected on /crypto/checkpoints.
    before = ctx.notifications_before()
    first, bounds = signed_request(ctx, "POST", "/internal/v1/marketdata/crypto/candles",
                                   b"{not json", nonce="pir19-shared-nonce-m6")
    ctx.redactor.register("<nonce:m06>", "pir19-shared-nonce-m6")
    delta_first = len(ctx.listener.payloads) - before
    counts_before = ingest_snapshot(ctx)
    second, bounds2 = signed_request(ctx, "POST",
                                     "/internal/v1/marketdata/crypto/checkpoints",
                                     crypto_body, nonce="pir19-shared-nonce-m6")
    delta_second = len(ctx.listener.payloads) - before - delta_first
    snapshot_after = ingest_snapshot(ctx)
    check_content_type(ctx, "m06", MAPPING_CRYPTO_CANDLES, first)
    check_content_type(ctx, "m06", MAPPING_CRYPTO_CHECKPOINTS, second)
    assert_ctx.check("m06", MAPPING_CRYPTO_CANDLES, "http",
                     [400, "VALIDATION_ERROR", "Invalid crypto marketdata JSON"],
                     _error_actual(ctx, first),
                     _error_check(ctx, first, 400, "VALIDATION_ERROR",
                                  "Invalid crypto marketdata JSON"))
    assert_ctx.check("m06", MAPPING_CRYPTO_CHECKPOINTS, "http",
                     [401, "UNAUTHORIZED", "Invalid ingest credentials"],
                     _error_actual(ctx, second),
                     _error_check(ctx, second, 401, "UNAUTHORIZED",
                                  "Invalid ingest credentials"))
    assert_ctx.check("m06", MAPPING_CRYPTO_CHECKPOINTS, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("m06", MAPPING_CRYPTO_CHECKPOINTS, "notification",
                     delta_first + delta_second, 0, delta_first + delta_second == 0)
    finish_step(ctx, step_id="m06", mapping=MAPPING_CRYPTO_CHECKPOINTS,
                request={"method": "POST", "path": "/internal/v1/marketdata/crypto/checkpoints",
                         "headers": {"Content-Type": "application/json",
                                     "X-TradePulse-Nonce": "<nonce:m06>"},
                         "body": json.loads(crypto_body)},
                response={"status": second.status_code,
                          "contentType": second.headers.get("content-type"),
                          "body": _error_norm(ctx, second, bounds2)},
                sql_snapshot=snapshot_after, notifications_delta=delta_second)

    # m07: future (unclosed) candle -> 400 VALIDATION_ERROR.
    future_candle = {**candle, "openTime": _iso_of(ctx, ctx.aligned + 300)}
    future_body = json.dumps({"venue": "BINANCE", "productType": "SPOT",
                              "candles": [future_candle]}, separators=(",", ":")).encode()
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(ctx, "POST",
                                      "/internal/v1/marketdata/crypto/candles", future_body)
    delta = len(ctx.listener.payloads) - before
    snapshot_after = ingest_snapshot(ctx)
    assert_ctx.check("m07", MAPPING_CRYPTO_CANDLES, "http",
                     [400, "VALIDATION_ERROR", "candles[0] is not a closed 5m candle"],
                     _error_actual(ctx, response),
                     _error_check(ctx, response, 400, "VALIDATION_ERROR",
                                  "candles[0] is not a closed 5m candle"))
    assert_ctx.check("m07", MAPPING_CRYPTO_CANDLES, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("m07", MAPPING_CRYPTO_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m07", mapping=MAPPING_CRYPTO_CANDLES,
                request={"method": "POST", "path": "/internal/v1/marketdata/crypto/candles",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"venue": "BINANCE", "productType": "SPOT",
                                  "candles": [{**future_candle,
                                               "openTime": "<open:future>"}]}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": _error_norm(ctx, response, bounds)},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # m08: a batch with one valid and one invalid element must 400 with zero writes.
    mixed_candles = [
        {"symbol": "SOLUSDT", "interval": "5m", "openTime": open_iso,
         "open": "100", "high": "105", "low": "95", "close": "101",
         "volume": "1", "transport": "REST"},
        {**candle, "interval": "15m"},
    ]
    mixed_body = json.dumps({"venue": "BINANCE", "productType": "SPOT",
                             "candles": mixed_candles}, separators=(",", ":")).encode()
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(ctx, "POST",
                                      "/internal/v1/marketdata/crypto/candles", mixed_body)
    delta = len(ctx.listener.payloads) - before
    snapshot_after = ingest_snapshot(ctx)
    assert_ctx.check("m08", MAPPING_CRYPTO_CANDLES, "http",
                     [400, "VALIDATION_ERROR", "candles[1].interval must be 5m"],
                     _error_actual(ctx, response),
                     _error_check(ctx, response, 400, "VALIDATION_ERROR",
                                  "candles[1].interval must be 5m"))
    assert_ctx.check("m08", MAPPING_CRYPTO_CANDLES, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("m08", MAPPING_CRYPTO_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m08", mapping=MAPPING_CRYPTO_CANDLES,
                request={"method": "POST", "path": "/internal/v1/marketdata/crypto/candles",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"venue": "BINANCE", "productType": "SPOT",
                                  "candles": [
                                      {**mixed_candles[0], "openTime": "<open:main>"},
                                      {**candle, "interval": "15m", "openTime": "<open:main>"},
                                  ]}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": _error_norm(ctx, response, bounds)},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # m09: crypto checkpoints after the SPOT write.
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(ctx, "POST",
                                      "/internal/v1/marketdata/crypto/checkpoints",
                                      crypto_body)
    delta = len(ctx.listener.payloads) - before
    lag_bounds = lag_bounds_for(bounds, ctx)
    view = checkpoint_view(ctx, response, bounds, lag_bounds)
    snapshot_after = ingest_snapshot(ctx)
    assert_ctx.check("m09", MAPPING_CRYPTO_CHECKPOINTS, "http",
                     {"request_symbols": SYMBOLS, "items_order": SYMBOLS,
                      "count": 2, "duplicate_symbols": [],
                      "rows": [["BTCUSDT", "<open:main>", 863, "<lag>"],
                               ["ETHUSDT", None, 864, -1]]},
                     {"request_symbols": json.loads(crypto_body)["symbols"],
                      "items_order": view["order"],
                      "count": view["count"],
                      "duplicate_symbols": view["duplicate_symbols"],
                      "rows": _request_order_rows(view["items"],
                                                  CHECKPOINT_AFTER_WRITE_FIELDS)},
                     _pair_checkpoints_after_write(view["items"], crypto_body))
    assert_ctx.check("m09", MAPPING_CRYPTO_CHECKPOINTS, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("m09", MAPPING_CRYPTO_CHECKPOINTS, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m09", mapping=MAPPING_CRYPTO_CHECKPOINTS,
                request={"method": "POST", "path": "/internal/v1/marketdata/crypto/checkpoints",
                         "headers": {"Content-Type": "application/json"},
                         "body": json.loads(crypto_body)},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": view},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # m34 (round 20): the after-write contract query with the REVERSED
    # request order. The items array must follow THIS request (ETHUSDT with
    # its null checkpoint first, BTCUSDT with the written open time second).
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(ctx, "POST",
                                      "/internal/v1/marketdata/crypto/checkpoints",
                                      reversed_body)
    delta = len(ctx.listener.payloads) - before
    lag_bounds = lag_bounds_for(bounds, ctx)
    view = checkpoint_view(ctx, response, bounds, lag_bounds)
    snapshot_after = ingest_snapshot(ctx)
    assert_ctx.check("m34", MAPPING_CRYPTO_CHECKPOINTS, "http", 200, response.status_code,
                     response.status_code == 200)
    assert_ctx.check("m34", MAPPING_CRYPTO_CHECKPOINTS, "http",
                     {"request_symbols": REVERSED_SYMBOLS,
                      "items_order": REVERSED_SYMBOLS},
                     {"request_symbols": REVERSED_SYMBOLS,
                      "items_order": view["order"]},
                     view["order"] == REVERSED_SYMBOLS)
    assert_ctx.check("m34", MAPPING_CRYPTO_CHECKPOINTS, "normalized-diff",
                     {"count": 2, "duplicate_symbols": [],
                      "rows": [["ETHUSDT", None, 864, -1],
                               ["BTCUSDT", "<open:main>", 863, "<lag>"]]},
                     {"count": view["count"], "duplicate_symbols": view["duplicate_symbols"],
                      "rows": _request_order_rows(view["items"],
                                                  CHECKPOINT_AFTER_WRITE_FIELDS)},
                     _request_order_checkpoint_assert(view["items"], REVERSED_SYMBOLS,
                                                      CHECKPOINT_AFTER_WRITE_VALUES,
                                                      CHECKPOINT_AFTER_WRITE_FIELDS))
    assert_ctx.check("m34", MAPPING_CRYPTO_CHECKPOINTS, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("m34", MAPPING_CRYPTO_CHECKPOINTS, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m34", mapping=MAPPING_CRYPTO_CHECKPOINTS,
                request={"method": "POST", "path": "/internal/v1/marketdata/crypto/checkpoints",
                         "headers": {"Content-Type": "application/json"},
                         "body": json.loads(reversed_body)},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": view},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # m10: legacy GET on the clone while the SWAP contracts are still empty.
    # Map.copyOf order is not a cross-JVM contract: record the raw order,
    # assert in-process stability across three calls, compare by symbol.
    raw_orders = []
    responses = []
    bounds_list = []
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    for _ in range(3):
        response, bounds = signed_request(
            ctx, "GET", "/internal/v1/marketdata/binance-futures/checkpoints", b"")
        raw_orders.append([item["symbol"] for item in response.json()["items"]])
        responses.append(response)
        bounds_list.append(bounds)
    delta = len(ctx.listener.payloads) - before
    lag_free_view = _bf_view(ctx, responses[0], bounds_list[0])
    snapshot_after = ingest_snapshot(ctx)
    assert_ctx.check("m10", MAPPING_BF_CHECKPOINTS, "http", 200, responses[0].status_code,
                     responses[0].status_code == 200)
    assert_ctx.check("m10", MAPPING_BF_CHECKPOINTS, "http",
                     {"field_order": BF_FIELDS, "count": 2},
                     {"field_order": lag_free_view["field_order"],
                      "count": lag_free_view["count"]},
                     lag_free_view["field_order"] == BF_FIELDS
                     and lag_free_view["count"] == 2)
    assert_ctx.check("m10", MAPPING_BF_CHECKPOINTS, "normalized-diff",
                     _bf_empty_expect(),
                     _view_rows_actual(lag_free_view, ("instrumentId", "interval",
                                                       "latestOpenTime")),
                     _bf_empty_assert(lag_free_view))
    assert_ctx.check("m10", MAPPING_BF_CHECKPOINTS, "http",
                     {"order_stable_across_calls": True},
                     {"order_stable_across_calls": raw_orders[0] == raw_orders[1] == raw_orders[2]},
                     raw_orders[0] == raw_orders[1] == raw_orders[2])
    assert_ctx.check("m10", MAPPING_BF_CHECKPOINTS, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("m10", MAPPING_BF_CHECKPOINTS, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m10", mapping=MAPPING_BF_CHECKPOINTS,
                request={"method": "GET",
                         "path": "/internal/v1/marketdata/binance-futures/checkpoints",
                         "headers": {"X-TradePulse-Signature": "<ingest-signature>",
                                     "signed-body": "<empty>"}},
                http_response=responses[0],
                response={"status": responses[0].status_code,
                          "contentType": responses[0].headers.get("content-type"),
                          "body": lag_free_view},
                sql_snapshot=snapshot_after, notifications_delta=delta,
                notes={"raw_symbol_order": raw_orders[0], "calls": 3,
                       "order_note": "Map.copyOf iteration order is not a cross-JVM contract;"
                                     " compared by symbol across clones/runs"})

    # m11: the same GET with an independent query string still verifies.
    before = ctx.notifications_before()
    response, bounds = signed_request(
        ctx, "GET", "/internal/v1/marketdata/binance-futures/checkpoints", b"",
        query="?probe=pir19-baseline")
    delta = len(ctx.listener.payloads) - before
    view = _bf_view(ctx, response, bounds)
    assert_ctx.check("m11", MAPPING_BF_CHECKPOINTS, "http", 200, response.status_code,
                     response.status_code == 200)
    assert_ctx.check("m11", MAPPING_BF_CHECKPOINTS, "normalized-diff",
                     _latest_open_expect([["BTCUSDT", None], ["ETHUSDT", None]]),
                     _latest_open_actual(view),
                     _latest_open_assert(view, [["BTCUSDT", None], ["ETHUSDT", None]]))
    assert_ctx.check("m11", MAPPING_BF_CHECKPOINTS, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m11", mapping=MAPPING_BF_CHECKPOINTS,
                request={"method": "GET",
                         "path": "/internal/v1/marketdata/binance-futures/checkpoints"
                                 "?probe=pir19-baseline",
                         "headers": {"X-TradePulse-Signature": "<ingest-signature>",
                                     "signed-target":
                                         "/internal/v1/marketdata/binance-futures/checkpoints",
                                     "signed-body": "<empty>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": view},
                notifications_delta=delta)

    # m12: write one closed, aligned BTCUSDT SWAP 5m candle (legacy POST).
    bf_candle = {"symbol": "BTCUSDT", "interval": "5m", "openTime": open_iso,
                 "open": "100", "high": "105", "low": "95", "close": "101",
                 "volume": "12.5", "transport": "REST"}
    bf_write_body = json.dumps({"candles": [bf_candle]}, separators=(",", ":")).encode()
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(
        ctx, "POST", "/internal/v1/marketdata/binance-futures/candles", bf_write_body)
    wait_notify(ctx, open_iso, before)
    delta = len(ctx.listener.payloads) - before
    lag_bounds = lag_bounds_for(bounds, ctx)
    data = response.json()
    norm = ctx.normalizer.normalize(data, bounds, lag_bounds)
    snapshot_after = ingest_snapshot(ctx)
    instrument_rows = ctx.suite.query(
        ctx.dsn,
        "SELECT instrument_id, asset_class, venue, symbol, name, base_currency,"
        " quote_currency, product_type, status FROM instruments"
        " WHERE instrument_id='BINANCE:SWAP:BTC-USDT'")
    swap_rows = ctx.suite.query(
        ctx.dsn,
        "SELECT instrument_id, venue, interval, open_time, open, high, low, close,"
        " volume, source FROM candles WHERE instrument_id='BINANCE:SWAP:BTC-USDT'")
    assert_ctx.check("m12", MAPPING_BF_CANDLES, "http", 200, response.status_code,
                     response.status_code == 200)
    assert_ctx.check("m12", MAPPING_BF_CANDLES, "http",
                     {"received": 1, "changed": 1, "unchanged": 0},
                     {"received": norm.get("received"), "changed": norm.get("changed"),
                      "unchanged": norm.get("unchanged")},
                     (norm.get("received"), norm.get("changed"), norm.get("unchanged"))
                     == (1, 1, 0))
    assert_ctx.check("m12", MAPPING_BF_CANDLES, "sql",
                     [("BINANCE:SWAP:BTC-USDT", "CRYPTO", "BINANCE", "BTC-USDT",
                       "Bitcoin / USDT Perpetual", "BTC", "USDT", "SWAP", "ACTIVE")],
                     [tuple(str(cell) for cell in row) for row in instrument_rows],
                     [tuple(str(cell) for cell in row) for row in instrument_rows]
                     == [("BINANCE:SWAP:BTC-USDT", "CRYPTO", "BINANCE", "BTC-USDT",
                          "Bitcoin / USDT Perpetual", "BTC", "USDT", "SWAP", "ACTIVE")])
    assert_ctx.check("m12", MAPPING_BF_CANDLES, "sql",
                     [("BINANCE:SWAP:BTC-USDT", "BINANCE", "5m", open_iso,
                       "100", "105", "95", "101", "12.5", "BINANCE_FUTURES_REST")],
                     [_sql_row_view(row) for row in swap_rows],
                     [_sql_row_view(row) for row in swap_rows]
                     == [("BINANCE:SWAP:BTC-USDT", "BINANCE", "5m", open_iso,
                          "100", "105", "95", "101", "12.5", "BINANCE_FUTURES_REST")])
    assert_ctx.check("m12", MAPPING_BF_CANDLES, "notification",
                     [{"instrumentId": "BINANCE:SWAP:BTC-USDT", "interval": "5m",
                       "openTime": "<open:main>"}],
                     _new_payloads_normalized(ctx, before),
                     _new_payloads_normalized(ctx, before)
                     == [{"instrumentId": "BINANCE:SWAP:BTC-USDT", "interval": "5m",
                          "openTime": "<open:main>"}])
    assert_ctx.check("m12", MAPPING_BF_CANDLES, "notification", 1, delta, delta == 1)
    finish_step(ctx, step_id="m12", mapping=MAPPING_BF_CANDLES,
                request={"method": "POST",
                         "path": "/internal/v1/marketdata/binance-futures/candles",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"candles": [{**bf_candle, "openTime": "<open:main>"}]}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm},
                sql_snapshot=snapshot_after, notifications_delta=delta,
                notes={"rollup_rows": snapshot_after["candles_by_interval"]})

    # m13: resending the legacy sample is idempotent and stays silent.
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(
        ctx, "POST", "/internal/v1/marketdata/binance-futures/candles", bf_write_body)
    delta = len(ctx.listener.payloads) - before
    lag_bounds = lag_bounds_for(bounds, ctx)
    norm = ctx.normalizer.normalize(response.json(), bounds, lag_bounds)
    snapshot_after = ingest_snapshot(ctx)
    assert_ctx.check("m13", MAPPING_BF_CANDLES, "http",
                     {"received": 1, "changed": 0, "unchanged": 1},
                     {"received": norm.get("received"), "changed": norm.get("changed"),
                      "unchanged": norm.get("unchanged")},
                     (norm.get("received"), norm.get("changed"), norm.get("unchanged"))
                     == (1, 0, 1))
    assert_ctx.check("m13", MAPPING_BF_CANDLES, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("m13", MAPPING_BF_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m13", mapping=MAPPING_BF_CANDLES,
                request={"method": "POST",
                         "path": "/internal/v1/marketdata/binance-futures/candles",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"candles": [{**bf_candle, "openTime": "<open:main>"}]}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # m14: legacy GET now moves BTC to the written open time; ETH stays null.
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(
        ctx, "GET", "/internal/v1/marketdata/binance-futures/checkpoints", b"")
    delta = len(ctx.listener.payloads) - before
    view = _bf_view(ctx, response, bounds)
    snapshot_after = ingest_snapshot(ctx)
    assert_ctx.check("m14", MAPPING_BF_CHECKPOINTS, "http",
                     _latest_open_expect([["BTCUSDT", "<open:main>"], ["ETHUSDT", None]]),
                     _latest_open_actual(view),
                     _latest_open_assert(view, [["BTCUSDT", "<open:main>"],
                                                ["ETHUSDT", None]]))
    assert_ctx.check("m14", MAPPING_BF_CHECKPOINTS, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("m14", MAPPING_BF_CHECKPOINTS, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m14", mapping=MAPPING_BF_CHECKPOINTS,
                request={"method": "GET",
                         "path": "/internal/v1/marketdata/binance-futures/checkpoints",
                         "headers": {"X-TradePulse-Signature": "<ingest-signature>",
                                     "signed-body": "<empty>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": view},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # m15-m20: legacy POST rejections.
    before = ctx.notifications_before()
    response, bounds = signed_request(
        ctx, "POST", "/internal/v1/marketdata/binance-futures/candles", bf_write_body,
        secret="pir19-wrong-ingest-secret-000")
    delta = len(ctx.listener.payloads) - before
    assert_ctx.check("m15", MAPPING_BF_CANDLES, "http",
                     [401, "UNAUTHORIZED", "Invalid ingest credentials"],
                     _error_actual(ctx, response),
                     _error_check(ctx, response, 401, "UNAUTHORIZED",
                                  "Invalid ingest credentials"))
    assert_ctx.check("m15", MAPPING_BF_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m15", mapping=MAPPING_BF_CANDLES,
                request={"method": "POST",
                         "path": "/internal/v1/marketdata/binance-futures/candles",
                         "headers": {"Content-Type": "application/json",
                                     "X-TradePulse-Signature": "<wrong-signature>"},
                         "body": json.loads(bf_write_body)},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": _error_norm(ctx, response, bounds)},
                notifications_delta=delta)

    before = ctx.notifications_before()
    response, bounds = signed_request(
        ctx, "POST", "/internal/v1/marketdata/binance-futures/candles", bf_write_body,
        timestamp=int(time.time()) - 3600)
    delta = len(ctx.listener.payloads) - before
    assert_ctx.check("m16", MAPPING_BF_CANDLES, "http",
                     [401, "UNAUTHORIZED", "Invalid ingest credentials"],
                     _error_actual(ctx, response),
                     _error_check(ctx, response, 401, "UNAUTHORIZED",
                                  "Invalid ingest credentials"))
    assert_ctx.check("m16", MAPPING_BF_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m16", mapping=MAPPING_BF_CANDLES,
                request={"method": "POST",
                         "path": "/internal/v1/marketdata/binance-futures/candles",
                         "headers": {"Content-Type": "application/json",
                                     "X-TradePulse-Timestamp": "<expired-ts>"},
                         "body": json.loads(bf_write_body)},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": _error_norm(ctx, response, bounds)},
                notifications_delta=delta)

    # m17: nonce reuse across the legacy GET and POST (shared nonce store).
    before = ctx.notifications_before()
    get_response, bounds = signed_request(
        ctx, "GET", "/internal/v1/marketdata/binance-futures/checkpoints", b"",
        nonce="pir19-shared-nonce-m17")
    ctx.redactor.register("<nonce:m17>", "pir19-shared-nonce-m17")
    post_response, bounds_post = signed_request(
        ctx, "POST", "/internal/v1/marketdata/binance-futures/candles", bf_write_body,
        nonce="pir19-shared-nonce-m17")
    delta = len(ctx.listener.payloads) - before
    counts_after = ingest_snapshot(ctx)
    check_content_type(ctx, "m17", MAPPING_BF_CHECKPOINTS, get_response)
    check_content_type(ctx, "m17", MAPPING_BF_CANDLES, post_response)
    assert_ctx.check("m17", MAPPING_BF_CHECKPOINTS, "http", 200, get_response.status_code,
                     get_response.status_code == 200)
    assert_ctx.check("m17", MAPPING_BF_CANDLES, "http",
                     [401, "UNAUTHORIZED", "Invalid ingest credentials"],
                     _error_actual(ctx, post_response),
                     _error_check(ctx, post_response, 401, "UNAUTHORIZED",
                                  "Invalid ingest credentials"))
    assert_ctx.check("m17", MAPPING_BF_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m17", mapping=MAPPING_BF_CANDLES,
                request={"method": "POST",
                         "path": "/internal/v1/marketdata/binance-futures/candles",
                         "headers": {"Content-Type": "application/json",
                                     "X-TradePulse-Nonce": "<nonce:m17>"},
                         "body": json.loads(bf_write_body)},
                response={"status": post_response.status_code,
                          "contentType": post_response.headers.get("content-type"),
                          "body": _error_norm(ctx, post_response, bounds_post)},
                sql_snapshot=counts_after, notifications_delta=delta,
                notes={"reused_nonce_first_use": "GET checkpoints 200"})

    # m18: missing nonce header -> 401.
    before = ctx.notifications_before()
    headers = signed_headers(ctx.ingest_secret, "POST",
                             "/internal/v1/marketdata/binance-futures/candles", bf_write_body)
    del headers["X-TradePulse-Nonce"]
    headers["Content-Type"] = "application/json"
    started = time.time()
    with httpx.Client(timeout=30) as client:
        response = client.post(
            f"http://127.0.0.1:{ctx.port}/internal/v1/marketdata/binance-futures/candles",
            content=bf_write_body, headers=headers)
    bounds = (started, time.time())
    delta = len(ctx.listener.payloads) - before
    assert_ctx.check("m18", MAPPING_BF_CANDLES, "http",
                     [401, "UNAUTHORIZED", "Invalid ingest credentials"],
                     _error_actual(ctx, response),
                     _error_check(ctx, response, 401, "UNAUTHORIZED",
                                  "Invalid ingest credentials"))
    assert_ctx.check("m18", MAPPING_BF_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m18", mapping=MAPPING_BF_CANDLES,
                request={"method": "POST",
                         "path": "/internal/v1/marketdata/binance-futures/candles",
                         "headers": {"Content-Type": "application/json",
                                     "X-TradePulse-Nonce": "<missing>"},
                         "body": json.loads(bf_write_body)},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": _error_norm(ctx, response, bounds)},
                notifications_delta=delta)

    # m19: disallowed symbol, wrong interval, unaligned, unclosed, duplicate.
    def bf_variant(name: str, mutate) -> tuple[bytes, str]:
        candle_variant = mutate(dict(bf_candle))
        return json.dumps({"candles": [candle_variant]}, separators=(",", ":")).encode(), name

    rejection_cases = [
        ("m19", bf_variant("disallowed", lambda c: {**c, "symbol": "XRPUSDT"}),
         "candles[0].symbol is not allowed"),
        ("m20", bf_variant("interval", lambda c: {**c, "interval": "15m"}),
         "candles[0].interval must be 5m"),
        ("m21", bf_variant("unaligned", lambda c: {**c, "openTime": _iso_of(ctx, ctx.aligned - 541)}),
         "candles[0].openTime must be aligned to a UTC 5-minute boundary"),
        ("m22", bf_variant("unclosed", lambda c: {**c, "openTime": _iso_of(ctx, ctx.aligned + 300)}),
         "candles[0] is not a closed 5m candle"),
    ]
    for case_id, (body, _name), expected_message in rejection_cases:
        before = ctx.notifications_before()
        counts_before = ingest_snapshot(ctx)
        response, bounds = signed_request(
            ctx, "POST", "/internal/v1/marketdata/binance-futures/candles", body)
        delta = len(ctx.listener.payloads) - before
        snapshot_after = ingest_snapshot(ctx)
        assert_ctx.check(case_id, MAPPING_BF_CANDLES, "http",
                         [400, "VALIDATION_ERROR", expected_message],
                         _error_actual(ctx, response),
                         _error_check(ctx, response, 400, "VALIDATION_ERROR",
                                      expected_message))
        assert_ctx.check(case_id, MAPPING_BF_CANDLES, "sql", counts_before, snapshot_after,
                         snapshot_after == counts_before)
        assert_ctx.check(case_id, MAPPING_BF_CANDLES, "notification", 0, delta, delta == 0)
        finish_step(ctx, step_id=case_id, mapping=MAPPING_BF_CANDLES,
                    request={"method": "POST",
                             "path": "/internal/v1/marketdata/binance-futures/candles",
                             "headers": {"Content-Type": "application/json"},
                             "body": json.loads(body)},
                    http_response=response,
                    response={"status": response.status_code,
                              "contentType": response.headers.get("content-type"),
                              "body": _error_norm(ctx, response, bounds)},
                    sql_snapshot=snapshot_after, notifications_delta=delta)

    # m23: duplicate symbol/openTime inside one batch.
    dup_body = json.dumps(
        {"candles": [bf_candle, dict(bf_candle, close="102")]},
        separators=(",", ":")).encode()
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(
        ctx, "POST", "/internal/v1/marketdata/binance-futures/candles", dup_body)
    delta = len(ctx.listener.payloads) - before
    snapshot_after = ingest_snapshot(ctx)
    expected_dup_message = (
        "candles contains duplicate symbol/openTime: BTCUSDT|<open:main>")
    actual_view = ctx.normalizer.normalize(response.json(), bounds)
    assert_ctx.check("m23", MAPPING_BF_CANDLES, "http",
                     [400, "VALIDATION_ERROR", expected_dup_message],
                     [actual_view.get("code"), actual_view.get("message")],
                     actual_view.get("code") == "VALIDATION_ERROR"
                     and actual_view.get("message") == expected_dup_message)
    assert_ctx.check("m23", MAPPING_BF_CANDLES, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("m23", MAPPING_BF_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m23", mapping=MAPPING_BF_CANDLES,
                request={"method": "POST",
                         "path": "/internal/v1/marketdata/binance-futures/candles",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"candles": [
                             {**bf_candle, "openTime": "<open:main>"},
                             {**bf_candle, "openTime": "<open:main>", "close": "102"}]}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": actual_view},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # m24: broken JSON -> 400 "Invalid candle batch JSON".
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(
        ctx, "POST", "/internal/v1/marketdata/binance-futures/candles", b"{not json")
    delta = len(ctx.listener.payloads) - before
    snapshot_after = ingest_snapshot(ctx)
    assert_ctx.check("m24", MAPPING_BF_CANDLES, "http",
                     [400, "VALIDATION_ERROR", "Invalid candle batch JSON"],
                     _error_actual(ctx, response),
                     _error_check(ctx, response, 400, "VALIDATION_ERROR",
                                  "Invalid candle batch JSON"))
    assert_ctx.check("m24", MAPPING_BF_CANDLES, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("m24", MAPPING_BF_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m24", mapping=MAPPING_BF_CANDLES,
                request={"method": "POST",
                         "path": "/internal/v1/marketdata/binance-futures/candles",
                         "headers": {"Content-Type": "application/json"},
                         "body": {"raw": "{not json"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": _error_norm(ctx, response, bounds)},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # m25: wrong media type -> 415 from the framework consumes clause.
    before = ctx.notifications_before()
    response, bounds = signed_request(
        ctx, "POST", "/internal/v1/marketdata/binance-futures/candles", bf_write_body,
        content_type="text/plain")
    delta = len(ctx.listener.payloads) - before
    norm_body = _error_norm(ctx, response, bounds)
    assert_ctx.check("m25", MAPPING_BF_CANDLES, "http", 415, response.status_code,
                     response.status_code == 415)
    assert_ctx.check("m25", MAPPING_BF_CANDLES, "http",
                     {"mediaTypeError": "Unsupported Media Type"},
                     {"mediaTypeError": norm_body.get("error") or norm_body.get("title")},
                     (norm_body.get("error") or norm_body.get("title"))
                     == "Unsupported Media Type")
    assert_ctx.check("m25", MAPPING_BF_CANDLES, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="m25", mapping=MAPPING_BF_CANDLES,
                request={"method": "POST",
                         "path": "/internal/v1/marketdata/binance-futures/candles",
                         "headers": {"Content-Type": "text/plain"},
                         "body": json.loads(bf_write_body)},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": norm_body},
                notifications_delta=delta)

    # m26-m32: remaining applicable rejections, all write-free and silent.
    rejection_specs = [
        ("m26", MAPPING_CRYPTO_CHECKPOINTS,
         {"venue": "NOPE", "productType": "SPOT", "symbols": ["BTCUSDT"]},
         [400, "VALIDATION_ERROR", "venue must be BINANCE or OKX"]),
        ("m27", MAPPING_CRYPTO_CHECKPOINTS,
         {"venue": "BINANCE", "productType": "SPOT", "symbols": []},
         [400, "VALIDATION_ERROR", "symbols must contain between 1 and 100 items"]),
        ("m28", MAPPING_CRYPTO_CHECKPOINTS,
         {"venue": "BINANCE", "productType": "SPOT", "symbols": ["bad!"]},
         [400, "VALIDATION_ERROR", "invalid BINANCE symbol: BAD!"]),
        ("m29", MAPPING_CRYPTO_CANDLES,
         {"venue": "NOPE", "productType": "SPOT", "candles": [candle]},
         [400, "VALIDATION_ERROR", "venue must be BINANCE or OKX"]),
        ("m30", MAPPING_CRYPTO_CANDLES,
         {"venue": "BINANCE", "productType": "SPOT", "candles":
             [{**candle, "symbol": "TPTEST"}]},
         [400, "VALIDATION_ERROR", "unsupported BINANCE quote currency: TPTEST"]),
    ]
    for case_id, mapping, payload, expected in rejection_specs:
        body = json.dumps(payload, separators=(",", ":")).encode()
        path = mapping.split(" ", 1)[1]
        before = ctx.notifications_before()
        counts_before = ingest_snapshot(ctx)
        response, bounds = signed_request(ctx, "POST", path, body)
        delta = len(ctx.listener.payloads) - before
        snapshot_after = ingest_snapshot(ctx)
        assert_ctx.check(case_id, mapping, "http", expected, _error_actual(ctx, response),
                         _error_check(ctx, response, *expected))
        assert_ctx.check(case_id, mapping, "sql", counts_before, snapshot_after,
                         snapshot_after == counts_before)
        assert_ctx.check(case_id, mapping, "notification", 0, delta, delta == 0)
        finish_step(ctx, step_id=case_id, mapping=mapping,
                    request={"method": "POST", "path": path,
                             "headers": {"Content-Type": "application/json"},
                             "body": payload},
                    http_response=response,
                    response={"status": response.status_code,
                              "contentType": response.headers.get("content-type"),
                              "body": _error_norm(ctx, response, bounds)},
                    sql_snapshot=snapshot_after, notifications_delta=delta)

    # m31/m32: the legacy GET rejects bad signatures and expired timestamps
    # with the same 401 as the POST endpoints.
    for case_id, kwargs in (
        ("m31", {"secret": "pir19-wrong-ingest-secret-000"}),
        ("m32", {"timestamp": int(time.time()) - 3600}),
    ):
        before = ctx.notifications_before()
        counts_before = ingest_snapshot(ctx)
        response, bounds = signed_request(
            ctx, "GET", "/internal/v1/marketdata/binance-futures/checkpoints", b"", **kwargs)
        delta = len(ctx.listener.payloads) - before
        snapshot_after = ingest_snapshot(ctx)
        assert_ctx.check(case_id, MAPPING_BF_CHECKPOINTS, "http",
                         [401, "UNAUTHORIZED", "Invalid ingest credentials"],
                         _error_actual(ctx, response),
                         _error_check(ctx, response, 401, "UNAUTHORIZED",
                                      "Invalid ingest credentials"))
        assert_ctx.check(case_id, MAPPING_BF_CHECKPOINTS, "sql", counts_before,
                         snapshot_after, snapshot_after == counts_before)
        assert_ctx.check(case_id, MAPPING_BF_CHECKPOINTS, "notification", 0, delta,
                         delta == 0)
        finish_step(ctx, step_id=case_id, mapping=MAPPING_BF_CHECKPOINTS,
                    request={"method": "GET",
                             "path": "/internal/v1/marketdata/binance-futures/checkpoints",
                             "headers": {"X-TradePulse-Signature": "<wrong-signature>"
                                         if case_id == "m31" else "<ingest-signature>",
                                         "X-TradePulse-Timestamp": "<expired-ts>"
                                         if case_id == "m32" else "<current-ts>",
                                         "signed-body": "<empty>"}},
                    http_response=response,
                    response={"status": response.status_code,
                              "contentType": response.headers.get("content-type"),
                              "body": _error_norm(ctx, response, bounds)},
                    sql_snapshot=snapshot_after, notifications_delta=delta)

    # h01: fixed SQL history seed applied identically to both clones.
    seed_rows = _history_seed_rows(ctx)
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    with psycopg.connect(ctx.dsn, autocommit=True) as conn:
        for row in seed_rows:
            conn.execute(
                "INSERT INTO candles (instrument_id, venue, interval, open_time,"
                " open, high, low, close, volume, source, as_of)"
                " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", row)
    delta = len(ctx.listener.payloads) - before
    snapshot_after = ingest_snapshot(ctx)
    assert_ctx.check("h01", MAPPING_BF_CHECKPOINTS, "sql",
                     counts_before["candles"] + len(seed_rows),
                     snapshot_after["candles"],
                     snapshot_after["candles"] == counts_before["candles"] + len(seed_rows))
    assert_ctx.check("h01", MAPPING_BF_CHECKPOINTS, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="h01", mapping=MAPPING_BF_CHECKPOINTS,
                request={"method": "SQL", "path": "candles history seed",
                         "body": {"rows": len(seed_rows),
                                  "detail": _history_seed_description(ctx)}},
                response={"status": "applied", "contentType": None, "body": None},
                sql_snapshot=snapshot_after, notifications_delta=delta)

    # h02: legacy GET picks the newest 5m across all venues for each contract.
    before = ctx.notifications_before()
    counts_before = ingest_snapshot(ctx)
    response, bounds = signed_request(
        ctx, "GET", "/internal/v1/marketdata/binance-futures/checkpoints", b"")
    delta = len(ctx.listener.payloads) - before
    view = _bf_view(ctx, response, bounds)
    snapshot_after = ingest_snapshot(ctx)
    assert_ctx.check("h02", MAPPING_BF_CHECKPOINTS, "http",
                     _latest_open_expect([["BTCUSDT", "<open:hist-okx>"],
                                          ["ETHUSDT", "<open:hist-eth>"]]),
                     _latest_open_actual(view),
                     _latest_open_assert(view, [["BTCUSDT", "<open:hist-okx>"],
                                                ["ETHUSDT", "<open:hist-eth>"]]))
    assert_ctx.check("h02", MAPPING_BF_CHECKPOINTS, "sql", counts_before, snapshot_after,
                     snapshot_after == counts_before)
    assert_ctx.check("h02", MAPPING_BF_CHECKPOINTS, "notification", 0, delta, delta == 0)
    finish_step(ctx, step_id="h02", mapping=MAPPING_BF_CHECKPOINTS,
                request={"method": "GET",
                         "path": "/internal/v1/marketdata/binance-futures/checkpoints",
                         "headers": {"X-TradePulse-Signature": "<ingest-signature>",
                                     "signed-body": "<empty>"}},
                http_response=response,
                response={"status": response.status_code,
                          "contentType": response.headers.get("content-type"),
                          "body": view},
                sql_snapshot=snapshot_after, notifications_delta=delta)


def wait_notify(ctx, open_iso: str, before: int, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        for payload in ctx.listener.payloads[before:]:
            if payload.startswith("{") and json.loads(payload).get("openTime") == open_iso:
                return True
        time.sleep(0.2)
    return False


def _iso_of(ctx, epoch: int) -> str:
    from baseline_common import iso

    return iso(epoch)


def _iso_of_dt(value) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dec_str(cell) -> str:
    text = format(cell, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def _sql_row_view(row) -> tuple:
    return (row[0], row[1], row[2], _iso_of_dt(row[3]), _dec_str(row[4]), _dec_str(row[5]),
            _dec_str(row[6]), _dec_str(row[7]), _dec_str(row[8]), row[9])


def _new_payloads_normalized(ctx, before: int) -> list:
    out = []
    for payload in ctx.listener.payloads[before:]:
        if payload.startswith("{"):
            out.append(ctx.normalizer.normalize(json.loads(payload)))
        else:
            out.append(payload)
    return out


def _new_payloads(ctx, before: int) -> list[str]:
    return list(ctx.listener.payloads[before:])


def _error_view(ctx, response) -> dict:
    try:
        data = response.json()
    except Exception:  # noqa: BLE001
        return {"raw": response.text[:160]}
    return {"status": response.status_code, "code": data.get("code"),
            "message": data.get("message")}


def _error_actual(ctx, response) -> list:
    view = _error_view(ctx, response)
    return [view.get("status"), view.get("code"), view.get("message")]


def _error_check(ctx, response, status, code, message) -> bool:
    view = _error_view(ctx, response)
    return (view.get("status") == status and view.get("code") == code
            and view.get("message") == message)


def _error_norm(ctx, response, bounds) -> dict:
    try:
        data = response.json()
    except Exception:  # noqa: BLE001
        return {"raw": response.text[:200]}
    return ctx.normalizer.normalize(data, bounds)


def _items_rows(items: list, fields: tuple) -> list:
    """Per-item [symbol, *fields] rows sorted by symbol: the raw entry count
    and duplicates stay visible, unlike a by-symbol dict view."""
    rows = [[item.get("symbol")] + [item.get(field) for field in fields]
            for item in items]
    return sorted(rows, key=lambda row: json.dumps(row, sort_keys=True, default=str))


def _view_rows_actual(view, fields: tuple) -> dict:
    return {
        "count": view["count"],
        "duplicate_symbols": view["duplicate_symbols"],
        "rows": _items_rows(view["items"], fields),
    }


def _empty_checkpoint_expect() -> dict:
    return {
        "count": 2,
        "duplicate_symbols": [],
        "rows": sorted(
            [["BTCUSDT", "BINANCE:SPOT:BTCUSDT", "5m", None, 864, -1],
             ["ETHUSDT", "BINANCE:SPOT:ETHUSDT", "5m", None, 864, -1]],
            key=lambda row: json.dumps(row, sort_keys=True)),
    }


def _empty_checkpoint_assert(view) -> bool:
    """Round 19: count, uniqueness and per-item business values must all hold
    on the RAW array; a duplicated/missing/extra entry breaks equality."""
    actual = _view_rows_actual(view, ("instrumentId", "interval", "latestOpenTime",
                                      "missingBarsIn72h", "lagSeconds"))
    return actual == _empty_checkpoint_expect()


def _after_write_checkpoint_assert(items: list, candle_request_symbols=None) -> bool:
    """The ingest response lists checkpoints for the written symbols only
    (BTC). Round 20: the embedded array must follow the FIRST-APPEARANCE
    order of the request candles (the LinkedHashMap built in
    CryptoIngestService.ingest), plus the round 19 count/uniqueness/value
    checks on the RAW array."""
    view = _raw_item_view(items)
    if candle_request_symbols is not None:
        if [item.get("symbol") for item in items] != list(candle_request_symbols):
            return False
    return _view_rows_actual(view, ("latestOpenTime", "missingBarsIn72h", "lagSeconds")) == {
        "count": 1,
        "duplicate_symbols": [],
        "rows": [["BTCUSDT", "<open:main>", 863, "<lag>"]],
    }


# Round 20 request-order contract helpers. The crypto checkpoints array is a
# REQUEST-ORDER contract (CryptoIngestService LinkedHashMap), so the arrays
# are compared ENTRY BY ENTRY against the request - not as a sorted multiset.

CHECKPOINT_EMPTY_FIELDS = ("instrumentId", "interval", "latestOpenTime",
                           "missingBarsIn72h", "lagSeconds")
CHECKPOINT_AFTER_WRITE_FIELDS = ("latestOpenTime", "missingBarsIn72h", "lagSeconds")
CHECKPOINT_EMPTY_VALUES = {
    "BTCUSDT": ["BINANCE:SPOT:BTCUSDT", "5m", None, 864, -1],
    "ETHUSDT": ["BINANCE:SPOT:ETHUSDT", "5m", None, 864, -1],
}
CHECKPOINT_AFTER_WRITE_VALUES = {
    "BTCUSDT": ["<open:main>", 863, "<lag>"],
    "ETHUSDT": [None, 864, -1],
}


def _request_order_rows(items: list, fields) -> list:
    """Per-item [symbol, *fields] rows in the RAW array order (no sorting):
    the recorded assertion itself is order-sensitive."""
    return [[item.get("symbol")] + [item.get(field) for field in fields]
            for item in items]


def _empty_state_items_in_order(symbols) -> list:
    """The expected empty-state items, in the given request order."""
    expected_field_count = len(CHECKPOINT_EMPTY_FIELDS)
    out = []
    for symbol in symbols:
        values = CHECKPOINT_EMPTY_VALUES[symbol]
        assert len(values) == expected_field_count
        out.append(dict(zip(("symbol",) + CHECKPOINT_EMPTY_FIELDS, [symbol] + values)))
    return out


def _request_order_checkpoint_assert(items: list, expected_order,
                                     values_by_symbol, fields) -> bool:
    """Round 20 request-order contract check: the raw items array equals the
    request order entry by entry, symbols are unique, and every item's
    business values match its symbol's expected values."""
    if [item.get("symbol") for item in items] != list(expected_order):
        return False
    for item in items:
        expected = values_by_symbol.get(item.get("symbol"))
        if expected is None:
            return False
        if [item.get(field) for field in fields] != expected:
            return False
    return True


def _pair_checkpoints_after_write(items, request_body=None) -> bool:
    """Round 20: the raw array must follow the REQUEST order (the symbols of
    the m09 request body, BTCUSDT then ETHUSDT) entry by entry, plus the
    per-symbol business values."""
    if request_body is not None:
        request_symbols = json.loads(request_body)["symbols"]
    else:
        request_symbols = SYMBOLS
    return _request_order_checkpoint_assert(
        items, request_symbols, CHECKPOINT_AFTER_WRITE_VALUES,
        CHECKPOINT_AFTER_WRITE_FIELDS)


def _latest_open_expect(pairs: list) -> dict:
    return {
        "count": len(pairs),
        "duplicate_symbols": [],
        "latest_open_time": sorted(pairs, key=lambda row: json.dumps(row)),
    }


def _latest_open_actual(view) -> dict:
    return {
        "count": view["count"],
        "duplicate_symbols": view["duplicate_symbols"],
        "latest_open_time": sorted(
            [[item.get("symbol"), item.get("latestOpenTime")] for item in view["items"]],
            key=lambda row: json.dumps(row)),
    }


def _latest_open_assert(view, pairs: list) -> bool:
    return _latest_open_actual(view) == _latest_open_expect(pairs)


def _bf_view(ctx, response, bounds) -> dict:
    data = response.json()
    items = ctx.normalizer.normalize(data["items"], bounds)
    return _raw_item_view(items)


def _bf_empty_expect() -> dict:
    return {
        "count": 2,
        "duplicate_symbols": [],
        "rows": sorted(
            [["BTCUSDT", "BINANCE:SWAP:BTC-USDT", "5m", None],
             ["ETHUSDT", "BINANCE:SWAP:ETH-USDT", "5m", None]],
            key=lambda row: json.dumps(row, sort_keys=True)),
    }


def _bf_empty_assert(view) -> bool:
    """Round 19: raw count == 2, symbols unique, each item's business values
    correct - duplicates or missing entries break the equality."""
    return _view_rows_actual(view, ("instrumentId", "interval", "latestOpenTime")) \
        == _bf_empty_expect()


def _history_seed_rows(ctx) -> list[tuple]:
    f15 = ctx.aligned - ctx.aligned % 900

    from datetime import datetime, timezone

    def dt(epoch: int) -> datetime:
        return datetime.fromtimestamp(epoch, tz=timezone.utc)

    return [
        ("BINANCE:SWAP:BTC-USDT", "BINANCE", "5m", dt(ctx.aligned - 3600),
         "100", "101", "99", "100", "1.5", "LEGACY", dt(ctx.aligned - 3600)),
        ("BINANCE:SWAP:BTC-USDT", "BINANCE", "5m", dt(ctx.aligned - 3300),
         "100", "101", "99", "100", "1.5", "LEGACY", dt(ctx.aligned - 3300)),
        ("BINANCE:SWAP:ETH-USDT", "BINANCE", "5m", dt(ctx.aligned - 3600),
         "200", "201", "199", "200", "2.5", "LEGACY", dt(ctx.aligned - 3600)),
        ("BINANCE:SWAP:ETH-USDT", "BINANCE", "5m", dt(ctx.aligned - 3300),
         "200", "201", "199", "200", "2.5", "LEGACY", dt(ctx.aligned - 3300)),
        ("BINANCE:SWAP:BTC-USDT", "OKX", "5m", dt(ctx.aligned - 300),
         "110", "111", "109", "110", "0.5", "LEGACY", dt(ctx.aligned - 300)),
        ("BINANCE:SWAP:BTC-USDT", "BINANCE", "15m", dt(f15),
         "100", "106", "95", "102", "3", "LEGACY", dt(f15)),
        ("BINANCE:SWAP:SOLUSDT", "BINANCE", "5m", dt(ctx.aligned - 300),
         "50", "51", "49", "50", "0.25", "LEGACY", dt(ctx.aligned - 300)),
    ]


def _history_seed_description(ctx) -> list[str]:
    """Stable, clock-free description of the fixed history seed rows (times
    relative to the run's aligned bucket, shared by both clones)."""
    return [
        "BINANCE:SWAP:BTC-USDT BINANCE 5m aligned-3600",
        "BINANCE:SWAP:BTC-USDT BINANCE 5m aligned-3300",
        "BINANCE:SWAP:ETH-USDT BINANCE 5m aligned-3600",
        "BINANCE:SWAP:ETH-USDT BINANCE 5m aligned-3300",
        "BINANCE:SWAP:BTC-USDT OKX 5m aligned-300 (newest 5m across venues)",
        "BINANCE:SWAP:BTC-USDT BINANCE 15m aligned-(aligned%900) (newer 15m, not a 5m row)",
        "BINANCE:SWAP:SOLUSDT BINANCE 5m aligned-300 (other instrument)",
    ]
