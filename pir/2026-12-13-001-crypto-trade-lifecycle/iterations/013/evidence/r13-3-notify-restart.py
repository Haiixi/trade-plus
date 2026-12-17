#!/usr/bin/env python3
"""R13-3 通知中断与进程重启探测（隔离栈，正式 API + 签名摄入 + 只读 SQL；故障注入经 helper）。

基线：K1(B0)=110 → FILLED（orders=1）；K2(B0+5m)=90 复位。

场景 a（已收到但写失败 / REVOKE INSERT ON signals FROM runtime_sandbox）：
  K3(B0+10m)=112（SMA3=104，触发）收盘前 4 秒 REVOKE；
  收盘 +1 秒投递 K3；+7 秒取诊断（orders 仍 1，RUNNER WARN 含「尚未被策略处理」）；
  +12 秒 GRANT 恢复并核对 has_table_privilege=true；
  等 orders 恰好 2 且 FILLED（上限 90s），再等 30s 确认没有第 3 张；
  从 runner.log 摘录 K3 对应失败重试行（handle_candle failed / attempt）。
  若 REVOKE 窗口内尝试达到 10 次被放弃（信号丢失），如实 FAIL 并保留日志。
  try/finally 保证崩溃路径也 GRANT 恢复。
  K4(B0+15m)=80 复位（SMA3=94）。

场景 b（停机未接收 + 重启）：
  K5 收盘前 5 秒（B0+25m-5s；任务原文写 B0+20m-5s，早于 K4 收盘 B0+20m 会使 K4 无法处理，
  故取 K5 收盘前 5s）helper 停 runner；K5(B0+20m)=115 在 B0+25m+2s 投递（Java 在线，NOTIFY 无人接收），
  断言 30s 内 orders 仍 2、signals 无 K5；B0+25m+10s 停 execution 与 Java；
  等到 B0+30m+40s（K5 收盘已 5m40s）；__restart_java 启 Java（新 jar，E2E_JAR 环境变量）
  并 health_up；启动 execution 并 check_workers；Java 就绪、runner 仍停机时取诊断：
  RUNNER WARN 含「尚未被策略处理」，orders 仍 2；重发 K5（原样，changed=0）；
  启动 runner（新进程，记录新旧 pid）；等 10s：进度行 last_id = K5 开盘 epoch 秒；
  诊断 RUNNER WARN 含「已过新鲜窗口」「已按陈旧」「不补单」；signals 无 K5、orders 仍 2；
  回补 K6(B0+25m)=70（SMA3=(80+115+70)/3=88.33，复位，收盘 B0+30m 仍新鲜）；
  K7(B0+30m)=118 在 B0+35m+2s 投递（SMA3=(115+70+118)/3=101）→
  恰好 1 张新 FILLED（orders=3）；复投 K7 等 30s 仍 3；重启前后旧计划状态不变；
  账务核对；finally 确保 runner/Java/execution 运行并把交易关闭。

支持 `--plan`（只打印步骤与时间表）；凭据只从环境变量读；邮箱脱敏。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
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

WRAPPER = HERE / "r13-3-notify-restart.sh"
REVOKE_SQL = "REVOKE INSERT ON TABLE signals FROM runtime_sandbox;"
GRANT_SQL = "GRANT INSERT ON TABLE signals TO runtime_sandbox;"
RUNNER_OLD_SKIP_TEXT = ("已过新鲜窗口", "已按陈旧", "不补单")


PLAN_ROWS = [
    ("准备（B0 前）", "注册/账户/指标/策略/交易+开启", "预热 6 根（105..100）位于启动时刻所在 5 分钟块起点往前 35 分钟至 10 分钟；B0 对齐 5 分钟边界"),
    ("B0+5m+2s", "投递 K1(close=110) 基线", "SMA3=103.67 → BUY；等 1 张 FILLED（orders=1）"),
    ("B0+10m+2s", "投递 K2(close=90) 复位", "SMA3=100 → 无信号；等 runner 进度行 last_id=K2 epoch"),
    ("B0+15m-4s", "场景a：REVOKE signals INSERT", "先查 has_table_privilege=true；执行 REVOKE；再查 false"),
    ("B0+15m+1s", "投递 K3(open B0+10m, close=112)", "SMA3=104 本应触发；runner 已收到 NOTIFY 但写 signals 失败"),
    ("B0+15m+7s", "取诊断", "orders 仍 1；RUNNER WARN 含「尚未被策略处理」"),
    ("B0+15m+12s", "GRANT 恢复 + 核对", "执行 GRANT；has_table_privilege=true；等 orders 恰 2 且 FILLED（≤90s）"),
    ("成交后 +30s", "确认无第 3 张 + 摘录 runner.log", "orders 仍 2；runner.log 有 K3 的 handle_candle failed / attempt 行；无「giving up」"),
    ("B0+20m+2s", "投递 K4(open B0+15m, close=80) 复位", "SMA3=94 → 无信号；等进度行到 K4"),
    ("B0+25m-5s", "场景b：helper 停 runner", "K5 收盘前 5s 停 runner（__stop_runner；ownership 核对；记录旧 pid）；"
                                         "注：任务原文写 B0+20m−5s，早于 K4 收盘 B0+20m，会使 K4 无法被处理，故取 K5 收盘前 5s"),
    ("B0+30m+2s", "投递 K5(open B0+25m, close=115)", "Java 在线、NOTIFY 无人接收；断言 30s 内 orders 仍 2、signals 无 K5"),
    ("B0+30m+10s", "停 execution 与 Java", "__stop_execution、__stop_java；等待到 B0+30m+40s（K5 收盘已 5m40s）"),
    ("B0+30m+40s 后", "重启 Java + 启动 execution", "__restart_java（E2E_JAR 新 jar）并 health_up；check_workers；旧计划状态记录"),
    ("Java 就绪后", "runner 仍停机时取诊断", "RUNNER WARN 含「尚未被策略处理」；orders 仍 2；重发 K5 原样（changed=0）"),
    ("重发 K5 后", "helper 启动 runner（记录新 pid）", "等 10s：进度行 last_id=K5 epoch；诊断 RUNNER WARN 含「已过新鲜窗口」「已按陈旧」「不补单」；signals 无 K5、orders 仍 2"),
    ("B0+30m+40s 后", "回补 K6(open B0+25m, close=70，收盘 B0+30m)", "SMA3=(K4=80+K5=115+70)/3=88.33 → 复位；收盘后约 40s 投递仍新鲜（<300s）；等进度行到 K6"),
    ("B0+35m+2s", "投递 K7(open B0+30m, close=118，收盘 B0+35m)", "SMA3=(K5=115+K6=70+118)/3=101 → 触发；等恰好 1 张新 FILLED（orders=3）"),
    ("成交后", "复投 K7 等 30s", "changed=0；orders 仍 3；重启前后旧计划状态不变；账务核对"),
    ("finally", "确保 runner/Java/execution 运行并关闭交易", "__start_runner/__start_java/__start_execution（必要时）；POST /disable"),
]

PLAN_ASSERTIONS = [
    "场景a：REVOKE 前后 has_table_privilege(true → false)，GRANT 后恢复 true（finally 兜底恢复）",
    "场景a：K3 投递后 +7s 诊断 RUNNER WARN 含「尚未被策略处理」，orders 仍 1、无 K3 信号",
    "场景a：恢复写权限后 orders 恰好 2 且 FILLED（≤90s），无第 3 张；runner.log 含 K3 的 handle_candle failed / attempt 行且无「giving up」",
    "场景a：K4=80 复位无新信号/订单",
    "场景b：停 runner 后 K5 投递，30s 内 orders 仍 2、signals 无 K5（NOTIFY 无人接收）",
    "场景b：停 execution/Java，等 K5 收盘 >5 分钟；重启 Java（新 pid、旧 1551 不受影响）+ execution LISTEN 就绪",
    "场景b：runner 仍停机时诊断 RUNNER WARN 含「尚未被策略处理」；重发 K5 changed=0",
    "场景b：启动 runner 后 10s 内：进度行 last_id=K5 epoch；诊断 RUNNER WARN 含「已过新鲜窗口」「已按陈旧」「不补单」；signals 无 K5、orders 仍 2",
    "场景b：K6=70 复位（新鲜）；K7=118 新鲜触发恰好 1 张新 FILLED（orders=3）；复投 30s 仍 3；旧计划状态不变；账务核对",
]


def print_plan() -> None:
    common.plan_banner("r13-3-notify-restart.py", "R13-3 通知中断与进程重启")
    common.print_warmup_plan()
    common.plan_table(PLAN_ROWS)
    print("断言清单：")
    for item in PLAN_ASSERTIONS:
        print(f"  - {item}")
    print("环境变量：API_BASE、TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET（.sh 注入）；")
    print("          E2E_JAR（__restart_java 默认 /root/.cache/pir-acceptance/r13/deploy/tradepulse-bootstrap-r13.jar）。")
    print()


# ---------------------------------------------------------------------------
# 包装脚本 helper（ownership 核对在 r13-3-notify-restart.sh 内完成）
# ---------------------------------------------------------------------------


def run_wrapper(subcommand: str, timeout: float = 300.0) -> tuple[int, str, str]:
    proc = subprocess.run(
        ["bash", str(WRAPPER), subcommand],
        capture_output=True, text=True, timeout=timeout, cwd=str(common.REPO),
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def parse_kv_lines(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            out[key.strip()] = value.strip()
    return out


def runner_log_path() -> Path:
    run_dir = os.environ.get("E2E_RUN_DIR", "/tmp/tradepulse-paper-e2e")
    return Path(run_dir) / "runner.log"


def read_log_tail(path: Path, offset: int) -> str:
    """读取日志自 offset 之后的片段；若文件被截断（size < offset）则从头读取。"""
    try:
        size = path.stat().st_size
        with path.open("rb") as handle:
            handle.seek(0 if size < offset else offset)
            return handle.read().decode("utf-8", "replace")
    except OSError:
        return ""


def log_offset(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def extract_runner_failure_lines(text: str, k3_iso: str) -> dict[str, Any]:
    """从 runner.log 片段中摘录失败重试行与放弃行。

    runner 的失败日志来源：
      * `_on_notify` 捕获重抛：`handle_candle failed: ...`（带异常堆栈）
      * `_process` 在 sweep/backfill 路径重抛：`sweep retry failed ...` / `sweep failed ...`
      * 达到 10 次放弃：`giving up on <inst> <interval> <open_time> after N failed attempts`
      * 写入 signals 失败根因：`permission denied for table signals` / `InsufficientPrivilege`
    同时记录带 K3 openTime 时间戳的行（如 giving up / sweep retry 日志）。
    """
    k3_compact = k3_iso.replace("T", " ").replace("Z", "")
    k3_alt = k3_iso.replace("T", " ").replace("Z", "+00:00")
    needles = [k3_iso, k3_compact, k3_alt]
    lines = text.splitlines()
    failure_markers = (
        "handle_candle failed",
        "sweep retry failed",
        "giving up on",
        "permission denied for table signals",
        "InsufficientPrivilege",
        "insufficientprivilege",
    )
    failure_lines = [
        l.strip()[:400] for l in lines
        if any(marker in l for marker in failure_markers)
    ]
    timestamp_lines = [l.strip()[:400] for l in lines if any(n in l for n in needles)]
    matched = [l.strip()[:400] for l in lines if any(n in l for n in needles) and any(
        k in l for k in ("handle_candle", "attempt", "sweep retry", "strategy_runner", "giving up", "on_bar")
    )]
    gave_up = [l.strip()[:400] for l in lines if "giving up on" in l and any(n in l for n in needles)]
    has_retry = any(
        ("handle_candle failed" in l or "attempt" in l or "sweep retry failed" in l)
        for l in failure_lines
    )
    return {
        "matchedLines": (matched or failure_lines)[:40],
        "matchedCount": len(matched),
        "failureLineCount": len(failure_lines),
        "failureLinesSample": failure_lines[:12],
        "timestampLinesSample": timestamp_lines[:12],
        "gaveUpLines": gave_up,
        "hasRetryLine": has_retry or bool(matched),
    }


def ensure_processes_running(report: Any, runner: Any) -> None:
    """finally：确保 runner / Java / execution 均在运行（不在则经 helper 启动）。"""
    for sub in ("__start_runner", "__start_java", "__start_execution"):
        try:
            rc, out, err = run_wrapper(sub, timeout=300.0)
            kv = parse_kv_lines(out)
            ok = rc == 0 and kv.get("START_OK") == "1"
            report.check(
                f"finally {sub} 确认进程运行中",
                ok,
                f"rc={rc} output={(out + err)[-300:]}",
            )
        except Exception as exc:  # noqa: BLE001
            report.check(f"finally {sub} 确认进程运行中", False, f"{type(exc).__name__}: {exc}"[:250])


def run(report: Any, ctx: dict[str, Any]) -> None:
    started = common.utc_now()
    api_base, secret = common.require_env()
    api = common.ApiClient(api_base)
    ingest_client = common.IngestClient(api_base, secret)

    b0 = common.compute_b0(started, min_lead_sec=180)
    ctx["B0"] = common.iso_z(b0)
    ctx["config"] = {"apiBase": api_base, "scenario": "R13-3", "b0": common.iso_z(b0)}
    common.say(f"R13-3 B0（对齐边界）= {common.iso_z(b0)}，当前 {common.iso_z(started)}")

    symbol = common.new_symbol()
    instrument_id = f"BINANCE:SPOT:{symbol}"
    ctx["symbol"] = symbol
    ctx["instrumentId"] = instrument_id

    # ---- 预热 6 根（与 B0 无关，最后一根收盘 = 启动时刻块起点 − 5m，必然已收盘） ----
    warm_starts = common.warmup_starts(common.utc_now())
    warm_closes = [105, 104, 103, 102, 101, 100]
    warm_candles = [common.make_candle(symbol, t, c) for t, c in zip(warm_starts, warm_closes)]
    common.ingest(ingest_client, report, "预热 6 根 K 线（过去；收盘 105..100）", warm_candles,
                  expect_changed=6, expect_unchanged=0)

    # ---- 对象创建与开启 ----
    user_api, user_info = common.register_user("notify-restart", started)
    ctx["user"] = user_info
    report.require(
        f"注册用户 201（{user_info['emailMasked']}）且已装 token",
        user_info["registered"] and bool(user_api.access_token) and bool(user_api.refresh_token),
        f"status={user_info['registerStatus']} email={user_info['emailMasked']}",
    )
    api = user_api
    ctx["api"] = api

    account = common.create_account(api, report, "R13-3", f"R13-3 {symbol} {started.strftime('%H%M%S')}")
    account_id = str(account["publicId"])

    indicator_name = f"{symbol} SMA3"
    indicator = common.create_indicator(api, report, "R13-3", indicator_name, "三期均线（R13-3 通知中断与重启探测）")
    indicator_id = str(indicator["publicId"])

    strategy = common.create_strategy(api, report, "R13-3", f"{symbol} sma-cross", indicator_name)
    strategy_id = str(strategy["publicId"])

    task = common.create_trade(api, report, "R13-3", account_id, strategy_id, instrument_id,
                               f"{symbol} R13-3 notify-restart")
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
            f"准备耗时过长：当前 {common.iso_z(common.utc_now())} 已逼近/超过 B0={common.iso_z(b0)}"
        )
    enabled = common.enable_trade(api, report, "R13-3", task_id)
    allocation_id = str(enabled["allocationPublicId"])
    ctx["allocationPublicId"] = allocation_id
    ctx["enabledAt"] = enabled.get("updatedAt")
    report.check(
        "开启时间早于 B0（K1 为开启后第一根收盘 K 线）",
        common.parse_instant(enabled.get("updatedAt")) < b0,
        f"enabledAt={enabled.get('updatedAt')} B0={common.iso_z(b0)}",
    )

    k1_open = b0
    k2_open = b0 + common.BAR
    k3_open = b0 + common.BAR * 2
    k4_open = b0 + common.BAR * 3
    k5_open = b0 + common.BAR * 4
    k6_open = b0 + common.BAR * 5
    k7_open = b0 + common.BAR * 6
    ctx["timeline"] = {
        "K1": common.iso_z(k1_open), "K2": common.iso_z(k2_open), "K3": common.iso_z(k3_open),
        "K4": common.iso_z(k4_open), "K5": common.iso_z(k5_open), "K6": common.iso_z(k6_open),
        "K7": common.iso_z(k7_open),
    }

    # ---- 基线：K1(B0)=110 新鲜触发 → 1 张 FILLED ----
    common.wait_until(k1_open + common.BAR + timedelta(seconds=2), "K1 收盘 + 2s")
    common.ingest(ingest_client, report, "投递 K1（open B0, close 110）",
                  [common.make_candle(symbol, k1_open, 110)], expect_changed=1, expect_unchanged=0)
    snap_k1 = common.poll_orders_filled(api, task_id, 1, timeout_sec=120)
    k1_signals = common.signal_bars(snap_k1, k1_open)
    report.require(
        "K1 产生 BUY 信号且恰好 1 张 FILLED",
        len(k1_signals) == 1 and k1_signals[0].get("side") == "BUY"
        and snap_k1["plans"]["total"] == 1 and snap_k1["fills"]["total"] == 1,
        f"signals={snap_k1['signals']['total']} plans={snap_k1['plans']['total']} "
        f"orders={snap_k1['orders']['total']} fills={snap_k1['fills']['total']}",
    )
    baseline_order_ids = common.order_ids(snap_k1)
    ctx["baselineOrderIds"] = baseline_order_ids
    common.capture_state(api, ctx, "baseline-k1")

    # ---- K2(B0+5m)=90 复位 ----
    common.wait_until(k2_open + common.BAR + timedelta(seconds=2), "K2 收盘 + 2s（复位）")
    common.ingest(ingest_client, report, "投递 K2（open B0+5m, close 90 复位）",
                  [common.make_candle(symbol, k2_open, 90)], expect_changed=1, expect_unchanged=0)
    k2_epoch = str(int(k2_open.timestamp()))

    def k2_processed() -> bool:
        return common.db_cursor_row(instrument_id).get("lastId") == k2_epoch

    try:
        common.poll_until("runner 进度行 last_id = K2 epoch", k2_processed, 40)
        k2_cursor_ok = True
        k2_cursor_detail = f"cursor={common.db_cursor_row(instrument_id)} expected={k2_epoch}"
    except common.RunFailure as exc:
        k2_cursor_ok = False
        k2_cursor_detail = str(exc)
    report.check("K2 已被 runner 处理（进度行 last_id = K2 开盘 epoch 秒）", k2_cursor_ok, k2_cursor_detail)
    snap_k2 = common.snapshot(api, task_id)
    report.require(
        "K2 复位后无新信号/订单（signals=1 plans=1 orders=1 fills=1）",
        snap_k2["signals"]["total"] == 1 and not common.signal_bars(snap_k2, k2_open)
        and snap_k2["plans"]["total"] == 1 and snap_k2["orders"]["total"] == 1
        and snap_k2["fills"]["total"] == 1,
        f"signals={snap_k2['signals']['total']} plans={snap_k2['plans']['total']} "
        f"orders={snap_k2['orders']['total']} fills={snap_k2['fills']['total']}",
    )
    common.capture_state(api, ctx, "reset-k2")

    # =================== 场景 a：已收到但写失败（REVOKE INSERT signals） ===================
    common.wait_until(k3_open + common.BAR - timedelta(seconds=4), "K3 收盘前 4s（执行 REVOKE）")
    priv_before = common.has_signals_insert_privilege()
    report.require(
        "场景a REVOKE 前 has_table_privilege(runtime_sandbox, signals, INSERT) = true",
        priv_before is True,
        f"hasPrivilege={priv_before}",
    )
    ctx["scenarioA"] = {
        "revokeAt": common.iso_z(common.utc_now()),
        "privilegeBefore": priv_before,
    }
    revoked = False
    grant_ok = False
    try:
        common.pg_privilege_exec([REVOKE_SQL])
        revoked = True
        priv_after_revoke = common.has_signals_insert_privilege()
        report.require(
            "场景a REVOKE 后 has_table_privilege = false",
            priv_after_revoke is False,
            f"hasPrivilege={priv_after_revoke} revokeAt={ctx['scenarioA']['revokeAt']}",
        )
        ctx["scenarioA"]["privilegeAfterRevoke"] = priv_after_revoke

        # 收盘 +1s 投递 K3
        common.wait_until(k3_open + common.BAR + timedelta(seconds=1), "K3 收盘 + 1s（投递）")
        runner_log = runner_log_path()
        runner_log_before = log_offset(runner_log)
        common.ingest(ingest_client, report, "场景a 投递 K3（open B0+10m, close 112）",
                      [common.make_candle(symbol, k3_open, 112)], expect_changed=1, expect_unchanged=0)
        ctx["scenarioA"]["dropAt"] = common.iso_z(common.utc_now())

        # +7s 取诊断
        common.wait_until(k3_open + common.BAR + timedelta(seconds=7), "K3 收盘 + 7s（诊断）")
        diag_a_pending = common.get_diagnosis(api, task_id)
        common.require_check(
            report, "场景a +7s 诊断 RUNNER WARN 含「尚未被策略处理」",
            diag_a_pending, "RUNNER", "WARN", ("尚未被策略处理",),
        )
        snap_a_pending = common.snapshot(api, task_id)
        report.require(
            "场景a +7s orders 仍 1、无 K3 信号（写 signals 失败）",
            snap_a_pending["orders"]["total"] == 1 and snap_a_pending["plans"]["total"] == 1
            and snap_a_pending["signals"]["total"] == 1
            and not common.signal_bars(snap_a_pending, k3_open),
            f"signals={snap_a_pending['signals']['total']} plans={snap_a_pending['plans']['total']} "
            f"orders={snap_a_pending['orders']['total']} k3Signals={len(common.signal_bars(snap_a_pending, k3_open))}",
        )
        common.capture_state(api, ctx, "scenarioA-pending")
        common.capture_ui(api, ctx, "runnerPending")

        # +12s GRANT 恢复并核对
        common.wait_until(k3_open + common.BAR + timedelta(seconds=12), "K3 收盘 + 12s（GRANT 恢复）")
        common.pg_privilege_exec([GRANT_SQL])
        priv_restored = common.has_signals_insert_privilege()
        report.require(
            "场景a GRANT 恢复后 has_table_privilege = true",
            priv_restored is True,
            f"hasPrivilege={priv_restored}",
        )
        grant_ok = True
        ctx["scenarioA"]["privilegeAfterGrant"] = priv_restored
        ctx["scenarioA"]["grantAt"] = common.iso_z(common.utc_now())

        # 等 orders 恰好变成 2 且 FILLED（上限 90s）
        try:
            snap_a_recovered = common.poll_orders_filled(api, task_id, 2, timeout_sec=90)
            recovered_ok = True
            recovered_detail = (
                f"orders={snap_a_recovered['orders']['total']} fills={snap_a_recovered['fills']['total']} "
                f"signals={snap_a_recovered['signals']['total']} plans={snap_a_recovered['plans']['total']}"
            )
        except common.RunFailure as exc:
            snap_a_recovered = common.snapshot(api, task_id)
            recovered_ok = False
            recovered_detail = str(exc)[:400]
        report.check(
            "场景a 恢复写权限后 orders 恰好 2 且 FILLED（≤90s）",
            recovered_ok
            and snap_a_recovered["fills"]["total"] == 2
            and snap_a_recovered["plans"]["total"] == 2
            and snap_a_recovered["signals"]["total"] == 2
            and len(common.signal_bars(snap_a_recovered, k3_open)) == 1,
            recovered_detail,
        )
        if not recovered_ok:
            # 如实 FAIL：检查是否 10 次放弃（信号丢失）
            log_text = read_log_tail(runner_log, runner_log_before)
            gave_up_lines = [l.strip()[:400] for l in log_text.splitlines() if "giving up on" in l]
            ctx["scenarioA"]["recoveryFailureLog"] = gave_up_lines[-10:]
            common.say(
                "[FAIL] 场景a 未恢复：若 runner 在 REVOKE 窗口内达到 10 次尝试被放弃（信号丢失），"
                f"日志放弃行={common.body_text(gave_up_lines[-5:], 500)}"
            )
        ctx["scenarioA"]["recovered"] = recovered_ok

        # 等 30s 确认没有第 3 张
        common.say("  … 场景a 恢复后等 30s 确认无第 3 张订单")
        samples_a = common.watch_counts(api, task_id, 30.0, interval=5.0)
        last_a = samples_a[-1]
        report.require(
            "场景a 恢复后等 30s：orders 仍 2、fills 仍 2、无第 3 张",
            last_a["orders"] == 2 and last_a["fills"] == 2 and last_a["plans"] == 2
            and all(s["orders"] == 2 for s in samples_a),
            f"samples={common.body_text(samples_a, 500)}",
        )
        ctx["scenarioA"]["samplesAfterRecovery"] = samples_a

        # 从 runner.log 摘录 K3 对应失败重试行
        log_text = read_log_tail(runner_log, runner_log_before)
        excerpt = extract_runner_failure_lines(log_text, common.iso_z(k3_open))
        ctx["scenarioA"]["runnerLogExcerpt"] = excerpt
        report.require(
            "场景a runner.log 摘录到 K3 对应失败重试行（handle_candle failed / attempt），且无 giving up",
            excerpt["hasRetryLine"] and not excerpt["gaveUpLines"],
            f"matchedCount={excerpt['matchedCount']} gaveUp={excerpt['gaveUpLines'][:3]} "
            f"sample={common.body_text(excerpt['matchedLines'][:4], 600)}",
        )
        common.capture_state(api, ctx, "scenarioA-recovered")
        accounting_a = common.verify_accounting(
            report, "场景a 恢复后", api, ctx, expected_orders=2, expected_plans=2, expected_signals=2
        )
        ctx["accountingScenarioA"] = accounting_a
    finally:
        # 崩溃路径也必须恢复 INSERT 权限
        try:
            if revoked and not grant_ok:
                common.pg_privilege_exec([GRANT_SQL])
                common.say("[finally] 场景a 兜底 GRANT INSERT ON TABLE signals TO runtime_sandbox 已完成")
            priv_final = common.has_signals_insert_privilege()
            report.check(
                "场景a finally：signals INSERT 权限已对 runtime_sandbox 恢复（true）",
                priv_final is True,
                f"hasPrivilege={priv_final} revoked={revoked} grant_ok={grant_ok}",
            )
            ctx["scenarioA"]["privilegeFinal"] = priv_final
        except Exception as exc:  # noqa: BLE001
            report.check(
                "场景a finally：signals INSERT 权限已对 runtime_sandbox 恢复（true）",
                False, f"{type(exc).__name__}: {exc}"[:300],
            )

    # ---- K4(B0+15m)=80 复位（SMA3=94） ----
    common.wait_until(k4_open + common.BAR + timedelta(seconds=2), "K4 收盘 + 2s（复位）")
    common.ingest(ingest_client, report, "投递 K4（open B0+15m, close 80 复位）",
                  [common.make_candle(symbol, k4_open, 80)], expect_changed=1, expect_unchanged=0)
    k4_epoch = str(int(k4_open.timestamp()))
    try:
        common.poll_until(
            "runner 进度行 last_id = K4 epoch",
            lambda: common.db_cursor_row(instrument_id).get("lastId") == k4_epoch, 40,
        )
        k4_done = True
        k4_detail = f"cursor={common.db_cursor_row(instrument_id)} expected={k4_epoch}"
    except common.RunFailure as exc:
        k4_done = False
        k4_detail = str(exc)
    report.check("K4 已被 runner 处理（进度行 last_id = K4 开盘 epoch 秒）", k4_done, k4_detail)
    snap_k4 = common.snapshot(api, task_id)
    report.require(
        "K4 复位后无新信号/订单（signals=2 plans=2 orders=2 fills=2）",
        snap_k4["signals"]["total"] == 2 and not common.signal_bars(snap_k4, k4_open)
        and snap_k4["plans"]["total"] == 2 and snap_k4["orders"]["total"] == 2
        and snap_k4["fills"]["total"] == 2,
        f"signals={snap_k4['signals']['total']} plans={snap_k4['plans']['total']} "
        f"orders={snap_k4['orders']['total']} fills={snap_k4['fills']['total']}",
    )
    common.capture_state(api, ctx, "reset-k4")

    # =================== 场景 b：停机未接收 + 重启 ===================
    # 任务原文写 B0+20m−5s 停 runner，但 K4（open B0+15m）收盘为 B0+20m，停早会令 K4 无法被处理；
    # 取 K5 收盘（B0+25m）前 5s 停 runner，保证 K4 复位已被处理且 runner 在 K5 投递（B0+25m+2s）前离线。
    common.wait_until(k5_open + common.BAR - timedelta(seconds=5), "K5 收盘前 5s（helper 停 runner）")
    plans_before_restart = common.plan_signature(common.snapshot(api, task_id))
    ctx["scenarioB"] = {"plansBeforeRestart": plans_before_restart}

    rc, out, err = run_wrapper("__stop_runner", timeout=90.0)
    kv = parse_kv_lines(out)
    old_runner_pid = kv.get("OLD_PID", "")
    report.require(
        "场景b __stop_runner 停止 runner 成功（STOP_OK=1，旧 pid 已退出）",
        rc == 0 and kv.get("STOP_OK") == "1",
        f"rc={rc} OLD_PID={old_runner_pid} output={(out + err)[-400:]}",
    )
    ctx["scenarioB"]["oldRunnerPid"] = old_runner_pid

    # B0+25m+2s 投递 K5（Java 在线，NOTIFY 无人接收）
    common.wait_until(k5_open + common.BAR + timedelta(seconds=2), "K5 收盘 + 2s（runner 停机投递）")
    common.ingest(ingest_client, report, "场景b runner 停机时投递 K5（open B0+20m, close 115）",
                  [common.make_candle(symbol, k5_open, 115)], expect_changed=1, expect_unchanged=0)
    common.say("  … 等待 30s 确认 NOTIFY 无人接收：orders 仍 2、无 K5 信号")
    samples_b = common.watch_counts(api, task_id, 30.0, interval=5.0)
    last_b = samples_b[-1]
    snap_b1 = common.snapshot(api, task_id)
    report.require(
        "场景b runner 停机 30s 内：orders 仍 2、signals 无 K5（总计 2）",
        last_b["orders"] == 2 and last_b["fills"] == 2 and all(s["orders"] == 2 for s in samples_b)
        and snap_b1["signals"]["total"] == 2 and not common.signal_bars(snap_b1, k5_open),
        f"samples={common.body_text(samples_b, 500)} k5Signals={len(common.signal_bars(snap_b1, k5_open))}",
    )
    ctx["scenarioB"]["samplesWhileRunnerDown"] = samples_b

    # B0+25m+10s 停 execution 与 Java
    common.wait_until(k5_open + common.BAR + timedelta(seconds=10), "K5 收盘 + 10s（停 execution 与 Java）")
    rc_e, out_e, err_e = run_wrapper("__stop_execution", timeout=90.0)
    kv_e = parse_kv_lines(out_e)
    report.require(
        "场景b __stop_execution 停止 execution engine 成功（STOP_OK=1）",
        rc_e == 0 and kv_e.get("STOP_OK") == "1",
        f"rc={rc_e} OLD_PID={kv_e.get('OLD_PID')} output={(out_e + err_e)[-400:]}",
    )
    ctx["scenarioB"]["oldExecutionPid"] = kv_e.get("OLD_PID")

    rc_j, out_j, err_j = run_wrapper("__stop_java", timeout=120.0)
    kv_j = parse_kv_lines(out_j)
    report.require(
        "场景b __stop_java 停止隔离 Java 成功（STOP_OK=1，外部 1551 不受影响）",
        rc_j == 0 and kv_j.get("STOP_OK") == "1",
        f"rc={rc_j} OLD_PID={kv_j.get('OLD_PID')} output={(out_j + err_j)[-400:]}",
    )
    ctx["scenarioB"]["oldJavaPid"] = kv_j.get("OLD_PID")

    # 等到 B0+30m+40s（K5 收盘已 5m40s）
    common.wait_until(k5_open + common.BAR + timedelta(minutes=5, seconds=40), "B0+30m+40s（K5 收盘已 5m40s）")

    # __restart_java + health_up + start execution + check_workers + runner 仍停机时取诊断
    rc_rj, out_rj, err_rj = run_wrapper("__restart_java", timeout=360.0)
    kv_rj = parse_kv_lines(out_rj)
    new_java_pid = kv_rj.get("NEW_PID", "")
    report.require(
        "场景b __restart_java 重启隔离 Java 成功（RESTART_JAVA=PASS、新 pid、旧 1551 不受影响）",
        rc_rj == 0 and kv_rj.get("RESTART_JAVA") == "PASS"
        and new_java_pid.isdigit() and new_java_pid != (kv_j.get("OLD_PID") or ""),
        f"rc={rc_rj} old={kv_j.get('OLD_PID')} NEW_PID={new_java_pid} output={(out_rj + err_rj)[-500:]}",
    )
    ctx["scenarioB"]["newJavaPid"] = new_java_pid

    rc_je, out_je, err_je = run_wrapper("__start_execution", timeout=180.0)
    kv_je = parse_kv_lines(out_je)
    report.require(
        "场景b 启动 execution engine 成功（START_OK=1、CHECK_WORKERS_RC=0）",
        rc_je == 0 and kv_je.get("START_OK") == "1" and kv_je.get("CHECK_WORKERS_RC") == "0",
        f"rc={rc_je} NEW_PID={kv_je.get('NEW_PID')} CHECK_WORKERS_RC={kv_je.get('CHECK_WORKERS_RC')} output={(out_je + err_je)[-400:]}",
    )
    ctx["scenarioB"]["newExecutionPid"] = kv_je.get("NEW_PID")

    # runner 仍停机时取诊断
    diag_b_pending = common.get_diagnosis(api, task_id)
    common.require_check(
        report, "场景b Java 重启后、runner 仍停机时诊断 RUNNER WARN 含「尚未被策略处理」",
        diag_b_pending, "RUNNER", "WARN", ("尚未被策略处理",),
    )
    snap_b2 = common.snapshot(api, task_id)
    report.require(
        "场景b Java 重启后、runner 仍停机时 orders 仍 2、无 K5 信号",
        snap_b2["orders"]["total"] == 2 and snap_b2["fills"]["total"] == 2
        and snap_b2["signals"]["total"] == 2 and not common.signal_bars(snap_b2, k5_open),
        f"signals={snap_b2['signals']['total']} plans={snap_b2['plans']['total']} orders={snap_b2['orders']['total']}",
    )
    common.capture_state(api, ctx, "scenarioB-java-restarted-runner-down")

    # 重发 K5（原样，changed=0）
    common.ingest(ingest_client, report, "场景b 重发 K5（原样，runner 仍停机）",
                  [common.make_candle(symbol, k5_open, 115)], expect_changed=0, expect_unchanged=1)

    # 启动 runner（新进程，记录新旧 pid）
    runner_log = runner_log_path()
    runner_log_before_b = log_offset(runner_log)
    rc_sr, out_sr, err_sr = run_wrapper("__start_runner", timeout=180.0)
    kv_sr = parse_kv_lines(out_sr)
    new_runner_pid = kv_sr.get("NEW_PID", "")
    report.require(
        "场景b 启动 runner 成功（START_OK=1、新 pid 不同于旧 pid、LISTEN 与进度行就绪）",
        rc_sr == 0 and kv_sr.get("START_OK") == "1" and new_runner_pid.isdigit()
        and new_runner_pid != old_runner_pid,
        f"rc={rc_sr} old={old_runner_pid} NEW_PID={new_runner_pid} output={(out_sr + err_sr)[-500:]}",
    )
    ctx["scenarioB"]["newRunnerPid"] = new_runner_pid

    common.say("  … 启动 runner 后等 10s（冷启动跳过陈旧 K5、记录进度）")
    time.sleep(10.0)
    k5_epoch = str(int(k5_open.timestamp()))

    def k5_progress() -> dict[str, Any] | None:
        row = common.db_cursor_row(instrument_id)
        return row if row.get("lastId") == k5_epoch else None

    try:
        cursor_b = common.poll_until(
            f"runner 进度行 last_id = K5 开盘 epoch 秒（{k5_epoch}）",
            k5_progress, 20,
        )
        cursor_b_ok = True
        cursor_b_detail = f"cursor={cursor_b} expected={k5_epoch}"
    except common.RunFailure as exc:
        cursor_b_ok = False
        cursor_b_detail = f"{exc}; cursor={common.db_cursor_row(instrument_id)}"
    report.require("场景b 启动 runner 后进度行 last_id = K5 开盘 epoch 秒", cursor_b_ok, cursor_b_detail)
    ctx["scenarioB"]["cursorAfterRestart"] = common.db_cursor_row(instrument_id)

    diag_b_skip = common.get_diagnosis(api, task_id)
    common.require_check(
        report, "场景b 启动 runner 后诊断 RUNNER WARN 含「已过新鲜窗口」「已按陈旧」「不补单」",
        diag_b_skip, "RUNNER", "WARN", RUNNER_OLD_SKIP_TEXT,
    )
    snap_b3 = common.snapshot(api, task_id)
    report.require(
        "场景b 启动 runner 后零陈旧订单：signals 无 K5、orders 仍 2、fills 仍 2、plans 仍 2",
        snap_b3["signals"]["total"] == 2 and not common.signal_bars(snap_b3, k5_open)
        and snap_b3["orders"]["total"] == 2 and snap_b3["fills"]["total"] == 2
        and snap_b3["plans"]["total"] == 2,
        f"signals={snap_b3['signals']['total']} k5Signals={len(common.signal_bars(snap_b3, k5_open))} "
        f"plans={snap_b3['plans']['total']} orders={snap_b3['orders']['total']} fills={snap_b3['fills']['total']}",
    )
    log_text_b = read_log_tail(runner_log, runner_log_before_b)
    k5_iso = common.iso_z(k5_open)
    k5_variants = (
        k5_iso,
        k5_iso.replace("T", " ").replace("Z", ""),
        k5_iso.replace("T", " ").replace("Z", "+00:00"),
    )
    cold_skip_lines = [
        l.strip()[:300] for l in log_text_b.splitlines()
        if "cold start skip" in l and instrument_id in l
        and any(v in l for v in k5_variants)
    ] or [
        l.strip()[:300] for l in log_text_b.splitlines()
        if "cold start skip" in l and instrument_id in l
    ]
    ctx["scenarioB"]["coldStartSkipLogLines"] = cold_skip_lines[:10]
    report.check(
        "场景b runner.log 出现 cold start skip 行（K5 冷启动跳过）",
        bool(cold_skip_lines),
        f"lines={common.body_text(cold_skip_lines[:3], 500)}",
    )
    common.capture_state(api, ctx, "scenarioB-after-runner-start")

    # ---- 回补 K6(B0+25m)=70 复位（新鲜：收盘仅 2s）----
    common.wait_until(k6_open + common.BAR + timedelta(seconds=2), "K6 收盘 + 2s（回补 K6=70 复位）")
    common.ingest(ingest_client, report, "场景b 回补 K6（open B0+25m, close 70 复位）",
                  [common.make_candle(symbol, k6_open, 70)], expect_changed=1, expect_unchanged=0)
    k6_epoch = str(int(k6_open.timestamp()))
    try:
        common.poll_until(
            "runner 进度行 last_id = K6 epoch",
            lambda: common.db_cursor_row(instrument_id).get("lastId") == k6_epoch, 40,
        )
        k6_done = True
        k6_detail = f"cursor={common.db_cursor_row(instrument_id)} expected={k6_epoch}"
    except common.RunFailure as exc:
        k6_done = False
        k6_detail = str(exc)
    report.check("场景b K6 已被 runner 处理（进度行 last_id = K6 开盘 epoch 秒）", k6_done, k6_detail)
    snap_k6 = common.snapshot(api, task_id)
    report.require(
        "场景b K6 复位后无新信号/订单（signals=2 plans=2 orders=2 fills=2，K6 无信号）",
        snap_k6["signals"]["total"] == 2 and not common.signal_bars(snap_k6, k6_open)
        and snap_k6["plans"]["total"] == 2 and snap_k6["orders"]["total"] == 2
        and snap_k6["fills"]["total"] == 2,
        f"signals={snap_k6['signals']['total']} k6Signals={len(common.signal_bars(snap_k6, k6_open))} "
        f"plans={snap_k6['plans']['total']} orders={snap_k6['orders']['total']}",
    )
    common.capture_state(api, ctx, "scenarioB-reset-k6")

    # ---- K7(B0+30m)=118 在 B0+35m+2s 投递（新鲜触发） ----
    common.wait_until(k7_open + common.BAR + timedelta(seconds=2), "K7 收盘 + 2s（新鲜触发）")
    common.ingest(ingest_client, report, "场景b 投递 K7（open B0+30m, close 118 新鲜触发）",
                  [common.make_candle(symbol, k7_open, 118)], expect_changed=1, expect_unchanged=0)
    snap_k7 = common.poll_orders_filled(api, task_id, 3, timeout_sec=120)
    k7_signals = common.signal_bars(snap_k7, k7_open)
    report.require(
        "场景b K7 新鲜触发后恰好 1 张新 FILLED（orders=3 fills=3 plans=3 signals=3，K7 为 BUY）",
        len(k7_signals) == 1 and k7_signals[0].get("side") == "BUY"
        and snap_k7["signals"]["total"] == 3 and snap_k7["plans"]["total"] == 3
        and snap_k7["orders"]["total"] == 3 and snap_k7["fills"]["total"] == 3,
        f"signals={snap_k7['signals']['total']} plans={snap_k7['plans']['total']} "
        f"orders={snap_k7['orders']['total']} fills={snap_k7['fills']['total']}",
    )
    common.capture_state(api, ctx, "scenarioB-k7-fill")

    # 复投 K7 等 30s 仍 3
    repost = common.ingest(ingest_client, report, "场景b 复投 K7（原样）",
                           [common.make_candle(symbol, k7_open, 118)],
                           expect_changed=0, expect_unchanged=1)
    ctx["repostResponse"] = {k: repost.get(k) for k in ("received", "changed", "unchanged")}
    common.say("  … 复投 K7 完成，等 30s 确认仍 3 张")
    samples_k7 = common.watch_counts(api, task_id, 30.0, interval=5.0)
    last_k7 = samples_k7[-1]
    report.require(
        "场景b 复投 K7 等 30s：orders 仍 3、fills 仍 3、plans 仍 3、signals 仍 3",
        last_k7["orders"] == 3 and last_k7["fills"] == 3 and last_k7["plans"] == 3
        and last_k7["signals"] == 3 and all(s["orders"] == 3 for s in samples_k7),
        f"samples={common.body_text(samples_k7, 500)}",
    )
    ctx["scenarioB"]["samplesAfterK7"] = samples_k7

    # 重启前后旧计划状态不变
    plans_after_restart = common.plan_signature(common.snapshot(api, task_id))
    old_before = [p for p in plans_before_restart]
    old_after = [p for p in plans_after_restart if p.get("publicId") in {x.get("publicId") for x in old_before}]
    report.require(
        "场景b 重启前后旧计划（2 张）状态/执行备注/订单关联不变（未补派发）",
        old_after == old_before and len(old_before) == 2,
        f"before={common.body_text(old_before, 500)} after={common.body_text(old_after, 500)}",
    )
    ctx["scenarioB"]["plansAfterRestart"] = plans_after_restart

    common.capture_state(api, ctx, "scenarioB-after-repost")
    accounting_b = common.verify_accounting(
        report, "R13-3 结束", api, ctx, expected_orders=3, expected_plans=3, expected_signals=3
    )
    ctx["accounting"] = accounting_b


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="r13-3-notify-restart.py", description="R13-3 通知中断与进程重启探测")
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
        # 1) 保证 signals INSERT 权限已恢复（即使场景 a 的 finally 未跑到）
        try:
            if not common.has_signals_insert_privilege():
                common.pg_privilege_exec([GRANT_SQL])
                common.say("[finally] 检测到 signals INSERT 权限缺失，已执行 GRANT 恢复")
            priv_ok = common.has_signals_insert_privilege()
            report.check(
                "R13-3 finally：runtime_sandbox 对 signals 的 INSERT 权限为 true",
                priv_ok is True, f"hasPrivilege={priv_ok}",
            )
        except Exception as exc:  # noqa: BLE001
            report.check(
                "R13-3 finally：runtime_sandbox 对 signals 的 INSERT 权限为 true",
                False, f"{type(exc).__name__}: {exc}"[:300],
            )
        # 2) 确保 runner / Java / execution 均在运行
        try:
            ensure_processes_running(report, ctx)
        except Exception as exc:  # noqa: BLE001
            report.check("R13-3 finally：进程运行状态确认", False, f"{type(exc).__name__}: {exc}"[:250])
        # 3) 关闭交易
        if ctx.get("api") is not None and ctx.get("tradeTaskPublicId") and ctx.get("accountPublicId"):
            try:
                cleanup = common.disable_trade(ctx["api"], report, "R13-3 finally", ctx["tradeTaskPublicId"])
                ctx["cleanup"] = {"enabled": cleanup.get("enabled"), "status": cleanup.get("status")}
            except Exception as exc:  # noqa: BLE001
                report.check("R13-3 finally 关闭交易", False, f"{type(exc).__name__}: {exc}"[:300])
        else:
            common.say("[note] R13-3 无已创建交易需要关闭")

    summary = {k: v for k, v in ctx.items() if k != "api"}
    return common.finish("r13-3-notify-restart", report, summary, Path(args.out_dir), fatal)


if __name__ == "__main__":
    raise SystemExit(main())
