#!/usr/bin/env python3
"""Independent MACD(12,26,9) recomputation for review runs 3 and 4.

All four isolated-stack runs fed consecutive 5m bars of the same instrument, so
the stored series is one continuous stream:

    stored warmup (first 200 bars) + run1 live bars + run2 + run3 + run4

For every signal the runner recorded, the DIF/DEA of its bar is recomputed from
the closes alone (built-in MACD template formula, 300-bar sliding window, each
bar evaluated on its own prefix window) and compared with the signal payload.
"""
from __future__ import annotations

import json
import sys

WINDOW = 300
TOP, BASE = 3060.0, 3000.0
OUT = "/tmp/tradepulse-macd-review-out"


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


def macd(closes, fast=12, slow=26, signal=9):
    ema_fast = _ema(closes, fast)
    ema_slow = _ema(closes, slow)
    dif = []
    for i in range(len(closes)):
        if ema_slow[i] is not None:
            dif.append(ema_fast[i] - ema_slow[i])
    dea = _ema(dif, signal)
    return dif[-1], dea[-1]


def cross_at(closes, idx):
    (d0, e0) = macd(closes[max(0, idx - 1 + 1 - WINDOW): idx])
    (d1, e1) = macd(closes[max(0, idx + 1 - WINDOW): idx + 1])
    prev, cur = d0 - e0, d1 - e1
    cross = "GOLDEN" if prev <= 0 < cur else "DEAD" if prev >= 0 > cur else "-"
    return d1, e1, cross


def main() -> int:
    warm = [TOP - (TOP - BASE) * i / 319 for i in range(319)]
    stored = warm[:200]  # second warmup chunk (119 bars) was rejected as not-yet-closed
    live = {
        "run1": [BASE, 3060.0, 2940.0, 3060.0, 2940.0, 3060.0, 2940.0],
        "run2": [3060.0, 2940.0, 3060.0, 2940.0, 3060.0],
        "run3": [2940.0, 3060.0, 2940.0],
        "run4": [3060.0, 2940.0],
    }
    closes = list(stored)
    offset = {}
    for run, bars in live.items():
        offset[run] = len(closes)
        closes.extend(bars)

    ok = True
    for run in ("run3", "run4"):
        path = f"{OUT}/evidence-{run}.json"
        ev = json.load(open(path))
        print(f"--- {run}: {path} ---")
        for bar in ev["bars"]:
            idx = offset[run] + bar["bar"] - 1
            contiguous = abs(closes[idx] - float(bar["close"])) < 1e-9
            ok = ok and contiguous
            d1, e1, cross = cross_at(closes, idx)
            print(
                f"bar#{bar['bar']} open={bar['openTime']} close={bar['close']:.3f} "
                f"recomputed dif={d1:+.6f} dea={e1:+.6f} cross={cross} "
                f"series_contiguous={contiguous}"
            )
            if not bar["signals"]:
                print("    (no signal)")
            for s in bar["signals"]:
                p = s.get("payload") or {}
                match = "dif" in p and abs(d1 - p["dif"]) < 1e-9 and abs(e1 - p["dea"]) < 1e-9
                side_ok = (s["side"] == "BUY" and cross == "GOLDEN") or (
                    s["side"] == "SELL" and cross == "DEAD"
                )
                ok = ok and match and side_ok
                shown = (
                    f"payload dif={p['dif']:+.6f} dea={p['dea']:+.6f}"
                    if "dif" in p
                    else "payload has no dif/dea"
                )
                print(
                    f"    signal#{s['id']} {s['side']:4s} {shown} | "
                    f"values_match={match} side_matches_cross={side_ok}"
                )
    print("ALL_MATCH" if ok else "MISMATCH")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
