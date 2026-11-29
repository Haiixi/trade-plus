"""真实行情回归护栏：BTC-USDT 永续真实数据 + 默认参数，SMC 登记表必须有界。

修复前（2026-11-29 定位）：日线 804 根跑出 4,818 个登记表对象、4h 2,000 根 4,207 个，
超过宿主 MAX_REGISTRY_OBJECTS=2000，增量路径直接报 "object_registry exceeds"。
根因是四类对象只增不删（前日/周/月高低、溢价/折价/均衡、被突破摆动点、结构线）。
本用例锁定修复后的上界，防止回归。

数据来源：BINANCE:SWAP:BTC-USDT（AGGREGATED_5M 聚合导出），导出日期 2026-11-29；
fixture 每行 openTimeISO|open|high|low|close|volume，closeTime = openTime + 周期时长。
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tradepulse_runtime.chart_compute import run_session, validate_source
from tradepulse_runtime.chart_scripts import load_source

SMC_SOURCE = load_source("smc_structure")
FIXTURES = Path(__file__).parent / "fixtures" / "smc"


def _load_bars(name: str, interval_minutes: int, limit: int | None = None) -> list[dict[str, str]]:
    bars: list[dict[str, str]] = []
    with (FIXTURES / name).open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("|")
            open_time = parts[0]
            open_dt = datetime.fromisoformat(open_time.replace("Z", "+00:00"))
            close_dt = open_dt + timedelta(minutes=interval_minutes)
            bars.append(
                {
                    "openTime": open_time,
                    "closeTime": close_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "open": repr(float(parts[1])),
                    "high": repr(float(parts[2])),
                    "low": repr(float(parts[3])),
                    "close": repr(float(parts[4])),
                    "volume": repr(float(parts[5])),
                }
            )
            if limit is not None and len(bars) >= limit:
                break
    return bars


@pytest.mark.parametrize(
    "fixture_name, interval_minutes",
    [("btc_usdt_perp_1d.csv", 1440), ("btc_usdt_perp_4h.csv", 240)],
)
def test_real_market_registry_stays_bounded(fixture_name: str, interval_minutes: int) -> None:
    bars = _load_bars(fixture_name, interval_minutes)
    assert len(bars) >= 600, fixture_name
    # 默认参数（None → META defaults），与产品默认视图一致
    result = run_session(SMC_SOURCE, None, bars)
    objects = result["objects"]
    counts = Counter(o["type"] for o in objects)

    # 登记表总量必须有界（修复前：1d 4,818 / 4h 4,207）
    assert len(objects) < 300, (fixture_name, counts)

    # 前日高低只保留当前一组：base 2 + 前视层 2 = 最多 4 条
    prev_day = sum(n for t, n in counts.items() if t.startswith("prevDay"))
    assert prev_day <= 4, (fixture_name, counts)

    # 溢价/折价/均衡只保留最近一个摆动区间
    assert counts.get("premiumZone", 0) <= 1
    assert counts.get("discountZone", 0) <= 1
    assert counts.get("equilibrium", 0) <= 1

    # 结构对象不超过默认 maxStructureLines=20；摆动点不超过默认 maxSwingPoints=10/(scope,side)；
    # 等高/等低不超过默认 maxEqualZones=10（两个 scope 合计）
    meta = validate_source(SMC_SOURCE)["meta"]
    defaults = {p["key"]: p["default"] for p in meta["params"]}
    assert counts.get("bos", 0) + counts.get("choch", 0) <= defaults["maxStructureLines"]
    for obj_type in ("swingHigh", "swingLow"):
        for scope in ("swing", "internal"):
            n = sum(1 for o in objects if o["type"] == obj_type and o.get("scope") == scope)
            assert n <= defaults["maxSwingPoints"], (fixture_name, obj_type, scope, n)
    equal_n = sum(1 for o in objects if o["type"] in ("equalHighs", "equalLows"))
    assert equal_n <= defaults["maxEqualZones"], (fixture_name, equal_n)

    # 任何对象都不得出现「可见起点晚于结束点」（前端按 startSec??anchorSec 起画、
    # firstVisibleTime 晚于 invalidateTime 的对象整条不画）
    broken = [o["id"] for o in objects
              if o.get("firstVisibleTime") and o.get("invalidateTime")
              and o["firstVisibleTime"] > o["invalidateTime"]]
    assert broken == [], (fixture_name, broken[:5])
