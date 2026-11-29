"""Round 20: required identity observations and the a38 diagnostic.

Round 20 port of the round 19 reviewer's ``check-auth.py`` (kept under
``iterations/019/evidence/review/``), placed so ``parents[1] /
"java-baseline"`` resolves to the round 20 driver. Run from the repository
root (the full entry-point run starts real services and needs the
mutual-exclusion lock):

  flock -w 3600 /tmp/pir20-services.lock runtime/python/.venv/bin/python -B \
    pir/2026-11-24-001-java-to-python/iterations/020/evidence/checks/check-auth.py

Part 1 (unit level, no cluster): with ``_probe_login`` patched so the three
required token-identity observations can never be constructed (clone-a's
logins always differ; clone-b pinned to clone-a's recorded first value),
the probe still only RECORDS the facts (assertion failures stay 0) — and
the round 20 required-identity gate names every missing observation with
its clone and attempt count.

Part 2: the a38 diagnostic. The normal sample has expect == actual and
passes; each of the reviewer's three single-error inputs
(role="other", email="other@example.invalid", iat/exp shifted 200s) shows
expect != actual and names the mismatching key.

Part 3 (full run through the REAL entry point): redirect() into a private
temp directory, patch ``_probe_login``/``_wait_second_boundary`` with the
same never-matching probe, and run ``main()`` against a real cluster.
Expected: exit 1, the failure reasons list all three missing observations
(clone + fact + attempts), the success pointer is NOT written and the
reference file is byte-identical, cleanup confirmed. Exits non-zero when
any expectation deviates.
"""
from itertools import count
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "java-baseline"))
import run_java_baseline as r  # noqa: E402

failures = []


def check(label, condition, detail=""):
    print(f"  [{'OK ' if condition else 'BAD'}] {label}" + (f" -- {detail}" if detail else ""))
    if not condition:
        failures.append(label)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def make_never_matching_probe():
    """A _probe_login stand-in under which NONE of the three required facts
    can be observed: clone-a's logins always differ (so the same-value pair
    never appears within the retry bound), and clone-b is pinned to
    clone-a's recorded FIRST value of its last attempt - exactly the value
    the driver passes in as prior_first_value - so the cross-clone value
    never differs and two clone-b issuances never differ either."""
    state = {"returns": [], "counter": count()}

    def probe(ctx):
        if ctx.clone == "clone-a":
            value = f"synthetic-value-{next(state['counter'])}"
            state["returns"].append(value)
            return value
        return state["returns"][-2]  # == prior_first_value of this run

    return probe, state


# ---------------------------------------------------------------- part 1
print("== 1. probe records the unobservable facts (assertions stay green) ==")
probe, _state = make_never_matching_probe()
unit_missing = []
collected = {}
prior = None
for clone in r.CLONES:
    ctx = r.common.ScenarioContext(clone, 0, "", None, None, r.common.Redactor(),
                                   r.common.Normalizer(r.common.Redactor()),
                                   r.common.Asserter(clone), 0, {})
    with patch.object(r, "_probe_login", probe), \
            patch.object(r, "_wait_second_boundary"):
        identity, first, _ = r.run_token_identity_probe(ctx, prior)
    facts = {k: v["observed"] for k, v in identity["facts"].items()}
    print(clone, facts,
          {k: v["attempts"] for k, v in identity["facts"].items()},
          "failures", ctx.asserter.failed)
    check(f"{clone}: the probe records (does not judge) the unobservable facts",
          all(observed is False for observed in facts.values())
          and ctx.asserter.failed == 0, json.dumps(facts))
    collected[clone] = {"token_identity": {"facts": identity["facts"]}}
    prior = first

unit_missing = r.missing_identity_facts(collected)
check("the required-identity gate names every missing observation",
      len(unit_missing) == 3
      and any("clone-a" in p and "same_value_pair_within_clone" in p for p in unit_missing)
      and any("clone-b" in p and "cross_clone_value_differs" in p for p in unit_missing)
      and any("clone-b" in p and "different_values_within_clone" in p for p in unit_missing),
      " | ".join(unit_missing))

