#!/usr/bin/env python3
"""R15-1 按策略评估事实恢复过渡期运行诊断探测（隔离栈，正式 API + 签名行情 + 只读 SQL）。

3 根 5m K 线（B0=compute_b0(started, min_lead_sec=150)；预热 6 根收盘 105..100；投递=收盘+2s）：
  K1 open B0 close 70 → 等 cursor 与评估事实=K1；诊断 HEALTHY/STRATEGY OK/SIGNAL INFO「已评估」「无触发」；
     零活动、cash 10000。
  pause → 200 PAUSED；诊断 BLOCKED、STRATEGY BLOCK PAUSED、SIGNAL WARN「策略未在运行」「状态 PAUSED」
     「未产生信号」；全部 message 不含「已评估」「无触发」。
  K2 open B0+5m close 115（PAUSED 不评估）→ 等 cursor K2；watch_counts 20s 无新活动、cash 10000；
     评估事实仍 K1；非 ACTIVE 诊断同上。
  resume → 200 ACTIVE；SQL ACTIVE/errorCount=0/lastError 空；立即诊断：cursor=K2、事实仍 K1、HEALTHY、
     STRATEGY OK、CANDLE OK 含 K2、SIGNAL INFO 精确「尚未被本策略评估…不会补单」+ 精确 hint、at=K2；
     全部 message 不含「已评估」「无触发」「策略未在运行」；零订单。
  K3 open B0+10m close 120 → 1 张 FILLED（1/1/1/1），信号 bar_time=K3（无 K2 陈旧单）；cursor 与事实=K3；
     SQL ACTIVE/0/空；诊断 SIGNAL INFO「已触发信号（BUY）」、HEALTHY、无 STRATEGY_ERROR；30s 仍 1/1/1/1；
     verify_accounting(1,1,1)。
  finally：r14.cleanup_resources。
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
SCRIPT_NAME = "r15-1-evaluation-fact-probe"
K_CLOSES = {1: 70, 2: 115, 3: 120}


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
pause_strategy = r14.pause_strategy
resume_strategy = r14.resume_strategy
wait_cursor_required = r14.wait_cursor_required
require_no_activity = r14.require_no_activity
counts_of = r14.counts_of
compact_strategy = r14.compact_strategy
require_no_tokens = r14.require_no_tokens

PLAN_ROWS = [
    ("准备（B0 前）", "注册/账户/指标/策略/交易+开启", "PAPER cash 10000；指标 <symbol> SMA3；策略；AUTO riskPct=0.5；开启早于 B0；预热 6 根收盘 105..100"),
    ("B0+5m+2s", "投递 K1（open B0, close 70）", "等 cursor/事实=K1；诊断 HEALTHY、STRATEGY OK、SIGNAL INFO「已评估」「无触发」；零活动、cash 10000"),
    ("K1 后", "暂停策略", "POST pause → 200 PAUSED；BLOCKED、STRATEGY BLOCK PAUSED、SIGNAL WARN；不含「已评估」「无触发」"),
    ("B0+10m+2s", "投递 K2（open B0+5m, close 115）", "PAUSED 不评估；等 cursor K2；watch_counts 20s 无活动、cash 10000；事实仍 K1；非 ACTIVE 诊断同上"),
    ("K2 后", "恢复策略 resume", "POST resume → 200 ACTIVE；SQL ACTIVE/0/空；立即诊断：cursor=K2、事实 K1、HEALTHY、STRATEGY OK、CANDLE OK 含 K2、SIGNAL INFO 精确「尚未被本策略评估…不会补单」+ hint、at=K2；零订单"),
    ("B0+15m+2s", "投递 K3（open B0+10m, close 120）", "1 张 FILLED（1/1/1/1），信号 bar_time=K3；cursor/事实=K3；SIGNAL INFO「已触发信号（BUY）」、HEALTHY、无 STRATEGY_ERROR；30s 仍 1/1/1/1；verify_accounting(1,1,1)"),
    ("finally", "恢复策略（若无）+ 关闭交易", "r14.cleanup_resources：策略非 ACTIVE 先 resume；POST disable（closePositions=false）"),
]


def print_plan() -> None:
    now = common.utc_now()
    b0 = common.compute_b0(now, min_lead_sec=150)
    common.plan_banner(SCRIPT_NAME + ".py", "R15-1 按策略评估事实恢复过渡期诊断")
    print(f"当前 UTC 时刻: {common.iso_z(now)}")
    print(f"B0（对齐 5 分钟边界，距当前至少 150s）= {common.iso_z(b0)}")
    print("K 线时间表（投递 = 收盘 + 2 秒）：")
    print(f"  {'K':<3} {'open':<21} {'close':<21} {'delivery':<21} 收盘价")
    for idx in range(1, 4):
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
        "K1：事实 lastBarOpenTime==K1；HEALTHY、STRATEGY OK「策略运行中」、SIGNAL INFO「已评估」「无触发」；零活动",
        "PAUSED/K2：BLOCKED、STRATEGY BLOCK PAUSED、SIGNAL WARN「策略未在运行」「状态 PAUSED」「未产生信号」；全部 message 不含「已评估」「无触发」",
        "K2：无活动、cash 10000；评估事实不前进（仍 K1）",
        "resume 后立即诊断：cursor=K2、事实 K1；SIGNAL INFO 精确过渡期文案 + hint，at=K2；不含「已评估」「无触发」「策略未在运行」；零订单",
        "K3：1/1/1/1、信号 bar_time=K3（无 K2 陈旧单）；事实=K3；SIGNAL INFO「已触发信号（BUY）」、HEALTHY、无 STRATEGY_ERROR；verify_accounting(1,1,1)",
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
        "coalesce(to_char(se.last_evaluated_at at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'), '') "
        "from strategies s join strategy_evaluations se on se.strategy_id = s.id "
        f"where s.public_id = {safe_sid}::uuid and se.instrument_id = {safe_ins} "
        f"and se.interval = {common.sql_literal(common.INTERVAL)} limit 1;",
        ("strategyId", "instrumentId", "interval", "lastBarOpenTime", "lastEvaluatedAt"),
    )
    return rows[0] if rows else {}


def wait_evaluation_required(
    report: Any, strategy_public_id: str, instrument_id: str, expected_iso: str,
    label: str, timeout: float = 45.0,
) -> dict[str, str]:
    def probe() -> dict[str, str] | None:
        row = db_evaluation_row(strategy_public_id, instrument_id)
        return row if row.get("lastBarOpenTime") == expected_iso else None

    try:
        row = common.poll_until(f"{label} 评估事实 lastBarOpenTime={expected_iso}", probe, timeout)
    except common.RunFailure as exc:
        row = db_evaluation_row(strategy_public_id, instrument_id)
        report.require(
            f"{label} 只读 SQL strategy_evaluations lastBarOpenTime == {expected_iso}",
            False, f"row={common.body_text(row, 400)}；{exc}",
        )
        raise
    report.check(
        f"{label} 只读 SQL strategy_evaluations lastBarOpenTime == {expected_iso}",
        True, f"row={common.body_text(row, 400)}",
    )
    return row


def require_no_message_tokens(report: Any, label: str, diag: Any, tokens: tuple[str, ...]) -> None:
    checks = common.diagnosis_checks(diag)
    bad = [c for c in checks if any(tok in str(c.get("message") or "") for tok in tokens)]
    compact = [{"code": c.get("code"), "level": c.get("level"), "message": c.get("message")} for c in checks]
    hit = [{"code": c.get("code"), "level": c.get("level"), "message": c.get("message")} for c in bad]
    report.require(
        label, not bad,
        "命中=" + (common.body_text(hit, 600) if bad else "无") + "；全部=" + common.body_text(compact, 900),
    )


def assert_paused_diagnosis(report: Any, label: str, diag: Any) -> None:
    report.require(f"{label} 诊断整体 status=BLOCKED", diag.get("status") == "BLOCKED", f"status={diag.get('status')}")
    common.require_check(report, f"{label} STRATEGY BLOCK 含「策略状态为 PAUSED」", diag, "STRATEGY", "BLOCK", ("策略状态为 PAUSED",))
    common.require_check(
        report, f"{label} SIGNAL WARN 含「策略未在运行」「状态 PAUSED」「未产生信号」",
        diag, "SIGNAL", "WARN", ("策略未在运行", "状态 PAUSED", "未产生信号"), message_excludes=("已评估", "无触发"),
    )
    require_no_message_tokens(report, f"{label} 全部 checks message 不含「已评估」「无触发」", diag, ("已评估", "无触发"))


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


def run(report: Any, ctx: dict[str, Any]) -> None:
    started = common.utc_now()
    api_base, secret = common.require_env()
    api = common.ApiClient(api_base)
    ingest_client = common.IngestClient(api_base, secret)
    b0 = common.compute_b0(started, min_lead_sec=150)
    ctx["B0"] = common.iso_z(b0)
    ctx["config"] = {"apiBase": api_base, "scenario": "R15-1", "mode": "run", "b0": common.iso_z(b0)}
    common.say(f"R15-1 B0 = {common.iso_z(b0)}，当前 {common.iso_z(started)}")

    symbol = common.new_symbol()
    instrument_id = f"BINANCE:SPOT:{symbol}"
    ctx["symbol"] = symbol
    ctx["instrumentId"] = instrument_id
    ctx["warmupStarts"] = [common.iso_z(t) for t in ingest_warmup(ingest_client, report, symbol, "R15-1")]

    user_api, user_info = common.register_user("evaluation-fact", started)
    ctx["user"] = user_info
    report.require(
        f"注册用户 201（{user_info['emailMasked']}）且已装 token",
        user_info["registered"] and bool(user_api.access_token) and bool(user_api.refresh_token),
        f"status={user_info['registerStatus']} email={user_info['emailMasked']}",
    )
    api = user_api
    ctx["api"] = api
    create_objects(api, report, started, ctx, "R15-1")
    strategy_id = ctx["strategyPublicId"]
    task_id = ctx["tradeTaskPublicId"]
    if common.utc_now() >= b0 - timedelta(seconds=5):
        raise common.RunFailure(f"准备耗时过长：当前 {common.iso_z(common.utc_now())} 已逼近 B0={common.iso_z(b0)}")
    enabled = common.enable_trade(api, report, "R15-1", task_id)
    ctx["allocationPublicId"] = str(enabled["allocationPublicId"])
    ctx["enabledAt"] = enabled.get("updatedAt")
    try:
        before = common.parse_instant(ctx["enabledAt"]) < b0
    except Exception:  # noqa: BLE001
        before = False
    report.check("开启时间早于 B0（K1 为开启后第一根收盘 K 线）", before, f"enabledAt={ctx['enabledAt']} B0={common.iso_z(b0)}")
    opens = {idx: b0 + common.BAR * (idx - 1) for idx in range(1, 4)}
    iso = {idx: common.iso_z(opens[idx]) for idx in opens}
    ctx["timeline"] = {
        f"K{idx}": {"open": iso[idx], "close": common.iso_z(opens[idx] + common.BAR),
                    "delivery": common.iso_z(opens[idx] + common.BAR + timedelta(seconds=2))}
        for idx in opens
    }

    # ---- K1：ACTIVE 正常态 + 评估事实 K1 ----
    common.wait_until(opens[1] + common.BAR + timedelta(seconds=2), "K1 收盘 + 2s")
    common.ingest(ingest_client, report, "R15-1 投递 K1（open B0, close 70，不触发）",
                  [common.make_candle(symbol, opens[1], K_CLOSES[1])], expect_changed=1, expect_unchanged=0)
    cursor_k1 = wait_cursor_required(report, instrument_id, opens[1], "K1")
    eval_k1 = wait_evaluation_required(report, strategy_id, instrument_id, iso[1], "K1")
    snap_k1 = common.snapshot(api, task_id)
    cash_k1 = common.account_cash(api, ctx["accountPublicId"])
    require_no_activity(report, "K1", snap_k1, cash_k1)
    diag_k1 = common.get_diagnosis(api, task_id)
    active_healthy(report, "K1", diag_k1)
    signal_info(report, "K1", diag_k1, ("行情正常：最新 K 线 " + iso[1], "已评估，未触发信号（无触发）"))
    ctx.setdefault("observations", {})["k1-active"] = {
        "label": "k1-active", "at": common.iso_z(common.utc_now()), "diagnosisStatus": diag_k1.get("status"),
        "cursor": cursor_k1, "evaluationRow": eval_k1,
        "strategySql": compact_strategy(common.db_strategy_state(strategy_id)),
        "snapshotCounts": counts_of(snap_k1), "cash": format(cash_k1, "f"),
        "checks": common.diagnosis_checks(diag_k1),
    }
    common.capture_state(api, ctx, "k1-active")

    # ---- 暂停 ----
    st_pause, pause_body = pause_strategy(api, strategy_id)
    pause_status = pause_body.get("status") if isinstance(pause_body, dict) else None
    report.require(
        "R15-1 正式 API 暂停策略返回 200 且 status=PAUSED", st_pause == 200 and pause_status == "PAUSED",
        f"status={st_pause} body={common.body_text({'publicId': pause_body.get('publicId'), 'status': pause_status} if isinstance(pause_body, dict) else pause_body, 300)}",
    )
    ctx["pauseResponse"] = {"httpStatus": st_pause, "status": pause_status}
    diag_paused_k1 = common.get_diagnosis(api, task_id)
    assert_paused_diagnosis(report, "暂停后(K1)", diag_paused_k1)
    ctx.setdefault("observations", {})["paused-k1"] = {
        "label": "paused-k1", "at": common.iso_z(common.utc_now()),
        "diagnosisStatus": diag_paused_k1.get("status"), "checks": common.diagnosis_checks(diag_paused_k1),
    }

    # ---- K2：PAUSED 不评估，事实不前进 ----
    common.wait_until(opens[2] + common.BAR + timedelta(seconds=2), "K2 收盘 + 2s")
    common.ingest(ingest_client, report, "R15-1 投递 K2（open B0+5m, close 115，本应触发）",
                  [common.make_candle(symbol, opens[2], K_CLOSES[2])], expect_changed=1, expect_unchanged=0)
    cursor_k2 = wait_cursor_required(report, instrument_id, opens[2], "K2")
    samples_k2 = common.watch_counts(api, task_id, 20.0, interval=5.0)
    snap_k2 = common.snapshot(api, task_id)
    cash_k2 = common.account_cash(api, ctx["accountPublicId"])
    require_no_activity(report, "K2(PAUSED)", snap_k2, cash_k2)
    eval_k2 = db_evaluation_row(strategy_id, instrument_id)
    report.require(
        f"K2(PAUSED) 评估事实仍为 K1（不前进）lastBarOpenTime={iso[1]}",
        eval_k2.get("lastBarOpenTime") == iso[1], f"row={common.body_text(eval_k2, 400)}",
    )
    diag_paused_k2 = common.get_diagnosis(api, task_id)
    assert_paused_diagnosis(report, "K2(PAUSED)", diag_paused_k2)
    ctx.setdefault("observations", {})["k2-paused"] = {
        "label": "k2-paused", "at": common.iso_z(common.utc_now()), "diagnosisStatus": diag_paused_k2.get("status"),
        "cursor": cursor_k2, "evaluationRow": eval_k2, "snapshotCounts": counts_of(snap_k2),
        "cash": format(cash_k2, "f"), "checks": common.diagnosis_checks(diag_paused_k2), "countSamples": samples_k2,
    }

    # ---- resume：过渡期诊断 ----
    st_resume, resume_body = resume_strategy(api, strategy_id)
    resume_status = resume_body.get("status") if isinstance(resume_body, dict) else None
    report.require(
        "R15-1 正式 API 恢复策略返回 200 且 status=ACTIVE", st_resume == 200 and resume_status == "ACTIVE",
        f"status={st_resume} body={common.body_text({'publicId': resume_body.get('publicId'), 'status': resume_status, 'errorCount': resume_body.get('errorCount'), 'lastError': resume_body.get('lastError')} if isinstance(resume_body, dict) else resume_body, 400)}",
    )
    ctx["resumeResponse"] = {
        "httpStatus": st_resume, "status": resume_status,
        "errorCount": resume_body.get("errorCount") if isinstance(resume_body, dict) else None,
        "lastError": resume_body.get("lastError") if isinstance(resume_body, dict) else None,
    }
    strat_resumed = require_strategy_active(report, "resume 后", strategy_id)

    cursor_now = common.db_cursor_row(instrument_id)
    k2_epoch = str(int(opens[2].timestamp()))
    report.require(
        f"resume 后立即只读 SQL cursor last_id == K2 epoch（{k2_epoch}）",
        cursor_now.get("lastId") == k2_epoch, f"cursor={common.body_text(cursor_now, 300)}",
    )
    eval_now = db_evaluation_row(strategy_id, instrument_id)
    report.require(
        f"resume 后立即评估事实仍为 K1（lastBarOpenTime={iso[1]}）",
        eval_now.get("lastBarOpenTime") == iso[1], f"row={common.body_text(eval_now, 400)}",
    )

    diag_trans = common.get_diagnosis(api, task_id)
    active_healthy(report, "resume 过渡期", diag_trans)
    common.require_check(
        report, f"resume 过渡期 CANDLE OK 含「K 线数据正常：最近一根 K 线 {iso[2]}」",
        diag_trans, "CANDLE", "OK", ("K 线数据正常：最近一根 K 线 " + iso[2],),
    )
    require_no_message_tokens(report, "resume 过渡期全部 message 不含「已评估」「无触发」「策略未在运行」",
                              diag_trans, ("已评估", "无触发", "策略未在运行"))
    checks_t = common.diagnosis_checks(diag_trans)
    signal_t = next((c for c in checks_t if c.get("code") == "SIGNAL"), None)
    expected_msg = "最新 K 线 " + iso[2] + " 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单"
    expected_hint = "等待下一根 K 线收盘后自动评估；无需重复恢复策略，旧 K 线不会补开订单"
    report.require(
        "resume 过渡期 SIGNAL level=INFO 且 message 精确等于预期过渡期文案",
        signal_t is not None and signal_t.get("level") == "INFO" and signal_t.get("message") == expected_msg,
        f"signal={common.body_text(signal_t, 500)} expected={common.body_text(expected_msg, 300)}",
    )
    report.require(
        "resume 过渡期 SIGNAL hint 精确等于预期 hint",
        signal_t is not None and signal_t.get("hint") == expected_hint,
        f"hint={common.body_text(signal_t.get('hint') if signal_t else None, 300)}",
    )
    report.require(
        f"resume 过渡期 SIGNAL at == K2 open（{iso[2]}）",
        signal_t is not None and signal_t.get("at") == iso[2],
        f"at={signal_t.get('at') if signal_t else None} expected={iso[2]}",
    )
    snap_trans = common.snapshot(api, task_id)
    report.require("resume 过渡期订单数仍为 0", snap_trans["orders"]["total"] == 0, f"counts={counts_of(snap_trans)}")
    ctx.setdefault("observations", {})["resume-transition"] = {
        "label": "resume-transition", "at": common.iso_z(common.utc_now()),
        "diagnosisStatus": diag_trans.get("status"), "cursor": cursor_now, "evaluationRow": eval_now,
        "strategySql": compact_strategy(strat_resumed), "snapshotCounts": counts_of(snap_trans), "checks": checks_t,
    }
    common.capture_state(api, ctx, "resume-transition")

    # ---- K3：新鲜触发 + 成交 + 事实前进到 K3 ----
    common.wait_until(opens[3] + common.BAR + timedelta(seconds=2), "K3 收盘 + 2s")
    common.ingest(ingest_client, report, "R15-1 投递 K3（open B0+10m, close 120，新鲜触发）",
                  [common.make_candle(symbol, opens[3], K_CLOSES[3])], expect_changed=1, expect_unchanged=0)
    try:
        snap_k3 = common.poll_orders_filled(api, task_id, 1, timeout_sec=120.0)
    except common.RunFailure as exc:
        report.require("K3 收盘后恰好 1 张 FILLED 订单（≤120 秒）", False, str(exc))
        raise
    k3_signals = common.signal_bars(snap_k3, opens[3])
    k2_signals = common.signal_bars(snap_k3, opens[2])
    report.require(
        "K3 产生 BUY 信号且恰好 1 张 FILLED（1/1/1/1，无 K2 陈旧单）",
        len(k3_signals) == 1 and k3_signals[0].get("side") == "BUY" and k2_signals == []
        and snap_k3["signals"]["total"] == 1 and snap_k3["plans"]["total"] == 1
        and snap_k3["orders"]["total"] == 1 and snap_k3["fills"]["total"] == 1,
        f"k3Signals={common.body_text(k3_signals, 250)} k2Signals={common.body_text(k2_signals, 200)} counts={counts_of(snap_k3)}",
    )
    wait_cursor_required(report, instrument_id, opens[3], "K3", timeout=30.0)
    eval_k3 = wait_evaluation_required(report, strategy_id, instrument_id, iso[3], "K3")
    strat_k3 = require_strategy_active(report, "K3 成功后", strategy_id)
    diag_k3 = common.get_diagnosis(api, task_id)
    active_healthy(report, "K3", diag_k3)
    signal_info(report, "K3", diag_k3, ("最新 K 线 " + iso[3], "已触发信号（BUY）"))
    require_no_message_tokens(report, "K3 诊断全部 checks message 不含「策略未在运行」", diag_k3, ("策略未在运行",))
    common.forbid_check(report, "K3 诊断不再出现 STRATEGY_ERROR", diag_k3, "STRATEGY_ERROR")

    samples_k3 = common.watch_counts(api, task_id, 30.0, interval=5.0)
    snap_k3_after = common.snapshot(api, task_id)
    cash_k3 = common.account_cash(api, ctx["accountPublicId"])
    report.require(
        "再等 30 秒订单仍为 1（signals=1 plans=1 orders=1 fills=1）",
        snap_k3_after["signals"]["total"] == 1 and snap_k3_after["plans"]["total"] == 1
        and snap_k3_after["orders"]["total"] == 1 and snap_k3_after["fills"]["total"] == 1,
        f"counts={counts_of(snap_k3_after)}",
    )
    ctx.setdefault("observations", {})["k3-evaluated-filled"] = {
        "label": "k3-evaluated-filled", "at": common.iso_z(common.utc_now()),
        "diagnosisStatus": diag_k3.get("status"), "cursor": common.db_cursor_row(instrument_id),
        "evaluationRow": eval_k3, "strategySql": compact_strategy(strat_k3),
        "snapshotCounts": counts_of(snap_k3_after), "cash": format(cash_k3, "f"),
        "checks": common.diagnosis_checks(diag_k3), "countSamples": samples_k3,
    }
    common.capture_state(api, ctx, "k3-evaluated-filled")
    ctx["accounting"] = common.verify_accounting(
        report, "K3 恢复后", api, ctx, expected_orders=1, expected_plans=1, expected_signals=1
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=SCRIPT_NAME + ".py", description="R15-1 按策略评估事实恢复过渡期运行诊断探测")
    parser.add_argument("--plan", action="store_true", help="只打印步骤与时间表，不发请求")
    parser.add_argument("--out-dir", default=str(HERE), help="证据 JSON 输出目录")
    args = parser.parse_args(argv)
    if args.plan:
        print_plan()
        return 0
    report = common.ProbeReport()
    ctx: dict[str, Any] = {"stages": [], "uiCapture": {}}
    fatal: str | None = None
    label = "R15-1"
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
