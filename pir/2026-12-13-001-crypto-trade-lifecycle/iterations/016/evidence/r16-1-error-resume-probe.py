#!/usr/bin/env python3
"""R16-1 报错当根 K 线收盘后、下一根收盘前修复并恢复策略探测（隔离栈，正式 API + 签名行情 + 只读 SQL）。

6 根 5m K 线（B0=compute_b0(started, min_lead_sec=150)；预热 6 根收盘 105..100；投递=收盘+2s；
K1..K5 收盘 112，K6 收盘 120）：
  1. 准备（B0 前）：注册 / PAPER 账户（cash 10000）/ 指标 <symbol> SMA3 / 引用该指标的策略 /
     AUTO 交易（riskPct=0.5）并开启；把指标改名为 <原名> renamed（策略从 K1 起收盘处理报错）。
  2. K1–K4（连续报错第 1–4 次）：等 cursor 到该 K、SQL error_count=1..4 且 status=ACTIVE；
     无活动、cash 10000；记录 strategy_evaluations 行；诊断 STRATEGY OK「策略运行中」、
     STRATEGY_ERROR WARN「报错」、SIGNAL INFO「已处理：策略报错」「未产生信号」且不含「无触发」；
     记录整体 status（不断言）。
  3. K5（连续报错第 5 次自动暂停）：等 cursor 到 K5、SQL status=ERROR、error_count=5；
     REQUIRE 评估事实 lastBarOpenTime == K5（记录报错路径也写事实）；无活动、cash 10000；
     诊断整体 BLOCKED、STRATEGY BLOCK「策略状态为 ERROR」、SIGNAL WARN「策略未在运行」「状态 ERROR」，
     全部 checks message 不含「已评估」「无触发」。
  4. 同周期恢复（K5 断言后立即、K6 收盘前）：REQUIRE now < K6 close 并记录相对 K5/K6 收盘时刻；
     PUT 指标恢复原名 → 200；POST resume（ERROR→ACTIVE）→ 200 ACTIVE；SQL ACTIVE/errorCount=0/
     lastError 空；cursor last_id == K5 epoch；评估事实 lastBarOpenTime == K5；
     对恢复同周期诊断执行精确断言：整体 HEALTHY、STRATEGY OK「策略运行中」、无 STRATEGY_ERROR、
     SIGNAL level INFO 且 message/hint 逐字等于第 16 轮文案、at 为 K5 open，全部 message 不含
     「行情正常」「已评估」「无触发」「策略未在运行」；订单仍 0、无活动。
  5. K6（close 120，修复后新鲜触发）：等恰好 1 张 FILLED（≤120 秒）；恰 1 个 BUY 信号
     barTime == K6 且 K1..K5 零信号；signals=plans=orders=fills=1；cursor/评估事实=K6；
     SQL ACTIVE/0/空、评估事实 lastResult=SUCCESS；诊断整体 HEALTHY、STRATEGY OK「策略运行中」、
     SIGNAL INFO「最新 K 线 K6」「已触发信号（BUY）」、无 STRATEGY_ERROR、全部 message 不含「策略未在运行」；
     再等 30 秒仍 1/1/1/1；verify_accounting(1,1,1)。
  6. finally：r14.cleanup_resources（策略非 ACTIVE 先 resume；POST disable closePositions=false）。
--plan 只打印步骤与时间表（不请求不读库不落盘）；凭据仅从环境变量读取。
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
R14_PATH = HERE.parent.parent / "014" / "evidence" / "r14-1-auto-pause-diagnosis.py"
SCRIPT_NAME = "r16-1-error-resume-probe"
K_CLOSES = {1: 112, 2: 112, 3: 112, 4: 112, 5: 112, 6: 120}


def _load_r14() -> Any:
    spec = importlib.util.spec_from_file_location("r14_1_probe", R14_PATH)
    if spec is None or spec.loader is None:
        raise SystemExit(f"[FATAL] 无法加载 r14 探测脚本 {R14_PATH}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["r14_1_probe"] = module
    spec.loader.exec_module(module)
    return module


r14 = _load_r14()
common = r14.common
create_objects = r14.create_objects
ingest_warmup = r14.ingest_warmup
cleanup_resources = r14.cleanup_resources
put_indicator = r14.put_indicator
resume_strategy = r14.resume_strategy
wait_cursor_required = r14.wait_cursor_required
wait_error_count_required = r14.wait_error_count_required
require_no_activity = r14.require_no_activity
counts_of = r14.counts_of
compact_strategy = r14.compact_strategy

PLAN_ROWS = [
    ("准备（B0 前）", "注册/账户/指标/策略/交易+开启",
     "PAPER cash 10000；指标 <symbol> SMA3 改名为 <原名> renamed（200、status 仍 ACTIVE）；"
     "AUTO riskPct=0.5；开启早于 B0；预热 6 根收盘 105..100"),
    ("B0+5m+2s", "投递 K1（open B0, close 112）",
     "改名后第 1 次报错；等 cursor=K1、error_count=1；无活动、cash 10000；记录评估事实行；"
     "诊断 STRATEGY OK「策略运行中」、STRATEGY_ERROR WARN「报错」、SIGNAL INFO"
     "「已处理：策略报错」「未产生信号」不含「无触发」；记录整体 status"),
    ("B0+10m+2s", "投递 K2（open B0+5m, close 112）",
     "第 2 次报错；cursor=K2、error_count=2、ACTIVE；同口径诊断；记录评估事实行与整体 status"),
    ("B0+15m+2s", "投递 K3（open B0+10m, close 112）",
     "第 3 次报错；cursor=K3、error_count=3、ACTIVE；同口径诊断"),
    ("B0+20m+2s", "投递 K4（open B0+15m, close 112）",
     "第 4 次报错；cursor=K4、error_count=4、ACTIVE；同口径诊断"),
    ("B0+25m+2s", "投递 K5（open B0+20m, close 112）",
     "第 5 次报错自动暂停；cursor=K5、SQL status=ERROR error_count=5；REQUIRE 评估事实=K5；"
     "无活动、cash 10000；诊断 BLOCKED、STRATEGY BLOCK「策略状态为 ERROR」、SIGNAL WARN"
     "「策略未在运行」「状态 ERROR」、无「已评估」「无触发」"),
    ("K5 后同周期（K6 收盘前）", "改回指标原名 + resume",
     "REQUIRE now < K6 close 并记录相对时刻；PUT 指标恢复原名 200；POST resume 200 ACTIVE；"
     "SQL ACTIVE/0/空；cursor=K5、评估事实=K5（lastResult=ERROR）；精确断言恢复后诊断"
     "（HEALTHY、STRATEGY OK、无 STRATEGY_ERROR、SIGNAL INFO 新文案/hint/at、禁用词检查）；订单 0、无活动"),
    ("B0+30m+2s", "投递 K6（open B0+25m, close 120）",
     "新鲜触发；等恰好 1 张 FILLED BUY（≤120s），K1..K5 零信号，计数 1/1/1/1；cursor/评估事实=K6、"
     "lastResult=SUCCESS；SQL ACTIVE/0/空；诊断 HEALTHY、STRATEGY OK、SIGNAL INFO「最新 K 线 K6」"
     "「已触发信号（BUY）」、无 STRATEGY_ERROR、不含「策略未在运行」；再等 30s 仍 1/1/1/1；verify_accounting(1,1,1)"),
    ("finally", "恢复策略（若无）+ 关闭交易",
     "r14.cleanup_resources：策略非 ACTIVE 先 resume；POST disable（closePositions=false）"),
]


def print_plan() -> None:
    now = common.utc_now()
    b0 = common.compute_b0(now, min_lead_sec=150)
    common.plan_banner(SCRIPT_NAME + ".py", "R16-1 报错当根 K 线收盘后、下一根收盘前修复并恢复策略")
    print(f"当前 UTC 时刻: {common.iso_z(now)}")
    print(f"B0（对齐 5 分钟边界，距当前至少 150s）= {common.iso_z(b0)}")
    print("K 线时间表（投递 = 收盘 + 2 秒）：")
    print(f"  {'K':<3} {'open':<21} {'close':<21} {'delivery':<21} 收盘价")
    for idx in range(1, 7):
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
    for item in (
        "准备：B0 前 PUT 指标改名 200（name=<原名> renamed、status 仍 ACTIVE）；开启早于 B0",
        "K1–K4：SQL status=ACTIVE、error_count=1..4；STRATEGY OK「策略运行中」、STRATEGY_ERROR WARN「报错」、"
        "SIGNAL INFO「已处理：策略报错」「未产生信号」且不含「无触发」；零活动、cash 10000；记录评估事实行",
        "K5：SQL status=ERROR、error_count=5；评估事实 lastBarOpenTime==K5；BLOCKED、"
        "STRATEGY BLOCK「策略状态为 ERROR」、SIGNAL WARN「策略未在运行」「状态 ERROR」；全部 message 不含「已评估」「无触发」",
        "同周期恢复：now < K6 close；PUT 改名回原名 200；POST resume 200 ACTIVE；"
        "SQL ACTIVE/errorCount=0/lastError 空；cursor=K5、评估事实=K5（lastResult=ERROR）；"
        "精确断言恢复后诊断（HEALTHY、STRATEGY OK、无 STRATEGY_ERROR、SIGNAL INFO 新文案/hint/at、禁用词检查）；订单 0、无活动",
        "K6：恰好 1 张 FILLED BUY、信号 barTime=K6、K1..K5 零信号、1/1/1/1；cursor/事实=K6；"
        "SQL ACTIVE/0/空、评估事实 lastResult=SUCCESS；HEALTHY、STRATEGY OK、SIGNAL INFO「最新 K 线 K6」"
        "「已触发信号（BUY）」、无 STRATEGY_ERROR、不含「策略未在运行」；30s 仍 1/1/1/1；verify_accounting(1,1,1)",
        "finally：cleanup_resources 恢复策略（如需要）并关闭交易",
    ):
        print(f"  - {item}")
    print()


def db_evaluation_row(strategy_public_id: str, instrument_id: str) -> dict[str, str]:
    """只读查询某策略在 (instrument, 5m) 的评估事实行。"""
    safe_sid = common.sql_literal(str(strategy_public_id))
    safe_ins = common.sql_literal(str(instrument_id))
    rows = common.pg_readonly_rows(
        "select se.strategy_id::text, se.instrument_id, se.interval, "
        "coalesce(to_char(se.last_bar_open_time at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), ''), "
        "coalesce(to_char(se.last_evaluated_at at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), ''), "
        "se.last_result "
        "from strategies s join strategy_evaluations se on se.strategy_id = s.id "
        f"where s.public_id = {safe_sid}::uuid and se.instrument_id = {safe_ins} "
        f"and se.interval = {common.sql_literal(common.INTERVAL)} limit 1;",
        ("strategyId", "instrumentId", "interval", "lastBarOpenTime", "lastEvaluatedAt", "lastResult"),
    )
    return rows[0] if rows else {}


def require_no_message_tokens(report: Any, label: str, diag: Any, tokens: tuple[str, ...]) -> None:
    checks = common.diagnosis_checks(diag)
    bad = [c for c in checks if any(tok in str(c.get("message") or "") for tok in tokens)]
    compact = [{"code": c.get("code"), "level": c.get("level"), "message": c.get("message")} for c in checks]
    hit = [{"code": c.get("code"), "level": c.get("level"), "message": c.get("message")} for c in bad]
    report.require(
        label, not bad,
        "命中=" + (common.body_text(hit, 600) if bad else "无") + "；全部=" + common.body_text(compact, 900),
    )


def require_strategy_active(report: Any, label: str, strategy_id: str) -> dict[str, str]:
    state = common.db_strategy_state(strategy_id)
    report.require(
        f"{label} 只读 SQL 策略 status=ACTIVE、error_count=0、last_error 清空",
        state.get("status") == "ACTIVE" and state.get("errorCount") == "0" and not (state.get("lastError") or ""),
        f"strategy={common.body_text(compact_strategy(state), 400)}",
    )
    return state


def active_healthy(report: Any, label: str, diag: Any) -> None:
    report.require(f"{label} 整体 status=HEALTHY", diag.get("status") == "HEALTHY", f"status={diag.get('status')}")
    common.require_check(report, f"{label} STRATEGY OK 含「策略运行中」", diag, "STRATEGY", "OK", ("策略运行中",))


def signal_info(report: Any, label: str, diag: Any, tokens: tuple[str, ...]) -> None:
    common.require_check(report, f"{label} SIGNAL INFO 含{list(tokens)}", diag, "SIGNAL", "INFO", tokens)


def assert_active_error_diagnosis(report: Any, label: str, diag: Any) -> None:
    common.require_check(
        report, f"{label} STRATEGY OK 含「策略运行中」", diag, "STRATEGY", "OK", ("策略运行中",),
    )
    common.require_check(
        report, f"{label} STRATEGY_ERROR WARN 含「报错」", diag, "STRATEGY_ERROR", "WARN", ("报错",),
    )
    common.require_check(
        report,
        f"{label} SIGNAL INFO 含「已处理：策略报错」「未产生信号」且不含「无触发」",
        diag, "SIGNAL", "INFO", ("已处理：策略报错", "未产生信号"), message_excludes=("无触发",),
    )
    common.forbid_check(report, f"{label} SIGNAL 不含「无触发」", diag, "SIGNAL", message_contains="无触发")


def assert_error_paused_diagnosis(report: Any, label: str, diag: Any) -> None:
    report.require(f"{label} 诊断整体 status=BLOCKED", diag.get("status") == "BLOCKED", f"status={diag.get('status')}")
    common.require_check(
        report, f"{label} STRATEGY BLOCK 含「策略状态为 ERROR」", diag, "STRATEGY", "BLOCK", ("策略状态为 ERROR",),
    )
    common.require_check(
        report,
        f"{label} SIGNAL WARN 含「策略未在运行」「状态 ERROR」且不含「已评估」「无触发」",
        diag, "SIGNAL", "WARN", ("策略未在运行", "状态 ERROR"), message_excludes=("已评估", "无触发"),
    )
    require_no_message_tokens(report, f"{label} 全部 checks message 不含「已评估」「无触发」", diag, ("已评估", "无触发"))


def run(report: Any, ctx: dict[str, Any]) -> None:
    started = common.utc_now()
    api_base, secret = common.require_env()
    api = common.ApiClient(api_base)
    ingest_client = common.IngestClient(api_base, secret)
    b0 = common.compute_b0(started, min_lead_sec=150)
    ctx["B0"] = common.iso_z(b0)
    ctx["config"] = {"apiBase": api_base, "scenario": "R16-1", "mode": "run", "b0": common.iso_z(b0)}
    common.say(f"R16-1 B0 = {common.iso_z(b0)}，当前 {common.iso_z(started)}")

    symbol = common.new_symbol()
    instrument_id = f"BINANCE:SPOT:{symbol}"
    ctx["symbol"] = symbol
    ctx["instrumentId"] = instrument_id
    ctx["warmupStarts"] = [common.iso_z(t) for t in ingest_warmup(ingest_client, report, symbol, "R16-1")]

    user_api, user_info = common.register_user("error-resume", started)
    ctx["user"] = user_info
    report.require(
        f"注册用户 201（{user_info['emailMasked']}）且已装 token",
        user_info["registered"] and bool(user_api.access_token) and bool(user_api.refresh_token),
        f"status={user_info['registerStatus']} email={user_info['emailMasked']}",
    )
    api = user_api
    ctx["api"] = api
    create_objects(api, report, started, ctx, "R16-1")
    strategy_id = ctx["strategyPublicId"]
    indicator_id = ctx["indicatorPublicId"]
    original_indicator_name = ctx["indicatorName"]
    task_id = ctx["tradeTaskPublicId"]

    if common.utc_now() >= b0 - timedelta(seconds=5):
        raise common.RunFailure(f"准备耗时过长：当前 {common.iso_z(common.utc_now())} 已逼近 B0={common.iso_z(b0)}")

    # ---- B0 前改名：策略从 K1 起收盘处理报错 ----
    renamed_name = f"{original_indicator_name} renamed"
    st_rename, rename_body = put_indicator(api, indicator_id, {"name": renamed_name})
    rename_name = rename_body.get("name") if isinstance(rename_body, dict) else None
    rename_status = rename_body.get("status") if isinstance(rename_body, dict) else None
    report.require(
        "准备（B0 前）PUT /api/v1/custom-indicators/{id} 改名返回 200（name=<原名> renamed、status 仍 ACTIVE）",
        st_rename == 200 and isinstance(rename_body, dict)
        and rename_name == renamed_name and rename_status == "ACTIVE",
        f"status={st_rename} body={common.body_text({'publicId': rename_body.get('publicId'), 'name': rename_name, 'status': rename_status} if isinstance(rename_body, dict) else rename_body, 400)}",
    )
    ctx["renameBeforeB0"] = {"to": renamed_name, "httpStatus": st_rename, "status": rename_status}

    enabled = common.enable_trade(api, report, "R16-1", task_id)
    ctx["allocationPublicId"] = str(enabled["allocationPublicId"])
    ctx["enabledAt"] = enabled.get("updatedAt")
    try:
        before = common.parse_instant(ctx["enabledAt"]) < b0
    except Exception:  # noqa: BLE001
        before = False
    report.check("开启时间早于 B0（K1 为开启后第一根收盘 K 线）", before, f"enabledAt={ctx['enabledAt']} B0={common.iso_z(b0)}")

    opens = {idx: b0 + common.BAR * (idx - 1) for idx in range(1, 7)}
    iso = {idx: common.iso_z(opens[idx]) for idx in opens}
    ctx["timeline"] = {
        f"K{idx}": {"open": iso[idx], "close": common.iso_z(opens[idx] + common.BAR),
                    "delivery": common.iso_z(opens[idx] + common.BAR + timedelta(seconds=2))}
        for idx in opens
    }

    # ---- K1–K5：改名后连续报错 1..5 次（第 5 次自动暂停） ----
    for idx in range(1, 6):
        k_open = opens[idx]
        label = f"K{idx}"
        common.wait_until(k_open + common.BAR + timedelta(seconds=2), f"{label} 收盘 + 2s")
        common.ingest(
            ingest_client, report,
            f"R16-1 投递 {label}（open B0+{(idx - 1) * 5}m, close {K_CLOSES[idx]}）",
            [common.make_candle(symbol, k_open, K_CLOSES[idx])],
            expect_changed=1, expect_unchanged=0,
        )
        cursor_k = wait_cursor_required(report, instrument_id, k_open, label)
        strat_k = wait_error_count_required(report, strategy_id, idx, label)
        snap_k = common.snapshot(api, task_id)
        cash_k = common.account_cash(api, ctx["accountPublicId"])
        require_no_activity(report, label, snap_k, cash_k)

        eval_k = db_evaluation_row(strategy_id, instrument_id)
        report.require(
            f"{label} 只读 SQL strategy_evaluations lastBarOpenTime == {iso[idx]} 且 lastResult == ERROR",
            eval_k.get("lastBarOpenTime") == iso[idx] and eval_k.get("lastResult") == "ERROR",
            f"row={common.body_text(eval_k, 400)}",
        )
        if idx == 5:
            report.require(
                f"K5 报错当根 只读 SQL strategy_evaluations lastBarOpenTime == {iso[5]}",
                eval_k.get("lastBarOpenTime") == iso[5], f"row={common.body_text(eval_k, 400)}",
            )

        diag_k = common.get_diagnosis(api, task_id)
        if idx < 5:
            report.require(
                f"{label} 只读 SQL 策略 status=ACTIVE、error_count={idx}",
                strat_k.get("status") == "ACTIVE" and strat_k.get("errorCount") == str(idx),
                f"strategy={common.body_text(compact_strategy(strat_k), 400)}",
            )
            assert_active_error_diagnosis(report, label, diag_k)
            report.check(
                f"{label} 记录诊断整体 status（不断言）",
                True, f"status={diag_k.get('status')}",
            )
        else:
            report.require(
                f"K5 自动暂停：只读 SQL status=ERROR、error_count=5、lastError 非空",
                strat_k.get("status") == "ERROR" and strat_k.get("errorCount") == "5"
                and bool(strat_k.get("lastError") or ""),
                f"strategy={common.body_text(compact_strategy(strat_k), 400)}",
            )
            assert_error_paused_diagnosis(report, label, diag_k)

        ctx.setdefault("observations", {})[f"k{idx}-error-{idx}"] = {
            "label": f"k{idx}-error-{idx}", "at": common.iso_z(common.utc_now()),
            "diagnosisStatus": diag_k.get("status"),
            "cursor": cursor_k, "evaluationRow": eval_k,
            "strategySql": compact_strategy(strat_k),
            "snapshotCounts": counts_of(snap_k), "cash": format(cash_k, "f"),
            "checks": common.diagnosis_checks(diag_k),
        }
        if idx in (1, 5):
            common.capture_state(api, ctx, f"k{idx}-error-{idx}")

    # ---- 同周期恢复：K5 断言后立即、K6 收盘前 ----
    resume_now = common.utc_now()
    k5_close = opens[5] + common.BAR
    k6_close = opens[6] + common.BAR
    to_k5_close = (resume_now - k5_close).total_seconds()
    to_k6_close = (k6_close - resume_now).total_seconds()
    report.require(
        "恢复时刻 K6 尚未收盘（now < K6 close，与 K5 同周期）",
        resume_now < k6_close,
        f"now={common.iso_z(resume_now)} K5_close={common.iso_z(k5_close)} K6_close={common.iso_z(k6_close)} "
        f"now-K5_close={to_k5_close:.1f}s K6_close-now={to_k6_close:.1f}s",
    )
    common.say(
        f"[RESUME] 恢复时刻 UTC={common.iso_z(resume_now)}（K5 收盘 {common.iso_z(k5_close)} 后 "
        f"{to_k5_close:.1f}s；距 K6 收盘 {common.iso_z(k6_close)} 还有 {to_k6_close:.1f}s）"
    )

    st_restore, restore_body = put_indicator(api, indicator_id, {"name": original_indicator_name})
    restore_name = restore_body.get("name") if isinstance(restore_body, dict) else None
    restore_status = restore_body.get("status") if isinstance(restore_body, dict) else None
    report.require(
        "同一周期恢复：PUT /api/v1/custom-indicators/{id} 改回原名返回 200（name=原名、status=ACTIVE）",
        st_restore == 200 and isinstance(restore_body, dict)
        and restore_name == original_indicator_name and restore_status == "ACTIVE",
        f"status={st_restore} body={common.body_text({'publicId': restore_body.get('publicId'), 'name': restore_name, 'status': restore_status} if isinstance(restore_body, dict) else restore_body, 400)}",
    )
    ctx["restoreIndicator"] = {"to": original_indicator_name, "httpStatus": st_restore, "status": restore_status}

    st_resume, resume_body = resume_strategy(api, strategy_id)
    resume_status = resume_body.get("status") if isinstance(resume_body, dict) else None
    report.require(
        "R16-1 正式 API 恢复策略（ERROR→ACTIVE）返回 200 且 status=ACTIVE",
        st_resume == 200 and resume_status == "ACTIVE",
        f"status={st_resume} body={common.body_text({'publicId': resume_body.get('publicId'), 'status': resume_status, 'errorCount': resume_body.get('errorCount'), 'lastError': resume_body.get('lastError')} if isinstance(resume_body, dict) else resume_body, 400)}",
    )
    ctx["resumeResponse"] = {
        "httpStatus": st_resume, "status": resume_status,
        "errorCount": resume_body.get("errorCount") if isinstance(resume_body, dict) else None,
        "lastError": resume_body.get("lastError") if isinstance(resume_body, dict) else None,
    }
    strat_resumed = require_strategy_active(report, "resume 后", strategy_id)

    cursor_now = common.db_cursor_row(instrument_id)
    k5_epoch = str(int(opens[5].timestamp()))
    report.require(
        f"resume 后立即只读 SQL cursor last_id == K5 epoch（{k5_epoch}）",
        cursor_now.get("lastId") == k5_epoch, f"cursor={common.body_text(cursor_now, 300)}",
    )
    eval_now = db_evaluation_row(strategy_id, instrument_id)
    report.require(
        f"resume 后立即评估事实仍为 K5（lastBarOpenTime={iso[5]}、lastResult=ERROR）",
        eval_now.get("lastBarOpenTime") == iso[5] and eval_now.get("lastResult") == "ERROR",
        f"row={common.body_text(eval_now, 400)}",
    )

    # ---- 恢复同周期诊断精确断言（第 16 轮 F-15） ----
    diag_resume = common.get_diagnosis(api, task_id)
    checks_resume = common.diagnosis_checks(diag_resume)
    signal_resume = next((c for c in checks_resume if c.get("code") == "SIGNAL"), None)
    sig_msg = str(signal_resume.get("message") or "") if signal_resume else ""
    sig_level = signal_resume.get("level") if signal_resume else None
    sig_hint = signal_resume.get("hint") if signal_resume else None
    sig_at = signal_resume.get("at") if signal_resume else None
    strategy_error_exists = any(c.get("code") == "STRATEGY_ERROR" for c in checks_resume)
    expected_resume_msg = (
        f"最新 K 线 {iso[5]} 在策略报错时处理，未产生信号；策略已恢复运行，"
        "等待下一根 K 线收盘后才会重新评估，这根 K 线不会补单"
    )
    expected_resume_hint = "无需重复恢复策略；旧 K 线不会补开订单"

    report.require(
        "恢复同周期诊断整体 status=HEALTHY",
        diag_resume.get("status") == "HEALTHY", f"status={diag_resume.get('status')}",
    )
    common.require_check(
        report, "恢复同周期 STRATEGY OK 且 message=策略运行中",
        diag_resume, "STRATEGY", "OK", ("策略运行中",),
    )
    report.require(
        "恢复同周期无 STRATEGY_ERROR 检查",
        not strategy_error_exists,
        f"exists={strategy_error_exists}",
    )
    report.require(
        "恢复同周期 SIGNAL level=INFO",
        signal_resume is not None and sig_level == "INFO",
        f"level={sig_level}",
    )
    report.require(
        "恢复同周期 SIGNAL message 精确等于实现文案",
        sig_msg == expected_resume_msg,
        f"expected={expected_resume_msg!r} actual={sig_msg!r}",
    )
    report.require(
        "恢复同周期 SIGNAL hint 精确等于实现文案",
        sig_hint == expected_resume_hint,
        f"expected={expected_resume_hint!r} actual={sig_hint!r}",
    )
    try:
        sig_at_matches = sig_at is not None and common.parse_instant(str(sig_at)) == opens[5]
    except Exception:  # noqa: BLE001
        sig_at_matches = False
    report.require(
        f"恢复同周期 SIGNAL at 为 K5 open（{iso[5]}）",
        sig_at_matches, f"at={sig_at}",
    )
    report.require(
        "恢复同周期全部 checks message 不含「行情正常」「已评估」「无触发」「策略未在运行」",
        all(
            tok not in str(chk.get("message") or "")
            for chk in checks_resume
            for tok in ("行情正常", "已评估", "无触发", "策略未在运行")
        ),
        "checks=" + common.body_text(checks_resume, 900),
    )

    snap_resume = common.snapshot(api, task_id)
    cash_resume = common.account_cash(api, ctx["accountPublicId"])
    report.require(
        "恢复同周期订单数仍为 0",
        snap_resume["orders"]["total"] == 0, f"counts={counts_of(snap_resume)}",
    )
    require_no_activity(report, "恢复同周期", snap_resume, cash_resume)

    ctx.setdefault("observations", {})["resume-same-period"] = {
        "label": "resume-same-period", "at": common.iso_z(common.utc_now()),
        "diagnosisStatus": diag_resume.get("status"),
        "checks": checks_resume,
        "strategyErrorCheckExists": strategy_error_exists,
        "signal": {
            "present": signal_resume is not None, "level": sig_level, "message": sig_msg,
            "hint": sig_hint, "at": sig_at,
            "expectedMessage": expected_resume_msg, "expectedHint": expected_resume_hint,
            "messageExact": sig_msg == expected_resume_msg,
            "hintExact": sig_hint == expected_resume_hint,
        },
        "forbiddenMessageTokensAbsent": all(
            tok not in str(chk.get("message") or "")
            for chk in checks_resume
            for tok in ("行情正常", "已评估", "无触发", "策略未在运行")
        ),
        "cursor": cursor_now, "evaluationRow": eval_now,
        "strategySql": compact_strategy(strat_resumed),
        "snapshotCounts": counts_of(snap_resume), "cash": format(cash_resume, "f"),
        "resumeTiming": {
            "now": common.iso_z(resume_now), "k5Close": common.iso_z(k5_close), "k6Close": common.iso_z(k6_close),
            "secondsAfterK5Close": round(to_k5_close, 1), "secondsBeforeK6Close": round(to_k6_close, 1),
        },
    }
    common.capture_state(api, ctx, "resume-same-period")

    # ---- K6：修复后新鲜触发 + 成交 + 评估事实前进到 K6 ----
    common.wait_until(opens[6] + common.BAR + timedelta(seconds=2), "K6 收盘 + 2s")
    common.ingest(
        ingest_client, report,
        "R16-1 投递 K6（open B0+25m, close 120，修复后新鲜触发）",
        [common.make_candle(symbol, opens[6], K_CLOSES[6])],
        expect_changed=1, expect_unchanged=0,
    )
    try:
        snap_k6 = common.poll_orders_filled(api, task_id, 1, timeout_sec=120.0)
    except common.RunFailure as exc:
        report.require("K6 收盘后恰好 1 张 FILLED 订单（≤120 秒）", False, str(exc))
        raise
    k6_signals = common.signal_bars(snap_k6, opens[6])
    old_signals = [s for i in range(1, 6) for s in common.signal_bars(snap_k6, opens[i])]
    report.require(
        "K6 产生恰好 1 个 BUY 信号（barTime=K6）且 K1..K5 零信号（signals=plans=orders=fills=1）",
        len(k6_signals) == 1 and k6_signals[0].get("side") == "BUY" and old_signals == []
        and snap_k6["signals"]["total"] == 1 and snap_k6["plans"]["total"] == 1
        and snap_k6["orders"]["total"] == 1 and snap_k6["fills"]["total"] == 1,
        f"k6Signals={common.body_text(k6_signals, 250)} oldSignals={common.body_text(old_signals, 200)} counts={counts_of(snap_k6)}",
    )
    wait_cursor_required(report, instrument_id, opens[6], "K6", timeout=30.0)
    eval_k6 = db_evaluation_row(strategy_id, instrument_id)
    report.require(
        f"K6 只读 SQL strategy_evaluations lastBarOpenTime == {iso[6]} 且 lastResult == SUCCESS",
        eval_k6.get("lastBarOpenTime") == iso[6] and eval_k6.get("lastResult") == "SUCCESS",
        f"row={common.body_text(eval_k6, 400)}",
    )
    strat_k6 = require_strategy_active(report, "K6 成功后", strategy_id)
    diag_k6 = common.get_diagnosis(api, task_id)
    active_healthy(report, "K6", diag_k6)
    signal_info(report, "K6", diag_k6, ("最新 K 线 " + iso[6], "已触发信号（BUY）"))
    common.forbid_check(report, "K6 诊断不再出现 STRATEGY_ERROR", diag_k6, "STRATEGY_ERROR")
    require_no_message_tokens(report, "K6 诊断全部 checks message 不含「策略未在运行」", diag_k6, ("策略未在运行",))

    samples_k6 = common.watch_counts(api, task_id, 30.0, interval=5.0)
    snap_k6_after = common.snapshot(api, task_id)
    cash_k6 = common.account_cash(api, ctx["accountPublicId"])
    report.require(
        "再等 30 秒订单仍为 1（signals=1 plans=1 orders=1 fills=1）",
        snap_k6_after["signals"]["total"] == 1 and snap_k6_after["plans"]["total"] == 1
        and snap_k6_after["orders"]["total"] == 1 and snap_k6_after["fills"]["total"] == 1,
        f"counts={counts_of(snap_k6_after)}",
    )
    ctx.setdefault("observations", {})["k6-evaluated-filled"] = {
        "label": "k6-evaluated-filled", "at": common.iso_z(common.utc_now()),
        "diagnosisStatus": diag_k6.get("status"), "cursor": common.db_cursor_row(instrument_id),
        "evaluationRow": eval_k6, "strategySql": compact_strategy(strat_k6),
        "snapshotCounts": counts_of(snap_k6_after), "cash": format(cash_k6, "f"),
        "checks": common.diagnosis_checks(diag_k6), "countSamples": samples_k6,
    }
    common.capture_state(api, ctx, "k6-evaluated-filled")
    ctx["accounting"] = common.verify_accounting(
        report, "K6", api, ctx, expected_orders=1, expected_plans=1, expected_signals=1
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=SCRIPT_NAME + ".py", description="R16-1 报错当根 K 线收盘后、下一根收盘前修复并恢复策略探测")
    parser.add_argument("--plan", action="store_true", help="只打印步骤与时间表，不发请求")
    parser.add_argument("--out-dir", default=str(HERE), help="证据 JSON 输出目录")
    args = parser.parse_args(argv)
    if args.plan:
        print_plan()
        return 0
    report = common.ProbeReport()
    ctx: dict[str, Any] = {"stages": [], "uiCapture": {}}
    fatal: str | None = None
    label = "R16-1"
    try:
        run(report, ctx)
    except (common.EnvError, common.RunFailure) as exc:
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
    return common.finish(SCRIPT_NAME, report, summary, Path(args.out_dir), fatal)


if __name__ == "__main__":
    raise SystemExit(main())
