"""Regression tests for the round 19 java-baseline pure functions.

Covers the fixes for review findings F2-a/F2-b/F2-c/F3 on the level where they
live (no cluster, no HTTP): the raw-array normalization with entry counts and
duplicate detection, the per-(clone, step) token identity store with full
historical redaction coverage, the a38 expectation/actual/verdict helper, the
data-derived mapping coverage gate, the fault application, and the reference
comparison. The evidence modules are loaded by path with importlib, following
the project convention (see ``test_pir11_suite_cleanup.py``).
"""

from __future__ import annotations

import copy
import importlib
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

BASELINE = (Path(__file__).resolve().parents[3]
            / "pir/2026-11-24-001-java-to-python/iterations/019/evidence/java-baseline")

LOADED: dict[str, object] = {}


def _load(name: str):
    """Import an evidence module by putting its directory on sys.path.

    The modules import each other and define dataclasses, so the plain import
    machinery (one shared module instance, correct __module__ resolution) is
    used instead of a detached spec_from_file_location load; the path-based
    intent of the round 11 pattern is kept by resolving the directory from
    this file's location.
    """
    if name not in LOADED:
        if str(BASELINE) not in sys.path:
            sys.path.insert(0, str(BASELINE))
        LOADED[name] = importlib.import_module(name)
    return LOADED[name]


@pytest.fixture(scope="module")
def common():
    return _load("baseline_common")


@pytest.fixture(scope="module")
def auth():
    return _load("scenario_auth")


@pytest.fixture(scope="module")
def replay():
    return _load("run_java_baseline")


@pytest.fixture(scope="module")
def ingest():
    return _load("scenario_ingest")


def _bf_items():
    return [
        {"symbol": "BTCUSDT", "instrumentId": "BINANCE:SWAP:BTC-USDT",
         "interval": "5m", "latestOpenTime": None},
        {"symbol": "ETHUSDT", "instrumentId": "BINANCE:SWAP:ETH-USDT",
         "interval": "5m", "latestOpenTime": None},
    ]


def _view(ingest, items):
    ctx = SimpleNamespace(normalizer=_load("baseline_common").Normalizer(
        _load("baseline_common").Redactor()))
    return ingest._bf_view(ctx, SimpleNamespace(json=lambda: {"items": items}), None)


def _step(items):
    return {"id": "m10", "mapping": "GET /internal/v1/marketdata/binance-futures/checkpoints",
            "request": {}, "sql": {}, "notifications_delta": 0,
            "response": {"status": 200, "contentType": "application/json",
                         "body": {"count": len(items), "duplicate_symbols": [],
                                  "items": items}},
            "notes": {"raw_symbol_order": [i["symbol"] for i in items]}}


# ---------------------------------------------------------------- F2-b
def test_redactor_keeps_every_issued_value(common):
    redactor = common.Redactor()
    for name, value in [("a04", "sample-A"), ("a10", "sample-A"),
                        ("a04", "sample-B-1"), ("a10", "sample-B-2")]:
        redactor.register(f"<access:{name}>", value)
    covered = [value for value, _ in redactor.pairs + redactor.historical]
    assert all(redactor.covers(v) for v in ("sample-A", "sample-B-1", "sample-B-2"))
    assert sorted(covered) == ["sample-A", "sample-A", "sample-B-1", "sample-B-2"]
    assert redactor.active_value("<access:a10>") == "sample-B-2"
    redacted = redactor.redact({"log": "sample-A sample-B-2 sample-B-1"})
    assert not any(v in redacted["log"] for v in ("sample-A", "sample-B-1", "sample-B-2"))


def test_issued_store_is_per_clone(common):
    ctx_a = common.ScenarioContext(
        clone="clone-a", port=0, dsn="", listener=None, suite=None,
        redactor=common.Redactor(), normalizer=common.Normalizer(common.Redactor()),
        asserter=common.Asserter("clone-a"), aligned=0, passwords={},
        issued={"<access:a04>": "sample-A"})
    ctx_b = common.ScenarioContext(
        clone="clone-b", port=0, dsn="", listener=None, suite=None,
        redactor=common.Redactor(), normalizer=common.Normalizer(common.Redactor()),
        asserter=common.Asserter("clone-b"), aligned=0, passwords={},
        issued={"<access:a04>": "sample-B-1"})
    assert ctx_a.issued_value("<access:a04>") == "sample-A"
    assert ctx_b.issued_value("<access:a04>") == "sample-B-1"
    with pytest.raises(KeyError):
        ctx_b.issued_value("<access:a10>")


