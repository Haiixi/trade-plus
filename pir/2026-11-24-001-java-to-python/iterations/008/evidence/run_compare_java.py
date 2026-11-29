"""Compare Java and Python crypto ingest for the same signed 5m sample."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg

ROOT = Path("/root/workspace/projects/trade-pulse")
PY = ROOT / "runtime/python/.venv/bin/python"
JAR = ROOT / "tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar"
SECRET = "compare-ingest-secret"
PATH = "/internal/v1/marketdata/crypto/candles"
JAVA_DB = "pir8_java_cmp_test"
PY_DB = "pir8_py_cmp_test"
EVIDENCE = ROOT / "pir/2026-11-24-001-java-to-python/iterations/008/evidence"


def run(cmd, **kwargs):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kwargs)


def reset(db):
    run(["su", "postgres", "-c", f"dropdb --if-exists {db}"])
    run(["su", "postgres", "-c", f"createdb -T tradepulse_test -O pir_test {db}"])


def wait_health(port, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{port}/actuator/health", timeout=1).status_code == 200:
                return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.3)
    raise RuntimeError(f"health timeout on {port}")


def signed(payload: dict):
    sys.path.insert(0, str(ROOT / "runtime/python"))
    from tradepulse_runtime.marketdata_collector.signing import signed_headers

    body = json.dumps(payload, separators=(",", ":")).encode()
    headers = signed_headers(SECRET, "POST", PATH, body, timestamp=int(time.time()), nonce=uuid4().hex)
    headers["Content-Type"] = "application/json"
    return body, headers


def candle_row(dsn):
    with psycopg.connect(dsn) as conn:
        return conn.execute(
            """
            SELECT instrument_id, venue, interval, open_time, open, high, low, close,
                   volume, source
            FROM candles WHERE instrument_id='BINANCE:SPOT:BTCUSDT' AND interval='5m'
            """
        ).fetchone()


HISTORICAL_ONLY = (
    "This round-8 script targets the host PostgreSQL instance and is kept for "
    "history only. Run iterations/009/evidence/run_ingest_suite.py instead."
)


def _refuse() -> None:
    print(HISTORICAL_ONLY, file=sys.stderr)
    raise SystemExit(2)


def main() -> int:
    _refuse()
    now = datetime.now(timezone.utc)
    epoch = int(now.timestamp())
    open_time = datetime.fromtimestamp(epoch - (epoch % 300) - 300, tz=timezone.utc)
    payload = {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [
            {
                "symbol": "BTCUSDT",
                "interval": "5m",
                "openTime": open_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "open": "100",
                "high": "115",
                "low": "95",
                "close": "110",
                "volume": "12.5",
                "transport": "REST",
            }
        ],
    }
    reset(JAVA_DB)
    reset(PY_DB)
    java_env = {
        **os.environ,
        "SPRING_DATASOURCE_URL": f"jdbc:postgresql://127.0.0.1:5432/{JAVA_DB}",
        "SPRING_DATASOURCE_USERNAME": "pir_test",
        "SPRING_DATASOURCE_PASSWORD": "pir_test",
        "SERVER_PORT": "8086",
        "TRADEPULSE_JWT_SECRET": "compare-secret-at-least-32-bytes-long!!",
        "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": SECRET,
    }
    java = subprocess.Popen(
        ["java", "-jar", str(JAR)],
        env=java_env,
        stdout=open("/tmp/pir8-java-cmp.log", "w"),
        stderr=subprocess.STDOUT,
        text=True,
    )
    python = None
    try:
        wait_health(8086)
        with httpx.Client(timeout=10) as client:
            body, headers = signed(payload)
            java_response = client.post(f"http://127.0.0.1:8086{PATH}", content=body, headers=headers)
            java_replay = client.post(f"http://127.0.0.1:8086{PATH}", content=body, headers=headers)
            bad_body, bad_headers = signed(payload)
            bad_headers["X-TradePulse-Signature"] = "00" * 32
            java_bad = client.post(
                f"http://127.0.0.1:8086{PATH}", content=bad_body, headers=bad_headers
            )
        print("java status:", java_response.status_code)
        print("java replay:", java_replay.status_code, "bad signature:", java_bad.status_code)
        print("java body:", java_response.text)
        java_candle = candle_row(f"postgresql://pir_test:pir_test@127.0.0.1:5432/{JAVA_DB}")
        print("java candle:", java_candle)
        java.terminate()
        java.wait(timeout=20)

        py_env = {
            **os.environ,
            "TRADEPULSE_PUBLIC_API_DSN": f"postgresql://pir_test:pir_test@127.0.0.1:5432/{PY_DB}",
            "TRADEPULSE_JWT_SECRET": "compare-secret-at-least-32-bytes-long!!",
            "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": SECRET,
            "TRADEPULSE_STARTUP_SCHEMA_CHECK": "1",
        }
        python = subprocess.Popen(
            [
                str(PY),
                "-m",
                "uvicorn",
                "tradepulse_runtime.public_api.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8095",
            ],
            cwd=ROOT / "runtime/python",
            env=py_env,
            stdout=open("/tmp/pir8-py-cmp.log", "w"),
            stderr=subprocess.STDOUT,
            text=True,
        )
        wait_health(8095)
        with httpx.Client(timeout=10) as client:
            body, headers = signed(payload)
            python_response = client.post(f"http://127.0.0.1:8095{PATH}", content=body, headers=headers)
            python_replay = client.post(f"http://127.0.0.1:8095{PATH}", content=body, headers=headers)
            bad_body, bad_headers = signed(payload)
            bad_headers["X-TradePulse-Signature"] = "00" * 32
            python_bad = client.post(
                f"http://127.0.0.1:8095{PATH}", content=bad_body, headers=bad_headers
            )
        print("python status:", python_response.status_code)
        print("python replay:", python_replay.status_code, "bad signature:", python_bad.status_code)
        print("python body:", python_response.text)
        python_candle = candle_row(f"postgresql://pir_test:pir_test@127.0.0.1:5432/{PY_DB}")
        print("python candle:", python_candle)

        java_json = java_response.json()
        python_json = python_response.json()
        assert java_response.status_code == python_response.status_code == 200
        assert java_replay.status_code == python_replay.status_code == 401
        assert java_bad.status_code == python_bad.status_code == 401
        for field in ("received", "changed", "unchanged"):
            assert java_json[field] == python_json[field], field
        assert java_json["checkpoints"][0]["instrumentId"] == python_json["checkpoints"][0]["instrumentId"]
        assert java_json["checkpoints"][0]["latestOpenTime"] == python_json["checkpoints"][0]["latestOpenTime"]
        assert java_json["checkpoints"][0]["missingBarsIn72h"] == python_json["checkpoints"][0]["missingBarsIn72h"]
        assert java_candle[:4] == python_candle[:4]
        assert java_candle[4:9] == python_candle[4:9]
        assert java_candle[9] == python_candle[9] == "BINANCE_SPOT_REST"
        print("comparison: MATCH")
        return 0
    finally:
        if python is not None:
            python.terminate()
            try:
                python.wait(timeout=10)
            except subprocess.TimeoutExpired:
                python.kill()
        if java.poll() is None:
            java.terminate()
            try:
                java.wait(timeout=10)
            except subprocess.TimeoutExpired:
                java.kill()
        for db in (JAVA_DB, PY_DB):
            run(["su", "postgres", "-c", f"dropdb --if-exists {db}"])


if __name__ == "__main__":
    raise SystemExit(main())