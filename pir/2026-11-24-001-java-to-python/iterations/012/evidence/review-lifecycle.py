"""Run with the project's venv. Print cleanup observations before or after repair."""
import importlib.util
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[2] / "009/evidence/run_ingest_suite.py"


def load_suite(tmp):
    spec = importlib.util.spec_from_file_location("ingest_suite", SCRIPT)
    suite = importlib.util.module_from_spec(spec)
    with patch.dict(os.environ, PIR_EVIDENCE_ROOT=str(tmp / "logs")):
        spec.loader.exec_module(suite)
    return suite


def migration_retry(tmp):
    suite = load_suite(tmp)
    work = tmp / "migration"
    work.mkdir()
    data = work / "pgdata"
    data.mkdir()
    commands = []
    proc = Mock()
    proc.poll.return_value = None
    proc.wait.side_effect = subprocess.TimeoutExpired("test-child", 1)
    real_cleanup = suite.cleanup

    def acquire(resources):
        resources.work_dir = work
        resources.data_dir = data
        resources.sock_dir = work / "sock"
        resources.pg_log = work / "postgres.log"
        resources.dirs.append(work)

    def pg(command):
        commands.append(command)
        status = 3 if command.endswith(" status") else 0
        return subprocess.CompletedProcess([], status, stdout="", stderr="")

    def cleanup_after_exit(resources):
        print("F2 registered on entry:", [s.name for s in resources.services])
        proc.poll.return_value = 0
        return real_cleanup(resources)

    with (
        patch.object(suite, "acquire_workspace", acquire),
        patch.object(suite, "_su_run", pg),
        patch.object(suite, "su", pg),
        patch.object(suite, "wait_health"),
        patch.object(suite.subprocess, "Popen", return_value=proc),
        patch.object(suite, "cleanup", cleanup_after_exit),
    ):
        try:
            suite.main()
        except RuntimeError as exc:
            print("F2 original body failure:", exc)
    print("F2 waits:", proc.wait.call_count, "final poll:", proc.poll(),
          "clones:", sum(" -T " in c for c in commands), "work exists:", work.exists())


def listener_timeout(tmp):
    suite = load_suite(tmp)
    work = tmp / "listeners"
    work.mkdir()
    release = Event()
    entered = Event()
    listener = suite.Listener("", "delayed")
    other_service = Mock(name="api")
    other_service.stop.return_value = True

    def delayed_read():
        entered.set()
        release.wait()

    def body(resources, started):
        resources.work_dir = work
        resources.dirs.append(work)
        resources.services.append(other_service)
        listener.start()
        resources.listeners.append(listener)
        assert entered.wait(timeout=5)

    listener.run = delayed_read
    try:
        with patch.object(suite, "run_suite", body):
            rc = suite.main()
        print("F3 main:", rc, "listener alive:", listener.is_alive(),
              "other service stops:", other_service.stop.call_count,
              "work exists:", work.exists())
    finally:
        release.set()
        listener.join(timeout=5)


if __name__ == "__main__":
    with TemporaryDirectory() as owned:
        migration_retry(Path(owned))
        listener_timeout(Path(owned))
