"""ctx["indicator"] — strategies referencing the owner's custom indicators (no DB).

handle_candle 的 DB 访问全部 monkeypatch：这里只验证引擎装配（按属主加载、事件内
memo、失败隔离），compute_series 本身的计算语义由 test_indicator_compute.py 覆盖。
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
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


def _event_time(day: int) -> datetime:
    return datetime(2026, 8, day, tzinfo=timezone.utc)


def _parse_ot(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _cutoff_fetch_bars(all_bars: list[dict[str, str]]):
    """按 ``up_to`` 截止的 fetch_bars 替身：未来 bar 不进入窗口。"""

    def fetch(conn, instrument_id, interval, limit, *, up_to=None):
        selected = [
            b
            for b in all_bars
            if up_to is None or _parse_ot(b["open_time"]) <= up_to
        ]
        return selected[-limit:]

    return fetch


def _sma_indicators() -> dict[int, list[dict[str, Any]]]:
    return {
        7: [
            {
                "name": "My SMA",
                "source_text": SMA_SOURCE,
                "series": [{"key": "sma"}],
                "params_schema": [{"key": "n", "type": "int", "default": 3}],
            }
        ]
    }


# 回放/补处理事件时，策略只能看到事件时点及之前的 K 线（禁止未来指标）。
SMA_STRATEGY = '''
def on_bar(ctx):
    pts = ctx["indicator"]("My SMA")
    return {
        "side": "BUY",
        "strength": "0.5",
        "sma": pts[-1]["values"]["sma"],
        "bar_open_time": ctx["bar"]["open_time"],
    }
'''


@pytest.fixture(autouse=True)
def _clear_cache():
    clear_module_cache()
    yield
    clear_module_cache()


class _Recorder:
    def __init__(self) -> None:
        self.signals: list[dict[str, Any]] = []
        self.errors: dict[int, str] = {}
        # 按策略评估事实：(strategy_id, instrument_id, interval, aware datetime open_time, result)
        self.evaluations: list[tuple[int, str, str, datetime, str]] = []
        self.compute_calls = 0


@pytest.fixture
def recorder():
    return _Recorder()


def _patch_db(
    monkeypatch,
    recorder,
    strategies,
    indicators_by_user,
    bars,
    fetch_bars=None,
    statuses_by_user=None,
):
    """Patch every db.* call handle_candle makes; conn is a dummy object."""
    monkeypatch.setattr(
        db,
        "fetch_bars",
        fetch_bars if fetch_bars is not None else (lambda conn, *a, **k: bars),
    )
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

    def fake_fetch_statuses(conn, user_id):
        if statuses_by_user is not None:
            return statuses_by_user.get(user_id, {})
        return {
            row["name"]: {"status": "ACTIVE", "last_error": None}
            for row in indicators_by_user.get(user_id, [])
        }

    monkeypatch.setattr(db, "fetch_indicator_statuses", fake_fetch_statuses)
    monkeypatch.setattr(
        db,
        "insert_signals",
        lambda conn, rows: (recorder.signals.extend(rows), len(rows))[1],
    )
    monkeypatch.setattr(db, "notify_signal_created", lambda conn, payloads: None)
    monkeypatch.setattr(db, "clear_error", lambda conn, sid: None)
    monkeypatch.setattr(
        db,
        "record_strategy_evaluation",
        lambda conn, sid, instrument_id, interval, open_time, result: recorder.evaluations.append(
            (int(sid), instrument_id, interval, open_time, result)
        ),
    )
    # 区域快照落库（B06-B16）不在本测试范围内；dummy conn 不支持 cursor。
    monkeypatch.setattr(db, "upsert_zones", lambda conn, rows: len(rows))
    monkeypatch.setattr(db, "expire_stale_zones", lambda conn, *a, **k: 0)

    def fake_bump_error(conn, sid, message):
        recorder.errors[sid] = message
        return False

    monkeypatch.setattr(db, "bump_error", fake_bump_error)
    monkeypatch.setattr(db, "notify_strategy_changed", lambda conn, sid, status: None)


def _run(
    monkeypatch,
    recorder,
    strategies,
    indicators_by_user,
    bars=None,
    statuses_by_user=None,
):
    bars = bars if bars is not None else _bars()
    _patch_db(
        monkeypatch,
        recorder,
        strategies,
        indicators_by_user,
        bars,
        statuses_by_user=statuses_by_user,
    )
    return handle_candle(
        object(),
        StrategyRegistry(),
        "BINANCE:SPOT:BTCUSDT",
        "1h",
        bars[-1]["open_time"],
    )


def _run_event(
    monkeypatch,
    recorder,
    event_day: int,
    *,
    db_bars: list[dict[str, str]],
    strategies: list[dict[str, Any]] | None = None,
    indicators_by_user: dict[int, list[dict[str, Any]]] | None = None,
):
    """以库中已有 ``db_bars`` 回放第 ``event_day`` 根事件（允许库中含未来 bar）。"""
    strategies = (
        strategies
        if strategies is not None
        else [{"strategy_id": 1, "user_id": 7, "source_text": SMA_STRATEGY}]
    )
    indicators_by_user = (
        indicators_by_user if indicators_by_user is not None else _sma_indicators()
    )
    _patch_db(
        monkeypatch,
        recorder,
        strategies,
        indicators_by_user,
        db_bars,
        fetch_bars=_cutoff_fetch_bars(db_bars),
    )
    return handle_candle(
        object(),
        StrategyRegistry(),
        "BINANCE:SPOT:BTCUSDT",
        "1h",
        _event_time(event_day),
    )


def test_lookahead_event_time_excludes_future_bars_in_indicator(monkeypatch, recorder):
    """事件时点为第 3 根：库中第 4、5 根不得进入指标与 ctx["bar"]。"""
    _run_event(monkeypatch, recorder, 3, db_bars=_bars())

    assert recorder.errors == {}
    assert len(recorder.signals) == 1
    payload = recorder.signals[0]["payload"]
    # 收盘 10、11、12 → 3 期 SMA 尾点 11（若读到未来则是 13）
    assert float(payload["sma"]) == 11.0
    assert payload["bar_open_time"] == "2026-08-03T00:00:00Z"


def test_lookahead_event_time_last_bar_sma_unchanged(monkeypatch, recorder):
    """同一库回放第 5 根：SMA 尾点为事件时点的 13。"""
    _run_event(monkeypatch, recorder, 5, db_bars=_bars())

    assert recorder.errors == {}
    assert len(recorder.signals) == 1
    assert float(recorder.signals[0]["payload"]["sma"]) == 13.0


def test_lookahead_catch_up_event_time_agrees_with_replay(monkeypatch, recorder):
    """先补第 3 根再补第 5 根，与只回放第 5 根，第 5 根事件 SMA 一致。"""
    all_bars = _bars()
    reg = StrategyRegistry()

    # 顺序补发：3 → 5（同一库，库里始终有全部 5 根）
    sequential = _Recorder()
    _patch_db(
        monkeypatch,
        sequential,
        [{"strategy_id": 1, "user_id": 7, "source_text": SMA_STRATEGY}],
        _sma_indicators(),
        all_bars,
        fetch_bars=_cutoff_fetch_bars(all_bars),
    )
    for day in (3, 5):
        handle_candle(
            object(), reg, "BINANCE:SPOT:BTCUSDT", "1h", _event_time(day)
        )
    assert sequential.errors == {}
    assert [float(s["payload"]["sma"]) for s in sequential.signals] == [11.0, 13.0]

    # 单独回放第 5 根（新的事件时序语义下，同一策略/标的/周期的同一事件属于
    # 重复通知；要单看第 5 根的事件时点计算，需先清掉上一段回放的活状态）
    clear_module_cache()
    only_fifth = _Recorder()
    _patch_db(
        monkeypatch,
        only_fifth,
        [{"strategy_id": 1, "user_id": 7, "source_text": SMA_STRATEGY}],
        _sma_indicators(),
        all_bars,
        fetch_bars=_cutoff_fetch_bars(all_bars),
    )
    handle_candle(
        object(), reg, "BINANCE:SPOT:BTCUSDT", "1h", _event_time(5)
    )
    assert only_fifth.errors == {}
    assert [float(s["payload"]["sma"]) for s in only_fifth.signals] == [13.0]


class _FakeCursor:
    """按 SQL 是否含 open_time 截止条件过滤内存 bar 表，并记录 SQL/参数。"""

    def __init__(self, rows: list[dict[str, Any]], calls: list[tuple[str, tuple]]):
        self._rows = rows
        self._calls = calls
        self._result: list[dict[str, Any]] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql: str, params: tuple):
        self._calls.append((sql, params))
        rows = list(self._rows)
        if "open_time <= %s" in sql:
            cutoff = params[2]
            rows = [r for r in rows if r["open_time"] <= cutoff]
        rows.sort(key=lambda r: (r["open_time"], r["as_of"]), reverse=True)
        limit = params[-1]
        self._result = rows[:limit]

    def fetchall(self):
        return self._result


class _FakeConn:
    def __init__(self, rows: list[dict[str, Any]], calls: list[tuple[str, tuple]]):
        self._rows = rows
        self._calls = calls

    def cursor(self):
        return _FakeCursor(self._rows, self._calls)


def test_fetch_bars_cutoff_sql_excludes_future_rows():
    """真实 db.fetch_bars：传入 up_to 时 SQL 带 open_time <= 截止，未来行不返回。"""
    rows = [
        {
            "open_time": _event_time(day),
            "open": Decimal("10"),
            "high": Decimal("11"),
            "low": Decimal("9"),
            "close": Decimal(10 + i),
            "volume": Decimal("1"),
            "as_of": _event_time(day),
        }
        for i, day in enumerate(range(1, 6))
    ]
    calls: list[tuple[str, tuple]] = []
    conn = _FakeConn(rows, calls)

    got = db.fetch_bars(conn, "I", "1h", 10, up_to=_event_time(3))

    assert "open_time <= %s" in calls[0][0]
    assert [_parse_ot(b["open_time"]).day for b in got] == [1, 2, 3]
    assert [b["close"] for b in got] == ["10", "11", "12"]

    # 不传 up_to 保持既有三参语义：返回全部（旧调用方兼容）
    calls.clear()
    got_all = db.fetch_bars(conn, "I", "1h", 10)
    assert "open_time <= %s" not in calls[0][0]
    assert [_parse_ot(b["open_time"]).day for b in got_all] == [1, 2, 3, 4, 5]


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
        calls.append(("n=%s" % params.get("n"), dict(params), len(bars)))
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
    # 事件级 memo：只统计完整事件窗口（5 根）的调用；更短前缀是首次重建的预热步，
    # 每步指标只能看见该步之前的 bar，按设计单独计算。
    event_calls = [c for c in calls if c[2] == 5]
    assert event_calls.count(("n=3", {"n": 3}, 5)) == 1
    assert event_calls.count(("n=2", {"n": 2}, 5)) == 1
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


def test_unknown_indicator_error_names_status_and_event(monkeypatch, recorder):
    """指标被改名/删除：错误文本含指标名、不存在说明与收盘事件上下文。"""
    bad = (
        "def on_bar(ctx):\n"
        "    ctx['indicator']('Nope')\n"
        "    return {'side': 'BUY', 'strength': '1'}\n"
    )
    _run(
        monkeypatch,
        recorder,
        strategies=[{"strategy_id": 2, "user_id": 7, "source_text": bad}],
        indicators_by_user={
            7: [{"name": "My SMA", "source_text": SMA_SOURCE, "series": [{"key": "sma"}], "params_schema": []}]
        },
        statuses_by_user={7: {"My SMA": {"status": "ACTIVE", "last_error": None}}},
    )
    message = recorder.errors[2]
    assert "指标「Nope」不存在（已删除或已改名）" in message
    assert "收盘事件" in message
    assert "当前有效指标 1 个" in message


def test_error_indicator_status_reported_with_last_error(monkeypatch, recorder):
    """指标 status=ERROR：错误文本含 ERROR 状态与 last_error 摘要。"""
    bad = (
        "def on_bar(ctx):\n"
        "    ctx['indicator']('Broken')\n"
        "    return {'side': 'BUY', 'strength': '1'}\n"
    )
    _run(
        monkeypatch,
        recorder,
        strategies=[{"strategy_id": 2, "user_id": 7, "source_text": bad}],
        indicators_by_user={7: []},
        statuses_by_user={
            7: {
                "Broken": {
                    "status": "ERROR",
                    "last_error": "SyntaxError: boom",
                }
            }
        },
    )
    message = recorder.errors[2]
    assert "策略引用的指标「Broken」状态为 ERROR，不可用" in message
    assert "指标错误：SyntaxError: boom" in message
    assert "收盘事件" in message


def test_indicator_reference_error_is_keyerror_subclass():
    from tradepulse_runtime.strategy_runner.engine import IndicatorReferenceError

    exc = IndicatorReferenceError("Nope", 2)
    assert isinstance(exc, KeyError)
    assert str(exc) == "策略引用的指标「Nope」不可用；当前有效指标 2 个"
    assert exc.describe(None) == "策略引用的指标「Nope」不可用；当前有效指标 2 个"
    assert (
        exc.describe({"Nope": {"status": "DRAFT", "last_error": None}})
        == "策略引用的指标「Nope」状态为 DRAFT，不可用；当前有效指标 2 个"
    )
