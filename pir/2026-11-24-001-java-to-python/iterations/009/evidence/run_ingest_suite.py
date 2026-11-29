"""Self-contained harness: temp PG16 cluster + Java/Python ingest parity.

Run from the repository root:
  runtime/python/.venv/bin/python \
    pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py

Acquires one dedicated workspace atomically per run (PG data, socket
directory, PostgreSQL log and the sandbox role script all live inside it),
survives failures by cleaning only resources this run actually acquired, and
removes cluster data only after the related processes and the database are
confirmed stopped. ``pg_ctl status`` exit codes are classified explicitly:
0 = running, 3 = not running, anything else (typically 4 = data directory
inaccessible) is unknown and never allows removal. If the stop cannot be
confirmed the run fails with a diagnostic and preserves the directories
needed for recovery. ``Service.stop`` is repeatable: the process log handle
stays open until the exit is confirmed and is closed exactly once, and a
listener thread that is still alive after its join timeout is reported by
name, keeps the recovery directories in place and fails the entry. Evidence
is written to a unique run directory.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg

ROOT = Path("/root/workspace/projects/trade-pulse")
PY = ROOT / "runtime/python/.venv/bin/python"
JAR = ROOT / "tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar"
PG_BIN = Path("/usr/lib/postgresql/16/bin")
SECRET_OLD = "round9-old-secret"
SECRET_NEW = "round9-new-secret"
PATH = "/internal/v1/marketdata/crypto/candles"
DAY = datetime(2025, 6, 1, tzinfo=timezone.utc)
PRECISION = datetime(2025, 6, 2, tzinfo=timezone.utc)
STALE = datetime(2025, 6, 3, tzinfo=timezone.utc)
TIME_BASE = datetime(2025, 6, 4, tzinfo=timezone.utc)
ERROR_BASE = datetime(2025, 6, 5, tzinfo=timezone.utc)

RUN_ID = f"run-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:6]}"
EVIDENCE_ROOT = Path(
    os.environ.get(
        "PIR_EVIDENCE_ROOT",
        str(ROOT / "pir/2026-11-24-001-java-to-python/iterations/009/evidence"),
    )
)
EVIDENCE = EVIDENCE_ROOT / RUN_ID
EVIDENCE.mkdir(parents=True)
LINES: list[str] = []


def log(message: str) -> None:
    LINES.append(message)
    print(message, flush=True)
    (EVIDENCE / "summary.txt").write_text("\n".join(LINES) + "\n")


def run(cmd, **kwargs):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kwargs)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def su(cmd: str):
    return run(["su", "postgres", "-c", cmd])


def _su_run(cmd: str):
    """Run a command as postgres without raising; callers inspect the result."""
    return subprocess.run(["su", "postgres", "-c", cmd], capture_output=True, text=True)


class ClusterStopError(RuntimeError):
    """Raised when the temporary cluster could not be confirmed stopped."""


PG_STATUS_RUNNING = 0  # pg_ctl status: server is running
PG_STATUS_STOPPED = 3  # pg_ctl status: no server running (data dir readable)


class Resources:
    """Everything this run acquired; cleanup touches nothing else."""

    def __init__(self) -> None:
        self.work_dir: Path | None = None
        self.dirs: list[Path] = []  # removal candidates, appended once acquired
        self.data_dir: Path | None = None
        self.sock_dir: Path | None = None
        self.pg_log: Path | None = None
        self.cluster_started = False
        self.start_attempted = False  # a pg_ctl start command was issued
        self.start_attempt_rc: int | None = None
        self.start_attempt_status: int | None = None
        self.start_outcome_unknown = False
        self.pg_port: int | None = None
        self.ports: list[int] = []
        self.services: list[Service] = []
        self.listeners: list[Listener] = []


def acquire_workspace(resources: Resources) -> None:
    """Atomically take one dedicated workspace and allocate subdirectories.

    Each path is registered for cleanup only after it has actually been
    created, so a failed acquisition never causes foreign directories to be
    removed. No entry is ever writable by unrelated accounts: postgres reaches
    data and socket directories through group traverse permission on work_dir
    and owns those two exclusively; it appends its PG log inside work_dir and
    reads the root-owned role script through group read permission. Files
    created by root use exclusive creation and never follow existing symlinks.
    """
    work_dir = Path(tempfile.mkdtemp(prefix="pir11_work_"))
    resources.work_dir = work_dir
    resources.dirs.append(work_dir)
    data_dir = work_dir / "pgdata"
    data_dir.mkdir()
    resources.dirs.append(data_dir)
    sock_dir = work_dir / "sock"
    sock_dir.mkdir()
    resources.dirs.append(sock_dir)
    pg_log = work_dir / "postgres.log"
    run(["chgrp", "postgres", str(work_dir)])
    work_dir.chmod(0o770)  # root:postgres rwx/rwx, others none
    run(["chown", "postgres:postgres", str(data_dir), str(sock_dir)])
    data_dir.chmod(0o700)
    sock_dir.chmod(0o700)
    resources.data_dir = data_dir
    resources.sock_dir = sock_dir
    resources.pg_log = pg_log


def _write_exclusive(path: Path, text: str, mode: int = 0o600) -> None:
    """Create path exclusively as root; never follow an existing symlink."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)


def _cluster_status(data_dir: Path) -> int:
    """pg_ctl status exit code: 0 running, 3 stopped, other (e.g. 4) unknown."""
    return _su_run(f"{PG_BIN}/pg_ctl -D {data_dir} status").returncode


