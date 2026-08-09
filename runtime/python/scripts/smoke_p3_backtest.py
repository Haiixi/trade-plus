#!/usr/bin/env python3
"""P3 backtest smoke: login → ACTIVE strategy → create job → worker (in-process) → result.

  export PG_DSN='postgresql://tradepulse:tradepulse@HOST:5432/tradepulse'
  export API_BASE='http://127.0.0.1:8080'
  python scripts/smoke_p3_backtest.py
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import psycopg
from psycopg.rows import dict_row

from tradepulse_runtime.backtest import db as btdb
from tradepulse_runtime.backtest.engine import run_job

UP_BAR = """
def on_bar(ctx):
    b = ctx["bar"]
    if float(b["close"]) > float(b["open"]):
        return {"side": "BUY", "strength": "1.0", "reason": "up-bar"}
    return {"side": "FLAT"}
"""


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


def main() -> int:
    api = (_env("API_BASE") or "http://127.0.0.1:8080").rstrip("/")
    email = _env("SMOKE_EMAIL", "guojiawei@tradepulse.local")
    password = _env("SMOKE_PASSWORD", "123456")
    dsn = _env("PG_DSN")
    if not dsn:
        print("PG_DSN required", file=sys.stderr)
        return 2

    login = _api("POST", f"{api}/api/v1/auth/login", body={"email": email, "password": password})
    token = login["accessToken"]
    print("login OK")

    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.instrument_id, c.interval,
                       MIN(c.open_time) AS t0, MAX(c.open_time) AS t1, COUNT(*) AS n,
                       i.asset_class
                FROM candles c
                JOIN instruments i ON i.instrument_id = c.instrument_id
                WHERE c.interval IN ('1h', '1d')
                GROUP BY c.instrument_id, c.interval, i.asset_class
                HAVING COUNT(*) >= 5
                ORDER BY COUNT(*) DESC
                LIMIT 1
                """
            )
            row = cur.fetchone()
    if not row:
        print("SMOKE SKIP: need instrument with >=5 candles and instruments row", file=sys.stderr)
        return 0

    instrument_id = str(row["instrument_id"])
    interval = str(row["interval"])
    asset_class = str(row["asset_class"])
    t0: datetime = row["t0"]
    t1: datetime = row["t1"]
    # shrink window to last ~48h / ~60d of available data if huge
    if interval == "1h" and t1 - t0 > timedelta(days=3):
        t0 = t1 - timedelta(days=2)
    elif interval == "1d" and t1 - t0 > timedelta(days=90):
        t0 = t1 - timedelta(days=60)
    print(f"using {instrument_id} {interval} bars≈{row['n']}")

    strat = _api(
        "POST",
        f"{api}/api/v1/strategies",
        token=token,
        body={
            "name": f"smoke-bt-{int(time.time())}",
            "assetClass": asset_class,
            "instrumentId": instrument_id,
            "interval": interval,
            "dialect": "PYTHON",
            "sourceText": UP_BAR,
        },
    )
    if strat.get("status") != "ACTIVE":
        raise RuntimeError(f"strategy not ACTIVE: {strat}")
    print("strategy", strat["publicId"], strat["status"])

    def _iso(dt: datetime) -> str:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

    job = _api(
        "POST",
        f"{api}/api/v1/backtests",
        token=token,
        body={
            "strategyPublicId": strat["publicId"],
            "startTime": _iso(t0),
            "endTime": _iso(t1),
            "initialCash": "10000",
            "allowGaps": True,
        },
    )
    print("job", job["publicId"], job["status"])
    assert job["status"] == "PENDING"

    with btdb.connect(dsn) as conn:
        claimed = btdb.claim_public_id(conn, job["publicId"], "smoke-p3")
        if claimed is None:
            raise RuntimeError("failed to claim job by publicId (not PENDING?)")
        run_job(conn, claimed, runner_id="smoke-p3")

    detail = _api("GET", f"{api}/api/v1/backtests/{job['publicId']}", token=token)
    print("detail status", detail["status"], "barCount", detail.get("barCount"))
    if detail["status"] != "SUCCEEDED":
        raise RuntimeError(f"expected SUCCEEDED got {detail}")

    result = _api("GET", f"{api}/api/v1/backtests/{job['publicId']}/result", token=token)
    equity = _api(
        "GET",
        f"{api}/api/v1/backtests/{job['publicId']}/equity?limit=10",
        token=token,
    )
    print("result equity", result["equity"], "trades", result["tradeCount"])
    print("equity points", len(equity["items"]))
    print("SMOKE OK")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"SMOKE FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
