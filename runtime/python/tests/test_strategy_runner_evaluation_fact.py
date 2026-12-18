"""按策略评估事实（strategy_evaluations）写入路径与触发条件（无 DB）。

F-14：策略恢复 ACTIVE 后到下一根 K 线收盘前，诊断必须依据按策略的评估事实区分
「已评估」与「尚未评估」。这里验证：
- ACTIVE 策略成功评估（产生信号或 FLAT/None）后记录评估事实与结果 SUCCESS；
- on_bar 报错（该 K 线已被该策略处理并报错）后同样记录评估事实与结果 ERROR；
- 非 ACTIVE（fetch_active_strategies 返回空）不写任何评估事实；
- 同一根重放以最近一次结果为准，乱序旧 K 线不覆盖更新 K 线（SQL 条件与参数）；
- ``db.record_strategy_evaluation`` 的 SQL/参数/commit 与非法结果拒绝；
- 评估事实写入失败为 best-effort，不影响评估/信号主路径。
"""

from __future__ import annotations

import logging
import runpy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from tradepulse_runtime.strategy_runner import db
from tradepulse_runtime.strategy_runner.engine import handle_candle
from tradepulse_runtime.strategy_runner.executor import clear_module_cache
from tradepulse_runtime.strategy_runner.registry import StrategyRegistry

_FIXTURE = runpy.run_path(
    str(Path(__file__).with_name("test_strategy_runner_indicator_ctx.py"))
)
_Recorder = _FIXTURE["_Recorder"]
_bars = _FIXTURE["_bars"]
_cutoff_fetch_bars = _FIXTURE["_cutoff_fetch_bars"]
_event_time = _FIXTURE["_event_time"]
_patch_db = _FIXTURE["_patch_db"]
_sma_indicators = _FIXTURE["_sma_indicators"]

INSTRUMENT = "BINANCE:SPOT:BTCUSDT"
INTERVAL = "1h"

SIGNAL_SOURCE = (
    "def on_bar(ctx):\n"
    "    return {'side': 'BUY', 'strength': '1'}\n"
)
FLAT_SOURCE = "def on_bar(ctx):\n    return None\n"
ERROR_SOURCE = (
    "def on_bar(ctx):\n"
    "    raise RuntimeError('on_bar boom')\n"
)


@pytest.fixture(autouse=True)
def _clear_cache():
    clear_module_cache()
    yield
    clear_module_cache()


def _run(
    monkeypatch,
    recorder,
    strategies: list[dict[str, Any]],
    *,
    event_day: int = 5,
    bars: list[dict[str, str]] | None = None,
    indicators_by_user: dict[int, list[dict[str, Any]]] | None = None,
    conn: Any | None = None,
    record_evaluation: Any | None = None,
):
    all_bars = bars if bars is not None else _bars()
    _patch_db(
        monkeypatch,
        recorder,
        strategies,
        _sma_indicators() if indicators_by_user is None else indicators_by_user,
        all_bars,
        fetch_bars=_cutoff_fetch_bars(all_bars),
    )
    if record_evaluation is not None:
        monkeypatch.setattr(db, "record_strategy_evaluation", record_evaluation)
    return handle_candle(
        object() if conn is None else conn,
        StrategyRegistry(),
        INSTRUMENT,
        INTERVAL,
        _event_time(event_day),
    )


def test_active_strategy_signal_records_evaluation_fact(monkeypatch):
    """ACTIVE 策略成功评估并产生信号后，记录该策略的事件 K 线评估事实。"""
    recorder = _Recorder()
    strategies = [{"strategy_id": 1, "user_id": 7, "source_text": SIGNAL_SOURCE}]

    count = _run(monkeypatch, recorder, strategies, event_day=5)

    assert count == 1
    assert recorder.errors == {}
    assert recorder.evaluations == [(1, INSTRUMENT, INTERVAL, _event_time(5), "SUCCESS")]