def stop_cluster(resources: Resources) -> None:
    """Stop the temporary cluster; raise unless the stop is confirmed.

    Only a ``pg_ctl status`` exit code of 3 confirms the cluster stopped. A
    status of 0 means still running; any other code (typically 4, data
    directory inaccessible) is unknown and must never count as stopped.
    """
    data_dir = resources.data_dir
    attempts: list[str] = []
    for mode in ("fast", "immediate"):
        proc = _su_run(f"{PG_BIN}/pg_ctl -D {data_dir} stop -m {mode} -w -t 60")
        attempts.append(f"stop -m {mode}: rc={proc.returncode} {proc.stderr.strip()[:200]}")
        status = _cluster_status(data_dir)
        attempts.append(f"status rc={status}")
        if status == PG_STATUS_STOPPED:
            return
    raise ClusterStopError(
        "temporary cluster stop not confirmed; data dir preserved for recovery: "
        f"{data_dir} ({'; '.join(attempts)})"
    )


def port_open(port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def cleanup(resources: Resources) -> str | None:
    """Stop and remove only the resources this run acquired.

    Cluster data is removed only after related processes and the database are
    confirmed stopped (``pg_ctl status`` must report 3 = not running; 4 or any
    other non-zero code is unknown and keeps the recovery data in place). A
    failure to stop one listener, service or the cluster never skips the
    remaining stop actions; unconfirmed resources and preserved directories
    are summarized and reported. Returns None on success; otherwise returns a
    diagnostic string and preserves the directories needed for recovery.
    """
    cleanup_errors: list[str] = []
    for listener in resources.listeners:
        try:
            listener.stop_listener()
        except Exception as exc:  # noqa: BLE001
            cleanup_errors.append(
                f"listener {listener.name}: {type(exc).__name__}: {exc}"
            )
        try:
            (EVIDENCE / f"notifications-{listener.name}.jsonl").write_text(
                "\n".join(listener.payloads) + ("\n" if listener.payloads else "")
            )
            log(f"notifications {listener.name}: {len(listener.payloads)}")
        except Exception:  # noqa: BLE001
            pass
    unconfirmed_processes: list[str] = []
    for service in reversed(resources.services):
        try:
            if not service.stop():
                unconfirmed_processes.append(service.name)
        except Exception as exc:  # noqa: BLE001
            unconfirmed_processes.append(service.name)
            cleanup_errors.append(f"service {service.name}: {type(exc).__name__}: {exc}")
    cluster_error: str | None = None
    if resources.cluster_started:
        try:
            stop_cluster(resources)
        except ClusterStopError as exc:
            cluster_error = str(exc)
    elif resources.start_attempted and resources.data_dir is not None:
        # The start attempt's outcome was never observed (non-zero start or an
        # interrupted start command). Re-classify once: a cluster confirmed
        # running is this run's own and may be stopped and verified; a cluster
        # confirmed stopped recycles normally; anything else stays unknown and
        # the recovery data is preserved.
        status = _cluster_status(resources.data_dir)
        resources.start_attempt_status = status
        if status == PG_STATUS_RUNNING:
            resources.cluster_started = True
            try:
                stop_cluster(resources)
            except ClusterStopError as exc:
                cluster_error = str(exc)
        elif status != PG_STATUS_STOPPED:
            resources.start_outcome_unknown = True
            cluster_error = (
                "cluster start outcome unknown "
                f"(start rc={resources.start_attempt_rc}, "
                f"pg_ctl status rc={status}); data dir preserved for recovery: "
                f"{resources.data_dir}"
            )
    if resources.pg_log is not None and resources.pg_log.exists():
        try:
            target = EVIDENCE / "postgres.log"
            shutil.copyfile(resources.pg_log, target)
            target.chmod(0o644)
        except Exception:  # noqa: BLE001
            pass
    listening = [port for port in resources.ports if port_open(port)]
    if unconfirmed_processes or cluster_error is not None or cleanup_errors:
        detail = (
            f"unconfirmed_processes={unconfirmed_processes} "
            f"cluster_error={cluster_error} cleanup_errors={cleanup_errors}"
        )
        log(
            "CLEANUP_INCOMPLETE resources preserved for recovery: "
            f"work_dir={resources.work_dir} listening_after={listening} {detail}"
        )
        return f"cleanup incomplete ({detail}); resources preserved: {resources.work_dir}"
    removal_errors: list[str] = []
    for path in resources.dirs:
        try:
            if path.exists() or path.is_symlink():
                shutil.rmtree(path)
        except Exception as exc:  # noqa: BLE001
            removal_errors.append(f"{path}: {type(exc).__name__}: {exc}")
    remaining = [
        str(path) for path in resources.dirs if path.exists() or path.is_symlink()
    ]
    if removal_errors or remaining:
        detail = f"removal_errors={removal_errors} remaining={remaining}"
        log(
            "CLEANUP_FAILED registered paths still present after removal: "
            f"work_dir={resources.work_dir} {detail}"
        )
        return f"cleanup removal failed ({detail})"
    log(
        f"cleanup done evidence={EVIDENCE} checked_ports={len(resources.ports)} "
        f"listening_after_cleanup={len(listening)}"
    )
    return None


class Listener(threading.Thread):
    def __init__(self, dsn: str, name: str) -> None:
        super().__init__(daemon=True)
        self.dsn = dsn
        self.name = name
        self.payloads: list[str] = []
        self.ready = threading.Event()
        self.stop = threading.Event()

    def run(self) -> None:
        try:
            with psycopg.connect(self.dsn, autocommit=True) as conn:
                conn.execute("LISTEN candle_updated")
                self.ready.set()
                while not self.stop.is_set():
                    for notify in conn.notifies(timeout=1):
                        if notify.payload:
                            self.payloads.append(notify.payload)
        except Exception as exc:  # noqa: BLE001
            self.payloads.append(f"LISTENER_ERROR {exc}")

    def wait_for(self, interval: str, open_time: str, timeout: float = 60) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            for payload in list(self.payloads):
                if payload.startswith("{"):
                    data = json.loads(payload)
                    if data.get("interval") == interval and data.get("openTime") == open_time:
                        return True
            time.sleep(0.2)
        return False

    def stop_listener(self) -> None:
        self.stop.set()
        self.join(timeout=5)
        # join(timeout) returns even when the thread is still running; a
        # listener that outlives the stop timeout is reported so cleanup
        # preserves the recovery directories and fails the entry instead of
        # declaring success while the thread is alive.
        if self.is_alive():
            raise RuntimeError(
                f"listener thread did not exit within the {5}s stop timeout"
            )


class Service:
    def __init__(self, name: str, env: dict[str, str], cmd: list[str], cwd: Path | None = None):
        self.name = name
        self.log_path = EVIDENCE / f"{name}.log"
        self._log = open(self.log_path, "w")
        self.proc = subprocess.Popen(
            cmd, env=env, cwd=cwd, stdout=self._log, stderr=subprocess.STDOUT, text=True
        )

    def stop(self) -> bool:
        """Terminate the process; True only once its exit has been confirmed.

        Repeatable on the same instance: while the exit is unconfirmed the
        log handle stays open, and it is flushed and closed exactly once,
        only after the exit has been confirmed. A retry after a later exit
        therefore finalizes the log safely instead of failing on a closed
        file, and the result always reflects the actual process state.
        """
        if self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    # The wait timed out, but the process may have exited
                    # during this exact wait: fall through to the poll below
                    # so such an exit is confirmed and finalized like the
                    # normal path. Only a poll of None leaves the exit
                    # unconfirmed with the log handle kept open for the
                    # cleanup retry.
                    pass
        confirmed = self.proc.poll() is not None
        if confirmed and not self._log.closed:
            self._log.flush()
            self._log.close()
        return confirmed


def start_python_api(name: str, dsn: str, port: int, secret_env: dict[str, str]) -> Service:
    env = {
        **os.environ,
        "TRADEPULSE_PUBLIC_API_DSN": dsn,
        "TRADEPULSE_JWT_SECRET": "round9-jwt-secret-at-least-32-bytes!!",
        "TRADEPULSE_STARTUP_SCHEMA_CHECK": "1",
        **secret_env,
    }
    return Service(
        name,
        env,
        [
            str(PY),
            "-m",
            "uvicorn",
            "tradepulse_runtime.public_api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=ROOT / "runtime/python",
    )


def wait_health(port: int, timeout: float = 60) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if httpx.get(f"http://127.0.0.1:{port}/actuator/health", timeout=1).status_code == 200:
                return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.3)
    raise RuntimeError(f"health timeout on port {port}")


def signed(payload: dict, secret: str):
    sys.path.insert(0, str(ROOT / "runtime/python"))
    from tradepulse_runtime.marketdata_collector.signing import signed_headers

    body = json.dumps(payload, separators=(",", ":")).encode()
    headers = signed_headers(
        secret, "POST", PATH, body, timestamp=int(time.time()), nonce=uuid4().hex
    )
    headers["Content-Type"] = "application/json"
    return body, headers


def post(port: int, payload: dict, secret: str) -> httpx.Response:
    body, headers = signed(payload, secret)
    with httpx.Client(timeout=60) as client:
        return client.post(f"http://127.0.0.1:{port}{PATH}", content=body, headers=headers)


def raw_candle(symbol: str, open_time, open_="100", close="100", volume="1") -> dict:
    if isinstance(open_time, datetime):
        text = open_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    else:
        text = open_time
    opened = Decimal(str(open_))
    closed = Decimal(str(close))
    return {
        "symbol": symbol,
        "interval": "5m",
        "openTime": text,
        "open": open_,
        "high": str(max(opened, closed) + 1),
        "low": str(min(opened, closed) - 1),
        "close": close,
        "volume": volume,
        "transport": "REST",
    }


def candle(symbol: str, open_time: datetime, open_="100", close="100", volume="1") -> dict:
    return raw_candle(symbol, open_time, open_, close, volume)


def batch(symbol: str, start: datetime, count: int, volume="1") -> dict:
    return {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [
            candle(symbol, start + timedelta(minutes=5 * index), volume=volume)
            for index in range(count)
        ],
    }


def query(dsn: str, sql: str, params=()):
    with psycopg.connect(dsn) as conn:
        return conn.execute(sql, params).fetchall()


def run_suite(resources: Resources, started: float) -> None:
    pg_port = free_port()
    resources.pg_port = pg_port
    resources.ports.append(pg_port)
    base_db, java_db, py_db, py_tz_db, e2e_db = (
        "pir9_base",
        "pir9_java",
        "pir9_py",
        "pir9_py_tz",
        "pir9_e2e",
    )
    dsn = lambda db: f"postgresql://pir_test:pir_test@127.0.0.1:{pg_port}/{db}"

    log(f"EVIDENCE_DIR={EVIDENCE}")
    acquire_workspace(resources)
    data_dir, sock_dir, pg_log = resources.data_dir, resources.sock_dir, resources.pg_log
    su(f"{PG_BIN}/initdb -D {data_dir} -A trust --no-locale -E UTF8 >/dev/null")
    # Record the start attempt before issuing it: if the command itself is
    # interrupted, the outcome is unobserved and cleanup must re-classify.
    resources.start_attempted = True
    start = _su_run(
        f"{PG_BIN}/pg_ctl -D {data_dir} -l {pg_log} "
        f"-o '-p {pg_port} -k {sock_dir} -c listen_addresses=127.0.0.1' start"
    )
    resources.start_attempt_rc = start.returncode
    if start.returncode != 0:
        # Classify the actual cluster state: 0 = running, 3 = stopped, 4 (or
        # anything else) = unknown. Only a confirmed stop may ever be removed.
        status = _cluster_status(data_dir)
        resources.start_attempt_status = status
        if status == PG_STATUS_RUNNING:
            # The server did come up; make sure cleanup stops it before removal.
            resources.cluster_started = True
        elif status != PG_STATUS_STOPPED:
            resources.start_outcome_unknown = True
        raise RuntimeError(
            f"pg_ctl start failed rc={start.returncode} status rc={status}: "
            f"{start.stderr.strip()[:200]}"
        )
    resources.cluster_started = True
    log(f"cluster port={pg_port} data={data_dir}")

    su(
        f"{PG_BIN}/psql -h {sock_dir} -p {pg_port} -d postgres -c "
        f"\"CREATE ROLE pir_test LOGIN PASSWORD 'pir_test'\""
    )
    su(f"{PG_BIN}/createdb -h {sock_dir} -p {pg_port} -O pir_test {base_db}")

    # Migrate the base DB once with the real Java/Flyway jar, then clone it.
    migrate_port = free_port()
    resources.ports.append(migrate_port)
    migrate = Service(
        "migrate-java",
        {
            **os.environ,
            "SPRING_DATASOURCE_URL": f"jdbc:postgresql://127.0.0.1:{pg_port}/{base_db}",
            "SPRING_DATASOURCE_USERNAME": "pir_test",
            "SPRING_DATASOURCE_PASSWORD": "pir_test",
            "SERVER_PORT": str(migrate_port),
            "SERVER_ADDRESS": "127.0.0.1",
            "TRADEPULSE_JWT_SECRET": "round9-jwt-secret-at-least-32-bytes!!",
            "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": SECRET_NEW,
        },
        ["java", "-jar", str(JAR)],
    )
    resources.services.append(migrate)
    wait_health(migrate_port)
    if not migrate.stop():
        # Exit not confirmed: keep the service registered so the final cleanup
        # retries the stop, and do not clone from a base DB the process may
        # still be writing.
        raise RuntimeError(
            "migration service migrate-java exit not confirmed; clone aborted, "
            "service kept registered for the cleanup stop retry"
        )
    resources.services.remove(migrate)
    for db in (java_db, py_db, py_tz_db, e2e_db):
        su(
            f"{PG_BIN}/createdb -h {sock_dir} -p {pg_port} "
            f"-T {base_db} -O pir_test {db}"
        )
    log("base DB migrated with Java/Flyway and cloned")

    java_port, py_port, py_tz_port, e2e_port = (
        free_port(),
        free_port(),
        free_port(),
        free_port(),
    )
    resources.ports.extend([java_port, py_port, py_tz_port, e2e_port])
    java_svc = Service(
        "java-api",
        {
            **os.environ,
            "SPRING_DATASOURCE_URL": f"jdbc:postgresql://127.0.0.1:{pg_port}/{java_db}",
            "SPRING_DATASOURCE_USERNAME": "pir_test",
            "SPRING_DATASOURCE_PASSWORD": "pir_test",
            "SERVER_PORT": str(java_port),
            "SERVER_ADDRESS": "127.0.0.1",
            "TRADEPULSE_JWT_SECRET": "round9-jwt-secret-at-least-32-bytes!!",
            "TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": SECRET_NEW,
        },
        ["java", "-jar", str(JAR)],
    )
    resources.services.append(java_svc)
    py_svc = start_python_api(
        "python-api",
        dsn(py_db) + "?options=-c%20timezone%3DUTC",
        py_port,
        {"TRADEPULSE_BINANCE_FUTURES_INGEST_SECRET": SECRET_OLD},
    )
    resources.services.append(py_svc)
    py_tz_svc = start_python_api(
        "python-api-tz",
        dsn(py_tz_db) + "?options=-c%20timezone%3DAsia%2FShanghai",
        py_tz_port,
        {"TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": SECRET_NEW},
    )
    resources.services.append(py_tz_svc)
    e2e_svc = start_python_api(
        "python-api-e2e",
        dsn(e2e_db),
        e2e_port,
        {"TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": SECRET_NEW},
    )
    resources.services.append(e2e_svc)
    for port in (java_port, py_port, py_tz_port, e2e_port):
        wait_health(port)
    log("services healthy: java/python-utc/python-asia/e2e")

    listeners = [
        Listener(dsn(java_db), "java"),
        Listener(dsn(py_db), "python-utc"),
        Listener(dsn(py_tz_db), "python-asia"),
        Listener(dsn(e2e_db), "e2e"),
    ]
    for listener in listeners:
        listener.start()
        # Register only threads that actually started, so cleanup never joins
        # an unstarted thread.
        resources.listeners.append(listener)
        if not listener.ready.wait(10):
            raise RuntimeError(f"listener {listener.name} did not become ready")
    log("listeners ready")

    by_name = {listener.name: listener for listener in listeners}
    for label, conn_dsn in (
        ("java-server-default", dsn(java_db)),
        ("python-utc", dsn(py_db) + "?options=-c%20timezone%3DUTC"),
        ("python-asia", dsn(py_tz_db) + "?options=-c%20timezone%3DAsia%2FShanghai"),
    ):
        log(f"timezone {label}: {query(conn_dsn, 'SHOW TimeZone')}")

    # 1) Full UTC day (288 bars) -> one daily bar + 1d notification.
    day_payload = batch("BTCUSDT", DAY, 288)
    for port, secret, label in (
        (java_port, SECRET_NEW, "java"),
        (py_port, SECRET_OLD, "python-utc"),
        (py_tz_port, SECRET_NEW, "python-asia"),
    ):
        response = post(port, day_payload, secret)
        log(f"day {label}: status={response.status_code} body={response.text[:180]}")
        assert response.status_code == 200 and response.json()["changed"] == 288
    target = "2025-06-01T00:00:00Z"
    for name in ("java", "python-utc", "python-asia"):
        assert by_name[name].wait_for("1d", target, 90), f"1d notify missing: {name}"
    daily_rows = {}
    for db, label in ((java_db, "java"), (py_db, "python-utc"), (py_tz_db, "python-asia")):
        rows = query(
            dsn(db),
            "SELECT open, high, low, close, volume, source FROM candles "
            "WHERE instrument_id='BINANCE:SPOT:BTCUSDT' AND interval='1d'",
        )
        daily_rows[label] = rows
        log(f"day row {label}: {rows}")
        assert rows == [
            (
                Decimal("100"),
                Decimal("101"),
                Decimal("99"),
                Decimal("100"),
                Decimal("288"),
                "AGGREGATED_5M",
            )
        ]
    assert daily_rows["java"] == daily_rows["python-utc"] == daily_rows["python-asia"]

    # 2) High-precision 15m aggregation.
    volume = "12345678901.123456789012345678"
    precision_payload = {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [
            candle("ETHUSDT", PRECISION, "100", "101", volume),
            candle("ETHUSDT", PRECISION + timedelta(minutes=5), "101", "102", volume),
            candle("ETHUSDT", PRECISION + timedelta(minutes=10), "102", "103", volume),
        ],
    }
    for port, secret, label in (
        (java_port, SECRET_NEW, "java"),
        (py_port, SECRET_OLD, "python-utc"),
    ):
        response = post(port, precision_payload, secret)
        log(f"precision {label}: {response.status_code} {response.text[:160]}")
        assert response.status_code == 200
    expected_volume = Decimal("37037036703.370370367037037034")
    for db, label in ((java_db, "java"), (py_db, "python-utc")):
        row = query(
            dsn(db),
            "SELECT volume FROM candles WHERE instrument_id='BINANCE:SPOT:ETHUSDT' "
            "AND interval='15m'",
        )
        log(f"precision row {label}: {row}")
        assert row == [(expected_volume,)]

    # 3) Stale 15m source must be corrected and notified.
    for db in (java_db, py_db):
        with psycopg.connect(dsn(db), autocommit=True) as conn:
            conn.execute(
                """
                INSERT INTO candles (instrument_id, venue, interval, open_time, open, high,
                    low, close, volume, source, as_of)
                VALUES ('BINANCE:SPOT:XRPUSDT','BINANCE','15m',%s,100,104,99,103,37.5,
                    'LEGACY',%s)
                """,
                (STALE, STALE),
            )
    stale_payload = {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [
            candle("XRPUSDT", STALE, "100", "101", "12.5"),
            candle("XRPUSDT", STALE + timedelta(minutes=5), "101", "102", "12.5"),
            candle("XRPUSDT", STALE + timedelta(minutes=10), "102", "103", "12.5"),
        ],
    }
    stale_target = "2025-06-03T00:00:00Z"
    for port, secret, name in (
        (java_port, SECRET_NEW, "java"),
        (py_port, SECRET_OLD, "python-utc"),
    ):
        before = len(by_name[name].payloads)
        response = post(port, stale_payload, secret)
        log(f"stale {name}: {response.status_code} {response.text[:140]}")
        assert response.status_code == 200
        assert by_name[name].wait_for("15m", stale_target, 30), f"stale notify: {name}"
        assert len(by_name[name].payloads) > before
        row = query(
            dsn(java_db if name == "java" else py_db),
            "SELECT source FROM candles WHERE instrument_id='BINANCE:SPOT:XRPUSDT' "
            "AND interval='15m'",
        )
        log(f"stale source {name}: {row}")
        assert row == [("AGGREGATED_5M",)]
        repeat = post(port, stale_payload, secret)
        assert repeat.status_code == 200 and repeat.json()["changed"] == 0

    # 4) Java Instant binding and PostgreSQL microsecond precision.
    epoch_seconds = int(TIME_BASE.timestamp())
    time_cases = [
        ("int", epoch_seconds, 200),
        ("naive", "2025-06-04T00:05:00", 400),
        ("nanos", "2025-06-04T00:10:00.123456789Z", 200),
    ]
    for port, secret, label in (
        (java_port, SECRET_NEW, "java"),
        (py_port, SECRET_OLD, "python"),
    ):
        for name, value, expected in time_cases:
            response = post(
                port,
                {
                    "venue": "BINANCE",
                    "productType": "SPOT",
                    "candles": [raw_candle("SOLUSDT", value)],
                },
                secret,
            )
            log(f"time {label}/{name}: {response.status_code} {response.text[:120]}")
            assert response.status_code == expected
    for db, label in ((java_db, "java"), (py_db, "python")):
        micro = query(
            dsn(db),
            "SELECT to_char(open_time AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS.US') "
            "FROM candles WHERE instrument_id='BINANCE:SPOT:SOLUSDT' "
            "AND interval='5m' ORDER BY open_time",
        )
        log(f"time micro {label}: {micro}")
        assert ("2025-06-04 00:10:00.123457",) in micro

    # 5) Nanosecond-preserving decisions and notifications.
    nano_cases = [
        ("DOTUSDT", "2025-06-06T00:10:00.123456789Z", 200, "2025-06-06T00:10:00.123456789Z", "2025-06-06 00:10:00.123457", "2025-06-06T00:10:00.123457Z"),
        ("LINKUSDT", "2025-06-06T00:10:00.999999900Z", 200, "2025-06-06T00:10:00.999999900Z", "2025-06-06 00:10:01.000000", "2025-06-06T00:10:01Z"),
        ("ATOMUSDT", "2025-06-06T00:09:59.999999900Z", 400, None, None, None),
    ]
    for symbol, open_text, expected, event_text, storage_text, checkpoint_text in nano_cases:
        for port, secret, name in (
            (java_port, SECRET_NEW, "java"),
            (py_port, SECRET_OLD, "python-utc"),
        ):
            before = len(by_name[name].payloads)
            response = post(
                port,
                {
                    "venue": "BINANCE",
                    "productType": "SPOT",
                    "candles": [raw_candle(symbol, open_text, "100", "110")],
                },
                secret,
            )
            log(f"nano {name}/{symbol}: {response.status_code} {response.text[:160]}")
            assert response.status_code == expected
            if expected == 200:
                body = response.json()
                assert body["checkpoints"][0]["latestOpenTime"] == checkpoint_text
                assert by_name[name].wait_for("5m", event_text, 20), f"nano notify {name}"
                row = query(
                    dsn(java_db if name == "java" else py_db),
                    "SELECT to_char(open_time AT TIME ZONE 'UTC', "
                    "'YYYY-MM-DD HH24:MI:SS.US') FROM candles "
                    "WHERE instrument_id=%s AND interval='5m'",
                    (f"BINANCE:SPOT:{symbol}",),
                )
                log(f"nano storage {name}/{symbol}: {row}")
                assert row == [(storage_text,)]
            else:
                assert len(by_name[name].payloads) == before
                assert query(
                    dsn(java_db if name == "java" else py_db),
                    "SELECT count(*) FROM candles WHERE instrument_id=%s",
                    (f"BINANCE:SPOT:{symbol}",),
                ) == [(0,)]
    first_repeat = post(
        py_port,
        {
            "venue": "BINANCE",
            "productType": "SPOT",
            "candles": [
                raw_candle("DOTUSDT", "2025-06-06T00:10:00.123456789Z", "100", "110")
            ],
        },
        SECRET_OLD,
    )
    assert first_repeat.status_code == 200 and first_repeat.json()["changed"] == 0

    # 5b) Round-10 historical 2025-06-04 regression: the three review samples
    # via real signed HTTP on both ends, with SQL, checkpoints and an
    # independent LISTEN connection; accepted samples are replayed with a new
    # nonce on each end (changed=0, no new notifications).
    ends = (
        (java_port, SECRET_NEW, "java", java_db),
        (py_port, SECRET_OLD, "python-utc", py_db),
    )
    historical = [
        (
            "HBARUSDT",
            "2025-06-04T00:10:00.123456789Z",
            "2025-06-04 00:10:00.123457",
            "2025-06-04T00:10:00.123457Z",
        ),
        (
            "ARBUSDT",
            "2025-06-04T00:10:00.999999900Z",
            "2025-06-04 00:10:01.000000",
            "2025-06-04T00:10:01Z",
        ),
    ]
    for symbol, open_text, storage_text, checkpoint_text in historical:
        for port, secret, name, db in ends:
            before = len(by_name[name].payloads)
            payload = {
                "venue": "BINANCE",
                "productType": "SPOT",
                "candles": [raw_candle(symbol, open_text, "100", "110")],
            }
            response = post(port, payload, secret)
            log(
                f"historical {name}/{symbol}: {response.status_code} "
                f"{response.text[:160]}"
            )
            assert response.status_code == 200
            body = response.json()
            assert body["changed"] == 1
            assert body["checkpoints"][0]["latestOpenTime"] == checkpoint_text
            assert by_name[name].wait_for("5m", open_text, 20), (
                f"historical notify {name}/{symbol}"
            )
            row = query(
                dsn(db),
                "SELECT to_char(open_time AT TIME ZONE 'UTC', "
                "'YYYY-MM-DD HH24:MI:SS.US') FROM candles "
                "WHERE instrument_id=%s AND interval='5m'",
                (f"BINANCE:SPOT:{symbol}",),
            )
            log(f"historical storage {name}/{symbol}: {row}")
            assert row == [(storage_text,)]
            replay = post(port, payload, secret)
            log(
                f"historical replay {name}/{symbol}: {replay.status_code} "
                f"{replay.text[:120]}"
            )
            assert replay.status_code == 200 and replay.json()["changed"] == 0
            assert len(by_name[name].payloads) == before + 1
    for port, secret, name, db in ends:
        before = len(by_name[name].payloads)
        rejected = post(
            port,
            {
                "venue": "BINANCE",
                "productType": "SPOT",
                "candles": [
                    raw_candle("AAVEUSDT", "2025-06-04T00:09:59.999999900Z", "100", "110")
                ],
            },
            secret,
        )
        log(f"historical rejected {name}: {rejected.status_code} {rejected.text[:160]}")
        assert rejected.status_code == 400
        assert rejected.json()["code"] == "VALIDATION_ERROR"
        assert "checkpoints" not in rejected.json()
        assert len(by_name[name].payloads) == before
        assert query(
            dsn(db),
            "SELECT count(*) FROM candles WHERE instrument_id='BINANCE:SPOT:AAVEUSDT'",
        ) == [(0,)]

    # 5c) A live, clearly unclosed current-bucket candle must be rejected by
    # both ends: 400 VALIDATION_ERROR, no candle row, no checkpoint movement
    # and no notification. Keep at least 30 seconds to the close+5s grace
    # boundary so the decision is not borderline. The bucket start is derived
    # from the same clock read that produced the offset, so a second boundary
    # between reads cannot misalign the sample.
    deadline = time.time() + 300
    now_epoch = int(datetime.now(timezone.utc).timestamp())
    offset = now_epoch % 300
    while not 15 <= offset <= 270:
        if time.time() > deadline:
            raise RuntimeError("could not observe a safe unclosed-bucket window")
        time.sleep(1)
        now_epoch = int(datetime.now(timezone.utc).timestamp())
        offset = now_epoch % 300
    unclosed_open = datetime.fromtimestamp(now_epoch - offset, tz=timezone.utc)
    log(f"unclosed live open={unclosed_open.isoformat()} bucket_offset={offset}s")
    for port, secret, name, db in ends:
        before = len(by_name[name].payloads)
        response = post(
            port,
            {
                "venue": "BINANCE",
                "productType": "SPOT",
                "candles": [candle("TIAUSDT", unclosed_open, "100", "110")],
            },
            secret,
        )
        log(f"unclosed live {name}: {response.status_code} {response.text[:160]}")
        assert response.status_code == 400
        assert response.json()["code"] == "VALIDATION_ERROR"
        assert (
            response.json()["message"] == "candles[0] is not a closed 5m candle"
        )
        assert "checkpoints" not in response.json()
        assert len(by_name[name].payloads) == before
        assert query(
            dsn(db),
            "SELECT count(*) FROM candles WHERE instrument_id='BINANCE:SPOT:TIAUSDT'",
        ) == [(0,)]
    log("unclosed live candle rejected on both ends without side effects")

    # 6) Constraint failure must be 400 VALIDATION_ERROR on both sides.
    for db in (java_db, py_db):
        with psycopg.connect(dsn(db), autocommit=True) as conn:
            conn.execute(
                "CREATE OR REPLACE FUNCTION pir9_fail() RETURNS trigger AS $$ "
                "BEGIN RAISE EXCEPTION 'forced check' USING ERRCODE='23514'; END "
                "$$ LANGUAGE plpgsql"
            )
            conn.execute(
                "CREATE TRIGGER pir9_fail BEFORE INSERT ON candles FOR EACH ROW "
                "WHEN (NEW.open_time = '2025-06-05T00:05:00Z'::timestamptz) "
                "EXECUTE FUNCTION pir9_fail()"
            )
    error_payload = {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [
            candle("ADAUSDT", ERROR_BASE),
            candle("ADAUSDT", ERROR_BASE + timedelta(minutes=5)),
        ],
    }
    for port, secret, name in (
        (java_port, SECRET_NEW, "java"),
        (py_port, SECRET_OLD, "python-utc"),
    ):
        before = len(by_name[name].payloads)
        response = post(port, error_payload, secret)
        log(f"error {name}: {response.status_code} {response.text[:180]}")
        assert response.status_code == 400
        assert response.json()["code"] == "VALIDATION_ERROR"
        assert len(by_name[name].payloads) == before
    for db in (java_db, py_db):
        rows = query(
            dsn(db),
            "SELECT count(*) FROM candles WHERE instrument_id='BINANCE:SPOT:ADAUSDT'",
        )
        assert rows == [(0,)]
        with psycopg.connect(dsn(db), autocommit=True) as conn:
            conn.execute("DROP TRIGGER pir9_fail ON candles")
            conn.execute("DROP FUNCTION pir9_fail()")

    # 6) Old-only/new-only secrets through rendered Compose settings.
    def rendered_secret(extra: dict[str, str]) -> str:
        env = {"PATH": "/usr/bin:/bin", **extra}
        rendered = subprocess.run(
            [
                "docker",
                "compose",
                "--env-file",
                "/dev/null",
                "--profile",
                "python-api",
                "config",
                "--format",
                "json",
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        api_env = json.loads(rendered)["services"]["public-api"]["environment"]
        sys.path.insert(0, str(ROOT / "runtime/python"))
        from tradepulse_runtime.public_api.config import Settings

        return Settings.from_env(
            {
                **api_env,
                "TRADEPULSE_JWT_SECRET": "round9-jwt-secret-at-least-32-bytes!!",
            }
        ).crypto_ingest_secret

    assert rendered_secret({"TRADEPULSE_BINANCE_FUTURES_INGEST_SECRET": SECRET_OLD}) == SECRET_OLD
    assert (
        rendered_secret({"TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET": SECRET_NEW})
        == SECRET_NEW
    )
    log("compose secret fallback: old-only and new-only OK")

    if os.environ.get("PIR10_FAIL_BEFORE_ROLE") == "1":
        raise RuntimeError("intentional failure before sandbox role creation")

    # 8) Independent runner consumes the committed event on the e2e DB.
    sandbox_sql = resources.work_dir / "sandbox_role.sql"
    # Exclusive creation as root; never follows an existing symlink.
    _write_exclusive(
        sandbox_sql,
        (ROOT / "tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql").read_text(),
    )
    sandbox_sql.chmod(0o644)  # postgres reads it through group permission
    su(f"{PG_BIN}/psql -q -h {sock_dir} -p {pg_port} -d {e2e_db} -f {sandbox_sql}")
    source = '''
def on_bar(ctx):
    b = ctx["bar"]
    if float(b["close"]) > float(b["open"]):
        return {"side": "BUY", "strength": "1.0", "reason": "round9"}
    return {"side": "FLAT"}
'''
    with psycopg.connect(dsn(e2e_db)) as conn:
        user_id = conn.execute(
            "SELECT id FROM users WHERE email='guojiawei@tradepulse.local'"
        ).fetchone()[0]
        strategy_id = conn.execute(
            """
            INSERT INTO strategies (public_id, user_id, name, asset_class, instrument_id,
                interval, status, error_count, execution_json, created_at, updated_at)
            VALUES (%s,%s,'Round9 E2E','CRYPTO','BINANCE:SPOT:BTCUSDT','5m','ACTIVE',0,
                '{"mode":"OFF"}',now(),now()) RETURNING id
            """,
            (uuid4(), user_id),
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO strategy_versions (strategy_id, version_no, dialect, source_text,
                executable_source, transpile_status, created_at)
            VALUES (%s,1,'PYTHON',%s,%s,'OK',now())
            """,
            (strategy_id, source, source),
        )
        conn.execute(
            """
            INSERT INTO strategy_subscriptions (public_id, strategy_id, user_id,
                instrument_id, interval, status, execution_json, created_at, updated_at)
            VALUES (%s,%s,%s,'BINANCE:SPOT:BTCUSDT','5m','ACTIVE','{"mode":"OFF"}',now(),now())
            """,
            (uuid4(), strategy_id, user_id),
        )
    runner = Service(
        "strategy-runner",
        {
            **os.environ,
            "PG_DSN": f"postgresql://runtime_sandbox:tradepulse_sandbox@127.0.0.1:{pg_port}/{e2e_db}",
            "RUNNER_ID": "round9-runner",
            "SWEEP_INTERVAL_SEC": "600",
            "REGISTRY_REFRESH_SEC": "600",
        },
        [str(PY), "-m", "tradepulse_runtime.strategy_runner.main"],
        cwd=ROOT / "runtime/python",
    )
    resources.services.append(runner)
    deadline = time.time() + 30
    runner_ready = False
    while time.time() < deadline:
        if "LISTEN candle_updated, strategy_changed" in runner.log_path.read_text():
            runner_ready = True
            break
        time.sleep(0.3)
    assert runner_ready, "runner LISTEN missing"
    now = datetime.now(timezone.utc)
    epoch = int(now.timestamp())
    e2e_time = datetime.fromtimestamp(epoch - (epoch % 300) - 300, tz=timezone.utc)
    e2e_payload = {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [candle("BTCUSDT", e2e_time, "100", "110", "12.5")],
    }
    response = post(e2e_port, e2e_payload, SECRET_NEW)
    log(f"e2e ingest: {response.status_code} {response.text[:160]}")
    assert response.status_code == 200 and response.json()["changed"] == 1
    target = e2e_time.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert by_name["e2e"].wait_for("5m", target, 30)
    deadline = time.time() + 30
    while time.time() < deadline:
        signals = query(
            dsn(e2e_db),
            "SELECT count(*) FROM signals WHERE strategy_id=%s",
            (strategy_id,),
        )
        if signals == [(1,)]:
            break
        time.sleep(0.3)
    assert signals == [(1,)]
    log(f"e2e signal: {signals}")
    repeat = post(e2e_port, e2e_payload, SECRET_NEW)
    assert repeat.status_code == 200 and repeat.json()["changed"] == 0
    body, headers = signed(e2e_payload, SECRET_NEW)
    with httpx.Client(timeout=10) as client:
        replay = client.post(f"http://127.0.0.1:{e2e_port}{PATH}", content=body, headers=headers)
        assert replay.status_code == 200
        replay = client.post(f"http://127.0.0.1:{e2e_port}{PATH}", content=body, headers=headers)
        assert replay.status_code == 401
        bad_body, bad_headers = signed(e2e_payload, "wrong")
        bad = client.post(f"http://127.0.0.1:{e2e_port}{PATH}", content=bad_body, headers=bad_headers)
        assert bad.status_code == 401
    log("e2e replay/bad-signature: 401")

    # Forced second-write failure: 400 VALIDATION_ERROR, full batch rollback.
    normal_time = e2e_time - timedelta(minutes=15)
    fail_time = e2e_time - timedelta(minutes=10)
    with psycopg.connect(dsn(e2e_db), autocommit=True) as conn:
        conn.execute(
            "CREATE OR REPLACE FUNCTION pir9_e2e_fail() RETURNS trigger AS $$ "
            "BEGIN RAISE EXCEPTION 'forced e2e check' USING ERRCODE='23514'; END "
            "$$ LANGUAGE plpgsql"
        )
        conn.execute(
            f"CREATE TRIGGER pir9_e2e_fail BEFORE INSERT ON candles FOR EACH ROW "
            f"WHEN (NEW.open_time = '{fail_time.strftime('%Y-%m-%dT%H:%M:%SZ')}'::timestamptz) "
            f"EXECUTE FUNCTION pir9_e2e_fail()"
        )
    notifications_before = len(by_name["e2e"].payloads)
    rollback_payload = {
        "venue": "BINANCE",
        "productType": "SPOT",
        "candles": [
            candle("BTCUSDT", normal_time, "100", "101", "1"),
            candle("BTCUSDT", fail_time, "101", "102", "1"),
        ],
    }
    rolled = post(e2e_port, rollback_payload, SECRET_NEW)
    log(f"e2e forced rollback: {rolled.status_code} {rolled.text[:180]}")
    assert rolled.status_code == 400
    assert rolled.json()["code"] == "VALIDATION_ERROR"
    with psycopg.connect(dsn(e2e_db), autocommit=True) as conn:
        conn.execute("DROP TRIGGER pir9_e2e_fail ON candles")
        conn.execute("DROP FUNCTION pir9_e2e_fail()")
    rows = query(
        dsn(e2e_db),
        "SELECT count(*) FROM candles WHERE instrument_id='BINANCE:SPOT:BTCUSDT' "
        "AND interval='5m' AND open_time IN (%s,%s)",
        (normal_time, fail_time),
    )
    assert rows == [(0,)]
    assert query(
        dsn(e2e_db), "SELECT count(*) FROM signals WHERE strategy_id=%s", (strategy_id,)
    ) == [(1,)]
    time.sleep(0.5)
    assert len(by_name["e2e"].payloads) == notifications_before
    log("e2e rollback: no candle/event/signal residue")

    log(f"SUCCESS elapsed={time.time()-started:.1f}s")


def main() -> int:
    started = time.time()
    resources = Resources()
    body_failure: BaseException | None = None
    try:
        run_suite(resources, started)
    except BaseException as exc:  # noqa: BLE001
        body_failure = exc
        log(f"FAILED {type(exc).__name__}: {exc}")
    finally:
        cleanup_diagnostic = cleanup(resources)
    if body_failure is not None:
        raise body_failure
    if cleanup_diagnostic is not None:
        print(f"CLEANUP FAILED: {cleanup_diagnostic}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
