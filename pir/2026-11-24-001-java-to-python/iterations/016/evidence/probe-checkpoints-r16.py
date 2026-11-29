"""Round 16 dual-side input-matrix probe for /checkpoints (read-only).

Loads the shipped round 15 suite (importlib), redirects its evidence
directory into this round's folder, wraps run_side and fires the input
matrix below at both the real Java jar and the Python API. Every probe is
read-only: checkpoint queries never write, and the single accepted /candles
observation reuses the flow candle verbatim, so any accepted upsert is a
no-op. The Python database session timezone is selected with
PIR16_PY_SESSION_TZ (default: keep the suite's UTC DSN; e.g.
America/New_York for the DST fold probe). The JSON output path is the only
argument; the exit code is non-zero when either side of the matrix or the
DST observation disagrees.

Usage (repository root):
  runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/016/evidence/probe-checkpoints-r16.py \
    pir/2026-11-24-001-java-to-python/iterations/016/evidence/probe-inputs-before-utc.json
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import psycopg

FOLDER = Path(__file__).resolve().parent
ROUND15 = FOLDER.parents[1] / "015/evidence/run_checkpoints_suite.py"

spec = importlib.util.spec_from_file_location("round15_suite_r16", ROUND15)
r15 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r15)

BASE = {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT"]}
FLOW_CANDLE = None  # filled per side from the suite flow's open_time


def body(**overrides) -> bytes:
    payload = dict(BASE)
    payload.update(overrides)
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()


def symbols_body(symbols_text: str) -> bytes:
    """Body whose ``symbols`` token stays verbatim (lexical form matters)."""
    return (
        '{"venue":"BINANCE","productType":"SPOT","symbols":' + symbols_text + "}"
    ).encode()


def token_body(payload: dict, placeholder: str, token: str) -> bytes:
    """JSON body with one verbatim token spliced in place of ``placeholder``."""
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    assert text.count(placeholder) == 1
    return text.replace(placeholder, token).encode()


SYMBOLS_DESC = [f"A{i}USDT" for i in reversed(range(100))]

CASES: list[tuple[str, bytes]] = [
    # B: DTO binding failures (structured values cannot bind to String).
    ("B1-venue-object", body(venue={})),
    ("B2-product-array", body(productType=["SPOT"])),
    ("B3-binding-before-validation", body(venue={}, productType="NOPE", symbols=[])),
    ("B4-venue-invalid-symbols-element", body(venue="NOPE", productType="SPOT", symbols=[{}])),
    ("B5-venue-symbols-string", body(venue="NOPE", productType="SPOT", symbols="BTCUSDT")),
    ("B6-symbols-nested-array", body(symbols=[["BTCUSDT"]])),
    ("B7-venue-object-nonempty", body(venue={"a": 1})),
    ("B8-product-object", body(productType={"x": []})),
    ("B9-symbols-exponent-then-object", symbols_body('[1e2,{}]')),
    # E: empty containers on String fields/elements (Java behaviour rules here).
    ("E1-venue-empty-array", body(venue=[])),
    ("E2-product-empty-array", body(productType=[])),
    ("E3-symbols-empty-array-element", body(symbols=[[]])),
    ("E4-symbols-empty-object-element", body(symbols=[{}])),
    # S: scalars bind, then reach the service validation.
    ("S1-venue-integer", body(venue=1)),
    ("S2-venue-true", body(venue=True)),
    ("S3-venue-null", body(venue=None)),
    ("S4-venue-exponent-token", token_body({**BASE, "venue": "@T"}, '"@T"', "1e2")),
    ("S5-product-integer", body(productType=5)),
    (
        "S6-ascii-trimmed-identifiers",
        body(venue=" binance\t", productType=" swap ", symbols=[" btc-usdt "]),
    ),
    ("S7-okx-nbsp-symbol", body(venue="OKX", symbols=["\u00a0BTC-USDT\u00a0"])),
    # N: numeric/boolean/null lexical forms inside symbols (verbatim tokens).
    ("N1-exponent-lower", symbols_body("[1e2]")),
    ("N2-exponent-upper", symbols_body("[1E2]")),
    ("N3-decimal-fraction", symbols_body("[1.50]")),
    ("N4-negative-zero", symbols_body("[-0]")),
    ("N5-zero", symbols_body("[0]")),
    ("N6-integer", symbols_body("[123]")),
    ("N7-true", symbols_body("[true]")),
    ("N7b-false", symbols_body("[false]")),
    ("N8-null", symbols_body("[null]")),
    ("N9-large-exponent", symbols_body("[1e400]")),
    ("N10-25-digit-integer", symbols_body("[1234567890123456789012345]")),
    ("N11-40-digit-integer", symbols_body("[" + "1" * 40 + "]")),
    ("N12a-nan", symbols_body("[NaN]")),
    ("N12b-infinity", symbols_body("[Infinity]")),
    ("N12c-negative-infinity", symbols_body("[-Infinity]")),
    # W: Java String.trim() keeps every code point above U+0020.
    ("W1-nbsp-wrapped", body(symbols=["\u00a0BTCUSDT\u00a0"])),
    ("W2-nbsp-inside", body(symbols=["BTC\u00a0USDT"])),
    ("W3-en-quad-wrapped", body(symbols=["\u2000BTCUSDT\u2000"])),
    ("W4-ideographic-space-wrapped", body(symbols=["\u3000BTCUSDT\u3000"])),
    ("W5-nextline-wrapped", body(symbols=["\u0085BTCUSDT\u0085"])),
    ("W6-zero-width-prefix", body(symbols=["\u200bTCUSDT"])),
    ("W12-nul-inside", body(symbols=["BTC\u0000USDT"])),
    ("W7-controls-wrapped", body(symbols=["\t\n\u0000BTCUSDT\r\u000b\f"])),
    ("W8-control-range-wrapped", body(symbols=["\u001fBTCUSDT\u001c"])),
    ("W9-mixed-case-spaces", body(symbols=[" BtcUsdt "])),
    ("W10-ascii-trim-duplicate", body(symbols=[" btcusdt ", "BTCUSDT"])),
    ("W11-nbsp-suffix-duplicate", body(symbols=["BTCUSDT\u00a0", "BTCUSDT"])),
    # D: duplicate JSON object keys, last value wins.
    (
        "D-duplicate-venue-keys",
        b'{"venue":"OKX","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ),
    # Z: scale and request order.
    ("Z1-100-reversed-order", body(symbols=SYMBOLS_DESC)),
    ("Z2-101-symbols", body(symbols=[f"A{i}USDT" for i in range(101)])),
]


def sign_and_read(port: int, payload: bytes):
    return r15.raw_post(port, r15.CHECKPOINTS_PATH, payload)


def summarize(response):
    data = response.json()
    if "items" in data:
        return [
            response.status_code,
            [[item.get("symbol"), item.get("instrumentId")] for item in data["items"]],
        ]
    return [response.status_code, data.get("code", data.get("error")), data.get("message")]


def notifications_until_marker(listener, dsn):
    with psycopg.connect(dsn, autocommit=True) as sender:
        sender.execute("NOTIFY review_complete")
    events = []
    for notification in listener.notifies(timeout=5):
        if notification.channel == "review_complete":
            return len(events)
        events.append(notification.channel)
    raise RuntimeError("notification observation timed out")


def run_matrix(label: str, port: int) -> dict:
    observed = {}
    for name, payload in CASES:
        response = sign_and_read(port, payload)
        observed[name] = summarize(response)
        r15.record(f"{label} matrix {name}: {observed[name]}")
    return observed


def candles_binding_observation(label: str, port: int, open_time: datetime) -> dict:
    """Optional /candles observations; every accepted write is a no-op upsert.

    The candle reuses the flow's open_time and values verbatim, so a batch
    that passes validation only conflicts identically (changed=0, no notify).
    """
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
    batch = {"venue": "BINANCE", "productType": "SPOT", "candles": [candle]}
    probes = {
        "identical duplicate candles": json.dumps(
            {**batch, "candles": [candle, dict(candle)]},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode(),
        "structured venue": body(venue={}),
        "symbol object elements": json.dumps(
            {**batch, "candles": [{**candle, "symbol": {}}, {**candle, "symbol": {}}]},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode(),
        "transport array": json.dumps(
            {**batch, "candles": [{**candle, "transport": ["REST"]}]},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode(),
        "symbol nbsp": json.dumps(
            {**batch, "candles": [{**candle, "symbol": "\u00a0BTCUSDT\u00a0"}]},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode(),
        "transport nbsp": json.dumps(
            {**batch, "candles": [{**candle, "transport": "\u00a0REST\u00a0"}]},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode(),
        "symbol exponent token": token_body(
            {**batch, "candles": [{**candle, "symbol": "@T"}]}, '"@T"', "1e2"
        ),
        "candles string": json.dumps(
            {**batch, "candles": "BTCUSDT"}, ensure_ascii=False, separators=(",", ":")
        ).encode(),
        "candles array of string": json.dumps(
            {**batch, "candles": ["BTCUSDT"]}, ensure_ascii=False, separators=(",", ":")
        ).encode(),
        "candles null element": json.dumps(
            {**batch, "candles": [None]}, ensure_ascii=False, separators=(",", ":")
        ).encode(),
    }
    observed = {}
    for name, payload in probes.items():
        response = r15.raw_post(port, r15.CANDLES_PATH, payload)
        observed[name] = r15.error_view(response)
        r15.record(f"{label} candles-observation {name}: {observed[name]}")
    return observed


def dst_checkpoint_probe(label: str, port: int, dsn: str, open_time: datetime, obs: dict) -> None:
    bar = datetime.fromisoformat("2026-11-01T06:25:00+00:00")
    with psycopg.connect(dsn, autocommit=True) as seed:
        changed = seed.execute(
            "UPDATE candles SET open_time=%s WHERE interval='5m' AND instrument_id=%s",
            (bar, "BINANCE:SPOT:BTCUSDT"),
        )
        assert changed.rowcount == 1
        try:
            low = int(time.time()) - int(bar.timestamp()) - 300
            row = sign_and_read(port, body()).json()["items"][0]
            high = int(time.time()) - int(bar.timestamp()) - 300
            obs["DST historical checkpoint"] = {
                "latest": row["latestOpenTime"],
                "missing": row["missingBarsIn72h"],
                "lag": row["lagSeconds"],
                "expected_range": [low, high],
                "excess_range": [row["lagSeconds"] - high, row["lagSeconds"] - low],
                "in_range": low <= row["lagSeconds"] <= high,
                "latest_ok": row["latestOpenTime"] == "2026-11-01T06:25:00Z",
            }
            r15.record(f"{label} DST historical checkpoint: {obs['DST historical checkpoint']}")
        finally:
            seed.execute(
                "UPDATE candles SET open_time=%s WHERE interval='5m' AND instrument_id=%s",
                (open_time, "BINANCE:SPOT:BTCUSDT"),
            )


answers: dict = {}
_original_run_side = r15.run_side  # captured before observe replaces it


def observe(label: str, port: int, dsn: str, open_time: datetime) -> dict:
    obs: dict = {}
    with psycopg.connect(dsn, autocommit=True) as listener:
        listener.execute("LISTEN candle_updated")
        listener.execute("LISTEN review_complete")
        obs["counts before probes"] = r15.db_counts(dsn)
        standard = _original_run_side(label, port, dsn, open_time)
        obs["notifications during original client flow incl. ingest"] = (
            notifications_until_marker(listener, dsn)
        )
        obs["input matrix"] = run_matrix(label, port)
        obs["candles binding observations"] = candles_binding_observation(
            label, port, open_time
        )
        obs["notifications during standalone queries"] = notifications_until_marker(
            listener, dsn
        )
        before = r15.db_counts(dsn)
        obs["rows before and after standalone queries"] = [before, r15.db_counts(dsn)]
    dst_checkpoint_probe(label, port, dsn, open_time, obs)
    answers[label] = obs
    return standard


def main() -> int:
    output_path = Path(sys.argv[1])
    # The import created the round 15 evidence run directory; move the suite's
    # evidence home into this round's folder before anything else starts.
    r15.suite.EVIDENCE.rmdir()
    evidence = FOLDER / f"run-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{uuid.uuid4().hex[:6]}"
    evidence.mkdir(parents=True)
    r15.suite.EVIDENCE = evidence

    session_tz = os.environ.get("PIR16_PY_SESSION_TZ")
    if session_tz:
        start_python = r15.suite.start_python_api

        def start_with_timezone(name, dsn, port, settings):
            assert "timezone%3DUTC" in dsn
            replaced = dsn.replace("timezone%3DUTC", "timezone%3D" + quote(session_tz, safe=""))
            return start_python(name, replaced, port, settings)

        r15.suite.start_python_api = start_with_timezone
    r15.run_side = observe

    rc = 0
    record: dict = {}
    try:
        rc = r15.main()
    finally:
        java_matrix = answers.get("java", {}).get("input matrix", {})
        py_matrix = answers.get("python", {}).get("input matrix", {})
        mismatches = sorted(name for name in java_matrix if java_matrix[name] != py_matrix.get(name))
        dst_java = answers.get("java", {}).get("DST historical checkpoint", {})
        dst_py = answers.get("python", {}).get("DST historical checkpoint", {})
        dst_parity = bool(
            dst_java
            and dst_py
            and dst_java.get("in_range")
            and dst_py.get("in_range")
            and dst_java.get("latest_ok")
            and dst_py.get("latest_ok")
            and dst_java.get("latest") == dst_py.get("latest")
            and dst_java.get("missing") == dst_py.get("missing")
        )
        record = {
            "python_api_database_session_timezone": session_tz or "UTC",
            "evidence_dir": str(evidence),
            "observations": answers,
            "matrix_parity": not mismatches,
            "matrix_mismatches": mismatches,
            "dst_parity": dst_parity,
            "baseline_pass_checks": sum(
                line.startswith("[PASS]") for line in r15.RESULTS
            ),
            "baseline_failures": r15.FAILURES,
        }
        output_path.write_text(
            json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(
            f"matrix parity={record['matrix_parity']} mismatches={mismatches} "
            f"dst_parity={dst_parity}"
        )
    ok = (
        rc == 0
        and record["matrix_parity"]
        and record["dst_parity"]
        and not r15.FAILURES
    )
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    raise SystemExit(main())
