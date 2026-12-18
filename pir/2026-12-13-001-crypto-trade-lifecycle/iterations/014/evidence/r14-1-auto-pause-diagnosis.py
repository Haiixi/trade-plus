#!/usr/bin/env python3
"""R14-1 策略连续报错自动暂停后运行诊断探测（隔离栈，正式 API + 签名行情 + 只读 SQL）。

场景（策略模板：收盘 close > SMA3(close) 时 BUY；预热 6 根收盘 105..100；投递 = 收盘 + 2s）：
  1. 准备：注册 / PAPER 账户（cash 10000）/ 指标 <symbol> SMA3 / 引用该指标的策略 /
     AUTO 交易（riskPct=0.5）并开启；预热 6 根。
  2. K1（open B0，close 70 不触发）：等 runner 进度行到 K1；诊断 SIGNAL INFO「已评估」「无触发」，
     STRATEGY OK，整体 HEALTHY（ACTIVE 正常态对照）。
  3. POST /strategies/{id}/pause → 200 PAUSED；诊断（PAUSED，进度 K1）统一非 ACTIVE 断言。
  4. K2（open B0+5m，close 115 本应触发）投递后等 20s：signals/plans/orders/fills 不变、现金 10000；
     诊断按实际 cursor 状态断言自洽文案（cursor 落后 → RUNNER WARN +「未被评估」；追平 → 无
     「策略运行器中断」RUNNER + SIGNAL「未产生信号」）；全部 message 不含「已评估」「无触发」；
     uiCapture.paused。
  5. POST resume + PUT 指标改名（name 加后缀 " renamed"）→ 200 ACTIVE。
  6. K3（open B0+10m，close 112）：改名后策略收盘报错第 1 次，status ACTIVE、error_count=1、
     进度行到 K3；诊断保持第 13 轮行为（STRATEGY_ERROR WARN + SIGNAL「策略报错」「未产生信号」，
     不含「无触发」）。
  7. K4–K7（open B0+15m … B0+30m，close 112）：连续报错第 2–5 次；K7 后 status=ERROR、
     error_count=5（自动暂停），进度行到 K7；诊断按统一非 ACTIVE 断言。
  8. K8（open B0+35m，close 112）：策略 ERROR 不评估；投递后等 20s；诊断统一非 ACTIVE 断言；
     uiCapture.errorPaused。
  9. 指标改回原名 + POST resume（ERROR→ACTIVE）；下一根收盘前读一次诊断原样存
     transitionAfterResume（只断言不含「策略未在运行」、订单数不变，不断言 SIGNAL 文案）。
  10. K9（open B0+40m，close 120）：恰好 1 张 FILLED（BUY，≤120s）；SQL error_count=0、
      last_error 空；诊断 SIGNAL INFO「已触发信号」、STRATEGY OK、HEALTHY；再等 30s 订单仍为 1；
      verify_accounting(1,1,1)。
  11. finally：若策略非 ACTIVE 先 resume，再 POST disable 关闭交易，记录 cleanup。

模式：
  * 默认 run：完整场景，结果 JSON `r14-1-auto-pause-diagnosis-<UTC>.json` 写脚本目录。
  * --plan：只打印步骤与时间表（按当前时刻算 B0 与预热时间），不发请求、不读库、不落盘。
  * --smoke：只跑到 K1 基线 + 暂停后读一次诊断并原样打印（不依赖修复文案），用于验证公共模块
    调用；结果 JSON `r14-1-auto-pause-diagnosis-smoke-<UTC>.json`。

凭据只从环境变量读取；输出经公共模块脱敏；只读 SQL 仅经过 r13-probe-common 的 READ ONLY 包装。
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
COMMON_PATH = HERE.parent.parent / "013" / "evidence" / "r13-probe-common.py"
SCRIPT_NAME = "r14-1-auto-pause-diagnosis"
SMOKE_NAME = "r14-1-auto-pause-diagnosis-smoke"

WARMUP_CLOSES = [105, 104, 103, 102, 101, 100]
K_CLOSES = {1: 70, 2: 115, 3: 112, 4: 112, 5: 112, 6: 112, 7: 112, 8: 112, 9: 120}
ZERO_TABS = ("signals", "plans", "orders", "fills", "positions")


def _load_common() -> Any:
    spec = importlib.util.spec_from_file_location("r13_probe_common", COMMON_PATH)
    if spec is None or spec.loader is None:
        raise SystemExit(f"[FATAL] 无法加载公共模块 {COMMON_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["r13_probe_common"] = module
    spec.loader.exec_module(module)
    return module


common = _load_common()


# ---------------------------------------------------------------------------
# --plan（不发请求、不读库、不落盘）
# ---------------------------------------------------------------------------

PLAN_ROWS = [
    (
        "准备（B0 前）",
        "注册/账户/指标/策略/交易+开启",
        "预热 6 根收盘 105..100（warmup_starts(now)，与 B0 无关）；指标 <symbol> SMA3；"
        "引用该指标的策略；AUTO 交易 riskPct=0.5；开启早于 B0",
    ),
    (
        "B0+5m+2s",
        "投递 K1（open B0, close 70）",
        "SMA3=(101+100+70)/3=90.33 → 不触发；等 runner 进度行到 K1；诊断 SIGNAL INFO"
        "「已评估」「无触发」、STRATEGY OK、整体 HEALTHY",
    ),
    (
        "K1 处理后",
        "正式 API 暂停策略",
        "POST /api/v1/strategies/{id}/pause → 200 PAUSED；诊断（PAUSED，进度 K1）：全部 message 不含"
        "「已评估」「无触发」；SIGNAL WARN 含「策略未在运行」「状态 PAUSED」「未产生信号」；"
        "STRATEGY BLOCK 含「策略状态为 PAUSED」；整体 BLOCKED",
    ),
    (
        "B0+10m+2s",
        "投递 K2（open B0+5m, close 115）",
        "本应触发但策略 PAUSED 不评估；等 20s：signals/plans/orders/fills 不变、cash 10000；"
        "按实际 cursor 断言自洽文案（落后 → RUNNER WARN 含「策略未在运行」「状态 PAUSED」、"
        "SIGNAL 含「未被评估」；追平 → 无「策略运行器中断」RUNNER、SIGNAL 含「未产生信号」）；"
        "uiCapture.paused",
    ),
    (
        "B0+10m+22s 后",
        "resume 策略 + 指标改名",
        "POST resume → 200 ACTIVE；PUT /api/v1/custom-indicators/{id} name=<原名> renamed → 200 ACTIVE",
    ),
    (
        "B0+15m+2s",
        "投递 K3（open B0+10m, close 112）",
        "指标名已变 → 策略收盘处理报错第 1 次；等 cursor 到 K3；SQL status=ACTIVE、error_count=1；"
        "诊断 STRATEGY_ERROR WARN 含原指标名与「报错」、SIGNAL INFO 含「策略报错」「未产生信号」"
        "且不含「无触发」",
    ),
    (
        "B0+20m+2s",
        "投递 K4（open B0+15m, close 112）",
        "连续报错第 2 次；SQL error_count=2、status=ACTIVE；诊断同第 13 轮口径",
    ),
    (
        "B0+25m+2s",
        "投递 K5（open B0+20m, close 112）",
        "连续报错第 3 次；SQL error_count=3、status=ACTIVE；诊断同第 13 轮口径",
    ),
    (
        "B0+30m+2s",
        "投递 K6（open B0+25m, close 112）",
        "连续报错第 4 次；SQL error_count=4、status=ACTIVE；诊断同第 13 轮口径",
    ),
    (
        "B0+35m+2s",
        "投递 K7（open B0+30m, close 112）",
        "连续报错第 5 次 → 自动暂停；等 cursor 到 K7；SQL status=ERROR、error_count=5；诊断按统一"
        "非 ACTIVE 断言（ERROR）：SIGNAL WARN、STRATEGY BLOCK 含「策略状态为 ERROR」与指标原名、"
        "整体 BLOCKED、全部 message 不含「已评估」「无触发」",
    ),
    (
        "B0+40m+2s",
        "投递 K8（open B0+35m, close 112）",
        "策略 ERROR 不评估；等 20s；按实际 cursor 断言自洽文案；signals/plans/orders/fills 不变、"
        "cash 10000；uiCapture.errorPaused",
    ),
    (
        "B0+40m+22s 后",
        "指标改回原名 + resume",
        "PUT 指标 name=原名 → 200 ACTIVE；POST resume（ERROR→ACTIVE）→ 200；读一次过渡期诊断原样"
        "存 transitionAfterResume，只断言不含「策略未在运行」、订单数不变，不断言 SIGNAL 文案",
    ),
    (
        "B0+45m+2s",
        "投递 K9（open B0+40m, close 120）",
        "新鲜触发；等恰好 1 张 FILLED（BUY、signals=plans=orders=fills=1，≤120s）；SQL error_count=0、"
        "last_error 空；诊断 SIGNAL INFO 含「已触发信号」、STRATEGY OK、HEALTHY、任何 message 不含"
        "「策略未在运行」；再等 30s 订单仍为 1；verify_accounting(1,1,1)",
    ),
    (
        "finally",
        "恢复策略（若无）+ 关闭交易",
        "若策略非 ACTIVE 先 POST resume；POST /trade-tasks/{id}/disable（closePositions=false）；"
        "记录 cleanup（策略状态、进度行、任务状态）",
    ),
]

PLAN_ASSERTIONS = [
    "K1 ACTIVE 正常态：SIGNAL INFO 含「已评估」「无触发」；STRATEGY OK「策略运行中」；整体 status=HEALTHY",
    "暂停后 K1 / 暂停后 K2 / ERROR 后 K7 / ERROR 后 K8 统一：全部 message 不含「已评估」「无触发」；"
    "SIGNAL WARN 含「策略未在运行」「状态 <实际状态>」；STRATEGY BLOCK 含「策略状态为 <实际状态>」"
    "（ERROR 还含指标原名）；整体 BLOCKED",
    "非 ACTIVE 观察点的 RUNNER/SIGNAL 按实际 cursor：落后 → RUNNER WARN 含「策略未在运行」且不含"
    "「策略运行器中断」+ SIGNAL 含「未被评估」；追平 → 无含「策略运行器中断」的 RUNNER + SIGNAL 含"
    "「未产生信号」；每个观察点记录只读 SQL cursor（last_id/updated_at）与策略行",
    "非 ACTIVE 期间无新增 signals/plans/orders/fills，现金 10000",
    "改名后 K3–K6：SQL error_count 依次 1..4、status=ACTIVE；诊断 STRATEGY_ERROR WARN 含原指标名与"
    "「报错」、SIGNAL INFO 含「策略报错」「未产生信号」且不含「无触发」",
    "K7：SQL status=ERROR、error_count=5、cursor=K7；诊断走统一 ERROR 断言",
    "恢复过渡期（恢复原名并 resume 后、K9 收盘前）：transitionAfterResume 原样记录；不含「策略未在运行」、"
    "orders 不变；不断言 SIGNAL 文案",
    "K9：恰好 1 张 FILLED BUY；SQL error_count=0、last_error 空；SIGNAL INFO 含「已触发信号」、"
    "STRATEGY OK、整体 HEALTHY、任何 message 不含「策略未在运行」；30s 后仍 1 单；账务核对通过",
    "finally：若策略非 ACTIVE 先 resume，再关闭交易；记录 cleanup",
]


def print_plan() -> None:
    now = common.utc_now()
    b0 = common.compute_b0(now, min_lead_sec=150)
    common.plan_banner(SCRIPT_NAME + ".py", "R14-1 策略连续报错自动暂停后的运行诊断")
    print(f"当前 UTC 时刻: {common.iso_z(now)}")
    print(f"B0（按当前时刻计算，对齐 5 分钟边界，距当前至少 150s）= {common.iso_z(b0)}")
    print("K 线时间表（投递 = 收盘 + 2 秒）：")
    print(f"  {'K':<3} {'open':<21} {'close':<21} {'delivery':<21} 收盘价")
    for idx in range(1, 10):
        op = b0 + common.BAR * (idx - 1)
        print(
            f"  K{idx:<2} {common.iso_z(op):<21} {common.iso_z(op + common.BAR):<21} "
            f"{common.iso_z(op + common.BAR + timedelta(seconds=2)):<21} {K_CLOSES[idx]}"
        )
    print()
    common.print_warmup_plan()
    print("步骤时间表（相对 B0）：")
    common.plan_table(PLAN_ROWS)
    print("断言清单：")
    for item in PLAN_ASSERTIONS:
        print(f"  - {item}")
    print()


# ---------------------------------------------------------------------------
# 公共小工具
# ---------------------------------------------------------------------------


def trim(value: Any, limit: int = 400) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[:limit] + "…"


def counts_of(snap: dict[str, Any]) -> dict[str, int]:
    return {tab: int(snap[tab]["total"]) for tab in ZERO_TABS}


def compact_strategy(row: dict[str, str]) -> dict[str, str]:
    out = dict(row)
    if "lastError" in out:
        out["lastError"] = trim(out.get("lastError"), 300)
    return out


def put_indicator(api: Any, indicator_id: str, payload: dict[str, Any]) -> tuple[int, Any]:
    return common.call_raw(api, "PUT", f"{common.INDICATORS_PATH}/{indicator_id}", payload)


def pause_strategy(api: Any, strategy_id: str) -> tuple[int, Any]:
    return common.call_raw(api, "POST", f"/api/v1/strategies/{strategy_id}/pause", None)


def resume_strategy(api: Any, strategy_id: str) -> tuple[int, Any]:
    return common.call_raw(api, "POST", f"/api/v1/strategies/{strategy_id}/resume", None)


def runner_processed(instrument_id: str, open_time: datetime) -> Any:
    epoch = str(int(open_time.timestamp()))

    def probe() -> dict[str, str] | None:
        row = common.db_cursor_row(instrument_id)
        return row if row.get("lastId") == epoch else None

    return probe


def wait_cursor_required(
    report: Any, instrument_id: str, open_time: datetime, label: str, timeout: float = 45.0
) -> dict[str, str]:
    epoch = str(int(open_time.timestamp()))
    try:
        row = common.poll_until(
            f"{label} runner 进度行 last_id={epoch}", runner_processed(instrument_id, open_time), timeout
        )
    except common.RunFailure as exc:
        report.require(f"{label} runner 进度行 last_id = 开盘 epoch 秒（{epoch}）", False, str(exc))
        raise
    report.check(
        f"{label} runner 进度行 last_id = 开盘 epoch 秒（{epoch}）",
        True,
        f"cursor={common.body_text(row, 300)}",
    )
    return row


def wait_error_count_required(
    report: Any, strategy_id: str, expected: int, label: str
) -> dict[str, str]:
    def probe() -> dict[str, str] | None:
        row = common.db_strategy_state(strategy_id)
        return row if row.get("errorCount") == str(expected) else None

    try:
        row = common.poll_until(f"{label} 策略 error_count={expected}", probe, 10.0)
    except common.RunFailure as exc:
        row = common.db_strategy_state(strategy_id)
        report.require(
            f"{label} 只读 SQL 策略 error_count={expected}",
            False,
            f"strategy={common.body_text(row, 400)}；{exc}",
        )
        raise
    report.check(
        f"{label} 只读 SQL 策略 error_count={expected}",
        True,
        f"strategy={common.body_text(row, 400)}",
    )
    return row


def require_no_activity(report: Any, label: str, snap: dict[str, Any], cash: Decimal) -> None:
    counts = counts_of(snap)
    report.require(
        f"{label} 无新增信号/计划/订单/成交/持仓，现金仍 10000",
        all(value == 0 for value in counts.values()) and cash == Decimal("10000"),
        f"counts={counts} cash={format(cash, 'f')}",
    )


def require_no_tokens(report: Any, name: str, diag: Any, tokens: tuple[str, ...]) -> None:
    checks = common.diagnosis_checks(diag)
    bad = [c for c in checks if any(tok in str(c.get("message") or "") for tok in tokens)]
    compact = [{"code": c.get("code"), "level": c.get("level"), "message": c.get("message")} for c in checks]
    report.require(
        name,
        not bad,
        "命中="
        + (common.body_text([{"code": c["code"], "level": c["level"], "message": c["message"]} for c in bad], 600) if bad else "无")
        + "；全部="
        + common.body_text(compact, 900),
    )


def print_checks_by_code(prefix: str, diag: Any, codes: tuple[str, ...]) -> None:
    checks = common.diagnosis_checks(diag)
    for code in codes:
        matches = [c for c in checks if c.get("code") == code]
        if not matches:
            common.say(f"{prefix} {code} （无此检查项）")
        for check in matches:
            common.say(f"{prefix} {code} {check.get('level')} | {check.get('message')}")


# ---------------------------------------------------------------------------
# 断言
# ---------------------------------------------------------------------------


def assert_k1_active_normal(report: Any, label: str, diag: Any) -> None:
    common.require_check(
        report,
        f"{label} 诊断 SIGNAL INFO 含「已评估」「无触发」",
        diag,
        "SIGNAL",
        "INFO",
        ("已评估", "无触发"),
    )
    common.require_check(
        report,
        f"{label} 诊断 STRATEGY OK 含「策略运行中」",
        diag,
        "STRATEGY",
        "OK",
        ("策略运行中",),
    )
    report.require(
        f"{label} 诊断整体 status=HEALTHY",
        diag.get("status") == "HEALTHY",
        f"status={diag.get('status')}",
    )
    require_no_tokens(report, f"{label} 诊断任何 message 不含「策略未在运行」", diag, ("策略未在运行",))


def assert_active_error_diagnosis(report: Any, label: str, diag: Any, indicator_name: str) -> None:
    common.require_check(
        report,
        f"{label} 诊断 STRATEGY_ERROR WARN 含「报错」与指标原名「{indicator_name}」",
        diag,
        "STRATEGY_ERROR",
        "WARN",
        ("报错", indicator_name),
    )
    common.require_check(
        report,
        f"{label} 诊断 SIGNAL INFO 含「策略报错」「未产生信号」且不含「无触发」",
        diag,
        "SIGNAL",
        "INFO",
        ("策略报错", "未产生信号"),
        message_excludes=("无触发",),
    )
    common.forbid_check(
        report,
        f"{label} 诊断 SIGNAL 不含「无触发」",
        diag,
        "SIGNAL",
        message_contains="无触发",
    )
    common.require_check(
        report,
        f"{label} 诊断 STRATEGY OK 含「策略运行中」",
        diag,
        "STRATEGY",
        "OK",
        ("策略运行中",),
    )


def assert_not_active_diagnosis(
    report: Any,
    label: str,
    diag: Any,
    expected_status: str,
    cursor: dict[str, str],
    open_time: datetime,
    indicator_name: str | None = None,
) -> str:
    checks = common.diagnosis_checks(diag)
    report.require(
        f"{label} 诊断整体 status=BLOCKED",
        diag.get("status") == "BLOCKED",
        f"status={diag.get('status')}",
    )
    require_no_tokens(
        report,
        f"{label} 全部 checks 的 message 不含「已评估」「无触发」",
        diag,
        ("已评估", "无触发"),
    )

    last_id = str(cursor.get("lastId") or "")
    open_epoch = str(int(open_time.timestamp()))
    report.require(
        f"{label} 只读 SQL runner 进度行 last_id 可解析",
        last_id.isdigit(),
        f"cursor={common.body_text(cursor, 300)}",
    )
    lagging = int(last_id) < int(open_epoch)
    branch = "lagging" if lagging else "in-sync"
    common.say(
        f"[cursor] {label}: last_id={last_id} open_epoch={open_epoch} → "
        f"{'落后（该 K 线未被处理）' if lagging else '已追平（进度已到该 K 线）'}"
        f"（updatedAt={cursor.get('updatedAt')}）"
    )

    if expected_status == "ERROR" and indicator_name:
        common.require_check(
            report,
            f"{label} 诊断 STRATEGY BLOCK 含「策略状态为 ERROR」与指标原名「{indicator_name}」",
            diag,
            "STRATEGY",
            "BLOCK",
            ("策略状态为 ERROR", indicator_name),
        )
    else:
        common.require_check(
            report,
            f"{label} 诊断 STRATEGY BLOCK 含「策略状态为 {expected_status}」",
            diag,
            "STRATEGY",
            "BLOCK",
            (f"策略状态为 {expected_status}",),
        )

    signal_token = "未被评估" if lagging else "未产生信号"
    common.require_check(
        report,
        f"{label} 诊断 SIGNAL WARN 含「策略未在运行」「状态 {expected_status}」与「{signal_token}」且不含「已评估」「无触发」",
        diag,
        "SIGNAL",
        "WARN",
        ("策略未在运行", f"状态 {expected_status}", signal_token),
        message_excludes=("已评估", "无触发"),
    )

    if lagging:
        common.require_check(
            report,
            f"{label} 诊断 RUNNER WARN 含「策略未在运行」「状态 {expected_status}」且不含「策略运行器中断」",
            diag,
            "RUNNER",
            "WARN",
            ("策略未在运行", f"状态 {expected_status}"),
            message_excludes=("策略运行器中断",),
        )
    else:
        runner_bad = [
            c for c in checks
            if c.get("code") == "RUNNER" and "策略运行器中断" in str(c.get("message") or "")
        ]
        runner_all = [c for c in checks if c.get("code") == "RUNNER"]
        report.require(
            f"{label} 进度已追平：无 RUNNER 条目含「策略运行器中断」",
            not runner_bad,
            f"命中={common.body_text(runner_bad, 500) if runner_bad else '无'}；全部RUNNER={common.body_text(runner_all, 500)}",
        )
    return branch


# ---------------------------------------------------------------------------
# 观察点
# ---------------------------------------------------------------------------


def observe_not_active(
    api: Any,
    report: Any,
    ctx: dict[str, Any],
    label: str,
    expected_status: str,
    open_time: datetime,
    indicator_name: str | None = None,
    full_state: bool = False,
    ui_key: str | None = None,
) -> dict[str, Any]:
    instrument_id = ctx["instrumentId"]
    cursor = common.db_cursor_row(instrument_id)
    strategy_state = common.db_strategy_state(ctx["strategyPublicId"])
    snap = common.snapshot(api, ctx["tradeTaskPublicId"])
    cash = common.account_cash(api, ctx["accountPublicId"])

    report.require(
        f"{label} 只读 SQL 策略 status={expected_status}",
        strategy_state.get("status") == expected_status,
        f"strategy={common.body_text(strategy_state, 400)}",
    )
    require_no_activity(report, label, snap, cash)

    diag = common.get_diagnosis(api, ctx["tradeTaskPublicId"])
    branch = assert_not_active_diagnosis(
        report, label, diag, expected_status, cursor, open_time, indicator_name
    )
    observation = {
        "label": label,
        "at": common.iso_z(common.utc_now()),
        "expectedStrategyStatus": expected_status,
        "diagnosisStatus": diag.get("status"),
        "cursor": cursor,
        "cursorRelation": branch,
        "strategySql": compact_strategy(strategy_state),
        "snapshotCounts": counts_of(snap),
        "cash": format(cash, "f"),
        "checks": common.diagnosis_checks(diag),
    }
    ctx.setdefault("observations", {})[label] = observation
    if full_state:
        common.capture_state(api, ctx, label, extra={"cursorRelation": branch})
    if ui_key:
        common.capture_ui(api, ctx, ui_key)
    return observation


def observe_active_error(
    api: Any,
    report: Any,
    ctx: dict[str, Any],
    label: str,
    open_time: datetime,
    expected_count: int,
    indicator_name: str,
    full_state: bool = False,
) -> dict[str, Any]:
    instrument_id = ctx["instrumentId"]
    epoch = str(int(open_time.timestamp()))
    cursor = common.db_cursor_row(instrument_id)
    report.require(
        f"{label} 只读 SQL 进度行已到该 K 线（last_id={epoch}）",
        cursor.get("lastId") == epoch,
        f"cursor={common.body_text(cursor, 300)} expected={epoch}",
    )
    strategy_state = wait_error_count_required(
        report, ctx["strategyPublicId"], expected_count, label
    )
    report.require(
        f"{label} 只读 SQL 策略仍 ACTIVE、error_count={expected_count}",
        strategy_state.get("status") == "ACTIVE"
        and strategy_state.get("errorCount") == str(expected_count),
        f"strategy={common.body_text(strategy_state, 400)}",
    )
    last_error = strategy_state.get("lastError") or ""
    report.check(
        f"{label} 只读 SQL last_error 含指标原名「{indicator_name}」与「收盘事件」",
        indicator_name in last_error and "收盘事件" in last_error,
        f"lastError={trim(last_error, 400)}",
    )

    snap = common.snapshot(api, ctx["tradeTaskPublicId"])
    cash = common.account_cash(api, ctx["accountPublicId"])
    require_no_activity(report, label, snap, cash)

    diag = common.get_diagnosis(api, ctx["tradeTaskPublicId"])
    assert_active_error_diagnosis(report, label, diag, indicator_name)
    observation = {
        "label": label,
        "at": common.iso_z(common.utc_now()),
        "expectedStrategyStatus": "ACTIVE",
        "expectedErrorCount": expected_count,
        "diagnosisStatus": diag.get("status"),
        "cursor": cursor,
        "strategySql": compact_strategy(strategy_state),
        "snapshotCounts": counts_of(snap),
        "cash": format(cash, "f"),
        "checks": common.diagnosis_checks(diag),
    }
    ctx.setdefault("observations", {})[label] = observation
    if full_state:
        common.capture_state(api, ctx, label)
    return observation


# ---------------------------------------------------------------------------
# 准备与收尾
# ---------------------------------------------------------------------------


def ingest_warmup(ingest_client: Any, report: Any, symbol: str, label: str) -> list[datetime]:
    starts = common.warmup_starts(common.utc_now())
    candles = [
        common.make_candle(symbol, open_time, close)
        for open_time, close in zip(starts, WARMUP_CLOSES)
    ]
    common.ingest(
        ingest_client,
        report,
        f"{label} 预热 6 根 K 线（过去；收盘 105..100）",
        candles,
        expect_changed=6,
        expect_unchanged=0,
    )
    return starts


def create_objects(
    api: Any, report: Any, started: datetime, ctx: dict[str, Any], label: str
) -> None:
    symbol = ctx["symbol"]
    account = common.create_account(
        api, report, label, f"{label} {symbol} {started.strftime('%H%M%S')}"
    )
    account_id = str(account["publicId"])

    indicator_name = f"{symbol} SMA3"
    indicator = common.create_indicator(
        api, report, label, indicator_name, "三期均线（R14-1 自动暂停诊断探测）"
    )
    indicator_id = str(indicator["publicId"])

    strategy = common.create_strategy(
        api, report, label, f"{symbol} sma-cross", indicator_name
    )
    strategy_id = str(strategy["publicId"])

    task = common.create_trade(
        api,
        report,
        label,
        account_id,
        strategy_id,
        ctx["instrumentId"],
        f"{symbol} {label} auto-pause",
    )
    task_id = str(task["publicId"])

    ctx.update({
        "accountPublicId": account_id,
        "indicatorName": indicator_name,
        "indicatorPublicId": indicator_id,
        "strategyPublicId": strategy_id,
        "tradeTaskPublicId": task_id,
    })


def cleanup_resources(api: Any, report: Any, ctx: dict[str, Any], label: str) -> dict[str, Any]:
    info: dict[str, Any] = {}
    strategy_id = ctx.get("strategyPublicId")
    instrument_id = ctx.get("instrumentId")

    if api is not None and strategy_id:
        try:
            before = common.db_strategy_state(strategy_id)
            info["strategyBeforeCleanup"] = before
            if before.get("status") and before.get("status") != "ACTIVE":
                status, body = resume_strategy(api, strategy_id)
                returned = body.get("status") if isinstance(body, dict) else None
                info["strategyResume"] = {"httpStatus": status, "status": returned}
                report.check(
                    f"{label} finally 策略非 ACTIVE（{before.get('status')}）先恢复为 ACTIVE",
                    status == 200 and returned == "ACTIVE",
                    f"httpStatus={status} status={returned}",
                )
            else:
                info["strategyResume"] = {
                    "skipped": True,
                    "reason": f"status={before.get('status')}",
                }
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {common.sanitize_text(str(exc))[:240]}"
            info["strategyResumeError"] = message
            report.check(f"{label} finally 恢复策略", False, message)

    if api is not None and ctx.get("tradeTaskPublicId") and ctx.get("accountPublicId"):
        try:
            task = common.disable_trade(
                api, report, f"{label} finally", ctx["tradeTaskPublicId"]
            )
            info["task"] = {
                "status": task.get("status"),
                "enabled": task.get("enabled"),
                "pauseReason": task.get("pauseReason"),
            }
        except Exception as exc:  # noqa: BLE001
            message = f"{type(exc).__name__}: {common.sanitize_text(str(exc))[:240]}"
            info["taskError"] = message
            report.check(f"{label} finally 关闭交易", False, message)
    else:
        common.say(f"[note] {label} 无已创建交易需要关闭")

    if strategy_id:
        try:
            info["strategyFinal"] = common.db_strategy_state(strategy_id)
        except Exception as exc:  # noqa: BLE001
            info["strategyFinalError"] = f"{type(exc).__name__}: {common.sanitize_text(str(exc))[:200]}"
    if instrument_id:
        try:
            info["cursorFinal"] = common.db_cursor_row(instrument_id)
        except Exception as exc:  # noqa: BLE001
            info["cursorFinalError"] = f"{type(exc).__name__}: {common.sanitize_text(str(exc))[:200]}"

    ctx["cleanup"] = info
    return info


# ---------------------------------------------------------------------------
# 完整场景（run）
# ---------------------------------------------------------------------------


def run(report: Any, ctx: dict[str, Any]) -> None:
    started = common.utc_now()
    api_base, secret = common.require_env()
    api = common.ApiClient(api_base)
    ingest_client = common.IngestClient(api_base, secret)

    b0 = common.compute_b0(started, min_lead_sec=150)
    ctx["B0"] = common.iso_z(b0)
    ctx["config"] = {
        "apiBase": api_base,
        "scenario": "R14-1",
        "mode": "run",
        "b0": common.iso_z(b0),
    }
    common.say(f"R14-1 B0（对齐边界）= {common.iso_z(b0)}，当前 {common.iso_z(started)}")

    symbol = common.new_symbol()
    instrument_id = f"BINANCE:SPOT:{symbol}"
    ctx["symbol"] = symbol
    ctx["instrumentId"] = instrument_id

    warm_starts = ingest_warmup(ingest_client, report, symbol, "R14-1")
    ctx["warmupStarts"] = [common.iso_z(t) for t in warm_starts]

    user_api, user_info = common.register_user("auto-pause", started)
    ctx["user"] = user_info
    report.require(
        f"注册用户 201（{user_info['emailMasked']}）且已装 token",
        user_info["registered"]
        and bool(user_api.access_token)
        and bool(user_api.refresh_token),
        f"status={user_info['registerStatus']} email={user_info['emailMasked']}",
    )
    api = user_api
    ctx["api"] = api

    create_objects(api, report, started, ctx, "R14-1")
    strategy_id = ctx["strategyPublicId"]
    indicator_id = ctx["indicatorPublicId"]
    indicator_name = ctx["indicatorName"]
    task_id = ctx["tradeTaskPublicId"]

    if common.utc_now() >= b0 - timedelta(seconds=5):
        raise common.RunFailure(
            f"准备耗时过长：当前 {common.iso_z(common.utc_now())} 已逼近/超过 B0={common.iso_z(b0)}"
        )
    enabled = common.enable_trade(api, report, "R14-1", task_id)
    ctx["allocationPublicId"] = str(enabled["allocationPublicId"])
    ctx["enabledAt"] = enabled.get("updatedAt")
    enabled_at = enabled.get("updatedAt")
    try:
        enabled_before_b0 = common.parse_instant(enabled_at) < b0
    except Exception:  # noqa: BLE001
        enabled_before_b0 = False
    report.check(
        "开启时间早于 B0（K1 为开启后第一根收盘 K 线）",
        enabled_before_b0,
        f"enabledAt={enabled_at} B0={common.iso_z(b0)}",
    )

    opens = {idx: b0 + common.BAR * (idx - 1) for idx in range(1, 10)}
    ctx["timeline"] = {
        f"K{idx}": {
            "open": common.iso_z(op),
            "close": common.iso_z(op + common.BAR),
            "delivery": common.iso_z(op + common.BAR + timedelta(seconds=2)),
        }
        for idx, op in opens.items()
    }

    # ---- K1：ACTIVE 正常态对照 ----
    common.wait_until(opens[1] + common.BAR + timedelta(seconds=2), "K1 收盘 + 2s")
    common.ingest(
        ingest_client,
        report,
        "R14-1 投递 K1（open B0, close 70，不触发）",
        [common.make_candle(symbol, opens[1], 70)],
        expect_changed=1,
        expect_unchanged=0,
    )
    cursor_k1 = wait_cursor_required(report, instrument_id, opens[1], "K1")
    snap_k1 = common.snapshot(api, task_id)
    cash_k1 = common.account_cash(api, ctx["accountPublicId"])
    require_no_activity(report, "K1", snap_k1, cash_k1)
    diag_k1 = common.get_diagnosis(api, task_id)
    assert_k1_active_normal(report, "K1(ACTIVE 正常态)", diag_k1)
    ctx.setdefault("observations", {})["k1-active-normal"] = {
        "label": "k1-active-normal",
        "at": common.iso_z(common.utc_now()),
        "diagnosisStatus": diag_k1.get("status"),
        "cursor": cursor_k1,
        "strategySql": common.db_strategy_state(strategy_id),
        "snapshotCounts": counts_of(snap_k1),
        "cash": format(cash_k1, "f"),
        "checks": common.diagnosis_checks(diag_k1),
    }
    common.capture_state(api, ctx, "k1-active-normal")

    # ---- 暂停策略（进度已到 K1） ----
    st_pause, pause_body = pause_strategy(api, strategy_id)
    pause_status = pause_body.get("status") if isinstance(pause_body, dict) else None
    report.require(
        "R14-1 正式 API 暂停策略返回 200 且 status=PAUSED",
        st_pause == 200 and pause_status == "PAUSED",
        f"status={st_pause} body={common.body_text({'publicId': pause_body.get('publicId'), 'status': pause_status, 'errorCount': pause_body.get('errorCount'), 'lastError': pause_body.get('lastError')} if isinstance(pause_body, dict) else pause_body, 400)}",
    )
    ctx["pauseResponse"] = {
        "httpStatus": st_pause,
        "status": pause_status,
        "errorCount": pause_body.get("errorCount") if isinstance(pause_body, dict) else None,
        "lastError": pause_body.get("lastError") if isinstance(pause_body, dict) else None,
    }
    observe_not_active(
        api, report, ctx, "paused-k1", "PAUSED", opens[1], full_state=True
    )

    # ---- K2：PAUSED 不评估（本应触发） ----
    common.wait_until(opens[2] + common.BAR + timedelta(seconds=2), "K2 收盘 + 2s")
    common.ingest(
        ingest_client,
        report,
        "R14-1 投递 K2（open B0+5m, close 115，本应触发）",
        [common.make_candle(symbol, opens[2], 115)],
        expect_changed=1,
        expect_unchanged=0,
    )
    samples_k2 = common.watch_counts(api, task_id, 20.0, interval=5.0)
    obs_k2 = observe_not_active(
        api,
        report,
        ctx,
        "k2-paused",
        "PAUSED",
        opens[2],
        full_state=True,
        ui_key="paused",
    )
    obs_k2["countSamples"] = samples_k2

    # ---- 恢复策略 + 指标改名 ----
    st_resume, resume_body = resume_strategy(api, strategy_id)
    resume_status = resume_body.get("status") if isinstance(resume_body, dict) else None
    report.require(
        "R14-1 正式 API 恢复策略返回 200 且 status=ACTIVE",
        st_resume == 200 and resume_status == "ACTIVE",
        f"status={st_resume} body={common.body_text({'publicId': resume_body.get('publicId'), 'status': resume_status, 'errorCount': resume_body.get('errorCount'), 'lastError': resume_body.get('lastError')} if isinstance(resume_body, dict) else resume_body, 400)}",
    )
    ctx["resumeResponse"] = {
        "httpStatus": st_resume,
        "status": resume_status,
        "errorCount": resume_body.get("errorCount") if isinstance(resume_body, dict) else None,
        "lastError": resume_body.get("lastError") if isinstance(resume_body, dict) else None,
    }
    strat_resumed = common.db_strategy_state(strategy_id)
    report.require(
        "恢复策略（PAUSED→ACTIVE）后只读 SQL status=ACTIVE",
        strat_resumed.get("status") == "ACTIVE",
        f"strategy={common.body_text(strat_resumed, 300)}",
    )

    renamed_name = f"{indicator_name} renamed"
    st_rename, rename_body = put_indicator(api, indicator_id, {"name": renamed_name})
    rename_status = rename_body.get("status") if isinstance(rename_body, dict) else None
    report.require(
        "PUT /api/v1/custom-indicators/{id} 改名返回 200（name 更新、status 仍 ACTIVE）",
        st_rename == 200
        and isinstance(rename_body, dict)
        and rename_body.get("name") == renamed_name
        and rename_status == "ACTIVE",
        f"status={st_rename} body={common.body_text({'publicId': rename_body.get('publicId'), 'name': rename_body.get('name'), 'status': rename_status} if isinstance(rename_body, dict) else rename_body, 400)}",
    )
    ctx["renamedTo"] = renamed_name

    # ---- K3–K7：改名后连续报错 1..5 次（第 5 次自动暂停） ----
    for idx in range(3, 8):
        k_open = opens[idx]
        err_no = idx - 2
        common.wait_until(k_open + common.BAR + timedelta(seconds=2), f"K{idx} 收盘 + 2s")
        common.ingest(
            ingest_client,
            report,
            f"R14-1 投递 K{idx}（open B0+{(idx - 1) * 5}m, close 112）",
            [common.make_candle(symbol, k_open, 112)],
            expect_changed=1,
            expect_unchanged=0,
        )
        wait_cursor_required(report, instrument_id, k_open, f"K{idx}")
        if err_no < 5:
            observe_active_error(
                api,
                report,
                ctx,
                f"k{idx}-error-{err_no}",
                k_open,
                err_no,
                indicator_name,
                full_state=(idx == 3),
            )
        else:
            strat_row = wait_error_count_required(report, strategy_id, 5, f"K{idx}")
            report.require(
                f"K{idx} 自动暂停：只读 SQL status=ERROR、error_count=5",
                strat_row.get("status") == "ERROR" and strat_row.get("errorCount") == "5",
                f"strategy={common.body_text(strat_row, 400)}",
            )
            last_error = strat_row.get("lastError") or ""
            report.check(
                f"K{idx} 只读 SQL last_error 含指标原名「{indicator_name}」与「收盘事件」",
                indicator_name in last_error and "收盘事件" in last_error,
                f"lastError={trim(last_error, 400)}",
            )
            observe_not_active(
                api,
                report,
                ctx,
                "k7-error-5",
                "ERROR",
                k_open,
                indicator_name=indicator_name,
                full_state=True,
            )

    # ---- K8：ERROR 不评估 ----
    common.wait_until(opens[8] + common.BAR + timedelta(seconds=2), "K8 收盘 + 2s")
    common.ingest(
        ingest_client,
        report,
        "R14-1 投递 K8（open B0+35m, close 112；策略 ERROR 不评估）",
        [common.make_candle(symbol, opens[8], 112)],
        expect_changed=1,
        expect_unchanged=0,
    )
    samples_k8 = common.watch_counts(api, task_id, 20.0, interval=5.0)
    obs_k8 = observe_not_active(
        api,
        report,
        ctx,
        "k8-error",
        "ERROR",
        opens[8],
        indicator_name=indicator_name,
        full_state=True,
        ui_key="errorPaused",
    )
    obs_k8["countSamples"] = samples_k8

    # ---- 恢复指标原名 + 恢复策略（ERROR→ACTIVE） ----
    st_restore, restore_body = put_indicator(api, indicator_id, {"name": indicator_name})
    restore_status = restore_body.get("status") if isinstance(restore_body, dict) else None
    report.require(
        "PUT 指标恢复原名返回 200（name=原名、status=ACTIVE）",
        st_restore == 200
        and isinstance(restore_body, dict)
        and restore_body.get("name") == indicator_name
        and restore_status == "ACTIVE",
        f"status={st_restore} body={common.body_text({'publicId': restore_body.get('publicId'), 'name': restore_body.get('name'), 'status': restore_status} if isinstance(restore_body, dict) else restore_body, 400)}",
    )
    st_resume2, resume2_body = resume_strategy(api, strategy_id)
    resume2_status = resume2_body.get("status") if isinstance(resume2_body, dict) else None
    report.require(
        "R14-1 正式 API 恢复策略（ERROR→ACTIVE）返回 200 且 status=ACTIVE",
        st_resume2 == 200 and resume2_status == "ACTIVE",
        f"status={st_resume2} body={common.body_text({'publicId': resume2_body.get('publicId'), 'status': resume2_status, 'errorCount': resume2_body.get('errorCount'), 'lastError': resume2_body.get('lastError')} if isinstance(resume2_body, dict) else resume2_body, 400)}",
    )
    ctx["resumeResponseAfterError"] = {
        "httpStatus": st_resume2,
        "status": resume2_status,
        "errorCount": resume2_body.get("errorCount") if isinstance(resume2_body, dict) else None,
        "lastError": resume2_body.get("lastError") if isinstance(resume2_body, dict) else None,
    }
    strat_resumed2 = common.db_strategy_state(strategy_id)
    report.require(
        "恢复策略（ERROR→ACTIVE）后只读 SQL status=ACTIVE、error_count=0、last_error 清空",
        strat_resumed2.get("status") == "ACTIVE"
        and strat_resumed2.get("errorCount") == "0"
        and not (strat_resumed2.get("lastError") or ""),
        f"strategy={common.body_text(strat_resumed2, 400)}",
    )

    # ---- 恢复过渡期：下一根 K 线收盘前原样采集诊断，不做文案断言 ----
    diag_transition = common.get_diagnosis(api, task_id)
    ctx["transitionAfterResume"] = diag_transition
    meta: dict[str, Any] = {
        "at": common.iso_z(common.utc_now()),
        "diagnosisStatus": diag_transition.get("status"),
        "cursor": common.db_cursor_row(instrument_id),
        "strategySql": compact_strategy(common.db_strategy_state(strategy_id)),
    }
    common.say(
        f"[TRANSITION] 恢复后 / 下一根收盘前诊断采集 status={diag_transition.get('status')}"
    )
    print_checks_by_code("[TRANSITION]", diag_transition, ("STRATEGY", "SIGNAL", "RUNNER", "CANDLE"))
    require_no_tokens(
        report,
        "恢复过渡期诊断任何 message 不含「策略未在运行」",
        diag_transition,
        ("策略未在运行",),
    )
    snap_transition = common.snapshot(api, task_id)
    report.require(
        "恢复过渡期订单数不变（orders=0）",
        snap_transition["orders"]["total"] == 0,
        f"counts={counts_of(snap_transition)}",
    )
    meta["snapshotCounts"] = counts_of(snap_transition)
    ctx["transitionAfterResumeMeta"] = meta

    # ---- K9：新鲜触发 + 成交 + 账务核对 ----
    common.wait_until(opens[9] + common.BAR + timedelta(seconds=2), "K9 收盘 + 2s")
    common.ingest(
        ingest_client,
        report,
        "R14-1 投递 K9（open B0+40m, close 120，新鲜触发）",
        [common.make_candle(symbol, opens[9], 120)],
        expect_changed=1,
        expect_unchanged=0,
    )
    try:
        snap_k9 = common.poll_orders_filled(api, task_id, 1, timeout_sec=120.0)
    except common.RunFailure as exc:
        report.require("K9 收盘后恰好 1 张 FILLED 订单（≤120 秒）", False, str(exc))
        raise
    k9_signals = common.signal_bars(snap_k9, opens[9])
    report.require(
        "K9 产生 BUY 信号且恰好 1 张 FILLED（signals=1 plans=1 orders=1 fills=1）",
        len(k9_signals) == 1
        and k9_signals[0].get("side") == "BUY"
        and snap_k9["signals"]["total"] == 1
        and snap_k9["plans"]["total"] == 1
        and snap_k9["orders"]["total"] == 1
        and snap_k9["fills"]["total"] == 1,
        f"k9Signals={common.body_text(k9_signals, 250)} counts={counts_of(snap_k9)}",
    )
    wait_cursor_required(report, instrument_id, opens[9], "K9", timeout=30.0)
    strat_k9 = common.db_strategy_state(strategy_id)
    report.require(
        "K9 成功后只读 SQL status=ACTIVE、error_count=0、last_error 清空",
        strat_k9.get("status") == "ACTIVE"
        and strat_k9.get("errorCount") == "0"
        and not (strat_k9.get("lastError") or ""),
        f"strategy={common.body_text(strat_k9, 400)}",
    )
    diag_k9 = common.get_diagnosis(api, task_id)
    common.require_check(
        report,
        "K9 诊断 SIGNAL INFO 含「已触发信号」",
        diag_k9,
        "SIGNAL",
        "INFO",
        ("已触发信号",),
    )
    common.require_check(
        report,
        "K9 诊断 STRATEGY OK 含「策略运行中」",
        diag_k9,
        "STRATEGY",
        "OK",
        ("策略运行中",),
    )
    require_no_tokens(
        report, "K9 诊断任何 message 不含「策略未在运行」", diag_k9, ("策略未在运行",)
    )
    report.require(
        "K9 诊断整体 status=HEALTHY",
        diag_k9.get("status") == "HEALTHY",
        f"status={diag_k9.get('status')}",
    )
    common.forbid_check(report, "K9 诊断不再出现 STRATEGY_ERROR", diag_k9, "STRATEGY_ERROR")

    samples_k9 = common.watch_counts(api, task_id, 30.0, interval=5.0)
    snap_k9_after = common.snapshot(api, task_id)
    cash_k9 = common.account_cash(api, ctx["accountPublicId"])
    report.require(
        "再等 30 秒订单仍为 1（signals=1 plans=1 orders=1 fills=1）",
        snap_k9_after["signals"]["total"] == 1
        and snap_k9_after["plans"]["total"] == 1
        and snap_k9_after["orders"]["total"] == 1
        and snap_k9_after["fills"]["total"] == 1,
        f"counts={counts_of(snap_k9_after)}",
    )
    ctx.setdefault("observations", {})["k9-recovered"] = {
        "label": "k9-recovered",
        "at": common.iso_z(common.utc_now()),
        "diagnosisStatus": diag_k9.get("status"),
        "cursor": common.db_cursor_row(instrument_id),
        "strategySql": strat_k9,
        "snapshotCounts": counts_of(snap_k9_after),
        "cash": format(cash_k9, "f"),
        "checks": common.diagnosis_checks(diag_k9),
        "countSamples": samples_k9,
    }
    common.capture_state(api, ctx, "k9-recovered")

    accounting = common.verify_accounting(
        report, "K9 恢复后", api, ctx, expected_orders=1, expected_plans=1, expected_signals=1
    )
    ctx["accounting"] = accounting


# ---------------------------------------------------------------------------
# smoke（只到 K1 基线 + 暂停后读一次诊断，不依赖修复文案）
# ---------------------------------------------------------------------------


def run_smoke(report: Any, ctx: dict[str, Any], label: str) -> None:
    started = common.utc_now()
    api_base, secret = common.require_env()
    api = common.ApiClient(api_base)
    ingest_client = common.IngestClient(api_base, secret)

    b0 = common.compute_b0(started, min_lead_sec=150)
    ctx["B0"] = common.iso_z(b0)
    ctx["config"] = {
        "apiBase": api_base,
        "scenario": "R14-1-smoke",
        "mode": "smoke",
        "b0": common.iso_z(b0),
    }
    common.say(f"[SMOKE] B0（对齐边界）= {common.iso_z(b0)}，当前 {common.iso_z(started)}")

    symbol = common.new_symbol()
    instrument_id = f"BINANCE:SPOT:{symbol}"
    ctx["symbol"] = symbol
    ctx["instrumentId"] = instrument_id

    warm_starts = ingest_warmup(ingest_client, report, symbol, "R14-1 smoke")
    ctx["warmupStarts"] = [common.iso_z(t) for t in warm_starts]

    user_api, user_info = common.register_user("auto-pause", started)
    ctx["user"] = user_info
    report.require(
        f"注册用户 201（{user_info['emailMasked']}）且已装 token",
        user_info["registered"]
        and bool(user_api.access_token)
        and bool(user_api.refresh_token),
        f"status={user_info['registerStatus']} email={user_info['emailMasked']}",
    )
    api = user_api
    ctx["api"] = api

    create_objects(api, report, started, ctx, label)
    if common.utc_now() >= b0 - timedelta(seconds=5):
        raise common.RunFailure(
            f"准备耗时过长：当前 {common.iso_z(common.utc_now())} 已逼近/超过 B0={common.iso_z(b0)}"
        )
    enabled = common.enable_trade(api, report, label, ctx["tradeTaskPublicId"])
    ctx["allocationPublicId"] = str(enabled["allocationPublicId"])
    ctx["enabledAt"] = enabled.get("updatedAt")
    enabled_at = enabled.get("updatedAt")
    try:
        enabled_before_b0 = common.parse_instant(enabled_at) < b0
    except Exception:  # noqa: BLE001
        enabled_before_b0 = False
    report.check(
        "开启时间早于 B0（K1 为开启后第一根收盘 K 线）",
        enabled_before_b0,
        f"enabledAt={enabled_at} B0={common.iso_z(b0)}",
    )

    k1_open = b0
    ctx["timeline"] = {
        "K1": {
            "open": common.iso_z(k1_open),
            "close": common.iso_z(k1_open + common.BAR),
            "delivery": common.iso_z(k1_open + common.BAR + timedelta(seconds=2)),
        }
    }
    common.wait_until(k1_open + common.BAR + timedelta(seconds=2), "K1 收盘 + 2s")
    common.ingest(
        ingest_client,
        report,
        f"{label} 投递 K1（open B0, close 70，不触发）",
        [common.make_candle(symbol, k1_open, 70)],
        expect_changed=1,
        expect_unchanged=0,
    )
    wait_cursor_required(report, instrument_id, k1_open, "smoke K1")
    snap = common.snapshot(api, ctx["tradeTaskPublicId"])
    cash = common.account_cash(api, ctx["accountPublicId"])
    require_no_activity(report, "smoke K1", snap, cash)
    diag_k1 = common.get_diagnosis(api, ctx["tradeTaskPublicId"])
    assert_k1_active_normal(report, "smoke K1(ACTIVE 正常态)", diag_k1)
    common.capture_state(api, ctx, "smoke-k1-active")

    st_pause, pause_body = pause_strategy(api, ctx["strategyPublicId"])
    pause_status = pause_body.get("status") if isinstance(pause_body, dict) else None
    report.require(
        f"{label} 正式 API 暂停策略返回 200 且 status=PAUSED",
        st_pause == 200 and pause_status == "PAUSED",
        f"status={st_pause} body={common.body_text({'publicId': pause_body.get('publicId'), 'status': pause_status} if isinstance(pause_body, dict) else pause_body, 300)}",
    )
    ctx["pauseResponse"] = {"httpStatus": st_pause, "status": pause_status}

    diag_paused = common.get_diagnosis(api, ctx["tradeTaskPublicId"])
    ctx["smokePausedDiagnosis"] = diag_paused
    common.say(f"[SMOKE-RAW] 暂停后诊断原样 status={diag_paused.get('status')}")
    for check in common.diagnosis_checks(diag_paused):
        common.say(f"[SMOKE-RAW] {check.get('code')} {check.get('level')} | {check.get('message')}")
    ctx["smokePausedSql"] = {
        "cursor": common.db_cursor_row(instrument_id),
        "strategy": compact_strategy(common.db_strategy_state(ctx["strategyPublicId"])),
    }
    common.capture_state(api, ctx, "smoke-paused")


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=SCRIPT_NAME + ".py", description="R14-1 策略自动暂停后运行诊断探测"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="只打印场景步骤与时间表，不发请求")
    mode.add_argument(
        "--smoke",
        action="store_true",
        help="smoke：准备并跑到 K1 基线、暂停后读一次诊断原样打印，不校验修复文案",
    )
    parser.add_argument("--out-dir", default=str(HERE), help="证据 JSON 输出目录")
    args = parser.parse_args(argv)
    if args.plan:
        print_plan()
        return 0

    report = common.ProbeReport()
    ctx: dict[str, Any] = {"stages": [], "uiCapture": {}}
    fatal: str | None = None
    label = "R14-1 smoke" if args.smoke else "R14-1"
    try:
        if args.smoke:
            run_smoke(report, ctx, label)
        else:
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
        try:
            cleanup_resources(ctx.get("api"), report, ctx, label)
        except Exception as exc:  # noqa: BLE001
            report.check(f"{label} finally 清理", False, f"{type(exc).__name__}: {exc}"[:300])

    summary = {key: value for key, value in ctx.items() if key != "api"}
    script_name = SMOKE_NAME if args.smoke else SCRIPT_NAME
    return common.finish(script_name, report, summary, Path(args.out_dir), fatal)


if __name__ == "__main__":
    raise SystemExit(main())
