"""Diff the corrected E3 reference run against the archived round-1 run.

Re-runnable from anywhere:

    python pir/2026-11-27-001-indicator-strategy-chart/evidence/iter-002/e3/diff-vs-r1.py

Compares evidence/r1/reference_run.csv + reference_summary.json (first round,
kept unmodified) against this directory's reference_run.csv +
reference_summary.json and writes diff-vs-r1.txt next to this script:
per-column counts of bars whose value changed, per-event-kind counts, the
added/removed events (kind + openTime) and the summary differences.

Float columns are compared with a 1e-9 tolerance (None == empty cell); int and
string columns compare exactly.
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

TOL = 1e-9
FLOAT_COLUMNS = {
    "atr", "upperBand", "lowerBand", "bull", "bear", "hl2",
    "long_stop_profit", "short_stop_profit",
}
INT_COLUMNS = {"direction", "setupCount", "buyCd", "sellCd", "long_count", "short_count"}
EVENT_KINDS = [
    "reversalUp", "reversalDown", "openLong", "openShort", "closeLong", "closeShort",
]

E3_DIR = Path(__file__).resolve().parent
BATCH_EVIDENCE = E3_DIR.parent.parent  # .../evidence
R1_DIR = BATCH_EVIDENCE / "r1"


def _read_csv(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise SystemExit(f"{path} has no rows")
    keyed = {row["openTime"]: row for row in rows}
    if len(keyed) != len(rows):
        raise SystemExit(f"{path} has duplicate openTime values")
    return keyed


def _same_number(a: str, b: str) -> bool:
    if a == "" or b == "":
        return a == b
    try:
        return abs(float(a) - float(b)) <= TOL
    except ValueError:
        return a == b


def _same_cell(column: str, a: str, b: str) -> bool:
    if column in FLOAT_COLUMNS:
        return _same_number(a, b)
    return a == b


def _events_by_time(rows: dict[str, dict[str, str]]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for t, row in rows.items():
        kinds = [k for k in row["events"].split(";") if k]
        if kinds:
            out[t] = kinds
    return out


def main() -> int:
    old = _read_csv(R1_DIR / "reference_run.csv")
    new = _read_csv(E3_DIR / "reference_run.csv")
    lines: list[str] = []
    lines.append("E3 corrected run vs archived round-1 run (reference_run.csv)")
    lines.append(f"  r1 : {R1_DIR / 'reference_run.csv'} ({len(old)} bars)")
    lines.append(f"  e3 : {E3_DIR / 'reference_run.csv'} ({len(new)} bars)")
    only_old = sorted(set(old) - set(new))
    only_new = sorted(set(new) - set(old))
    if only_old or only_new:
        lines.append(f"  openTime mismatch: {len(only_old)} only in r1, {len(only_new)} only in e3")
    common = [t for t in new if t in old]
    lines.append("")

    lines.append("Per-column bars changed (of %d common bars):" % len(common))
    for column in old[next(iter(old))].keys():
        if column == "openTime":
            continue
        changed = [t for t in common if not _same_cell(column, old[t][column], new[t][column])]
        marker = "" if not changed else f"  first at {changed[0]}"
        lines.append(f"  {column:<20} {len(changed):>5}{marker}")
    lines.append("")

    old_events = _events_by_time(old)
    new_events = _events_by_time(new)
    lines.append("Event counts by kind (r1 -> corrected):")
    for kind in EVENT_KINDS:
        c_old = sum(1 for kinds in old_events.values() for k in kinds if k == kind)
        c_new = sum(1 for kinds in new_events.values() for k in kinds if k == kind)
        lines.append(f"  {kind:<12} {c_old:>4} -> {c_new:<4} ({'+' if c_new > c_old else ''}{c_new - c_old})")
    total_old = sum(len(kinds) for kinds in old_events.values())
    total_new = sum(len(kinds) for kinds in new_events.values())
    lines.append(f"  {'total':<12} {total_old:>4} -> {total_new:<4} ({'+' if total_new > total_old else ''}{total_new - total_old})")
    lines.append("")

    added: list[tuple[str, str]] = []
    removed: list[tuple[str, str]] = []
    for t in sorted(set(old_events) | set(new_events)):
        o = list(old_events.get(t, []))
        n = list(new_events.get(t, []))
        for kind in EVENT_KINDS:
            if n.count(kind) > o.count(kind):
                added.extend([(kind, t)] * (n.count(kind) - o.count(kind)))
            elif o.count(kind) > n.count(kind):
                removed.extend([(kind, t)] * (o.count(kind) - n.count(kind)))
    lines.append(f"Added events ({len(added)}): kind @ openTime")
    for kind, t in added:
        lines.append(f"  + {kind} @ {t}")
    lines.append(f"Removed events ({len(removed)}): kind @ openTime")
    for kind, t in removed:
        lines.append(f"  - {kind} @ {t}")
    lines.append("")

    lines.append("Summary differences (r1 -> corrected):")
    summary_old = json.loads((R1_DIR / "reference_summary.json").read_text(encoding="utf-8"))
    summary_new = json.loads((E3_DIR / "reference_summary.json").read_text(encoding="utf-8"))
    for key in ("eventCounts", "firstBar", "lastBar", "firstAtrIndex", "longestBuyERun", "longestSellERun", "consumedCount"):
        a, b = summary_old.get(key), summary_new.get(key)
        flag = "same" if a == b else "DIFF"
        lines.append(f"  {key:<15} {flag}: {a!r} -> {b!r}")
    for key in ("buyE", "sellE"):
        a, b = summary_old.get(key) or [], summary_new.get(key) or []
        diff_positions = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        head = f" first at {diff_positions[0]}" if diff_positions else ""
        lines.append(
            f"  {key:<15} {len(diff_positions)} bar(s) differ{head}"
            f" (true count {sum(a)} -> {sum(b)})"
        )

    report = "\n".join(lines) + "\n"
    out_path = E3_DIR / "diff-vs-r1.txt"
    out_path.write_text(report, encoding="utf-8")
    sys.stdout.write(report)
    print(f"\nwritten: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
