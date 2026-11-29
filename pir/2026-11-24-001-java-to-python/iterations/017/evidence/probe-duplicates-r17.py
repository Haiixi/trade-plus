"""Round 17 dual-side duplicate-field binding probe for /checkpoints (read-only).

Loads the shipped round 15 suite (importlib), redirects its evidence
directory into this round's folder, wraps run_side (capturing the original
first) and fires the raw-byte bodies below at both the real Java jar and
the Python API. Duplicate JSON keys cannot travel through dicts, so every
probe body in the R/X/K groups is an exact byte literal. Groups:

- R: the six raw inputs from the round 16 independent review.
- X: duplicate-field neighbours (binding order, final value, unknown keys).
- K: key case variants (Java decides whether binding is case-insensitive).
- regression: the 50 round 16 matrix cases verbatim, plus the DST sample.

Every probe is read-only: checkpoint queries never write, SQL row counts
are sampled once before and once after all probe requests (expected (1,1))
and an independent listener must observe zero ``candle_updated``
notifications during the probes. The Python database session timezone is
selected with PIR17_PY_SESSION_TZ (default: keep the suite's UTC DSN; e.g.
America/New_York for the DST fold probe). The JSON output path is the only
argument; the exit code is non-zero when either side of the matrix or the
DST observation disagrees.

Usage (repository root):
  runtime/python/.venv/bin/python -B \\
    pir/2026-11-24-001-java-to-python/iterations/017/evidence/probe-duplicates-r17.py \\
    pir/2026-11-24-001-java-to-python/iterations/017/evidence/probe-before-utc.json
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

spec = importlib.util.spec_from_file_location("round15_suite_r17", ROUND15)
r15 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r15)

BASE = {"venue": "BINANCE", "productType": "SPOT", "symbols": ["BTCUSDT"]}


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

# R: the six raw inputs from the round 16 independent review, byte for byte.
R_CASES: list[tuple[str, bytes]] = [
    ("R1-single-valid-value", b'{"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'),
    (
        "R2-valid-repeated-venue-before",
        b'{"venue":"OKX","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ),
    (
        "R3-invalid-then-valid-venue",
        b'{"venue":{},"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ),
    (
        "R4-invalid-then-valid-symbols",
        b'{"symbols":"BTCUSDT","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}',
    ),
    (
        "R5-valid-then-invalid-venue",
        b'{"venue":"BINANCE","venue":{},"productType":"SPOT","symbols":["BTCUSDT"]}',
    ),
    (
        "R6-valid-repeated-venue-after",
        b'{"venue":"OKX","productType":"SPOT","symbols":["BTCUSDT"],"venue":"BINANCE"}',
    ),
]

# X: duplicate-field neighbours; every expectation follows the measured Java
# behaviour (each occurrence of a known field binds immediately, the last
# bindable value reaches the service, unknown keys are ignored).
X_CASES: list[tuple[str, bytes]] = [
    ("X1-product-array-first", rb'{"productType":["SPOT"],"productType":"SPOT","venue":"BINANCE","symbols":["BTCUSDT"]}'),
    ("X2-product-object-second", rb'{"productType":"SPOT","productType":{},"venue":"BINANCE","symbols":["BTCUSDT"]}'),
    ("X3-symbols-object-element-first", rb'{"symbols":[{}],"symbols":["BTCUSDT"],"venue":"BINANCE","productType":"SPOT"}'),
    ("X4-symbols-nested-array-second", rb'{"symbols":["BTCUSDT"],"symbols":[["BTCUSDT"]],"venue":"BINANCE","productType":"SPOT"}'),
    ("X5-symbols-object-element-second", rb'{"symbols":["BTCUSDT",{}],"symbols":["BTCUSDT"],"venue":"BINANCE","productType":"SPOT"}'),
    ("X6-unbindable-before-invalid-enum", rb'{"venue":{},"venue":"NOPE","productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("X7-invalid-enum-unbindable-valid", rb'{"venue":"NOPE","venue":{},"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("X8-unbindable-between-valids", rb'{"venue":{},"venue":"OKX","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("X9-three-bindable-venues", rb'{"venue":"BINANCE","venue":"OKX","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("X10-invalid-symbol-then-valid", rb'{"symbols":["bad!"],"symbols":["BTCUSDT"],"venue":"BINANCE","productType":"SPOT"}'),
    ("X11-valid-symbol-then-invalid", rb'{"symbols":["BTCUSDT"],"symbols":["bad!"],"venue":"BINANCE","productType":"SPOT"}'),
    ("X12-final-duplicate-symbols", rb'{"venue":"NOPE","venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT","BTCUSDT"]}'),
    ("X13-null-venue-then-valid", rb'{"venue":null,"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("X14-null-symbols-then-valid", rb'{"symbols":null,"symbols":["BTCUSDT"],"venue":"BINANCE","productType":"SPOT"}'),
    ("X15-valid-venue-then-null", rb'{"venue":"BINANCE","venue":null,"productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("X16-venue-empty-array-first", rb'{"venue":[],"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("X17-unknown-nested-venue-object", rb'{"extra":{"venue":{}},"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("X18-unknown-duplicate-keys", rb'{"x":1,"x":2,"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("X19-product-empty-array-last", rb'{"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"],"productType":[]}'),
    ("X20-symbols-exponent-then-valid", rb'{"symbols":[1e2],"symbols":["BTCUSDT"],"venue":"BINANCE","productType":"SPOT"}'),
    ("X21-exponent-lower-then-upper", rb'{"symbols":[1e2],"venue":"BINANCE","productType":"SPOT","symbols":[1E2]}'),
    ("X22-venue-ascii-space-variants", rb'{"venue":" binance\t","venue":"BINANCE ","productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("X23-venue-string-then-object", rb'{"venue":"BINANCE","venue":{"venue":"BINANCE"},"productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("X24-symbols-object-last", rb'{"venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"],"symbols":{}}'),
    ("X25-every-field-repeated-legal", rb'{"venue":"BINANCE","venue":"BINANCE","productType":"SPOT","productType":"SPOT","symbols":["BTCUSDT"],"symbols":["BTCUSDT"]}'),
]

# K: key case variants. Jackson 3 may match property names insensitively;
# the measured Java answers decide whether Python must align.
K_CASES: list[tuple[str, bytes]] = [
    ("K1-title-case-fields", rb'{"Venue":"BINANCE","ProductType":"SPOT","Symbols":["BTCUSDT"]}'),
    ("K2-upper-case-fields", rb'{"VENUE":"BINANCE","PRODUCTTYPE":"SPOT","SYMBOLS":["BTCUSDT"]}'),
    ("K3-lower-then-title-venue", rb'{"venue":"NOPE","Venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("K4-unbindable-then-title-venue", rb'{"venue":{},"Venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("K5-valid-unbindable-title-venue", rb'{"venue":"BINANCE","venue":{},"Venue":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'),
    ("K6-escaped-venue-key", rb'{"ven\u0075e":"BINANCE","productType":"SPOT","symbols":["BTCUSDT"]}'),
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


def run_group(label: str, port: int, cases: list[tuple[str, bytes]], tag: str) -> dict:
    observed = {}
    for name, payload in cases:
        response = sign_and_read(port, payload)
        observed[name] = summarize(response)
        r15.record(f"{label} {tag} {name}: {observed[name]}")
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
    standard = _original_run_side(label, port, dsn, open_time)
    with psycopg.connect(dsn, autocommit=True) as listener:
        listener.execute("LISTEN candle_updated")
        listener.execute("LISTEN review_complete")
        # Read-only sample #1: before any probe request fires.
        obs["rows before probes"] = r15.db_counts(dsn)
        obs["R group"] = run_group(label, port, R_CASES, "R")
        obs["X group"] = run_group(label, port, X_CASES, "X")
        obs["K group"] = run_group(label, port, K_CASES, "K")
        obs["regression matrix"] = run_group(label, port, CASES, "regression")
        obs["notifications during standalone probes"] = notifications_until_marker(
            listener, dsn
        )
        # Read-only sample #2: after every probe request (not consecutive).
        obs["rows after probes"] = r15.db_counts(dsn)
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

    session_tz = os.environ.get("PIR17_PY_SESSION_TZ")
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
        java = answers.get("java", {})
        py = answers.get("python", {})
        # Every case keeps its verbatim request body next to both responses.
        lookup = dict(R_CASES + X_CASES + K_CASES + CASES)
        details: dict = {}
        mismatches: list[str] = []
        for tag in ("R group", "X group", "K group", "regression matrix"):
            java_group = java.get(tag, {})
            py_group = py.get(tag, {})
            for name in java_group:
                details[name] = {
                    "group": tag,
                    "request": lookup[name].decode("utf-8"),
                    "java": java_group[name],
                    "python": py_group.get(name),
                }
                if java_group[name] != py_group.get(name):
                    mismatches.append(name)
        dst_java = java.get("DST historical checkpoint", {})
        dst_py = py.get("DST historical checkpoint", {})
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
        rows_readonly = all(
            side.get("rows before probes") == (1, 1)
            and side.get("rows after probes") == (1, 1)
            and side.get("notifications during standalone probes") == 0
            for side in (java, py)
        ) if java and py else False
        mismatches.sort()
        record = {
            "python_api_database_session_timezone": session_tz or "UTC",
            "evidence_dir": str(evidence),
            "observations": answers,
            "case_details": details,
            "matrix_parity": not mismatches,
            "matrix_mismatches": mismatches,
            "dst_parity": dst_parity,
            "readonly_parity": rows_readonly,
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
            f"dst_parity={dst_parity} readonly={rows_readonly}"
        )
    ok = (
        rc == 0
        and record["matrix_parity"]
        and record["dst_parity"]
        and record["readonly_parity"]
        and not r15.FAILURES
    )
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    raise SystemExit(main())
