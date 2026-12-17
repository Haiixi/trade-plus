"""Run from the task root. Use the submitted DB fixtures and real RunnerApp."""
import asyncio
import logging
from pathlib import Path
import runpy
import sys

from pytest import MonkeyPatch

runtime = Path("runtime/python").resolve()
sys.path.insert(0, str(runtime))
fixture = runpy.run_path(str(runtime / "tests/test_strategy_runner_sweep.py"))
event = fixture["event"]
instrument = fixture["INSTRUMENT"]


async def exercise(case):
    fixture["clear_module_cache"]()
    recorder = fixture["_Recorder"]()
    bars = fixture["bars_for"]([13, 13, 13, 9, 14])
    with MonkeyPatch.context() as patch:
        harness = fixture["Harness"](
            patch, recorder, {instrument: bars}, insert_fail=fixture["_fail_once"]()
        )
        if case == "incremental":
            for index in (1, 2, 3):
                await harness.notify(index)
        if case == "late":
            await harness.notify(5)
        await harness.notify(4)
        assert any(isinstance(result, ConnectionError)
                   for _, stamp, result in harness.sync_results if stamp == event(4))
        print(case, "after failed 4:", harness.cursor(), harness.attempts())
        if case == "sweep-first":
            await harness.app._sweep_once()
        await harness.notify(5)
        await harness.app._sweep_once()
        await harness.app._sweep_once()
        rows = [(row["bar_time"], row["side"]) for row in recorder.signals]
        print(case, "final:", harness.cursor(), "bar 4 calls:", harness.calls_for(4), "rows:", rows)
        return rows == [(event(4), "SELL")]


if __name__ == "__main__":
    logging.disable(logging.ERROR)
    results = {case: asyncio.run(exercise(case))
               for case in ("incremental", "sweep-first", "notify-first", "late")}
    assert all(results.values()), results
