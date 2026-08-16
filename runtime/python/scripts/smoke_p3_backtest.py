#!/usr/bin/env python3
"""P3 backtest smoke: login → ACTIVE strategy → create job → worker (in-process) → result.

Also exercises followLive: park RUNNING → consume bars after end → cancel.

  export PG_DSN='postgresql://tradepulse:tradepulse@HOST:5432/tradepulse'
  export API_BASE='http://127.0.0.1:8080'
  python scripts/smoke_p3_backtest.py
"""

from __future__ import annotations

import json
import os
import sys
import threading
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


def _iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def main() -> int:
    api = (_env("API_BASE") or "http://127.0.0.1:8080").rstrip("/")
    email = _env("SMOKE_EMAIL", "guojiawei@tradepulse.local")
    password = _env("SMOKE_PASSWORD", "123456")
    dsn = _env("PG_DSN")
    if not dsn:
        print("PG_DSN required", file=sys.stderr)
        return 2

    os.environ.setdefault("FOLLOW_LIVE_POLL_SEC", "0.3")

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

    job = _api(
        "POST",
        f"{api}/api/v1/backtests",
        token=token,
        body={
            "strategyPublicId": strat["publicId"],
            "instrumentId": instrument_id,
            "interval": interval,
            "startTime": _iso(t0),
            "endTime": _iso(t1),
            "initialCash": "10000",
            "allowGaps": True,
        },
    )
    print("job", job["publicId"], job["status"], "followLive", job.get("followLive"))
    assert job["status"] == "PENDING"
    assert job.get("followLive") is False

    with btdb.connect(dsn) as conn:
        claimed = btdb.claim_public_id(conn, job["publicId"], "smoke-p3")
        if claimed is not None:
            run_job(conn, claimed, runner_id="smoke-p3")
        else:
            print("job already claimed by external worker; waiting")

    deadline = time.time() + 120
    detail = None
    while time.time() < deadline:
        detail = _api("GET", f"{api}/api/v1/backtests/{job['publicId']}", token=token)
        if detail["status"] in ("SUCCEEDED", "FAILED", "CANCELLED"):
            break
        time.sleep(0.5)
    assert detail is not None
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

    # --- followLive: leave last bar for incremental tail ---
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT open_time
                FROM candles
                WHERE instrument_id = %s AND interval = %s
                  AND open_time >= %s AND open_time <= %s
                ORDER BY open_time DESC
                OFFSET 1 LIMIT 1
                """,
                (instrument_id, interval, t0, t1),
            )
            mid = cur.fetchone()
    if mid is None:
        print("followLive SKIP: not enough bars in window")
        print("SMOKE OK")
        return 0

    end_hist: datetime = mid["open_time"]
    live_job = _api(
        "POST",
        f"{api}/api/v1/backtests",
        token=token,
        body={
            "strategyPublicId": strat["publicId"],
            "instrumentId": instrument_id,
            "interval": interval,
            "startTime": _iso(t0),
            "endTime": _iso(end_hist),
            "initialCash": "10000",
            "allowGaps": True,
            "followLive": True,
        },
    )
    print(
        "live job",
        live_job["publicId"],
        live_job["status"],
        "followLive",
        live_job.get("followLive"),
    )
    assert live_job.get("followLive") is True

    err_box: list[BaseException] = []
    th: threading.Thread | None = None

    with btdb.connect(dsn) as conn:
        claimed = btdb.claim_public_id(conn, live_job["publicId"], "smoke-live")
    if claimed is not None:

        def _worker() -> None:
            try:
                with btdb.connect(dsn) as wconn:
                    # re-load as RUNNING row (already claimed)
                    with wconn.cursor() as cur:
                        cur.execute(
                            "SELECT * FROM backtest_jobs WHERE public_id = %s::uuid",
                            (live_job["publicId"],),
                        )
                        row = cur.fetchone()
                    if row is None:
                        raise RuntimeError("followLive job missing after claim")
                    run_job(wconn, dict(row), runner_id="smoke-live")
            except BaseException as exc:  # noqa: BLE001
                err_box.append(exc)

        th = threading.Thread(target=_worker, name="smoke-follow-live", daemon=True)
        th.start()
    else:
        print("followLive job claimed by external worker; waiting")

    hist_bars = None
    saw_live = False
    deadline = time.time() + 90
    while time.time() < deadline:
        if err_box:
            raise RuntimeError(f"followLive worker failed: {err_box[0]}")
        d = _api("GET", f"{api}/api/v1/backtests/{live_job['publicId']}", token=token)
        if d["status"] == "FAILED":
            raise RuntimeError(f"followLive job FAILED: {d.get('errorMessage')}")
        if d["status"] == "CANCELLED":
            raise RuntimeError("followLive job CANCELLED unexpectedly")
        if d["status"] == "SUCCEEDED":
            raise RuntimeError(
                "followLive job became SUCCEEDED (worker may lack followLive support)"
            )
        if d["status"] == "RUNNING" and d.get("barCount") is not None:
            if hist_bars is None:
                hist_bars = int(d["barCount"])
                print("parked RUNNING barCount", hist_bars)
            elif int(d["barCount"]) > hist_bars:
                saw_live = True
                print("incremental barCount", d["barCount"])
                break
        time.sleep(0.4)

    cancelled = _api(
        "POST",
        f"{api}/api/v1/backtests/{live_job['publicId']}/cancel",
        token=token,
    )
    print("cancel status", cancelled["status"])
    if cancelled["status"] != "CANCELLED":
        raise RuntimeError(f"expected CANCELLED got {cancelled}")

    if th is not None:
        th.join(timeout=10)
    if err_box:
        raise RuntimeError(f"followLive worker after cancel: {err_box[0]}")
    if not saw_live:
        raise RuntimeError("followLive did not consume bars after historical end")

    live_result = _api(
        "GET",
        f"{api}/api/v1/backtests/{live_job['publicId']}/result",
        token=token,
    )
    print("live result equity", live_result["equity"])
    print("SMOKE OK")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"SMOKE FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
