from __future__ import annotations

import importlib.util
from pathlib import Path
import sys


SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "import_binance_swap_data.py"
SPEC = importlib.util.spec_from_file_location("import_binance_swap_data", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_normalize_symbol_preserves_distinct_swap_symbols():
    assert MODULE.normalize_symbol("BTC-USDT") == MODULE.InstrumentRow(
        "BINANCE:SWAP:BTC-USDT", "BTC-USDT", "BTC", "USDT"
    )
    assert MODULE.normalize_symbol("BTCUSDT") == MODULE.InstrumentRow(
        "BINANCE:SWAP:BTCUSDT", "BTCUSDT", "BTC", "USDT"
    )


def test_load_as_of_uses_archive_date():
    archive = Path("coin-binance-swap-candle-csv-1h-2026-08-05.zip")

    assert MODULE.load_as_of(archive, None) == "2026-08-05T00:00:00Z"
