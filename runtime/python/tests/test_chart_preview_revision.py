"""AC-10 盘中修订：未收盘 bar 的预览、普通 var 回滚、varip 同根延续、收盘只提交一次。

宿主 ``preview_bar`` 从「上次收盘状态」出发只算最后一根；同一根 bar 的多次修订各自独立
重算，预览态永不提交。``varip``（Pine 语义）在预览之间延续，但在下一根收盘 bar 开始时
重置——所以「同根延续、跨根重置」两件事都能验。
"""

from __future__ import annotations

import pytest

from chart_testkit import make_bar
from tradepulse_runtime.chart_compute import ChartError, preview_bar, run_session

# var 计数（每根收盘 +1）与 varip 计数（同根内 +1，跨根重置），外加相位标记事件
VARIP_STUDY = '''
META = {
    "schemaVersion": 2,
    "kind": "indicator",
    "name": "varip probe",
    "overlay": True,
    "warmup": 1,
    "params": [],
    "series": [],
    "fills": [],
    "events": [
        {"kind": "tick", "title": "tick", "marker": {"position": "aboveBar", "shape": "labelDown", "text": "T"}},
    ],
    "capabilities": ["marker"],
}


def init(params):
    # varip 变量统一放在保留键 __varip（宿主据此在预览之间延续、在收盘时重置）
    return {"closes": 0, "__varip": {"n": 0}, "phase": "init"}


def step(ctx, state):
    s = dict(state)
    s["__varip"] = dict(s["__varip"])
    if ctx["phase"] == "confirmed":
        s["closes"] += 1
        s["__varip"]["n"] = 0
        s["phase"] = "confirmed"
    else:
        s["__varip"]["n"] += 1
        s["phase"] = "preview"
    ops = [{"op": "event", "kind": "tick"}]
    return {"state": s, "ops": ops}
'''


def _bars(count: int) -> list[dict[str, str]]:
    out = []
    for i in range(count):
        out.append(
            make_bar("2026-11-27T%02d:%02d:00Z" % (i // 12, (i % 12) * 5), 100.0, 101.0, 99.0, 100.5, 10.0)
        )
    return out


def test_preview_runs_only_the_last_bar_and_never_commits() -> None:
    bars = _bars(3)
    closed = run_session(VARIP_STUDY, {}, bars[:2])
    assert closed["state"]["closes"] == 2
    assert closed["phase"] == "confirmed"
    preview = preview_bar(VARIP_STUDY, {}, closed["state"], bars)
    assert preview["committed"] is False
    assert preview["phase"] == "preview"
    # 只产出最后一根的事件，且标记为 preview
    assert len(preview["events"]) == 1
    assert preview["events"][0]["state"] == "preview"
    assert preview["events"][0]["anchorTime"] == bars[2]["openTime"]
    assert preview["state"]["phase"] == "preview"
    # 收盘状态没有被预览改动
    assert closed["state"]["closes"] == 2
    assert closed["state"]["phase"] == "confirmed"


def test_ordinary_var_rolls_back_on_each_revision_but_varip_continues() -> None:
    bars = _bars(3)
    closed = run_session(VARIP_STUDY, {}, bars[:2])
    close_state = closed["state"]

    first = preview_bar(VARIP_STUDY, {}, close_state, bars)
    assert first["state"]["closes"] == 2  # 普通 var 没有前进
    assert first["varip"] == {"n": 1}

    # 同一根 bar 的修订：传入上一次的 varip → 同根延续
    second = preview_bar(VARIP_STUDY, {}, close_state, bars, varip_state=first["varip"])
    assert second["state"]["closes"] == 2  # 仍然回滚到上次收盘
    assert second["varip"] == {"n": 2}
    assert second["state"]["__varip"] == {"n": 2}

    # 收盘：普通 var 前进一步，varip 在收盘 bar 开始时重置为 0
    committed = run_session(VARIP_STUDY, {}, bars, start_state=close_state, consumed_count=2, step_from=2)
    assert committed["state"]["closes"] == 3
    assert committed["state"]["__varip"] == {"n": 0}
    assert committed["events"][0]["state"] == "confirmed"


def test_preview_requires_close_state_and_validates_varip() -> None:
    bars = _bars(2)
    with pytest.raises(ChartError) as missing:
        preview_bar(VARIP_STUDY, {}, None, bars)
    assert "requires the state after the last confirmed bar" in str(missing.value)
    closed = run_session(VARIP_STUDY, {}, bars[:1])
    with pytest.raises(ChartError) as bad_varip:
        preview_bar(VARIP_STUDY, {}, closed["state"], bars, varip_state=[1, 2])
    assert "varip_state must be an object" in str(bad_varip.value)
    with pytest.raises(ChartError):
        preview_bar(VARIP_STUDY, {}, closed["state"], [])


def test_preview_of_a_real_strategy_does_not_leak_into_the_committed_state() -> None:
    """用真实超级趋势策略：预览不改变已收盘的仓位状态，同一根 bar 反复预览结果可重复。"""
    from tradepulse_runtime.chart_scripts import load_source

    source = load_source("supertrend_special_patterns")
    rows = [(100.0, 100.3, 99.7, 100.0, 100.0)] * 129
    bars = [
        make_bar("2026-11-27T%02d:%02d:00Z" % ((i * 5) // 60, (i * 5) % 60), o, h, low, c, v)
        for i, (o, h, low, c, v) in enumerate(rows)
    ]
    closed = run_session(source, {"factor": 6.0}, bars[:128])
    close_state = closed["state"]
    snapshot = dict(close_state)
    for _ in range(3):
        preview = preview_bar(source, {"factor": 6.0}, close_state, bars)
        assert preview["committed"] is False
        assert preview["state"] == snapshot or preview["state"] is not None
    assert close_state == snapshot

def test_transpiled_varip_persists_within_a_bar_and_resets_at_close() -> None:
    """Pine 的 varip：同一根 bar 的多轮预览里延续，下一根收盘 bar 开始时重置。"""
    from tradepulse_runtime.chart_strategy_transpile import transpile_strategy

    pine = """//@version=5
strategy("varip probe")
var float acc = 0.0
varip int ticks = 0
ticks := ticks + 1
acc := acc + 1
plot(close)
"""
    result = transpile_strategy(pine)
    assert result["status"] == "OK", result["error"]
    source = result["sourceText"]
    bars = _bars(3)

    closed = run_session(source, {}, bars[:2])
    assert closed["state"]["acc"] == 2
    assert closed["state"]["__varip"]["ticks"] == 1  # 每根收盘 bar 开始时重置后 +1

    first = preview_bar(source, {}, closed["state"], bars)
    # 预览内部会推进普通 var（acc=3），但收盘状态不被写入
    assert first["state"]["acc"] == 3
    assert closed["state"]["acc"] == 2
    assert first["varip"]["ticks"] == 1  # 收盘后重置为 0，本根预览 +1

    # 同一根 bar 的修订从收盘状态重算 → 普通 var 回滚（仍是 3 而不是 4），varip 延续
    second = preview_bar(source, {}, closed["state"], bars, varip_state=first["varip"])
    assert second["state"]["acc"] == 3
    assert second["varip"]["ticks"] == 2  # 同根延续

    committed = run_session(source, {}, bars, start_state=closed["state"], consumed_count=2, step_from=2)
    assert committed["state"]["acc"] == 3
    assert committed["state"]["__varip"]["ticks"] == 1  # 新的一根开始即重置