# ---------------------------------------------------------------- part 2
print("== 2. a38 diagnostics: normal equals; single errors name the key ==")
subject = "fixture-subject"
now = 1000
claims = dict(sub=subject, email=r.scenario_auth.EMAIL_A, role="USER",
              iat=now, exp=now + 900, ver=2)
for label, overrides, expected_key in [
        ("normal", {}, None),
        ("role", {"role": "other"}, "role_is"),
        ("email", {"email": "other@example.invalid"}, "email_is"),
        ("time", {"iat": now - 200, "exp": now + 700}, "iat_within_clock_tolerance")]:
    expected, actual, passed = r.scenario_auth.a38_check(
        {"alg": "HS256"}, claims | overrides, subject, now)
    diff_keys = r.scenario_auth.a38_diff_keys(expected, actual)
    print(label, "expected equals actual", expected == actual, "verdict", passed,
          "diff keys", diff_keys)
    if label == "normal":
        check("a38 normal: expect == actual and verdict passes",
              expected == actual and passed is True)
    else:
        check(f"a38 {label}: expect != actual and the key is named",
              expected != actual and passed is False and expected_key in diff_keys,
              f"diff={diff_keys}")

# ---------------------------------------------------------------- part 3
print("== 3. full run through the real entry: all three facts missing ==")
probe_full, _state_full = make_never_matching_probe()
base = Path(__file__).resolve().parents[1] / "java-baseline"
os.environ.pop("PIR19_SECRETS_DUMP", None)
with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    runs = work / "runs"
    latest, ref = work / "latest.json", work / "reference.json"
    latest.write_bytes((base / latest.name).read_bytes())
    ref.write_bytes((base / ref.name).read_bytes())
    old_latest, old_ref = sha(latest), sha(ref)
    r.redirect(runs_dir=runs, latest_json=latest, reference_json=ref)
    with patch.object(r, "_probe_login", probe_full), \
            patch.object(r, "_wait_second_boundary"):
        sys.argv = [str(base / "run_java_baseline.py"), "--label", "check-auth-full"]
        code = r.main()
    [run_dir] = runs.glob("run-*")
    data = json.loads((run_dir / "results.json").read_bytes())
    reasons = data["failure_reasons"]
    print(f"exit={code}")
    for reason in reasons:
        print("FAIL reason:", reason[:220])
    check("the run exits 1", code == 1, str(code))
    check("the reasons list all three missing observations",
          sum(1 for p in reasons if "required identity observation missing" in p) == 3,
          f"{sum(1 for p in reasons if 'required identity observation missing' in p)}")
    check("each reason names its clone and fact",
          any("clone-a" in p and "same_value_pair_within_clone" in p for p in reasons)
          and any("clone-b" in p and "cross_clone_value_differs" in p for p in reasons)
          and any("clone-b" in p and "different_values_within_clone" in p
                  for p in reasons))
    check("the exhausted-retry bound is reported (attempts=40)",
          any("(attempts=40)" in p for p in reasons))
    check("the success pointer was NOT written",
          not (work / "latest.json").exists() or sha(work / "latest.json") == old_latest)
    check("the reference file is byte-identical",
          sha(ref) == old_ref, f"{old_ref} vs {sha(ref)}")
    cleanup = data["cleanup"]
    check("cleanup confirmed",
          cleanup.get("diagnostic") is None and not cleanup.get("listening_ports")
          and not cleanup.get("java_processes_left")
          and not cleanup.get("leaked_workdirs"))
    identity = data["identity_gate"]
    check("results.json records the identity gate with the three missing facts",
          len(identity.get("missing", [])) == 3
          and identity.get("required", {}).get("clone-a") == ["same_value_pair_within_clone"])

print()
if failures:
    print(f"CHECK-AUTH PROBLEMS: {failures}")
    sys.exit(1)
print("CHECK-AUTH: ALL EXPECTED BEHAVIORS CONFIRMED")
sys.exit(0)
