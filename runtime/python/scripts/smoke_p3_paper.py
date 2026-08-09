#!/usr/bin/env python3
"""P3.5 PAPER smoke: login → account → BUY → engine (in-process) → FILLED.

  export PG_DSN='postgresql://tradepulse:tradepulse@HOST:5432/tradepulse'
  export API_BASE='http://127.0.0.1:8080'
  python scripts/smoke_p3_paper.py
"""

from __future__ import annotations

import json
import os
import sys
import time
from decimal import Decimal
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import psycopg
from psycopg.rows import dict_row

from tradepulse_runtime.execution_engine import db as exdb
from tradepulse_runtime.execution_engine.engine import process_order

DEFAULT_INSTRUMENT = "BINANCE:SWAP:BTC-USDT"


def _env(name: str, default: str | None = None) -> str | None:
    val = os.environ.get(name)
    if val is None or val == "":
        return default
    return val


def _api(method: str, url: str, *, token: str | None = None, body: dict | None = None) -> Any:
    data = None if body is None else json.dumps(body).encode()
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=30) as resp:
            raw = resp.read()
            return json.loads(raw.decode()) if raw else None
    except HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise RuntimeError(f"{method} {url} → HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"{method} {url} failed: {exc}") from exc


def resolve_instrument(dsn: str) -> str:
    instrument = _env("INSTRUMENT_ID", DEFAULT_INSTRUMENT)
    assert instrument is not None
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT instrument_id, asset_class
                FROM instruments
                WHERE instrument_id = %s
                """,
                (instrument,),
            )
            row = cur.fetchone()
    if not row:
        print(
            f"SMOKE SKIP: instrument {instrument} not in instruments table",
            file=sys.stderr,
        )
        raise SystemExit(0)
    if str(row["asset_class"]) != "CRYPTO":
        raise RuntimeError(f"expected CRYPTO instrument, got {row}")
    return str(row["instrument_id"])


def main() -> int:
    api = (_env("API_BASE") or "http://127.0.0.1:8080").rstrip("/")
    email = _env("SMOKE_EMAIL", "guojiawei@tradepulse.local")
    password = _env("SMOKE_PASSWORD", "123456")
    dsn = _env("PG_DSN")
    if not dsn:
        print("PG_DSN required", file=sys.stderr)
        return 2

    instrument_id = resolve_instrument(dsn)
    print(f"using instrument {instrument_id}")

    login = _api("POST", f"{api}/api/v1/auth/login", body={"email": email, "password": password})
    token = login["accessToken"]
    print("login OK")

    initial_cash = "10000"
    account = _api(
        "POST",
        f"{api}/api/v1/paper/accounts",
        token=token,
        body={"assetClass": "CRYPTO", "cash": initial_cash},
    )
    account_public_id = account["publicId"]
    print("account", account_public_id, "cash", account["cash"])

    price = _env("SMOKE_ORDER_PRICE", "60000")
    qty = _env("SMOKE_ORDER_QTY", "0.01")
    order = _api(
        "POST",
        f"{api}/api/v1/paper/orders",
        token=token,
        body={
            "accountPublicId": account_public_id,
            "instrumentId": instrument_id,
            "side": "BUY",
            "quantity": qty,
            "price": price,
            "clientOrderId": f"smoke-{int(time.time())}",
        },
    )
    print("order", order["publicId"], order["status"])
    assert order["status"] == "NEW"

    with exdb.connect(dsn) as conn:
        claimed = exdb.claim_public_id(conn, order["publicId"])
        if claimed is None:
            raise RuntimeError("failed to claim order by publicId (not NEW?)")
        process_order(conn, claimed)

    detail = _api(
        "GET",
        f"{api}/api/v1/paper/orders?accountPublicId={account_public_id}",
        token=token,
    )
    items = detail.get("items") or []
    matched = next((i for i in items if i["publicId"] == order["publicId"]), None)
    if matched is None:
        raise RuntimeError("order not found after execution")
    print("order status", matched["status"])
    if matched["status"] != "FILLED":
        raise RuntimeError(f"expected FILLED got {matched}")

    acct = _api("GET", f"{api}/api/v1/paper/accounts/{account_public_id}", token=token)
    expected_cash = Decimal(initial_cash) - Decimal(qty) * Decimal(price)
    actual_cash = Decimal(str(acct["cash"]))
    print("account cash", actual_cash, "expected", expected_cash)
    if actual_cash != expected_cash:
        raise RuntimeError(f"cash mismatch: {actual_cash} != {expected_cash}")

    positions = acct.get("positions") or []
    pos = next((p for p in positions if p["instrumentId"] == instrument_id), None)
    if pos is None:
        raise RuntimeError("expected position after BUY fill")
    print("position qty", pos["quantity"], "avgPrice", pos["avgPrice"])

    print("SMOKE OK")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"SMOKE FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
