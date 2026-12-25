#!/usr/bin/env python3
"""Sample established TCP connections of the isolated R35 E2E stack processes (by PID list file).

Usage: r35-conn-sampler.py <pidfile> <outfile> <stopfile> <interval_sec>
Appends classification counts; NON-LOOPBACK lines are logged verbatim.
Also tracks whether each PID exists; stops on stopfile.
"""
import ipaddress, os, re, subprocess, sys, time
from datetime import datetime

pidfile, outfile, stopfile, interval = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
LOOP = re.compile(r"^(127\.|\[::1\]|::ffff:127\.|\[::ffff:127\.)")
LINK_LOCAL = (ipaddress.ip_network("fe80::/10"), ipaddress.ip_network("169.254.0.0/16"))

def classify(peer):
    host = peer.rsplit(":", 1)[0].strip("[]")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_loopback or (getattr(ip, "ipv4_mapped", None) is not None and ip.ipv4_mapped.is_loopback):
            return "loopback"
        if any(ip in net for net in LINK_LOCAL):
            return "link-local"
        return "EXTERNAL"
    except ValueError:
        return "EXTERNAL" if host not in ("localhost",) else "loopback"

def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")

pids = set()
try:
    pids = {int(x) for x in open(pidfile).read().split() if x.strip().isdigit()}
except OSError:
    pass

samples = loopback = external = 0
other = {}
with open(outfile, "a", encoding="utf-8") as log:
    log.write(f"# sampler start {now()} pids={sorted(pids)}\n")
    while not os.path.exists(stopfile):
        try:
            out = subprocess.run(["ss", "-tnpH", "state", "established"], capture_output=True, text=True, timeout=10).stdout
        except Exception as exc:  # noqa: BLE001
            log.write(f"# ss error {exc}\n")
            out = ""
        samples += 1
        for line in out.splitlines():
            m = re.search(r"pid=(\d+)", line)
            if not m or int(m.group(1)) not in pids:
                continue
            parts = line.split()
            peer = parts[3] if len(parts) > 3 else "?"
            cls = classify(peer)
            if cls == "loopback":
                loopback += 1
            else:
                external += 1
                key = f"{m.group(1)}->{peer}:{cls}"
                other[key] = other.get(key, 0) + 1
                log.write(f"NON-LOOPBACK {now()} {cls} {line.strip()}\n")
        time.sleep(interval)
    log.write(f"# sampler end {now()} samples={samples} loopback_connections={loopback} non_loopback_connections={external} peers={other}\n")
print(f"samples={samples} loopback={loopback} non_loopback={external} peers={other}")
