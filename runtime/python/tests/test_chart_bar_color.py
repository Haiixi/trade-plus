"""AC-09 逐 bar 着色通道：`barColor` op 的校验、透传与缺失能力时的明确拒绝。"""

from __future__ import annotations

import pytest

from chart_testkit import make_bar
from tradepulse_runtime.chart_compute import ChartError, run_session

BASE_STUDY = '''
META = {{
    "schemaVersion": 2,
    "kind": "indicator",
    "name": "bar color probe",
    "overlay": True,
    "warmup": 1,
    "params": [],
    "series": [],
    "fills": [],
    "events": [],
    "capabilities": {capabilities},
}}


def init(params):
    return {{"n": 0}}


def step(ctx, state):
    n = state["n"] + 1
    ops = []
{body}
    return {{"state": {{"n": n}}, "ops": ops}}
'''


def _bars(count: int = 3) -> list[dict[str, str]]:
    out = []
    for i in range(count):
        out.append(
            make_bar(
                "2026-11-27T00:%02d:00Z" % (i * 5),
                100.0,
                101.0,
                99.0,
                100.5,
                10.0,
            )
        )
    return out


def _study(body: str, capabilities: str = '["barColor"]') -> str:
    return BASE_STUDY.format(capabilities=capabilities, body=body)


def test_bar_color_ops_collect_per_bar() -> None:
    body = '''    if n == 1:
        ops.append({"op": "barColor", "color": "#00B883"})
    if n == 2:
        ops.append({"op": "barColor", "color": "#E84A54"})'''
    result = run_session(_study(body), {}, _bars())
    colors = result["candleColors"]
    assert colors == {
        "2026-11-27T00:00:00Z": "#00B883",
        "2026-11-27T00:05:00Z": "#E84A54",
    }


def test_bar_color_null_restores_default_and_is_absent() -> None:
    body = '''    if n == 1:
        ops.append({"op": "barColor", "color": "#00B883"})
    if n == 2:
        ops.append({"op": "barColor", "color": None})'''
    result = run_session(_study(body), {}, _bars())
    assert result["candleColors"] == {"2026-11-27T00:00:00Z": "#00B883"}


def test_bar_color_requires_declared_capability() -> None:
    body = '''    ops.append({"op": "barColor", "color": "#00B883"})'''
    with pytest.raises(ChartError) as excinfo:
        run_session(_study(body, capabilities='["line"]'), {}, _bars())
    assert "barColor ops require META.capabilities to include 'barColor'" in str(excinfo.value)


@pytest.mark.parametrize(
    "op, needle",
    [
        ('{"op": "barColor", "color": "green"}', "must match #RRGGBB"),
        ('{"op": "barColor", "color": 5}', "must match #RRGGBB"),
        ('{"op": "barColor"}', "must have exactly the fields op/color"),
        ('{"op": "barColor", "color": "#00B883", "x": 1}', "must have exactly the fields op/color"),
    ],
)
def test_bar_color_payload_is_validated(op: str, needle: str) -> None:
    body = '    ops.append(%s)' % op
    with pytest.raises(ChartError) as excinfo:
        run_session(_study(body), {}, _bars(1))
    assert needle in str(excinfo.value)


def test_duplicate_bar_color_on_one_bar_is_rejected() -> None:
    body = '''    ops.append({"op": "barColor", "color": "#00B883"})
    ops.append({"op": "barColor", "color": "#E84A54"})'''
    with pytest.raises(ChartError) as excinfo:
        run_session(_study(body), {}, _bars(1))
    assert "duplicate barColor op on one bar" in str(excinfo.value)


def test_candle_colors_empty_without_bar_color_ops() -> None:
    body = ""
    result = run_session(_study(body), {}, _bars())
    assert result["candleColors"] == {}
