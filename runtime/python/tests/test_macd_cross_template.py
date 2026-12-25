"""MACD 金叉买 / 死叉卖策略模板的 runner 级验证（R37-2 / F-102）。

模板真源只保留在 ``apps/web/src/features/strategies/sampleSource.ts`` 的
``MACD_CROSS_TEMPLATE`` 常量；本测试直接从该文件提取源码，避免 Python 侧另抄
一份导致与 web 新建入口漂移。所有 DB 访问均 monkeypatch，计算路径与正式策略
运行器一致（handle_candle + make_indicator_fn + compute_series）。
"""

from __future__ import annotations

import ast
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from tradepulse_runtime.strategy_runner import db
from tradepulse_runtime.strategy_runner.engine import (
    IndicatorReferenceError,
    handle_candle,
    make_indicator_fn,
)
from tradepulse_runtime.strategy_runner.executor import clear_module_cache
from tradepulse_runtime.strategy_runner.registry import StrategyRegistry

INSTRUMENT = "BINANCE:SWAP:ETH-USDT"
INTERVAL = "5m"
BASE_TIME = datetime(2026, 12, 1, tzinfo=timezone.utc)
BAR_STEP = timedelta(minutes=5)
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
INDICATOR_NAME = "MACD 副本"
SAMPLE_SOURCE_PATH = (
    Path(__file__).resolve().parents[3]
    / "apps"
    / "web"
    / "src"
    / "features"
    / "strategies"
    / "sampleSource.ts"
)

# 与内置 MACD 模板（BuiltinIndicatorTemplates.java:166-170）同公式、同默认参数 12/26/9。
# 测试夹具直接复用该源码；params_schema 默认值由指标行提供（与 DB 行同形）。
MACD_SOURCE = '''
META = {
    "overlay": False,
    "warmup": 250,
    "params": [
        {"key": "fast", "type": "int", "default": 12, "min": 2, "max": 500},
        {"key": "slow", "type": "int", "default": 26, "min": 2, "max": 500},
        {"key": "signal", "type": "int", "default": 9, "min": 2, "max": 500},
    ],
    "series": [
        {"key": "dif", "type": "line", "color": "#b46a46"},
        {"key": "dea", "type": "line", "color": "#c88735"},
        {"key": "hist", "type": "histogram", "color": "#4d8f5a"},
    ],
}

def _ema(values, n):
    out = [None] * len(values)
    if len(values) < n:
        return out
    total = 0.0
    for i in range(n):
        total += values[i]
    prev = total / n
    out[n - 1] = prev
    alpha = 2.0 / (n + 1)
    for i in range(n, len(values)):
        prev = prev + (values[i] - prev) * alpha
        out[i] = prev
    return out

def compute(ctx):
    bars = ctx["bars"]
    p = ctx["params"]
    closes = [float(b["close"]) for b in bars]
    ema_fast = _ema(closes, int(p["fast"]))
    ema_slow = _ema(closes, int(p["slow"]))
    signal = int(p["signal"])
    dif = []
    for i in range(len(closes)):
        if ema_slow[i] is not None:
            dif.append(ema_fast[i] - ema_slow[i])
    dea = _ema(dif, signal)
    out = []
    for i in range(len(dea)):
        if dea[i] is None:
            continue
        bar_index = i + int(p["slow"]) - 1
        out.append({
            "openTime": bars[bar_index]["openTime"],
            "values": {"dif": dif[i], "dea": dea[i], "hist": dif[i] - dea[i]},
        })
    return out
'''

PARAMS_PROBE_SOURCE = '''
def on_bar(ctx):
    default_pts = ctx["indicator"]("MACD 副本")
    explicit_pts = ctx["indicator"](
        "MACD 副本", {"fast": 12, "slow": 26, "signal": 9}
    )
    if not default_pts:
        return {"side": "FLAT"}
    default_last = default_pts[-1]
    explicit_last = explicit_pts[-1]
    return {
        "side": "BUY",
        "strength": "0.5",
        "default_values": default_last["values"],
        "explicit_values": explicit_last["values"],
        "default_len": len(default_pts),
        "explicit_len": len(explicit_pts),
        "default_last_open_time": default_last["openTime"],
        "explicit_last_open_time": explicit_last["openTime"],
    }
'''

