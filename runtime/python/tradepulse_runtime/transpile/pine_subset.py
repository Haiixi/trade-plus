"""Minimal Pine Script / PINE_LIKE subset → on_bar."""

from __future__ import annotations

import re

from tradepulse_runtime.transpile.aiscript import TranspileError, generate_ma_cross_on_bar

_VERSION = re.compile(r"//@version\s*=\s*\d+", re.IGNORECASE)
_TA_SMA = re.compile(
    r"ta\.sma\s*\(\s*(?:close|close\[0\])\s*,\s*(\d+)\s*\)",
    re.IGNORECASE,
)
_TA_EMA = re.compile(
    r"ta\.ema\s*\(\s*(?:close|close\[0\])\s*,\s*(\d+)\s*\)",
    re.IGNORECASE,
)
_CROSSOVER = re.compile(r"ta\.crossover\s*\(", re.IGNORECASE)
_CROSSUNDER = re.compile(r"ta\.crossunder\s*\(", re.IGNORECASE)

# Ban common full-Pine constructs so we fail loudly.
_UNSUPPORTED = re.compile(
    r"\b(strategy\.|request\.|input\.|ticker\.|hline\s*\(|plotshape\s*\()",
    re.IGNORECASE,
)


def transpile_pine(source_text: str) -> str:
    text = source_text or ""
    stripped = "\n".join(
        line for line in text.splitlines() if not _VERSION.match(line.strip())
    ).strip()
    if not stripped:
        raise TranspileError("unsupported: empty Pine source")

    if _UNSUPPORTED.search(stripped):
        raise TranspileError("unsupported: Pine construct outside sma/ema crossover subset")

    sma_lens = [int(m.group(1)) for m in _TA_SMA.finditer(stripped)]
    ema_lens = [int(m.group(1)) for m in _TA_EMA.finditer(stripped)]
    has_cross_up = bool(_CROSSOVER.search(stripped))
    has_cross_down = bool(_CROSSUNDER.search(stripped))

    if not has_cross_up and not has_cross_down:
        raise TranspileError("unsupported: require ta.crossover and/or ta.crossunder")

    use_ema = bool(ema_lens) and not sma_lens
    lengths = ema_lens if use_ema else sma_lens
    if len(lengths) < 2:
        # Allow two identical calls with different periods anywhere in source.
        raise TranspileError("unsupported: need two ta.sma or two ta.ema period lengths")

    fast, slow = sorted(set(lengths))[:2] if len(set(lengths)) >= 2 else sorted(lengths)[:2]
    if fast >= slow:
        # If only two values and equal, reject.
        uniq = sorted(set(lengths))
        if len(uniq) < 2:
            raise TranspileError("unsupported: need distinct fast/slow periods")
        fast, slow = uniq[0], uniq[1]

    reason = "ema_cross" if use_ema else "sma_cross"
    return generate_ma_cross_on_bar(fast=fast, slow=slow, use_ema=use_ema, reason=reason)
