"""Regression tests for the round 20 java-baseline pure functions.

Covers the round 20 review fixes (no cluster, no HTTP): the per-interface
array ORDER CONTRACTS (crypto checkpoints = request order; legacy Binance
Futures GET = Map.copyOf, legal permutations accepted, duplicates/missing/
extra/value changes rejected), the REQUIRED token-identity facts gate, the
complete a38 diagnostics (header/claims/lifetime/sub/email/role/issuing
clock), the final-notification judgment over the COMPLETE real LISTEN
result, the new fault kinds, and the raw-order sensitivity of the reference
comparison. ``finalize_listener`` is exercised against a fake LISTEN thread.

The evidence modules are loaded by path, following the project convention
(see ``test_pir19_java_baseline_functions.py``). Because that round 19 file
may import same-named evidence modules from the FROZEN round 19 directory
(depending on collection order), this loader rebinds the plain module names
to the round 20 files before loading dependents. The round 19 public surface
is backward compatible, so the round 19 assertions stay valid against the
round 20 modules either way.
"""

from __future__ import annotations

import importlib
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

BASELINE = (Path(__file__).resolve().parents[3]
            / "pir/2026-11-24-001-java-to-python/iterations/020/evidence/java-baseline")

LOADED: dict[str, object] = {}
_LOAD_ORDER = ("baseline_common", "scenario_auth", "scenario_ingest",
               "run_java_baseline")


def _load(name: str):
    if name in LOADED:
        return LOADED[name]
    if str(BASELINE) in sys.path:
        sys.path.remove(str(BASELINE))
    sys.path.insert(0, str(BASELINE))
    existing = sys.modules.get(name)
    if (existing is not None and getattr(existing, "__file__", None)
            and not Path(existing.__file__).resolve().is_relative_to(BASELINE)):
        # Same-named module from ANOTHER evidence directory (frozen round 19):
        # rebind to this round's delivery so the tests below are deterministic.
        del sys.modules[name]
    module = importlib.import_module(name)
    LOADED[name] = module
    return module


def _load_all() -> dict[str, object]:
    for name in _LOAD_ORDER:
        _load(name)
    return LOADED


@pytest.fixture(scope="module")
def common():
    return _load("baseline_common")


@pytest.fixture(scope="module")
def auth():
    return _load_all()["scenario_auth"]


@pytest.fixture(scope="module")
def ingest():
    return _load_all()["scenario_ingest"]


@pytest.fixture(scope="module")
def replay():
    return _load_all()["run_java_baseline"]


# --------------------------------------------------------------- R2-a: order
CRYPTO_CP = "POST /internal/v1/marketdata/crypto/checkpoints"
CRYPTO_CD = "POST /internal/v1/marketdata/crypto/candles"
BF_CP = "GET /internal/v1/marketdata/binance-futures/checkpoints"


def _step(mapping, items, sid="m09", extra_body=None):
    body = {"count": len(items), "duplicate_symbols": [], "items": items}
    if extra_body:
        body.update(extra_body)
    return {"id": sid, "mapping": mapping, "request": {}, "sql": {},
            "notifications_delta": 0,
            "response": {"status": 200, "contentType": "application/json",
                         "body": body}}


def _crypto_items():
    return [
        {"symbol": "BTCUSDT", "instrumentId": "BINANCE:SPOT:BTCUSDT", "interval": "5m",
         "latestOpenTime": "<open:main>", "missingBarsIn72h": 863, "lagSeconds": 12},
        {"symbol": "ETHUSDT", "instrumentId": "BINANCE:SPOT:ETHUSDT", "interval": "5m",
         "latestOpenTime": None, "missingBarsIn72h": 864, "lagSeconds": -1},
    ]


def _bf_items():
    return [
        {"symbol": "BTCUSDT", "instrumentId": "BINANCE:SWAP:BTC-USDT",
         "interval": "5m", "latestOpenTime": None},
        {"symbol": "ETHUSDT", "instrumentId": "BINANCE:SWAP:ETH-USDT",
         "interval": "5m", "latestOpenTime": None},
    ]


