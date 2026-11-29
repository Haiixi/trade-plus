"""Independent sanitation re-scan for a java-baseline run (verification only).

Usage:
  runtime/python/.venv/bin/python \
    pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline/rescan_secrets.py <secrets-dump.json> <run-dir>

Reads the secret values exported by PIR19_SECRETS_DUMP (written outside the
evidence tree; includes the historical values both clones issued) and searches
every file under the run directory for each raw value. Prints per-value hit
counts; exits non-zero when anything hits.
"""
import json
import sys
from pathlib import Path

dump = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
run_dir = Path(sys.argv[2])
values = [(value, alias) for value, alias in dump["pairs"]]
values += [(value, alias) for value, alias in dump["historical"]]
total_hits = 0
files = [p for p in sorted(run_dir.rglob("*")) if p.is_file()]
for value, alias in values:
    hits = 0
    for path in files:
        data = path.read_bytes()
        hits += data.count(value.encode("utf-8"))
    if hits:
        print(f"HIT {alias}: {hits}")
        total_hits += hits
print(f"values_checked={len(values)} files={len(files)} total_hits={total_hits}")
raise SystemExit(1 if total_hits else 0)