# ---------------------------------------------------------------- F2-a
def test_view_preserves_raw_entry_count(ingest):
    duplicated = _bf_items() + [dict(_bf_items()[-1])]
    view = _view(ingest, duplicated)
    assert view["count"] == 3
    assert view["duplicate_symbols"] == ["ETHUSDT"]
    assert view["items_by_symbol"] is None
    assert ingest._bf_empty_assert(view) is False
    clean = _view(ingest, _bf_items())
    assert clean["count"] == 2
    assert ingest._bf_empty_assert(clean) is True


_INPUT_VARIANTS = {
    "missing-entry": lambda: _bf_items()[:1],
    "extra-symbol": lambda: _bf_items() + [
        {"symbol": "SOLUSDT", "instrumentId": "X", "interval": "5m", "latestOpenTime": None}],
    "changed-instrument-id": lambda: [
        dict(_bf_items()[0], instrumentId="CHANGED"), _bf_items()[1]],
    "changed-latest-open-time": lambda: [
        _bf_items()[0], dict(_bf_items()[1], latestOpenTime="2030-01-01T00:00:00Z")],
    "duplicated-entry": lambda: _bf_items() + [dict(_bf_items()[-1])],
}


@pytest.mark.parametrize("items_factory", list(_INPUT_VARIANTS.values()),
                         ids=list(_INPUT_VARIANTS))
def test_every_input_variant_is_rejected(ingest, replay, items_factory):
    view = _view(ingest, items_factory())
    assert ingest._bf_empty_assert(view) is False
    assert replay.steps_differ(_step(_bf_items()), _step(view["items"]))


def test_comparable_step_is_stable_and_order_free(replay):
    a = _step(_bf_items())
    reordered = _step(list(reversed(_bf_items())))
    assert not replay.steps_differ(a, copy.deepcopy(a))
    assert not replay.steps_differ(a, reordered)  # raw order is not a contract
    raw_order_a = a["notes"]["raw_symbol_order"]
    assert replay.comparable_step(a).get("notes", {}).get("raw_symbol_order") is None \
        or "raw_symbol_order" not in replay.comparable_step(a)["notes"]
    assert raw_order_a == ["BTCUSDT", "ETHUSDT"]  # still recorded in the step itself


# ---------------------------------------------------------------- F2-c
def test_a38_expectation_actual_verdict_consistent(auth):
    claims = {"sub": "uuid", "email": auth.EMAIL_A, "role": "USER", "ver": 2,
              "iat": 1000, "exp": 1900}
    expect, actual, passed = auth.a38_check({"alg": "HS256"}, claims, "uuid", 1050)
    assert passed is True
    assert expect["header"] == actual["header"] == {"alg": "HS256"}
    assert sorted(expect["claims_keys"]) == sorted(actual["claims_keys"])
    assert actual["lifetime_seconds"] == 900 and expect["lifetime_seconds"] == 900
    _, _, passed_typ = auth.a38_check({"alg": "HS256", "typ": "JWT"}, claims, "uuid", 1050)
    assert passed_typ is False
    _, _, passed_ver = auth.a38_check({"alg": "HS256"}, dict(claims, ver=1), "uuid", 1050)
    assert passed_ver is False
    _, _, passed_ttl = auth.a38_check({"alg": "HS256"}, dict(claims, exp=1001), "uuid", 1050)
    assert passed_ttl is False


# ---------------------------------------------------------------- F3
def _minimal_results(steps_by_clone):
    out = {}
    for clone, step_ids in steps_by_clone.items():
        out[clone] = {
            "steps": [{"id": sid, "mapping": "M"} for sid in step_ids],
            "assertions": [
                {"id": f"{clone}:{sid}.http", "clone": clone, "mapping": "M",
                 "kind": "http", "expect": 1, "actual": 1, "result": "PASS"}
                for sid in step_ids],
        }
    return out


REQUIRED = {"M": ["s1", "s2"]}


