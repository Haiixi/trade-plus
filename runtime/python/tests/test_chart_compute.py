"""Chart study host (chart_compute) unit tests: validation, sandbox, CLI, worker."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tradepulse_runtime.chart_compute import (
    ChartError,
    run_isolated,
    run_session,
    validate_source,
    worker_environment,
)
from tradepulse_runtime.chart_scripts import load_source

RUNTIME_DIR = Path(__file__).resolve().parents[1]
REFERENCE = load_source("supertrend_special_patterns")

MINIMAL = '''
META = {
    "schemaVersion": 2,
    "kind": "indicator",
    "name": "demo",
    "overlay": False,
    "warmup": 2,
    "params": [],
    "series": [{"id": "a", "kind": "line", "visible": True, "color": "#FF0000", "width": 1}],
    "fills": [],
    "events": [{"kind": "ping", "title": "ping", "marker": {"position": "aboveBar", "shape": "labelDown", "text": "P", "color": "#00FF00", "textColor": "#FFFFFF", "size": "small"}}],
    "capabilities": ["line", "marker"],
}


def init(params):
    return {"seen": 0}


def step(ctx, state):
    ops = [
        {"op": "point", "layer": "a", "value": float(ctx["bar"]["close"]), "segment": "s1"},
    ]
    if float(ctx["bar"]["close"]) > 101.0:
        ops.append({"op": "event", "kind": "ping"})
    return {"state": state, "ops": ops}
'''

LOOP_SOURCE = '''
META = {"schemaVersion": 2, "kind": "indicator", "name": "loop", "overlay": False,
        "warmup": 0, "params": [], "series": [], "fills": [], "events": [],
        "capabilities": []}


def init(params):
    return {}


def step(ctx, state):
    while True:
        pass
    return {"state": state, "ops": []}
'''

TWO_SERIES = MINIMAL.replace(
    '"series": [{"id": "a", "kind": "line", "visible": True, "color": "#FF0000", "width": 1}]',
    '"series": [{"id": "a", "kind": "line", "visible": True, "color": "#FF0000", "width": 1}, '
    '{"id": "b", "kind": "line", "visible": True, "color": "#00FF00", "width": 1}]',
).replace(
    '"capabilities": ["line", "marker"]', '"capabilities": ["line", "marker"]'
).replace(
    'ops = [',
    'ops = [{"op": "point", "layer": "b", "value": 1.0, "segment": None},',
)


def _bars(count: int, start: int = 0) -> list[dict[str, str]]:
    return [
        {
            "openTime": f"2026-01-01T{(start + i) // 60:02d}:{(start + i) % 60:02d}:00Z",
            "closeTime": f"2026-01-01T{(start + i + 1) // 60:02d}:{(start + i + 1) % 60:02d}:00Z",
            "open": "100",
            "high": "101",
            "low": "99",
            "close": str(100 + i),
            "volume": "10",
        }
        for i in range(count)
    ]


# ---------------------------------------------------------------------------
# validate_source


def test_validate_reference_ok_and_wire_meta() -> None:
    result = validate_source(REFERENCE)
    assert result["status"] == "OK", result
    assert result["error"] is None
    meta = result["meta"]
    assert meta["schemaVersion"] == 2
    assert meta["kind"] == "strategy"
    assert meta["overlay"] is True
    assert meta["warmup"] == 120
    assert len(meta["params"]) == 5
    assert len(meta["series"]) == 3
    assert all(s["gapPolicy"] == "segments" for s in meta["series"])
    assert all(f["gapPolicy"] == "intersection" for f in meta["fills"])
    assert [e["kind"] for e in meta["events"]] == [
        "reversalUp", "reversalDown", "openLong", "openShort", "closeLong", "closeShort",
    ]
    assert set(meta["requiredCapabilities"]) >= {"line", "segments", "fillBetween", "marker"}


def test_validate_minimal_ok() -> None:
    assert validate_source(MINIMAL)["status"] == "OK"


def test_validate_rejects_import() -> None:
    result = validate_source("import socket\n" + MINIMAL)
    assert result["status"] == "FAILED"
    assert "import" in result["error"]


def test_validate_rejects_dunder() -> None:
    source = MINIMAL.replace("ops = [", "leak = ().__class__\n    ops = [")
    result = validate_source(source)
    assert result["status"] == "FAILED"
    assert "dunder" in result["error"]


def test_validate_missing_meta() -> None:
    source = MINIMAL[: MINIMAL.index("META = {")] + MINIMAL[MINIMAL.index("def init"):]
    result = validate_source(source)
    assert result["status"] == "FAILED"
    assert "META" in result["error"]


def test_validate_wrong_schema_version() -> None:
    result = validate_source(MINIMAL.replace('"schemaVersion": 2', '"schemaVersion": 1'))
    assert result["status"] == "FAILED"
    assert "schemaVersion" in result["error"]


def test_validate_rejects_non_literal_top_level() -> None:
    result = validate_source("TOTAL = 1 + 2\n" + MINIMAL)
    assert result["status"] == "FAILED"
    assert "literal" in result["error"]


def test_validate_rejects_lower_case_constant() -> None:
    result = validate_source("total = 5\n" + MINIMAL)
    assert result["status"] == "FAILED"
    assert "UPPER_CASE" in result["error"]


def test_validate_rejects_extra_top_level_statement() -> None:
    result = validate_source(MINIMAL + "\nif True:\n    pass\n")
    assert result["status"] == "FAILED"
    assert "top-level" in result["error"]


def test_validate_rejects_class_async_yield_decorator_global() -> None:
    cases = [
        ("class", MINIMAL + "\nclass Boom:\n    pass\n"),
        ("async", MINIMAL.replace("def init(params):", "async def init(params):")),
        ("generator", MINIMAL.replace("return {\"state\": state, \"ops\": ops}", "yield 1")),
        ("decorator", MINIMAL.replace("def init(params):", "@dec\ndef init(params):")),
        ("global", MINIMAL.replace("ops = [", "global q\n    q = 1\n    ops = [")),
    ]
    for needle, source in cases:
        result = validate_source(source)
        assert result["status"] == "FAILED", needle
        assert needle in result["error"].lower(), (needle, result["error"])


def test_validate_rejects_wrong_function_names_and_arity() -> None:
    result = validate_source(MINIMAL.replace("def init(params):", "def setup(params):"))
    assert result["status"] == "FAILED"
    assert "init" in result["error"]

    result = validate_source(MINIMAL.replace("def step(ctx, state):", "def step(ctx):"))
    assert result["status"] == "FAILED"
    assert "step" in result["error"]

    result = validate_source(MINIMAL.replace("def init(params):", "def init(params: dict):"))
    assert result["status"] == "FAILED"
    assert "annotation" in result["error"]


def test_validate_missing_step() -> None:
    source = MINIMAL[: MINIMAL.index("def step")].rstrip() + "\n"
    result = validate_source(source)
    assert result["status"] == "FAILED"
    assert "step" in result["error"]


def test_validate_bad_marker() -> None:
    result = validate_source(MINIMAL.replace('"position": "aboveBar"', '"position": "leftBar"'))
    assert result["status"] == "FAILED"
    assert "position" in result["error"]


def test_validate_fill_unknown_series() -> None:
    result = validate_source(
        MINIMAL.replace('"fills": [],', '"fills": [{"id": "f", "a": "nope", "b": "a"}],')
    )
    assert result["status"] == "FAILED"
    assert "nope" in result["error"]


def test_validate_param_default_out_of_bounds() -> None:
    source = MINIMAL.replace(
        '"params": [],',
        '"params": [{"key": "n", "type": "float", "default": 150.0, "min": 0.0, "max": 100.0}],',
    )
    result = validate_source(source)
    assert result["status"] == "FAILED"
    assert "out of bounds" in result["error"]


def test_validate_dry_run_catches_runtime_error_with_line() -> None:
    source = MINIMAL.replace(
        "ops = [", "raise ValueError('boom')\n    ops = ["
    )
    result = validate_source(source)
    assert result["status"] == "FAILED"
    assert "boom" in result["error"]
    assert "line" in result["error"]


def test_validate_rejects_open_and_import_socket() -> None:
    result = validate_source(MINIMAL.replace("ops = [", "f = open('x')\n    ops = ["))
    assert result["status"] == "FAILED"
    result = validate_source("import socket\n" + MINIMAL)
    assert result["status"] == "FAILED"
    result = validate_source(MINIMAL.replace("ops = [", "m = __import__('os')\n    ops = ["))
    assert result["status"] == "FAILED"
    assert "dunder" in result["error"]


# ---------------------------------------------------------------------------
# run_session request shape


def test_run_session_rejects_unsorted_and_duplicate_bars() -> None:
    bars = _bars(5)
    with pytest.raises(ChartError, match="ascending"):
        run_session(MINIMAL, None, list(reversed(bars)))
    dup = bars + [bars[-1]]
    with pytest.raises(ChartError, match="ascending"):
        run_session(MINIMAL, None, dup)


def test_run_session_rejects_non_finite_and_non_string_prices() -> None:
    bars = _bars(3)
    bad = [dict(b) for b in bars]
    bad[1] = dict(bad[1], close="inf")
    with pytest.raises(ChartError, match="finite"):
        run_session(MINIMAL, None, bad)
    bad = [dict(b) for b in bars]
    bad[1] = dict(bad[1], close=5.0)
    with pytest.raises(ChartError, match="string"):
        run_session(MINIMAL, None, bad)


def test_run_session_rejects_bad_time_format() -> None:
    bars = _bars(3)
    bad = [dict(b) for b in bars]
    bad[1] = dict(bad[1], openTime="2026-01-01 00:01:00")
    with pytest.raises(ChartError, match="ISO-8601"):
        run_session(MINIMAL, None, bad)


def test_run_session_rejects_extra_bar_fields() -> None:
    bars = [dict(b, state="confirmed") for b in _bars(3)]
    with pytest.raises(ChartError, match="unknown fields"):
        run_session(MINIMAL, None, bars)


def test_run_session_rejects_too_many_bars() -> None:
    with pytest.raises(ChartError, match="5000-bar"):
        run_session(MINIMAL, None, _bars(5001))


def test_run_session_rejects_bad_step_from_and_state_pairing() -> None:
    bars = _bars(6)
    with pytest.raises(ChartError, match="step_from"):
        run_session(MINIMAL, None, bars, consumed_count=3, start_state={}, step_from=4)
    with pytest.raises(ChartError, match="start_state"):
        run_session(MINIMAL, None, bars, start_state={})
    with pytest.raises(ChartError, match="start_state"):
        run_session(MINIMAL, None, bars, consumed_count=3)
    with pytest.raises(ChartError, match="step_from"):
        run_session(MINIMAL, None, bars, step_from=7)


def test_run_session_rejects_unknown_and_out_of_range_params() -> None:
    with pytest.raises(ChartError, match="unknown param"):
        run_session(MINIMAL, {"nope": 1}, _bars(3))
    source = MINIMAL.replace(
        '"params": [],',
        '"params": [{"key": "n", "type": "float", "default": 1.0, "min": 0.0, "max": 2.0}],',
    )
    with pytest.raises(ChartError, match="above max"):
        run_session(source, {"n": 3.0}, _bars(3))
    with pytest.raises(ChartError, match="integer"):
        run_session(
            source.replace('"type": "float"', '"type": "int"'), {"n": 1.5}, _bars(3)
        )


# ---------------------------------------------------------------------------
# Output normalisation


def test_point_and_event_normalisation() -> None:
    bars = _bars(4)
    result = run_session(MINIMAL, None, bars)
    assert result["consumedCount"] == 4
    assert result["lastOpenTime"] == bars[-1]["openTime"]
    points = result["series"]["a"]
    assert [p["t"] for p in points] == [b["openTime"] for b in bars]
    assert points[0]["v"] == "100.0"  # repr(float(close))
    assert all(isinstance(p["v"], str) for p in points)
    assert all(p["segmentId"] == "s1" for p in points)
    events = result["events"]
    assert [e["kind"] for e in events] == ["ping", "ping"]  # closes 102, 103 > 101
    event = events[0]
    assert event["id"] == "ping@2026-01-01T00:02:00Z"
    assert event["order"] == 0
    assert event["anchorTime"] == "2026-01-01T00:02:00Z"
    assert event["observedAt"] == "2026-01-01T00:03:00Z"
    assert event["confirmedAt"] == event["observedAt"]
    assert event["state"] == "confirmed"
    meta = validate_source(MINIMAL)["meta"]
    assert event["marker"] == meta["events"][0]["marker"]
    assert events[1]["id"] == "ping@2026-01-01T00:03:00Z"


def test_null_values_and_int_segments_are_normalised() -> None:
    source = MINIMAL.replace(
        '"value": float(ctx["bar"]["close"]), "segment": "s1"',
        '"value": None if int(ctx["index"]) % 2 else 0.1 + 0.2, '
        '"segment": 3 if int(ctx["index"]) % 2 == 0 else None',
    )
    result = run_session(source, None, _bars(3))
    values = [p["v"] for p in result["series"]["a"]]
    assert values == ["0.30000000000000004", None, "0.30000000000000004"]
    segments = [p["segmentId"] for p in result["series"]["a"]]
    assert segments == ["3", None, "3"]


def test_duplicate_event_kind_on_one_bar_gets_numbered_ids() -> None:
    source = MINIMAL.replace(
        "if float(ctx[\"bar\"][\"close\"]) > 101.0:",
        "if True:",
    ).replace(
        'ops.append({"op": "event", "kind": "ping"})',
        'ops.append({"op": "event", "kind": "ping"})\n    '
        'ops.append({"op": "event", "kind": "ping"})',
    )
    result = run_session(source, None, _bars(2))
    kinds = [(e["kind"], e["id"], e["order"]) for e in result["events"]]
    t0 = "2026-01-01T00:00:00Z"
    t1 = "2026-01-01T00:01:00Z"
    assert kinds == [
        ("ping", f"ping@{t0}", 0),
        ("ping", f"ping@{t0}#2", 1),
        ("ping", f"ping@{t1}", 0),
        ("ping", f"ping@{t1}#2", 1),
    ]


def test_init_state_is_used_and_checkpointed() -> None:
    source = MINIMAL.replace(
        'return {"state": state, "ops": ops}',
        'state["seen"] = int(state.get("seen", 0)) + 1\n    '
        'return {"state": state, "ops": ops}',
    )
    result = run_session(source, None, _bars(3))
    assert result["state"] == {"seen": 3}

    checkpoint = json.loads(json.dumps(result["state"]))
    bars = _bars(2, start=10)
    resumed = run_session(
        source, None, bars, start_state=checkpoint, consumed_count=3, step_from=0
    )
    assert resumed["state"] == {"seen": 5}
    assert resumed["consumedCount"] == 5
    assert resumed["events"] == []


# ---------------------------------------------------------------------------
# Ops violations


def _violation_source(ops_expr: str, series: str | None = None) -> str:
    base = TWO_SERIES if series == "two" else MINIMAL
    return base.replace("ops = [", f"ops = [{ops_expr},")


def test_missing_point_for_declared_series_rejected() -> None:
    source = TWO_SERIES.replace(
        '"value": 1.0, "segment": None},', '"value": 1.0, "segment": None},', 1
    )
    source = source.replace(
        '{"op": "point", "layer": "a", "value": float(ctx["bar"]["close"]), "segment": "s1"},',
        "",
    )
    with pytest.raises(ChartError, match="missing"):
        run_session(source, None, _bars(2))


def test_duplicate_point_rejected() -> None:
    source = MINIMAL.replace(
        'ops.append({"op": "event", "kind": "ping"})',
        'ops.append({"op": "event", "kind": "ping"})\n    '
        'ops = ops + [{"op": "point", "layer": "a", "value": 1.0, "segment": None}]',
    )
    with pytest.raises(ChartError, match="duplicate point"):
        run_session(source, None, _bars(2))


def test_unknown_layer_and_kind_rejected() -> None:
    source = MINIMAL.replace(
        '"layer": "a"', '"layer": "zzz"'
    )
    with pytest.raises(ChartError, match="unknown series"):
        run_session(source, None, _bars(2))
    source = MINIMAL.replace(
        "if float(ctx[\"bar\"][\"close\"]) > 101.0:", "if True:"
    ).replace('"kind": "ping"}', '"kind": "nope"}')
    with pytest.raises(ChartError, match="undeclared event kind"):
        run_session(source, None, _bars(2))


def test_unknown_op_and_extra_fields_rejected() -> None:
    source = MINIMAL.replace(
        '{"op": "point", "layer": "a"',
        '{"op": "blob", "layer": "a"',
    )
    with pytest.raises(ChartError, match="unknown op"):
        run_session(source, None, _bars(2))
    source = MINIMAL.replace(
        '"segment": "s1"}', '"segment": "s1", "extra": 1}'
    )
    with pytest.raises(ChartError, match="exactly the fields"):
        run_session(source, None, _bars(2))


def test_nan_and_bool_values_rejected() -> None:
    source = MINIMAL.replace(
        '"value": float(ctx["bar"]["close"])', '"value": math.nan'
    )
    with pytest.raises(ChartError, match="finite"):
        run_session(source, None, _bars(2))
    source = MINIMAL.replace(
        '"value": float(ctx["bar"]["close"])', '"value": True'
    )
    with pytest.raises(ChartError, match="number or null"):
        run_session(source, None, _bars(2))


def test_non_serialisable_state_rejected() -> None:
    source = MINIMAL.replace(
        'return {"state": state, "ops": ops}',
        'return {"state": {"bad": set()}, "ops": ops}',
    )
    with pytest.raises(ChartError, match="JSON-serialisable"):
        run_session(source, None, _bars(2))


def test_too_many_ops_rejected() -> None:
    source = MINIMAL.replace(
        'return {"state": state, "ops": ops}',
        'ops = ops + [{"op": "event", "kind": "ping"}] * 65\n'
        '    return {"state": state, "ops": ops}',
    )
    with pytest.raises(ChartError, match="limit"):
        run_session(source, None, _bars(2))


def test_wrong_result_shape_rejected() -> None:
    source = MINIMAL.replace(
        'return {"state": state, "ops": ops}', 'return {"ops": ops}'
    )
    with pytest.raises(ChartError, match="state"):
        run_session(source, None, _bars(2))


# ---------------------------------------------------------------------------
# Timeout behaviour


def test_run_session_timeout_releases_interpreter() -> None:
    # The whole scenario runs in a child interpreter: it must raise ChartError
    # matching "timeout" AND exit on its own within the bound. Nothing here
    # may run a looping study in the pytest process — the daemon thread of a
    # timed-out in-process call would keep spinning for the rest of the
    # session (it cannot be killed; only process isolation stops it).
    code = (
        "from tradepulse_runtime.chart_compute import ChartError, run_session\n"
        "loop = '''\n"
        "META = {\"schemaVersion\": 2, \"kind\": \"indicator\", \"name\": \"loop\",\n"
        "        \"overlay\": False, \"warmup\": 0, \"params\": [], \"series\": [],\n"
        "        \"fills\": [], \"events\": [], \"capabilities\": []}\n"
        "def init(params):\n"
        "    return {}\n"
        "def step(ctx, state):\n"
        "    while True:\n"
        "        pass\n"
        "'''\n"
        "bars = [{\"openTime\": \"2026-01-01T00:00:%02dZ\" % i,\n"
        "         \"closeTime\": \"2026-01-01T00:00:%02dZ\" % (i + 1),\n"
        "         \"open\": \"1\", \"high\": \"2\", \"low\": \"0.5\", \"close\": \"3\",\n"
        "         \"volume\": \"1\"} for i in range(3)]\n"
        "try:\n"
        "    run_session(loop, None, bars, timeout=2.0)\n"
        "except ChartError as ex:\n"
        "    assert \"timeout\" in str(ex), ex\n"
        "    print(\"raised-ok\")\n"
        "else:\n"
        "    raise SystemExit(1)\n"
    )
    start = time.monotonic()
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(RUNTIME_DIR),
        timeout=30,
    )
    elapsed = time.monotonic() - start
    assert proc.returncode == 0, proc.stderr
    assert "raised-ok" in proc.stdout
    assert elapsed < 30


def test_run_session_wraps_user_exception() -> None:
    # Cheap parent-side check that the non-timeout failure path still raises
    # ChartError with the deepest user line; the worker thread finishes
    # normally, so nothing is left spinning.
    source = MINIMAL.replace("ops = [", "raise ValueError('boom')\n    ops = [")
    with pytest.raises(ChartError, match="boom") as excinfo:
        run_session(source, None, _bars(2))
    assert "line" in str(excinfo.value)


# ---------------------------------------------------------------------------
# worker_environment


def test_worker_environment_allowlist_drops_secrets() -> None:
    base = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "PG_DSN": "postgres://user:secret@db/x",
        "TRADEPULSE_DB_PASSWORD": "hunter2",
        "TRADEPULSE_LIVE_TRADING": "1",
        "SOMETHING_ELSE": "1",
    }
    env = worker_environment(base)
    assert "PG_DSN" not in env
    assert "TRADEPULSE_DB_PASSWORD" not in env
    assert "TRADEPULSE_LIVE_TRADING" not in env
    assert "SOMETHING_ELSE" not in env
    assert env["PATH"] == base["PATH"]
    assert env["SYSTEMROOT"] == base["SYSTEMROOT"]
    assert env["PYTHONIOENCODING"] == "utf-8"
    assert env["PYTHONUTF8"] == "1"
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert Path(env["PYTHONPATH"], "tradepulse_runtime").is_dir()


def test_worker_environment_real_subprocess_has_no_secrets() -> None:
    base = dict(os.environ)
    base["PG_DSN"] = "postgres://user:secret@db/x"
    base["TRADEPULSE_TOKEN"] = "abc"
    env = worker_environment(base)
    proc = subprocess.run(
        [sys.executable, "-c", "import os,json;print(json.dumps(sorted(os.environ)))"],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    names = json.loads(proc.stdout)
    assert "PG_DSN" not in names
    assert not any(name.startswith("TRADEPULSE_") for name in names)
    assert "PATH" in names
    # SYSTEMROOT 仅 Windows 有：有则必须透传，无则不应凭空出现。
    assert ("SYSTEMROOT" in names) == ("SYSTEMROOT" in os.environ)


# ---------------------------------------------------------------------------
# run_isolated


def test_run_isolated_end_to_end() -> None:
    request = {
        "mode": "compute",
        "sourceText": REFERENCE,
        "params": None,
        "startState": None,
        "consumedCount": 0,
        "stepFrom": 0,
        "bars": _bars(30),
    }
    result = run_isolated(request, timeout=60.0)
    assert result["consumedCount"] == 30
    assert len(result["series"]["hl2"]) == 30
    assert isinstance(result["events"], list)


def test_run_isolated_reraises_user_error_from_stderr() -> None:
    request = {
        "mode": "compute",
        "sourceText": REFERENCE,
        "params": {"nope": 1},
        "startState": None,
        "consumedCount": 0,
        "stepFrom": 0,
        "bars": _bars(3),
    }
    with pytest.raises(ChartError, match="unknown param"):
        run_isolated(request, timeout=60.0)


def test_run_isolated_timeout_kills_worker_and_recovers(monkeypatch) -> None:
    import tradepulse_runtime.chart_compute as cc

    procs = []
    real_popen = cc.subprocess.Popen

    def recording_popen(*args, **kwargs):
        proc = real_popen(*args, **kwargs)
        procs.append(proc)
        return proc

    monkeypatch.setattr(cc.subprocess, "Popen", recording_popen)
    request = {
        "mode": "compute",
        "sourceText": LOOP_SOURCE,
        "params": None,
        "startState": None,
        "consumedCount": 0,
        "stepFrom": 0,
        "bars": _bars(3),
    }
    start = time.monotonic()
    with pytest.raises(ChartError, match="timed out"):
        run_isolated(request, timeout=3.0)
    elapsed = time.monotonic() - start
    assert elapsed < 3.0 + 8
    assert procs, "worker was spawned"
    assert procs[0].poll() is not None  # killed and reaped, nothing left behind
    monkeypatch.undo()

    ok = {
        "mode": "compute",
        "sourceText": MINIMAL,
        "params": None,
        "startState": None,
        "consumedCount": 0,
        "stepFrom": 0,
        "bars": _bars(3),
    }
    assert run_isolated(ok, timeout=60.0)["consumedCount"] == 3


def test_run_isolated_rejects_non_serialisable_request() -> None:
    with pytest.raises(ChartError, match="chart worker failed"):
        run_isolated({"mode": "compute", "bars": {1, 2}}, timeout=10.0)


# ---------------------------------------------------------------------------
# CLI


def _cli(payload: dict | str) -> subprocess.CompletedProcess:
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "tradepulse_runtime.chart_compute"],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(RUNTIME_DIR),
        timeout=120,
    )


def test_cli_validate_mode_ok_and_failed() -> None:
    proc = _cli({"mode": "validate", "sourceText": REFERENCE})
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["status"] == "OK"
    assert result["meta"]["schemaVersion"] == 2

    proc = _cli({"mode": "validate", "sourceText": "import os\n"})
    assert proc.returncode == 0  # validate never fails the process
    assert json.loads(proc.stdout)["status"] == "FAILED"


def test_cli_compute_mode_returns_result() -> None:
    payload = {
        "mode": "compute",
        "sourceText": MINIMAL,
        "params": None,
        "startState": None,
        "consumedCount": 0,
        "stepFrom": 0,
        "bars": _bars(6),
    }
    proc = _cli(payload)
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["consumedCount"] == 6
    assert result["lastOpenTime"] == payload["bars"][-1]["openTime"]


def test_cli_exit_1_on_user_error() -> None:
    payload = {
        "mode": "compute",
        "sourceText": REFERENCE,
        "params": {"nope": 1},
        "startState": None,
        "consumedCount": 0,
        "stepFrom": 0,
        "bars": _bars(3),
    }
    proc = _cli(payload)
    assert proc.returncode == 1
    message = json.loads(proc.stderr)["message"]
    assert "unknown param" in message
    assert "Traceback" not in proc.stderr
    assert proc.stdout == ""


def test_cli_exit_2_on_invalid_json_and_missing_fields() -> None:
    proc = _cli("this is not json")
    assert proc.returncode == 2
    assert "message" in json.loads(proc.stderr)

    payload = {"mode": "compute", "sourceText": MINIMAL}  # bars missing
    proc = _cli(payload)
    assert proc.returncode == 2
    assert "bars" in json.loads(proc.stderr)["message"]


def test_cli_stdout_is_single_json_line_without_traceback() -> None:
    payload = {
        "mode": "compute",
        "sourceText": MINIMAL,
        "params": None,
        "startState": None,
        "consumedCount": 0,
        "stepFrom": 0,
        "bars": _bars(2),
    }
    proc = _cli(payload)
    assert proc.returncode == 0, proc.stderr
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1
    json.loads(lines[0])
