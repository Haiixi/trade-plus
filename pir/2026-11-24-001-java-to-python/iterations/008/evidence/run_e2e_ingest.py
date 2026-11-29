"""Round-8 e2e: signed HTTP ingest -> committed notify -> independent runner signal."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg

ROOT = Path("/root/workspace/projects/trade-pulse")
PY = ROOT / "runtime/python/.venv/bin/python"
DB = "pir8_e2e_test"
DSN = f"postgresql://pir_test:pir_test@127.0.0.1:5432/{DB}"
SANDBOX_DSN = (
    f"postgresql://runtime_sandbox:tradepulse_sandbox@127.0.0.1:5432/{DB}"
)
SECRET = "e2e-ingest-secret"
PORT = 8095
BASE = f"http://127.0.0.1:{PORT}"
PATH = "/internal/v1/marketdata/crypto/candles"
INSTRUMENT = "BINANCE:SPOT:BTCUSDT"
EVIDENCE = ROOT / "pir/2026-11-24-001-java-to-python/iterations/008/evidence"
EVIDENCE.mkdir(parents=True, exist_ok=True)


def run(cmd, **kwargs):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kwargs)


def admin_sql(sql: str):
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute(sql)


def reset_db():
    run(["su", "postgres", "-c", f"dropdb --if-exists {DB}"])
    run(["su", "postgres", "-c", f"createdb -T tradepulse_test -O pir_test {DB}"])
    run(["su", "postgres", "-c", f"psql -q -d {DB} -c 'DROP ROLE IF EXISTS runtime_sandbox;'"])
    sandbox_sql = Path("/tmp/pir8_sandbox_role.sql")
    sandbox_sql.write_text(
        (ROOT / "tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql").read_text()
    )
    sandbox_sql.chmod(0o644)
    run(
        [
            "su",
            "postgres",
            "-c",
            f"psql -q -d {DB} -f {sandbox_sql}",
        ]
    )


def seed_strategy():
    source = '''
def on_bar(ctx):
    b = ctx["bar"]
    if float(b["close"]) > float(b["open"]):
        return {"side": "BUY", "strength": "1.0", "reason": "e2e-ingest"}
    return {"side": "FLAT"}
'''
    with psycopg.connect(DSN) as conn:
        user_id = conn.execute(
            "SELECT id FROM users WHERE email = 'guojiawei@tradepulse.local'"
        ).fetchone()[0]
        strategy_id = conn.execute(
            """
            INSERT INTO strategies (public_id, user_id, name, asset_class, instrument_id,
                interval, status, error_count, execution_json, created_at, updated_at)
            VALUES (%s, %s, 'E2E Ingest', 'CRYPTO', %s, '5m', 'ACTIVE', 0,
                '{"mode":"OFF"}', now(), now())
            RETURNING id
            """,
            (uuid4(), user_id, INSTRUMENT),
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO strategy_versions (strategy_id, version_no, dialect, source_text,
                executable_source, transpile_status, created_at)
            VALUES (%s, 1, 'PYTHON', %s, %s, 'OK', now())
            """,
            (strategy_id, source, source),
        )
        conn.execute(
            """
            INSERT INTO strategy_subscriptions (public_id, strategy_id, user_id,
                instrument_id, interval, status, execution_json, created_at, updated_at)
            VALUES (%s, %s, %s, %s, '5m', 'ACTIVE', '{"mode":"OFF"}', now(), now())
            """,
            (uuid4(), strategy_id, user_id, INSTRUMENT),
        )
    return strategy_id


def wait_for(condition, timeout, label):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if condition():
            return
        time.sleep(0.2)
    raise RuntimeError(f"timeout waiting for {label}")


def signed(payload: dict, nonce: str, *, secret: str = SECRET):
    sys.path.insert(0, str(ROOT / "runtime/python"))
    from tradepulse_runtime.marketdata_collector.signing import signed_headers

    body = json.dumps(payload, separators=(",", ":")).encode()
    headers = signed_headers(secret, "POST", PATH, body, timestamp=int(time.time()), nonce=nonce)
    headers["Content-Type"] = "application/json"
    return body, headers


def candle(open_time: datetime, open_: str, close: str) -> dict:
    return {
        "symbol": "BTCUSDT",
        "interval": "5m",
        "openTime": open_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "open": open_,
        "high": "115",
        "low": "95",
        "close": close,
        "volume": "12.5",
        "transport": "REST",
    }


