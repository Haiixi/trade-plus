#!/usr/bin/env python3
"""Offline design of a 5m bar sequence whose MACD(12,26,9) flips on single bars.

Mirrors the platform's built-in MACD template (SMA-seeded EMA, DIF from slow-1,
DEA = EMA(DIF, signal)) and the runner's sliding 300-bar window, so the expected
golden/dead cross bars are known before the live isolated-stack run.
"""
from __future__ import annotations

import json
import sys

WINDOW = 300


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
    """Return (dif, dea) of the LAST bar of `closes` (runner-style prefix)."""
    ema_fast = _ema(closes, fast)
    ema_slow = _ema(closes, slow)
    dif = []
    for i in range(len(closes)):
        if ema_slow[i] is not None:
            dif.append(ema_fast[i] - ema_slow[i])
    dea = _ema(dif, signal)
    return dif[-1], dea[-1]


def state_at(closes):
    """Indicator values for the last two bars, each computed on its own prefix window."""
    out = []
    for cut in (len(closes) - 2, len(closes) - 1):
        window = closes[max(0, cut + 1 - WINDOW): cut + 1]
        d, e = macd(window)
        out.append((d, e))
    return out


def build(amp: float, warmup: int = 320, base: float = 3000.0, top: float = 3060.0):
    closes = [top - (top - base) * i / (warmup - 1) for i in range(warmup)]
    closes += [base + amp, base, base + amp, base, base + amp, base]
    return closes


def main(argv):
    amps = [float(a) for a in argv] or [40.0, 60.0, 80.0]
    for amp in amps:
        closes = build(amp)
        print(f"--- amplitude +{amp:.0f} on a single bar ---")
        for idx in range(len(closes) - 7, len(closes)):
            (d0, e0), (d1, e1) = state_at(closes[: idx + 1])
            prev, cur = d0 - e0, d1 - e1
            cross = ""
            if prev <= 0 < cur:
                cross = "  <== GOLDEN CROSS (expect BUY)"
            elif prev >= 0 > cur:
                cross = "  <== DEAD CROSS (expect SELL)"
            print(
                f"bar#{idx - (len(closes) - 7) + 1} close={closes[idx]:9.3f} "
                f"dif={d1:+9.4f} dea={e1:+9.4f} hist={cur:+9.4f} prev_hist={prev:+9.4f}{cross}"
            )
    plan = {
        "amp": 60.0,
        "warmup": 320,
        "base": 3000.0,
        "top": 3060.0,
        "signal_closes": [3060.0, 3000.0, 3060.0, 3000.0, 3060.0],
    }
    print("PLAN_JSON=" + json.dumps(plan))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))


# ---- verify_run1.py (run 1 cross-check) ----
warm = [TOP - (TOP - BASE) * i / 319 for i in range(319)]
stored = warm[:200]                 # second warmup chunk (119 bars) was rejected as not-yet-closed
live = [BASE, 3060.0, 2940.0, 3060.0, 2940.0, 3060.0, 2940.0]   # bar#0..bar#6
closes = stored + live
rows = []
for idx in range(len(stored), len(closes)):
    n = idx - len(stored)
    vals = []
    for cut in (idx - 1, idx):
        d, e = macd(closes[max(0, cut + 1 - WINDOW): cut + 1])
        vals.append((d, e))
    (d0, e0), (d1, e1) = vals
    prev, cur = d0 - e0, d1 - e1
    cross = "GOLDEN" if prev <= 0 < cur else "DEAD" if prev >= 0 > cur else "-"
    rows.append({"bar": n, "close": closes[idx], "dif": d1, "dea": e1, "cross": cross})
    print(f"bar#{n} close={closes[idx]:8.3f} dif={d1:+9.4f} dea={e1:+9.4f} hist={cur:+9.4f} {cross}")

ev = json.load(open("/tmp/tradepulse-macd-review-out/evidence.json"))
print("\nrunner-recorded signal values vs independent recomputation:")
ok = True
for b in ev["events"]["bars"]:
    for s in b["signals"]:
        p = s.get("payload") or {}
        if "dif" not in p:
            continue
        row = rows[b["bar"]]
        match = abs(row["dif"] - p["dif"]) < 1e-9 and abs(row["dea"] - p["dea"]) < 1e-9
        side_ok = (s["side"] == "BUY" and row["cross"] == "GOLDEN") or (s["side"] == "SELL" and row["cross"] == "DEAD")
        ok = ok and match and side_ok
        print(f" bar#{b['bar']} signal#{s['id']} {s['side']:4s} payload dif={p['dif']:+.6f} dea={p['dea']:+.6f} | recomputed dif={row['dif']:+.6f} dea={row['dea']:+.6f} | values_match={match} side_matches_cross={side_ok}")
print("ALL_MATCH" if ok else "MISMATCH")
