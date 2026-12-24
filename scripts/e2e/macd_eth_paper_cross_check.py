#!/usr/bin/env python3
"""MACD 金叉买 / 死叉卖 × ETH 永续 × 模拟账户端到端回归（R35-4 / AC-3 / AC-4）。

全部只走正式 HTTP API（注册、两类 PAPER 账户、内置 MACD 模板复制为自定义指标、
PYTHON 策略、交易建立/开启、签名 ingest 构造 5m K 线、任务明细/计划详情查询），
不读写数据库、不代填信号、不访问外网（API_BASE 必须是 loopback）。

场景（默认 --scenario full，AUTO）：
  T1  OWN/PAPER/CRYPTO     + 策略最小信号（ATR 回退止损） + 默认交易参数
  T2  CRYPTO/PAPER/BINANCE + 显式 5% 止损 / 15% 止盈策略
  T3  OWN/PAPER/CRYPTO     + 策略最小信号 + 交易 maxNotionalPerOrder=200
  （--scenario single 只创建 T1，用 --strategy-mode/--risk-pct/--max-notional-per-order 参数化。）

K 线序列（离线可用内置 MACD 公式复算证明）：319 根线性下降预热（3060 → ~3003.76），
收盘在 B 的基准 K 线 close=3000，随后 6~8 根 5m 锯齿 K 线 close 3060/2940 交替
（金叉 BUY / 死叉 SELL 交替）。任务在基准 K 线收盘后、第一根锯齿 K 线收盘前开启，
每根 K 线在收盘后 ~3 秒签名投递，保证信号新鲜度 ≤300 秒。

固定断言（默认 full + AUTO 全部自动断言）：
  1. 金叉 → BUY 信号 → 计划 → FILLED 订单 → 本交易多头持仓；
     最小信号策略（ATR 回退止损）计划阶段按 SATELLITE 层级额度收敛并 FILLED；
  2. 持多时死叉 → SELL → 多头平仓 FILLED、无自动空仓，反向开仓计划停 DRAFT 待人工确认；
  3. R35-1：默认配置不再被层级额度整单拒绝（computed.convergence reason=LAYER_CAP），
     maxNotionalPerOrder=200 时计划收敛到 ≤200 并 FILLED；
  4. R35-2：同一 UTC 日当日开仓计划已达 3 条后，反向信号仍先平掉本交易多头，
     开新仓部分不落计划，只记 PLAN_REJECTED 影子（detail 含 DAILY_SIGNAL_LIMIT）。

风险状态重置说明（与 R35-1/R35-2 无关）：
  既有 RiskLimits 默认 LOW 连亏上限 2 笔；默认 6 根锯齿中 bar#2、bar#4 两次
  3060→2940 多头往返各产生一次亏损平仓，bar#5 金叉开仓会被既有「连亏 2 笔 → 4 小时
  冷静期」规则拦截（AUTO_REJECTED，非 R35-1/R35-2 缺陷）。脚本在每根 DEAD 根完成
  本交易反向平仓断言后（bar#2/#4/#6）调用正式业务入口
  POST /api/v1/risk/kill-switch?accountPublicId=<uuid>，body {"action":"RESET"}：
  通过官方 RESET 清除 kill/cooldown 并重置连亏起点（streakResetAt=now），使 bar#5
  能按第 3 条开仓计划重新开多、bar#6 验证每日上限；不修改任何限额、不读写数据库，
  每次 RESET 均断言 status=200 且 killed=false，摘要写入 evidence["riskResets"]。

环境变量：API_BASE（默认 http://127.0.0.1:18080，必须 loopback）、
TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET（实跑必填）；--dry-run 不需要网络/密钥。

退出码：0 全部通过；1 断言/等待失败；2 用法或环境变量错误。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import string
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

# 复用同仓库 scripts/e2e 的正式 HTTP / HMAC ingest 助手（不依赖 /tmp 或仓库外的绝对路径）
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import paper_lifecycle_check as plc  # noqa: E402

DEFAULT_API_BASE = "http://127.0.0.1:18080"
DEFAULT_OUT_DIR = "macd-eth-paper-cross-check-out"
INSTRUMENT = "BINANCE:SWAP:ETH-USDT"
SYMBOL = "ETHUSDT"
INTERVAL = "5m"
BAR = timedelta(minutes=5)
AMOUNT = Decimal("1000")
ACCOUNT_CASH = Decimal("10000")
TOP = Decimal("3060")
BASE = Decimal("3000")
WARMUP_BARS = 319
WICK = Decimal("25")
ZIGZAG = [Decimal("3060"), Decimal("2940"), Decimal("3060"), Decimal("2940"),
          Decimal("3060"), Decimal("2940"), Decimal("3060"), Decimal("2940")]
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
SCALP_RISK_PCT = Decimal("1.0")
SCALP_ATR_MID = Decimal("0.75")
DEFAULT_LAYER_CAP = Decimal("240.00")  # equity 1000 × xCap 0.8 × SATELLITE 30%
MARGIN_CAP_NOTIONAL = Decimal("800.00")  # equity 1000 × uCap 0.4 × leverage 2
DEFAULT_WAIT_TIMEOUT = 150.0
POLL_SEC = 2.5
# 最后一根预热 K 线的 closeTime = boundary - BAR；距当前至少 5s 才保证已收盘可入库。
BOUNDARY_CLOSE_MARGIN_SEC = 5.0
TABS = ("signals", "plans", "orders", "fills", "positions", "shadow-orders")

TAG_GOLDEN = "R35-4-1 golden cross -> BUY -> plan -> FILLED -> long position"
TAG_DEAD = "R35-4-2 dead cross while long -> close FILLED, no auto short, reversal DRAFT"
TAG_LAYER = "R35-4-3a R35-1 minimal ATR default layer-cap convergence -> FILLED"
TAG_MAX = "R35-4-3b R35-1 maxNotionalPerOrder convergence -> <= cap & FILLED"
TAG_DAILY = "R35-4-4 R35-2 same-day daily cap closes long + opening shadow DAILY_SIGNAL_LIMIT"
TAG_FRESH = "R35-4 freshness <= 300s"
TAG_ORDER = (TAG_GOLDEN, TAG_DEAD, TAG_LAYER, TAG_MAX, TAG_DAILY, TAG_FRESH)

MINIMAL_TEMPLATE = '''def on_bar(ctx):
    pts = ctx["indicator"](__INDICATOR__)
    if not pts or len(pts) < 2:
        return None
    dif_prev = float(pts[-2]["values"]["dif"])
    dea_prev = float(pts[-2]["values"]["dea"])
    dif = float(pts[-1]["values"]["dif"])
    dea = float(pts[-1]["values"]["dea"])
    if dif_prev <= dea_prev and dif > dea:
        return {"side": "BUY", "strength": "0.6", "reason": "macd_golden_cross",
                "dif": dif, "dea": dea}
    if dif_prev >= dea_prev and dif < dea:
        return {"side": "SELL", "strength": "0.6", "reason": "macd_dead_cross",
                "dif": dif, "dea": dea}
    return None
'''

EXPLICIT_STOP_TEMPLATE = '''def on_bar(ctx):
    pts = ctx["indicator"](__INDICATOR__)
    if not pts or len(pts) < 2:
        return None
    dif_prev = float(pts[-2]["values"]["dif"])
    dea_prev = float(pts[-2]["values"]["dea"])
    dif = float(pts[-1]["values"]["dif"])
    dea = float(pts[-1]["values"]["dea"])
    close = float(ctx["bar"]["close"])
    if dif_prev <= dea_prev and dif > dea:
        return {"side": "BUY", "strength": "0.6", "reason": "macd_golden_cross",
                "stop": round(close * 0.95, 8), "target": round(close * 1.15, 8),
                "dif": dif, "dea": dea}
    if dif_prev >= dea_prev and dif < dea:
        return {"side": "SELL", "strength": "0.6", "reason": "macd_dead_cross",
                "stop": round(close * 1.05, 8), "target": round(close * 0.85, 8),
                "dif": dif, "dea": dea}
    return None
'''


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_z(moment: datetime) -> str:
    return plc.iso_z(moment)


def dec_text(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.00000001")), "f")


def money2(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01")), "f")


def dec_of(value: Any) -> Decimal:
    if value is None or (isinstance(value, str) and not value.strip()):
        raise plc.RunFailure(f"字段缺失或不是十进制：{value!r}")
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise plc.RunFailure(f"字段不是十进制：{value!r}") from exc


def parse_opt_decimal(raw: str | None) -> Decimal | None:
    if raw is None or not raw.strip():
        return None
    try:
        value = Decimal(raw.strip())
    except InvalidOperation as exc:
        raise plc.EnvError(f"十进制参数非法：{raw!r}") from exc
    if value <= 0:
        raise plc.EnvError(f"十进制参数必须为正：{raw!r}")
    return value


def wait_until(moment: datetime, label: str) -> None:
    remaining = (moment - utc_now()).total_seconds()
    if remaining > 0:
        print(f"  … 等待 {remaining:.0f}s：{label} @ {iso_z(moment)}", flush=True)
        time.sleep(remaining)


def choose_boundary_window(now: datetime, min_lead_sec: float) -> tuple[str, datetime, float]:
    """选择合法的 5 分钟边界窗口（纯函数，便于离线单测）。

    返回 (action, target, lead_sec)：
      - action="wait_next_open"：距下一个 5m 边界不足 min_lead_sec，target 为 next_boundary + 2s
        （等 bar 开盘后再重新选窗口，而不是直接跳一根立即开跑）；
      - action="wait_window"：提前量超过窗口上限 BAR - 5s（最后一根预热 K 线 closeTime =
        boundary - BAR 尚未过去 5s），target 为 boundary - BAR + 5s（进入窗口时点）；
      - action="ready"：target 为选中的 boundary，lead_sec 为选定提前秒数；
        合法窗口为 min_lead_sec <= lead <= BAR - 5s。
    """
    max_lead_sec = BAR.total_seconds() - BOUNDARY_CLOSE_MARGIN_SEC
    if min_lead_sec < 5 or min_lead_sec >= max_lead_sec:
        raise plc.EnvError(
            f"--min-lead-sec 必须满足 5 <= min_lead_sec < {max_lead_sec:.0f}"
            f"（合法窗口要求 min_lead_sec <= lead <= {max_lead_sec:.0f}s，"
            f"确保最后预热 K 线 closeTime 已过去至少 {BOUNDARY_CLOSE_MARGIN_SEC:.0f}s）；当前 {min_lead_sec}")
    boundary = plc.floor_boundary(now) + BAR
    lead = (boundary - now).total_seconds()
    if lead < min_lead_sec:
        return "wait_next_open", boundary + timedelta(seconds=2), lead
    if lead > max_lead_sec:
        return "wait_window", boundary - BAR + timedelta(seconds=BOUNDARY_CLOSE_MARGIN_SEC), lead
    return "ready", boundary, lead


def is_loopback(base: str) -> bool:
    host = (urlparse(base).hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1")


# ---------------------------------------------------------------------------
# 离线 K 线 / MACD / ATR 计算（与内置模板和 SignalPlanPoller 同公式）
# ---------------------------------------------------------------------------


def make_bar(open_time: datetime, open_px: Decimal, close_px: Decimal) -> dict[str, Any]:
    high = max(open_px, close_px) + WICK
    low = min(open_px, close_px) - WICK
    return {
        "openTime": open_time,
        "open": open_px,
        "high": high,
        "low": low,
        "close": close_px,
    }


def build_sequence(boundary: datetime, bars: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """返回 (完整 K 线序列, 待投递的 live K 线列表)。"""
    warmup: list[dict[str, Any]] = []
    previous: Decimal | None = None
    for i in range(WARMUP_BARS):
        close = TOP - (TOP - BASE) * Decimal(i) / Decimal(WARMUP_BARS)
        open_px = close + Decimal("0.2") if previous is None else previous
        warmup.append(make_bar(boundary - BAR * (WARMUP_BARS + 1 - i), open_px, close))
        previous = close
    # 基准 K 线：收盘于 B，close = 3000（含在预热的 320 根线性收盘里，本身不产生交叉）
    base_bar = make_bar(boundary - BAR, warmup[-1]["close"], BASE)
    live: list[dict[str, Any]] = []
    prev_close = BASE
    for k in range(1, bars + 1):
        close = ZIGZAG[(k - 1) % len(ZIGZAG)]
        bar = make_bar(boundary + BAR * (k - 1), prev_close, close)
        bar["liveIndex"] = k
        live.append(bar)
        prev_close = close
    return warmup + [base_bar] + live, live


def ema(values: list[float], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if len(values) < n:
        return out
    prev = sum(values[:n]) / n
    out[n - 1] = prev
    alpha = 2.0 / (n + 1)
    for i in range(n, len(values)):
        prev = prev + (values[i] - prev) * alpha
        out[i] = prev
    return out


def macd_points(window: list[dict[str, Any]]) -> list[dict[str, float | int]]:
    closes = [float(bar["close"]) for bar in window]
    fast = ema(closes, MACD_FAST)
    slow = ema(closes, MACD_SLOW)
    dif = [fast[i] - slow[i] for i in range(len(closes)) if slow[i] is not None]
    dea = ema(dif, MACD_SIGNAL)
    points: list[dict[str, float | int]] = []
    for i, value in enumerate(dea):
        if value is None:
            continue
        bar_index = i + MACD_SLOW - 1
        points.append({
            "barIndex": bar_index,
            "dif": dif[i],
            "dea": value,
            "hist": dif[i] - value,
        })
    return points


def macd_at_bar(full_bars: list[dict[str, Any]], event_index: int, window: int = 300) -> dict[str, Any]:
    start = max(0, event_index - window + 1)
    sub = full_bars[start:event_index + 1]
    points = macd_points(sub)
    if len(points) < 2 or int(points[-1]["barIndex"]) != len(sub) - 1:
        raise plc.RunFailure(f"MACD 离线复算窗口不足：event={event_index} len={len(sub)}")
    last, prev = points[-1], points[-2]
    cross = "NONE"
    if prev["dif"] <= prev["dea"] and last["dif"] > last["dea"]:
        cross = "GOLDEN"
    elif prev["dif"] >= prev["dea"] and last["dif"] < last["dea"]:
        cross = "DEAD"
    return {
        "windowLength": len(sub),
        "prevDif": prev["dif"],
        "prevDea": prev["dea"],
        "dif": last["dif"],
        "dea": last["dea"],
        "hist": last["hist"],
        "cross": cross,
        "signal": "BUY" if cross == "GOLDEN" else "SELL" if cross == "DEAD" else None,
    }


def atr_at(full_bars: list[dict[str, Any]], event_index: int, length: int = 14, window: int = 60) -> Decimal:
    sub = full_bars[max(0, event_index - window + 1):event_index + 1]
    total = Decimal("0")
    count = 0
    for i in range(len(sub) - length + 1, len(sub)):
        bar, prev = sub[i], sub[i - 1]
        tr = max(bar["high"] - bar["low"],
                 abs(bar["high"] - prev["close"]),
                 abs(bar["low"] - prev["close"]))
        total += tr
        count += 1
    if count == 0:
        raise plc.RunFailure("ATR 离线复算窗口不足")
    return total / Decimal(count)


def expected_cross(k: int) -> str:
    return "GOLDEN" if k % 2 == 1 else "DEAD"


def risk_expectation(spec: "TaskSpec", entry: Decimal, atr: Decimal) -> dict[str, Any]:
    """按默认分仓配置复算计划风险预算、收敛前名义与有效上限（仅用于断言口径）。"""
    user_risk = spec.risk_pct if spec.risk_pct is not None else SCALP_RISK_PCT
    effective_risk = min(SCALP_RISK_PCT, user_risk)
    risk_budget = AMOUNT * effective_risk / Decimal("100")
    if spec.strategy_mode == "explicit-stop":
        distance = entry * Decimal("0.05")
    else:
        distance = atr * SCALP_ATR_MID
    raw_notional = risk_budget / distance * entry
    before_notional = min(raw_notional, MARGIN_CAP_NOTIONAL)
    trade_cap = spec.max_notional
    quota = DEFAULT_LAYER_CAP
    cap = min(quota, trade_cap) if trade_cap is not None else quota
    required = before_notional > cap + Decimal("0.00000001")
    if trade_cap is not None and trade_cap < quota:
        reason = "MAX_NOTIONAL_PER_ORDER"
    elif trade_cap is not None and trade_cap == quota:
        reason = "LAYER_CAP+MAX_NOTIONAL_PER_ORDER"
    else:
        reason = "LAYER_CAP"
    return {
        "distance": distance,
        "riskBudget": risk_budget,
        "beforeNotional": before_notional.quantize(Decimal("0.01")),
        "cap": cap.quantize(Decimal("0.01")),
        "convergenceRequired": required,
        "reason": reason,
    }


def validate_strategy_source(source: str, indicator_name: str, label: str) -> None:
    pattern = re.compile(r"ctx\s*\[\s*[\"']indicator[\"']\s*\]\s*\(([^)]*)\)")
    matches = pattern.findall(source)
    if not matches:
        raise plc.EnvError(f"{label} 源码必须调用 ctx[\"indicator\"](...)")
    for raw in matches:
        arg = raw.strip()
        if "," in arg or "{" in arg:
            raise plc.EnvError(f"{label} 不得向 ctx[\"indicator\"] 传参（需使用内置默认 12/26/9）：{raw}")
        if indicator_name not in arg:
            raise plc.EnvError(f"{label} 的 ctx[\"indicator\"] 参数必须引用指标名 {indicator_name!r}：{raw}")


def generate_strategy_source(mode: str, indicator_name: str, override_path: str | None) -> tuple[str, str]:
    if override_path:
        path = Path(override_path).expanduser().resolve()
        if not path.is_file():
            raise plc.EnvError(f"--strategy-source 文件不存在：{path}")
        raw = path.read_text(encoding="utf-8")
        source = raw.replace("__IND__", indicator_name)
        source = source.replace("__INDICATOR_NAME__", indicator_name)
        source = source.replace("{indicator_name}", indicator_name)
        validate_strategy_source(source, indicator_name, "override strategy")
        return source, f"override:{path}"
    template = MINIMAL_TEMPLATE if mode == "minimal" else EXPLICIT_STOP_TEMPLATE
    quoted = json.dumps(indicator_name, ensure_ascii=False)
    source = template.replace("__INDICATOR__", quoted)
    validate_strategy_source(source, indicator_name, f"{mode} strategy")
    return source, f"builtin:{mode}"


def offline_proof(args: argparse.Namespace, boundary: datetime | None = None) -> dict[str, Any]:
    bars = int(args.bars)
    if not 6 <= bars <= 8:
        raise plc.EnvError("--bars 必须在 6..8（保证同一 UTC 日内至少 6 根 live K 线覆盖全部固定断言）")
    if boundary is None:
        boundary = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    full, live = build_sequence(boundary, bars)
    proof_rows: list[dict[str, Any]] = []
    for k, bar in enumerate(live, start=1):
        event_index = len(full) - bars + (k - 1)
        macd = macd_at_bar(full, event_index)
        atr = atr_at(full, event_index)
        expect = expected_cross(k)
        min_spec = TaskSpec("proof-min", "proof", "own", "minimal", "AUTO", None, None)
        max_spec = TaskSpec("proof-max", "proof", "own", "minimal", "AUTO", None, Decimal("200"))
        explicit_spec = TaskSpec("proof-exp", "proof", "crypto", "explicit-stop", "AUTO", None, None)
        risk_override = parse_opt_decimal(args.risk_pct)
        primary_spec = TaskSpec("proof-t1", "proof", "own", args.strategy_mode,
                                args.execution_mode, risk_override,
                                parse_opt_decimal(args.max_notional_per_order))
        row = {
            "bar": k,
            "openTime": iso_z(bar["openTime"]),
            "closeTime": iso_z(bar["openTime"] + BAR),
            "close": dec_text(bar["close"]),
            "macd": macd,
            "atr": float(atr),
            "minimal": risk_expectation(min_spec, bar["close"], atr),
            "minimalMax200": risk_expectation(max_spec, bar["close"], atr),
            "explicitStop": risk_expectation(explicit_spec, bar["close"], atr),
            "primary": risk_expectation(primary_spec, bar["close"], atr),
        }
        row["ok"] = (macd["cross"] == expect)
        proof_rows.append(row)
    failures: list[str] = []
    for row in proof_rows:
        if not row["ok"]:
            failures.append(f"bar#{row['bar']} 交叉 {row['macd']['cross']} != 预期 {expected_cross(row['bar'])}")
        stop_pct = row["minimal"]["distance"] / dec_of(row["close"]) * Decimal("100")
        if stop_pct > Decimal("8") or stop_pct <= 0:
            failures.append(f"bar#{row['bar']} ATR 止损幅度 {stop_pct:.2f}% 超出 max_stop_pct 8%")
        if row["bar"] % 2 == 1 and not row["minimal"]["convergenceRequired"]:
            failures.append(f"bar#{row['bar']} 最小信号收敛前名义 {row['minimal']['beforeNotional']} 未超过层级额度 240")
        if row["bar"] % 2 == 1 and not row["minimalMax200"]["convergenceRequired"]:
            failures.append(f"bar#{row['bar']} maxNotional=200 场景未触发收敛")
        if row["explicitStop"]["convergenceRequired"]:
            failures.append(f"bar#{row['bar']} 显式 5% 止损不应触发收敛")
        if row["minimal"]["beforeNotional"] > MARGIN_CAP_NOTIONAL:
            failures.append(f"bar#{row['bar']} 最小信号名义模型异常")
    if any(row["macd"]["signal"] is None for row in proof_rows):
        failures.append("存在无信号的 live 根")
    return {
        "boundary": iso_z(boundary),
        "bars": bars,
        "warmupBars": WARMUP_BARS,
        "liveBars": bars,
        "sameUtcDay": len({bar["openTime"].date() for bar in live}) == 1,
        "proof": proof_rows,
        "failures": failures,
        "ok": not failures,
    }


# ---------------------------------------------------------------------------
# 任务规格 / 运行模型 / 检查记录
# ---------------------------------------------------------------------------


@dataclass
class TaskSpec:
    key: str
    name: str
    account_key: str
    strategy_mode: str
    execution_mode: str
    risk_pct: Decimal | None
    max_notional: Decimal | None
    source_mode: str = ""
    strategy_name: str = ""
    account_id: str | None = None
    strategy_id: str | None = None
    task_id: str | None = None
    subscription_id: str | None = None
    allocation_id: str | None = None
    enabled_at: datetime | None = None
    strategy_source: str | None = None

    @property
    def strategy_label(self) -> str:
        return self.source_mode or self.strategy_mode


@dataclass
class TaskModel:
    spec: TaskSpec
    open_count: int = 0
    has_long: bool = False
    last_open_qty: Decimal | None = None
    seen_signal_ids: set[Any] = field(default_factory=set)
    seen_plan_ids: set[str] = field(default_factory=set)
    seen_order_ids: set[str] = field(default_factory=set)
    seen_fill_ids: set[Any] = field(default_factory=set)
    seen_shadow_ids: set[str] = field(default_factory=set)
    logs_json_checked: set[str] = field(default_factory=set)
    convergence_plans_checked: set[str] = field(default_factory=set)
    detailed_plans: dict[str, dict[str, Any]] = field(default_factory=dict)


CHECKS: list[dict[str, Any]] = []


def add_check(name: str, ok: bool, detail: str = "", tags: tuple[str, ...] = (),
              task: str | None = None, bar: int | None = None) -> bool:
    item = {"name": name, "ok": bool(ok), "detail": detail, "tags": list(tags),
            "task": task, "bar": bar}
    CHECKS.append(item)
    mark = "PASS" if ok else "FAIL"
    line = f"[{mark}] {name}"
    if task:
        line += f" ({task})"
    if bar is not None:
        line += f" bar#{bar}"
    if not ok or detail:
        line += f"：{detail}"
    print(line, flush=True)
    return bool(ok)


def log(message: str) -> None:
    print(f"[{utc_now().strftime('%H:%M:%S')}Z] {message}", flush=True)


def safe_json(text: Any) -> dict[str, Any]:
    if isinstance(text, dict):
        return text
    if not isinstance(text, str) or not text.strip():
        return {}
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        return {}


# ---------------------------------------------------------------------------
# HTTP 读取与快照
# ---------------------------------------------------------------------------


def fetch_page(api: plc.ApiClient, task_id: str, tab: str, size: int = 100) -> dict[str, Any]:
    page = api.get(f"{plc.TASKS_PATH}/{task_id}/{tab}?page=0&size={size}")
    if not isinstance(page, dict):
        raise plc.RunFailure(f"/{tab} 返回类型异常：{type(page).__name__}")
    return page


def fetch_light(api: plc.ApiClient, spec: TaskSpec) -> dict[str, list[dict[str, Any]]]:
    result = {}
    for tab in TABS:
        page = fetch_page(api, spec.task_id or "", tab)
        items = page.get("items") or []
        result[tab] = [item for item in items if isinstance(item, dict)]
    return result


def task_snapshot_summary(state: dict[str, Any]) -> dict[str, Any]:
    task = state.get("task") if isinstance(state.get("task"), dict) else {}
    out: dict[str, Any] = {
        "task": {k: task.get(k) for k in ("publicId", "status", "enabled", "ordersCount",
                                          "blockedCount", "riskPct", "maxNotionalPerOrder",
                                          "executionMode", "allocationPublicId", "updatedAt")},
        "counts": {},
    }
    for tab in TABS:
        out["counts"][tab] = len(state.get(tab) or [])
    for tab in ("signals", "plans", "orders", "fills", "positions", "shadow-orders", "logs"):
        items = state.get(tab)
        if items is not None:
            out[tab] = items
    if state.get("planDetails"):
        out["planDetails"] = state["planDetails"]
    return out


def fetch_full_state(api: plc.ApiClient, spec: TaskSpec,
                     plan_cache: dict[str, dict[str, Any]]) -> dict[str, Any]:
    task_id = spec.task_id or ""
    state: dict[str, Any] = {"task": api.get(f"{plc.TASKS_PATH}/{task_id}"), "planDetails": {}}
    for tab in TABS + ("logs",):
        page = fetch_page(api, task_id, tab)
        state[tab] = [item for item in (page.get("items") or []) if isinstance(item, dict)]
    for plan in state["plans"]:
        pid = str(plan.get("publicId"))
        if pid not in plan_cache:
            detail = api.get(f"/api/v1/position-plans/{pid}")
            computed = safe_json(detail.get("computed"))
            plan_input = safe_json(detail.get("input"))
            verdict = safe_json(detail.get("verdict"))
            plan_cache[pid] = {
                "publicId": pid,
                "status": detail.get("status"),
                "executionNote": detail.get("executionNote"),
                "orderPublicId": detail.get("orderPublicId"),
                "input": {k: plan_input.get(k) for k in ("entry", "stop", "target", "period",
                                                         "leverage", "side", "riskPct", "stopMode")},
                "computed": {
                    k: computed.get(k) for k in
                    ("riskBudget", "riskPct", "stopDistance", "stopPct", "qty", "notional",
                     "margin", "marginUsagePct", "exposureMultiple", "rr", "fees", "converged")
                } | {"convergence": computed.get("convergence")},
                "verdict": {
                    "allowed": verdict.get("allowed"),
                    "blockingFailures": [
                        {"code": c.get("code"), "detail": c.get("detail")}
                        for c in (verdict.get("checks") or [])
                        if isinstance(c, dict) and c.get("pass") is False and c.get("blocking") is True
                    ],
                },
            }
        state["planDetails"][pid] = plan_cache[pid]
    return state


# ---------------------------------------------------------------------------
# 期望模型
# ---------------------------------------------------------------------------


def convergence_requirement(spec: TaskSpec, entry: Decimal, atr: Decimal) -> dict[str, Any]:
    return risk_expectation(spec, entry, atr)


def compute_expectation(spec: TaskSpec, model: TaskModel, cross: str,
                        entry: Decimal, atr: Decimal) -> dict[str, Any]:
    golden = cross == "GOLDEN"
    exp: dict[str, Any] = {
        "signal_side": "BUY" if golden else "SELL",
        "plan": None,
        "order": None,
        "fills_delta": 0,
        "shadow": None,
        "position_state": "EMPTY",
        "conv": None,
        "apply_golden_fill_tag": False,
        "apply_dead_close_tag": False,
        "apply_daily_cap_tag": False,
        "apply_layer_tag": False,
        "apply_max_tag": False,
    }
    conv_req = convergence_requirement(spec, entry, atr)
    if spec.execution_mode == "MANUAL":
        if model.open_count < 3:
            exp["plan"] = {
                "side": "LONG" if golden else "SHORT",
                "status": "DRAFT",
                "kind": "OPEN" if golden else "OPEN_SHORT",
                "executionNoteContains": None,
            }
            exp["conv"] = conv_req if golden else None
            exp["shadow"] = {"reason": "MANUAL", "detailContains": None,
                             "side": "LONG" if golden else "SHORT"}
            model.open_count += 1
        else:
            exp["shadow"] = {"reason": "PLAN_REJECTED", "detailContains": "DAILY_SIGNAL_LIMIT",
                             "side": "LONG" if golden else "SHORT"}
        return exp

    if golden:
        if model.open_count < 3:
            exp["plan"] = {
                "side": "LONG", "status": "EXECUTED", "kind": "OPEN",
                "executionNoteContains": None,
            }
            exp["order"] = {"side": "BUY", "direction": "LONG", "effect": "OPEN"}
            exp["fills_delta"] = 1
            exp["position_state"] = "LONG"
            exp["conv"] = conv_req
            exp["apply_golden_fill_tag"] = True
            if conv_req["convergenceRequired"]:
                if spec.max_notional is not None and spec.max_notional <= DEFAULT_LAYER_CAP:
                    exp["apply_max_tag"] = True
                if spec.max_notional is None and spec.risk_pct is None and spec.strategy_mode == "minimal":
                    exp["apply_layer_tag"] = True
            model.open_count += 1
            model.has_long = True
        else:
            exp["shadow"] = {"reason": "PLAN_REJECTED", "detailContains": "DAILY_SIGNAL_LIMIT",
                             "side": "LONG"}
            exp["position_state"] = "LONG" if model.has_long else "EMPTY"
    else:
        if model.has_long:
            exp["order"] = {"side": "SELL", "direction": "LONG", "effect": "CLOSE"}
            exp["fills_delta"] = 1
            exp["apply_dead_close_tag"] = True
            model.has_long = False
            if model.open_count < 3:
                exp["plan"] = {
                    "side": "SHORT", "status": "DRAFT", "kind": "REVERSAL_DRAFT",
                    "executionNoteContains": "等待人工确认",
                }
            else:
                exp["shadow"] = {"reason": "PLAN_REJECTED",
                                 "detailContains": "DAILY_SIGNAL_LIMIT", "side": "SHORT"}
                exp["apply_daily_cap_tag"] = True
        else:
            if model.open_count < 3:
                # AUTO 6..8 根锯齿不会出现；明确失败避免静默漏判
                exp["plan"] = {
                    "side": "SHORT", "status": "EXECUTED", "kind": "OPEN_SHORT",
                    "executionNoteContains": None,
                }
                exp["conv"] = conv_req
                exp["order"] = {"side": "SELL", "direction": "SHORT", "effect": "OPEN"}
                exp["fills_delta"] = 1
                exp["position_state"] = "SHORT"
                model.open_count += 1
            else:
                exp["shadow"] = {"reason": "PLAN_REJECTED",
                                 "detailContains": "DAILY_SIGNAL_LIMIT", "side": "SHORT"}
    return exp


def new_items(items: list[dict[str, Any]], seen: set[Any], key: str = "publicId") -> list[dict[str, Any]]:
    return [item for item in items if item.get(key) not in seen]


def task_ready(model: TaskModel, exp: dict[str, Any], open_time: datetime,
               light: dict[str, list[dict[str, Any]]]) -> bool:
    signals = new_items(light["signals"], model.seen_signal_ids, key="id")
    if len(signals) != 1:
        return False
    signal = signals[0]
    try:
        if plc.parse_instant(signal.get("barTime")) != open_time:
            return False
    except ValueError:
        return False
    if signal.get("side") != exp["signal_side"]:
        return False

    plans = new_items(light["plans"], model.seen_plan_ids)
    if exp["plan"]:
        if len(plans) != 1:
            return False
        plan = plans[0]
        if plan.get("status") != exp["plan"]["status"] or plan.get("side") != exp["plan"]["side"]:
            return False
        if exp["plan"].get("executionNoteContains") and exp["plan"]["executionNoteContains"] not in (plan.get("executionNote") or ""):
            return False
    elif len(plans) != 0:
        return False

    orders = new_items(light["orders"], model.seen_order_ids)
    fills = new_items(light["fills"], model.seen_fill_ids, key="id")
    if exp["order"]:
        if len(orders) != 1:
            return False
        order = orders[0]
        if order.get("status") != "FILLED":
            return False
        if (order.get("side") != exp["order"]["side"]
                or order.get("direction") != exp["order"]["direction"]
                or order.get("positionEffect") != exp["order"]["effect"]):
            return False
        if exp["plan"] and exp["order"]["effect"] == "OPEN":
            if str(order.get("publicId")) != str(plans[0].get("orderPublicId")):
                return False
        if not any(str(fill.get("orderPublicId")) == str(order.get("publicId")) for fill in fills):
            return False
    else:
        if orders or fills:
            return False

    positions = light["positions"]
    if exp["position_state"] in ("LONG", "SHORT"):
        if len(positions) != 1 or positions[0].get("side") != exp["position_state"]:
            return False
    elif positions:
        return False

    shadows = new_items(light["shadows"] if "shadows" in light else light["shadow-orders"],
                        model.seen_shadow_ids)
    if exp["shadow"]:
        if len(shadows) != 1:
            return False
        shadow = shadows[0]
        if shadow.get("reason") != exp["shadow"]["reason"]:
            return False
        if exp["shadow"].get("detailContains") and exp["shadow"]["detailContains"] not in (shadow.get("reasonDetail") or ""):
            return False
    elif shadows:
        return False
    return True


# ---------------------------------------------------------------------------
# 每根 K 线断言
# ---------------------------------------------------------------------------


def check_plan_convergence(
    spec: TaskSpec, model: TaskModel, exp: dict[str, Any], plan_item: dict[str, Any],
    plan_detail: dict[str, Any], state: dict[str, Any], bar: int,
) -> bool:
    pid = str(plan_item.get("publicId"))
    computed = plan_detail.get("computed") or {}
    conv = computed.get("convergence")
    req = exp["conv"]
    qty = dec_of(computed.get("qty"))
    notional = dec_of(computed.get("notional"))
    ok_all = True
    if not qty > 0 or not notional > 0:
        ok_all &= add_check(f"bar#{bar}.{spec.key}.plan_qty_positive", False,
                            f"qty={qty} notional={notional}", task=spec.key, bar=bar)
    if req is None:
        return ok_all
    cap = req["cap"]
    if req["convergenceRequired"]:
        tags = []
        if exp["apply_layer_tag"]:
            tags.append(TAG_LAYER)
        if exp["apply_max_tag"]:
            tags.append(TAG_MAX)
        if not isinstance(conv, dict) or conv.get("converged") is not True:
            ok_all &= add_check(f"bar#{bar}.{spec.key}.convergence_present", False,
                                f"computed.convergence={conv!r}; 期望有效上限 {cap}", task=spec.key, bar=bar)
            return ok_all
        ok_all &= add_check(f"bar#{bar}.{spec.key}.convergence_reason",
                            req["reason"] in str(conv.get("reason", "")),
                            f"reason={conv.get('reason')} 期望包含 {req['reason']}", tags=tuple(tags),
                            task=spec.key, bar=bar)
        ok_all &= add_check(f"bar#{bar}.{spec.key}.convergence_layer",
                            conv.get("layer") == "SATELLITE",
                            f"layer={conv.get('layer')}", tags=tuple(tags), task=spec.key, bar=bar)
        eff = dec_of(conv.get("effectiveMaxNotional"))
        ok_all &= add_check(f"bar#{bar}.{spec.key}.convergence_effective_cap",
                            eff == cap,
                            f"effectiveMaxNotional={eff} 期望 {cap}", tags=tuple(tags),
                            task=spec.key, bar=bar)
        before_n = dec_of(conv.get("beforeNotional"))
        after_n = dec_of(conv.get("afterNotional"))
        before_q = dec_of(conv.get("beforeQty"))
        after_q = dec_of(conv.get("afterQty"))
        cond = (before_q > after_q and before_n > after_n and after_n <= cap
                and notional <= cap and eff == cap)
        ok_all &= add_check(f"bar#{bar}.{spec.key}.convergence_only_shrinks",
                            cond,
                            f"beforeQty={before_q} afterQty={after_q} beforeNotional={before_n} "
                            f"afterNotional={after_n} computedNotional={notional} cap={cap}",
                            tags=tuple(tags), task=spec.key, bar=bar)
        note = plan_detail.get("executionNote") or plan_item.get("executionNote") or ""
        note_ok = ("收敛" in note and "SATELLITE" in note
                   and money2(after_n) in note and money2(cap) in note)
        ok_all &= add_check(f"bar#{bar}.{spec.key}.convergence_execution_note", note_ok,
                            f"executionNote={note}", tags=tuple(tags), task=spec.key, bar=bar)
        if pid not in model.logs_json_checked:
            logs = state.get("logs") or []
            matched = [lg for lg in logs if lg.get("event") == "PLAN_CONVERGED"
                       and "SATELLITE" in (lg.get("message") or "")
                       and money2(after_n) in (lg.get("message") or "")]
            ok_all &= add_check(f"bar#{bar}.{spec.key}.convergence_task_log",
                                bool(matched),
                                f"期望 PLAN_CONVERGED 日志含 SATELLITE 与 {money2(after_n)}；"
                                f"现有 events={[lg.get('event') for lg in logs]}",
                                tags=tuple(tags), task=spec.key, bar=bar)
            if matched:
                model.logs_json_checked.add(pid)
        model.convergence_plans_checked.add(pid)
    else:
        ok_all &= add_check(f"bar#{bar}.{spec.key}.no_unexpected_convergence",
                            conv is None,
                            f"收敛前名义 {req['beforeNotional']} ≤ 上限 {cap}，不应记录 convergence，实际 {conv!r}",
                            task=spec.key, bar=bar)
        ok_all &= add_check(f"bar#{bar}.{spec.key}.notional_within_cap",
                            notional <= cap,
                            f"notional={notional} cap={cap}", task=spec.key, bar=bar)
    return ok_all


def record_position_cap(spec: TaskSpec, exp: dict[str, Any], plan_item: dict[str, Any] | None,
                        position: dict[str, Any], bar: int) -> bool:
    qty = dec_of(position.get("quantity"))
    avg = dec_of(position.get("avgPrice"))
    notional = qty * avg
    cap = DEFAULT_LAYER_CAP
    if spec.max_notional is not None:
        cap = min(cap, spec.max_notional)
    tags = []
    if exp.get("apply_layer_tag"):
        tags.append(TAG_LAYER)
    if exp.get("apply_max_tag") or (spec.max_notional is not None and spec.strategy_mode == "minimal"):
        tags.append(TAG_MAX)
    if exp.get("apply_golden_fill_tag"):
        tags.append(TAG_GOLDEN)
    if plan_item is not None and plan_item.get("qty"):
        plan_qty = dec_of(plan_item.get("qty"))
        if abs(plan_qty - qty) > Decimal("0.00000001"):
            add_check(f"bar#{bar}.{spec.key}.position_qty_matches_plan", False,
                      f"position qty={qty} plan qty={plan_qty}", task=spec.key, bar=bar)
            return False
    return add_check(f"bar#{bar}.{spec.key}.position_notional_cap",
                     notional > 0 and notional <= cap + Decimal("0.00000001"),
                     f"qty={qty} avgPrice={avg} notional={notional} cap={cap}",
                     tags=tuple(tags), task=spec.key, bar=bar)


def assert_bar_task(
    spec: TaskSpec, model: TaskModel, exp: dict[str, Any], state: dict[str, Any],
    open_time: datetime, close_time: datetime, ingest_at: datetime, ingest_delay: float,
    bar: int,
) -> bool:
    ok_bar = True
    signal_items = new_items(state["signals"], model.seen_signal_ids, key="id")
    plan_items = new_items(state["plans"], model.seen_plan_ids)
    order_items = new_items(state["orders"], model.seen_order_ids)
    fill_items = new_items(state["fills"], model.seen_fill_ids, key="id")
    shadow_items = new_items(state["shadows"] if "shadows" in state else state["shadow-orders"],
                             model.seen_shadow_ids)

    # 1) 信号 + 新鲜度
    sig_ok = len(signal_items) == 1
    signal = signal_items[0] if signal_items else {}
    if sig_ok:
        try:
            sig_time = plc.parse_instant(signal.get("barTime"))
            sig_ok = sig_time == open_time and signal.get("side") == exp["signal_side"]
        except ValueError:
            sig_ok = False
    ok_bar &= add_check(f"bar#{bar}.{spec.key}.signal", sig_ok,
                        f"new signals={len(signal_items)} latest={signal.get('side')}@{signal.get('barTime')} "
                        f"期望 {exp['signal_side']}@{iso_z(open_time)}",
                        task=spec.key, bar=bar)
    if sig_ok:
        created = plc.parse_instant(signal.get("createdAt"))
        age = (created - close_time).total_seconds()
        fresh_ok = (-2.0 <= age <= 300.0)
        ok_bar &= add_check(f"bar#{bar}.{spec.key}.signal_freshness",
                            fresh_ok and ingest_delay <= 300.0,
                            f"createdAt-close={age:.1f}s ingest-close={ingest_delay:.1f}s（上限 300s）",
                            tags=(TAG_FRESH,), task=spec.key, bar=bar)
    else:
        ok_bar &= add_check(f"bar#{bar}.{spec.key}.signal_freshness", False, "信号缺失",
                            tags=(TAG_FRESH,), task=spec.key, bar=bar)

    # 2) 计划
    expected_plan = exp["plan"]
    if expected_plan:
        if len(plan_items) != 1:
            ok_bar &= add_check(f"bar#{bar}.{spec.key}.plan_created", False,
                                f"期望 1 份计划，实际 {len(plan_items)}", task=spec.key, bar=bar)
        else:
            plan_item = plan_items[0]
            pid = str(plan_item.get("publicId"))
            plan_detail = (state.get("planDetails") or {}).get(pid) or {}
            side_ok = plan_item.get("side") == expected_plan["side"]
            status_ok = plan_item.get("status") == expected_plan["status"]
            note_expected = expected_plan.get("executionNoteContains")
            note_ok = note_expected is None or note_expected in (plan_item.get("executionNote") or "")
            kind = expected_plan["kind"]
            plan_tags: list[str] = []
            if kind == "OPEN" and exp["apply_golden_fill_tag"]:
                plan_tags.append(TAG_GOLDEN)
            if kind == "REVERSAL_DRAFT":
                plan_tags.append(TAG_DEAD)
            if kind in ("OPEN", "OPEN_SHORT"):
                plan_tags.extend([t for t in (TAG_LAYER if exp["apply_layer_tag"] else None,
                                               TAG_MAX if exp["apply_max_tag"] else None) if t])
            ok_bar &= add_check(f"bar#{bar}.{spec.key}.plan_attributes",
                                side_ok and status_ok and note_ok,
                                f"side={plan_item.get('side')}/{expected_plan['side']} "
                                f"status={plan_item.get('status')}/{expected_plan['status']} "
                                f"executionNote={plan_item.get('executionNote')!r}",
                                tags=tuple(plan_tags), task=spec.key, bar=bar)
            if kind == "REVERSAL_DRAFT":
                ok_bar &= add_check(f"bar#{bar}.{spec.key}.reversal_plan_waits_manual",
                                    plan_item.get("status") == "DRAFT"
                                    and "等待人工确认" in (plan_item.get("executionNote") or ""),
                                    f"status={plan_item.get('status')} note={plan_item.get('executionNote')!r}",
                                    tags=(TAG_DEAD,), task=spec.key, bar=bar)
            if kind in ("OPEN", "OPEN_SHORT"):
                ok_bar &= check_plan_convergence(spec, model, exp, plan_item, plan_detail, state, bar)
            if kind == "REVERSAL_DRAFT":
                # R35-1 收敛跳过反向待人工确认草稿（避免旧仓未平仓时按 0 额度把草稿打成拒绝）
                computed = plan_detail.get("computed") or {}
                ok_bar &= add_check(f"bar#{bar}.{spec.key}.reversal_draft_computed",
                                    dec_of(computed.get("qty")) > 0,
                                    f"computed={computed.get('qty')}", task=spec.key, bar=bar)
    else:
        ok_bar &= add_check(f"bar#{bar}.{spec.key}.no_plan", len(plan_items) == 0,
                            f"期望 0 份计划，实际 {len(plan_items)}", task=spec.key, bar=bar)

    # 3) 订单 / 成交 / 持仓
    expected_order = exp["order"]
    plan_item = plan_items[0] if len(plan_items) == 1 else None
    if expected_order:
        if len(order_items) != 1:
            ok_bar &= add_check(f"bar#{bar}.{spec.key}.order_created", False,
                                f"期望 1 笔订单，实际 {len(order_items)}", task=spec.key, bar=bar)
        else:
            order = order_items[0]
            order_ok = (order.get("status") == "FILLED"
                        and order.get("side") == expected_order["side"]
                        and order.get("direction") == expected_order["direction"]
                        and order.get("positionEffect") == expected_order["effect"])
            order_tags: list[str] = []
            if expected_order["effect"] == "OPEN" and exp["apply_golden_fill_tag"]:
                order_tags.append(TAG_GOLDEN)
            if expected_order["effect"] == "CLOSE" and exp["apply_dead_close_tag"]:
                order_tags.append(TAG_DEAD)
            if exp["apply_daily_cap_tag"] and expected_order["effect"] == "CLOSE":
                order_tags.append(TAG_DAILY)
            ok_bar &= add_check(f"bar#{bar}.{spec.key}.order_filled",
                                order_ok,
                                f"status={order.get('status')} side={order.get('side')} dir={order.get('direction')} "
                                f"effect={order.get('positionEffect')} qty={order.get('quantity')} "
                                f"price={order.get('price')}",
                                tags=tuple(order_tags), task=spec.key, bar=bar)
            matching_fills = [f for f in fill_items
                              if str(f.get("orderPublicId")) == str(order.get("publicId"))]
            fill_ok = len(matching_fills) >= 1 and all(
                dec_of(f.get("quantity")) > 0 for f in matching_fills)
            ok_bar &= add_check(f"bar#{bar}.{spec.key}.fill_recorded", fill_ok,
                                f"fills={matching_fills}", tags=tuple(order_tags),
                                task=spec.key, bar=bar)
            if expected_order["effect"] == "OPEN" and plan_item is not None:
                plan_qty = dec_of(plan_item.get("qty"))
                order_qty = dec_of(order.get("quantity"))
                ok_bar &= add_check(f"bar#{bar}.{spec.key}.order_qty_matches_plan",
                                    abs(plan_qty - order_qty) <= Decimal("0.00000001"),
                                    f"plan qty={plan_qty} order qty={order_qty}",
                                    tags=tuple(order_tags), task=spec.key, bar=bar)
                model.last_open_qty = order_qty
            if expected_order["effect"] == "CLOSE" and model.last_open_qty is not None:
                close_qty = dec_of(order.get("quantity"))
                ok_bar &= add_check(f"bar#{bar}.{spec.key}.close_qty_matches_open",
                                    abs(close_qty - model.last_open_qty) <= Decimal("0.00000001"),
                                    f"open qty={model.last_open_qty} close qty={close_qty}",
                                    tags=tuple(order_tags), task=spec.key, bar=bar)
    else:
        no_order_ok = len(order_items) == 0 and len(fill_items) == 0
        ok_bar &= add_check(f"bar#{bar}.{spec.key}.no_order", no_order_ok,
                            f"orders={len(order_items)} fills={len(fill_items)}",
                            task=spec.key, bar=bar)

    if exp["position_state"] in ("LONG", "SHORT"):
        positions = state["positions"]
        pos_ok = len(positions) == 1 and positions[0].get("side") == exp["position_state"]
        ok_bar &= add_check(f"bar#{bar}.{spec.key}.position_long",
                            pos_ok,
                            f"positions={[(p.get('side'), p.get('quantity')) for p in positions]}",
                            tags=(TAG_GOLDEN,) if exp["apply_golden_fill_tag"] else (),
                            task=spec.key, bar=bar)
        if pos_ok:
            pos_tags: list[str] = []
            if exp["apply_golden_fill_tag"]:
                pos_tags.append(TAG_GOLDEN)
            if exp["apply_layer_tag"]:
                pos_tags.append(TAG_LAYER)
            if exp["apply_max_tag"]:
                pos_tags.append(TAG_MAX)
            cap_ok = record_position_cap(spec, exp, plan_item, positions[0], bar)
            # 已有 record_position_cap 添加了带标签检查；将 bar 级别的 golden/dead 汇总依赖它
            ok_bar &= cap_ok
        else:
            ok_bar &= add_check(f"bar#{bar}.{spec.key}.position_notional_cap", False,
                                "持仓缺失或方向不符", task=spec.key, bar=bar)
    elif exp["apply_dead_close_tag"] or exp["apply_daily_cap_tag"]:
        pos_empty = len(state["positions"]) == 0
        tags = []
        if exp["apply_dead_close_tag"]:
            tags.append(TAG_DEAD)
        if exp["apply_daily_cap_tag"]:
            tags.append(TAG_DAILY)
        ok_bar &= add_check(f"bar#{bar}.{spec.key}.position_closed", pos_empty,
                            f"positions={[(p.get('side'), p.get('quantity')) for p in state['positions']]}",
                            tags=tuple(tags), task=spec.key, bar=bar)
    else:
        ok_bar &= add_check(f"bar#{bar}.{spec.key}.position_empty",
                            len(state["positions"]) == 0,
                            f"positions={len(state['positions'])}", task=spec.key, bar=bar)

    # 4) 影子（开仓被每日上限拒绝 / MANUAL）
    expected_shadow = exp["shadow"]
    if expected_shadow:
        if len(shadow_items) != 1:
            ok_bar &= add_check(f"bar#{bar}.{spec.key}.shadow_recorded", False,
                                f"期望 1 条影子，实际 {len(shadow_items)}", task=spec.key, bar=bar)
        else:
            shadow = shadow_items[0]
            detail_expected = expected_shadow.get("detailContains")
            shadow_ok = (shadow.get("reason") == expected_shadow["reason"]
                         and (detail_expected is None
                              or detail_expected in (shadow.get("reasonDetail") or "")))
            if expected_shadow.get("side"):
                shadow_ok = shadow_ok and shadow.get("side") == expected_shadow["side"]
            tags: list[str] = []
            if (exp["apply_daily_cap_tag"] and expected_shadow["reason"] == "PLAN_REJECTED"):
                tags.append(TAG_DAILY)
            ok_bar &= add_check(f"bar#{bar}.{spec.key}.shadow_reason", shadow_ok,
                                f"reason={shadow.get('reason')} side={shadow.get('side')} "
                                f"detail={shadow.get('reasonDetail')!r}",
                                tags=tuple(tags), task=spec.key, bar=bar)
    else:
        ok_bar &= add_check(f"bar#{bar}.{spec.key}.no_shadow", len(shadow_items) == 0,
                            f"shadows={[(s.get('reason'), s.get('reasonDetail')) for s in shadow_items]}",
                            task=spec.key, bar=bar)

    # 更新已见 ID 集合（为下一根 K 线做增量判定）
    model.seen_signal_ids.update(item.get("id") for item in state["signals"])
    model.seen_plan_ids.update(str(item.get("publicId")) for item in state["plans"])
    model.seen_order_ids.update(str(item.get("publicId")) for item in state["orders"])
    model.seen_fill_ids.update(item.get("id") for item in state["fills"])
    model.seen_shadow_ids.update(str(item.get("publicId")) for item in state["shadow-orders"])
    return bool(ok_bar)


# ---------------------------------------------------------------------------
# 实跑
# ---------------------------------------------------------------------------


def build_task_specs(args: argparse.Namespace) -> list[TaskSpec]:
    overrides = args.strategy_source
    risk_pct = parse_opt_decimal(args.risk_pct)
    max_notional = parse_opt_decimal(args.max_notional_per_order)
    specs = [TaskSpec(
        key="t1",
        name="MACD cross T1 OWN " + args.strategy_mode,
        account_key="own",
        strategy_mode=args.strategy_mode,
        execution_mode=args.execution_mode,
        risk_pct=risk_pct,
        max_notional=max_notional,
        source_mode=("override" if overrides else args.strategy_mode),
    )]
    if args.scenario == "full":
        specs.append(TaskSpec(
            key="t2",
            name="MACD cross T2 CRYPTO explicit-stop",
            account_key="crypto",
            strategy_mode="explicit-stop",
            execution_mode=args.execution_mode,
            risk_pct=None,
            max_notional=None,
            source_mode=("override" if overrides else "explicit-stop"),
        ))
        specs.append(TaskSpec(
            key="t3",
            name="MACD cross T3 OWN maxNotional=200",
            account_key="own2",
            strategy_mode="minimal",
            execution_mode=args.execution_mode,
            risk_pct=None,
            max_notional=Decimal("200"),
            source_mode=("override" if overrides else "minimal"),
        ))
    return specs


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="MACD(12,26,9) 金叉买/死叉卖 × BINANCE:SWAP:ETH-USDT 5m × PAPER 端到端回归（R35-4）",
        epilog="实跑仅访问 API_BASE（必须 loopback）+ 环境变量 TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET；"
               "--dry-run 离线用内置 MACD 公式与 ATR 验证锯齿序列和断言前提。",
    )
    parser.add_argument("--strategy-mode", choices=("minimal", "explicit-stop"), default="minimal",
                        help="T1 策略模式：minimal=只带 side/strength（ATR 回退止损）；"
                             "explicit-stop=带 5%% 止损/15%% 止盈（默认 minimal）")
    parser.add_argument("--risk-pct", default=None,
                        help="T1 交易 riskPct（字符串十进制；省略=默认）")
    parser.add_argument("--max-notional-per-order", default=None,
                        help="T1 交易 maxNotionalPerOrder（字符串十进制；省略=默认）")
    parser.add_argument("--execution-mode", choices=("AUTO", "MANUAL"), default="AUTO",
                        help="交易执行模式（默认 AUTO；MANUAL 仅验证人工计划/每日上限影子，跳过自动成交类断言）")
    parser.add_argument("--scenario", choices=("full", "single"), default="full",
                        help="full=三任务并行覆盖两类账户/两种策略/层级额度与 maxNotional（默认）；single=仅 T1")
    parser.add_argument("--bars", type=int, default=6,
                        help="live 锯齿 K 线数量（6..8，默认 6；每根 5m）")
    parser.add_argument("--strategy-source", default=None,
                        help="可选：覆盖策略源码文件（须调用 ctx[\"indicator\"](\"<指标名>\") 且不传参，"
                             "支持 __IND__/__INDICATOR_NAME__/{indicator_name} 占位符）")
    parser.add_argument("--out", default=None,
                        help=f"证据输出目录（实跑默认 E2E_OUT_DIR 或 ./{DEFAULT_OUT_DIR}，写 evidence.json 与 run.log；"
                             "--dry-run 只有在显式给出 --out 时写 dry-run-evidence.json）")
    parser.add_argument("--dry-run", action="store_true",
                        help="离线校验锯齿序列 MACD/ATR/收敛前提并输出证明，不访问网络")
    parser.add_argument("--min-lead-sec", type=float, default=60.0,
                        help="边界对齐最小提前量（秒，默认 60，仅实跑；合法窗口要求 min_lead_sec <= lead <= 295s，"
                             "即距下一 5m 边界至少 60s 且最后预热 K 线收盘至少过去 5s；参数可覆盖）")
    parser.add_argument("--wait-timeout", type=float,
                        default=float(os.environ.get("WAIT_TIMEOUT_SEC", str(DEFAULT_WAIT_TIMEOUT))),
                        help="每根 K 线等待信号/成交/影子的上限秒数（默认 150 或 WAIT_TIMEOUT_SEC）")
    return parser.parse_args(argv)


def run_dry(args: argparse.Namespace) -> int:
    result = offline_proof(args)
    indicator_placeholder = "MACD 副本"
    try:
        source_min, _ = generate_strategy_source("minimal", indicator_placeholder, args.strategy_source)
        source_exp, _ = generate_strategy_source("explicit-stop", indicator_placeholder, args.strategy_source)
        result["strategySources"] = {
            "minimalSha256": hashlib.sha256(source_min.encode("utf-8")).hexdigest(),
            "explicitStopSha256": hashlib.sha256(source_exp.encode("utf-8")).hexdigest(),
            "minimalCallsIndicatorWithoutParams": "ctx[\"indicator\"]" in source_min,
            "explicitStopCallsIndicatorWithoutParams": "ctx[\"indicator\"]" in source_exp,
        }
    except plc.EnvError as exc:
        result["failures"].append(str(exc))
        result["ok"] = False
    result["parameters"] = {
        "strategyMode": args.strategy_mode,
        "riskPct": args.risk_pct,
        "maxNotionalPerOrder": args.max_notional_per_order,
        "executionMode": args.execution_mode,
        "scenario": args.scenario,
        "bars": args.bars,
        "minLeadSec": args.min_lead_sec,
    }
    if not result["ok"]:
        print("[FAIL] 离线校验失败：")
        for failure in result["failures"]:
            print("  - " + failure)
        if args.out:
            write_json(Path(args.out).expanduser().resolve() / "dry-run-evidence.json", result)
        return 1
    print("离线验证通过（内置 MACD 12/26/9 公式 + ATR14 回退止损 + 收敛前提）：")
    for row in result["proof"]:
        m = row["macd"]
        print(f"  bar#{row['bar']} close={row['close']} prev Dif/Dea={m['prevDif']:.4f}/{m['prevDea']:.4f} "
              f"Dif/Dea={m['dif']:.4f}/{m['dea']:.4f} -> {m['cross']} ({m['signal']}) "
              f"ATR={row['atr']:.3f} stop={row['minimal']['distance']:.3f} "
              f"minimal beforeNotional={row['minimal']['beforeNotional']} cap={row['minimal']['cap']} "
              f"converge={row['minimal']['convergenceRequired']}"
              + (f" max200 before={row['minimalMax200']['beforeNotional']} cap={row['minimalMax200']['cap']}"
                 if row["bar"] % 2 == 1 else ""))
    if args.out:
        path = Path(args.out).expanduser().resolve() / "dry-run-evidence.json"
        write_json(path, result)
        print(f"dry-run 证据：{path}")
    print("DRY-RUN OK")
    return 0


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    tmp.replace(path)


class RunLog:
    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.handle = None
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.handle = path.open("a", encoding="utf-8")

    def write(self, message: str) -> None:
        if self.handle is not None:
            self.handle.write(message + "\n")
            self.handle.flush()

    def close(self) -> None:
        if self.handle is not None:
            self.handle.close()
            self.handle = None


def api_ingest_swap(ingest: plc.IngestClient, batch: list[dict[str, Any]]) -> tuple[int, Any]:
    body = {"venue": "BINANCE", "productType": "SWAP",
            "candles": [candle_payload(bar) for bar in batch]}
    return ingest._post(plc.CANDLES_PATH, body)


def candle_payload(bar: dict[str, Any]) -> dict[str, Any]:
    return {
        "symbol": SYMBOL,
        "interval": INTERVAL,
        "openTime": iso_z(bar["openTime"]),
        "open": dec_text(bar["open"]),
        "high": dec_text(bar["high"]),
        "low": dec_text(bar["low"]),
        "close": dec_text(bar["close"]),
        "volume": "100",
        "transport": "REST",
    }


def enable_task(api: plc.ApiClient, spec: TaskSpec) -> dict[str, Any]:
    status, body = api.call("POST", f"{plc.TASKS_PATH}/{spec.task_id}/enable", {})
    add_check(f"{spec.key}.enable_http", status == 200, f"status={status} body={body}",
              task=spec.key)
    task = body.get("task") if isinstance(body, dict) and isinstance(body.get("task"), dict) else body
    ok = (isinstance(body, dict) and body.get("ok") is True
          and isinstance(task, dict) and task.get("enabled") is True
          and task.get("status") == "RUNNING" and bool(task.get("allocationPublicId")))
    add_check(f"{spec.key}.enable_running", ok,
              f"ok={body.get('ok') if isinstance(body, dict) else None} "
              f"enabled={task.get('enabled') if isinstance(task, dict) else None} "
              f"status={task.get('status') if isinstance(task, dict) else None} "
              f"allocation={task.get('allocationPublicId') if isinstance(task, dict) else None}",
              task=spec.key)
    if not ok:
        raise plc.RunFailure(f"交易开启失败 {spec.key}: {body}")
    spec.allocation_id = str(task.get("allocationPublicId"))
    spec.enabled_at = plc.parse_instant(task.get("updatedAt"))
    detail = api.get(f"{plc.TASKS_PATH}/{spec.task_id}")
    add_check(f"{spec.key}.enabled_detail",
              detail.get("status") == "RUNNING" and detail.get("enabled") is True
              and int(detail.get("ordersCount") or 0) == 0,
              f"status={detail.get('status')} enabled={detail.get('enabled')} "
              f"ordersCount={detail.get('ordersCount')}", task=spec.key)
    return detail


def run_real(args: argparse.Namespace, evidence: dict[str, Any], log_handle: RunLog) -> int:
    started = utc_now()
    api_base = os.environ.get("API_BASE", DEFAULT_API_BASE).strip() or DEFAULT_API_BASE
    if not is_loopback(api_base):
        raise plc.EnvError(f"API_BASE 必须是 loopback（零外网约束）：{api_base}")
    secret = os.environ.get("TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET", "").strip()
    if not secret:
        raise plc.EnvError("缺少环境变量 TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET")
    if args.wait_timeout <= 0:
        raise plc.EnvError("--wait-timeout 必须大于 0")
    max_lead_sec = BAR.total_seconds() - BOUNDARY_CLOSE_MARGIN_SEC
    if args.min_lead_sec < 5 or args.min_lead_sec >= max_lead_sec:
        raise plc.EnvError(
            f"--min-lead-sec 必须满足 5 <= min_lead_sec < {max_lead_sec:.0f}"
            f"（合法窗口要求 min_lead_sec <= lead <= {max_lead_sec:.0f}s，"
            f"确保最后一根预热 K 线 closeTime 已过去至少 {BOUNDARY_CLOSE_MARGIN_SEC:.0f}s）；当前 {args.min_lead_sec}")
    bars = int(args.bars)
    if not 6 <= bars <= 8:
        raise plc.EnvError("--bars 必须在 6..8")

    specs = build_task_specs(args)
    models = {spec.key: TaskModel(spec=spec) for spec in specs}
    plan_cache: dict[str, dict[str, Any]] = {}
    evidence.update({
        "runId": started.strftime("%Y%m%dT%H%M%SZ"),
        "startedAt": iso_z(started),
        "apiBase": api_base,
        "instrument": INSTRUMENT,
        "interval": INTERVAL,
        "parameters": {
            "strategyMode": args.strategy_mode,
            "riskPct": args.risk_pct,
            "maxNotionalPerOrder": args.max_notional_per_order,
            "executionMode": args.execution_mode,
            "scenario": args.scenario,
            "bars": bars,
            "strategySource": args.strategy_source,
            "out": str(Path(args.out or os.environ.get("E2E_OUT_DIR") or DEFAULT_OUT_DIR).expanduser().resolve()),
        },
        "accounts": {},
        "objects": {},
        "bars": [],
        "riskResets": [],
        "checks": CHECKS,
    })

    api = plc.ApiClient(api_base)
    ingest = plc.IngestClient(api_base, secret)

    # 1) 签名自检（SWAP）
    status, payload = ingest._post(plc.CHECKPOINTS_PATH,
                                   {"venue": "BINANCE", "productType": "SWAP", "symbols": [SYMBOL]})
    log_handle.write(f"signature check (SWAP checkpoints) status={status}")
    add_check("signature_check_swap", status == 200 and isinstance(payload, dict),
              f"status={status} payload={str(payload)[:300]}")
    evidence["signatureCheck"] = {"status": status, "payload": payload}
    if status != 200:
        raise plc.RunFailure(f"签名自检失败：status={status} payload={payload}")

    # 2) 注册 + 两类 PAPER 账户
    suffix = "".join(secrets.choice(string.ascii_lowercase + string.digits) for _ in range(8))
    email = f"pir-r35-{started.strftime('%Y%m%d%H%M%S')}-{suffix}@tradepulse.local"
    password = "Pir-R35-pass-" + secrets.token_hex(6)
    api.register(email, password)
    evidence["email"] = plc.mask_email(email)
    log(f"[ok] 注册用户：{plc.mask_email(email)}")

    account_bodies = {
        "own": {"category": "OWN", "assetClass": "CRYPTO",
                "name": f"R35 MACD OWN {started.strftime('%H%M%S')}", "cash": "10000"},
        "crypto": {"category": "CRYPTO", "mode": "PAPER", "venue": "BINANCE",
                   "name": f"R35 MACD CRYPTO {started.strftime('%H%M%S')}", "cash": "10000"},
    }
    if any(spec.account_key == "own2" for spec in specs):
        account_bodies["own2"] = {"category": "OWN", "assetClass": "CRYPTO",
                                  "name": f"R35 MACD OWN2 {started.strftime('%H%M%S')}", "cash": "10000"}
    own_account_ok = lambda acc: (acc.get("category") == "OWN" and acc.get("mode") == "PAPER"
                                  and acc.get("assetClass") == "CRYPTO" and dec_of(acc.get("cash")) == ACCOUNT_CASH)
    account_checks = {
        "own": own_account_ok,
        "own2": own_account_ok,
        "crypto": lambda acc: (acc.get("category") == "CRYPTO" and acc.get("mode") == "PAPER"
                               and acc.get("venue") == "BINANCE" and dec_of(acc.get("cash")) == ACCOUNT_CASH),
    }
    for key, body in account_bodies.items():
        status, account = api.call("POST", "/api/v1/accounts", body)
        ok = status == 201 and isinstance(account, dict) and bool(account.get("publicId"))
        add_check(f"account.{key}.created", ok, f"status={status} body={str(account)[:300]}")
        if ok:
            fields_ok = account_checks[key](account)
            add_check(f"account.{key}.fields", fields_ok,
                      f"category={account.get('category')} mode={account.get('mode')} "
                      f"assetClass={account.get('assetClass')} venue={account.get('venue')} cash={account.get('cash')}")
            if not fields_ok:
                raise plc.RunFailure(f"账户字段不符 {key}: {account}")
            evidence["accounts"][key] = {
                "publicId": account.get("publicId"),
                "category": account.get("category"),
                "mode": account.get("mode"),
                "assetClass": account.get("assetClass"),
                "venue": account.get("venue"),
                "cash": account.get("cash"),
            }
        else:
            raise plc.RunFailure(f"创建账户失败 {key}: status={status}")

    # 3) 内置 MACD 模板 → 自定义指标复制
    status, template = api.call("GET", "/api/v1/custom-indicators/builtins/MACD/template")
    source_text = template.get("sourceText") if isinstance(template, dict) else None
    indicator_name = (template.get("suggestedName") if isinstance(template, dict) else None) or "MACD 副本"
    template_ok = (status == 200 and isinstance(source_text, str) and bool(source_text)
                   and bool(indicator_name))
    add_check("indicator.template_fetched", template_ok,
              f"status={status} suggestedName={indicator_name} sourceLen={len(source_text or '')}")
    if not template_ok:
        raise plc.RunFailure(f"内置 MACD 模板获取失败：status={status} body={template}")
    defaults_found = {}
    for key, value in (("fast", MACD_FAST), ("slow", MACD_SLOW), ("signal", MACD_SIGNAL)):
        defaults_found[key] = bool(re.search(
            rf'"key"\s*:\s*"{key}".*?"default"\s*:\s*{value}\b', source_text, re.S))
    add_check("indicator.template_defaults_12_26_9",
              all(defaults_found.values()) and "def compute" in source_text,
              f"found={defaults_found} paramsDeclared={all('\"key\": \"%s\"' % k in source_text for k in ('fast','slow','signal'))}")
    if not all(defaults_found.values()):
        raise plc.RunFailure("内置 MACD 模板默认参数不是 12/26/9")
    status, indicator = api.call("POST", "/api/v1/custom-indicators", {
        "name": indicator_name,
        "description": "内置 MACD 模板副本（R35-4 端到端回归）",
        "sourceText": source_text,
    })
    indicator_id = indicator.get("publicId") if isinstance(indicator, dict) else None
    indicator_ok = (status == 201 and bool(indicator_id)
                    and indicator.get("status") == "ACTIVE"
                    and not indicator.get("lastError"))
    add_check("indicator.copied_active", indicator_ok,
              f"status={status} state={indicator.get('status') if isinstance(indicator, dict) else None} "
              f"warmup={indicator.get('warmup') if isinstance(indicator, dict) else None} "
              f"lastError={indicator.get('lastError') if isinstance(indicator, dict) else None}")
    if not indicator_ok:
        raise plc.RunFailure(f"复制自定义 MACD 指标失败：status={status} body={indicator}")
    if int(indicator.get("warmup") or 0) < 250:
        add_check("indicator.warmup_covers_macd", False,
                  f"warmup={indicator.get('warmup')} < 250")
        raise plc.RunFailure("MACD 指标 warmup 不足 250")
    evidence["objects"]["indicator"] = {
        "publicId": indicator_id,
        "name": indicator_name,
        "status": indicator.get("status"),
        "warmup": indicator.get("warmup"),
        "overlay": indicator.get("overlay"),
        "sourceSha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest(),
        "templateDefaults": {"fast": MACD_FAST, "slow": MACD_SLOW, "signal": MACD_SIGNAL},
    }
    log(f"[ok] 指标：{indicator_name} ({indicator_id}) ACTIVE warmup={indicator.get('warmup')}")

    # 4) 策略（每任务独立策略，避免共享订阅；均不向 indicator 传参）
    source_cache: dict[str, tuple[str, str]] = {}
    for spec in specs:
        mode_key = spec.strategy_mode
        if mode_key not in source_cache:
            source_cache[mode_key] = generate_strategy_source(mode_key, indicator_name, args.strategy_source)
        source, source_mode = source_cache[mode_key]
        spec.strategy_source = source
        spec.source_mode = source_mode
        spec.strategy_name = f"R35 {spec.name} {started.strftime('%H%M%S')}"
        status, strategy = api.call("POST", "/api/v1/strategies", {
            "name": spec.strategy_name,
            "assetClass": "CRYPTO",
            "dialect": "PYTHON",
            "sourceText": source,
        })
        latest = (strategy.get("latestVersion") or {}) if isinstance(strategy, dict) else {}
        strategy_id = strategy.get("publicId") if isinstance(strategy, dict) else None
        transpile = latest.get("transpileStatus")
        strategy_ok = (status == 201 and bool(strategy_id)
                       and strategy.get("status") == "ACTIVE"
                       and transpile == "OK"
                       and int(latest.get("versionNo") or 0) >= 1
                       and hashlib.sha256((latest.get("sourceText") or "").encode("utf-8")).hexdigest()
                       == hashlib.sha256(source.encode("utf-8")).hexdigest())
        add_check(f"strategy.{spec.key}.created_active",
                  strategy_ok,
                  f"status={status} state={strategy.get('status') if isinstance(strategy, dict) else None} "
                  f"transpile={transpile} versionNo={latest.get('versionNo')} sourceShaMatch="
                  f"{hashlib.sha256((latest.get('sourceText') or '').encode('utf-8')).hexdigest() == hashlib.sha256(source.encode('utf-8')).hexdigest()}",
                  task=spec.key)
        if not strategy_ok:
            raise plc.RunFailure(f"创建策略失败 {spec.key}: status={status} latest={latest}")
        spec.strategy_id = str(strategy_id)
        evidence["objects"].setdefault("strategies", {})[spec.key] = {
            "publicId": strategy_id,
            "name": spec.strategy_name,
            "mode": spec.strategy_mode,
            "sourceMode": source_mode,
            "versionNo": latest.get("versionNo"),
            "transpileStatus": transpile,
            "sourceSha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        }

    # 5) 对齐 5 分钟边界（B = 第一根锯齿 K 线的 openTime；基准 K 线收盘于 B；必须早于预热与建交易）
    # 合法窗口：min_lead_sec <= (boundary - now) <= BAR - 5s。
    # 上限 BAR - 5s 保证最后一根预热 K 线（closeTime = boundary - BAR）在当前时刻已收盘至少 5s，
    # 否则 ingest 会以 "candles[...] is not a closed 5m candle" 整批拒绝。
    while True:
        now = utc_now()
        action, target, lead = choose_boundary_window(now, args.min_lead_sec)
        if action == "wait_next_open":
            log(f"[wait] 当前 {iso_z(now)} 距下一个 5m 边界仅 {lead:.1f}s（< 最小提前量 "
                f"{args.min_lead_sec:.0f}s）；等待 {iso_z(target)} 重新选择合法窗口")
            wait_until(target, "下一个 5m 边界开盘 +2s 后重新选择合法窗口")
            continue
        if action == "wait_window":
            log(f"[wait] 当前 {iso_z(now)} 提前 {lead:.1f}s 超过窗口上限 {max_lead_sec:.0f}s"
                f"（最后一根预热 K 线 closeTime={iso_z(target - timedelta(seconds=BOUNDARY_CLOSE_MARGIN_SEC))} 尚未收盘）；"
                f"等待 {iso_z(target)} 进入合法窗口")
            wait_until(target, "进入合法窗口（boundary - BAR + 5s）")
            continue
        boundary = target
        selected_lead_sec = lead
        break
    log(f"[ok] 选定合法边界窗口：B={iso_z(boundary)}，提前 {selected_lead_sec:.1f}s"
        f"（要求 {args.min_lead_sec:.0f}s <= lead <= {max_lead_sec:.0f}s；"
        f"最后一根预热 K 线 close_{iso_z(boundary - BAR)} 已收盘至少 "
        f"{BOUNDARY_CLOSE_MARGIN_SEC:.0f}s）")
    live_open_times = [boundary + BAR * (k - 1) for k in range(1, bars + 1)]
    if len({t.date() for t in live_open_times}) != 1:
        raise plc.EnvError(
            f"当前时间 {iso_z(now)} 选择的对齐边界 {iso_z(boundary)} 会使 {bars} 根 live K 线跨 UTC 日"
            "（每日上限断言要求同一 UTC 日）；请在离 UTC 午夜至少 30 分钟后重跑")
    evidence["B"] = iso_z(boundary)
    evidence["timeline"] = {
        "bar0Open": iso_z(boundary - BAR),
        "bar0Close": iso_z(boundary),
        "enableAfterBar0Close": iso_z(boundary + timedelta(seconds=2)),
        "liveOpenTimes": [iso_z(t) for t in live_open_times],
        "liveCloseTimes": [iso_z(t + BAR) for t in live_open_times],
        "sameUtcDay": True,
    }
    full_bars, live_bars = build_sequence(boundary, bars)
    proof = offline_proof(args, boundary)
    evidence["offlineProof"] = proof
    if not proof["ok"]:
        add_check("offline_macd_sequence", False, "; ".join(proof["failures"]))
        raise plc.RunFailure("离线 MACD 锯齿序列验证失败：" + "; ".join(proof["failures"]))
    add_check("offline_macd_sequence", True,
              f"bars={bars} crosses={[row['macd']['cross'] for row in proof['proof']]}")
    log(f"[ok] 对齐边界 B={iso_z(boundary)}；选定提前 {selected_lead_sec:.1f}s"
        f"（当前距边界 {int((boundary - utc_now()).total_seconds())}s）；"
        f"离线 MACD 交叉={[row['macd']['cross'] for row in proof['proof']]}")

    # 6) 预热 319 根 K 线 + 基准 K 线（先入库创建标的；TradeTaskService.create 要求标的已存在）
    warm_bars = full_bars[:WARMUP_BARS]
    warm_results = []
    for start in range(0, len(warm_bars), 200):
        chunk = warm_bars[start:start + 200]
        status, payload = api_ingest_swap(ingest, chunk)
        received = int(payload.get("received", -1)) if isinstance(payload, dict) else -1
        warm_results.append({"status": status, "sent": len(chunk), "payload": payload})
        add_check(f"warmup_ingest.{start // 200}", status == 200 and received == len(chunk),
                  f"sent={len(chunk)} status={status} payload={str(payload)[:250]}")
        if status != 200 or received != len(chunk):
            raise plc.RunFailure(f"预热 K 线投递失败：status={status} payload={payload}")
    evidence["warmupIngest"] = warm_results
    evidence["warmupBars"] = len(warm_bars)
    # 市场标的可通过向导搜索接口检索（正式 API 只读）
    status, found = api.call("GET", "/api/v1/marketdata/instruments?assetClass=CRYPTO&q=ETH&page=0&size=50")
    hits = [item.get("instrumentId") for item in ((found.get("items") if isinstance(found, dict) else None) or [])
            if isinstance(item, dict)]
    add_check("instrument.searchable", status == 200 and INSTRUMENT in hits,
              f"status={status} hits={hits[:10]}")
    evidence["instrumentSearch"] = {"status": status, "hits": hits[:20]}
    log(f"[ok] 预热 {len(warm_bars)} 根（含基准线性收盘），标的可检索={INSTRUMENT in hits}")

    # 7) 交易创建（OFF，尚未开启；此时标的已由预热行情入库创建，订阅应为 PAUSED/OFF）
    for spec in specs:
        body: dict[str, Any] = {
            "accountPublicId": evidence["accounts"][spec.account_key]["publicId"],
            "strategyPublicId": spec.strategy_id,
            "instrumentId": INSTRUMENT,
            "interval": INTERVAL,
            "amount": format(AMOUNT, "f"),
            "executionMode": spec.execution_mode,
            "name": spec.name,
        }
        if spec.risk_pct is not None:
            body["riskPct"] = format(spec.risk_pct, "f")
        if spec.max_notional is not None:
            body["maxNotionalPerOrder"] = format(spec.max_notional, "f")
        status, task = api.call("POST", plc.TASKS_PATH, body)
        task = task if isinstance(task, dict) else {}
        spec.task_id = str(task.get("publicId")) if task.get("publicId") else None
        task_ok = (status == 201 and bool(spec.task_id)
                   and task.get("enabled") is False and task.get("status") == "OFF"
                   and int(task.get("ordersCount") or 0) == 0
                   and task.get("executionMode") == spec.execution_mode)
        risk_ok = (spec.risk_pct is None or dec_of(task.get("riskPct")) == spec.risk_pct)
        max_ok = (spec.max_notional is None or dec_of(task.get("maxNotionalPerOrder")) == spec.max_notional)
        add_check(f"task.{spec.key}.created_off", task_ok and risk_ok and max_ok,
                  f"status={status} enabled={task.get('enabled')} state={task.get('status')} "
                  f"executionMode={task.get('executionMode')} riskPct={task.get('riskPct')} "
                  f"maxNotional={task.get('maxNotionalPerOrder')}",
                  task=spec.key)
        if not (task_ok and risk_ok and max_ok):
            raise plc.RunFailure(f"创建交易失败 {spec.key}: status={status} body={task}")
        subs = plc.find_subscriptions(api, spec.strategy_id or "", INSTRUMENT, INTERVAL)
        sub_ok = len(subs) == 1 and bool(subs[0].get("publicId"))
        if sub_ok:
            execution = subs[0].get("execution") or {}
            sub_ok = subs[0].get("status") == "PAUSED" and execution.get("mode") == "OFF"
        add_check(f"task.{spec.key}.subscription_paused_off", sub_ok,
                  f"matches={len(subs)} status={subs[0].get('status') if subs else None} "
                  f"execution={subs[0].get('execution') if subs else None}", task=spec.key)
        if not sub_ok:
            raise plc.RunFailure(f"交易订阅初始状态不符 {spec.key}: {subs}")
        spec.subscription_id = str(subs[0].get("publicId"))
        evidence["objects"].setdefault("tasks", {})[spec.key] = {
            "publicId": spec.task_id,
            "name": spec.name,
            "accountKey": spec.account_key,
            "accountPublicId": evidence["accounts"][spec.account_key]["publicId"],
            "strategyPublicId": spec.strategy_id,
            "strategyMode": spec.strategy_mode,
            "strategyLabel": spec.source_mode,
            "executionMode": spec.execution_mode,
            "riskPct": format(spec.risk_pct, "f") if spec.risk_pct is not None else None,
            "maxNotionalPerOrder": format(spec.max_notional, "f") if spec.max_notional is not None else None,
            "subscriptionPublicId": spec.subscription_id,
            "instrumentId": INSTRUMENT,
            "interval": INTERVAL,
            "amount": format(AMOUNT, "f"),
        }
        log(f"[ok] 交易 {spec.key}: id={spec.task_id} 策略={spec.strategy_label} 模式={spec.execution_mode} "
            f"riskPct={spec.risk_pct} maxNotional={spec.max_notional}")

    # 8) 等基准 K 线收盘（B+2s）→ 投递基准 K 线 → 开启全部交易
    wait_until(boundary + timedelta(seconds=2), "基准 K 线收盘 B+2s，随后开启交易")
    base_bar = full_bars[WARMUP_BARS]
    status, payload = api_ingest_swap(ingest, [base_bar])
    add_check("bar0_ingest", status == 200 and int(payload.get("received", -1)) == 1,
              f"open={iso_z(base_bar['openTime'])} close={base_bar['close']} status={status} payload={payload}")
    if status != 200:
        raise plc.RunFailure(f"基准 K 线投递失败：status={status} payload={payload}")
    evidence["bar0Ingest"] = {"openTime": iso_z(base_bar["openTime"]), "close": dec_text(base_bar["close"]),
                              "status": status, "payload": payload}
    for spec in specs:
        detail = enable_task(api, spec)
        if spec.enabled_at is None or spec.enabled_at <= boundary:
            add_check(f"{spec.key}.enabled_after_bar0_close", False,
                      f"enabledAt={spec.enabled_at} B={boundary}（必须晚于基准 K 线收盘，"
                      "确保基准 K 线不触发任何任务）", task=spec.key)
            raise plc.RunFailure("交易启用时间早于基准 K 线收盘")
        evidence["objects"]["tasks"][spec.key]["enabledAt"] = iso_z(spec.enabled_at)
        evidence["objects"]["tasks"][spec.key]["allocationPublicId"] = spec.allocation_id
    log(f"[ok] 基准 K 线已收盘，交易全部开启（enabledAt={[iso_z(s.enabled_at) for s in specs]}）")

    # 开启后基线：尚未处理任何 live 锯齿信号
    for spec in specs:
        state = fetch_full_state(api, spec, plan_cache)
        counts = {tab: len(state.get(tab) or []) for tab in TABS}
        baseline_ok = all(count == 0 for count in counts.values())
        add_check(f"{spec.key}.baseline_empty", baseline_ok,
                  f"counts={counts}（开启前/基准 K 线不得已有信号或交易产物）", task=spec.key)
        evidence["objects"]["tasks"][spec.key]["baselineCounts"] = counts
        if not baseline_ok:
            raise plc.RunFailure(f"启用后基线非空 {spec.key}: {counts}")

    # 9) live 锯齿 K 线逐根投递 + 断言
    seen_ingest_hashes: list[str] = []
    for k, live_bar in enumerate(live_bars, start=1):
        open_time = live_bar["openTime"]
        close_time = open_time + BAR
        event_index = WARMUP_BARS + k  # warmup 319 + bar0 + live k -> index 319+k
        proof_row = proof["proof"][k - 1]
        expected_k_cross = expected_cross(k)
        if proof_row["macd"]["cross"] != expected_k_cross:
            add_check(f"bar#{k}.offline_cross", False,
                      f"离线复算 {proof_row['macd']['cross']} != {expected_k_cross}", bar=k)
            raise plc.RunFailure("离线交叉与期望不一致")
        wait_until(close_time + timedelta(seconds=3), f"bar#{k} 收盘 +3s（{proof_row['macd']['cross']}）")
        ingest_at = utc_now()
        ingest_delay = (ingest_at - close_time).total_seconds()
        status, payload = api_ingest_swap(ingest, [live_bar])
        received = int(payload.get("received", -1)) if isinstance(payload, dict) else -1
        ingest_ok = status == 200 and received == 1
        add_check(f"bar#{k}.ingest", ingest_ok,
                  f"open={iso_z(open_time)} close={dec_text(live_bar['close'])} delay={ingest_delay:.1f}s "
                  f"status={status} payload={payload}", bar=k)
        add_check(f"bar#{k}.ingest_freshness", ingest_delay <= 300.0,
                  f"投递距收盘 {ingest_delay:.1f}s（上限 300s）", tags=(TAG_FRESH,), bar=k)
        if not ingest_ok:
            raise plc.RunFailure(f"bar#{k} 投递失败：status={status} payload={payload}")
        seen_ingest_hashes.append(hashlib.sha256(json.dumps(candle_payload(live_bar), sort_keys=True).encode()).hexdigest())
        log(f"bar#{k} 已投递：open={iso_z(open_time)} close={dec_text(live_bar['close'])} "
            f"cross={expected_k_cross} ingestDelay={ingest_delay:.1f}s")

        # 先计算期望（会推进模型 open_count / has_long）
        bar_atr = atr_at(full_bars, event_index)
        expectations = {
            spec.key: compute_expectation(spec, models[spec.key], expected_k_cross,
                                          live_bar["close"], bar_atr)
            for spec in specs
        }
        # 等待所有任务达到该 K 线的终态
        deadline = time.time() + args.wait_timeout
        light_states: dict[str, dict[str, list[dict[str, Any]]]] = {}
        ready = False
        while True:
            ready = True
            for spec in specs:
                light = fetch_light(api, spec)
                light_states[spec.key] = light
                if not task_ready(models[spec.key], expectations[spec.key], open_time, light):
                    ready = False
            if ready or time.time() >= deadline:
                break
            time.sleep(POLL_SEC)
        if not ready:
            add_check(f"bar#{k}.settle_timeout", False,
                      f"等待 {args.wait_timeout:.0f}s 后仍有任务未达到期望终态："
                      + json.dumps({key: {tab: len(value) for tab, value in light.items()}
                                    for key, light in light_states.items()}, ensure_ascii=False),
                      bar=k)
        bar_ok = True
        states_evidence: dict[str, Any] = {}
        for spec in specs:
            state = fetch_full_state(api, spec, plan_cache)
            state["shadows"] = state["shadow-orders"]
            task_ok = assert_bar_task(spec, models[spec.key], expectations[spec.key], state,
                                      open_time, close_time, ingest_at, ingest_delay, k)
            bar_ok = bar_ok and task_ok
            states_evidence[spec.key] = task_snapshot_summary(state)
        # 既有「连亏 2 笔（LOW）→ 4 小时冷静期」规则会在 bar#2/bar#4 两次亏损平仓后拦截 bar#5：
        # 在每根 DEAD 反向平仓（CLOSE）断言完成后、下一根 K 线收盘前，通过正式业务入口 RESET
        # 该任务账户风险状态（清除 kill/cooldown 并重置连亏起点；不改限额、不读写数据库）。
        resets_this_bar: list[dict[str, Any]] = []
        for spec in specs:
            exp_order = expectations[spec.key].get("order") or {}
            if exp_order.get("effect") != "CLOSE":
                continue
            account_public_id = evidence["accounts"][spec.account_key]["publicId"]
            status = -1
            resp: Any = None
            err: str | None = None
            try:
                status, resp = api.call(
                    "POST",
                    f"/api/v1/risk/kill-switch?accountPublicId={quote(str(account_public_id))}",
                    {"action": "RESET"},
                )
            except plc.HttpError as exc:
                status = exc.status
                err = f"HTTP {exc.status}: {exc.body[:300]}"
            except Exception as exc:  # noqa: BLE001
                err = f"{type(exc).__name__}: {exc}"
            resp_dict = resp if isinstance(resp, dict) else {}
            reset_ok = (err is None and status == 200 and isinstance(resp, dict)
                        and resp.get("killed") is False)
            add_check(
                f"bar#{k}.{spec.key}.risk_state_reset",
                reset_ok,
                f"accountPublicId={account_public_id} status={status} "
                f"killed={resp_dict.get('killed')} cooldownUntil={resp_dict.get('cooldownUntil')}"
                + (f" error={err}" if err else ""),
                task=spec.key,
                bar=k,
            )
            summary = {
                "bar": k,
                "task": spec.key,
                "accountPublicId": account_public_id,
                "status": status,
                "killed": resp_dict.get("killed"),
                "cooldownUntil": resp_dict.get("cooldownUntil"),
                "ok": reset_ok,
            }
            if err:
                summary["error"] = err
            resets_this_bar.append(summary)
            evidence["riskResets"].append(summary)
            log(f"bar#{k} {spec.key} 风险状态 RESET：accountPublicId={account_public_id} "
                f"status={status} killed={resp_dict.get('killed')} "
                f"cooldownUntil={resp_dict.get('cooldownUntil')}")
            bar_ok = bar_ok and reset_ok
        bar_record = {
            "bar": k,
            "openTime": iso_z(open_time),
            "closeTime": iso_z(close_time),
            "close": dec_text(live_bar["close"]),
            "cross": proof_row["macd"]["cross"],
            "signal": proof_row["macd"]["signal"],
            "macd": proof_row["macd"],
            "atr": float(bar_atr),
            "ingestDelaySec": ingest_delay,
            "ingest": {"status": status, "payload": payload},
            "expectations": {
                key: {
                    "signalSide": exp["signal_side"],
                    "plan": exp["plan"],
                    "order": exp["order"],
                    "shadow": exp["shadow"],
                    "position": exp["position_state"],
                    "convergenceRequired": (exp["conv"] or {}).get("convergenceRequired"),
                    "convergenceReason": (exp["conv"] or {}).get("reason"),
                } for key, exp in expectations.items()
            },
            "tasks": states_evidence,
            "riskResets": resets_this_bar,
        }
        evidence["bars"].append(bar_record)
        log(f"bar#{k} 完成：ready={ready} bar_ok={bar_ok}")
        if not ready or not bar_ok:
            log("存在失败断言，提前结束并写出证据")
            evidence["finishedAt"] = iso_z(utc_now())
            evidence["prematureStop"] = f"bar#{k}"
            return 1

    # 10) 终态 + 固定断言汇总
    time.sleep(3)
    final_states = {}
    for spec in specs:
        state = fetch_full_state(api, spec, plan_cache)
        state["shadows"] = state["shadow-orders"]
        final_states[spec.key] = state
        detail = state["task"]
        evidence["objects"]["tasks"][spec.key]["final"] = {
            "status": detail.get("status"),
            "enabled": detail.get("enabled"),
            "ordersCount": detail.get("ordersCount"),
            "blockedCount": detail.get("blockedCount"),
            "cash": api.get(f"/api/v1/accounts/{evidence['accounts'][spec.account_key]['publicId']}").get("cash"),
        }
    for key, state in final_states.items():
        evidence.setdefault("final", {})[key] = task_snapshot_summary(state)
    evidence["finalAccounts"] = {
        key: {"cash": api.get(f"/api/v1/accounts/{account['publicId']}").get("cash")}
        for key, account in evidence["accounts"].items()
    }
    evidence["finishedAt"] = iso_z(utc_now())
    evidence["durationSec"] = round((utc_now() - started).total_seconds(), 1)

    fixed = {}
    for tag in TAG_ORDER:
        relevant = [check for check in CHECKS if tag in check.get("tags", [])]
        if not relevant:
            fixed[tag] = {"status": "SKIPPED",
                          "reason": "当前参数组合不适用该固定断言（默认 full + AUTO 会覆盖）"}
        else:
            failures = [c for c in relevant if not c["ok"]]
            fixed[tag] = {"status": "PASS" if not failures else "FAIL",
                          "checks": len(relevant), "failures": len(failures)}
    evidence["fixedAssertions"] = fixed
    failed_checks = [c for c in CHECKS if not c["ok"]]
    log("固定断言汇总：")
    for tag, result in fixed.items():
        log(f"  {result['status']:7s} {tag}")
    if failed_checks:
        log(f"[FAIL] 共 {len(failed_checks)} 项断言失败：")
        for check in failed_checks[:20]:
            log(f"  - {check['name']}: {check['detail']}")
        return 1
    log(f"[PASS] 全部 {len(CHECKS)} 项断言通过；bars={len(evidence['bars'])} "
        f"duration={evidence['durationSec']}s；evidence={Path(args.out or os.environ.get('E2E_OUT_DIR') or DEFAULT_OUT_DIR).expanduser().resolve() / 'evidence.json'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        args = parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    if args.dry_run:
        if args.out == "":
            args.out = None
        try:
            return run_dry(args)
        except (plc.EnvError, plc.RunFailure) as exc:
            print(f"[FAIL] {exc}")
            return 2 if isinstance(exc, plc.EnvError) else 1
    if args.bars < 6 or args.bars > 8:
        print("[FAIL] --bars 必须在 6..8")
        return 2
    out_value = args.out or os.environ.get("E2E_OUT_DIR") or DEFAULT_OUT_DIR
    out_dir = Path(out_value).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    log_handle = RunLog(out_dir / "run.log")
    evidence: dict[str, Any] = {}
    code = 1
    try:
        code = run_real(args, evidence, log_handle)
    except plc.EnvError as exc:
        print(f"[FAIL] {exc}")
        evidence["error"] = str(exc)
        code = 2
    except (plc.RunFailure, plc.HttpError) as exc:
        print(f"[FAIL] {exc}")
        evidence["error"] = str(exc)
        code = 1
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] unexpected: {type(exc).__name__}: {exc}")
        evidence["error"] = f"{type(exc).__name__}: {exc}"
        code = 1
    finally:
        try:
            evidence.setdefault("checks", CHECKS)
            evidence.setdefault("parameters", {
                "strategyMode": args.strategy_mode,
                "riskPct": args.risk_pct,
                "maxNotionalPerOrder": args.max_notional_per_order,
                "executionMode": args.execution_mode,
                "scenario": args.scenario,
                "bars": args.bars,
                "strategySource": args.strategy_source,
                "out": str(Path(args.out or os.environ.get("E2E_OUT_DIR") or DEFAULT_OUT_DIR).expanduser().resolve()),
            })
            evidence["exitCode"] = code
            write_json(out_dir / "evidence.json", evidence)
            print(f"证据 JSON：{out_dir / 'evidence.json'}")
        except OSError as exc:
            print(f"[FAIL] 证据写入失败：{exc}")
            code = code or 1
        log_handle.close()
    if code == 0:
        print("RESULT: PASS（MACD 金叉买/死叉卖 × ETH 永续 × PAPER 端到端断言全部通过）")
    else:
        print(f"RESULT: FAIL（exit={code}）")
    return code


if __name__ == "__main__":
    sys.exit(main())