def test_order_contracts_are_declared(ingest):
    assert ingest.order_contract(CRYPTO_CP) == ingest.ORDER_CONTRACT_REQUEST
    assert ingest.order_contract(CRYPTO_CD) == ingest.ORDER_CONTRACT_REQUEST
    assert ingest.order_contract(BF_CP) == ingest.ORDER_CONTRACT_NONE
    assert ingest.order_contract(
        "POST /internal/v1/marketdata/binance-futures/candles") == ingest.ORDER_CONTRACT_NONE
    # the two follow-the-input steps are declared
    steps = ingest.REQUIRED_STEPS[CRYPTO_CP]
    assert "m33" in steps and "m34" in steps


def test_crypto_checkpoint_reversed_order_is_a_difference(replay):
    base = _step(CRYPTO_CP, _crypto_items())
    swapped = _step(CRYPTO_CP, list(reversed(_crypto_items())))
    assert not replay.steps_differ(base, base)
    assert replay.steps_differ(base, swapped)
    # raw order survives comparable_step (not sorted away)
    kept = replay.comparable_step(base)["response"]["body"]["items"]
    assert [item["symbol"] for item in kept] == ["BTCUSDT", "ETHUSDT"]


def test_crypto_candles_embedded_checkpoints_follow_request_order(replay):
    embedded = [
        {"symbol": "BTCUSDT", "latestOpenTime": "<open:main>",
         "missingBarsIn72h": 863, "lagSeconds": 12},
        {"symbol": "ETHUSDT", "latestOpenTime": None,
         "missingBarsIn72h": 864, "lagSeconds": -1},
    ]
    base = _step(CRYPTO_CD, [], sid="m02",
                 extra_body={"received": 1, "changed": 1, "unchanged": 0,
                             "checkpoints": embedded})
    swapped = _step(CRYPTO_CD, [], sid="m02",
                    extra_body={"received": 1, "changed": 1, "unchanged": 0,
                                "checkpoints": list(reversed(embedded))})
    assert not replay.steps_differ(base, base)
    assert replay.steps_differ(base, swapped)  # request-order array, not sorted away


def test_legacy_get_legal_permutation_is_not_a_difference(replay):
    base = _step(BF_CP, _bf_items(), sid="m10")
    permuted = _step(BF_CP, list(reversed(_bf_items())), sid="m10")
    assert not replay.steps_differ(base, permuted)


@pytest.mark.parametrize("items_factory", [
    lambda: _bf_items()[:1],                                             # missing
    lambda: _bf_items() + [dict(_bf_items()[-1])],                       # duplicated
    lambda: _bf_items() + [{"symbol": "SOLUSDT", "instrumentId": "X",
                            "interval": "5m", "latestOpenTime": None}],  # extra
    lambda: [dict(_bf_items()[0], latestOpenTime="2030-01-01T00:00:00Z"),
             _bf_items()[1]],                                            # value change
], ids=["missing", "duplicated", "extra", "value-change"])
def test_legacy_get_illegal_variants_are_differences(replay, items_factory):
    base = _step(BF_CP, _bf_items(), sid="m10")
    assert replay.steps_differ(base, _step(BF_CP, items_factory(), sid="m10"))


def test_request_order_assert_helpers(ingest):
    items = ingest._empty_state_items_in_order(ingest.REVERSED_SYMBOLS)
    assert (ingest._request_order_checkpoint_assert(
        items, ingest.REVERSED_SYMBOLS, ingest.CHECKPOINT_EMPTY_VALUES,
        ingest.CHECKPOINT_EMPTY_FIELDS) is True)
    assert (ingest._request_order_checkpoint_assert(
        list(reversed(items)), ingest.REVERSED_SYMBOLS,
        ingest.CHECKPOINT_EMPTY_VALUES, ingest.CHECKPOINT_EMPTY_FIELDS) is False)
    wrong_values = [dict(items[0], missingBarsIn72h=999), items[1]]
    assert (ingest._request_order_checkpoint_assert(
        wrong_values, ingest.REVERSED_SYMBOLS, ingest.CHECKPOINT_EMPTY_VALUES,
        ingest.CHECKPOINT_EMPTY_FIELDS) is False)


