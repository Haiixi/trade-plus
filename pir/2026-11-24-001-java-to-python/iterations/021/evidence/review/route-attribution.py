"""Review 021 marker attribution with the submitted historical observations. Run at repo root."""
from pathlib import Path
import json
import copy
import runpy
import shutil

batch = Path("pir/2026-11-24-001-java-to-python")
tools = runpy.run_path(str(batch / "iterations/021/evidence/checks/index-counterexamples.py"))
site = tools["workspace_copy"]()
try:
    directory = site / batch / "iterations/016/evidence"
    originals = [directory / ("probe-acceptance-" + zone + ".txt") for zone in ["utc", "newyork"]]
    for file in originals:
        lines = file.read_text().splitlines()
        for side in ["java", "python"]:
            assert any(line.startswith(side + " candles-leading-zero: (400, 'VALIDATION_ERROR'") for line in lines)
            assert side + " checkpoints-leading-zero: (200,)" in lines
        print(file.name, "two backends: candles-leading-zero=400, checkpoints-leading-zero=200")
        evidence = json.loads((directory / file.name.replace("probe-acceptance-","probe-inputs-acceptance-").replace(".txt", ".json")).read_text())["observations"]
        assert evidence["java"]["input matrix"] == evidence["python"]["input matrix"]
        print("real matrix pairs:", len(evidence["java"]["input matrix"]))
    register = site / tools["INDEX_REL"] / "annotations/evidence-register.json"
    original = tools["read_json"](register)
    record = next(e for e in original["entries"] if e["id"] == "ev-016-probe-checkpoints")
    cp, cd = tools["CHECKPOINTS"], tools["CANDLES"]
    original_scenarios = copy.deepcopy(record["mapping_support"][0]["scenarios"])
    # Wrong-route entry: attach actual per-end /candles error markers to the /checkpoints group.
    wrong = {"id":"leading-zero-400","require_all":[side + " candles-leading-zero: (400, 'VALIDATION_ERROR'" for side in ("java","python")]}
    record["mapping_support"][0]["scenarios"].append(wrong)
    # Correct-route but unequal pair: use both complete existing log lines. Only registry changes.
    record["excluded_mappings"] = []
    pair = [line for line in originals[0].read_text().splitlines()
            if any(line.startswith(side+" candles-observation structured venue:") for side in ("java","python"))]
    assert len(pair)==2 and pair[0].split(": ",1)[1] != pair[1].split(": ",1)[1]
    print("two structured-venue bodies differ:", [s.split(": ",1)[1] for s in pair])
    record["mapping_support"].append({"mapping":cd,"dual":True,"scenarios":[{"id":"structured-venue-parity","require_all":pair}]})
    tools["write_json"](register,original)
    b,c,index = tools["rebuild_and_validate"](site)
    by_route=tools["report_entry"](index,record["id"])["mapping_support_status"]
    def get(key,name):
        entry=by_route[key]
        print(name, json.dumps({"requests":entry["attributions"][name]["requests"],"supported":entry["supported"],"dual":entry["dual"],"accepted_scenario":name in entry["scenarios"]}))
        return entry["dual"] and name in entry["scenarios"]
    assert b==0
    misplaced=get(cp, wrong["id"])
    unequal=get(cd, "structured-venue-parity")
    assert all(s["id"] in by_route[cp]["scenarios"] for s in original_scenarios)
    print("review_result", "FAIL" if c==0 and (misplaced or unequal) else "PASS", "wrong-route=",misplaced, "unequal-parity=",unequal)
    raise SystemExit(1 if c==0 and (misplaced or unequal) else 0)
finally:
    shutil.rmtree(site)
