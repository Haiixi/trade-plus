#!/usr/bin/env python3
"""P2 end-to-end smoke: login → up-bar → BUY → idempotent → ERROR/resume.

Usage (from runtime/python, package installed editable):

  export PG_DSN='postgresql://tradepulse:tradepulse@HOST:5432/tradepulse'
  # Prefer runtime_sandbox when DBA has created the role (see create_runtime_sandbox_role.sql).
  export API_BASE='http://127.0.0.1:8080'
  export SMOKE_EMAIL='guojiawei@tradepulse.local'
  export SMOKE_PASSWORD='123456'
  python scripts/smoke_p2_signal.py

Modes (--mode):
  in-process (default): call handle_candle here; no separate runner required.
  notify-only: pg_notify candle_updated; requires an external runner LISTENing on PG
    (python -m tradepulse_runtime.strategy_runner.main in another terminal).

  --skip-error-path: omit hang→ERROR/resume check (included by default).

Long-lived runner (separate terminal; LISTEN + sweep):

  PG_DSN=… RUNNER_ID=local-1 python -m tradepulse_runtime.strategy_runner.main

Risk-limit gate: before placing an order the execution engine asks the Java
backend's internal risk API, so the Java process AND this smoke script's
environment must share the same TRADEPULSE_INTERNAL_TOKEN (set
TRADEPULSE_RISK_API_BASE_URL too when the Java address is not the default
http://127.0.0.1:8080). Without the token the gate fails closed and no
signal order is created.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import psycopg
from psycopg.rows import dict_row

from tradepulse_runtime.strategy_runner.engine import handle_candle
from tradepulse_runtime.strategy_runner.registry import StrategyRegistry

UP_BAR_SOURCE = '''
def on_bar(ctx):
    b = ctx["bar"]
    if float(b["close"]) > float(b["open"]):
        return {"side": "BUY", "strength": "1.0", "reason": "up-bar"}
    return {"side": "FLAT"}
'''

HANG_SOURCE = '''
def on_bar(ctx):
    while True:
        pass
'''


def _env(name: str, default: str | None = None) -> str | None:
    val = os.environ.get(name)
    if val is None or val == "":
        return default
    return val


def _api_json(
    method: str,
    url: str,
    *,
    token: str | None = None,
    body: dict[str, Any] | None = None,
) -> Any:
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=30) as resp:
            raw = resp.read()
            if not raw:
                return None
            return json.loads(raw.decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {url} → HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"{method} {url} failed: {exc}") from exc


def _iso_z(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def resolve_pg_dsn(explicit: str | None) -> tuple[str, str]:
    """Return (dsn, note). Prefer runtime_sandbox DSN if role exists."""
    if explicit:
        return explicit, "PG_DSN from env/flag"
    sandbox = _env("PG_DSN_SANDBOX")
    app = _env(
        "PG_DSN",
        "postgresql://tradepulse:tradepulse@117.72.111.152:5432/tradepulse",
    )
    assert app is not None
    try:
        with psycopg.connect(app) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM pg_roles WHERE rolname = 'runtime_sandbox'"
                )
                exists = cur.fetchone() is not None
    except Exception as exc:  # noqa: BLE001
        return app, f"using app DSN (role check failed: {exc})"

    if exists and sandbox:
        return sandbox, "using PG_DSN_SANDBOX (runtime_sandbox)"
    if exists:
        # Convention: same host/db, user runtime_sandbox
        from urllib.parse import urlparse, urlunparse

        u = urlparse(app)
        netloc = u.netloc
        if "@" in netloc:
            hostpart = netloc.rsplit("@", 1)[1]
        else:
            hostpart = netloc
        pwd = _env("RUNTIME_SANDBOX_PASSWORD", "tradepulse_sandbox")
        sand_netloc = f"runtime_sandbox:{pwd}@{hostpart}"
        sand_dsn = urlunparse(
            (u.scheme, sand_netloc, u.path, u.params, u.query, u.fragment)
        )
        try:
            with psycopg.connect(sand_dsn) as conn:
                conn.execute("SELECT 1")
            return sand_dsn, "using auto runtime_sandbox DSN"
        except Exception as exc:  # noqa: BLE001
            return (
                app,
                f"runtime_sandbox exists but connect failed ({exc}); "
                "using app DSN — isolation assert SKIPPED",
            )
    return (
        app,
        "runtime_sandbox role missing — using app DSN; "
        "isolation assert SKIPPED pending DBA "
        "(tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql)",
    )


def pick_up_bar(
    conn: psycopg.Connection,
    instrument_id: str | None,
    interval: str | None,
) -> tuple[str, str, datetime]:
    """Pick (instrument_id, interval, open_time) where close > open."""
    with conn.cursor(row_factory=dict_row) as cur:
        if instrument_id and interval:
            cur.execute(
                """
                SELECT instrument_id, interval, open_time, open, close
                FROM candles
                WHERE instrument_id = %s AND interval = %s AND close > open
                ORDER BY open_time DESC
                LIMIT 1
                """,
                (instrument_id, interval),
            )
        else:
            # Prefer known seed instruments with data
            cur.execute(
                """
                SELECT instrument_id, interval, open_time, open, close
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
        raise RuntimeError(
            "No up-bar (close > open) found; set INSTRUMENT_ID / INTERVAL or sync candles"
        )
    return row["instrument_id"], row["interval"], row["open_time"]