def test_reference_compare_raw_order_sensitivity(replay):
    entry_a = {"clone": "clone-a", "kind": "step",
               "step": replay.comparable_step(_step(CRYPTO_CP, _crypto_items()))}
    reference = {"steps": [entry_a]}
    same = [{"clone": "clone-a", "kind": "step",
             "step": replay.comparable_step(_step(CRYPTO_CP, _crypto_items()))}]
    swapped = [{"clone": "clone-a", "kind": "step",
                "step": replay.comparable_step(
                    _step(CRYPTO_CP, list(reversed(_crypto_items()))))}]
    matches, diffs = replay.compare_with_reference(same, reference)
    assert matches and diffs == []
    matches, diffs = replay.compare_with_reference(swapped, reference)
    assert not matches
    assert any("m09 on clone-a differs vs reference" in diff for diff in diffs)


# ------------------------------------------------------------ R2-b: identity
def _good_identity_data():
    return {
        "clone-a": {"token_identity": {"facts": {
            "same_value_pair_within_clone": {"observed": True, "attempts": 1}}}},
        "clone-b": {"token_identity": {"facts": {
            "cross_clone_value_differs": {"observed": True, "attempts": 0},
            "different_values_within_clone": {"observed": True, "attempts": 1}}}},
    }


@pytest.mark.parametrize("clone,fact", [
    ("clone-a", "same_value_pair_within_clone"),
    ("clone-b", "cross_clone_value_differs"),
    ("clone-b", "different_values_within_clone"),
])
def test_identity_gate_missing_fact_names_clone_and_fact(replay, clone, fact):
    data = _good_identity_data()
    del data[clone]["token_identity"]["facts"][fact]
    problems = replay.missing_identity_facts(data)
    assert len(problems) == 1
    assert clone in problems[0] and fact in problems[0]
    assert "required identity observation missing" in problems[0]


def test_identity_gate_unobserved_with_attempts(replay):
    data = _good_identity_data()
    data["clone-a"]["token_identity"]["facts"]["same_value_pair_within_clone"] = {
        "observed": False, "attempts": 40}
    problems = replay.missing_identity_facts(data)
    assert problems == ["clone-a: required identity observation missing: "
                        "same_value_pair_within_clone (attempts=40)"]


def test_identity_gate_passes_when_all_observed(replay):
    assert replay.missing_identity_facts(_good_identity_data()) == []


def test_drop_identity_fact_fault_triggers_the_gate(replay):
    data = _good_identity_data()
    description, effective = replay.apply_fault(
        data, "drop-identity-fact", "same_value_pair_within_clone", "clone-a")
    assert effective and "clone-a" in description
    problems = replay.missing_identity_facts(data)
    assert problems == ["clone-a: required identity observation missing: "
                        "same_value_pair_within_clone (attempts=40)"]


# ---------------------------------------------------------------- R2-c: a38
GOOD_CLAIMS = None  # filled against auth.EMAIL_A in the test (needs fixture)


def test_a38_normal_expect_equals_actual_and_passes(auth):
    claims = {"sub": "uuid", "email": auth.EMAIL_A, "role": "USER", "ver": 2,
              "iat": 1000, "exp": 1900}
    expect, actual, passed = auth.a38_check({"alg": "HS256"}, claims, "uuid", 1050)
    assert passed is True
    assert expect == actual
    assert auth.a38_diff_keys(expect, actual) == []
    # every verdict condition appears in BOTH dicts
    for key in ("header", "claims_keys", "lifetime_seconds",
                "iat_within_clock_tolerance", "sub_is", "email_is", "role_is", "ver"):
        assert key in expect and key in actual


@pytest.mark.parametrize("overrides,expected_key", [
    ({"role": "other"}, "role_is"),
    ({"email": "other@example.invalid"}, "email_is"),
    ({"iat": 800, "exp": 1700}, "iat_within_clock_tolerance"),  # shifted 200s, lifetime kept
])
def test_a38_single_error_inputs_identify_the_key(auth, overrides, expected_key):
    claims = {"sub": "uuid", "email": auth.EMAIL_A, "role": "USER", "ver": 2,
              "iat": 1000, "exp": 1900}
    expect, actual, passed = auth.a38_check(
        {"alg": "HS256"}, dict(claims, **overrides), "uuid", 1000)
    assert passed is False
    assert expect != actual
    assert expected_key in auth.a38_diff_keys(expect, actual)
    # the diagnostic names the exact wrong value, not just a boolean
    assert actual[expected_key] != expect[expected_key]


# ----------------------------------------------------------------- R3: final
def _expected(replay):
    return replay.expected_final_notifications()


