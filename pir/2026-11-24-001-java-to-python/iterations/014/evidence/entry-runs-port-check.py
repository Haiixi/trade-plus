"""Verify all six ports of each round-14 entry run are closed after exit.

Extracts the cluster port from each run's summary.txt and the migrate/java/
uvicorn listener ports from the per-process logs, then connects to each port
to confirm nothing is still listening. Run from anywhere after both entry
runs have exited; exits non-zero if any port is still open.
"""
from __future__ import annotations

import re
import socket
import sys
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parent


def ports_for(run: Path) -> dict[str, int]:
    ports: dict[str, int] = {}
    summary = (run / "summary.txt").read_text()
    match = re.search(r"cluster port=(\d+)", summary)
    assert match, f"cluster port missing in {run}/summary.txt"
    ports["cluster"] = int(match.group(1))
    for log in sorted(run.glob("*.log")):
        if log.name in ("postgres.log", "strategy-runner.log"):
            continue  # cluster port comes from summary.txt; the runner has no TCP port
        text = log.read_text(errors="replace")
        match = re.search(r"Tomcat started on port (\d+)", text)
        if match is None:
            match = re.search(r"Uvicorn running on http://127\.0\.0\.1:(\d+)", text)
        assert match, f"no listener line in {log}"
        ports[log.stem] = int(match.group(1))
    assert len(ports) == 6, f"expected 6 ports (cluster + 5 services), got {ports}"
    return ports


def main() -> int:
    failures: list[str] = []
    for run in sorted(EVIDENCE.glob("run-*")):
        ports = ports_for(run)
        print(f"{run.name}: {len(ports)} ports {ports}")
        for name, port in ports.items():
            with socket.socket() as sock:
                sock.settimeout(0.5)
                open_after = sock.connect_ex(("127.0.0.1", port)) == 0
            print(f"  {name} port={port} open_after_exit={open_after}")
            if open_after:
                failures.append(f"{run.name}:{name}:{port}")
    if failures:
        print("STILL OPEN:", failures)
        return 1
    print("all entry-run ports closed after exit")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
