"""Index relocation verification for the round 20 evidence index.

Run from the repository root:
  runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks/index-relocation.py

Builds a checkout-shaped copy of this workspace under ANOTHER absolute path
(tradepulse-bootstrap/src, runtime/python including tradepulse_runtime and the
.venv, and pir/2026-11-24-001-java-to-python; the index tool derives every root
from its own location, so no absolute path may leak into the outputs), then
executes FROM THE COPY'S ROOT and with THE COPY'S OWN venv:

  1. an explicit module-resolution probe (the builder's REPO and the imported
     tradepulse_runtime must resolve inside the COPY, never in the sender);
  2. the round 20 index drift check (builder --check);
  3. the round 20 index validation (check_evidence_index.py, both files).

Passing additionally proves the copy's rebuilt end-state index is
byte-identical to the delivered one (determinism across absolute paths).
The delivered workspace is never written by the copy; the copy is removed
afterwards.  This is the index-only part of the round 19 relocation-check.py
(no jar build, no replay, no services).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
# checks -> evidence -> 020 -> iterations -> pir/<batch> -> <repo root>
REPO_ROOT = HERE.parents[5]
BATCH = REPO_ROOT / "pir/2026-11-24-001-java-to-python"
INDEX_020 = BATCH / "iterations/020/evidence/index"
JAVA_BASELINE_019 = BATCH / "iterations/019/evidence/java-baseline"

COPY_PARTS = [
    "tradepulse-bootstrap/src",
    "runtime/python",
    "pir/2026-11-24-001-java-to-python",
]

failures: "list[str]" = []


def check(label: str, condition: bool, detail: str = "") -> bool:
    status = "OK " if condition else "BAD"
    if not condition:
        failures.append(label)
    print(f"  [{status}] {label}" + (f" -- {detail}" if detail else ""))
    return condition


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    started = time.time()
    delivered = {name: sha256_file(INDEX_020 / name)
                 for name in ("evidence-index.json", "evidence-index.start.json")}
    delivered_pointer = sha256_file(JAVA_BASELINE_019 / "latest.json")

    copy_parent = Path(tempfile.mkdtemp(prefix="pir20-index-relocation-"))
    copy_root = copy_parent / "trade-pulse"
    copy_root.mkdir()
    copy_venv = copy_root / "runtime" / "python" / ".venv"
    print(f"copy root: {copy_root}")
    for part in COPY_PARTS:
        source = REPO_ROOT / part
        target = copy_root / part
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, symlinks=True)
        else:
            shutil.copy2(source, target)
        print(f"  copied {part}")

    # 1) module resolution probe inside the copy
    print("== 1. module resolution from the copy ==")
    probe = copy_parent / "probe_index_roots.py"
    builder_rel = "pir/2026-11-24-001-java-to-python/iterations/020/evidence/index/build_evidence_index.py"
    probe.write_text(f'''
import importlib.util, json, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("b", Path("{copy_root}") / "{builder_rel}")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
runtime_rel, _app, _settings = mod.localize_runtime_package()
print(json.dumps({{"repo": str(mod.REPO), "runtime": runtime_rel}}))
''', encoding="utf-8")
    proc = subprocess.run([str(copy_venv / "bin/python"), "-B", str(probe)],
                          cwd=copy_root, capture_output=True, text=True)
    info = {}
    if proc.returncode == 0:
        try:
            info = json.loads(proc.stdout.strip().splitlines()[-1])
        except json.JSONDecodeError:
            info = {}
    else:
        print(proc.stdout[-500:], proc.stderr[-500:])
    check("builder REPO resolves to the copy root", info.get("repo") == str(copy_root),
          str(info.get("repo")))
    check("tradepulse_runtime resolves inside the copy",
          str(info.get("runtime", "")).startswith("runtime/python/tradepulse_runtime"),
          str(info.get("runtime")))

    # 2) builder --check, then a FRESH rebuild, from the copy
    print("== 2. index drift check and fresh rebuild from the copy ==")
    copy_builder = copy_root / builder_rel
    proc = subprocess.run([str(copy_venv / "bin/python"), "-B", str(copy_builder), "--check"],
                          cwd=copy_root, capture_output=True, text=True)
    first = (proc.stdout.strip().splitlines() or ["<no output>"])[0]
    print(f"  builder --check: exit={proc.returncode}  {first}")
    check("builder --check exit 0 (NO-DRIFT) from the copy",
          proc.returncode == 0 and "NO-DRIFT" in proc.stdout,
          (proc.stdout[-300:] + proc.stderr[-200:]) if proc.returncode != 0 else "")
    proc = subprocess.run([str(copy_venv / "bin/python"), "-B", str(copy_builder)],
                          cwd=copy_root, capture_output=True, text=True)
    summary_line = (proc.stdout.strip().splitlines() or ["<no output>"])[0]
    print(f"  builder rebuild: exit={proc.returncode}  {summary_line}")
    check("fresh end-state rebuild exit 0 from the copy", proc.returncode == 0,
          (proc.stdout[-300:] + proc.stderr[-200:]) if proc.returncode != 0 else "")
    for name in ("evidence-index.json", "evidence-index.start.json"):
        copied = sha256_file(copy_root / "pir/2026-11-24-001-java-to-python/iterations/020/evidence/index" / name)
        check(f"copy's freshly rebuilt {name} byte-identical to the delivered one",
              copied == delivered[name], f"{copied[:16]}… vs {delivered[name][:16]}…")
    swapped_text = (copy_root / "pir/2026-11-24-001-java-to-python/iterations/020/evidence/index"
                    / "evidence-index.json").read_text(encoding="utf-8")
    check("copy index text contains no absolute sender path",
          str(REPO_ROOT) not in swapped_text)

    # 3) checker from the copy
    print("== 3. index validation from the copy ==")
    copy_checker = copy_root / "pir/2026-11-24-001-java-to-python/iterations/020/evidence/index/check_evidence_index.py"
    proc = subprocess.run([str(copy_venv / "bin/python"), "-B", str(copy_checker)],
                          cwd=copy_root, capture_output=True, text=True)
    first = (proc.stdout.strip().splitlines() or ["<no output>"])[0]
    print(f"  checker: exit={proc.returncode}  {first[:160]}")
    check("checker exit 0 (both index files OK) from the copy", proc.returncode == 0,
          (proc.stdout[-400:] + proc.stderr[-200:]) if proc.returncode != 0 else "")

    check("delivered latest.json untouched by the copy",
          sha256_file(JAVA_BASELINE_019 / "latest.json") == delivered_pointer)

    shutil.rmtree(copy_parent, ignore_errors=True)
    check("copy removed", not copy_root.exists())
    elapsed = time.time() - started
    print(f"== index relocation summary: failures={len(failures)} elapsed={elapsed:.0f}s ==")
    for failure in failures:
        print(f"INDEX RELOCATION FAILURE: {failure}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