def test_final_notifications_normal_two_events_pass(replay):
    expected = _expected(replay)
    recorded = [dict(event) for event in expected]
    assert replay.final_notification_problems("clone-a", recorded, 2, expected) == []
    assert replay.final_notification_problems("clone-b", recorded, 2, expected) == []


def test_final_notifications_missing_event_is_locatable(replay):
    expected = _expected(replay)
    recorded = [dict(expected[0])]
    problems = replay.final_notification_problems("clone-a", recorded, 2, expected)
    assert any("expected 2 final notifications, recorded 1" in p for p in problems)
    assert any("BINANCE:SWAP:BTC-USDT" in p for p in problems)  # missing event named
    assert any("notifications_delta sum (2) != final event count (1)" in p
               for p in problems)


def test_final_notifications_extra_event_is_locatable(replay):
    expected = _expected(replay)
    extra = {"instrumentId": "BINANCE:SPOT:SOLUSDT", "interval": "5m",
             "openTime": "<open:main>"}
    recorded = [dict(event) for event in expected] + [dict(extra)]
    problems = replay.final_notification_problems("clone-b", recorded, 2, expected)
    assert any("expected 2 final notifications, recorded 3" in p for p in problems)
    assert any("BINANCE:SPOT:SOLUSDT" in p for p in problems)


def test_final_notifications_same_count_changed_payload_is_locatable(replay):
    expected = _expected(replay)
    recorded = [dict(expected[0], interval="1m"), dict(expected[1])]
    problems = replay.final_notification_problems("clone-a", recorded, 2, expected)
    assert any("#1 payload differs" in p and "1m" in p and "5m" in p for p in problems)
    assert not any("notifications_delta" in p for p in problems)  # deltas still add up


def test_final_notifications_listener_error_fails(replay):
    expected = _expected(replay)
    problems = replay.final_notification_problems(
        "clone-a", ["LISTENER_ERROR connection lost"], 1, expected)
    assert any("LISTENER_ERROR" in p for p in problems)


def test_notification_faults_are_detected_by_the_fault_blind_judgment(replay):
    expected = _expected(replay)
    dropped = [dict(event) for event in expected]
    description, effective = replay.apply_fault(
        {"clone-a": {"final_notifications": dropped}}, "drop-notification", "clone-a",
        "clone-a")
    assert effective
    problems = replay.final_notification_problems("clone-a", dropped, 2, expected)
    assert problems  # missing event + delta mismatch

    added = [dict(event) for event in expected]
    replay.apply_fault({"clone-a": {"final_notifications": added}},
                       "add-notification", "clone-a", "clone-a")
    problems = replay.final_notification_problems("clone-a", added, 2, expected)
    assert any("recorded 3" in p for p in problems)

    mutated = [dict(event) for event in expected]
    replay.apply_fault({"clone-a": {"final_notifications": mutated}},
                       "mutate-notification-payload", "clone-a", "clone-a")
    assert len(mutated) == 2
    problems = replay.final_notification_problems("clone-a", mutated, 2, expected)
    assert any("#1 payload differs" in p for p in problems)


def test_new_fault_specs_parse(replay):
    assert replay.parse_fault("drop-notification=clone-a") == (
        "drop-notification", "clone-a", "clone-a")
    assert replay.parse_fault("add-notification=both") == (
        "add-notification", "both", "both")
    assert replay.parse_fault("mutate-notification-payload=clone-b") == (
        "mutate-notification-payload", "clone-b", "clone-b")
    assert replay.parse_fault("drop-identity-fact=clone-b:cross_clone_value_differs") == (
        "drop-identity-fact", "cross_clone_value_differs", "clone-b")
    for bad in ("drop-notification=clone-c", "drop-identity-fact=clone-a:nope",
                "drop-identity-fact=clone-a", "mutate-notification=clone-a",
                "drop-notification=clone-a@clone-b"):
        with pytest.raises(ValueError):
            replay.parse_fault(bad)