def count_rows(sql: str, params=()):
    with psycopg.connect(DSN) as conn:
        return conn.execute(sql, params).fetchone()[0]


HISTORICAL_ONLY = (
    "This round-8 script targets the host PostgreSQL instance and is kept for "
    "history only. Run iterations/009/evidence/run_ingest_suite.py instead."
)


def _refuse() -> None:
    print(HISTORICAL_ONLY, file=sys.stderr)
    raise SystemExit(2)


def main() -> int:
    _refuse()
    reset_db()
    strategy_id = seed_strategy()
    now = datetime.now(timezone.utc)
    last_closed = now.replace(second=0, microsecond=0) - timedelta(
        minutes=now.minute % 5 or 5
    )
    # now.floor(5m) - 5m
    epoch = int(now.timestamp())
    last_closed = datetime.fromtimestamp(epoch - (epoch % 300) - 300, tz=timezone.utc)
    first = candle(last_closed, "100", "110")

    observer_log = EVIDENCE / "e2e-observer.txt"
    runner_log = EVIDENCE / "e2e-runner.txt"
    api_log = EVIDENCE / "e2e-api.txt"
    for path in (observer_log, runner_log, api_log):
        path.write_text("")

    observer = subprocess.Popen(
        [
            str(PY),
            "-c",
            "import psycopg,sys\n"
            "conn=psycopg.connect(%r, autocommit=True)\n"
            "conn.execute('LISTEN candle_updated')\n"
            "print('LISTEN ready', flush=True)\n"
            "for n in conn.notifies(timeout=90):\n"
            "    print(n.payload, flush=True)\n" % SANDBOX_DSN,
        ],
        stdout=open(observer_log, "w"),
        stderr=subprocess.STDOUT,
        text=True,
    )
    runner_env = {
        **os.environ,
        "PG_DSN": SANDBOX_DSN,
        "RUNNER_ID": "e2e-runner",
        "SWEEP_INTERVAL_SEC": "600",
        "REGISTRY_REFRESH_SEC": "600",
    }
    runner = subprocess.Popen(
        [str(PY), "-m", "tradepulse_runtime.strategy_runner.main"],
        cwd=ROOT / "runtime/python",
        env=runner_env,
        stdout=open(runner_log, "w"),
        stderr=subprocess.STDOUT,
        text=True,
    )
    api_env = {
        **os.environ,
        "TRADEPULSE_PUBLIC_API_DSN": DSN,
        "TRADEPULSE_JWT_SECRET": "e2e-jwt-secret-at-least-32-bytes-long!!",
        "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": SECRET,
        "TRADEPULSE_STARTUP_SCHEMA_CHECK": "1",
    }
    api = subprocess.Popen(
        [
            str(PY),
            "-m",
            "uvicorn",
            "tradepulse_runtime.public_api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(PORT),
        ],
        cwd=ROOT / "runtime/python",
        env=api_env,
        stdout=open(api_log, "w"),
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        wait_for(
            lambda: "LISTEN ready" in observer_log.read_text(),
            20,
            "observer LISTEN",
        )
        wait_for(
            lambda: "LISTEN candle_updated, strategy_changed" in runner_log.read_text(),
            30,
            "runner LISTEN",
        )
        def api_ready() -> bool:
            try:
                return httpx.get(f"{BASE}/actuator/health", timeout=1).status_code == 200
            except Exception:  # noqa: BLE001 - still starting
                return False

        wait_for(api_ready, 30, "api health")

        with httpx.Client(timeout=10) as client:
            body, headers = signed(
                {"venue": "BINANCE", "productType": "SPOT", "candles": [first]},
                uuid4().hex,
            )
            response = client.post(f"{BASE}{PATH}", content=body, headers=headers)
            print("ingest:", response.status_code, response.text)
            assert response.status_code == 200, response.text
            assert response.json()["changed"] == 1

            # WAIT for the committed notification and runner signal.
            wait_for(
                lambda: len(observer_log.read_text().strip().splitlines()) >= 2,
                30,
                "candle notification",
            )
            wait_for(
                lambda: count_rows(
                    "SELECT count(*) FROM signals WHERE strategy_id=%s", (strategy_id,)
                )
                == 1,
                30,
                "runner signal",
            )

            body2, headers2 = signed(
                {"venue": "BINANCE", "productType": "SPOT", "candles": [first]},
                uuid4().hex,
            )
            idempotent = client.post(f"{BASE}{PATH}", content=body2, headers=headers2)
            print("idempotent:", idempotent.status_code, idempotent.text)
            assert idempotent.json()["changed"] == 0

            # Replay the first nonce.
            replay = client.post(f"{BASE}{PATH}", content=body, headers=headers)
            print("replay:", replay.status_code)
            assert replay.status_code == 401
            bad_body, bad_headers = signed(
                {"venue": "BINANCE", "productType": "SPOT", "candles": [first]},
                uuid4().hex,
                secret="wrong-secret",
            )
            bad = client.post(f"{BASE}{PATH}", content=bad_body, headers=bad_headers)
            print("bad signature:", bad.status_code)
            assert bad.status_code == 401

            # Roll back a two-bar batch via a deterministic DB trigger failure.
            fail_time = last_closed - timedelta(minutes=10)
            normal_time = last_closed - timedelta(minutes=15)
            admin_sql(
                "CREATE OR REPLACE FUNCTION pir8_fail() RETURNS trigger AS $$ "
                "BEGIN IF NEW.open_time = '%s'::timestamptz THEN "
                "RAISE EXCEPTION 'e2e forced rollback'; END IF; RETURN NEW; END "
                "$$ LANGUAGE plpgsql"
                % fail_time.strftime("%Y-%m-%dT%H:%M:%SZ")
            )
            admin_sql(
                "CREATE TRIGGER pir8_fail_before BEFORE INSERT ON candles "
                "FOR EACH ROW EXECUTE FUNCTION pir8_fail()"
            )
            rollback_candles = [
                candle(normal_time, "90", "91"),
                candle(fail_time, "91", "92"),
            ]
            for item in rollback_candles:
                item["low"] = "89"
            rollback_body, rollback_headers = signed(
                {
                    "venue": "BINANCE",
                    "productType": "SPOT",
                    "candles": rollback_candles,
                },
                uuid4().hex,
            )
            rolled = client.post(f"{BASE}{PATH}", content=rollback_body, headers=rollback_headers)
            print("forced rollback:", rolled.status_code, rolled.text)
            admin_sql("DROP TRIGGER pir8_fail_before ON candles")
            admin_sql("DROP FUNCTION pir8_fail()")
            assert rolled.status_code == 500
            assert count_rows(
                "SELECT count(*) FROM candles WHERE instrument_id=%s AND interval='5m' "
                "AND open_time IN (%s, %s)",
                (INSTRUMENT, normal_time, fail_time),
            ) == 0
            assert count_rows(
                "SELECT count(*) FROM signals WHERE strategy_id=%s", (strategy_id,)
            ) == 1

        notifications = [
            line for line in observer_log.read_text().splitlines() if line.startswith("{")
        ]
        print("notifications:", len(notifications))
        print("notification payload:", notifications[0] if notifications else None)
        print("signal count:", count_rows(
            "SELECT count(*) FROM signals WHERE strategy_id=%s", (strategy_id,)
        ))
        print(
            "checkpoint:",
            count_rows(
                "SELECT count(*) FROM candles WHERE instrument_id=%s AND interval='5m'",
                (INSTRUMENT,),
            ),
        )
        assert len(notifications) == 1
        assert count_rows(
            "SELECT count(*) FROM candles WHERE instrument_id=%s AND interval='5m'",
            (INSTRUMENT,),
        ) == 1
        assert "candle_updated" in runner_log.read_text()
        assert "5m" in runner_log.read_text()
        return 0
    finally:
        for proc in (api, runner, observer):
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        try:
            admin_sql("DROP TRIGGER IF EXISTS pir8_fail_before ON candles")
            admin_sql("DROP FUNCTION IF EXISTS pir8_fail()")
            admin_sql("DROP OWNED BY runtime_sandbox")
        except Exception:
            pass
        try:
            run(["su", "postgres", "-c", f"psql -q -c 'DROP ROLE IF EXISTS runtime_sandbox;'"])
        except subprocess.CalledProcessError:
            pass
        run(["su", "postgres", "-c", f"dropdb --if-exists {DB}"])


if __name__ == "__main__":
    raise SystemExit(main())