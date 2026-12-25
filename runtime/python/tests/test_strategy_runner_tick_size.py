"""tick_size → ctx 回归测试（无 DB）。

线上缺陷：handle_candle 读取 tick_size 时调用了 engine.py 里未定义也未导入的
``_dec_str``，导致只要合约回填了 tick_size，每根 K 线都在装配 ctx 前抛 NameError，
所有策略停止产生信号。这里把 DB 访问全部 monkeypatch，仅验证 tick_size 进入 ctx
的形状（十进制串、非科学计数法、None 透传、非 Decimal 走 str()）。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from tradepulse_runtime.strategy_runner import db
from tradepulse_runtime.strategy_runner.engine import handle_candle
from tradepulse_runtime.strategy_runner.executor import clear_module_cache
from tradepulse_runtime.strategy_runner.registry import StrategyRegistry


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


@pytest.fixture
def recorder():
    return _Recorder()


def _patch_db(monkeypatch, recorder, bars, tick_size):
    """Patch every db.* call handle_candle makes; conn is a dummy object."""
    monkeypatch.setattr(db, "fetch_bars", lambda conn, *a, **k: bars)
    monkeypatch.setattr(
        db, "fetch_instrument_tick_size", lambda conn, *a, **k: tick_size
    )
    monkeypatch.setattr(
        db,
        "fetch_active_strategies",
        lambda conn, *a, **k: [
            {
                "strategy_id": 1,
                "user_id": 7,
                "source_text": (
                    "def on_bar(ctx):\n"
                    "    return {\n"
                    "        'side': 'BUY',\n"
                    "        'strength': '1',\n"
                    "        'tick_size': ctx['tick_size'],\n"
                    "        'tickSize': ctx['tickSize'],\n"
                    "    }\n"
                ),
                "subscription_id": None,
                "subscription_public_id": None,
            }
        ],
    )
    monkeypatch.setattr(db, "fetch_active_indicator_sources", lambda conn, *a, **k: [])
    monkeypatch.setattr(
        db,
        "insert_signals",
        lambda conn, rows: (recorder.signals.extend(rows), len(rows))[1],
    )
    monkeypatch.setattr(db, "notify_signal_created", lambda conn, payloads: None)
    monkeypatch.setattr(db, "clear_error", lambda conn, sid: None)
    monkeypatch.setattr(db, "record_strategy_evaluation", lambda conn, *a, **k: None)
    monkeypatch.setattr(db, "upsert_zones", lambda conn, rows: len(rows))
    monkeypatch.setattr(db, "expire_stale_zones", lambda conn, *a, **k: 0)

    def fake_bump_error(conn, sid, message):
        recorder.errors[sid] = message
        return False

    monkeypatch.setattr(db, "bump_error", fake_bump_error)
    monkeypatch.setattr(db, "notify_strategy_changed", lambda conn, sid, status: None)


def _run(monkeypatch, recorder, tick_size, bars=None):
    bars = bars if bars is not None else _bars()
    _patch_db(monkeypatch, recorder, bars, tick_size)
    return handle_candle(
        object(),
        StrategyRegistry(),
        "BINANCE:SPOT:BTCUSDT",
        "1h",
        bars[-1]["open_time"],
    )


def test_decimal_tick_size_reaches_ctx_as_decimal_string(monkeypatch, recorder):
    """Decimal("0.10") → ctx 两个键都是 "0.1"，正常产生 1 条信号且无策略错误。"""
    count = _run(monkeypatch, recorder, Decimal("0.10"))

    assert count == 1
    assert recorder.errors == {}
    assert len(recorder.signals) == 1
    payload = recorder.signals[0]["payload"]
    assert payload["tick_size"] == "0.1"
    assert payload["tickSize"] == "0.1"


def test_scientific_decimal_tick_size_is_plain_string(monkeypatch, recorder):
    """Decimal("1E-8") → "0.00000001"，不能退化成科学计数法。"""
    _run(monkeypatch, recorder, Decimal("1E-8"))

    assert recorder.errors == {}
    assert len(recorder.signals) == 1
    payload = recorder.signals[0]["payload"]
    assert payload["tick_size"] == "0.00000001"
    assert payload["tickSize"] == "0.00000001"


def test_none_tick_size_stays_none(monkeypatch, recorder):
    """未回填（None）→ ctx 两个键都保持 None。"""
    _run(monkeypatch, recorder, None)

    assert recorder.errors == {}
    assert len(recorder.signals) == 1
    payload = recorder.signals[0]["payload"]
    assert payload["tick_size"] is None
    assert payload["tickSize"] is None


def test_non_decimal_tick_size_falls_back_to_str(monkeypatch, recorder):
    """非 Decimal 值（例如驱动返回字符串）→ ctx 里为 str(value)。"""
    _run(monkeypatch, recorder, "0.5")

    assert recorder.errors == {}
    assert len(recorder.signals) == 1
    payload = recorder.signals[0]["payload"]
    assert payload["tick_size"] == "0.5"
    assert payload["tickSize"] == "0.5"
