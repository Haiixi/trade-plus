"""Round 20 port of the round 19 reviewer's four index probes (check-index.py).

The reviewer's exact mutations (cascading, exactly as in
iterations/019/evidence/review/check-index.py) are applied to a temp copy of
the round 20 end-state index and validated with the round 20 checker.  Under
the fixed per-mapping (a)(b)(c) attribution every one of the four must exit 1:

  false-me-without-record                     stored dual without any record
  false-me-with-unrelated-candles-record      covers-only claim on ev-008
                                              (which only ever POSTed
                                              /internal/v1/marketdata/crypto/candles)
  passing-replay-script-missing               script=null on a PASS replay entry
  only-candles-partial-record                 candles row resting only on
                                              ev-016-probe-checkpoints (whose
                                              candles support is voided)

Run from the repository root:
    runtime/python/.venv/bin/python -B \
        pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks/check-index.py

Exit 0 when every probe is rejected.
"""

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

IDX = Path("pir/2026-11-24-001-java-to-python/iterations/020/evidence/index")
base = json.loads((IDX / "evidence-index.json").read_text())


def check(label, doc):
    with tempfile.TemporaryDirectory() as out:
        p = Path(out) / "evidence-index.json"
        p.write_text(json.dumps(doc))
        run = subprocess.run([sys.executable, "-B", str(IDX / "check_evidence_index.py"), str(p)],
                             capture_output=True, text=True)
        first = (run.stdout.strip().splitlines() or ["<no output>"])[0]
        print(f"{label} {run.returncode} {first[:200]}")
        return run.returncode


def entry(d, eid):
    return next(e for e in d["evidence_register"] if e["id"] == eid)


def row(d, key):
    return next(r for r in d["mappings"] if r["key"] == key)


me = "GET /api/v1/auth/me"

d = copy.deepcopy(base)
row(d, me)["dual_verified"] = True
d["summary"]["dual_verified"] += 1
rc1 = check("false-me-without-record", d)

eid = "ev-008-compare-java"
entry(d, eid)["covers"].append(me)
row(d, me)["evidence"].append(eid)
rc2 = check("false-me-with-unrelated-candles-record", d)

d = copy.deepcopy(base)
entry(d, eid)["script"] = None
rc3 = check("passing-replay-script-missing", d)

d = copy.deepcopy(base)
key = "POST /internal/v1/marketdata/crypto/candles"
c = row(d, key)
c["evidence"] = ["ev-016-probe-checkpoints"]
rc4 = check("only-candles-partial-record", d)

codes = [rc1, rc2, rc3, rc4]
print(f"probe exit codes: {codes}")
raise SystemExit(0 if all(code == 1 for code in codes) else 1)
