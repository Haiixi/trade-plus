#!/usr/bin/env python3
"""P3.6 PAPER signal smoke: login → account → strategy → execution → signal → FILLED.

  export PG_DSN='postgresql://tradepulse:tradepulse@HOST:5432/tradepulse'
  export API_BASE='http://127.0.0.1:8080'
  python scripts/smoke_p3_paper_signal.py

Risk-limit gate: before placing an order the execution engine asks the Java
backend's internal risk API, so the Java process AND this smoke script's
environment must share the same TRADEPULSE_INTERNAL_TOKEN (set
TRADEPULSE_RISK_API_BASE_URL too when the Java address is not the default
http://127.0.0.1:8080). Without the token the gate fails closed and no
signal order is created. Signal orders are also bound by the risk-limit
matrix (satellite-layer quota, orders-per-day caps, …); when a limit blocks
the order, no order row is created and the script reports SMOKE FAIL: no order.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from tradepulse_runtime.execution_engine import db as exdb
from tradepulse_runtime.execution_engine.engine import process_order
from tradepulse_runtime.execution_engine.signal_flow import handle_signal, make_client_order_id

UP_BAR_SOURCE = '''
def on_bar(ctx):
    b = ctx["bar"]
    if float(b["close"]) > float(b["open"]):
        return {"side": "BUY", "strength": "1.0", "reason": "up-bar"}
    return {"side": "FLAT"}
'''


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


def _iso_z(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def pick_up_bar(conn: psycopg.Connection) -> tuple[str, str, datetime, Decimal]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT instrument_id, interval, open_time, close
            FROM candles
            WHERE close > open
              AND (
                (instrument_id = 'BINANCE:SPOT:BTCUSDT' AND interval = '1d')
                OR (instrument_id = 'BINANCE:SWAP:BTC-USDT' AND interval = '1h')
              )
            ORDER BY
              CASE WHEN instrument_id = 'BINANCE:SPOT:BTCUSDT' THEN 0 ELSE 1 END,
              open_time DESC
            LIMIT 1
            """
        )
        row = cur.fetchone()
    if not row:
        raise RuntimeError("No up-bar candle found; sync candles first")
    return (
        str(row["instrument_id"]),
        str(row["interval"]),
        row["open_time"],
        Decimal(str(row["close"])),
    )


