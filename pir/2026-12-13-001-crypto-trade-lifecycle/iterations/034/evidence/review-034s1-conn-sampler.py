#!/usr/bin/env python3
"""Sample established TCP connections of the isolated review stack (by PID).

Loopback peers are counted per sample; any non-loopback peer is logged verbatim.
Read-only: runs `ss` every 2 seconds and appends to the log given as argv[1].
Stops when the Java PID exits or after argv[2] minutes.
"""
from __future__ import annotations

import re
import subprocess
import sys
import time
from datetime import datetime

PIDS = {396948, 397401, 397705, 397725}
LOOPBACK = re.compile(r"^(127\.|\[::1\]|::ffff:127\.|\[::ffff:127\.)")
PID_RE = re.compile(r"pid=(\d+)")


def main() -> int:
    log_path = sys.argv[1]
    max_minutes = float(sys.argv[2]) if len(sys.argv) > 2 else 90.0
    samples = loopback = external = 0
    peers = {}
    started = time.time()
    with open(log_path, "a", encoding="utf-8") as log:
        log.write(f"sampler start {datetime.now().astimezone().isoformat(timespec='seconds')} pids={sorted(PIDS)}\n")
        while time.time() - started < max_minutes * 60:
            try:
                if not any(__import__("os").path.exists(f"/proc/{p}") for p in PIDS if p == 396948):
                    break
                out = subprocess.run(["ss", "-tnpH", "state", "established"], capture_output=True, text=True, timeout=10).stdout
            except Exception as exc:  # noqa: BLE001
                log.write(f"ss error: {exc}\n")
                out = ""
            samples += 1
            for line in out.splitlines():
                m = PID_RE.search(line)
                if not m or int(m.group(1)) not in PIDS:
                    continue
                parts = line.split()
                peer = parts[3] if len(parts) > 3 else "?"
                if LOOPBACK.search(peer):
                    loopback += 1
                else:
                    external += 1
                    key = f"{m.group(1)}->{peer}"
                    peers[key] = peers.get(key, 0) + 1
                    log.write(f"NON-LOOPBACK {datetime.now().astimezone().isoformat(timespec='seconds')} {line.strip()}\n")
            time.sleep(2)
        log.write(
            f"sampler end {datetime.now().astimezone().isoformat(timespec='seconds')} samples={samples} "
            f"loopback_connections={loopback} non_loopback_connections={external} peers={peers}\n"
        )
    print(f"samples={samples} loopback={loopback} non_loopback={external} peers={peers}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