def check_sandbox_permissions(app_dsn: str) -> list[str]:
    """Attempt SET ROLE / permission checks. Returns skip/pass notes."""
    notes: list[str] = []
    with psycopg.connect(app_dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = 'runtime_sandbox'")
            if cur.fetchone() is None:
                notes.append(
                    "SKIP permission assert: role runtime_sandbox does not exist "
                    "(needs CREATEROLE + create_runtime_sandbox_role.sql)"
                )
                return notes
            try:
                cur.execute(
                    """
                    INSERT INTO strategies (
                        public_id, user_id, name, asset_class,
                        instrument_id, interval, status
                    )
                    SELECT gen_random_uuid(), u.id, 'smoke-perm-assert', 'CRYPTO',
                           'SMOKE:PERM', '1h', 'PAUSED'
                    FROM users u
                    LIMIT 1
                    RETURNING id
                    """
                )
                row = cur.fetchone()
                if row is None:
                    notes.append("SKIP permission assert: no users row for dummy strategy")
                    conn.rollback()
                    return notes
                strategy_id = row[0]
                cur.execute("SET ROLE runtime_sandbox")
            except Exception as exc:  # noqa: BLE001
                conn.rollback()
                notes.append(f"SKIP SET ROLE runtime_sandbox: {exc}")
                return notes
            # 预期失败的语句会让事务进入中止状态：用保存点包住，回滚到保存点后才能继续后面的检查
            cur.execute("SAVEPOINT perm_probe")
            try:
                cur.execute("SELECT 1 FROM users LIMIT 1")
                notes.append("FAIL: SELECT users should be denied under runtime_sandbox")
            except Exception:
                notes.append("PASS: SELECT users denied under runtime_sandbox")
            cur.execute("ROLLBACK TO SAVEPOINT perm_probe")
            try:
                cur.execute(
                    """
                    INSERT INTO signals (
                        strategy_id, book_id, instrument_id, interval,
                        side, strength, bar_time, payload, runner_id
                    ) VALUES (
                        %s, NULL, 'SMOKE:PERM', '1h',
                        'BUY', 1, '1970-01-01T00:00:00Z', '{}'::jsonb, 'smoke-perm'
                    )
                    """,
                    (strategy_id,),
                )
                notes.append("PASS: INSERT signals allowed under runtime_sandbox")
            except Exception as exc:  # noqa: BLE001
                notes.append(f"FAIL: INSERT signals under runtime_sandbox: {exc}")
            cur.execute("RESET ROLE")
            conn.rollback()
    return notes


def count_signals(api_base: str, token: str, public_id: str) -> int:
    data = _api_json(
        "GET",
        f"{api_base}/api/v1/strategies/{public_id}/signals?limit=100",
        token=token,
    )
    items = data.get("items") if isinstance(data, dict) else None
    return len(items or [])


def poll_buy(
    api_base: str, token: str, public_id: str, *, timeout_s: float = 10.0
) -> list[dict[str, Any]]:
    deadline = time.monotonic() + timeout_s
    last: list[dict[str, Any]] = []
    while time.monotonic() < deadline:
        data = _api_json(
            "GET",
            f"{api_base}/api/v1/strategies/{public_id}/signals?limit=100",
            token=token,
        )
        items = list((data or {}).get("items") or [])
        last = items
        if any(i.get("side") == "BUY" for i in items):
            return items
        time.sleep(0.25)
    raise RuntimeError(
        f"No BUY signal within {timeout_s}s; last items={json.dumps(last)[:500]}"
    )


def notify_candle(
    conn: psycopg.Connection, instrument_id: str, interval: str, open_time: datetime
) -> None:
    payload = json.dumps(
        {
            "instrumentId": instrument_id,
            "interval": interval,
            "openTime": _iso_z(open_time),
        }
    )
    with conn.cursor() as cur:
        cur.execute("SELECT pg_notify('candle_updated', %s)", (payload,))
    conn.commit()


def run_in_process(
    dsn: str, instrument_id: str, interval: str, open_time: datetime
) -> int | None:
    registry = StrategyRegistry()
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        registry.refresh(conn)
        n = handle_candle(
            conn,
            registry,
            instrument_id,
            interval,
            open_time,
            bars_window=300,
            runner_id="smoke-p2",
            exec_timeout=2.0,
        )
    return n


def main() -> int:
    parser = argparse.ArgumentParser(description="P2 strategy→signal smoke")
    parser.add_argument(
        "--mode",
        choices=("in-process", "notify-only"),
        default="in-process",
        help="in-process: call handle_candle here; notify-only: pg_notify for external runner",
    )
    parser.add_argument(
        "--skip-error-path",
        action="store_true",
        help="skip hang→ERROR/resume path (included by default)",
    )
    parser.add_argument("--api-base", default=_env("API_BASE", "http://127.0.0.1:8080"))
    parser.add_argument("--pg-dsn", default=None)
    args = parser.parse_args()

    api_base = (args.api_base or "").rstrip("/")
    email = _env("SMOKE_EMAIL", "guojiawei@tradepulse.local")
    password = _env("SMOKE_PASSWORD", "123456")
    assert email and password

    dsn, dsn_note = resolve_pg_dsn(args.pg_dsn or _env("PG_DSN"))
    print(f"[dsn] {dsn_note}")
    # Redact password in log
    safe = dsn
    if "@" in dsn and "://" in dsn:
        pre, post = dsn.split("://", 1)
        if "@" in post:
            creds, host = post.split("@", 1)
            user = creds.split(":", 1)[0]
            safe = f"{pre}://{user}:***@{host}"
    print(f"[dsn] {safe}")

    # 权限检查必须针对本次冒烟使用的库：优先 PG_DSN_APP，其次 PG_DSN，最后才是历史默认值
    app_dsn = _env("PG_DSN_APP") or _env("PG_DSN") or (
        "postgresql://tradepulse:tradepulse@117.72.111.152:5432/tradepulse"
    )
    assert app_dsn
    perm_notes = check_sandbox_permissions(app_dsn)
    for note in perm_notes:
        print(f"[perm] {note}")
    fail_notes = [n for n in perm_notes if n.startswith("FAIL:")]
    if fail_notes:
        raise RuntimeError(
            "sandbox permission check failed: " + "; ".join(fail_notes)
        )

    with psycopg.connect(app_dsn, row_factory=dict_row) as conn:
        instrument_id, interval, open_time = pick_up_bar(
            conn,
            _env("INSTRUMENT_ID"),
            _env("INTERVAL"),
        )
    print(f"[bar] {instrument_id} {interval} {_iso_z(open_time)} (close>open)")

    login = _api_json(
        "POST",
        f"{api_base}/api/v1/auth/login",
        body={"email": email, "password": password},
    )
    token = login["accessToken"]
    print(f"[auth] logged in as {email}")

    name = f"smoke-up-bar-{int(time.time())}"
    created = _api_json(
        "POST",
        f"{api_base}/api/v1/strategies",
        token=token,
        body={
            "name": name,
            "assetClass": "CRYPTO",
            "instrumentId": instrument_id,
            "interval": interval,
            "dialect": "PYTHON",
            "sourceText": UP_BAR_SOURCE,
        },
    )
    public_id = created["publicId"]
    status = created.get("status")
    print(f"[strategy] {public_id} status={status}")
    if status != "ACTIVE":
        raise RuntimeError(f"expected ACTIVE, got {status}: {created}")

    mounted = _api_json(
        "POST",
        f"{api_base}/api/v1/strategy-subscriptions",
        token=token,
        body={
            "strategyPublicId": public_id,
            "instrumentId": instrument_id,
            "interval": interval,
        },
    )
    print(f"[subscription] {mounted.get('publicId')} {instrument_id} {interval}")

    # Allow strategy_changed notify / registry lag
    time.sleep(0.5)

    if args.mode == "in-process":
        n = run_in_process(dsn, instrument_id, interval, open_time)
        print(f"[runner] in-process handle_candle → {n} signal(s) attempted")
    else:
        with psycopg.connect(app_dsn) as conn:
            notify_candle(conn, instrument_id, interval, open_time)
        print("[runner] pg_notify candle_updated sent (external runner must be LISTENing)")

    items = poll_buy(api_base, token, public_id, timeout_s=10.0)
    print(f"[signals] BUY seen; count={len(items)} side={items[0].get('side')}")

    before = len(items)
    if args.mode == "in-process":
        run_in_process(dsn, instrument_id, interval, open_time)
    else:
        with psycopg.connect(app_dsn) as conn:
            notify_candle(conn, instrument_id, interval, open_time)
        time.sleep(2.0)
    after = count_signals(api_base, token, public_id)
    if after != before:
        raise RuntimeError(f"idempotency failed: count {before} → {after}")
    print(f"[idempotent] re-trigger ok; count still {after}")

    if not args.skip_error_path:
        hang_name = f"smoke-hang-{int(time.time())}"
        hang = _api_json(
            "POST",
            f"{api_base}/api/v1/strategies",
            token=token,
            body={
                "name": hang_name,
                "assetClass": "CRYPTO",
                "instrumentId": instrument_id,
                "interval": interval,
                "dialect": "PYTHON",
                "sourceText": HANG_SOURCE,
            },
        )
        hang_id = hang["publicId"]
        print(f"[error-path] created hang strategy {hang_id}; triggering 5x…")
        for i in range(5):
            if args.mode == "in-process":
                run_in_process(dsn, instrument_id, interval, open_time)
            else:
                with psycopg.connect(app_dsn) as conn:
                    notify_candle(conn, instrument_id, interval, open_time)
                time.sleep(2.5)
            print(f"[error-path] trigger {i + 1}/5")
        detail = _api_json(
            "GET", f"{api_base}/api/v1/strategies/{hang_id}", token=token
        )
        print(
            f"[error-path] status={detail.get('status')} "
            f"errorCount={detail.get('errorCount')}"
        )
        if detail.get("status") != "ERROR":
            raise RuntimeError(f"expected ERROR after 5 timeouts, got {detail}")
        resumed = _api_json(
            "POST",
            f"{api_base}/api/v1/strategies/{hang_id}/resume",
            token=token,
        )
        print(
            f"[error-path] resume → status={resumed.get('status')} "
            f"errorCount={resumed.get('errorCount')}"
        )
        if resumed.get("status") != "ACTIVE":
            raise RuntimeError(f"expected ACTIVE after resume, got {resumed}")
        if resumed.get("errorCount") != 0:
            raise RuntimeError(
                f"expected errorCount=0 after resume, got {resumed.get('errorCount')}"
            )
        # Pause so leftover hang strategy does not slow later smokes on same bar.
        paused = _api_json(
            "POST",
            f"{api_base}/api/v1/strategies/{hang_id}/pause",
            token=token,
        )
        print(f"[error-path] cleanup pause → status={paused.get('status')}")

    print("SMOKE OK")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"SMOKE FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