def test_missing_steps_fail_coverage(replay):
    rows, failed, unexpected = replay.build_mappings(
        _minimal_results({"clone-a": ["s1", "s2"], "clone-b": ["s1"]}), REQUIRED)
    assert rows[0]["status"] == "FAIL"
    assert rows[0]["coverage"]["clone-b"]["missing_steps"] == ["s2"]
    assert any("clone-b missing steps" in reason for reason in rows[0]["reasons"])
    assert failed == 0
    rows, failed, unexpected = replay.build_mappings(
        _minimal_results({"clone-a": ["s1", "s2"], "clone-b": ["s1", "s2"]}), REQUIRED)
    assert rows[0]["status"] == "PASS" and failed == 0


def test_duplicated_and_unexpected_steps_fail(replay):
    data = _minimal_results({"clone-a": ["s1", "s2"], "clone-b": ["s1", "s2"]})
    data["clone-b"]["steps"].append(dict(data["clone-b"]["steps"][0]))
    rows, _, _ = replay.build_mappings(data, REQUIRED)
    assert rows[0]["coverage"]["clone-b"]["duplicated_steps"] == ["s1"]
    assert rows[0]["status"] == "FAIL"
    data = _minimal_results({"clone-a": ["s1", "s2"], "clone-b": ["s1", "s2"]})
    data["clone-a"]["steps"].append({"id": "extra", "mapping": "M"})
    rows, _, unexpected = replay.build_mappings(data, REQUIRED)
    assert rows[0]["coverage"]["clone-a"]["unexpected_steps"] == ["extra"]
    assert rows[0]["status"] == "FAIL"


def test_assertions_only_or_steps_only_fail(replay):
    data = _minimal_results({"clone-a": ["s1", "s2"], "clone-b": ["s1", "s2"]})
    replay.apply_fault(data, "drop-assertions", "M", "clone-b")
    rows, _, _ = replay.build_mappings(data, REQUIRED)
    assert rows[0]["coverage"]["clone-b"]["steps_without_assertions"] == ["s1", "s2"]
    assert rows[0]["status"] == "FAIL"
    data = _minimal_results({"clone-a": ["s1", "s2"], "clone-b": ["s1", "s2"]})
    replay.apply_fault(data, "drop-steps", "M", "clone-b")
    rows, _, _ = replay.build_mappings(data, REQUIRED)
    assert rows[0]["coverage"]["clone-b"]["missing_steps"] == ["s1", "s2"]
    assert rows[0]["status"] == "FAIL"


def test_notification_mutation_flips_verdict_and_clone_diff(replay):
    data = _minimal_results({"clone-a": ["s1", "s2"], "clone-b": ["s1", "s2"]})
    data["clone-a"]["assertions"].append(
        {"id": "clone-a:s1.notification", "clone": "clone-a", "mapping": "M",
         "kind": "notification", "expect": 1, "actual": 1, "result": "PASS"})
    data["clone-b"]["assertions"].append(
        {"id": "clone-b:s1.notification", "clone": "clone-b", "mapping": "M",
         "kind": "notification", "expect": 1, "actual": 1, "result": "PASS"})
    data["clone-a"]["steps"][0]["notifications_delta"] = 1
    data["clone-b"]["steps"][0]["notifications_delta"] = 1
    description, effective = replay.apply_fault(
        data, "mutate-notification", "s1", "clone-a")
    assert effective
    rows, failed, _ = replay.build_mappings(data, REQUIRED)
    assert rows[0]["status"] == "FAIL" and failed >= 1
    assert replay.compare_clones(data)


def test_reference_compare(replay):
    reference = {"steps": [{"clone": "clone-a",
                            "step": replay.comparable_step(_step(_bf_items()))}]}
    same = [{"clone": "clone-a", "step": replay.comparable_step(_step(_bf_items()))}]
    other = [{"clone": "clone-a", "step": replay.comparable_step(
        _step([dict(_bf_items()[0], latestOpenTime="2030-01-01T00:00:00Z"),
               _bf_items()[1]]))}]
    matches, diffs = replay.compare_with_reference(same, reference)
    assert matches and diffs == []
    matches, diffs = replay.compare_with_reference(other, reference)
    assert not matches and "m10 on clone-a differs vs reference" in diffs[0]


def test_fault_parsing(replay):
    assert replay.parse_fault("drop-steps=logout-all@clone-b") == (
        "drop-steps", "POST /api/v1/auth/logout-all", "clone-b")
    assert replay.parse_fault("mutate-notification=m02@both")[2] == "both"
    with pytest.raises(ValueError):
        replay.parse_fault("bogus=x@clone-a")
    with pytest.raises(ValueError):
        replay.parse_fault("drop-steps=nowhere@clone-a")
    with pytest.raises(ValueError):
        replay.resolve_mapping("candles")  # ambiguous suffix