class _FakeListener:
    """Minimal LISTEN-thread stand-in: appends payloads from a worker thread
    and implements the real stop_listener() contract (join; raise when the
    thread survives)."""

    def __init__(self, schedule, hang_on_stop=False):
        self.payloads = []
        self.stop = threading.Event()
        self.stopped = False
        self._schedule = schedule
        self._hang_on_stop = hang_on_stop
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        for delay, payload in self._schedule:
            if self.stop.wait(delay):
                return
            self.payloads.append(payload)

    def start(self):
        self._thread.start()

    def stop_listener(self):
        if self._hang_on_stop:
            # same contract as the real Listener: the thread survived the
            # stop timeout -> raise instead of declaring success
            raise RuntimeError("listener thread did not exit within the 5s stop timeout")
        self.stop.set()
        self._thread.join(timeout=5)
        if self._thread.is_alive():
            raise RuntimeError("listener thread did not exit")
        self.stopped = True


def test_finalize_listener_returns_the_complete_result(common):
    listener = _FakeListener([
        (0.05, '{"instrumentId": "A"}'),
        (0.30, '{"instrumentId": "B"}'),
    ])
    listener.start()
    result = common.finalize_listener(listener, quiet_seconds=0.4, max_wait=5.0)
    assert result == ['{"instrumentId": "A"}', '{"instrumentId": "B"}']
    assert listener.stopped is True


def test_finalize_listener_caps_at_max_wait(common):
    listener = _FakeListener([(0.2, "p1"), (0.2, "p2"), (0.2, "p3"),
                              (0.2, "p4"), (0.2, "p5"), (0.2, "p6")])
    listener.start()
    started = time.monotonic()
    result = common.finalize_listener(listener, quiet_seconds=0.5, max_wait=1.0)
    elapsed = time.monotonic() - started
    assert elapsed < 2.5  # capped, not quiet-driven
    assert len(result) >= 1
    listener.stop_listener()  # the payload thread exits via the stop event
    assert listener.stopped is True


def test_finalize_listener_propagates_stop_failures(common):
    listener = _FakeListener([], hang_on_stop=True)
    listener.start()
    with pytest.raises(RuntimeError):
        common.finalize_listener(listener, quiet_seconds=0.1, max_wait=0.4)
    listener.stop.set()
    listener._thread.join(timeout=5)


def test_normalize_final_payload_only_normalizes_json(common):
    class _Norm:
        def normalize(self, obj):
            return {key: "<norm>" for key in obj}

    normalizer = _Norm()
    assert common.finalize_listener is not None
    from run_java_baseline import normalize_final_payload
    assert normalize_final_payload('{"openTime": "x"}', normalizer) == {"openTime": "<norm>"}
    assert normalize_final_payload("LISTENER_ERROR boom", normalizer) == "LISTENER_ERROR boom"
    assert normalize_final_payload("{not json", normalizer) == "{not json"


def test_reference_entries_include_final_notifications(replay):
    data = {
        "clone-a": {"steps": [_step(CRYPTO_CP, _crypto_items())],
                    "final_notifications": _expected(replay)},
        "clone-b": {"steps": [_step(CRYPTO_CP, _crypto_items())],
                    "final_notifications": _expected(replay)},
    }
    entries = replay.reference_entries(data)
    kinds = [(entry["clone"], entry.get("kind")) for entry in entries]
    assert kinds == [
        ("clone-a", "step"), ("clone-a", "final-notifications"),
        ("clone-b", "step"), ("clone-b", "final-notifications")]
    assert entries[1]["payloads"] == _expected(replay)
    matches, diffs = replay.compare_with_reference(entries, {"steps": entries})
    assert matches and diffs == []


def test_declared_required_steps_include_new_order_steps(replay):
    required = replay.declared_required_steps()
    assert "m33" in required[CRYPTO_CP]
    assert "m34" in required[CRYPTO_CP]


def test_results_declare_java_backends(replay):
    """Round 20 results.json contract: the top-level `backends` key resolves
    the backend kind per clone (the index must not need a "defaults to
    java" fallback)."""
    assert replay.backends_declaration() == {
        "clone-a": {"kind": "java"},
        "clone-b": {"kind": "java"},
    }


def test_redirect_is_the_only_output_entry(common, replay, tmp_path):
    runs = tmp_path / "runs"
    previous = replay.redirect(runs_dir=runs, latest_json=tmp_path / "latest.json",
                               reference_json=tmp_path / "reference.json")
    assert common.RUNS == runs
    replay.redirect(runs_dir=previous["runs_dir"], latest_json=previous["latest_json"],
                    reference_json=previous["reference_json"])
    assert common.RUNS == previous["runs_dir"]
    assert not hasattr(replay, "RUNS")
