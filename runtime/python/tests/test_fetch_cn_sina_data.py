from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

import pytest


SCRIPT_PATH = Path(__file__).parents[1] / "scripts" / "fetch_cn_sina_data.py"
SPEC = importlib.util.spec_from_file_location("fetch_cn_sina_data", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def test_provider_code_supports_cn_markets():
    assert MODULE.provider_code("600000.SH") == "sh600000"
    assert MODULE.provider_code("000001.SZ") == "sz000001"
    assert MODULE.provider_code("920000.BJ") == "bj920000"


def test_provider_code_rejects_unknown_symbol():
    with pytest.raises(ValueError, match="unsupported"):
        MODULE.provider_code("BTCUSDT")


def test_parse_jsonp():
    payload = (
        "/* ignored */var _KLC=(["
        '{"day":"2026-08-14","open":"9.14","high":"9.17",'
        '"low":"9.06","close":"9.10","volume":"43623082"}'
        "]);"
    )

    assert MODULE.parse_jsonp(payload) == [
        {
            "day": "2026-08-14",
            "open": "9.14",
            "high": "9.17",
            "low": "9.06",
            "close": "9.10",
            "volume": "43623082",
        }
    ]
