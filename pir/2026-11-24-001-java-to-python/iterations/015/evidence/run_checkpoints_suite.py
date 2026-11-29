"""Round 15 dual-side checkpoint parity suite.

Run from the repository root with the project virtual environment:
  runtime/python/.venv/bin/python \
    pir/2026-11-24-001-java-to-python/iterations/015/evidence/run_checkpoints_suite.py

Loads the reviewed round 9 harness (importlib) to reuse its temporary PG16
cluster, workspace acquisition, process handling and cleanup. Everything this
run creates lives under one dedicated workspace with random loopback ports and
a one-off database role; cleanup removes only those resources. The Java
service binds 127.0.0.1 explicitly. Evidence (normalized, secret-free) is
written into this round's evidence directory.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import importlib.util
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx

BATCH = Path(__file__).resolve().parents[2]  # .../iterations
SCRIPT = BATCH / "009/evidence/run_ingest_suite.py"
EVIDENCE_BASE = Path(__file__).resolve().parent
REPO = BATCH.parents[1]

CHECKPOINTS_PATH = "/internal/v1/marketdata/crypto/checkpoints"
CANDLES_PATH = "/internal/v1/marketdata/crypto/candles"
SECRET = "round15-checkpoint-secret"
CHECKPOINT_FIELDS = [
    "symbol",
    "instrumentId",
    "interval",
    "latestOpenTime",
    "missingBarsIn72h",
    "lagSeconds",
]


def load_suite():
    spec = importlib.util.spec_from_file_location("ingest_suite_r15", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, {"PIR_EVIDENCE_ROOT": str(EVIDENCE_BASE)}):
        spec.loader.exec_module(module)
    return module


suite = load_suite()
sys.path.insert(0, str(REPO / "runtime/python"))
from tradepulse_runtime.marketdata_collector.clients import TradePulseIngestClient  # noqa: E402
from tradepulse_runtime.marketdata_collector.signing import signed_headers  # noqa: E402

RESULTS: list[str] = []
FAILURES: list[str] = []


def record(line: str) -> None:
    RESULTS.append(line)
    print(line, flush=True)
    (suite.EVIDENCE / "checkpoints-parity.txt").write_text(
        "\n".join(RESULTS) + "\n", encoding="utf-8"
    )


def check(condition: bool, label: str, detail: str = "") -> bool:
    status = "PASS" if condition else "FAIL"
    record(f"[{status}] {label}" + (f" | {detail}" if detail else ""))
    if not condition:
        FAILURES.append(f"{label}: {detail}")
    return condition


def raw_post(
    port: int,
    path: str,
    body: bytes,
    *,
    secret: str = SECRET,
    nonce: str | None = None,
    timestamp: int | None = None,
    content_type: str | None = "application/json",
    timestamp_text: str | None = None,
) -> httpx.Response:
    if timestamp_text is not None:
        # Java signs the raw header text; a wrong secret keeps the same text.
        headers = signed_headers_text(secret, path, body, timestamp_text)
        if nonce is not None:
            headers["X-TradePulse-Nonce"] = nonce
    else:
        headers = signed_headers(
            secret,
            "POST",
            path,
            body,
            timestamp=int(time.time()) if timestamp is None else timestamp,
            nonce=nonce or uuid4().hex,
        )
    if content_type is not None:
        headers["Content-Type"] = content_type
    with httpx.Client(timeout=60) as client:
        return client.post(f"http://127.0.0.1:{port}{path}", content=body, headers=headers)


def signed_headers_text(
    secret: str, path: str, body: bytes, timestamp_text: str
) -> dict[str, str]:
    """Sign like Java: the canonical string carries the raw header text."""
    nonce_value = uuid4().hex
    body_hash = hashlib.sha256(body).hexdigest()
    canonical = "\n".join((timestamp_text, nonce_value, "POST", path, body_hash))
    signature = hmac.new(secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()
    return {
        "X-TradePulse-Timestamp": timestamp_text,
        "X-TradePulse-Nonce": nonce_value,
        "X-TradePulse-Signature": signature,
        "Content-Type": "application/json",
    }


def error_view(response: httpx.Response) -> tuple:
    """(status, code-or-marker, message) with dynamic body parts removed."""
    try:
        data = response.json()
    except Exception:  # noqa: BLE001
        return (response.status_code, "<non-json>", response.text[:120])
    if isinstance(data, dict) and "code" in data and "message" in data:
        return (response.status_code, str(data["code"]), str(data["message"]))
    if isinstance(data, dict) and "error" in data:
        return (response.status_code, "<default>", str(data["error"]))
    return (response.status_code, "<other>", json.dumps(data, sort_keys=True)[:200])


def checkpoint_view(response: httpx.Response, lag_bounds=None) -> tuple:
    """(status, json) with per-item lagSeconds replaced by a bounds marker."""
    data = response.json()
    items = data["items"]
    view = {"items": [{k: v for k, v in item.items()} for item in items]}
    if lag_bounds is not None:
        low, high = lag_bounds
        for item in view["items"]:
            lag = item["lagSeconds"]
            if low <= lag <= high:
                item["lagSeconds"] = "<lag>"
            elif lag == -1:
                item["lagSeconds"] = "<missing>"
            else:
                item["lagSeconds"] = f"<out-of-range {lag}>"
    return (response.status_code, view)


def keys_in_order(item: dict) -> list[str]:
    return list(item.keys())


def db_counts(dsn: str) -> tuple[int, int]:
    instruments = suite.query(dsn, "SELECT count(*) FROM instruments")[0][0]
    candles = suite.query(dsn, "SELECT count(*) FROM candles")[0][0]
    return (int(instruments), int(candles))


VALIDATION_CASES = [
    ("bad-venue", {"venue": "NOPE", "productType": "NOPE", "symbols": ["BTCUSDT"]}),
    ("bad-product", {"venue": "BINANCE", "productType": "NOPE", "symbols": ["BTCUSDT"]}),
    ("empty-symbols", {"venue": "BINANCE", "productType": "SPOT", "symbols": []}),
    ("missing-symbols", {"venue": "BINANCE", "productType": "SPOT"}),
    ("null-symbols", {"venue": "BINANCE", "productType": "SPOT", "symbols": None}),
    (
        "too-many-symbols",
        {"venue": "BINANCE", "productType": "SPOT", "symbols": [f"S{i}USDT" for i in range(101)]},
    ),
    (
        "duplicate-normalized",
        {"venue": "BINANCE", "productType": "SPOT", "symbols": [" btcusdt ", "BTCUSDT"]},
    ),
    ("invalid-symbol", {"venue": "BINANCE", "productType": "SPOT", "symbols": ["bad!"]}),
    ("unsupported-quote", {"venue": "BINANCE", "productType": "SPOT", "symbols": ["TPTEST"]}),
    ("okx-product-mismatch", {"venue": "OKX", "productType": "SPOT", "symbols": ["BTC-USDT-SWAP"]}),
    ("empty-object", {}),
    ("null-element", {"venue": "BINANCE", "productType": "SPOT", "symbols": [None]}),
    ("number-element", {"venue": "BINANCE", "productType": "SPOT", "symbols": [123]}),
    ("bool-element", {"venue": "BINANCE", "productType": "SPOT", "symbols": [True]}),
    ("symbols-string", {"venue": "BINANCE", "productType": "SPOT", "symbols": "BTCUSDT"}),
    ("symbols-object", {"venue": "BINANCE", "productType": "SPOT", "symbols": {}}),
    ("body-array", [1, 2]),
    ("body-string", "BTCUSDT"),
    ("body-number", 42),
]

IDENTIFIER_CASES = [
    ("BINANCE", "SPOT", ["BTCUSDT"], "BINANCE:SPOT:BTCUSDT"),
    ("BINANCE", "SWAP", ["BTCUSDT"], "BINANCE:SWAP:BTC-USDT"),
    ("OKX", "SPOT", ["BTC-USDT"], "OKX:SPOT:BTC-USDT"),
    ("OKX", "SWAP", ["BTC-USDT-SWAP"], "OKX:SWAP:BTC-USDT-SWAP"),
]


async def client_flow(port: int, dsn: str, open_time: datetime) -> dict:
    """Real TradePulseIngestClient: query empty, ingest, query again."""
    observation: dict = {}
    client = TradePulseIngestClient(
        f"http://127.0.0.1:{port}", SECRET, 30.0, venue="BINANCE", product_type="SPOT"
    )
    try:
        empty_raw = raw_post(
            port,
            CHECKPOINTS_PATH,
            json.dumps(
                {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT", "SOLUSDT"]},
                separators=(",", ":"),
            ).encode(),
        )
        observation["empty_raw"] = empty_raw
        observation["empty_client"] = await client.checkpoints(("BTCUSDT", "SOLUSDT"))
        observation["empty_quality"] = dict(client.last_quality)
        observation["counts_before_query"] = db_counts(dsn)

        candle = {
            "symbol": "BTCUSDT",
            "interval": "5m",
            "openTime": open_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "open": "100",
            "high": "105",
            "low": "95",
            "close": "101",
            "volume": "12.5",
            "transport": "REST",
        }
        observation["ingest_raw"] = await client.ingest([candle])

        low = int(time.time())
        again = raw_post(
            port,
            CHECKPOINTS_PATH,
            json.dumps(
                {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT", "SOLUSDT"]},
                separators=(",", ":"),
            ).encode(),
        )
        high = int(time.time()) + 1
        observation["after_raw"] = again
        observation["after_lag_bounds"] = (
            low - int(open_time.timestamp()) - 300,
            high - int(open_time.timestamp()) - 300,
        )
        observation["after_client"] = await client.checkpoints(("BTCUSDT", "SOLUSDT"))
        observation["after_quality"] = dict(client.last_quality)
        observation["counts_after_queries"] = db_counts(dsn)
    finally:
        await client.close()
    return observation


def run_side(label: str, port: int, dsn: str, open_time: datetime) -> dict:
    record(f"--- {label} client flow ---")
    observation = asyncio.run(client_flow(port, dsn, open_time))
    empty = observation["empty_raw"]
    check(empty.status_code == 200, f"{label} empty checkpoints status", f"got {empty.status_code}")
    body = empty.json()
    check(
        isinstance(body, dict) and list(body.keys()) == ["items"],
        f"{label} empty response envelope",
        json.dumps(body)[:160],
    )
    items = body.get("items", [])
    check(len(items) == 2, f"{label} empty items count", f"got {len(items)}")
    check(
        [item.get("symbol") for item in items] == ["BTCUSDT", "SOLUSDT"],
        f"{label} empty items order",
    )
    for item in items:
        check(
            keys_in_order(item) == CHECKPOINT_FIELDS,
            f"{label} item field order {item.get('symbol')}",
            str(keys_in_order(item)),
        )
        check(
            item.get("instrumentId") == f"BINANCE:SPOT:{item.get('symbol')}",
            f"{label} instrumentId {item.get('symbol')}",
            str(item.get("instrumentId")),
        )
        check(item.get("interval") == "5m", f"{label} interval {item.get('symbol')}")
        check(item.get("latestOpenTime") is None, f"{label} latest null {item.get('symbol')}")
        check(
            item.get("missingBarsIn72h") == 864,
            f"{label} missing 864 {item.get('symbol')}",
            str(item.get("missingBarsIn72h")),
        )
        check(item.get("lagSeconds") == -1, f"{label} lag -1 {item.get('symbol')}",
              str(item.get("lagSeconds")))
    check(
        observation["empty_client"] == {"BTCUSDT": None, "SOLUSDT": None},
        f"{label} client converted times",
        str(observation["empty_client"]),
    )
    check(
        observation["empty_quality"]
        == {
            "BTCUSDT": {"missingBarsIn72h": 864, "lagSeconds": -1},
            "SOLUSDT": {"missingBarsIn72h": 864, "lagSeconds": -1},
        },
        f"{label} client last_quality",
        str(observation["empty_quality"]),
    )
    check(
        observation["counts_before_query"] == (0, 0),
        f"{label} empty-state db counts",
        str(observation["counts_before_query"]),
    )
    ingest = observation["ingest_raw"]
    check(
        isinstance(ingest, dict)
        and ingest.get("received") == 1
        and ingest.get("changed") == 1
        and ingest.get("unchanged") == 0,
        f"{label} client ingest result",
        str(ingest)[:160],
    )
    after = observation["after_raw"]
    check(after.status_code == 200, f"{label} after checkpoints status", str(after.status_code))
    raw_items = {item["symbol"]: item for item in after.json()["items"]}
    check(len(raw_items) == 2, f"{label} after items count", str(len(raw_items)))
    low, high = observation["after_lag_bounds"]
    btc = raw_items.get("BTCUSDT", {})
    check(
        btc.get("latestOpenTime") == open_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        f"{label} after latestOpenTime",
        str(btc.get("latestOpenTime")),
    )
    check(
        btc.get("missingBarsIn72h") == 863,
        f"{label} after missing 863",
        str(btc.get("missingBarsIn72h")),
    )
    check(
        isinstance(btc.get("lagSeconds"), int) and low <= btc["lagSeconds"] <= high,
        f"{label} after lag within request-time bounds",
        f"lag={btc.get('lagSeconds')} bounds={low}..{high}",
    )
    sol = raw_items.get("SOLUSDT", {})
    check(
        sol.get("latestOpenTime") is None
        and sol.get("missingBarsIn72h") == 864
        and sol.get("lagSeconds") == -1,
        f"{label} untouched symbol still empty",
        json.dumps(sol)[:160],
    )
    check(
        observation["after_client"]["BTCUSDT"] == open_time,
        f"{label} client converted after-time",
        str(observation["after_client"].get("BTCUSDT")),
    )
    check(
        observation["after_quality"]["BTCUSDT"]["missingBarsIn72h"] == 863
        and observation["after_quality"]["BTCUSDT"]["lagSeconds"] >= 0,
        f"{label} client after last_quality",
        str(observation["after_quality"].get("BTCUSDT")),
    )
    check(
        observation["counts_after_queries"] == (1, 1),
        f"{label} queries stayed read-only (instrument, candle counts)",
        str(observation["counts_after_queries"]),
    )
    return observation


def run_identifiers(label: str, port: int) -> None:
    record(f"--- {label} identifiers ---")
    for venue, product, symbols, instrument_id in IDENTIFIER_CASES:
        body = json.dumps(
            {"venue": venue, "productType": product, "symbols": symbols}, separators=(",", ":")
        ).encode()
        response = raw_post(port, CHECKPOINTS_PATH, body)
        ok = response.status_code == 200
        item = response.json()["items"][0] if ok else {}
        check(ok, f"{label} identifier {venue}/{product} status", str(response.status_code))
        check(
            item.get("instrumentId") == instrument_id
            and item.get("symbol") == symbols[0]
            and item.get("latestOpenTime") is None
            and item.get("missingBarsIn72h") == 864
            and item.get("lagSeconds") == -1,
            f"{label} identifier {instrument_id}",
            json.dumps(item)[:160],
        )


def run_validation_parity(label: str, port: int) -> dict[str, tuple]:
    record(f"--- {label} validation probes ---")
    observed: dict[str, tuple] = {}
    for name, payload in VALIDATION_CASES:
        body = json.dumps(payload, separators=(",", ":")).encode()
        response = raw_post(port, CHECKPOINTS_PATH, body)
        observed[name] = error_view(response)
        record(f"{label} {name}: {observed[name]}")
    for name, raw in (
        ("null-body", b"null"),
        ("empty-body", b""),
        ("broken-json", b"{not json"),
    ):
        response = raw_post(port, CHECKPOINTS_PATH, raw)
        observed[name] = error_view(response)
        record(f"{label} {name}: {observed[name]}")
    valid = json.dumps(
        {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT"]},
        separators=(",", ":"),
    ).encode()
    # Spring rejects the missing body before signature verification, so bad
    # credentials must not change the outcome.
    response = raw_post(port, CHECKPOINTS_PATH, b"", secret="wrong")
    observed["empty-body-wrong-signature"] = error_view(response)
    record(f"{label} empty-body-wrong-signature: {observed['empty-body-wrong-signature']}")
    response = raw_post(port, CHECKPOINTS_PATH, b"", timestamp=int(time.time()) - 3600)
    observed["empty-body-expired"] = error_view(response)
    record(f"{label} empty-body-expired: {observed['empty-body-expired']}")
    for name, content_type in (("wrong-content-type", "text/plain"), ("no-content-type", None)):
        response = raw_post(port, CHECKPOINTS_PATH, valid, content_type=content_type)
        observed[name] = error_view(response)
        record(f"{label} {name}: {observed[name]}")
    return observed


def run_timestamp_parity(label: str, port: int) -> dict[str, tuple]:
    """Java signs the raw timestamp header text; probe leading zeros/plus."""
    record(f"--- {label} raw-timestamp probes ---")
    observed: dict[str, tuple] = {}
    now_text = str(int(time.time()))
    valid = json.dumps(
        {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT"]},
        separators=(",", ":"),
    ).encode()
    # /checkpoints accepts both raw-text forms with a 200 (read-only query).
    for name, text in (
        ("checkpoints-leading-zero", f"0{now_text}"),
        ("checkpoints-plus-prefix", f"+{now_text}"),
    ):
        response = raw_post(port, CHECKPOINTS_PATH, valid, timestamp_text=text)
        observed[name] = (response.status_code,)
        record(f"{label} {name}: {observed[name]}")
    # /candles: a future candle proves verification passed and the service
    # ran (closed-candle rejection) without writing any row.
    future_candle = {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [
            {
                "symbol": "FUTUSDT",
                "interval": "5m",
                "openTime": "2030-01-01T00:00:00Z",
                "open": "100",
                "high": "105",
                "low": "95",
                "close": "101",
                "volume": "12.5",
                "transport": "REST",
            }
        ],
    }
    future_body = json.dumps(future_candle, separators=(",", ":")).encode()
    for name, text in (
        ("candles-leading-zero", f"0{now_text}"),
        ("candles-plus-prefix", f"+{now_text}"),
    ):
        response = raw_post(port, CANDLES_PATH, future_body, timestamp_text=text)
        observed[name] = error_view(response)
        record(f"{label} {name}: {observed[name]}")
    # Unparseable timestamp text stays unauthorized on both routes.
    for name, path, body in (
        ("checkpoints-illegal-text", CHECKPOINTS_PATH, valid),
        ("candles-illegal-text", CANDLES_PATH, future_body),
    ):
        response = raw_post(port, path, body, timestamp_text="abc")
        observed[name] = error_view(response)
        record(f"{label} {name}: {observed[name]}")
    return observed


def run_auth_parity(label: str, port: int) -> dict[str, tuple]:
    record(f"--- {label} auth probes ---")
    observed: dict[str, tuple] = {}
    valid = json.dumps(
        {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT"]},
        separators=(",", ":"),
    ).encode()
    broken = b"{not json"  # burns a nonce in verify() but never writes data
    observed["wrong-signature"] = error_view(raw_post(port, CHECKPOINTS_PATH, valid, secret="wrong"))
    observed["expired"] = error_view(
        raw_post(port, CHECKPOINTS_PATH, valid, timestamp=int(time.time()) - 3600)
    )
    # A nonce burned on /candles must be rejected on /checkpoints (shared
    # nonce store); the nonce store rejects before any body handling, so the
    # probe bodies stay write-free.
    shared = uuid4().hex
    first = raw_post(port, CANDLES_PATH, broken, nonce=shared)
    record(f"{label} cross-route first /candles: {error_view(first)}")
    observed["replay-candles-then-checkpoints"] = error_view(
        raw_post(port, CHECKPOINTS_PATH, valid, nonce=shared)
    )
    shared_reverse = uuid4().hex
    first_cp = raw_post(port, CHECKPOINTS_PATH, valid, nonce=shared_reverse)
    record(f"{label} cross-route first /checkpoints: {error_view(first_cp)}")
    observed["replay-checkpoints-then-candles"] = error_view(
        raw_post(port, CANDLES_PATH, broken, nonce=shared_reverse)
    )
    for name, value in observed.items():
        record(f"{label} auth {name}: {value}")
    return observed


def compare_sides(tag: str, java: dict, python: dict) -> None:
    check(java == python, f"parity {tag}", f"java={java} python={python}")


def main() -> int:
    started = time.time()
    resources = suite.Resources()
    body_failure: BaseException | None = None
    cleanup_diagnostic: str | None = None
    try:
        pg_port = suite.free_port()
        resources.pg_port = pg_port
        resources.ports.append(pg_port)
        suite.log(f"round15 EVIDENCE_DIR={suite.EVIDENCE}")
        suite.acquire_workspace(resources)
        data_dir, sock_dir, pg_log = resources.data_dir, resources.sock_dir, resources.pg_log
        suite.su(f"{suite.PG_BIN}/initdb -D {data_dir} -A trust --no-locale -E UTF8 >/dev/null")
        resources.start_attempted = True
        start = suite._su_run(
            f"{suite.PG_BIN}/pg_ctl -D {data_dir} -l {pg_log} "
            f"-o '-p {pg_port} -k {sock_dir} -c listen_addresses=127.0.0.1' start"
        )
        resources.start_attempt_rc = start.returncode
        if start.returncode != 0:
            status = suite._cluster_status(data_dir)
            resources.start_attempt_status = status
            if status == suite.PG_STATUS_RUNNING:
                resources.cluster_started = True
            raise RuntimeError(f"pg_ctl start failed rc={start.returncode}: {start.stderr[:200]}")
        resources.cluster_started = True
        suite.log(f"round15 cluster port={pg_port} data={data_dir}")

        suite.su(
            f"{suite.PG_BIN}/psql -h {sock_dir} -p {pg_port} -d postgres -c "
            "\"CREATE ROLE pir_test LOGIN PASSWORD 'pir_test'\""
        )
        base_db, java_db, py_db = "pir15_base", "pir15_java", "pir15_py"
        dsn = lambda db: f"postgresql://pir_test:pir_test@127.0.0.1:{pg_port}/{db}"  # noqa: E731
        suite.su(f"{suite.PG_BIN}/createdb -h {sock_dir} -p {pg_port} -O pir_test {base_db}")

        migrate_port = suite.free_port()
        resources.ports.append(migrate_port)
        migrate = suite.Service(
            "migrate-java",
            {
                **os.environ,
                "SPRING_DATASOURCE_URL": f"jdbc:postgresql://127.0.0.1:{pg_port}/{base_db}",
                "SPRING_DATASOURCE_USERNAME": "pir_test",
                "SPRING_DATASOURCE_PASSWORD": "pir_test",
                "SERVER_PORT": str(migrate_port),
                "SERVER_ADDRESS": "127.0.0.1",
                "TRADEPULSE_JWT_SECRET": "round15-jwt-secret-at-least-32-bytes!!",
                "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": SECRET,
            },
            ["java", "-jar", str(suite.JAR)],
        )
        resources.services.append(migrate)
        suite.wait_health(migrate_port)
        if not migrate.stop():
            raise RuntimeError("migration exit not confirmed; clone aborted")
        resources.services.remove(migrate)
        for db in (java_db, py_db):
            suite.su(
                f"{suite.PG_BIN}/createdb -h {sock_dir} -p {pg_port} -T {base_db} -O pir_test {db}"
            )
        suite.log("round15 base DB migrated with Java/Flyway and cloned")

        java_port, py_port = suite.free_port(), suite.free_port()
        resources.ports.extend([java_port, py_port])
        java_svc = suite.Service(
            "java-api",
            {
                **os.environ,
                "SPRING_DATASOURCE_URL": f"jdbc:postgresql://127.0.0.1:{pg_port}/{java_db}",
                "SPRING_DATASOURCE_USERNAME": "pir_test",
                "SPRING_DATASOURCE_PASSWORD": "pir_test",
                "SERVER_PORT": str(java_port),
                "SERVER_ADDRESS": "127.0.0.1",
                "TRADEPULSE_JWT_SECRET": "round15-jwt-secret-at-least-32-bytes!!",
                "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": SECRET,
            },
            ["java", "-jar", str(suite.JAR)],
        )
        resources.services.append(java_svc)
        py_svc = suite.start_python_api(
            "python-api",
            dsn(py_db) + "?options=-c%20timezone%3DUTC",
            py_port,
            {"TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": SECRET},
        )
        resources.services.append(py_svc)
        for port in (java_port, py_port):
            suite.wait_health(port)
        suite.log("round15 services healthy: java/python")

        # The candle both sides ingest must already be closed when the flow
        # starts; two buckets of margin keep it closed on the slower side.
        now_ts = int(datetime.now(timezone.utc).timestamp())
        aligned = now_ts - (now_ts % 300)
        open_time = datetime.fromtimestamp(aligned - 600, tz=timezone.utc)
        suite.log(f"round15 ingest open_time={open_time.strftime('%Y-%m-%dT%H:%M:%SZ')}")

        # Identifier and validation probes run before any ingest so every
        # queried instrument is still in the empty state.
        run_identifiers("java", java_port)
        run_identifiers("python", py_port)

        java_obs = run_side("java", java_port, dsn(java_db), open_time)
        py_obs = run_side("python", py_port, dsn(py_db), open_time)

        compare_sides(
            "empty-checkpoints-json",
            json.loads(java_obs["empty_raw"].text, object_pairs_hook=list),
            json.loads(py_obs["empty_raw"].text, object_pairs_hook=list),
        )
        # object_pairs_hook=list keeps key order; compare ordered structure.
        compare_sides(
            "after-checkpoints-normalized",
            checkpoint_view(java_obs["after_raw"], java_obs["after_lag_bounds"]),
            checkpoint_view(py_obs["after_raw"], py_obs["after_lag_bounds"]),
        )

        java_validation = run_validation_parity("java", java_port)
        py_validation = run_validation_parity("python", py_port)
        compare_sides("validation-probes", java_validation, py_validation)

        java_auth = run_auth_parity("java", java_port)
        py_auth = run_auth_parity("python", py_port)
        compare_sides("auth-probes", java_auth, py_auth)

        java_ts = run_timestamp_parity("java", java_port)
        py_ts = run_timestamp_parity("python", py_port)
        compare_sides("raw-timestamp-probes", java_ts, py_ts)

        for label, db in (("java", java_db), ("python", py_db)):
            counts = db_counts(dsn(db))
            check(counts == (1, 1), f"{label} final read-only counts", str(counts))
        record(f"elapsed={time.time() - started:.1f}s")
        if FAILURES:
            record(f"FAILED checks: {len(FAILURES)}")
            for failure in FAILURES:
                record(f"  - {failure}")
            raise AssertionError(f"{len(FAILURES)} parity checks failed")
        record("ALL PARITY CHECKS PASSED")
    except BaseException as exc:  # noqa: BLE001
        body_failure = exc
        suite.log(f"FAILED {type(exc).__name__}: {exc}")
    finally:
        cleanup_diagnostic = suite.cleanup(resources)
    if body_failure is not None:
        raise body_failure
    if cleanup_diagnostic is not None:
        print(f"CLEANUP FAILED: {cleanup_diagnostic}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
