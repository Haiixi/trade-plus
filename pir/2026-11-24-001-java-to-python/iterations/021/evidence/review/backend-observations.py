"""Run at the repository root using the project interpreter. All writes go to a temporary copy."""
from pathlib import Path
import copy
import json
import shutil
import subprocess
import sys
import tempfile

root = Path.cwd()
batch = Path("pir/2026-11-24-001-java-to-python")
e20 = batch / "iterations/020/evidence"
e21 = batch / "iterations/021/evidence"
idx = e21 / "index"
def load(path):
    return json.loads(path.read_bytes())
def gate(work, tag):
    file = idx / "evidence-index.json"
    cmd = [idx / "check_evidence_index.py", file]
    r1 = subprocess.run([sys.executable, "-B", *cmd], cwd=work, capture_output=True)
    build = subprocess.run([sys.executable, "-B", idx/"build_evidence_index.py"], cwd=work, capture_output=True)
    r2 = subprocess.run([sys.executable, "-B", *cmd], cwd=work, capture_output=True)
    if build.returncode or r2.returncode:
        raise ValueError((build.stdout[:500],r2.stdout[:500]))
    item = load(work/file)
    entries = {x["id"]:x for x in item["evidence_register"]}
    out = {}
    for eid in ("ev-020-marketdata-read-dual","ev-021-marketdata-candles-dual"):
        x = entries[eid]
        p = x["pointer_gate"]
        out[eid] = {"missing":p["missing_backend_kinds"],"passing":p["passing"], "chain_ok":x.get("client_chain_state",{}).get("ok"),"chain_backends":list(x.get("client_chain_state",{}).get("backends",{}))}
    print(tag, "exits stale/built/rechecked", [r1.returncode,build.returncode,r2.returncode], "dual",item["summary"]["dual_verified"],out,flush=True)
with tempfile.TemporaryDirectory(prefix="pir21-a-backends-") as tmp:
    w = Path(tmp)
    for src in (batch,Path("tradepulse-bootstrap/src"),Path("runtime/python/tradepulse_runtime"),Path("runtime/python/tests")):
        shutil.copytree(root/src, w/src, ignore=shutil.ignore_patterns("__pycache__"))
    targets = [(w/e20/"marketdata-read"), (w/e21/"marketdata-candles")]
    files = [p / load(p/"latest.json")["results"] for p in targets]
    sources = list(map(load, files))
    def mutate(turn, edit, tag):
        for i,(p,x) in enumerate(zip(files,sources)):
            doc = copy.deepcopy(x)
            if i in turn:
                edit(doc)
            p.write_text(json.dumps(doc))
        gate(w, tag)
    def remove_python(doc):
        del doc["backends"]["clone-python"]
        doc["assertions"] = [a for a in doc["assertions"] if a["clone"]!="clone-python"]
        for row in doc["mappings"]:
            row["replayed_on"]=[v for v in row["replayed_on"] if v!="clone-python"]
            row["steps"]=[v for v in row["steps"] if v["backend"]!="clone-python"]
            row.get("coverage",{}).pop("clone-python",None)
    def java_untyped(doc):
        doc["backends"]["clone-java"].pop("kind")
    def no_response_for_python(doc):
        for row in doc["mappings"]:
            if row["path"] == "/api/v1/marketdata/candles":
                row["steps"]=[s for s in row["steps"] if s["backend"]!="clone-python"]
                cov=row["coverage"]["clone-python"]
                cov.update(observed_steps=[],missing_steps=cov["declared_steps"],ok=False)
    gate(w, "real documented results")
    mutate({0},remove_python,"020 single backend, 021 complete")
    mutate({0,1},remove_python,"020 and 021 single backend")
    mutate({0,1},java_untyped,"020 and 021 explicit Java kind absent")
    mutate({1},no_response_for_python,"021 candles no recorded Python requests/responses, top assertion summaries left")
