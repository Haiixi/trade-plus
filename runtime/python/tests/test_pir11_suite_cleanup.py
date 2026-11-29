"""Branch and fault-injection tests for the PIR ingest-suite cleanup rules.

Round-12 coverage: every test drives the real suite control flow (the main
entry, run_suite and cleanup functions) and substitutes only at the pg_ctl,
process-stop, listener and workspace-acquisition boundaries, asserting
observable results (which directories survive, exit codes, diagnostics).

Round-13 additions: the migration stop-retry and listener-join paths are
exercised through the real ``Service.stop()`` with a real log file handle
(only the external process is replaced) and through real ``Listener``
threads with only their read action replaced, so a repeated stop and a
join-timeout survivor are observed on the actual implementations.

Round-14 additions: a process may exit during the final ``wait(timeout=5)``
that raises ``TimeoutExpired``. Both samples drive the real ``Service.stop()``
(real log file handle, real stop method) inside the real run_suite/cleanup/
main flow; only the external process is replaced by a boundary around a real
helper child whose exit lands deterministically inside that final wait
(kernel status recorded without reaping), so the fall-through ``poll()`` is
observed on the actual implementation without relying on timing.

F1 stop confirmation: pg_ctl status 0 = running, 3 = stopped, anything else
(typically 4 = data directory inaccessible) is unknown and never allows
removal. F2 the migration service stays registered until its exit is
confirmed. F3 only started listeners are registered, one cleanup failure
must not skip the remaining stop actions, and a listener thread that is
still alive after its join timeout is reported with the preserved path.
F4 the workspace is never writable by unrelated accounts. F5 removal
failures are reported with path and error.

Environment requirements: the batch suite script must exist. Tests that drive
the real workspace acquisition (through ``main()`` or ``acquire_workspace``)
execute a real ``chgrp postgres`` / ``chown postgres`` and therefore require
root plus a local ``postgres`` account and group; they skip with a reason
when those are unavailable, following the project convention (see
``test_public_api_deploy.py`` / ``test_public_api_pg.py``).
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import types
import uuid
from pathlib import Path

import pytest

try:  # Unix-only account modules; absent on Windows and some other platforms.
    import grp
    import pwd
except ImportError:  # pragma: no cover - platform-dependent
    grp = None  # type: ignore[assignment]
    pwd = None  # type: ignore[assignment]

SUITE_PATH = (
    Path(__file__).resolve().parents[3]
    / "pir/2026-11-24-001-java-to-python/iterations/009/evidence/run_ingest_suite.py"
)

pytestmark = pytest.mark.skipif(
    not SUITE_PATH.exists(),
    reason=f"batch suite script not found: {SUITE_PATH}",
)


def _local_postgres_available() -> bool:
    if pwd is None or grp is None:
        return False
    try:
        pwd.getpwnam("postgres")
    except KeyError:
        return False
    try:
        grp.getgrnam("postgres")
    except KeyError:
        return False
    return True


IS_ROOT = getattr(os, "getuid", lambda: -1)() == 0
LOCAL_POSTGRES_AVAILABLE = _local_postgres_available()
requires_workspace_acquisition = pytest.mark.skipif(
    not (IS_ROOT and LOCAL_POSTGRES_AVAILABLE),
    reason=(
        "acquire_workspace executes a real 'chgrp postgres'/'chown postgres': "
        f"needs root and a local postgres account and group "
        f"(root={IS_ROOT}, pwd/grp importable={pwd is not None}, "
        f"postgres account/group present={LOCAL_POSTGRES_AVAILABLE})"
    ),
)


def _load_suite(tmp_path, monkeypatch):
    monkeypatch.setenv("PIR_EVIDENCE_ROOT", str(tmp_path / "ev"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    spec = importlib.util.spec_from_file_location(
        f"pir12_run_ingest_suite_{uuid.uuid4().hex}", SUITE_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _track_rmtree(monkeypatch, suite, calls: list[str]) -> None:
    real_rmtree = shutil.rmtree

    def recording_rmtree(path, **kwargs):
        calls.append(str(path))
        return real_rmtree(path, **kwargs)

    monkeypatch.setattr(shutil, "rmtree", recording_rmtree)


class FakePgCtl:
    """Scripted pg_ctl boundary; status_rcs is a queue whose last value repeats."""

    def __init__(self, start_rc=0, status_rcs=(3,), stop_rc=0):
        self.start_rc = start_rc
        self.status_rcs = list(status_rcs)
        self.stop_rc = stop_rc
        self.stop_calls = 0

    def install(self, monkeypatch, module):
        outer = self

        def fake_su(cmd, **kwargs):
            if "initdb" in cmd:
                marker = cmd.split("-D ", 1)[1].split(" ", 1)[0]
                Path(marker, "PG_VERSION").write_text("16\n")

        def fake_su_run(cmd, **kwargs):
            if " status" in cmd:
                rcs = outer.status_rcs
                rc = rcs.pop(0) if len(rcs) > 1 else rcs[0]
                return subprocess.CompletedProcess(
                    ["su", "postgres", "-c", cmd], rc, "", ""
                )
            if " stop " in cmd:
                outer.stop_calls += 1
                return subprocess.CompletedProcess(
                    ["su", "postgres", "-c", cmd],
                    outer.stop_rc,
                    "server stopped\n",
                    "",
                )
            if " start" in cmd:
                return subprocess.CompletedProcess(
                    ["su", "postgres", "-c", cmd],
                    outer.start_rc,
                    "",
                    "pg_ctl: could not start server",
                )
            return subprocess.CompletedProcess(["su", "postgres", "-c", cmd], 0, "", "")

        monkeypatch.setattr(module, "su", fake_su)
        monkeypatch.setattr(module, "_su_run", fake_su_run)
        monkeypatch.setattr(module, "wait_health", lambda port, timeout=60: None)


class StubService:
    """Process boundary replacement; the last stop result repeats."""

    instances: list["StubService"] = []

    def __init__(self, name, env, cmd, cwd=None):
        self.name = name
        self.stops = 0
        self.stop_results = [True]
        StubService.instances.append(self)

    def stop(self) -> bool:
        self.stops += 1
        if len(self.stop_results) > 1:
            return self.stop_results.pop(0)
        return self.stop_results[0]


class StubListener:
    """Listener boundary replacement; mirrors real Thread observable errors."""

    instances: list["StubListener"] = []
    fail_start_name: str | None = None
    fail_stop_name: str | None = None

    def __init__(self, dsn, name):
        self.dsn = dsn
        self.name = name
        self.payloads: list[str] = []
        self.started = False
        self.stops = 0
        StubListener.instances.append(self)

    @property
    def ready(self):
        import threading

        event = threading.Event()
        event.set()
        return event

    def start(self):
        if self.name == StubListener.fail_start_name:
            raise RuntimeError("simulated listener start failure")
        self.started = True

    def wait_for(self, interval, open_time, timeout=60):
        return True

    def stop_listener(self):
        self.stops += 1
        if not self.started:
            raise RuntimeError("cannot join thread before it is started")
        if self.name == StubListener.fail_stop_name:
            raise RuntimeError("simulated listener cleanup failure")


def _install_stubs(monkeypatch, module, reset=True):
    if reset:
        StubService.instances = []
        StubListener.instances = []
        StubListener.fail_start_name = None
        StubListener.fail_stop_name = None
    monkeypatch.setattr(module, "Service", StubService)
    monkeypatch.setattr(module, "Listener", StubListener)


class FakeChildProcess:
    """External process boundary for the real ``Service.stop`` path.

    The real ``Service`` creates a real log file handle; only the child
    process is replaced. ``exited`` models the process state observed by
    ``poll``; a wait times out while the exit is unconfirmed.
    """

    def __init__(self, exited=False, wait_times_out=True):
        self.exited = exited
        self.wait_times_out = wait_times_out
        self.signals: list[signal.Signals] = []
        self.wait_calls = 0
        self.kill_calls = 0

    def poll(self):
        return 0 if self.exited else None

    def send_signal(self, sig):
        self.signals.append(sig)

    def kill(self):
        self.kill_calls += 1

    def wait(self, timeout=None):
        self.wait_calls += 1
        if self.wait_times_out and not self.exited:
            raise subprocess.TimeoutExpired("fake-child", timeout)
        return 0


def _install_pg_and_process(monkeypatch, module, child):
    """Script the su/_su_run/pg_ctl boundaries and the child process.

    Only the suite module's view of ``subprocess`` is replaced: ``Popen``
    returns the fake child, while ``run``/``CompletedProcess``/``TimeoutExpired``
    stay real so a real ``chgrp``/``chown`` inside workspace acquisition keeps
    using the real subprocess machinery. ``commands`` records every su command
    so tests can count clones (``createdb -T``) and cluster stops.
    """

    commands: list[str] = []

    def fake_su(cmd, **kwargs):
        commands.append(cmd)
        if "initdb" in cmd:
            marker = cmd.split("-D ", 1)[1].split(" ", 1)[0]
            Path(marker, "PG_VERSION").write_text("16\n")
        return subprocess.CompletedProcess(["su", "postgres", "-c", cmd], 0, "", "")

    def fake_su_run(cmd, **kwargs):
        commands.append(cmd)
        if " status" in cmd:
            return subprocess.CompletedProcess(["su", "postgres", "-c", cmd], 3, "", "")
        if " stop " in cmd:
            return subprocess.CompletedProcess(
                ["su", "postgres", "-c", cmd], 0, "server stopped\n", ""
            )
        return subprocess.CompletedProcess(["su", "postgres", "-c", cmd], 0, "", "")

    monkeypatch.setattr(module, "su", fake_su)
    monkeypatch.setattr(module, "_su_run", fake_su_run)
    monkeypatch.setattr(module, "wait_health", lambda port, timeout=60: None)
    monkeypatch.setattr(
        module,
        "subprocess",
        types.SimpleNamespace(
            Popen=lambda *args, **kwargs: child,
            CompletedProcess=subprocess.CompletedProcess,
            TimeoutExpired=subprocess.TimeoutExpired,
            STDOUT=subprocess.STDOUT,
            run=subprocess.run,
        ),
    )
    return commands


def _run_main(module):
    raised = None
    try:
        module.main()
    except BaseException as exc:  # noqa: BLE001
        raised = exc
    summary = (module.EVIDENCE / "summary.txt").read_text().splitlines()
    return raised, summary


def _summary_lines(summary, *needles):
    return [line for line in summary if any(needle in line for needle in needles)]


def _work_dirs(tmp_path):
    return sorted(tmp_path.glob("pir11_work_*"))


# ---------------------------------------------------------------------------
# F1: stop confirmation via pg_ctl status classification
# ---------------------------------------------------------------------------


def test_acquisition_failure_cleans_nothing_and_keeps_foreign_dirs(tmp_path, monkeypatch):
    suite = _load_suite(tmp_path, monkeypatch)
    foreign = tmp_path / "foreign-workspace"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("keep")

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    def failing_mkdtemp(prefix):
        raise OSError("simulated workspace acquisition failure")

    monkeypatch.setattr(suite.tempfile, "mkdtemp", failing_mkdtemp)

    with pytest.raises(OSError, match="simulated workspace acquisition failure"):
        suite.main()

    assert calls == []  # nothing was acquired, so nothing may be removed
    assert (foreign / "keep.txt").exists()
    summary = (suite.EVIDENCE / "summary.txt").read_text()
    assert "FAILED OSError" in summary


@requires_workspace_acquisition
def test_start_failure_with_unknown_status_preserves_pgdata(tmp_path, monkeypatch):
    """start rc!=0 and pg_ctl status rc=4 must keep the recovery data (F1)."""
    suite = _load_suite(tmp_path, monkeypatch)
    fake = FakePgCtl(start_rc=1, status_rcs=[4])
    fake.install(monkeypatch, suite)
    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    raised, summary = _run_main(suite)

    assert raised is not None and "status rc=4" in str(raised)
    assert calls == []  # unknown status never removes
    assert fake.stop_calls == 0
    work_dirs = _work_dirs(tmp_path)
    assert len(work_dirs) == 1 and work_dirs[0].exists()
    assert (work_dirs[0] / "pgdata").exists()
    incomplete = _summary_lines(summary, "CLEANUP_INCOMPLETE")
    assert incomplete and "status rc=4" in incomplete[0]
    assert str(work_dirs[0] / "pgdata") in incomplete[0]


@requires_workspace_acquisition
def test_start_failure_confirmed_stopped_recycles_normally(tmp_path, monkeypatch):
    """start rc!=0 with pg_ctl status rc=3 is a confirmed stop: recycle (F1)."""
    suite = _load_suite(tmp_path, monkeypatch)
    fake = FakePgCtl(start_rc=1, status_rcs=[3])
    fake.install(monkeypatch, suite)
    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    raised, summary = _run_main(suite)

    assert raised is not None and "status rc=3" in str(raised)
    assert fake.stop_calls == 0  # never started, nothing to stop
    assert _work_dirs(tmp_path) == []
    # Only this run's acquired workspace was ever a removal candidate.
    assert calls
    assert all("pir11_work_" in path for path in calls)
    assert _summary_lines(summary, "cleanup done")


def test_stop_succeeds_but_unknown_status_preserves(tmp_path, monkeypatch):
    """stop rc=0 followed by pg_ctl status rc=4 must not release the data (F1)."""
    suite = _load_suite(tmp_path, monkeypatch)
    fake = FakePgCtl(stop_rc=0, status_rcs=[4])
    fake.install(monkeypatch, suite)
    work = tmp_path / "work"
    data = work / "pgdata"
    data.mkdir(parents=True)
    (data / "PG_VERSION").write_text("16")
    (work / "postgres.log").write_text("postgres log line")
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("keep")

    resources = suite.Resources()
    resources.work_dir = work
    resources.dirs = [work, data]
    resources.data_dir = data
    resources.pg_log = work / "postgres.log"
    resources.cluster_started = True

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    diagnostic = suite.cleanup(resources)

    assert diagnostic is not None
    assert "pgdata" in diagnostic and "status rc=4" in diagnostic
    assert (data / "PG_VERSION").exists() and work.exists()
    assert (foreign / "keep.txt").exists()
    assert calls == []
    assert (suite.EVIDENCE / "postgres.log").exists()
    summary = (suite.EVIDENCE / "summary.txt").read_text()
    assert "CLEANUP_INCOMPLETE" in summary


def test_unconfirmed_stop_preserves_registered_resources(tmp_path, monkeypatch):
    """Explicit stop failure (rc!=0 for every mode) preserves everything."""
    suite = _load_suite(tmp_path, monkeypatch)
    work = tmp_path / "work"
    data = work / "pgdata"
    data.mkdir(parents=True)
    (data / "PG_VERSION").write_text("16")
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("keep")

    resources = suite.Resources()
    resources.work_dir = work
    resources.dirs = [work, data]
    resources.data_dir = data
    resources.pg_log = work / "postgres.log"
    resources.pg_log.write_text("postgres log line")
    resources.cluster_started = True

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    def failing_su_run(cmd, **kwargs):
        return subprocess.CompletedProcess(
            ["su", "postgres", "-c", cmd], 1, "", "pg_ctl: does not shut down"
        )

    monkeypatch.setattr(suite, "_su_run", failing_su_run)

    diagnostic = suite.cleanup(resources)

    assert diagnostic is not None and "pgdata" in diagnostic
    assert (data / "PG_VERSION").exists()  # cluster data kept for recovery
    assert work.exists()
    assert (foreign / "keep.txt").exists()  # unregistered path untouched
    assert calls == []  # no removal while the stop is unconfirmed
    assert (suite.EVIDENCE / "postgres.log").exists()  # diagnostics copied out
    summary = (suite.EVIDENCE / "summary.txt").read_text()
    assert "CLEANUP_INCOMPLETE" in summary


def test_confirmed_stop_removes_only_registered_resources(tmp_path, monkeypatch):
    """stop rc=0 + pg_ctl status rc=3 recycles; only registered paths are touched."""
    suite = _load_suite(tmp_path, monkeypatch)
    work = tmp_path / "work"
    data = work / "pgdata"
    data.mkdir(parents=True)
    (data / "PG_VERSION").write_text("16")
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("keep")

    resources = suite.Resources()
    resources.work_dir = work
    resources.dirs = [work, data]
    resources.data_dir = data
    resources.pg_log = work / "postgres.log"
    resources.pg_log.write_text("postgres log line")
    resources.cluster_started = True
    resources.ports = []

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    def fake_su_run(cmd, **kwargs):
        if " stop " in cmd:
            return subprocess.CompletedProcess(
                ["su", "postgres", "-c", cmd], 0, "server stopped\n", ""
            )
        return subprocess.CompletedProcess(["su", "postgres", "-c", cmd], 3, "", "")

    monkeypatch.setattr(suite, "_su_run", fake_su_run)

    diagnostic = suite.cleanup(resources)

    assert diagnostic is None
    # Every removal targeted a registered path; the parent removal also took
    # its registered children, so no path outside the registry was touched.
    assert calls and set(calls) <= {str(work), str(data)}
    assert not work.exists() and not data.exists()  # registered paths really gone
    assert (foreign / "keep.txt").exists()
    assert (suite.EVIDENCE / "postgres.log").exists()
    summary = (suite.EVIDENCE / "summary.txt").read_text()
    assert "cleanup done" in summary


@requires_workspace_acquisition
def test_interrupted_start_state_unknown_preserves(tmp_path, monkeypatch):
    """A killed start command (rc=-2) with unknown status preserves the data."""
    suite = _load_suite(tmp_path, monkeypatch)
    fake = FakePgCtl(start_rc=-2, status_rcs=[4])
    fake.install(monkeypatch, suite)
    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    raised, summary = _run_main(suite)

    assert raised is not None and "rc=-2" in str(raised) and "status rc=4" in str(raised)
    assert calls == [] and fake.stop_calls == 0
    work_dirs = _work_dirs(tmp_path)
    assert len(work_dirs) == 1 and (work_dirs[0] / "pgdata").exists()
    assert _summary_lines(summary, "CLEANUP_INCOMPLETE")


@requires_workspace_acquisition
def test_interrupted_start_later_confirmed_running_stops_and_recycles(
    tmp_path, monkeypatch
):
    """Unknown start outcome that later confirms running: stop, verify, recycle."""
    suite = _load_suite(tmp_path, monkeypatch)
    # Classification observes 4 (unknown); cleanup re-check observes 0
    # (running) and after the stop 3 (confirmed stopped).
    fake = FakePgCtl(start_rc=-2, status_rcs=[4, 0, 3])
    fake.install(monkeypatch, suite)
    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    raised, summary = _run_main(suite)

    assert raised is not None and "rc=-2" in str(raised)
    assert fake.stop_calls == 1  # this run's cluster was stopped and verified
    assert _work_dirs(tmp_path) == []
    assert calls  # registered workspace removed after confirmed stop
    assert _summary_lines(summary, "cleanup done")


# ---------------------------------------------------------------------------
# F2: migration service stays registered until its exit is confirmed
# ---------------------------------------------------------------------------


@requires_workspace_acquisition
def test_migrate_first_stop_unconfirmed_then_retry_succeeds(tmp_path, monkeypatch):
    suite = _load_suite(tmp_path, monkeypatch)
    fake = FakePgCtl(start_rc=0, status_rcs=[3], stop_rc=0)
    fake.install(monkeypatch, suite)
    _install_stubs(monkeypatch, suite)

    real_init = StubService.__init__

    def init_with_flaky_migrate(self, name, env, cmd, cwd=None):
        real_init(self, name, env, cmd, cwd)
        if name == "migrate-java":
            self.stop_results = [False, True]  # first stop unconfirmed, retry OK

    monkeypatch.setattr(StubService, "__init__", init_with_flaky_migrate)

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    raised, summary = _run_main(suite)

    migrate = next(s for s in StubService.instances if s.name == "migrate-java")
    assert raised is not None and "migrate-java" in str(raised)
    assert migrate.stops == 2  # inline stop + cleanup retry
    assert _work_dirs(tmp_path) == []  # retry confirmed the exit: recycled
    assert _summary_lines(summary, "cleanup done")


@requires_workspace_acquisition
def test_migrate_never_exits_preserves_workdir_and_reports_name(
    tmp_path, monkeypatch
):
    suite = _load_suite(tmp_path, monkeypatch)
    fake = FakePgCtl(start_rc=0, status_rcs=[3], stop_rc=0)
    fake.install(monkeypatch, suite)
    _install_stubs(monkeypatch, suite)

    real_init = StubService.__init__

    def init_with_stuck_migrate(self, name, env, cmd, cwd=None):
        real_init(self, name, env, cmd, cwd)
        if name == "migrate-java":
            self.stop_results = [False]  # exit never confirmed

    monkeypatch.setattr(StubService, "__init__", init_with_stuck_migrate)

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    raised, summary = _run_main(suite)

    migrate = next(s for s in StubService.instances if s.name == "migrate-java")
    assert raised is not None and "migrate-java" in str(raised)
    assert migrate.stops == 2  # inline stop + cleanup retry, both unconfirmed
    incomplete = _summary_lines(summary, "CLEANUP_INCOMPLETE")
    assert incomplete and "migrate-java" in incomplete[0]
    assert "unconfirmed_processes=['migrate-java']" in incomplete[0]
    work_dirs = _work_dirs(tmp_path)
    assert len(work_dirs) == 1 and work_dirs[0].exists()
    assert calls == []


# ---------------------------------------------------------------------------
# F3: only started listeners are registered; cleanup failures never skip stops
# ---------------------------------------------------------------------------


@requires_workspace_acquisition
def test_listener_start_failure_registers_only_started_and_stops_rest(
    tmp_path, monkeypatch
):
    suite = _load_suite(tmp_path, monkeypatch)
    fake = FakePgCtl(start_rc=0, status_rcs=[3], stop_rc=0)
    fake.install(monkeypatch, suite)
    _install_stubs(monkeypatch, suite)
    StubListener.fail_start_name = "python-utc"  # the middle of four listeners

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    raised, summary = _run_main(suite)

    by_name = {stub.name: stub for stub in StubListener.instances}
    assert set(by_name) == {"java", "python-utc", "python-asia", "e2e"}
    assert raised is not None and "simulated listener start failure" in str(raised)
    assert by_name["java"].started and by_name["java"].stops == 1
    assert not by_name["python-utc"].started and by_name["python-utc"].stops == 0
    for name in ("python-asia", "e2e"):
        assert not by_name[name].started and by_name[name].stops == 0
    # The remaining stop actions all ran: every acquired service and the cluster.
    for name in ("java-api", "python-api", "python-api-tz", "python-api-e2e"):
        service = next(s for s in StubService.instances if s.name == name)
        assert service.stops == 1, name
    assert fake.stop_calls == 1
    assert _work_dirs(tmp_path) == []
    assert _summary_lines(summary, "cleanup done")


@requires_workspace_acquisition
def test_started_listener_cleanup_error_does_not_skip_remaining_stops(
    tmp_path, monkeypatch
):
    suite = _load_suite(tmp_path, monkeypatch)
    fake = FakePgCtl(start_rc=0, status_rcs=[3], stop_rc=0)
    fake.install(monkeypatch, suite)
    _install_stubs(monkeypatch, suite)
    StubListener.fail_stop_name = "python-utc"

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    raised, summary = _run_main(suite)

    by_name = {stub.name: stub for stub in StubListener.instances}
    assert raised is not None  # the body still fails on its own (no real PG)
    for name in ("java", "python-utc", "python-asia", "e2e"):
        assert by_name[name].stops == 1, name  # every listener got its stop call
    for name in ("java-api", "python-api", "python-api-tz", "python-api-e2e"):
        service = next(s for s in StubService.instances if s.name == name)
        assert service.stops == 1, name
    assert fake.stop_calls == 1
    incomplete = _summary_lines(summary, "CLEANUP_INCOMPLETE")
    assert incomplete
    assert "listener python-utc" in incomplete[0]
    work_dirs = _work_dirs(tmp_path)
    assert len(work_dirs) == 1 and work_dirs[0].exists()
    assert calls == []


# ---------------------------------------------------------------------------
# Round 13: the real Service.stop() with a real log handle (only the child
# process replaced) and real Listener threads (only the read action
# replaced) for the migration stop retry and the join-timeout survivor
# ---------------------------------------------------------------------------


@requires_workspace_acquisition
def test_migrate_real_service_stop_retry_confirms_exit_and_recycles(
    tmp_path, monkeypatch
):
    """First stop times out twice, process exits by cleanup: retry recycles.

    The real Service (real log handle, real stop method) runs inside the real
    run_suite flow; only the child process and the su/pg_ctl boundaries are
    replaced. The retry must confirm the exit, finalize the log exactly once
    and let cleanup stop the cluster and recycle the workspace, while the
    entry keeps the original migration failure.
    """
    suite = _load_suite(tmp_path, monkeypatch)
    child = FakeChildProcess(exited=False, wait_times_out=True)
    commands = _install_pg_and_process(monkeypatch, suite, child)

    captured: list = []
    real_cleanup = suite.cleanup

    def cleanup_after_exit(resources):
        captured.extend(resources.services)
        child.exited = True  # the process exits before the final cleanup
        return real_cleanup(resources)

    monkeypatch.setattr(suite, "cleanup", cleanup_after_exit)

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    raised, summary = _run_main(suite)

    assert raised is not None and "migrate-java" in str(raised)
    assert "clone aborted" in str(raised)  # original migration failure kept
    assert [s.name for s in captured] == ["migrate-java"]  # stayed registered
    migrate = captured[0]
    assert child.signals == [signal.SIGTERM]  # only the first stop signalled
    assert child.kill_calls == 1
    assert child.wait_calls == 2  # terminate wait + kill wait, both timed out
    assert [c for c in commands if " -T " in c] == []  # clone count 0
    assert migrate._log.closed  # retry finalized the log handle safely
    assert migrate.stop() is True  # repeatable on the same instance
    assert [c for c in commands if " stop " in c]  # cluster stop confirmed
    assert _work_dirs(tmp_path) == []  # confirmed exits recycle the workspace
    assert calls  # registered paths were removed
    assert _summary_lines(summary, "cleanup done")
    assert not _summary_lines(summary, "CLEANUP_INCOMPLETE")


@requires_workspace_acquisition
def test_migrate_real_service_never_exits_preserves_workdir(tmp_path, monkeypatch):
    """Counter-case: the process is still alive at the final poll.

    Both stop attempts stay unconfirmed; the workspace is preserved,
    ``migrate-java`` is reported and the entry keeps failing non-zero. The
    log handle deliberately stays open for a later recovery retry.
    """
    suite = _load_suite(tmp_path, monkeypatch)
    child = FakeChildProcess(exited=False, wait_times_out=True)
    commands = _install_pg_and_process(monkeypatch, suite, child)

    captured: list = []
    real_cleanup = suite.cleanup

    def cleanup_with_capture(resources):
        captured.extend(resources.services)
        return real_cleanup(resources)

    monkeypatch.setattr(suite, "cleanup", cleanup_with_capture)

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    raised, summary = _run_main(suite)

    assert raised is not None and "migrate-java" in str(raised)
    assert [s.name for s in captured] == ["migrate-java"]
    migrate = captured[0]
    assert child.signals == [signal.SIGTERM, signal.SIGTERM]  # one per attempt
    assert child.kill_calls == 2  # one kill per stop attempt, two attempts
    assert child.wait_calls == 4  # two attempts x (terminate + kill) waits
    assert [c for c in commands if " stop " in c]  # cluster stop still ran
    assert not migrate._log.closed  # kept open for a later recovery retry
    incomplete = _summary_lines(summary, "CLEANUP_INCOMPLETE")
    assert incomplete and "unconfirmed_processes=['migrate-java']" in incomplete[0]
    work_dirs = _work_dirs(tmp_path)
    assert len(work_dirs) == 1 and work_dirs[0].exists()
    assert calls == []  # nothing removed while a process is unconfirmed


# ---------------------------------------------------------------------------
# Round 14: the exit may land inside the final wait(timeout=5) that raises
# TimeoutExpired. Both samples drive the real Service.stop() (real log file
# handle, real stop method) inside the real run_suite/cleanup/main flow;
# only the external process is replaced by a boundary around a real helper
# child whose exit timing is arranged deterministically at the process
# boundary (no sleeps, no timing races).
# ---------------------------------------------------------------------------


class FinalWaitExitBoundary:
    """External process boundary arranging the exit during a chosen wait.

    Mirrors the reviewer's technique: every ``wait`` delegates with timeout 0
    (so it raises while the child lives), signals and kill are no-ops that
    keep the owned child alive for the scheduled observation, and at wait
    number ``exit_at_wait`` (counted across the whole stop sequence) the
    child's stdin is closed and the kernel exit status is recorded without
    reaping (``waitid(WEXITED | WNOWAIT)``) while ``TimeoutExpired`` is still
    raised. ``poll`` always delegates to the real child, so it observes the
    recorded exit only when the caller actually polls.
    """

    def __init__(self, child, exit_at_wait=None):
        self.child = child
        self.exit_at_wait = exit_at_wait
        self.waits = 0

    def poll(self):
        return self.child.poll()

    def send_signal(self, sig):
        pass  # keep the owned child waiting for the scheduled observation

    def kill(self):
        pass

    def wait(self, timeout=None):
        self.waits += 1
        try:
            return self.child.wait(timeout=0)
        except subprocess.TimeoutExpired:
            if self.waits == self.exit_at_wait:
                if self.child.stdin and not self.child.stdin.closed:
                    self.child.stdin.close()
                status = os.waitid(os.P_PID, self.child.pid, os.WEXITED | os.WNOWAIT)
                assert status.si_code == os.CLD_EXITED
                assert status.si_status == 0
            raise


def _final_wait_child():
    """A real helper child that stays alive until its stdin hits EOF."""
    return subprocess.Popen(
        [sys.executable, "-I", "-c", "import sys; sys.stdin.buffer.read(1)"],
        stdin=subprocess.PIPE,
    )


@requires_workspace_acquisition
def test_migrate_exit_at_final_wait_timeout_confirms_and_recycles(
    tmp_path, monkeypatch
):
    """The exit lands inside the final wait timeout: the poll still confirms.

    The first stop attempt times out twice (clone aborted, service stays
    registered); during the cleanup retry's final ``wait(timeout=5)`` the
    helper child exits with code 0 (kernel status recorded, unreaped). The
    final ``poll()`` must confirm that exit, close the log handle, stop the
    cluster and recycle the workspace while the entry keeps the original
    migration failure.
    """
    suite = _load_suite(tmp_path, monkeypatch)
    child = _final_wait_child()
    boundary = FinalWaitExitBoundary(child, exit_at_wait=4)
    commands = _install_pg_and_process(monkeypatch, suite, boundary)

    captured: list = []
    real_cleanup = suite.cleanup

    def cleanup_with_capture(resources):
        captured.extend(resources.services)
        return real_cleanup(resources)

    monkeypatch.setattr(suite, "cleanup", cleanup_with_capture)

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    migrate = None
    try:
        raised, summary = _run_main(suite)

        assert raised is not None and "migrate-java" in str(raised)
        assert "clone aborted" in str(raised)  # original migration failure kept
        assert [c for c in commands if " -T " in c] == []  # clone count 0
        assert boundary.waits == 4  # two attempts x (terminate wait + kill wait)
        assert captured and captured[0].name == "migrate-java"  # stayed registered
        migrate = captured[0]
        assert migrate._log.closed  # the final poll confirmed the exit
        assert [c for c in commands if " stop " in c]  # cluster stop confirmed
        assert _work_dirs(tmp_path) == []  # confirmed exits recycle the workspace
        assert calls  # registered paths were removed
        assert _summary_lines(summary, "cleanup done")
        assert not _summary_lines(summary, "CLEANUP_INCOMPLETE")
        assert migrate.stop() is True  # repeatable on the same instance
    finally:
        if child.stdin and not child.stdin.closed:
            child.stdin.close()
        child.wait(timeout=10)
        if migrate is not None and not migrate._log.closed:
            migrate._log.close()


@requires_workspace_acquisition
def test_migrate_alive_at_final_wait_timeout_preserves_workdir(tmp_path, monkeypatch):
    """Counter-case: the final wait times out with the process still alive.

    Same real flow, but no exit is ever arranged: the final ``poll()`` stays
    None on every attempt, so the log handle stays open, the workspace is
    preserved, the retry reports ``migrate-java`` and the entry keeps
    failing with the original migration error.
    """
    suite = _load_suite(tmp_path, monkeypatch)
    child = _final_wait_child()
    boundary = FinalWaitExitBoundary(child, exit_at_wait=None)
    commands = _install_pg_and_process(monkeypatch, suite, boundary)

    captured: list = []
    real_cleanup = suite.cleanup

    def cleanup_with_capture(resources):
        captured.extend(resources.services)
        return real_cleanup(resources)

    monkeypatch.setattr(suite, "cleanup", cleanup_with_capture)

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    migrate = None
    try:
        raised, summary = _run_main(suite)

        assert raised is not None and "migrate-java" in str(raised)
        assert "clone aborted" in str(raised)  # original migration failure kept
        assert [c for c in commands if " -T " in c] == []  # clone count 0
        assert boundary.waits == 4  # both attempts timed out on both waits
        assert captured and captured[0].name == "migrate-java"
        migrate = captured[0]
        assert migrate.stop() is False  # repeatable: still unconfirmed
        assert not migrate._log.closed  # kept open for a later recovery retry
        assert [c for c in commands if " stop " in c]  # cluster stop still ran
        incomplete = _summary_lines(summary, "CLEANUP_INCOMPLETE")
        assert incomplete and "unconfirmed_processes=['migrate-java']" in incomplete[0]
        work_dirs = _work_dirs(tmp_path)
        assert len(work_dirs) == 1 and work_dirs[0].exists()
        assert calls == []  # nothing removed while the process is unconfirmed
    finally:
        if child.stdin and not child.stdin.closed:
            child.stdin.close()
        child.wait(timeout=10)
        if migrate is not None and not migrate._log.closed:
            migrate._log.close()


def test_registered_listener_alive_after_join_preserves_and_reports(
    tmp_path, monkeypatch
):
    """A registered real thread outlives join(5): non-zero entry, path kept.

    Real Listener threads (real Thread objects, real join) are registered;
    only their read action is replaced. The surviving listener is reported
    by name together with the preserved path while the remaining listener,
    the acquired service and the cluster still receive their stop actions.
    The test releases and reaps its own thread after observing.
    """
    suite = _load_suite(tmp_path, monkeypatch)
    work = tmp_path / "work"
    work.mkdir()
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("keep")

    child = FakeChildProcess(exited=True, wait_times_out=False)
    commands = _install_pg_and_process(monkeypatch, suite, child)
    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    live = suite.Listener("", "delayed")
    entered = threading.Event()
    release = threading.Event()

    def blocked_read():
        entered.set()
        release.wait(timeout=30)

    live.run = blocked_read  # replace only the read action of the real thread
    quick = suite.Listener("", "quick")
    quick.run = lambda: None

    captured: dict = {}

    def body(resources, started):
        resources.work_dir = work
        resources.dirs.append(work)
        resources.data_dir = work / "pgdata"
        resources.cluster_started = True
        other = suite.Service("other-api", {}, ["true"])
        resources.services.append(other)
        captured["service"] = other
        live.start()
        resources.listeners.append(live)
        quick.start()
        resources.listeners.append(quick)
        assert entered.wait(5)

    monkeypatch.setattr(suite, "run_suite", body)

    try:
        rc = suite.main()

        assert rc == 1  # the entry must not report success
        assert live.is_alive()  # observed alive after the join timeout
        other = captured["service"]
        assert other._log.closed  # remaining service stop ran and confirmed
        assert quick.stop.is_set() and not quick.is_alive()  # remaining listener
        assert [c for c in commands if " stop " in c]  # cluster stop still ran
        assert work.exists()  # preserved for recovery
        assert (foreign / "keep.txt").exists()
        assert calls == []  # nothing removed while a listener lives
        summary = (suite.EVIDENCE / "summary.txt").read_text()
        incomplete = [line for line in summary.splitlines() if "CLEANUP_INCOMPLETE" in line]
        assert incomplete
        assert "listener delayed" in incomplete[0]  # listener name reported
        assert str(work) in incomplete[0]  # preserved path reported
    finally:
        release.set()
        live.join(timeout=5)
    assert not live.is_alive()  # the test reaps its own thread


def test_registered_listener_timely_exit_recycles_normally(tmp_path, monkeypatch):
    """Control: a registered real thread that exits promptly recycles."""
    suite = _load_suite(tmp_path, monkeypatch)
    work = tmp_path / "work"
    work.mkdir()

    child = FakeChildProcess(exited=True, wait_times_out=False)
    commands = _install_pg_and_process(monkeypatch, suite, child)
    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    quick = suite.Listener("", "quick")
    quick.run = lambda: None

    captured: dict = {}

    def body(resources, started):
        resources.work_dir = work
        resources.dirs.append(work)
        resources.data_dir = work / "pgdata"
        resources.cluster_started = True
        other = suite.Service("other-api", {}, ["true"])
        resources.services.append(other)
        captured["service"] = other
        quick.start()
        resources.listeners.append(quick)

    monkeypatch.setattr(suite, "run_suite", body)

    rc = suite.main()

    assert rc == 0
    assert not quick.is_alive()
    assert captured["service"]._log.closed
    assert [c for c in commands if " stop " in c]  # cluster stop confirmed
    assert not work.exists() and calls  # registered workspace recycled
    summary = (suite.EVIDENCE / "summary.txt").read_text()
    assert "cleanup done" in summary
    assert "CLEANUP_INCOMPLETE" not in summary


def test_unconfirmed_service_keeps_resources(tmp_path, monkeypatch):
    suite = _load_suite(tmp_path, monkeypatch)
    work = tmp_path / "work"
    data = work / "pgdata"
    data.mkdir(parents=True)
    (data / "PG_VERSION").write_text("16")

    resources = suite.Resources()
    resources.work_dir = work
    resources.dirs = [work, data]
    resources.data_dir = data
    resources.cluster_started = True
    resources.ports = []

    class StuckService:
        name = "stuck-api"

        def stop(self) -> bool:
            return False  # exit never confirmed

    resources.services = [StuckService()]

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    def confirmed_su_run(cmd, **kwargs):
        if " stop " in cmd:
            return subprocess.CompletedProcess(
                ["su", "postgres", "-c", cmd], 0, "server stopped\n", ""
            )
        return subprocess.CompletedProcess(["su", "postgres", "-c", cmd], 3, "", "")

    monkeypatch.setattr(suite, "_su_run", confirmed_su_run)

    diagnostic = suite.cleanup(resources)

    assert diagnostic is not None and "stuck-api" in diagnostic
    assert (data / "PG_VERSION").exists()  # not removed while a process lives
    assert calls == []


# ---------------------------------------------------------------------------
# F4: workspace permissions
# ---------------------------------------------------------------------------


def _perm_for(mode: int, st_uid: int, st_gid: int, uid: int, gid: int) -> int:
    if st_uid == uid:
        shift = 6
    elif st_gid == gid:
        shift = 3
    else:
        shift = 0
    return (mode >> shift) & 0o7


@requires_workspace_acquisition
def test_workspace_permissions_exclude_unrelated_accounts(tmp_path, monkeypatch):
    suite = _load_suite(tmp_path, monkeypatch)
    resources = suite.Resources()
    suite.acquire_workspace(resources)

    postgres = pwd.getpwnam("postgres")
    work = resources.work_dir
    work_mode = stat.S_IMODE(work.stat().st_mode)
    assert work.stat().st_gid == grp.getgrnam("postgres").gr_gid
    assert work_mode & 0o007 == 0  # unrelated accounts: no access at all
    # postgres (group) may traverse and create its PG log in the workspace.
    postgres_perm = _perm_for(
        work_mode, work.stat().st_uid, work.stat().st_gid,
        postgres.pw_uid, postgres.pw_gid,
    )
    assert postgres_perm & 0o1 == 0o1  # traverse
    assert postgres_perm & 0o2 == 0o2  # may create the PG log
    for path in (resources.data_dir, resources.sock_dir):
        mode = stat.S_IMODE(path.stat().st_mode)
        assert path.stat().st_uid == postgres.pw_uid
        assert mode == 0o700  # owned exclusively by this run's PG account
        assert mode & 0o007 == 0
    # No world-writable entry anywhere in the acquired workspace.
    for entry in work.iterdir():
        assert stat.S_IMODE(entry.stat().st_mode) & 0o002 == 0


@requires_workspace_acquisition
def test_partial_acquisition_failure_removes_no_foreign_paths(tmp_path, monkeypatch):
    suite = _load_suite(tmp_path, monkeypatch)
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("keep")

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    real_run = suite.run

    def failing_run(cmd, **kwargs):
        if cmd[:1] == ["chown"]:
            raise subprocess.CalledProcessError(1, cmd)
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(suite, "run", failing_run)

    with pytest.raises(subprocess.CalledProcessError):
        suite.main()

    # Every acquired path was removed; the foreign directory survived.
    assert _work_dirs(tmp_path) == []
    assert calls
    assert all(str(path).startswith(str(tmp_path / "pir11_work_")) for path in calls)
    assert (foreign / "keep.txt").exists()


def test_root_writes_are_exclusive_and_do_not_follow_symlinks(tmp_path, monkeypatch):
    suite = _load_suite(tmp_path, monkeypatch)
    target = tmp_path / "role.sql"
    suite._write_exclusive(target, "v1")
    assert target.read_text() == "v1"
    with pytest.raises(FileExistsError):
        suite._write_exclusive(target, "v2")  # exclusive creation
    assert target.read_text() == "v1"

    outside = tmp_path / "outside.txt"
    outside.write_text("do not touch")
    link = tmp_path / "sandbox_role.sql"
    os.symlink(outside, link)
    with pytest.raises(OSError):
        suite._write_exclusive(link, "evil")  # never follow an existing symlink
    assert outside.read_text() == "do not touch"
    assert link.is_symlink() and link.read_text() == "do not touch"


# ---------------------------------------------------------------------------
# F5: removal failures are diagnosable
# ---------------------------------------------------------------------------


def test_removal_failure_reports_path_and_error_and_preserves(tmp_path, monkeypatch):
    suite = _load_suite(tmp_path, monkeypatch)
    work = tmp_path / "work"
    data = work / "pgdata"
    data.mkdir(parents=True)
    (data / "PG_VERSION").write_text("16")
    (work / "postgres.log").write_text("postgres log line")
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("keep")

    resources = suite.Resources()
    resources.work_dir = work
    resources.dirs = [work, data]
    resources.data_dir = data
    resources.pg_log = work / "postgres.log"
    resources.cluster_started = True
    resources.ports = []

    calls: list[str] = []
    _track_rmtree(monkeypatch, suite, calls)

    def confirmed_su_run(cmd, **kwargs):
        if " stop " in cmd:
            return subprocess.CompletedProcess(
                ["su", "postgres", "-c", cmd], 0, "server stopped\n", ""
            )
        return subprocess.CompletedProcess(["su", "postgres", "-c", cmd], 3, "", "")

    monkeypatch.setattr(suite, "_su_run", confirmed_su_run)

    real_rmdir = os.rmdir

    def failing_rmdir(path, *args, **kwargs):
        if str(path) == str(work):
            raise PermissionError(1, "Operation not permitted", str(path))
        return real_rmdir(path, *args, **kwargs)

    monkeypatch.setattr(os, "rmdir", failing_rmdir)

    diagnostic = suite.cleanup(resources)

    assert diagnostic is not None
    assert str(work) in diagnostic and "PermissionError" in diagnostic
    assert work.exists()  # reported as remaining
    assert (foreign / "keep.txt").exists()
    assert calls == [str(work)]
    summary = (suite.EVIDENCE / "summary.txt").read_text()
    assert "CLEANUP_FAILED" in summary and str(work) in summary


def test_normal_removal_leaves_no_registered_path_behind(tmp_path, monkeypatch):
    """Control for F5: with no injected failure the directory truly disappears."""
    suite = _load_suite(tmp_path, monkeypatch)
    work = tmp_path / "work"
    data = work / "pgdata"
    data.mkdir(parents=True)
    (data / "PG_VERSION").write_text("16")

    resources = suite.Resources()
    resources.work_dir = work
    resources.dirs = [work, data]
    resources.data_dir = data
    resources.cluster_started = True
    resources.ports = []

    def fake_su_run(cmd, **kwargs):
        if " stop " in cmd:
            return subprocess.CompletedProcess(
                ["su", "postgres", "-c", cmd], 0, "server stopped\n", ""
            )
        return subprocess.CompletedProcess(["su", "postgres", "-c", cmd], 3, "", "")

    monkeypatch.setattr(suite, "_su_run", fake_su_run)

    diagnostic = suite.cleanup(resources)

    assert diagnostic is None
    assert not work.exists() and not data.exists()
    summary = (suite.EVIDENCE / "summary.txt").read_text()
    assert "cleanup done" in summary
