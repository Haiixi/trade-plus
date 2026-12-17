"""从仓库根目录用 runtime/python/.venv/bin/python -B 运行。仅替换数据库访问。"""

from pathlib import Path
import runpy
import sys

from pytest import MonkeyPatch

runtime = Path(__file__).resolve().parents[3] / "runtime/python"
sys.path.insert(0, str(runtime))
from tradepulse_runtime.strategy_runner.engine import handle_candle
from tradepulse_runtime.strategy_runner.executor import clear_module_cache
from tradepulse_runtime.strategy_runner.registry import StrategyRegistry

fixture = runpy.run_path(str(runtime / "tests/test_strategy_runner_indicator_ctx.py"))
source = """
previous_sma = None
def on_bar(ctx):
    global previous_sma
    points = ctx['indicator']('My SMA')
    if not points:
        return None
    current = float(points[-1]['values']['sma'])
    previous = previous_sma
    previous_sma = current
    if previous is not None and previous > 12 and current < 12:
        return {'side': 'SELL', 'strength': '1', 'previous': previous, 'current': current}
"""


def run(days):
    clear_module_cache()
    recorder = fixture["_Recorder"]()
    bars = fixture["_bars"](5)
    strategies = [dict(strategy_id=1, user_id=7, source_text=source)]
    with MonkeyPatch.context() as patch:
        fixture["_patch_db"](patch, recorder, strategies, fixture["_sma_indicators"](),
                             bars, fetch_bars=fixture["_cutoff_fetch_bars"](bars))
        registry = StrategyRegistry()
        for day in days:
            handle_candle(object(), registry, "BINANCE:SPOT:BTCUSDT", "1h",
                          fixture["_event_time"](day))
    assert not recorder.errors, recorder.errors
    return [(row["bar_time"].day, row["side"], row["payload"]["previous"],
             row["payload"]["current"]) for row in recorder.signals]


if __name__ == "__main__":
    ordered = run([1, 2, 3, 4, 5])
    delayed = run([1, 2, 4, 5, 3])
    print("ordered", ordered, "delayed", delayed)
    assert delayed == ordered, "迟到的第 3 根使用了未来策略状态"
