"""只读策略源 → 图表信号（AC-05）。

计划 §3 要求「接入只读用户源引用，策略取固定版本原文」：图表可以引用**某个策略的固定版本**，
把它的 `on_bar(ctx)` 信号原样画出来，但不允许在图表里改源码/绕过版本。

契约（与自定义指标一致的隔离边界）：

- 输入：策略源码（固定版本的 ``source_text``，只读）、bar 列表、参数；
- 源码必须定义 ``on_bar(ctx)``，返回 ``{"side": "LONG"|"SHORT"|"FLAT"}`` 或 ``None``（= 不变）；
- 输出：``{"points": [{openTime, values: {"side": 1|0|-1}}], "events": [{kind, anchorTime}]}``，
  ``kind`` ∈ ``openLong/openShort/closeLong/closeShort``，只在方向变化的那根 bar 上产生；
- 用户代码在**可终止的 worker 进程**里执行（与指标计算同一条隔离路径），静态防护同样生效。
"""

from __future__ import annotations

from typing import Any

from tradepulse_runtime.analysis import core_prelude
from tradepulse_runtime.analysis.trend_core import (
    core_htf_interval,
    core_infer_interval,
    core_resample_bars,
)
from tradepulse_runtime.indicator_compute import (
    DEFAULT_TIMEOUT,
    IndicatorError,
    _parse_and_guard,
    _restricted_namespace,
    _run_with_timeout,
    _format_error,
)

SIDE_VALUES = {
    "LONG": 1,
    "BUY": 1,
    "SHORT": -1,
    "SELL": -1,
    "FLAT": 0,
}
MAX_BARS = 5000
_CORE_PRELUDE = core_prelude()


def _normalize_side(raw: Any, index: int) -> int | None:
    """返回 None 表示「本根不改变方向」（策略没有动作），0 表示显式 FLAT。"""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise IndicatorError(f"on_bar(ctx) must return an object or None (bar {index})")
    side = raw.get("side")
    if side is None:
        return None
    if not isinstance(side, str):
        raise IndicatorError(f"on_bar(ctx).side must be a string (bar {index})")
    normalized = side.strip().upper()
    if normalized not in SIDE_VALUES:
        raise IndicatorError(
            f"on_bar(ctx).side must be LONG/SHORT/FLAT "
            f"(BUY/SELL accepted), got {side!r} (bar {index})"
        )
    return SIDE_VALUES[normalized]


def _exec_and_run(source: str, namespace: dict[str, Any], bars: list[dict[str, str]],
                  params: dict[str, Any], warmup: int, interval: str | None) -> list[tuple[str, int | None]]:
    exec(_CORE_PRELUDE, namespace)  # noqa: S102 — trusted import-free shared core
    exec(source, namespace)  # noqa: S102 — intentional sandbox eval of a read-only strategy source
    on_bar = namespace.get("on_bar")
    if not callable(on_bar):
        raise IndicatorError("strategy source must define on_bar(ctx)")
    resolved_interval = (interval or core_infer_interval(bars) or "15m").strip()
    htf_interval = core_htf_interval(resolved_interval)
    out: list[tuple[str, int | None]] = []
    for index, bar in enumerate(bars):
        window = bars[max(0, index - warmup): index + 1]
        ctx = {
            "bar": bar,
            "bars": window,
            "index": index,
            "params": dict(params),
            "phase": "confirmed",
            "interval": resolved_interval,
            "htf_interval": htf_interval,
            "htf_bars": core_resample_bars(window, resolved_interval, htf_interval),
        }
        side = _normalize_side(on_bar(ctx), index)
        out.append((bar["openTime"], side))
    return out


def compute_strategy_signals(
    source: str,
    bars: list[dict[str, str]],
    params: dict[str, Any] | None = None,
    *,
    warmup: int = 0,
    timeout: float = DEFAULT_TIMEOUT,
    interval: str | None = None,
) -> dict[str, Any]:
    """执行只读策略源码，返回逐 bar 的 side 序列与方向变化事件。"""
    _parse_and_guard(source)
    if not bars:
        return {"points": [], "events": []}
    if len(bars) > MAX_BARS:
        raise IndicatorError(f"at most {MAX_BARS} bars are supported")
    warmup = max(0, min(int(warmup), 500))
    namespace = _restricted_namespace()
    try:
        rows = _run_with_timeout(
            _exec_and_run, source, namespace, bars, dict(params or {}), warmup, interval,
            timeout=timeout,
        )
    except IndicatorError:
        raise
    except BaseException as ex:  # noqa: BLE001
        raise IndicatorError(_format_error("strategy signals failed", ex)) from ex

    points: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    previous = 0
    for open_time, raw_side in rows:
        # None = 本根没有动作：沿用上一根的方向（不产生平仓/反向事件）
        side = previous if raw_side is None else raw_side
        points.append({"openTime": open_time, "values": {"side": side}})
        if side == previous:
            continue
        if previous > 0:
            events.append({"kind": "closeLong", "anchorTime": open_time})
        elif previous < 0:
            events.append({"kind": "closeShort", "anchorTime": open_time})
        if side > 0:
            events.append({"kind": "openLong", "anchorTime": open_time})
        elif side < 0:
            events.append({"kind": "openShort", "anchorTime": open_time})
        previous = side
    return {"points": points, "events": events}
