"""ctx["indicator"] — strategies referencing the owner's custom indicators (no DB).

handle_candle 的 DB 访问全部 monkeypatch：这里只验证引擎装配（按属主加载、事件内
memo、失败隔离），compute_series 本身的计算语义由 test_indicator_compute.py 覆盖。
"""

from __future__ import annotations

from typing import Any

import pytest

from tradepulse_runtime.strategy_runner import db
from tradepulse_runtime.strategy_runner.engine import handle_candle
from tradepulse_runtime.strategy_runner.executor import clear_module_cache
from tradepulse_runtime.strategy_runner.registry import StrategyRegistry

SMA_SOURCE = '''
META = {
    "overlay": True,
    "warmup": 3,
    "params": [{"key": "n", "type": "int", "default": 3, "min": 2, "max": 50}],
    "series": [{"key": "sma", "type": "line"}],
}

def compute(ctx):
    bars = ctx["bars"]
    n = int(ctx["params"]["n"])
    out = []
    for i in range(len(bars)):
        if i + 1 < n:
            continue
        window = [float(b["close"]) for b in bars[i + 1 - n : i + 1]]
        out.append({"openTime": bars[i]["openTime"], "values": {"sma": sum(window) / n}})
    return out
'''


def _bars(count: int = 5) -> list[dict[str, str]]:
    return [
        {
            "open_time": f"2026-08-{day:02d}T00:00:00Z",
            "open": "10",
            "high": "11",
            "low": "9",
            "close": str(10 + i),
            "volume": "1",
        }
        for i, day in enumerate(range(1, count + 1))
    ]


@pytest.fixture(autouse=True)
def _clear_cache():
    clear_module_cache()
    yield
    clear_module_cache()


class _Recorder:
    def __init__(self) -> None:
        self.signals: list[dict[str, Any]] = []
        self.errors: dict[int, str] = {}
        self.compute_calls = 0


@pytest.fixture
def recorder():
    return _Recorder()


def _patch_db(monkeypatch, recorder, strategies, indicators_by_user, bars):
    """Patch every db.* call handle_candle makes; conn is a dummy object."""
    monkeypatch.setattr(db, "fetch_bars", lambda conn, *a, **k: bars)
    monkeypatch.setattr(db, "fetch_instrument_tick_size", lambda conn, *a, **k: None)
    monkeypatch.setattr(
        db,
        "fetch_active_strategies",
        lambda conn, *a, **k: [
            {
                "strategy_id": s["strategy_id"],
                "user_id": s["user_id"],
                "source_text": s["source_text"],
                "subscription_id": None,
                "subscription_public_id": None,
            }
            for s in strategies
        ],
    )

    def fake_fetch_indicators(conn, user_id, **k):
        return indicators_by_user.get(user_id, [])

    monkeypatch.setattr(db, "fetch_active_indicator_sources", fake_fetch_indicators)
    monkeypatch.setattr(
        db,
        "insert_signals",
        lambda conn, rows: (recorder.signals.extend(rows), len(rows))[1],
    )
    monkeypatch.setattr(db, "notify_signal_created", lambda conn, payloads: None)
    monkeypatch.setattr(db, "clear_error", lambda conn, sid: None)
    # 区域快照落库（B06-B16）不在本测试范围内；dummy conn 不支持 cursor。
    monkeypatch.setattr(db, "upsert_zones", lambda conn, rows: len(rows))
    monkeypatch.setattr(db, "expire_stale_zones", lambda conn, *a, **k: 0)

    def fake_bump_error(conn, sid, message):
        recorder.errors[sid] = message
        return False

    monkeypatch.setattr(db, "bump_error", fake_bump_error)
    monkeypatch.setattr(db, "notify_strategy_changed", lambda conn, sid, status: None)


def _run(monkeypatch, recorder, strategies, indicators_by_user, bars=None):
    bars = bars if bars is not None else _bars()
    _patch_db(monkeypatch, recorder, strategies, indicators_by_user, bars)
    return handle_candle(
        object(),
        StrategyRegistry(),
        "BINANCE:SPOT:BTCUSDT",
        "1h",
        bars[-1]["open_time"],
    )


def test_strategy_reads_owner_indicator_last_value(monkeypatch, recorder):
    src = '''
def on_bar(ctx):
    pts = ctx["indicator"]("My SMA")
    last = pts[-1]["values"]["sma"]
    return {"side": "BUY", "strength": "0.5", "sma": last}
'''
    _run(
        monkeypatch,
        recorder,
        strategies=[{"strategy_id": 1, "user_id": 7, "source_text": src}],
        indicators_by_user={
            7: [{"name": "My SMA", "source_text": SMA_SOURCE, "series": [{"key": "sma"}], "params_schema": [{"key": "n", "type": "int", "default": 3}]}]
        },
    )
    assert recorder.errors == {}
    assert len(recorder.signals) == 1
    # closes 10..14 → 3-bar mean of (12,13,14) = 13
    assert float(recorder.signals[0]["payload"]["sma"]) == 13.0