LOOKAHEAD_PROBE_SOURCE = '''
def on_bar(ctx):
    pts = ctx["indicator"]("MACD 副本")
    last = pts[-1] if pts else None
    return {
        "side": "BUY",
        "strength": "0.5",
        "bar_open_time": ctx["bar"]["open_time"],
        "bar_close": ctx["bar"]["close"],
        "last_point_open_time": last["openTime"] if last else None,
        "dif": last["values"]["dif"] if last else None,
        "dea": last["values"]["dea"] if last else None,
    }
'''


def _macd_template() -> str:
    """从 web 模板真源提取 MACD_CROSS_TEMPLATE，并自检关键标记。"""
    text = SAMPLE_SOURCE_PATH.read_text(encoding="utf-8")
    match = re.search(r"export const MACD_CROSS_TEMPLATE = `(.*?)`;", text, re.S)
    assert match is not None, f"MACD_CROSS_TEMPLATE not found in {SAMPLE_SOURCE_PATH}"
    template = match.group(1)
    assert "def on_bar" in template, "extracted template must define on_bar"
    assert 'ctx["indicator"]' in template, "extracted template must use ctx['indicator']"
    assert f'ctx["indicator"]("{INDICATOR_NAME}")' in template
    assert "macd_golden_cross" in template and "macd_dead_cross" in template
    return template


def _macd_indicator(name: str = INDICATOR_NAME) -> dict[str, Any]:
    return {
        "name": name,
        "source_text": MACD_SOURCE,
        "series": [{"key": "dif"}, {"key": "dea"}, {"key": "hist"}],
        "params_schema": [
            {"key": "fast", "type": "int", "default": MACD_FAST},
            {"key": "slow", "type": "int", "default": MACD_SLOW},
            {"key": "signal", "type": "int", "default": MACD_SIGNAL},
        ],
    }


def _bar_open_time(index: int) -> str:
    return (BASE_TIME + BAR_STEP * index).isoformat().replace("+00:00", "Z")


def _event_time(index: int) -> datetime:
    return BASE_TIME + BAR_STEP * index


def _parse_open_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _price_series(count: int = 360, warmup: int = 250, period: int = 40, amplitude: float = 100.0) -> list[float]:
    """250 根 3000 平台预热 + 110 根周期 40/振幅 100 的正弦波（5m）。"""
    closes = [3000.0] * warmup
    for i in range(count - warmup):
        closes.append(3000.0 + amplitude * math.sin(2.0 * math.pi * i / period))
    return closes


def _full_bars() -> list[dict[str, str]]:
    closes = _price_series()
    return [
        {
            "open_time": _bar_open_time(i),
            "open": str(close),
            "high": str(close + 5.0),
            "low": str(close - 5.0),
            "close": str(close),
            "volume": "1",
        }
        for i, close in enumerate(closes)
    ]