def test_active_strategy_flat_records_evaluation_fact(monkeypatch):
    """ACTIVE 策略成功评估但 FLAT（out is None）也记录评估事实。"""
    recorder = _Recorder()
    strategies = [{"strategy_id": 2, "user_id": 7, "source_text": FLAT_SOURCE}]

    count = _run(monkeypatch, recorder, strategies, event_day=4)

    assert count == 0
    assert recorder.errors == {}
    assert recorder.evaluations == [(2, INSTRUMENT, INTERVAL, _event_time(4), "SUCCESS")]


def test_active_strategy_error_records_evaluation_fact(monkeypatch):
    """on_bar 报错（已处理该 K 线并报错）后同样记录评估事实。"""
    recorder = _Recorder()
    strategies = [{"strategy_id": 3, "user_id": 7, "source_text": ERROR_SOURCE}]

    count = _run(monkeypatch, recorder, strategies, event_day=5)

    assert count == 0
    assert 3 in recorder.errors
    assert "on_bar boom" in recorder.errors[3]
    assert recorder.evaluations == [(3, INSTRUMENT, INTERVAL, _event_time(5), "ERROR")]


def test_non_active_strategy_records_no_evaluation_fact(monkeypatch):
    """非 ACTIVE 期间（fetch_active_strategies 返回空）不写评估事实，返回 0。"""
    recorder = _Recorder()

    count = _run(monkeypatch, recorder, [], event_day=5)

    assert count == 0
    assert recorder.errors == {}
    assert recorder.signals == []
    assert recorder.evaluations == []


def test_multiple_strategies_record_isolated_evaluation_facts(monkeypatch):
    """同一标的/周期多个策略只记录各自真正评估过的事实。"""
    recorder = _Recorder()
    strategies = [
        {"strategy_id": 11, "user_id": 7, "source_text": SIGNAL_SOURCE},
        {"strategy_id": 12, "user_id": 7, "source_text": ERROR_SOURCE},
    ]

    count = _run(monkeypatch, recorder, strategies, event_day=5)

    assert count == 1
    assert sorted(recorder.evaluations) == [
        (11, INSTRUMENT, INTERVAL, _event_time(5), "SUCCESS"),
        (12, INSTRUMENT, INTERVAL, _event_time(5), "ERROR"),
    ]


def test_evaluation_fact_failure_is_best_effort(monkeypatch, caplog):
    """评估事实写入失败只告警并回滚，不影响策略评估与信号产物。"""
    recorder = _Recorder()
    strategies = [{"strategy_id": 1, "user_id": 7, "source_text": SIGNAL_SOURCE}]

    class _Conn:
        def __init__(self) -> None:
            self.rollbacks = 0

        def rollback(self) -> None:
            self.rollbacks += 1

    conn = _Conn()

    def failing_record(*args, **kwargs):
        raise ConnectionError("simulated evaluation fact failure")

    with caplog.at_level(logging.WARNING, logger="strategy_runner"):
        count = _run(
            monkeypatch,
            recorder,
            strategies,
            event_day=5,
            conn=conn,
            record_evaluation=failing_record,
        )

    assert count == 1
    assert recorder.errors == {}
    assert len(recorder.signals) == 1
    assert conn.rollbacks == 1
    assert "record_strategy_evaluation failed" in caplog.text


