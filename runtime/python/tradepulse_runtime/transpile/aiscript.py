"""AISCRIPT JSON IR → on_bar."""

from __future__ import annotations

import json


class TranspileError(ValueError):
    pass


def transpile_aiscript(source_text: str) -> str:
    try:
        data = json.loads(source_text)
    except json.JSONDecodeError as ex:
        raise TranspileError(f"invalid AISCRIPT JSON: {ex}") from ex
    if not isinstance(data, dict):
        raise TranspileError("AISCRIPT must be a JSON object")

    kind = str(data.get("kind", "")).strip()
    if kind not in {"sma_cross", "ema_cross"}:
        raise TranspileError(f"unsupported: AISCRIPT kind={kind!r}")

    try:
        fast = int(data["fast"])
        slow = int(data["slow"])
    except (KeyError, TypeError, ValueError) as ex:
        raise TranspileError("AISCRIPT requires integer fast and slow") from ex
    if fast < 1 or slow < 1 or fast >= slow:
        raise TranspileError("AISCRIPT requires 1 <= fast < slow")

    use_ema = kind == "ema_cross"
    return generate_ma_cross_on_bar(fast=fast, slow=slow, use_ema=use_ema, reason=kind)


def generate_ma_cross_on_bar(*, fast: int, slow: int, use_ema: bool, reason: str) -> str:
    ma_name = "ema" if use_ema else "sma"
    return f'''def on_bar(ctx):
    bars = ctx["bars"]
    if len(bars) < {slow}:
        return {{"side": "FLAT"}}
    closes = [float(b["close"]) for b in bars]

    def sma(n):
        return sum(closes[-n:]) / n

    def ema(n):
        k = 2 / (n + 1)
        v = closes[0]
        for c in closes[1:]:
            v = c * k + v * (1 - k)
        return v

    def sma_series(series, n):
        return sum(series[-n:]) / n

    def ema_series(series, n):
        k = 2 / (n + 1)
        v = series[0]
        for c in series[1:]:
            v = c * k + v * (1 - k)
        return v

    fast_v, slow_v = {ma_name}({fast}), {ma_name}({slow})
    prev = closes[:-1]
    if len(prev) < {slow}:
        return {{"side": "FLAT"}}
    prev_fast = {ma_name}_series(prev, {fast})
    prev_slow = {ma_name}_series(prev, {slow})
    if prev_fast <= prev_slow and fast_v > slow_v:
        return {{"side": "BUY", "strength": "0.7", "reason": "{reason}_up"}}
    if prev_fast >= prev_slow and fast_v < slow_v:
        return {{"side": "SELL", "strength": "0.7", "reason": "{reason}_down"}}
    return {{"side": "FLAT"}}
'''
