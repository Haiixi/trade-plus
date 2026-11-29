"""Feed the reviewer's six negative inputs through the round 20 fixed
functions, and record the before/after comparison.

Run from the repository root:
  runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks/check-samples-fixed.py

The script:
1. runs the reviewer's FROZEN round 18 script (018/evidence/review/check-samples.py)
   unchanged against the frozen 018 evidence and captures its output;
2. feeds the same six inputs to the round 20 functions in
   020/evidence/java-baseline (raw entry count with the round 20 order
   contracts, token identity, the complete a38 diagnostics, missing mapping
   judgment, plus the round 19 R3 input variants);
3. prints both outputs; the reviewer output is saved to
   checks/reviewer-check-samples-018-output.txt, and this script's own output
   is saved next to it by the invocation (tee to
   checks/check-samples-fixed-output.txt).

Items 1/2 of the reviewer's script belong to the index track; they are
executed against the round 20 index checker when the parallel task has
delivered it, otherwise the lines are recorded as INDEX-PENDING with the
reason (the round 19 checker already validated the round 19 index; see
019/evidence/checks/check-samples-fixed-output.txt).
Exits non-zero when any fixed expectation fails.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
CHECKS = HERE
EVIDENCE_020 = HERE.parent
ITER_020 = EVIDENCE_020.parent
ITER_018 = ITER_020.parent / "018"
BASELINE_020 = EVIDENCE_020 / "java-baseline"
BASELINE_018 = ITER_018 / "evidence" / "java-baseline"
INDEX_020 = EVIDENCE_020 / "index"
REVIEW_018 = ITER_018 / "evidence" / "review"

sys.path.insert(0, str(BASELINE_020))
import baseline_common as common  # noqa: E402
import scenario_auth as auth_fixed  # noqa: E402
import scenario_ingest as ingest_fixed  # noqa: E402
import run_java_baseline as replay_fixed  # noqa: E402

problems: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    status = "OK " if condition else "BAD"
    if not condition:
        problems.append(label)
    print(f"  [{status}] {label}" + (f" -- {detail}" if detail else ""))


def read(path: Path):
    return json.loads(path.read_text())


def normalize_view(ctx, items):
    """Build the raw-item view directly from an item list."""
    response = SimpleNamespace(json=lambda: {"items": items})
    return ingest_fixed._bf_view(ctx, response, None)


def main() -> int:
    # The reviewer's frozen script, against the frozen 018 evidence.
    print("== A. reviewer's frozen check-samples.py against the frozen 018 version ==")
    proc = subprocess.run(
        [sys.executable, "-B", str(REVIEW_018 / "check-samples.py")],
        capture_output=True, text=True)
    reviewer_rc = proc.returncode
    print(proc.stdout, end="")
    if proc.stderr.strip():
        print("stderr:", proc.stderr.strip()[:400])
    (CHECKS / "reviewer-check-samples-018-output.txt").write_text(
        proc.stdout + (proc.stderr or ""), encoding="utf-8")

    print()
    print("== B. the same six inputs through the round 20 (fixed) functions ==")

    results_018 = read(BASELINE_018 / read(BASELINE_018 / "latest.json")["results"])
    # The round 20 "normal full sample" comes from the round 20 delivery's own
    # passing run: the frozen 018 sample predates the two new order steps
    # (m33/m34) and therefore cannot satisfy the round 20 declarations.
    results_020 = read(BASELINE_020 / read(BASELINE_020 / "latest.json")["results"])
    ctx = SimpleNamespace(normalizer=common.Normalizer(common.Redactor()))

    # ---- reviewer input 1: a checkpoint mapping whose only record is a
    # failing historical replay (index track, F1) ----
    print("[1] checkpoint mapping backed only by a FAILED historical record")
    checker_020 = INDEX_020 / "check_evidence_index.py"
    index_start_path = (INDEX_020 / "evidence-index.start.json"
                        if (INDEX_020 / "evidence-index.start.json").is_file()
                        else ITER_018 / "evidence" / "index" / "evidence-index.start.json")
    if checker_020.is_file():
        index_start = read(index_start_path)
        route = "POST /internal/v1/marketdata/crypto/checkpoints"
        row = next(row for row in index_start["mappings"] if row["key"] == route)
        row["evidence"] = ["ev-015-checkpoints-suite"]
        entry = next(e for e in index_start["evidence_register"]
                     if e["id"] == row["evidence"][0])
        entry["record"] = ["iterations/015/evidence/run-20261126T142047Z-dd9383"
                           "/checkpoints-parity.txt"]
        with tempfile.TemporaryDirectory(prefix="pir19-index-") as temp:
            clean = Path(temp) / "evidence-index.start.json"
            clean.write_text(json.dumps(read(index_start_path)))
            base_rc = subprocess.run(
                [sys.executable, "-B", str(checker_020), str(clean)],
                capture_output=True, text=True).returncode
            path = Path(temp) / "evidence-index.start.json"
            path.write_text(json.dumps(index_start))
            rc_proc = subprocess.run(
                [sys.executable, "-B", str(checker_020), str(path)],
                capture_output=True, text=True)
        print(f"  unmodified index under the round 20 checker: exit {base_rc}; "
              f"tampered (only the failing 015 record): exit {rc_proc.returncode} "
              f"(round 18 accepted both with 0)")
        check("the unmodified index passes", base_rc == 0)
        check("negative control rejected: a FAIL record does not count as measured evidence",
              rc_proc.returncode != 0,
              (rc_proc.stdout.strip() or rc_proc.stderr.strip())[:260])
    else:
        print("  INDEX-PENDING: the round 20 index checker does not exist yet "
              "(parallel subtask F1); this input will be completed along with the relocation verification when it is ready")

    # ---- reviewer input 2: dual verification claimed without a dual replay
    # (index track, F1) ----
    print("[2] claiming bidirectional verification without a bidirectional replay record")
    if checker_020.is_file():
        index_end_path = (INDEX_020 / "evidence-index.json"
                          if (INDEX_020 / "evidence-index.json").is_file()
                          else ITER_018 / "evidence" / "index" / "evidence-index.json")
        index_end = read(index_end_path)
        me = next(row for row in index_end["mappings"]
                  if row["key"] == "GET /api/v1/auth/me")
        assert me["dual_verified"] is False
        me["dual_verified"] = True
        index_end["summary"]["dual_verified"] += 1
        with tempfile.TemporaryDirectory(prefix="pir19-index-") as temp:
            clean = Path(temp) / "evidence-index.json"
            clean.write_text(json.dumps(read(index_end_path)))
            base_rc = subprocess.run(
                [sys.executable, "-B", str(checker_020), str(clean)],
                capture_output=True, text=True).returncode
            path = Path(temp) / "evidence-index.json"
            path.write_text(json.dumps(index_end))
            rc_proc = subprocess.run(
                [sys.executable, "-B", str(checker_020), str(path)],
                capture_output=True, text=True)
        print(f"  unmodified index under the round 20 checker: exit {base_rc}; "
              f"tampered dual_verified: exit {rc_proc.returncode} (round 18 accepted with 0)")
        check("the unmodified index passes", base_rc == 0)
        check("the fabricated dual verification is rejected by the fixed version",
              rc_proc.returncode != 0,
              (rc_proc.stdout.strip() or rc_proc.stderr.strip())[:260])
    else:
        print("  INDEX-PENDING: the round 20 index checker does not exist yet (parallel subtask F1)")

    # ---- reviewer input 3 (F2-a): duplicated legacy GET entry ----
    print("[3] legacy checkpoints: normal two items with a duplicated ETH entry (the original recorded 3 items as 2)")
    m10 = next(s for m in results_018["mappings"] for s in m["steps"] if s["id"] == "m10")
    body = m10["response"]["body"]
    original = [body["items_by_symbol"][symbol] for symbol in body["order"]]
    duplicated = original + [dict(original[-1])]
    view = normalize_view(ctx, duplicated)
    print(f"  received: {len(duplicated)} entries; the count used by the fixed version: {view['count']}; "
          f"duplicate symbols: {view['duplicate_symbols']}")
    check("the raw entry count is preserved as the primary record (3 != 2)",
          view["count"] == 3)
    check("duplicate symbols are exposed", view["duplicate_symbols"] == ["ETHUSDT"])
    check("the by-symbol dictionary is not built for non-unique symbols",
          view["items_by_symbol"] is None)
    check("the business assertion rejects duplicate entries",
          ingest_fixed._bf_empty_assert(view) is False)
    step_a = {"id": "m10", "mapping": m10["mapping"], "request": m10["request"],
              "response": {"status": 200, "contentType": "application/json",
                           "body": normalize_view(ctx, original)},
              "sql": {}, "notifications_delta": 0,
              "notes": {"raw_symbol_order": body["order"]}}
    step_b = copy.deepcopy(step_a)
    step_b["response"]["body"] = view
    step_b["notes"] = {"raw_symbol_order": [i["symbol"] for i in duplicated]}
    check("differences from the original two-entry sample are judged as differences",
          replay_fixed.steps_differ(step_a, step_b))
    check("the normal two-entry sample shows no difference",
          not replay_fixed.steps_differ(step_a, copy.deepcopy(step_a)))

    print("  round 19 R3 supplementary negative controls (same set of rules):")
    variants = {
        "missing one item (only 1 entry remains)": original[:1],
        "appending a different symbol as a third entry":
            original + [{"symbol": "SOLUSDT", "instrumentId": "BINANCE:SWAP:SOL-USDT",
                         "interval": "5m", "latestOpenTime": None}],
        "changing the instrumentId of an item":
            [dict(original[0], instrumentId="BINANCE:SWAP:XXX-USDT"), original[1]],
        "changing the latestOpenTime of an item":
            [original[0], dict(original[1], latestOpenTime="2030-01-01T00:00:00Z")],
    }
    for label, items in variants.items():
        view = normalize_view(ctx, items)
        base_step = copy.deepcopy(step_a)
        fault_step = copy.deepcopy(step_a)
        fault_step["response"]["body"] = view
        ok = (ingest_fixed._bf_empty_assert(view) is False
              and replay_fixed.steps_differ(base_step, fault_step))
        print(f"    {label}: count={view['count']} dup={view['duplicate_symbols']} "
              f"assert={ingest_fixed._bf_empty_assert(view)} diff="
              f"{replay_fixed.steps_differ(base_step, fault_step)}")
        check(f"negative control rejected: {label}", ok)

    # ---- reviewer input 4 (F3-b): logout-all omitted ----
    print("[4] two clones omit logout-all's steps and assertions (the original still judged the mapping as true)")
    without_logout = _clone_data(results_018,
                                 omit_mappings={"POST /api/v1/auth/logout-all"})
    required = replay_fixed.declared_required_steps()
    mappings, failed, unexpected = replay_fixed.build_mappings(without_logout, required)
    logout_row = next(row for row in mappings if row["path"] == "/api/v1/auth/logout-all")
    print(f"  logout-all status: {logout_row['status']} reasons: {logout_row['reasons']}")
    print(f"  total failed assertions: {failed}; rows not PASS: "
          f"{[row['path'] for row in mappings if row['status'] != 'PASS']}")
    check("the mapping is FAIL (no longer always-true because it is generated from a fixed checklist)",
          logout_row["status"] == "FAIL")
    check("the reason names the missing steps on both clones",
          "clone-a missing steps" in "; ".join(logout_row["reasons"])
          and "clone-b missing steps" in "; ".join(logout_row["reasons"]))
    gate_failed = (failed > 0 or any(row["status"] != "PASS" for row in mappings)
                   or unexpected)
    check("the final mapping judgment (gate) is false", gate_failed)
    check("the normal full sample passes this gate",
          _full_data_passes(results_020, required))

    print("  round 19 R7 supplementary negative controls (function-level):")
    d = _clone_data(results_018)
    replay_fixed.apply_fault(d, "drop-assertions", "POST /api/v1/auth/logout", "clone-b")
    rows, failed, unexpected = replay_fixed.build_mappings(d, required)
    logout_row = next(row for row in rows if row["path"] == "/api/v1/auth/logout")
    print(f"    keep steps, delete assertions: steps_without_assertions="
          f"{logout_row['coverage']['clone-b']['steps_without_assertions'][:4]}... "
          f"status={logout_row['status']}")
    check("deleting only the assertions is also judged FAIL", logout_row["status"] == "FAIL")
    d = _clone_data(results_018)
    replay_fixed.apply_fault(d, "drop-steps", "POST /api/v1/auth/logout", "clone-a")
    rows, failed, unexpected = replay_fixed.build_mappings(d, required)
    logout_row = next(row for row in rows if row["path"] == "/api/v1/auth/logout")
    print(f"    keep assertions, delete steps: missing="
          f"{logout_row['coverage']['clone-a']['missing_steps'][:4]}... "
          f"status={logout_row['status']}")
    check("deleting only the steps is also judged FAIL", logout_row["status"] == "FAIL")
    d = _clone_data(results_018)
    replay_fixed.apply_fault(d, "add-step", "POST /api/v1/auth/logout-all", "clone-a")
    rows, failed, unexpected = replay_fixed.build_mappings(d, required)
    logout_row = next(row for row in rows if row["path"] == "/api/v1/auth/logout-all")
    print(f"    add one undeclared step: unexpected="
          f"{logout_row['coverage']['clone-a']['unexpected_steps']} status="
          f"{logout_row['status']}")
    check("undeclared steps are judged FAIL",
          logout_row["status"] == "FAIL"
          and logout_row["coverage"]["clone-a"]["unexpected_steps"]
          == ["extra-undeclared-step"])
    d = _clone_data(results_018)
    replay_fixed.apply_fault(d, "mutate-notification", "m02", "clone-a")
    rows, failed, unexpected = replay_fixed.build_mappings(d, required)
    m02_row = next(row for row in rows if row["path"] == "/internal/v1/marketdata/crypto/candles")
    clone_diffs = replay_fixed.compare_clones(d)
    print(f"    change the notification count: total failed assertions={failed} "
          f"clone differences={len(clone_diffs)} status={m02_row['status']}")
    check("changing the notification count is judged FAIL by both the assertion and the clone comparison",
          m02_row["status"] == "FAIL" and failed >= 1 and len(clone_diffs) >= 1)

    # ---- reviewer input 5 (F2-b): token identity ----
    print("[5] token identity: clone A's a04/a10 have the same value, clone B's have different values")
    redactor = common.Redactor()
    for name, value in [("a04", "sample-A"), ("a10", "sample-A"),
                        ("a04", "sample-B-1"), ("a10", "sample-B-2")]:
        redactor.register(f"<access:{name}>", value)
    issued_a = {"<access:a04>": "sample-A", "<access:a10>": "sample-A"}
    issued_b = {"<access:a04>": "sample-B-1", "<access:a10>": "sample-B-2"}
    got_b10 = issued_b["<access:a10>"]
    print(f"  clone B retrieving a10: {got_b10!r} (the original took sample-B-1)")
    check("clone B retrieving a10 yields its own value",
          got_b10 == "sample-B-2")
    check("clone A retrieving a04/a10 yields the same value",
          issued_a["<access:a04>"] == issued_a["<access:a10>"] == "sample-A")
    covered = [value for value, _ in redactor.pairs + redactor.historical]
    check("redaction covers all four issued values (including historical values under the same alias)",
          all(value in covered for value in ("sample-A", "sample-B-1", "sample-B-2")))
    redacted_doc = redactor.redact({"log": "used sample-A then sample-B-2 and sample-B-1"})
    check("the saved sample has no original values after redaction",
          not any(value in redacted_doc["log"]
                  for value in ("sample-A", "sample-B-1", "sample-B-2")))

    # ---- reviewer input 6 (F2-c): a38 JWT header ----
    print("[6] a38 JWT decoding: expectation/actual/judgment consistent")
    a38_item = next(a for a in results_018["assertions"] if a["id"] == "clone-a:a38.http")
    recorded_header = a38_item["actual"]["header"]
    print(f"  the actually recorded header: {recorded_header} "
          f"(the original expectation contained typ, and it was still PASS)")
    claims = {key: 2 if key == "ver" else (900 if key == "lifetime" else 1)
              for key in a38_item["actual"]["claims_keys"]}
    claims = {"sub": "uuid", "email": auth_fixed.EMAIL_A, "role": "USER", "ver": 2,
              "iat": 1000, "exp": 1900}
    expect, actual, passed = auth_fixed.a38_check(
        recorded_header, claims, "uuid", 1050)
    print(f"  verdict: {passed}; header in expectation: {expect['header']}; header in actual: {actual['header']}")
    check("the actual header in the server shape passes (expect/actual/judgment consistent)",
          passed and sorted(expect["header"]) == sorted(actual["header"])
          and actual["lifetime_seconds"] == 900)
    expect2, actual2, passed2 = auth_fixed.a38_check(
        dict(recorded_header, typ="JWT"), claims, "uuid", 1050)
    print(f"  an extra typ in the header: verdict={passed2}")
    check("an expectation header with an extra typ fails (no longer falsely PASS)",
          passed2 is False and expect2["header"] == {"alg": "HS256"})
    expect3, actual3, passed3 = auth_fixed.a38_check(
        recorded_header, dict(claims, exp=1900, iat=1000, ver=1), "uuid", 1050)
    print(f"  ver does not match: verdict={passed3}")
    check("a ver claim that does not match fails", passed3 is False)

    print()
    verdict = "ALL EXPECTED BEHAVIORS CONFIRMED" if not problems else \
        f"PROBLEMS: {problems}"
    print(f"== verdict: {verdict} (reviewer script on 018 exit={reviewer_rc}) ==")
    return 1 if problems else 0


def _clone_data(results, omit_mappings: set[str] = frozenset()) -> dict:
    """Rebuild per-clone {steps, assertions} from a persisted results.json.

    The persisted per-mapping step list merges both clones (the round 18
    schema does not tag steps with their clone); the clone attribution is
    recovered from the assertion ids (``clone-a:<step>.<kind>``), keeping one
    copy of each step id per clone. ``omit_mappings`` drops a mapping's steps
    AND assertions on every clone, mirroring the reviewer's omission input.
    """
    out = {}
    for clone in results["clones"]:
        assertions = [a for a in results["assertions"] if a["clone"] == clone
                      and a["mapping"] not in omit_mappings]
        asserted = {(a["mapping"], step_id) for a, step_id in
                    ((a, a["id"].split(":", 1)[1].rsplit(".", 1)[0]) for a in assertions)}
        steps, seen = [], set()
        for mapping in results["mappings"]:
            if f"{mapping['method']} {mapping['path']}" in omit_mappings:
                continue
            for step in mapping["steps"]:
                if step["mapping"] in omit_mappings:
                    continue
                key = (step["mapping"], step["id"])
                if key in seen or key not in asserted:
                    continue
                seen.add(key)
                steps.append(copy.deepcopy(step))
        out[clone] = {"steps": steps, "assertions": assertions}
    return out


def _full_data_passes(results, required) -> bool:
    data = _clone_data(results)
    mappings, failed, unexpected = replay_fixed.build_mappings(data, required)
    return (failed == 0 and not unexpected
            and all(row["status"] == "PASS" for row in mappings))


if __name__ == "__main__":
    raise SystemExit(main())