def test_record_strategy_evaluation_sql_params_and_commit():
    """db.record_strategy_evaluation: 单条 monotonic upsert，含结果列、参数与 commit 正确。"""
    calls: list[tuple[str, tuple[Any, ...]]] = []

    class _Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql: str, params: tuple[Any, ...]) -> None:
            calls.append((sql, params))

    class _Conn:
        committed = False

        def cursor(self):
            return _Cursor()

        def commit(self) -> None:
            self.committed = True

    conn = _Conn()
    open_time = datetime(2026, 12, 18, 7, 5, tzinfo=timezone.utc)
    db.record_strategy_evaluation(
        conn, 74, "BINANCE:SPOT:PIR3YUN2USDT", "5m", open_time, "SUCCESS"
    )

    assert conn.committed
    assert len(calls) == 1
    sql, params = calls[0]
    assert "INSERT INTO strategy_evaluations" in sql
    assert (
        "strategy_id, instrument_id, interval, last_bar_open_time, last_result, last_evaluated_at"
        in sql
    )
    assert "ON CONFLICT (strategy_id, instrument_id, interval) DO UPDATE SET" in sql
    assert "GREATEST(" in sql
    assert "last_result = CASE" in sql
    assert "last_evaluated_at = CASE" in sql
    assert params == (74, "BINANCE:SPOT:PIR3YUN2USDT", "5m", open_time, "SUCCESS")


def test_record_strategy_evaluation_error_result_params_and_commit():
    """db.record_strategy_evaluation: 报错结果 ERROR 原样写入参数并 commit。"""
    calls: list[tuple[str, tuple[Any, ...]]] = []

    class _Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql: str, params: tuple[Any, ...]) -> None:
            calls.append((sql, params))

    class _Conn:
        committed = False

        def cursor(self):
            return _Cursor()

        def commit(self) -> None:
            self.committed = True

    conn = _Conn()
    open_time = datetime(2026, 12, 18, 7, 5, tzinfo=timezone.utc)
    db.record_strategy_evaluation(
        conn, 74, "BINANCE:SPOT:PIR3YUN2USDT", "5m", open_time, "ERROR"
    )

    assert conn.committed
    assert calls[0][1] == (74, "BINANCE:SPOT:PIR3YUN2USDT", "5m", open_time, "ERROR")


def test_monotonic_upsert_keeps_newer_bar_and_last_same_bar_result():
    """SQL 语义断言：更新 K 线重置结果，同一根重放取最近结果，旧 K 线不回写结果。"""
    calls: list[tuple[str, tuple[Any, ...]]] = []

    class _Cursor:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql: str, params: tuple[Any, ...]) -> None:
            calls.append((sql, params))

    class _Conn:
        def cursor(self):
            return _Cursor()

        def commit(self) -> None:
            pass

    open_time = datetime(2026, 12, 18, 7, 5, tzinfo=timezone.utc)
    db.record_strategy_evaluation(
        _Conn(), 74, "BINANCE:SPOT:PIR3YUN2USDT", "5m", open_time, "ERROR"
    )
    # 同一根重放：参数携带最近一次结果，供 SQL 的 >= 条件覆盖旧结果。
    db.record_strategy_evaluation(
        _Conn(), 74, "BINANCE:SPOT:PIR3YUN2USDT", "5m", open_time, "SUCCESS"
    )

    assert [params[-1] for _, params in calls] == ["ERROR", "SUCCESS"]
    sql = calls[0][0]
    result_case = (
        "last_result = CASE\n"
        "                    WHEN EXCLUDED.last_bar_open_time >= "
        "strategy_evaluations.last_bar_open_time\n"
        "                    THEN EXCLUDED.last_result\n"
        "                    ELSE strategy_evaluations.last_result\n"
        "                END"
    )
    assert result_case in sql
    assert "last_bar_open_time = GREATEST(" in sql
    assert "WHEN EXCLUDED.last_bar_open_time >= strategy_evaluations.last_bar_open_time" in sql
    assert "THEN now()" in sql


def test_record_strategy_evaluation_rejects_invalid_result():
    """非法结果在访问数据库前拒绝，避免写入未知语义。"""

    class _Conn:
        def cursor(self):
            raise AssertionError("cursor must not be called for invalid result")

    with pytest.raises(ValueError, match="unsupported strategy evaluation result"):
        db.record_strategy_evaluation(
            _Conn(), 74, "BINANCE:SPOT:PIR3YUN2USDT", "5m",
            datetime(2026, 12, 18, 7, 5, tzinfo=timezone.utc), "WHAT",
        )
