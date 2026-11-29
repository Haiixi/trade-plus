"""Observe the final wait/poll boundary using a private, local child process."""
import os
import runpy
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch


previous = Path(__file__).resolve().parents[2] / "012/evidence/review-lifecycle.py"
load_suite = runpy.run_path(str(previous))["load_suite"]


class TimeoutBoundary:
    def __init__(self, child, exits):
        self.child = child
        self.exits = exits
        self.waits = 0

    def poll(self):
        return self.child.poll()

    def send_signal(self, sig):
        pass  # Keep the owned child waiting for the selected observation.

    def kill(self):
        pass

    def wait(self, timeout):
        self.waits += 1
        try:
            return self.child.wait(timeout=0)
        except subprocess.TimeoutExpired:
            if self.waits == 4 and self.exits:
                self.child.stdin.close()
                status = os.waitid(os.P_PID, self.child.pid, os.WEXITED | os.WNOWAIT)
                assert status.si_code == os.CLD_EXITED and status.si_status == 0
            raise


def observe(tmp, exits):
    suite = load_suite(tmp)
    work = tmp / "work"
    data = work / "pgdata"
    data.mkdir(parents=True)
    commands = []

    def acquire(resources):
        resources.work_dir = work
        resources.data_dir = data
        resources.sock_dir = work / "sock"
        resources.pg_log = work / "postgres.log"
        resources.dirs.append(work)

    def pg(command):
        commands.append(command)
        return subprocess.CompletedProcess([], 3 if command.endswith(" status") else 0,
                                           stdout="", stderr="")

    argv = [sys.executable, "-I", "-c", "import sys; sys.stdin.buffer.read(1)"]
    with subprocess.Popen(argv, stdin=subprocess.PIPE) as child:
        boundary = TimeoutBoundary(child, exits)
        processes = SimpleNamespace(Popen=lambda *a, **k: boundary,
                                    TimeoutExpired=subprocess.TimeoutExpired, STDOUT=subprocess.STDOUT)
        registered = []
        real_cleanup = suite.cleanup

        def inspect(resources):
            registered.extend(resources.services)
            return real_cleanup(resources)

        try:
            with (
                patch.object(suite, "acquire_workspace", acquire),
                patch.object(suite, "su", pg), patch.object(suite, "_su_run", pg),
                patch.object(suite, "subprocess", processes),
                patch.object(suite, "wait_health"), patch.object(suite, "cleanup", inspect),
            ):
                try:
                    suite.main()
                except RuntimeError as exc:
                    assert "clone aborted" in str(exc)
            assert len(registered) == 1 and boundary.waits == 4
            print("exits_at_final_timeout", exits, "child_poll", child.poll(),
                  "log_closed", registered[0]._log.closed, "work_exists", work.exists(),
                  "clones", sum(" -T " in c for c in commands))
        finally:
            if not child.stdin.closed:
                child.stdin.close()
            child.wait(timeout=5)
            for service in registered:
                service._log.close()


if __name__ == "__main__":
    for exits in (True, False):
        with TemporaryDirectory() as tmp:
            observe(Path(tmp), exits)
