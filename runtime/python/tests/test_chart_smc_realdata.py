"""真实行情回归护栏：BTC-USDT 永续真实数据 + 默认参数，SMC 登记表必须有界。

修复前（2026-11-29 定位）：日线 804 根跑出 4,818 个登记表对象、4h 2,000 根 4,207 个，
超过宿主 MAX_REGISTRY_OBJECTS=2000，增量路径直接报 "object_registry exceeds"。
根因是四类对象只增不删（前日/周/月高低、溢价/折价/均衡、被突破摆动点、结构线）。
本用例锁定修复后的上界，防止回归。

数据来源：BINANCE:SWAP:BTC-USDT（AGGREGATED_5M 聚合导出），导出日期 2026-11-29；
fixture 每行 openTimeISO|open|high|low|close|volume，closeTime = openTime + 周期时长。
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from tradepulse_runtime.chart_compute import MAX_STATE_BYTES, run_session, validate_source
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


def test_2000_bars_state_size_stays_well_under_limit() -> None:
    """回归 4：2000 根 K 线（含极端未破位枢轴触发 hist 1400 硬上限）下 state JSON < 180KB 且耗时合理。"""
    start = datetime(2024, 1, 1)
    bars: list[dict[str, str]] = []
    for i in range(2000):
        t = (start + timedelta(hours=4 * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        ct = (start + timedelta(hours=4 * (i + 1))).strftime("%Y-%m-%dT%H:%M:%SZ")
        if i == 10:
            o, h, l, c = 100.0, 101.0, 50.0, 100.0
        elif i == 80:
            o, h, l, c = 100.0, 500.0, 99.0, 100.0
        else:
            base = 200.0 + (i % 13) * 0.75
            o, h, l, c = base, base + 1.25, base - 1.25, base + (0.5 if i % 2 == 0 else -0.5)
        bars.append(
            {
                "openTime": t,
                "closeTime": ct,
                "open": repr(o),
                "high": repr(h),
                "low": repr(l),
                "close": repr(c),
                "volume": "10.0",
            }
        )
    t0 = time.perf_counter()
    result = run_session(SMC_SOURCE, None, bars)
    elapsed = time.perf_counter() - t0
    state_bytes = len(json.dumps(result["state"], allow_nan=False).encode("utf-8"))
    assert len(result["state"]["hist"]) <= 1400
    assert state_bytes < 180 * 1024 < MAX_STATE_BYTES, state_bytes
    assert elapsed < 8.0, elapsed


def _query_eth_usdt_1d_bars() -> list[dict[str, str]] | None:
    sql = (
        "SELECT to_char(open_time AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), "
        "open::text, high::text, low::text, close::text, volume::text "
        "FROM candles "
        "WHERE instrument_id = 'BINANCE:SWAP:ETH-USDT' AND interval = '1d' "
        "ORDER BY open_time ASC;"
    )
    env = dict(os.environ)
    env.setdefault("PGPASSWORD", "tradepulse")
    try:
        out = subprocess.check_output(
            ["psql", "-h", "localhost", "-U", "tradepulse", "-d", "tradepulse", "-t", "-A", "-F", "|", "-c", sql],
            env=env,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    bars: list[dict[str, str]] = []
    for line in out.strip().splitlines():
        if not line.strip():
            continue
        t, o, h, l, c, v = line.split("|")
        dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
        ct = (dt + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        bars.append(
            {
                "openTime": t,
                "closeTime": ct,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": v,
            }
        )
    return bars if bars else None


def test_eth_usdt_1d_matches_luxalgo_tv_reference() -> None:
    """回归 5：本地 Postgres BINANCE:SWAP:ETH-USDT 1d 807 根真实 K 线与 LuxAlgo TV 逐项对齐。"""
    bars = _query_eth_usdt_1d_bars()
    if bars is None or len(bars) != 807:
        pytest.skip("local Postgres BINANCE:SWAP:ETH-USDT 1d (807 bars) not available")

    result = run_session(SMC_SOURCE, {"labelLang": "zh"}, bars)
    by_id = {o["id"]: o for o in result["objects"]}

    # 1) Strong/Weak High-Low（trailing extremes）
    th = by_id["trailing-high"]
    tl = by_id["trailing-low"]
    assert th["price"]["value"] == pytest.approx(2806.76)
    assert th["label"] == "弱高点"
    assert th["anchorTime"] == "2026-09-21T00:00:00Z"
    assert tl["price"]["value"] == pytest.approx(1503.6)
    assert tl["label"] == "强低点"
    assert tl["anchorTime"] == "2026-06-06T00:00:00Z"

    # 2) 溢价/均衡/折价区锚定 2026-09-21 且区间 [1503.6, 2806.76]
    for zid in ("zone:premium", "zone:equilibrium", "zone:discount"):
        assert by_id[zid]["anchorTime"] == "2026-09-21T00:00:00Z"
        assert by_id[zid]["firstVisibleTime"] == "2026-09-21T00:00:00Z"
    assert by_id["zone:premium"]["meta"]["rangeHigh"] == pytest.approx(2806.76)
    assert by_id["zone:premium"]["meta"]["rangeLow"] == pytest.approx(1503.6)
    assert by_id["zone:discount"]["meta"]["rangeHigh"] == pytest.approx(2806.76)
    assert by_id["zone:discount"]["meta"]["rangeLow"] == pytest.approx(1503.6)

    # 3) 2026-09-24 -> 2026-10-07 价位 2626.01 的看跌内部反转（choch）
    choch_matches = [
        o for o in result["objects"]
        if o["type"] == "choch"
        and o.get("scope") == "internal"
        and o.get("direction") == "bearish"
        and o["anchorTime"] == "2026-09-24T00:00:00Z"
        and o.get("invalidateTime") == "2026-10-07T00:00:00Z"
    ]
    assert len(choch_matches) == 1
    assert choch_matches[0]["price"]["value"] == pytest.approx(2626.01)

    # 4) 全部 8 个未失效内部订单块，且均带 extendRight: True
    obs = [o for o in result["objects"] if o["type"] == "orderBlock"]
    assert len(obs) == 8, [(o["anchorTime"], o["price"]) for o in obs]
    assert all(o.get("scope") == "internal" for o in obs)
    assert all(o["meta"].get("extendRight") is True for o in obs)
    ob_bounds = {(round(o["price"]["top"], 2), round(o["price"]["bottom"], 2)) for o in obs}
    for expected_bound in (
        (2779.0, 2647.9),
        (2526.99, 2435.88),
        (2317.59, 2236.06),
        (3403.77, 3280.0),
        (3658.0, 3505.55),
        (4253.0, 4090.61),
        (4754.0, 4422.44),
        (4768.0, 4603.0),
    ):
        assert expected_bound in ob_bounds, (expected_bound, ob_bounds)

    # 5) prevDay* / prevWeek* / prevMonth* 各仅 1 组（共 6 条）
    prev_objs = [o for o in result["objects"] if o["type"].startswith("prev")]
    prev_types = Counter(o["type"] for o in prev_objs)
    assert prev_types == Counter({
        "prevDayHigh": 1, "prevDayLow": 1,
        "prevWeekHigh": 1, "prevWeekLow": 1,
        "prevMonthHigh": 1, "prevMonthLow": 1,
    })
    assert len(prev_objs) == 6
