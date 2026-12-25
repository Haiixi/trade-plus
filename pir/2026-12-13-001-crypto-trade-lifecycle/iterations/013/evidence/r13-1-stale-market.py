#!/usr/bin/env python3
"""R13-1 停更行情探测（隔离栈，正式 API + 签名摄入 + 只读 SQL）。

场景：
  K1(B0)=110 触发 → 等 1 张 FILLED（基线）；
  K2(B0+5m)=90 复位（SMA3=100，无信号）；
  停更：K3(B0+10m)、K4(B0+15m)、K5(B0+20m) 不投；
  在 B0+16m 与 B0+24m 各观察一次：CANDLE WARN 含「K 线数据陈旧」「等待行情」；
  orders/fills 仍 1/1、无新计划；
  B0+25m+5s 一次性回补 K3=112（SMA3=104，陈旧触发）、K4=80（SMA3=94，无）、
  K5=70（SMA3=87.33，无）：等 20s 断言 signals 含 K3 BUY、plans/orders/fills 仍 1、
  cash 不变；诊断出现 STALE_SIGNAL WARN（含「未自动执行」「新鲜窗口」针对 K3）；
  SIGNAL INFO 含「无触发」（最新 K 线 K5 已评估、未触发）；不得出现 RUNNER WARN；
  K6(B0+25m)=115 在 B0+30m+2s 投递（新鲜触发）→ 恰好 1 张新 FILLED（orders=2）；
  复投 K6（changed=0）等 30s：orders 仍 2；账务核对；finally 关闭交易。

支持 `--plan`：只打印步骤与时间表，不发请求。凭据只从环境变量读；邮箱统一脱敏。
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def _load_common() -> Any:
    spec = importlib.util.spec_from_file_location("r13_probe_common", HERE / "r13-probe-common.py")
    if spec is None or spec.loader is None:
        raise SystemExit(f"[FATAL] 无法加载公共模块 {HERE / 'r13-probe-common.py'}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["r13_probe_common"] = module
    spec.loader.exec_module(module)
    return module


common = _load_common()


PLAN_ROWS = [
    ("准备（B0 前）", "注册/建账户/指标/策略/交易", "预热 6 根（收盘 105,104,103,102,101,100）位于启动时刻所在 5 分钟块起点往前 35 分钟至 10 分钟；开启交易在 B0 之前"),
    ("B0+5m+2s", "投递 K1（open B0, close 110）", "SMA3=(101+100+110)/3=103.67 → BUY；等 orders=1 FILLED（基线）"),
    ("B0+10m+2s", "投递 K2（open B0+5m, close 90）", "SMA3=(100+110+90)/3=100 → 无信号；等 runner 进度行 last_id=K2 开盘 epoch"),
    ("B0+16m", "观察 1", "CANDLE WARN 含「K 线数据陈旧」「等待行情」；signals/plans/orders/fills=1/1/1/1；cash 不变"),
    ("B0+24m", "观察 2 + 采集 uiCapture.stale", "同上；保存详情+诊断+页签+options+accounts+strategies 真实响应"),
    ("B0+25m+5s", "一次性回补 K3=112, K4=80, K5=70", "K3 SMA3=104 触发（已陈旧）；K4 SMA3=94 无；K5 SMA3=87.33 无；等 20s"),
    ("回补后 +20s", "断言无陈旧订单 + 诊断", "signals 含 K3 BUY；plans/orders/fills 仍 1；cash 不变；STALE_SIGNAL WARN 含「未自动执行」「新鲜窗口」（针对 K3）；"
                                     "SIGNAL INFO 含「无触发」（最新 K 线 K5 已评估、未触发）；不出现 RUNNER WARN；进度行 last_id=K5 epoch"),
    ("B0+30m+2s", "投递 K6（open B0+25m, close 115）", "SMA3=(80+70+115)/3=88.33 → 新鲜触发；等恰好 1 张新 FILLED（orders=2）"),
    ("成交后", "复投 K6（原样）", "changed=0 unchanged=1；等 30s 确认 orders 仍 2；账务核对"),
    ("finally", "关闭交易", "POST /disable closePositions=false；保留对象与证据 JSON"),
]

PLAN_ASSERTIONS = [
    "CANDLE WARN 含「K 线数据陈旧」「等待行情」（B0+16m 与 B0+24m 各一次）",
    "停更期间 signals=1 plans=1 orders=1 fills=1 positions=1，cash 与基线一致",
    "回补后 signals=2（K3 为 BUY）、plans=1、orders=1、fills=1、cash 不变、k3 信号不建计划",
    "回补后 STALE_SIGNAL WARN 含「未自动执行」「新鲜窗口」（针对 K3）",
    "回补后 SIGNAL INFO 含「无触发」（最新 K 线 K5 已评估、未触发）",
    "回补后不出现 code=RUNNER 且 level=WARN 的检查（forbid_check）",
    "K6 新鲜触发后恰好 1 张新 FILLED（orders=2 fills=2 plans=2 signals=3）",
    "复投 K6 changed=0、30 秒内 orders 仍 2；账务核对（notional+fee 按杠杆 == 10000-cash，持仓/桶归属）",
]


def print_plan() -> None:
    common.plan_banner("r13-1-stale-market.py", "R13-1 停更行情")
    common.print_warmup_plan()
    common.plan_table(PLAN_ROWS)
    print("断言清单：")
    for item in PLAN_ASSERTIONS:
        print(f"  - {item}")
    print()


def run(report: Any, ctx: dict[str, Any]) -> None:
    started = common.utc_now()
    api_base, secret = common.require_env()
    api = common.ApiClient(api_base)
    ingest_client = common.IngestClient(api_base, secret)

    b0 = common.compute_b0(started, min_lead_sec=150)
    ctx["B0"] = common.iso_z(b0)
    ctx["config"] = {"apiBase": api_base, "scenario": "R13-1", "b0": common.iso_z(b0)}
    common.say(f"R13-1 B0（对齐边界）= {common.iso_z(b0)}，当前 {common.iso_z(started)}")

    symbol = common.new_symbol()
    instrument_id = f"BINANCE:SPOT:{symbol}"
    ctx["symbol"] = symbol
    ctx["instrumentId"] = instrument_id

    # ---- 1) 预热 6 根（与 B0 无关，最后一根收盘 = 启动时刻块起点 − 5m，必然已收盘；收盘升→降不触发） ----
    warm_starts = common.warmup_starts(common.utc_now())
    warm_closes = [105, 104, 103, 102, 101, 100]
    warm_candles = [common.make_candle(symbol, t, c) for t, c in zip(warm_starts, warm_closes)]
    common.ingest(ingest_client, report, "预热 6 根 K 线（过去；收盘 105..100）", warm_candles,
                  expect_changed=6, expect_unchanged=0)
    ctx["warmup"] = {"first": common.iso_z(warm_starts[0]), "last": common.iso_z(warm_starts[-1])}

    # ---- 2) 注册 / 账户 / 指标 / 策略 / 交易 / 开启 ----
    user_api, user_info = common.register_user("stale-market", started)
    ctx["user"] = user_info
    report.require(
        f"注册用户 201（{user_info['emailMasked']}）且已装 token",
        user_info["registered"] and bool(user_api.access_token) and bool(user_api.refresh_token),
        f"status={user_info['registerStatus']} email={user_info['emailMasked']}",
    )
    api = user_api
    ctx["api"] = api

    account = common.create_account(api, report, "R13-1", f"R13-1 {symbol} {started.strftime('%H%M%S')}")
    account_id = str(account["publicId"])

    indicator_name = f"{symbol} SMA3"
    indicator = common.create_indicator(api, report, "R13-1", indicator_name, "三期均线（R13-1 停更行情探测）")
    indicator_id = str(indicator["publicId"])

    strategy = common.create_strategy(api, report, "R13-1", f"{symbol} sma-cross", indicator_name)
    strategy_id = str(strategy["publicId"])

    task = common.create_trade(api, report, "R13-1", account_id, strategy_id, instrument_id,
                               f"{symbol} R13-1 stale-market")
    task_id = str(task["publicId"])
    ctx.update({
        "accountPublicId": account_id,
        "indicatorName": indicator_name,
        "indicatorPublicId": indicator_id,
        "strategyPublicId": strategy_id,
        "tradeTaskPublicId": task_id,
    })

    if common.utc_now() >= b0 - timedelta(seconds=5):
        raise common.RunFailure(
            f"准备耗时过长：当前 {common.iso_z(common.utc_now())} 已逼近/超过 B0={common.iso_z(b0)}，"
            "无法保证 K1 是开启后第一根收盘 K 线"
        )
    enabled = common.enable_trade(api, report, "R13-1", task_id)
    allocation_id = str(enabled["allocationPublicId"])
    ctx["allocationPublicId"] = allocation_id
    ctx["enabledAt"] = enabled.get("updatedAt")
    report.check(
        "开启时间早于 B0（K1 为开启后第一根收盘 K 线）",
        common.parse_instant(enabled.get("updatedAt")) < b0,
        f"enabledAt={enabled.get('updatedAt')} B0={common.iso_z(b0)}",
    )

    sub = common.find_subscription(api, strategy_id, instrument_id)
    sub_exec = sub.get("execution") or {}
    ctx["subscriptionPublicId"] = str(sub.get("publicId"))
    report.check(
        "开启后订阅 ACTIVE/PAPER、账户与资金桶指向本次对象",
        sub.get("status") == "ACTIVE" and sub_exec.get("mode") == "PAPER"
        and str(sub_exec.get("accountPublicId")) == account_id
        and str(sub_exec.get("allocationPublicId")) == allocation_id,
        f"subscription={common.body_text({k: sub.get(k) for k in ('publicId', 'status')} | {'execution': sub_exec}, 350)}",
    )

    # 时间线
    k1_open = b0
    k2_open = b0 + common.BAR
    k3_open = b0 + common.BAR * 2
    k4_open = b0 + common.BAR * 3
    k5_open = b0 + common.BAR * 4
    k6_open = b0 + common.BAR * 5
    ctx["timeline"] = {
        "K1": common.iso_z(k1_open), "K2": common.iso_z(k2_open), "K3": common.iso_z(k3_open),
        "K4": common.iso_z(k4_open), "K5": common.iso_z(k5_open), "K6": common.iso_z(k6_open),
    }

    # ---- 3) K1(B0)=110 新鲜触发 → 基线 1 张 FILLED ----
    common.wait_until(k1_open + common.BAR + timedelta(seconds=2), "K1 收盘 + 2s")
    common.ingest(ingest_client, report, "投递 K1（open B0, close 110）",
                  [common.make_candle(symbol, k1_open, 110)], expect_changed=1, expect_unchanged=0)
    snap_k1 = common.poll_orders_filled(api, task_id, 1, timeout_sec=120)
    k1_signals = common.signal_bars(snap_k1, k1_open)
    report.require(
        "K1 产生 BUY 信号且恰好 1 张 FILLED 订单/1 成交",
        len(k1_signals) == 1 and k1_signals[0].get("side") == "BUY"
        and snap_k1["plans"]["total"] == 1 and snap_k1["fills"]["total"] == 1
        and snap_k1["orders"]["items"][0].get("status") == "FILLED",
        f"signals={snap_k1['signals']['total']} plans={snap_k1['plans']['total']} "
        f"orders={snap_k1['orders']['total']} fills={snap_k1['fills']['total']}",
    )
    baseline_cash = common.account_cash(api, account_id)
    ctx["baselineCash"] = format(baseline_cash, "f")
    baseline_plan_sig = common.plan_signature(snap_k1)
    baseline_order_ids = common.order_ids(snap_k1)
    common.capture_state(api, ctx, "baseline-k1")

    # ---- 4) K2(B0+5m)=90 复位（无信号） ----
    common.wait_until(k2_open + common.BAR + timedelta(seconds=2), "K2 收盘 + 2s")
    common.ingest(ingest_client, report, "投递 K2（open B0+5m, close 90 复位）",
                  [common.make_candle(symbol, k2_open, 90)], expect_changed=1, expect_unchanged=0)
    k2_epoch = str(int(k2_open.timestamp()))

    def k2_processed() -> bool:
        row = common.db_cursor_row(instrument_id)
        return row.get("lastId") == k2_epoch

    try:
        common.poll_until(
            f"runner 进度行 last_id = K2 开盘 epoch（{k2_epoch}）",
            k2_processed, 40,
        )
        progress_ok = True
        progress_detail = f"cursor={common.db_cursor_row(instrument_id)} expected={k2_epoch}"
    except common.RunFailure as exc:
        progress_ok = False
        progress_detail = str(exc)
    report.check(
        "K2 已被 runner 处理（进度行 last_id = K2 开盘 epoch 秒）",
        progress_ok,
        progress_detail,
    )
    snap_k2 = common.snapshot(api, task_id)
    report.require(
        "K2 复位后无新信号/计划/订单（signals=1 plans=1 orders=1 fills=1）",
        snap_k2["signals"]["total"] == 1 and not common.signal_bars(snap_k2, k2_open)
        and snap_k2["plans"]["total"] == 1 and snap_k2["orders"]["total"] == 1
        and snap_k2["fills"]["total"] == 1,
        f"signals={snap_k2['signals']['total']} plans={snap_k2['plans']['total']} "
        f"orders={snap_k2['orders']['total']} fills={snap_k2['fills']['total']}",
    )
    common.capture_state(api, ctx, "reset-k2")

    # ---- 5) 停更：B0+16m 观察 1 ----
    common.wait_until(b0 + timedelta(minutes=16), "B0+16m 观察 1（K3 未投）")
    diag1 = common.get_diagnosis(api, task_id)
    common.require_check(
        report, "观察1（B0+16m）CANDLE WARN 含「K 线数据陈旧」「等待行情」",
        diag1, "CANDLE", "WARN", ("K 线数据陈旧", "等待行情"),
    )
    snap1 = common.snapshot(api, task_id)
    cash1 = common.account_cash(api, account_id)
    report.require(
        "观察1（B0+16m）停更期间零新计划/订单/成交，cash 不变",
        snap1["plans"]["total"] == 1 and snap1["orders"]["total"] == 1
        and snap1["fills"]["total"] == 1 and cash1 == baseline_cash
        and common.order_ids(snap1) == baseline_order_ids
        and common.plan_signature(snap1) == baseline_plan_sig,
        f"plans={snap1['plans']['total']} orders={snap1['orders']['total']} fills={snap1['fills']['total']} "
        f"cash={format(cash1, 'f')} baselineCash={format(baseline_cash, 'f')}",
    )
    max_open1 = common.db_max_candle_open(instrument_id)
    report.check(
        "观察1（B0+16m）只读 SQL max(open_time) 仍为 K2（K3/K4/K5 未入行情）",
        max_open1 == common.iso_z(k2_open),
        f"maxOpenTime={max_open1} expected={common.iso_z(k2_open)}",
    )
    common.capture_state(api, ctx, "observe-1-b0+16m")

    # ---- 6) B0+24m 观察 2 + uiCapture.stale ----
    common.wait_until(b0 + timedelta(minutes=24), "B0+24m 观察 2（K4 已过收盘时点，K5 未收盘）")
    diag2 = common.get_diagnosis(api, task_id)
    common.require_check(
        report, "观察2（B0+24m）CANDLE WARN 含「K 线数据陈旧」「等待行情」",
        diag2, "CANDLE", "WARN", ("K 线数据陈旧", "等待行情"),
    )
    snap2 = common.snapshot(api, task_id)
    cash2 = common.account_cash(api, account_id)
    report.require(
        "观察2（B0+24m）仍零新计划/订单/成交，cash 不变",
        snap2["plans"]["total"] == 1 and snap2["orders"]["total"] == 1
        and snap2["fills"]["total"] == 1 and cash2 == baseline_cash
        and common.order_ids(snap2) == baseline_order_ids,
        f"plans={snap2['plans']['total']} orders={snap2['orders']['total']} fills={snap2['fills']['total']} "
        f"cash={format(cash2, 'f')}",
    )
    max_open2 = common.db_max_candle_open(instrument_id)
    report.check(
        "观察2（B0+24m）只读 SQL max(open_time) 仍为 K2（停更期间未入新行情）",
        max_open2 == common.iso_z(k2_open),
        f"maxOpenTime={max_open2} expected={common.iso_z(k2_open)}",
    )
    common.capture_state(api, ctx, "observe-2-b0+24m")
    common.capture_ui(api, ctx, "stale")

    # ---- 7) B0+25m+5s 一次性回补 K3/K4/K5 ----
    common.wait_until(k5_open + common.BAR + timedelta(seconds=5), "K5 收盘 + 5s 一次性回补 K3/K4/K5")
    backfill = [
        common.make_candle(symbol, k3_open, 112),
        common.make_candle(symbol, k4_open, 80),
        common.make_candle(symbol, k5_open, 70),
    ]
    common.ingest(ingest_client, report, "一次性回补 K3=112, K4=80, K5=70", backfill,
                  expect_changed=3, expect_unchanged=0)
    common.say("  … 回补完成，等待 20s 观察 runner/Java 处理")
    common.watch_counts(api, task_id, 20.0, interval=4.0)

    snap_back = common.snapshot(api, task_id)
    k3_signals = common.signal_bars(snap_back, k3_open)
    cash_back = common.account_cash(api, account_id)
    report.require(
        "回补后 signals=2 且含 K3 的 BUY 信号；K4/K5 无信号",
        snap_back["signals"]["total"] == 2 and len(k3_signals) == 1
        and k3_signals[0].get("side") == "BUY"
        and not common.signal_bars(snap_back, k4_open)
        and not common.signal_bars(snap_back, k5_open),
        f"signals={snap_back['signals']['total']} k3={[(s.get('side'), s.get('barTime')) for s in k3_signals]} "
        f"k4={len(common.signal_bars(snap_back, k4_open))} k5={len(common.signal_bars(snap_back, k5_open))}",
    )
    report.require(
        "回补后零陈旧单：plans 仍 1、orders 仍 1、fills 仍 1、cash 不变、订单/计划与基线一致",
        snap_back["plans"]["total"] == 1 and snap_back["orders"]["total"] == 1
        and snap_back["fills"]["total"] == 1 and cash_back == baseline_cash
        and common.order_ids(snap_back) == baseline_order_ids
        and common.plan_signature(snap_back) == baseline_plan_sig,
        f"plans={snap_back['plans']['total']} orders={snap_back['orders']['total']} "
        f"fills={snap_back['fills']['total']} cash={format(cash_back, 'f')} baseline={format(baseline_cash, 'f')}",
    )
    k5_epoch = str(int(k5_open.timestamp()))
    cursor_back = common.db_cursor_row(instrument_id)
    report.check(
        "回补后 runner 进度行 last_id = K5 开盘 epoch 秒",
        cursor_back.get("lastId") == k5_epoch,
        f"cursor={cursor_back} expected={k5_epoch}",
    )

    diag_back = common.get_diagnosis(api, task_id)
    common.require_check(
        report, "回补后 STALE_SIGNAL WARN 含「未自动执行」「新鲜窗口」（针对 K3）",
        diag_back, "STALE_SIGNAL", "WARN", ("未自动执行", "新鲜窗口"),
    )
    common.require_check(
        report, "回补后 SIGNAL INFO 含「无触发」（最新 K 线 K5 已评估、未触发）",
        diag_back, "SIGNAL", "INFO", ("无触发",),
    )
    # 主会话更正：回补发生在 K5 收盘后 5 秒，K5 属「及时评估、未触发」，不应出现 RUNNER WARN。
    common.forbid_check(
        report,
        "回补后不出现 code=RUNNER 且 level=WARN 的检查",
        diag_back, "RUNNER", level="WARN",
    )
    common.capture_state(api, ctx, "after-backfill")

    # ---- 8) K6(B0+25m)=115 新鲜触发 ----
    common.wait_until(k6_open + common.BAR + timedelta(seconds=2), "K6 收盘 + 2s")
    common.ingest(ingest_client, report, "投递 K6（open B0+25m, close 115 新鲜触发）",
                  [common.make_candle(symbol, k6_open, 115)], expect_changed=1, expect_unchanged=0)
    snap_k6 = common.poll_orders_filled(api, task_id, 2, timeout_sec=120)
    k6_signals = common.signal_bars(snap_k6, k6_open)
    report.require(
        "K6 新鲜触发后恰好 1 张新 FILLED（orders=2 fills=2 plans=2 signals=3，K6 为 BUY）",
        len(k6_signals) == 1 and k6_signals[0].get("side") == "BUY"
        and snap_k6["signals"]["total"] == 3 and snap_k6["plans"]["total"] == 2
        and snap_k6["orders"]["total"] == 2 and snap_k6["fills"]["total"] == 2
        and all(o.get("status") == "FILLED" for o in snap_k6["orders"]["items"]),
        f"signals={snap_k6['signals']['total']} plans={snap_k6['plans']['total']} "
        f"orders={snap_k6['orders']['total']} fills={snap_k6['fills']['total']}",
    )
    new_order_ids = common.order_ids(snap_k6)
    report.check(
        "新订单与基线订单不同（未复用旧单），旧计划/订单 ID 保留",
        len(set(new_order_ids)) == 2 and set(baseline_order_ids).issubset(set(new_order_ids))
        and len(new_order_ids) == 2,
        f"baselineOrders={baseline_order_ids} afterOrders={new_order_ids}",
    )
    cursor_k6 = common.db_cursor_row(instrument_id)
    k6_epoch = str(int(k6_open.timestamp()))
    report.check(
        "K6 处理后 runner 进度行 last_id = K6 开盘 epoch 秒",
        cursor_k6.get("lastId") == k6_epoch,
        f"cursor={cursor_k6} expected={k6_epoch}",
    )
    common.capture_state(api, ctx, "after-k6-fill")

    # ---- 9) 复投 K6 幂等 ----
    repost = common.ingest(ingest_client, report, "复投 K6（原样）",
                           [common.make_candle(symbol, k6_open, 115)],
                           expect_changed=0, expect_unchanged=1)
    ctx["repostResponse"] = {k: repost.get(k) for k in ("received", "changed", "unchanged")}
    common.say("  … 复投完成，等 30s 确认无重复订单")
    samples = common.watch_counts(api, task_id, 30.0, interval=5.0)
    last = samples[-1]
    report.require(
        "复投 K6 并等 30s：orders 仍 2、fills 仍 2、plans 仍 2、signals 仍 3",
        last["orders"] == 2 and last["fills"] == 2 and last["plans"] == 2 and last["signals"] == 3
        and all(s["orders"] == 2 for s in samples),
        f"samples={common.body_text(samples, 500)}",
    )
    ctx["repostSamples"] = samples

    # ---- 10) 账务核对 ----
    common.capture_state(api, ctx, "after-repost")
    accounting = common.verify_accounting(
        report, "R13-1 复投后", api, ctx,
        expected_orders=2, expected_plans=2, expected_signals=3,
    )
    ctx["accounting"] = accounting


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="r13-1-stale-market.py", description="R13-1 停更行情探测")
    parser.add_argument("--plan", action="store_true", help="只打印场景步骤与时间表，不发请求")
    parser.add_argument("--out-dir", default=str(HERE), help="证据 JSON 输出目录")
    args = parser.parse_args(argv)
    if args.plan:
        print_plan()
        return 0

    report = common.ProbeReport()
    ctx: dict[str, Any] = {"stages": [], "uiCapture": {}}
    fatal: str | None = None
    try:
        run(report, ctx)
    except common.EnvError as exc:
        fatal = f"{type(exc).__name__}: {exc}"
        common.say(f"[FATAL] {fatal}")
    except common.RunFailure as exc:
        fatal = f"{type(exc).__name__}: {exc}"
        common.say(f"[FATAL] {fatal}")
    except Exception as exc:  # noqa: BLE001
        fatal = f"{type(exc).__name__}: {exc}"
        common.say(f"[FATAL] {fatal}")
    finally:
        if ctx.get("api") is not None and ctx.get("tradeTaskPublicId") and ctx.get("accountPublicId"):
            try:
                cleanup = common.disable_trade(
                    ctx["api"], report, "R13-1 finally", ctx["tradeTaskPublicId"]
                )
                ctx["cleanup"] = {"enabled": cleanup.get("enabled"), "status": cleanup.get("status")}
            except Exception as exc:  # noqa: BLE001
                report.check("R13-1 finally 关闭交易", False, f"{type(exc).__name__}: {exc}"[:300])
        else:
            common.say("[note] R13-1 无已创建交易需要关闭")

    summary = {k: v for k, v in ctx.items() if k != "api"}
    return common.finish("r13-1-stale-market", report, summary, Path(args.out_dir), fatal)


if __name__ == "__main__":
    raise SystemExit(main())