def test_ensure_runtime_on_path(common):
    package_path = common.ensure_runtime_on_path()
    assert package_path.is_relative_to(common.ROOT)


def test_load_artifact_rejects_wrong_identity(replay, tmp_path):
    delivered = (BASELINE / "java-artifact.json")
    good = json.loads(delivered.read_text())
    for field in ("source_revision", "source_tree_digest", "classes_digest"):
        bad = dict(good)
        bad[field] = "0" * 64
        path = tmp_path / f"bad-{field}.json"
        path.write_text(json.dumps(bad))
        with pytest.raises(RuntimeError) as excinfo:
            replay.load_artifact(path)
        assert "identity" in str(excinfo.value)


def test_identity_check_reports_corrupt_jar_cleanly(common, tmp_path):
    """A byte-level self-consistent record pointing at a NON-jar file must
    produce a clean problem string (never a raised BadZipFile)."""
    import hashlib

    not_jar = tmp_path / "not-a-jar.bin"
    not_jar.write_bytes(b"this is not a zip file\n")
    good = json.loads((BASELINE / "java-artifact.json").read_text())
    bad = dict(good, jar_path=str(not_jar.resolve()),
               jar_sha256=hashlib.sha256(not_jar.read_bytes()).hexdigest())
    problems = common.verify_artifact_identity(bad, not_jar)
    assert problems and "jar unreadable as a baseline jar" in problems[0]
    assert "BadZipFile" in problems[0]


def test_load_artifact_rejects_corrupt_jar(replay, tmp_path):
    import hashlib

    good = json.loads((BASELINE / "java-artifact.json").read_text())
    not_jar = tmp_path / "not-a-jar.bin"
    not_jar.write_bytes(b"this is not a zip file\n")
    bad = dict(good, jar_path=str(not_jar.resolve()),
               jar_sha256=hashlib.sha256(not_jar.read_bytes()).hexdigest())
    path = tmp_path / "corrupt.json"
    path.write_text(json.dumps(bad))
    with pytest.raises(RuntimeError) as excinfo:
        replay.load_artifact(path)
    assert "jar unreadable" in str(excinfo.value)


def test_load_artifact_accepts_delivered_identity(replay):
    artifact = json.loads((BASELINE / "java-artifact.json").read_text())
    if not Path(artifact["jar_path"]).is_file():
        pytest.skip("cached baseline jar not present on this machine")
    replay.load_artifact(BASELINE / "java-artifact.json")  # must not raise


def test_java_process_check_ignores_non_java_mentions(common, tmp_path, replay):
    """The leftover check only counts comm==java processes whose command line
    references the jar; a shell decoy that merely mentions the path in its
    argv must never be counted (the old pgrep -f misfired exactly here)."""
    artifact = json.loads((BASELINE / "java-artifact.json").read_text())
    jar = Path(artifact["jar_path"])
    if not jar.is_file():
        pytest.skip("cached baseline jar not present on this machine")
    decoy = subprocess.Popen(["sh", "-c", "sleep 5", str(jar.resolve())])
    try:
        assert common.java_processes_running_with(jar) == []
    finally:
        decoy.kill()
        decoy.wait()


def test_redirect_sets_and_reports(common, replay, tmp_path):
    runs = tmp_path / "runs"
    latest = tmp_path / "latest.json"
    reference = tmp_path / "reference.json"
    previous = replay.redirect(runs_dir=runs, latest_json=latest, reference_json=reference)
    assert common.RUNS == runs
    assert common.LATEST_JSON == latest
    assert common.REFERENCE_JSON == reference
    # restore through the same entry
    replay.redirect(runs_dir=previous["runs_dir"], latest_json=previous["latest_json"],
                    reference_json=previous["reference_json"])
    assert common.RUNS == previous["runs_dir"]
    assert common.LATEST_JSON == previous["latest_json"]
    assert common.REFERENCE_JSON == previous["reference_json"]
    # the module itself exposes no redirectable aliases
    assert not hasattr(replay, "RUNS")
    assert not hasattr(replay, "LATEST_JSON")
    assert not hasattr(replay, "REFERENCE_JSON")