def _ema(values: list[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if len(values) < n:
        return out
    total = 0.0
    for i in range(n):
        total += values[i]
    prev = total / n
    out[n - 1] = prev
    alpha = 2.0 / (n + 1)
    for i in range(n, len(values)):
        prev = prev + (values[i] - prev) * alpha
        out[i] = prev
    return out


def _offline_macd_points(
    closes: list[float],
    fast: int = MACD_FAST,
    slow: int = MACD_SLOW,
    signal: int = MACD_SIGNAL,
) -> dict[int, dict[str, float]]:
    """独立复算 MACD（与内置公式一致），key 为 bar 下标（从 0 开始）。"""
    ema_fast = _ema(closes, fast)
    ema_slow = _ema(closes, slow)
    dif = [ema_fast[i] - ema_slow[i] for i in range(len(closes)) if ema_slow[i] is not None]
    dea = _ema(dif, signal)
    points: dict[int, dict[str, float]] = {}
    for i in range(len(dea)):
        if dea[i] is None:
            continue
        bar_index = i + slow - 1
        points[bar_index] = {"dif": dif[i], "dea": dea[i], "hist": dif[i] - dea[i]}
    return points


def _expected_crosses(bars: list[dict[str, str]]) -> list[tuple[int, str, str]]:
    """按模板同一规则（相邻两个指示器点）离线得到交叉事件列表。"""
    closes = [float(b["close"]) for b in bars]
    points = _offline_macd_points(closes)
    ordered = sorted(points.items())
    crosses: list[tuple[int, str, str]] = []
    for k in range(1, len(ordered)):
        prev_index, prev = ordered[k - 1]
        cur_index, cur = ordered[k]
        assert cur_index == prev_index + 1  # 点序列自 slow+signal 起逐根连续
        if prev["dif"] <= prev["dea"] and cur["dif"] > cur["dea"]:
            crosses.append((cur_index, "BUY", "macd_golden_cross"))
        elif prev["dif"] >= prev["dea"] and cur["dif"] < cur["dea"]:
            crosses.append((cur_index, "SELL", "macd_dead_cross"))
    return crosses


def _cutoff_fetch_bars(all_bars: list[dict[str, str]]):
    """按 up_to 截止的 fetch_bars 替身：与真实 db.fetch_bars 的窗口语义一致。"""

    def fetch(conn, instrument_id, interval, limit, *, up_to=None):
        selected = [
            b for b in all_bars if up_to is None or _parse_open_time(b["open_time"]) <= up_to
        ]
        return selected[-limit:]

    return fetch


class _Recorder:
    def __init__(self) -> None:
        self.signals: list[dict[str, Any]] = []
        self.errors: dict[int, str] = {}
        self.evaluations: list[tuple[int, str, str, datetime, str]] = []


@pytest.fixture(autouse=True)
def _clear_cache():
    clear_module_cache()
    yield
    clear_module_cache()


def _patch_db(
    monkeypatch,
    recorder: _Recorder,
    strategies: list[dict[str, Any]],
    indicators_by_user: dict[int, list[dict[str, Any]]],
    bars: list[dict[str, str]],
    *,
    fetch_bars=None,
    statuses_by_user: dict[int, dict[str, dict[str, Any]]] | None = None,
) -> None:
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
    monkeypatch.setattr(db, "upsert_zones", lambda conn, rows: len(rows))
    monkeypatch.setattr(db, "expire_stale_zones", lambda conn, *a, **k: 0)

    def fake_bump_error(conn, sid, message):
        recorder.errors[int(sid)] = message
        return False

    monkeypatch.setattr(db, "bump_error", fake_bump_error)
    monkeypatch.setattr(db, "notify_strategy_changed", lambda conn, sid, status: None)


def _signal_signature(signals: list[dict[str, Any]]) -> list[tuple[int, str, str]]:
    observed: list[tuple[int, str, str]] = []
    for row in signals:
        offset = row["bar_time"] - BASE_TIME
        index = int(offset.total_seconds() // BAR_STEP.total_seconds())
        observed.append((index, str(row["side"]), str(row["payload"].get("reason"))))
    return observed


# ---------------------------------------------------------------------------
# R37-2: 模板真源提取、静态加载与交叉信号
# ---------------------------------------------------------------------------


def test_template_extracted_from_web_source_passes_runner_static_load():
    template = _macd_template()
    # 无 import、语法可编译；模板调用不向 ctx["indicator"] 传参（使用自定义指标默认 12/26/9）。
    tree = ast.parse(template)
    assert not [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
    compile(template, "<macd_cross_template>", "exec")
    assert re.search(r'ctx\["indicator"\]\("MACD 副本"\)', template)
    assert not re.search(r'ctx\["indicator"\]\("MACD 副本"\s*,', template)
    assert "if len(pts) < 2:" in template
    assert "F-100" in template and "MANUAL" in template
    assert "300" in template and "3 条" in template


def test_template_emits_golden_and_dead_cross_signals_only_on_event_bars(monkeypatch):
    template = _macd_template()
    bars = _full_bars()
    expected = _expected_crosses(bars)
    golden = [row for row in expected if row[1] == "BUY"]
    dead = [row for row in expected if row[1] == "SELL"]
    assert len(golden) >= 2, f"expected >=2 golden crosses, got {golden}"
    assert len(dead) >= 2, f"expected >=2 dead crosses, got {dead}"

    recorder = _Recorder()
    _patch_db(
        monkeypatch,
        recorder,
        strategies=[{"strategy_id": 1, "user_id": 7, "source_text": template}],
        indicators_by_user={7: [_macd_indicator()]},
        bars=bars,
        fetch_bars=_cutoff_fetch_bars(bars),
    )
    registry = StrategyRegistry()
    for index in range(len(bars)):
        handle_candle(object(), registry, INSTRUMENT, INTERVAL, _event_time(index))

    assert recorder.errors == {}
    assert len(recorder.signals) == len(expected)
    assert _signal_signature(recorder.signals) == expected
    # 信号只带 side/strength/reason；不附加 stop/target/dif/dea。
    for row in recorder.signals:
        assert row["strength"] == "0.6"
        assert row["payload"] == {"reason": row["payload"]["reason"]}
    assert {row[2] for row in expected} == {"macd_golden_cross", "macd_dead_cross"}


def test_template_uses_only_data_up_to_event_when_library_has_future_bars(monkeypatch):
    template = _macd_template()
    bars = _full_bars()
    expected = _expected_crosses(bars)
    golden_indices = [index for index, side, _ in expected if side == "BUY"]
    target_index = golden_indices[0]
    assert target_index >= 250
    # 未来 bar 中确实存在死叉事件，若泄漏未来数据，模板会拿未来点判断而不是事件时点。
    assert any(index > target_index and side == "SELL" for index, side, _ in expected)
    offline_points = _offline_macd_points([float(b["close"]) for b in bars])
    expected_point = offline_points[target_index]

    recorder = _Recorder()
    # 故意忽略 up_to/limit：库/窗口里返回全部 360 根（含事件之后的未来 bar）。
    _patch_db(
        monkeypatch,
        recorder,
        strategies=[
            {"strategy_id": 1, "user_id": 7, "source_text": template},
            {"strategy_id": 2, "user_id": 7, "source_text": LOOKAHEAD_PROBE_SOURCE},
        ],
        indicators_by_user={7: [_macd_indicator()]},
        bars=bars,
        fetch_bars=lambda conn, instrument_id, interval, limit, *, up_to=None: list(bars),
    )
    handle_candle(
        object(), StrategyRegistry(), INSTRUMENT, INTERVAL, _event_time(target_index)
    )

    assert recorder.errors == {}
    by_strategy = {row["strategy_id"]: row for row in recorder.signals}
    assert set(by_strategy) == {1, 2}
    signal = by_strategy[1]
    assert signal["side"] == "BUY"
    assert signal["payload"] == {"reason": "macd_golden_cross"}

    probe = by_strategy[2]
    payload = probe["payload"]
    assert payload["bar_open_time"] == _bar_open_time(target_index)
    assert payload["last_point_open_time"] == _bar_open_time(target_index)
    assert float(payload["bar_close"]) == pytest.approx(float(bars[target_index]["close"]))
    assert float(payload["dif"]) == pytest.approx(expected_point["dif"], rel=1e-9, abs=1e-9)
    assert float(payload["dea"]) == pytest.approx(expected_point["dea"], rel=1e-9, abs=1e-9)


def test_default_indicator_params_equal_explicit_12_26_9_on_runner_path(monkeypatch):
    template = _macd_template()
    assert "MACD 副本" in template
    bars = _full_bars()
    event_index = _expected_crosses(bars)[0][0]
    prefix = bars[: event_index + 1]
    offline_points = _offline_macd_points([float(b["close"]) for b in prefix])
    expected = offline_points[event_index]

    # 1) runner 的指标工厂：不传参（默认档）与显式 12/26/9 完全一致，并等于离线复算。
    indicator_rows = [_macd_indicator()]
    assert {spec["key"]: spec["default"] for spec in indicator_rows[0]["params_schema"]} == {
        "fast": MACD_FAST,
        "slow": MACD_SLOW,
        "signal": MACD_SIGNAL,
    }
    indicator_fn = make_indicator_fn(indicator_rows, prefix)
    default_pts = indicator_fn(INDICATOR_NAME)
    explicit_pts = indicator_fn(
        INDICATOR_NAME, {"fast": MACD_FAST, "slow": MACD_SLOW, "signal": MACD_SIGNAL}
    )
    assert default_pts == explicit_pts
    assert default_pts[-1]["openTime"] == _bar_open_time(event_index)
    values = default_pts[-1]["values"]
    assert float(values["dif"]) == pytest.approx(expected["dif"], rel=1e-9, abs=1e-9)
    assert float(values["dea"]) == pytest.approx(expected["dea"], rel=1e-9, abs=1e-9)

    # 2) 策略内显式调用 params 与模板同事件产生相同信号（同一 runner 执行路径）。
    recorder = _Recorder()
    _patch_db(
        monkeypatch,
        recorder,
        strategies=[{"strategy_id": 1, "user_id": 7, "source_text": PARAMS_PROBE_SOURCE}],
        indicators_by_user={7: indicator_rows},
        bars=prefix,
        fetch_bars=_cutoff_fetch_bars(prefix),
    )
    for index in range(len(prefix)):
        handle_candle(object(), StrategyRegistry(), INSTRUMENT, INTERVAL, _event_time(index))

    assert recorder.errors == {}
    assert recorder.signals
    last = recorder.signals[-1]
    assert last["bar_time"] == _event_time(event_index)
    payload = last["payload"]
    assert payload["default_values"] == payload["explicit_values"]
    assert payload["default_len"] == payload["explicit_len"] == len(offline_points)
    assert payload["default_last_open_time"] == _bar_open_time(event_index)
    assert payload["explicit_last_open_time"] == _bar_open_time(event_index)
    assert float(payload["default_values"]["dif"]) == pytest.approx(
        expected["dif"], rel=1e-9, abs=1e-9
    )
    assert float(payload["default_values"]["dea"]) == pytest.approx(
        expected["dea"], rel=1e-9, abs=1e-9
    )


def test_renamed_or_missing_indicator_fails_clearly_and_isolates_other_strategy(monkeypatch):
    template = _macd_template()
    bars = _full_bars()
    renamed = "MACD 改名"
    indicator_rows = [_macd_indicator(renamed)]

    # 直接调用 runner 指标工厂：触发 IndicatorReferenceError，文案含名称与有效指标数。
    indicator_fn = make_indicator_fn(indicator_rows, bars)
    with pytest.raises(IndicatorReferenceError) as excinfo:
        indicator_fn(INDICATOR_NAME)
    exc = excinfo.value
    assert exc.name == INDICATOR_NAME
    assert exc.active_count == 1
    assert str(exc) == f"策略引用的指标「{INDICATOR_NAME}」不可用；当前有效指标 1 个"
    described = exc.describe({renamed: {"status": "ACTIVE", "last_error": None}})
    assert f"策略引用的指标「{INDICATOR_NAME}」不存在（已删除或已改名）" in described
    assert "当前有效指标 1 个" in described

    # 经 handle_candle：引用旧名的模板策略记错且无信号；引用改名后指标的策略正常产出信号。
    good_source = (
        'def on_bar(ctx):\n'
        f'    ctx["indicator"]("{renamed}")\n'
        '    return {"side": "BUY", "strength": "0.5", "reason": "renamed_ok"}\n'
    )
    recorder = _Recorder()
    _patch_db(
        monkeypatch,
        recorder,
        strategies=[
            {"strategy_id": 1, "user_id": 7, "source_text": template},
            {"strategy_id": 2, "user_id": 7, "source_text": good_source},
        ],
        indicators_by_user={7: indicator_rows},
        bars=bars,
        fetch_bars=_cutoff_fetch_bars(bars),
        statuses_by_user={7: {renamed: {"status": "ACTIVE", "last_error": None}}},
    )
    handle_candle(object(), StrategyRegistry(), INSTRUMENT, INTERVAL, _event_time(0))

    assert set(recorder.errors) == {1}
    message = recorder.errors[1]
    assert f"策略引用的指标「{INDICATOR_NAME}」不存在（已删除或已改名）" in message
    assert "当前有效指标 1 个" in message
    assert "K 线" in message and INSTRUMENT in message
    assert len(recorder.signals) == 1
    assert recorder.signals[0]["strategy_id"] == 2
    assert recorder.signals[0]["side"] == "BUY"
    assert recorder.signals[0]["payload"] == {"reason": "renamed_ok"}
