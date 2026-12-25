"""Custom indicator validation / compute unit tests (no external deps)."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from tradepulse_runtime.indicator_compute import (
    IndicatorError,
    compute_series,
    validate_source,
)

SMA_SOURCE = '''
META = {
    "overlay": True,
    "warmup": 20,
    "params": [{"key": "n", "type": "int", "default": 5, "min": 2, "max": 50}],
    "series": [{"key": "sma", "type": "line", "color": "#f0b90b"}],
}


def compute(ctx):
    bars = ctx["bars"]
    n = int(ctx["params"]["n"])
    out = []
    for i in range(len(bars)):
        if i + 1 < n:
            continue
        window = [float(b["close"]) for b in bars[i + 1 - n : i + 1]]
        out.append(
            {"openTime": bars[i]["openTime"], "values": {"sma": sum(window) / n}}
        )
    return out
'''


def _bars(count: int) -> list[dict[str, str]]:
    return [
        {
            "openTime": f"2026-01-01T00:00:{i:02d}Z",
            "open": "1",
            "high": "2",
            "low": "0.5",
            "close": str(1 + i),
            "volume": "10",
        }
        for i in range(count)
    ]


# ---------------------------------------------------------------------------
# validate_source


def test_validate_ok_extracts_meta() -> None:
    result = validate_source(SMA_SOURCE)
    assert result["status"] == "OK", result
    meta = result["meta"]
    assert meta["overlay"] is True
    assert meta["warmup"] == 20
    assert meta["params"][0]["key"] == "n"
    assert meta["series"][0] == {"key": "sma", "type": "line", "color": "#f0b90b"}


def test_validate_missing_compute() -> None:
    result = validate_source("META = {'series': [{'key': 'a'}]}")
    assert result["status"] == "FAILED"
    assert "compute" in result["error"]


def test_validate_missing_meta() -> None:
    result = validate_source("def compute(ctx):\n    return []\n")
    assert result["status"] == "FAILED"
    assert "META" in result["error"]


def test_validate_syntax_error_has_line() -> None:
    result = validate_source("def broken(:\n    pass\n")
    assert result["status"] == "FAILED"
    assert "line" in result["error"]


def test_validate_rejects_imports() -> None:
    source = "import os\n" + SMA_SOURCE
    result = validate_source(source)
    assert result["status"] == "FAILED"
    assert "import" in result["error"]


def test_validate_rejects_non_literal_meta() -> None:
    source = SMA_SOURCE.replace("META = {", "META = dict(", 1).replace("}\n", ")\n", 1)
    result = validate_source(source)
    assert result["status"] == "FAILED"


def test_validate_rejects_unknown_series_type() -> None:
    source = SMA_SOURCE.replace('"type": "line"', '"type": "candle"')
    result = validate_source(source)
    assert result["status"] == "FAILED"
    assert "series[0].type" in result["error"]


def test_validate_rejects_duplicate_series_keys() -> None:
    source = SMA_SOURCE.replace(
        '{"key": "sma", "type": "line", "color": "#f0b90b"}',
        '{"key": "sma"}, {"key": "sma"}',
    )
    result = validate_source(source)
    assert result["status"] == "FAILED"
    assert "unique" in result["error"]


def test_validate_dry_run_catches_runtime_error_with_line() -> None:
    source = SMA_SOURCE + "\n# force a runtime failure\n"
    source = source.replace(
        "def compute(ctx):", "def compute(ctx):\n    raise ValueError('boom')"
    )
    result = validate_source(source)
    assert result["status"] == "FAILED"
    assert "boom" in result["error"]


def test_validate_rejects_missing_openmath_import() -> None:
    # open() is not in the whitelist; a call to it must fail the dry-run.
    source = SMA_SOURCE.replace(
        "out = []", "f = open('/etc/passwd')\n    out = []"
    )
    result = validate_source(source)
    assert result["status"] == "FAILED"


def test_validate_timeout_kills_long_running_source() -> None:
    source = SMA_SOURCE.replace(
        "def compute(ctx):",
        "def compute(ctx):\n"
        "    total = 0\n"
        "    for i in range(10 ** 9):\n"
        "        total += i",
    )
    result = validate_source(source, )
    assert result["status"] == "FAILED"
    assert "timeout" in result["error"].lower()


# ---------------------------------------------------------------------------
# compute_series


def test_compute_series_sma_and_limit() -> None:
    bars = _bars(30)
    points = compute_series(SMA_SOURCE, bars, {"n": 5}, 10, {"sma"})
    assert len(points) == 10
    # last point: mean of closes 26..30 = 28
    assert points[-1]["values"]["sma"] == "28.0"
    assert points[-1]["openTime"] == bars[-1]["openTime"]


def test_compute_series_coerces_numbers_to_string() -> None:
    points = compute_series(SMA_SOURCE, _bars(10), {"n": 3}, None, {"sma"})
    assert all(isinstance(v, str) for p in points for v in p["values"].values())


def test_compute_series_rejects_fabricated_opentime() -> None:
    source = SMA_SOURCE.replace(
        '{"openTime": bars[i]["openTime"], "values": {"sma": sum(window) / n}}',
        '{"openTime": "1999-01-01T00:00:00Z", "values": {"sma": sum(window) / n}}',
    )
    with pytest.raises(IndicatorError, match="openTime"):
        compute_series(source, _bars(10), {"n": 3}, None, {"sma"})


def test_compute_series_rejects_unknown_series_key() -> None:
    source = SMA_SOURCE.replace('{"sma": sum(window) / n}', '{"typo": 1.0}')
    with pytest.raises(IndicatorError, match="unknown series key"):
        compute_series(source, _bars(10), {"n": 3}, None, {"sma"})


def test_compute_series_math_available() -> None:
    source = SMA_SOURCE.replace(
        "sum(window) / n", "math.sqrt(sum(window)) / n"
    )
    points = compute_series(source, _bars(10), {"n": 3}, None, {"sma"})
    assert len(points) > 0


def test_compute_series_empty_bars() -> None:
    assert compute_series(SMA_SOURCE, [], {}, None, {"sma"}) == []


# ---------------------------------------------------------------------------
# CLI fallback channel


def test_cli_validate_and_compute() -> None:
    payload = {"mode": "validate", "sourceText": SMA_SOURCE}
    proc = subprocess.run(
        [sys.executable, "-m", "tradepulse_runtime.indicator_compute"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["status"] == "OK"

    payload = {"mode": "compute", "sourceText": SMA_SOURCE, "bars": _bars(12), "params": {"n": 4}, "seriesKeys": ["sma"], "limit": 5}
    proc = subprocess.run(
        [sys.executable, "-m", "tradepulse_runtime.indicator_compute"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    points = json.loads(proc.stdout)["points"]
    assert len(points) == 5


# ---------------------------------------------------------------------------
# Review round-2/3 regressions


def test_rejects_dunder_attribute_access() -> None:
    source = SMA_SOURCE.replace(
        "def compute(ctx):",
        "def compute(ctx):\n    leak = ().__class__.__base__.__subclasses__()",
    )
    result = validate_source(source)
    assert result["status"] == "FAILED"
    assert "dunder" in result["error"]


def test_compute_rejects_dunder_attribute_access() -> None:
    source = SMA_SOURCE.replace(
        "def compute(ctx):",
        "def compute(ctx):\n    leak = ctx.__class__",
    )
    with pytest.raises(IndicatorError, match="dunder"):
        compute_series(source, _bars(10), {"n": 3}, None, {"sma"})


def test_rejects_reserved_param_key() -> None:
    source = SMA_SOURCE.replace('"key": "n"', '"key": "limit"')
    result = validate_source(source)
    assert result["status"] == "FAILED"
    assert "reserved" in result["error"]


def test_duplicate_opentime_points_last_wins() -> None:
    # 每根 bar 一个点 + 最后一根 bar 追加一个重复点：总量未超 bars 数 → 去重后点覆盖前点
    source = SMA_SOURCE.replace(
        "return out",
        "out.append({\"openTime\": bars[-1][\"openTime\"], \"values\": {\"sma\": 99.0}})\n    return out",
    )
    bars = _bars(10)
    points = compute_series(source, bars, {"n": 3}, None, {"sma"})
    assert len(points) == 8  # i+1>=3 的 8 根 bar，最后一根去重
    assert points[-1]["values"]["sma"] == "99.0"


def test_output_longer_than_bars_rejected() -> None:
    source = SMA_SOURCE.replace(
        "return out", "return out + out + out + out + out + out"
    )
    with pytest.raises(IndicatorError, match="duplicates or fabricated"):
        compute_series(source, _bars(6), {"n": 2}, None, {"sma"})


def test_full_float_precision_preserved() -> None:
    source = SMA_SOURCE.replace(
        "sum(window) / n", "654321.789"
    )
    points = compute_series(source, _bars(10), {"n": 3}, None, {"sma"})
    assert points[0]["values"]["sma"] == "654321.789"


def test_non_finite_values_skipped() -> None:
    source = SMA_SOURCE.replace(
        "sum(window) / n", "float('inf') if i == 5 else sum(window) / n"
    )
    points = compute_series(source, _bars(12), {"n": 3}, None, {"sma"})
    for p in points:
        assert "inf" not in str(p["values"].values())