def test_indicator_params_override_and_memo_within_event(monkeypatch, recorder):
    """同事件两个策略引用同一指标（一个换参数）：默认档只算一次，参数档单独算。"""
    src_default = '''
def on_bar(ctx):
    return {"side": "BUY", "strength": "0.5", "v": ctx["indicator"]("My SMA")[-1]["values"]["sma"]}
'''
    src_param = '''
def on_bar(ctx):
    pts = ctx["indicator"]("My SMA", {"n": 2})
    return {"side": "SELL", "strength": "0.5", "v": pts[-1]["values"]["sma"]}
'''
    real_compute = db.__class__  # noqa: F841 — readability marker
    from tradepulse_runtime.indicator_compute import compute_series as real_series

    calls: list[tuple[str, dict]] = []

    import tradepulse_runtime.strategy_runner.engine as engine_mod

    def counting_compute(source, bars, params, limit, series_keys, timeout=None):
        calls.append(("n=%s" % params.get("n"), dict(params)))
        return real_series(source, bars, params, limit, series_keys)

    monkeypatch.setattr(engine_mod, "compute_series", counting_compute)

    _run(
        monkeypatch,
        recorder,
        strategies=[
            {"strategy_id": 1, "user_id": 7, "source_text": src_default},
            {"strategy_id": 2, "user_id": 7, "source_text": src_default},
            {"strategy_id": 3, "user_id": 7, "source_text": src_param},
        ],
        indicators_by_user={
            7: [{"name": "My SMA", "source_text": SMA_SOURCE, "series": [{"key": "sma"}], "params_schema": [{"key": "n", "type": "int", "default": 3}]}]
        },
    )
    assert recorder.errors == {}
    assert len(recorder.signals) == 3
    # 默认档 memo：两个策略只触发一次计算；n=2 参数档一次
    assert calls.count(("n=3", {"n": 3})) == 1
    assert calls.count(("n=2", {"n": 2})) == 1
    # n=2 → mean(13,14)=13.5
    values = sorted(float(s["payload"]["v"]) for s in recorder.signals)
    assert values == [13.0, 13.0, 13.5]


def test_unknown_indicator_fails_only_offending_strategy(monkeypatch, recorder):
    good = "def on_bar(ctx):\n    return {'side': 'BUY', 'strength': '1'}\n"
    bad = (
        "def on_bar(ctx):\n"
        "    ctx['indicator']('Nope')\n"
        "    return {'side': 'BUY', 'strength': '1'}\n"
    )
    _run(
        monkeypatch,
        recorder,
        strategies=[
            {"strategy_id": 1, "user_id": 7, "source_text": good},
            {"strategy_id": 2, "user_id": 7, "source_text": bad},
        ],
        indicators_by_user={
            7: [{"name": "My SMA", "source_text": SMA_SOURCE, "series": [{"key": "sma"}], "params_schema": [{"key": "n", "type": "int", "default": 3}]}]
        },
    )
    assert 2 in recorder.errors
    assert "Nope" in recorder.errors[2]
    assert len([s for s in recorder.signals if s["strategy_id"] == 1]) == 1


def test_cross_user_indicators_not_visible(monkeypatch, recorder):
    """属主没有该指标时策略不注入 indicator 键，引用即 KeyError → 记错，不影响他人。"""
    owner_src = '''
def on_bar(ctx):
    return {"side": "BUY", "strength": "1", "v": ctx["indicator"]("My SMA")[-1]["values"]["sma"]}
'''
    other_src = (
        "def on_bar(ctx):\n"
        "    ctx['indicator']('My SMA')\n"
        "    return {'side': 'BUY', 'strength': '1'}\n"
    )
    _run(
        monkeypatch,
        recorder,
        strategies=[
            {"strategy_id": 1, "user_id": 7, "source_text": owner_src},
            {"strategy_id": 2, "user_id": 99, "source_text": other_src},
        ],
        indicators_by_user={
            7: [{"name": "My SMA", "source_text": SMA_SOURCE, "series": [{"key": "sma"}], "params_schema": [{"key": "n", "type": "int", "default": 3}]}]
        },
    )
    assert 2 in recorder.errors
    assert len(recorder.signals) == 1
    assert recorder.signals[0]["strategy_id"] == 1
