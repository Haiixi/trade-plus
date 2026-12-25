"""从仓库根用 runtime/python/.venv/bin/python -B 运行。复用送审的引擎夹具。"""
from pathlib import Path
import runpy
import sys

from pytest import MonkeyPatch

runtime = Path("runtime/python").resolve()
sys.path.insert(0, str(runtime))
from tradepulse_runtime.strategy_runner import db

fixture = runpy.run_path(str(runtime / "tests/test_strategy_runner_event_order.py"))


def decisions(days, closes):
    with MonkeyPatch.context() as patch:
        recorder = fixture["_replay"](patch, days, closes=closes)
        return fixture["_decisions"](recorder)


def retry_insert():
    fixture["clear_module_cache"]()
    bars = fixture["_bars_with_closes"]([13, 13, 13, 9, 14])
    recorder = fixture["_Recorder"]()
    registry = fixture["StrategyRegistry"]()
    strategies = [dict(strategy_id=1, user_id=7, source_text=fixture["PREV_SMA_SOURCE"])]

    def event(day):
        return fixture["handle_candle"](
            object(), registry, fixture["INSTRUMENT"], "1h", fixture["_event_time"](day)
        )

    def unavailable(conn, rows):
        raise ConnectionError("simulated insert failure before commit")

    with MonkeyPatch.context() as patch:
        fixture["_patch_db"](patch, recorder, strategies, fixture["_sma_indicators"](),
                             bars, fetch_bars=fixture["_cutoff_fetch_bars"](bars))
        for day in (1, 2, 3):
            event(day)
        with MonkeyPatch.context() as fault:
            fault.setattr(db, "insert_signals", unavailable)
            try:
                event(4)
            except ConnectionError as exc:
                print(exc)
            else:
                raise AssertionError("fault was not reached")
        event(4)
        return fixture["_decisions"](recorder)


if __name__ == "__main__":
    ordered = decisions([1, 2, 3, 4, 5], [13, 13, 13, 9, 9])
    late = decisions([1, 2, 3, 5, 4], [13, 13, 13, 9, 9])
    retry = retry_insert()
    print("ordered", ordered, "delayed", late, "retry", retry)
    assert [item[:2] for item in ordered] == [(4, "SELL")]
    assert late == ordered and retry == ordered, "expected only the fourth bar SELL in both cases"
