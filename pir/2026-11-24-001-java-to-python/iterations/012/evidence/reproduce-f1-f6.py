"""Reproduce round-11 review findings F1-F6 by driving the real suite control
flow (main / run_suite / cleanup). Substitutions happen only at the pg_ctl,
process-stop and listener boundaries, exactly like the round-11 independent
review verification. The same script is run before and after the fix; every
scenario prints neutral observations (no fixed-behaviour assertions).

Run from anywhere with the project virtual environment:
  runtime/python/.venv/bin/python \
    pir/2026-11-24-001-java-to-python/iterations/012/evidence/reproduce-f1-f6.py
"""

from __future__ import annotations

import importlib.util
import os
import stat
import sys
import tempfile
import uuid
from pathlib import Path
from subprocess import CompletedProcess

REPO = Path("/root/workspace/projects/trade-pulse")
SUITE_PATH = (
    REPO / "pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py"
)
sys.path.insert(0, str(REPO / "runtime/python"))
sys.path.insert(0, str(REPO / "runtime/python/tests"))

OUT: list[str] = []


def say(line: str) -> None:
    OUT.append(line)
    print(line, flush=True)


def load_suite(root: Path):
    os.environ["PIR_EVIDENCE_ROOT"] = str(root)
    spec = importlib.util.spec_from_file_location(f"suite_{uuid.uuid4().hex}", SUITE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def capture_rmtree(module, bucket: list[str]) -> None:
    import shutil

    real = shutil.rmtree

    def recording(path, *args, **kwargs):
        bucket.append(str(path))
        return real(path, *args, **kwargs)

    module.shutil.rmtree = recording


class _Ready:
    def wait(self, timeout=None):
        return True


class StubListener:
    """Listener boundary replacement; mirrors real Thread observable errors."""

    def __init__(self, dsn, name, fail_start=False, fail_stop=False):
        self.dsn = dsn
        self.name = name
        self.payloads: list[str] = []
        self.ready = _Ready()
        self.fail_start = fail_start
        self.fail_stop = fail_stop
        self.started = False
        self.stops = 0

    def start(self):
        if self.fail_start:
            raise RuntimeError("simulated listener start failure")
        self.started = True

    def wait_for(self, interval, open_time, timeout=60):
        return True

    def stop_listener(self):
        self.stops += 1
        if not self.started:
            raise RuntimeError("cannot join thread before it is started")
        if self.fail_stop:
            raise RuntimeError("simulated listener cleanup failure")


class StubService:
    def __init__(self, name, env, cmd, cwd=None):
        self.name = name
        self.stops = 0
        self.stop_results: list[bool] = [True]

    def stop(self) -> bool:
        self.stops += 1
        if len(self.stop_results) > 1:
            return self.stop_results.pop(0)
        return self.stop_results[0]


class FakeRuntime:
    """Scripted su / pg_ctl boundary driven by a mutable state dict."""

    def __init__(self):
        self.state = {
            "start_rc": 0,
            "start_raises": None,
            "status_rcs": [3],  # queue; last value repeats
            "stop_rc": 0,
        }
        self.su_calls: list[str] = []
        self.stop_calls = 0

    def install(self, module):
        outer = self

        def fake_su(cmd, **kwargs):
            outer.su_calls.append(cmd)
            if "initdb" in cmd:
                marker = cmd.split("-D ", 1)[1].split(" ", 1)[0]
                Path(marker, "PG_VERSION").write_text("16\n")
                return CompletedProcess(["su", "postgres", "-c", cmd], 0, "", "")
            if "createdb" in cmd and "-T " in cmd:
                # Only the template clones fail, so the base DB creation and
                # the migrate service itself are reached first.
                raise RuntimeError("simulated clone failure")

        def fake_su_run(cmd, **kwargs):
            if " status" in cmd:
                rcs = outer.state["status_rcs"]
                rc = rcs.pop(0) if len(rcs) > 1 else rcs[0]
                return CompletedProcess(["su", "postgres", "-c", cmd], rc, "", "")
            if " stop " in cmd:
                outer.stop_calls += 1
                return CompletedProcess(
                    ["su", "postgres", "-c", cmd],
                    outer.state["stop_rc"],
                    "server stopped\n",
                    "",
                )
            if " start" in cmd:
                if outer.state["start_raises"] is not None:
                    raise outer.state["start_raises"]
                return CompletedProcess(
                    ["su", "postgres", "-c", cmd],
                    outer.state["start_rc"],
                    "",
                    outer.state.get("start_err", "pg_ctl: could not start server"),
                )
            return CompletedProcess(["su", "postgres", "-c", cmd], 0, "", "")

        module.su = fake_su
        module._su_run = fake_su_run
        module.Service = StubService
        module.Listener = StubListener
        module.wait_health = lambda port, timeout=60: None

    def snapshot_services(self, module):
        return list(module.RESOURCES_SERVICES_SNAPSHOT) if hasattr(
            module, "RESOURCES_SERVICES_SNAPSHOT"
        ) else []


def run_main_observing(module, runtime, rmtree_calls) -> dict:
    """Run module.main(); snapshot cleanup inputs via a wrapper."""
    observed: dict = {}
    real_cleanup = module.cleanup

    def observing_cleanup(resources):
        observed["cleanup_services"] = [
            getattr(service, "name", "?") for service in resources.services
        ]
        observed["cleanup_listeners"] = [
            getattr(listener, "name", "?") for listener in resources.listeners
        ]
        observed["cleanup_cluster_started"] = resources.cluster_started
        result = real_cleanup(resources)
        observed["cleanup_result"] = result
        return result

    module.cleanup = observing_cleanup
    raised = None
    try:
        module.main()
    except BaseException as exc:  # noqa: BLE001
        raised = exc
    observed["raised"] = f"{type(raised).__name__}: {raised}" if raised else None
    observed["stop_calls"] = runtime.stop_calls
    observed["rmtree_calls"] = list(rmtree_calls)
    observed["summary"] = (module.EVIDENCE / "summary.txt").read_text().splitlines()
    observed["work_dir"] = module.resources_ref.work_dir
    observed["data_dir"] = module.resources_ref.data_dir
    return observed


def install_resources_spy(module):
    """Keep a reference to the Resources instance used by main()."""
    real_init = module.Resources.__init__

    def spy_init(self):
        real_init(self)
        module.resources_ref = self

    module.Resources.__init__ = spy_init


def scenario_f1_start_unknown_status4() -> None:
    say("== F1a start rc=1, status rc=4 ==")
    with tempfile.TemporaryDirectory() as tmp:
        module = load_suite(Path(tmp) / "ev")
        runtime = FakeRuntime()
        runtime.state["start_rc"] = 1
        runtime.state["status_rcs"] = [4]
        runtime.install(module)
        install_resources_spy(module)
        calls: list[str] = []
        capture_rmtree(module, calls)
        observed = run_main_observing(module, runtime, calls)
        report(observed)


def scenario_f1_start_known_stopped() -> None:
    say("== F1b start rc=1, status rc=3 (confirmed stopped, control) ==")
    with tempfile.TemporaryDirectory() as tmp:
        module = load_suite(Path(tmp) / "ev")
        runtime = FakeRuntime()
        runtime.state["start_rc"] = 1
        runtime.state["status_rcs"] = [3]
        runtime.install(module)
        install_resources_spy(module)
        calls: list[str] = []
        capture_rmtree(module, calls)
        observed = run_main_observing(module, runtime, calls)
        report(observed)


def scenario_f1_stop_ok_status4() -> None:
    say("== F1c stop rc=0 then status rc=4 (cleanup-level) ==")
    with tempfile.TemporaryDirectory() as tmp:
        module = load_suite(Path(tmp) / "ev")
        runtime = FakeRuntime()
        runtime.state["stop_rc"] = 0
        runtime.state["status_rcs"] = [4]
        runtime.install(module)
        work = Path(tmp) / "work"
        data = work / "pgdata"
        data.mkdir(parents=True)
        (data / "PG_VERSION").write_text("16\n")
        resources = module.Resources()
        resources.work_dir = work
        resources.dirs = [work, data]
        resources.data_dir = data
        resources.pg_log = work / "postgres.log"
        resources.pg_log.write_text("log\n")
        resources.cluster_started = True
        calls: list[str] = []
        capture_rmtree(module, calls)
        diagnostic = module.cleanup(resources)
        say(f"cleanup returned: {diagnostic!r}")
        say(f"rmtree calls: {calls}")
        say(f"pgdata exists after cleanup: {data.exists()}")
        say(f"work_dir exists after cleanup: {work.exists()}")
        summary = (module.EVIDENCE / "summary.txt").read_text().splitlines()
        for line in summary:
            if "CLEANUP" in line:
                say(f"summary: {line}")


def scenario_f1_interrupted_start(status_later, label: str) -> None:
    say(f"== F1d {label} ==")
    with tempfile.TemporaryDirectory() as tmp:
        module = load_suite(Path(tmp) / "ev")
        runtime = FakeRuntime()
        runtime.state["start_rc"] = -2  # pg_ctl killed by signal
        runtime.state["status_rcs"] = status_later
        runtime.install(module)
        install_resources_spy(module)
        calls: list[str] = []
        capture_rmtree(module, calls)
        observed = run_main_observing(module, runtime, calls)
        report(observed)


def report(observed: dict) -> None:
    say(f"raised: {observed['raised']}")
    say(f"cleanup_result: {observed.get('cleanup_result')!r}")
    say(f"cleanup saw cluster_started: {observed.get('cleanup_cluster_started')}")
    say(f"pg_ctl stop calls: {observed['stop_calls']}")
    say(f"rmtree calls: {observed['rmtree_calls']}")
    work = observed["work_dir"]
    data = observed["data_dir"]
    say(f"work_dir exists: {work.exists() if work else None}")
    say(f"pgdata exists: {data.exists() if data else None}")
    for line in observed["summary"]:
        if "CLEANUP" in line or "FAILED" in line or "cleanup done" in line:
            say(f"summary: {line}")


def scenario_f2_migrate_stop_false(clone_fails: bool, retry_succeeds: bool) -> None:
    label = "retry later succeeds" if retry_succeeds else "never exits"
    say(f"== F2 migrate.stop() False ({label}) ==")
    with tempfile.TemporaryDirectory() as tmp:
        module = load_suite(Path(tmp) / "ev")
        runtime = FakeRuntime()
        runtime.install(module)
        if not clone_fails:
            # Let createdb/psql through so the flow would continue past the
            # clone if the deregistration bug were present.
            def permissive_su(cmd, **kwargs):
                if "initdb" in cmd:
                    marker = cmd.split("-D ", 1)[1].split(" ", 1)[0]
                    Path(marker, "PG_VERSION").write_text("16\n")

            module.su = permissive_su
        install_resources_spy(module)
        calls: list[str] = []
        capture_rmtree(module, calls)

        # Wrap Service creation to keep a handle on the migrate stub and
        # inject the unconfirmed first stop.
        real_stub_init = StubService.__init__

        def named_init(self, name, env, cmd, cwd=None):
            real_stub_init(self, name, env, cmd, cwd)
            if name == "migrate-java":
                module.migrate_stub = self
                self.stop_results = [False, True] if retry_succeeds else [False]

        StubService.__init__ = named_init
        try:
            observed = run_main_observing(module, runtime, calls)
        finally:
            StubService.__init__ = real_stub_init
        stub = getattr(module, "migrate_stub", None)
        say(f"migrate stop calls total: {stub.stops if stub else None}")
        say(f"migrate registered at cleanup entry: "
            f"{observed.get('cleanup_services')}")
        report(observed)


def scenario_f3_listener(
    label: str, fail_start_index: int | None, stop_failure_name: str | None
):
    say(f"== F3 {label} ==")
    with tempfile.TemporaryDirectory() as tmp:
        module = load_suite(Path(tmp) / "ev")
        runtime = FakeRuntime()
        runtime.install(module)
        # createdb/psql must succeed so the flow reaches the listener stage.
        module.su = lambda cmd, **kwargs: None
        install_resources_spy(module)
        calls: list[str] = []
        capture_rmtree(module, calls)

        real_listener_init = StubListener.__init__
        names = ["java", "python-utc", "python-asia", "e2e"]

        def scripted_init(self, dsn, name, fail_start=False, fail_stop=False):
            real_listener_init(self, dsn, name, fail_start, fail_stop)
            if fail_start_index is not None and name == names[fail_start_index]:
                self.fail_start = True
            if stop_failure_name is not None and name == stop_failure_name:
                self.fail_stop = True
            module.listener_stubs = getattr(module, "listener_stubs", []) + [self]

        StubListener.__init__ = scripted_init
        try:
            observed = run_main_observing(module, runtime, calls)
        finally:
            StubListener.__init__ = real_listener_init
        for stub in getattr(module, "listener_stubs", []):
            say(
                f"listener {stub.name}: started={stub.started} "
                f"stop_listener_calls={stub.stops}"
            )
        report(observed)


def scenario_f4_permissions() -> None:
    import grp

    say("== F4 workspace permissions after acquire_workspace ==")
    with tempfile.TemporaryDirectory() as tmp:
        module = load_suite(Path(tmp) / "ev")
        resources = module.Resources()
        module.acquire_workspace(resources)
        work = resources.work_dir
        mode = stat.S_IMODE(work.stat().st_mode)
        group = grp.getgrgid(work.stat().st_gid).gr_name
        say(f"work_dir mode: {oct(mode)} group: {group}")
        for path in (resources.data_dir, resources.sock_dir):
            say(
                f"{path.name} mode: {oct(stat.S_IMODE(path.stat().st_mode))} "
                f"owner uid: {path.stat().st_uid}"
            )


def scenario_f5_removal_failure() -> None:
    say("== F5 os.rmdir PermissionError on a registered path ==")
    with tempfile.TemporaryDirectory() as tmp:
        module = load_suite(Path(tmp) / "ev")
        runtime = FakeRuntime()
        runtime.install(module)
        runtime.state["stop_rc"] = 0
        runtime.state["status_rcs"] = [3]
        work = Path(tmp) / "work"
        data = work / "pgdata"
        data.mkdir(parents=True)
        (data / "PG_VERSION").write_text("16\n")
        (work / "postgres.log").write_text("log\n")
        resources = module.Resources()
        resources.work_dir = work
        resources.dirs = [work, data]
        resources.data_dir = data
        resources.pg_log = work / "postgres.log"
        resources.cluster_started = True
        real_rmdir = os.rmdir
        hits: list[str] = []

        def failing_rmdir(path, *args, **kwargs):
            if str(path) == str(work):
                hits.append(str(path))
                raise PermissionError(1, "Operation not permitted", str(path))
            return real_rmdir(path, *args, **kwargs)

        os.rmdir = failing_rmdir
        try:
            diagnostic = module.cleanup(resources)
        finally:
            os.rmdir = real_rmdir
        say(f"os.rmdir injected hits: {hits}")
        say(f"cleanup returned: {diagnostic!r}")
        say(f"work_dir exists after cleanup: {work.exists()}")
        summary = (module.EVIDENCE / "summary.txt").read_text().splitlines()
        for line in summary:
            if "cleanup" in line.lower():
                say(f"summary: {line}")


def scenario_f6_as_of() -> None:
    say("== F6 frozen-clock as_of through signed POST + memory store ==")
    from datetime import datetime, timezone

    import tradepulse_runtime.public_api.crypto_ingest_service as crypto_ingest
    from conftest import MemoryAuthStore, MemoryStoreFactory
    from fastapi.testclient import TestClient
    from tradepulse_runtime.public_api.config import Settings
    from tradepulse_runtime.public_api.main import create_app

    def ns(y, m, d, hh, mm, ss, nano):
        return (
            int(datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc).timestamp())
            * 1_000_000_000
            + nano
        )

    secret = "repro-ingest-secret"
    for label, now in (
        ("00:14:55.123456789Z", ns(2025, 6, 4, 0, 14, 55, 123_456_789)),
        ("00:14:55.999999900Z", ns(2025, 6, 4, 0, 14, 55, 999_999_900)),
    ):
        store = MemoryAuthStore()
        settings = Settings(
            database_url="postgresql://test/test",
            jwt_secret="test-secret-at-least-32-chars-long!!",
            bcrypt_rounds=4,
            crypto_ingest_secret=secret,
        )
        client = TestClient(create_app(settings, MemoryStoreFactory(store)))
        reads: list[int] = []

        def fake_clock(reads=reads):
            reads.append(1)
            return now

        crypto_ingest._clock_ns = fake_clock
        candle = {
            "symbol": "BTCUSDT",
            "interval": "5m",
            "openTime": "2025-06-04T00:10:00Z",
            "open": "100",
            "high": "115",
            "low": "95",
            "close": "110",
            "volume": "12.5",
            "transport": "REST",
        }
        import json
        import time
        from uuid import uuid4

        from tradepulse_runtime.marketdata_collector.signing import signed_headers

        body = json.dumps(
            {"venue": "BINANCE", "productType": "SPOT", "candles": [candle]},
            separators=(",", ":"),
        ).encode()
        headers = signed_headers(
            secret, "POST", "/internal/v1/marketdata/crypto/candles", body,
            timestamp=int(time.time()), nonce=uuid4().hex,
        )
        headers["Content-Type"] = "application/json"
        response = client.post(
            "/internal/v1/marketdata/crypto/candles", content=body, headers=headers
        )
        as_of = store.candles[0]["as_of"].isoformat() if store.candles else None
        say(
            f"now={label} status={response.status_code} as_of={as_of} "
            f"clock_reads={len(reads)} "
            f"notification={store.notifications[0][1] if store.notifications else None}"
        )


def main() -> int:
    scenario_f1_start_unknown_status4()
    scenario_f1_start_known_stopped()
    scenario_f1_stop_ok_status4()
    scenario_f1_interrupted_start([4], "start killed by signal (rc=-2), status stays unknown (4)")
    scenario_f1_interrupted_start(
        [4, 0, 3],
        "start killed by signal (rc=-2), status later confirms running then stopped",
    )
    scenario_f2_migrate_stop_false(clone_fails=True, retry_succeeds=False)
    scenario_f2_migrate_stop_false(clone_fails=False, retry_succeeds=True)
    scenario_f3_listener(
        "middle listener fails to start", fail_start_index=1, stop_failure_name=None
    )
    scenario_f3_listener(
        "started listener raises during cleanup",
        fail_start_index=None,
        stop_failure_name="python-utc",
    )
    scenario_f4_permissions()
    scenario_f5_removal_failure()
    scenario_f6_as_of()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