def main() -> int:
    api = (_env("API_BASE") or "http://127.0.0.1:8080").rstrip("/")
    email = _env("SMOKE_EMAIL", "guojiawei@tradepulse.local")
    password = _env("SMOKE_PASSWORD", "123456")
    dsn = _env("PG_DSN")
    if not dsn:
        print("PG_DSN required", file=sys.stderr)
        return 2

    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        instrument_id, interval, bar_time, close = pick_up_bar(conn)
    print(f"bar {instrument_id} {interval} {_iso_z(bar_time)} close={close}")

    login = _api("POST", f"{api}/api/v1/auth/login", body={"email": email, "password": password})
    token = login["accessToken"]
    print("login OK")

    qty = _env("SMOKE_ORDER_QTY", "0.01")
    assert qty is not None
    # Signal orders have no period tier, so the risk-limit matrix defaults
    # them to the SATELLITE layer quota (~24% of total); a 2x multiplier
    # makes the order 50% of equity and deterministically trips
    # POSITION_CAP / LAYER_CAP_EXCEEDED. 10x keeps notional at ~10%.
    cash = str((Decimal(qty) * close * Decimal("10")).quantize(Decimal("0.01")))
    account = _api(
        "POST",
        f"{api}/api/v1/paper/accounts",
        token=token,
        body={"assetClass": "CRYPTO", "cash": cash},
    )
    account_public_id = account["publicId"]
    print("account", account_public_id, "cash", account["cash"])

    strategy = _api(
        "POST",
        f"{api}/api/v1/strategies",
        token=token,
        body={
            "name": f"smoke-paper-sig-{int(time.time())}",
            "assetClass": "CRYPTO",
            "instrumentId": instrument_id,
            "interval": interval,
            "dialect": "PYTHON",
            "sourceText": UP_BAR_SOURCE,
        },
    )
    strategy_public_id = strategy["publicId"]
    if strategy.get("status") != "ACTIVE":
        raise RuntimeError(f"expected ACTIVE strategy, got {strategy.get('status')}")
    print("strategy", strategy_public_id, strategy["status"])

    subscription = _api(
        "POST",
        f"{api}/api/v1/strategy-subscriptions",
        token=token,
        body={
            "strategyPublicId": strategy_public_id,
            "instrumentId": instrument_id,
            "interval": interval,
        },
    )
    subscription_public_id = subscription["publicId"]
    print("subscription", subscription_public_id)

    updated = _api(
        "PUT",
        f"{api}/api/v1/strategy-subscriptions/{subscription_public_id}/execution",
        token=token,
        body={
            "mode": "PAPER",
            "accountPublicId": account_public_id,
            "qty": qty,
        },
    )
    ex = updated.get("execution") or {}
    if ex.get("mode") != "PAPER" or str(ex.get("qty")) != qty:
        raise RuntimeError(f"execution config mismatch: {ex}")
    print("execution PAPER qty", qty)

    with exdb.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM strategies WHERE public_id = %s::uuid",
                (strategy_public_id,),
            )
            strat_row = cur.fetchone()
            if not strat_row:
                raise RuntimeError("strategy row missing")
            strategy_id = int(strat_row["id"])

            cur.execute(
                "SELECT id FROM strategy_subscriptions WHERE public_id = %s::uuid",
                (subscription_public_id,),
            )
            sub_row = cur.fetchone()
            if not sub_row:
                raise RuntimeError("subscription row missing")
            subscription_id = int(sub_row["id"])

            cur.execute(
                """
                INSERT INTO signals (
                    strategy_id, book_id, instrument_id, interval,
                    side, strength, bar_time, payload, runner_id, subscription_id
                ) VALUES (
                    %s, NULL, %s, %s,
                    'BUY', 1, %s, '{}'::jsonb, 'smoke-p3-paper-signal', %s
                )
                RETURNING id, strategy_id, subscription_id, instrument_id, interval, side, bar_time
                """,
                (strategy_id, instrument_id, interval, bar_time, subscription_id),
            )
            sig = dict(cur.fetchone())
        conn.commit()
        print("signal", sig["id"], "BUY")

        handle_signal(conn, sig)

        coid = make_client_order_id(UUID(subscription_public_id), bar_time)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT public_id, status, strategy_id, client_order_id
                FROM orders
                WHERE client_order_id = %s
                """,
                (coid,),
            )
            order_row = cur.fetchone()
        if order_row is None:
            raise RuntimeError(f"no order for client_order_id={coid}")
        if order_row["strategy_id"] is None:
            raise RuntimeError("order.strategy_id is NULL")
        print("order", order_row["public_id"], order_row["status"], "strategy_id", order_row["strategy_id"])

        claimed = exdb.claim_public_id(conn, str(order_row["public_id"]))
        if claimed is None:
            # Already claimed/processed? re-check status
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT status, strategy_id FROM orders WHERE public_id = %s::uuid",
                    (str(order_row["public_id"]),),
                )
                again = cur.fetchone()
            if again and again["status"] == "FILLED" and again["strategy_id"] is not None:
                print("order already FILLED")
            else:
                raise RuntimeError(f"failed to claim order: {again}")
        else:
            process_order(conn, claimed)

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT status, strategy_id
                FROM orders
                WHERE public_id = %s::uuid
                """,
                (str(order_row["public_id"]),),
            )
            final = cur.fetchone()
            cur.execute(
                """
                SELECT p.strategy_id
                FROM positions p
                JOIN accounts a ON a.id = p.account_id
                WHERE a.public_id = %s::uuid AND p.instrument_id = %s
                """,
                (account_public_id, instrument_id),
            )
            pos = cur.fetchone()

    if final is None or final["status"] != "FILLED":
        raise RuntimeError(f"expected FILLED, got {final}")
    if final["strategy_id"] is None:
        raise RuntimeError("FILLED order missing strategy_id")
    if pos is None or pos["strategy_id"] is None:
        raise RuntimeError(f"position strategy_id missing: {pos}")
    if int(pos["strategy_id"]) != int(final["strategy_id"]):
        raise RuntimeError(
            f"position.strategy_id={pos['strategy_id']} != order.strategy_id={final['strategy_id']}"
        )

    print("SMOKE OK FILLED strategy_id", final["strategy_id"])
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"SMOKE FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
