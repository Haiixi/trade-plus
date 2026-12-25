#!/usr/bin/env python3
"""R13-2 指标引用失效探测（隔离栈，正式 API + 签名摄入 + 只读 SQL）。

路径 A（改名）：
  开启后 PUT /api/v1/custom-indicators/{id} 把指标改名；
  K1(B0)=110 → 等 15s：只读 SQL 策略 error_count >= 1 且 last_error 含
  「指标「<原指标名>」不存在（已删除或已改名）」与「收盘事件」；
  signals/plans/orders/fills 均 0；持仓 0、cash 10000；诊断 STRATEGY_ERROR WARN
  （含「报错」与原指标名），SIGNAL INFO 含「策略报错」且无「无触发」；
  恢复改名回原值；K2(B0+5m)=115 → 恰好 1 张 FILLED；error_count 回 0，STRATEGY_ERROR 消失。

路径 B（ERROR）：
  K3(B0+10m)=80 复位（无信号）；PUT sourceText 为无法通过校验的源
  （`def compute(ctx):\\n    return (\\n`）；记录响应状态与返回 status：
  若接口拒绝（非 200）或 status 不是 ERROR → 记 SKIPPED「现实现不支持的路径」并跳过后续断言；
  若 status=ERROR：K4(B0+15m)=118 → last_error 含「状态为 ERROR」，无信号/订单，
  诊断 STRATEGY_ERROR WARN；PUT 回 INDICATOR_SOURCE（status 回 ACTIVE）；
  K5(B0+20m)=70 复位；K6(B0+25m)=120 → 恰好 1 张新 FILLED。

可选路径 C（--with-delete）：
  DELETE 指标 → K7(B0+30m)=125 → last_error 含「不存在（已删除或已改名）」；
  POST /api/v1/custom-indicators 以原名称重建 → K8(B0+35m)=65 复位 →
  K9(B0+40m)=126 → 恰好 1 张新 FILLED。

finally 关闭交易；凭据只从环境变量读；邮箱脱敏；支持 `--plan`（不发请求）。
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from datetime import timedelta
from decimal import Decimal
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

INVALID_INDICATOR_SOURCE = "def compute(ctx):\n    return (\n"


PLAN_ROWS = [
    ("准备（B0 前）", "注册/账户/指标/策略/交易+开启", "预热 6 根收盘 105..100 位于启动时刻所在 5 分钟块起点往前 35 分钟至 10 分钟；开启后改名指标为「<原名> renamed」"),
    ("B0+5m+2s", "路径A 投递 K1(close=110)", "SMA3=(101+100+110)/3=103.67 本应触发，但指标已改名；等 15s"),
    ("K1+15s", "路径A 断言 + uiCapture.strategyError", "error_count>=1，last_error 含「指标「<原名>」不存在（已删除或已改名）」+「收盘事件」；"
                                                    "signals/plans/orders/fills=0，cash=10000；STRATEGY_ERROR WARN 含「报错」+原名；SIGNAL INFO「策略报错」且无「无触发」"),
    ("B0+5m+18s 前", "路径A 恢复改名", "PUT 指标 name=原名（200/ACTIVE）"),
    ("B0+10m+2s", "路径A 投递 K2(close=115)", "SMA3=(100+110+115)/3=108.33 → 触发；恰好 1 张 FILLED；error_count=0，STRATEGY_ERROR 消失"),
    ("B0+15m+2s", "路径B 投递 K3(close=80)", "SMA3=(110+115+80)/3=101.67 → 复位无信号；等 runner 进度行到 K3"),
    ("K3 处理后", "路径B 将指标 sourceText 置为非法源码", "PUT sourceText=`def compute(ctx):\\n    return (\\n`；若 200 且 status=ERROR 继续，否则记 SKIPPED（不算 FAIL）"),
    ("B0+20m+2s", "路径B 投递 K4(close=118)", "SMA3=(115+80+118)/3=104.33 → 本应触发；指标 ERROR → last_error 含「状态为 ERROR」；无信号/订单；诊断 STRATEGY_ERROR WARN；等 15s"),
    ("B0+20m+18s 前", "路径B 恢复指标", "PUT sourceText=INDICATOR_SOURCE（status 回 ACTIVE）"),
    ("B0+25m+2s", "路径B 投递 K5(close=70)", "SMA3=(80+118+70)/3=89.33 → 复位；等进度行到 K5（error_count 回 0）"),
    ("B0+30m+2s", "路径B 投递 K6(close=120)", "SMA3=(118+70+120)/3=102.67 → 触发；恰好 1 张新 FILLED（总计 orders=1）"),
    ("可选 --with-delete：B0+35m+2s", "路径C DELETE 指标 + 投递 K7(close=125)", "SMA3=(70+120+125)/3=105 本应触发但指标已删；last_error 含「不存在（已删除或已改名）」；等 15s"),
    ("B0+35m+18s 前", "路径C 以原名称重建指标", "POST /api/v1/custom-indicators（同 name + INDICATOR_SOURCE，201/ACTIVE）"),
    ("B0+40m+2s", "路径C 投递 K8(close=65)", "SMA3=(120+125+65)/3=103.33 → 复位；等进度行到 K8（error_count 回 0）"),
    ("B0+45m+2s", "路径C 投递 K9(close=126)", "SMA3=(125+65+126)/3=105.33 → 触发；恰好 1 张新 FILLED（总计 orders=2）"),
    ("finally", "关闭交易", "POST /disable closePositions=false；对象与证据 JSON 保留"),
]

PLAN_ASSERTIONS = [
    "路径 A：改名后 K1 → SQL error_count>=1、last_error 含「指标「<原名>」不存在（已删除或已改名）」与「收盘事件」（+「状态为 ERROR」不适用于 A）",
    "路径 A：signals/plans/orders/fills 均 0，positions=0，cash=10000",
    "路径 A：诊断 STRATEGY_ERROR WARN 含「报错」与原指标名；SIGNAL INFO 含「策略报错」；无「无触发」",
    "路径 A：恢复改名 + K2=115 → 恰好 1 张 FILLED；error_count=0；STRATEGY_ERROR 检查消失；账务核对",
    "路径 B：非法 sourceText PUT 若 200 且 status=ERROR → K4=118 后 last_error 含「状态为 ERROR」，无信号/订单，STRATEGY_ERROR WARN；否则 SKIPPED",
    "路径 B：恢复 INDICATOR_SOURCE（ACTIVE）→ K5=70 复位 → K6=120 恰好 1 张新 FILLED；账务核对",
    "路径 C（--with-delete）：DELETE → K7=125 后 last_error 含「不存在（已删除或已改名）」；同名称重建 → K8=65 复位 → K9=126 恰好 1 张新 FILLED；账务核对",
]


def print_plan() -> None:
    common.plan_banner("r13-2-indicator-ref.py", "R13-2 指标引用失效")
    common.print_warmup_plan()
    common.plan_table(PLAN_ROWS)
    print("断言清单：")
    for item in PLAN_ASSERTIONS:
        print(f"  - {item}")
    print()


def put_indicator(api: Any, indicator_id: str, payload: dict[str, Any]) -> tuple[int, Any]:
    return common.call_raw(api, "PUT", f"{common.INDICATORS_PATH}/{indicator_id}", payload)


def runner_processed(instrument_id: str, open_time: Any) -> callable:
    epoch = str(int(open_time.timestamp()))

    def probe() -> bool:
        return common.db_cursor_row(instrument_id).get("lastId") == epoch

    return probe


def assert_error_diagnosis(
    report: Any, label: str, diag: Any, indicator_name: str,
) -> None:
    common.require_check(
        report,
        f"{label} 诊断 STRATEGY_ERROR WARN 含「报错」与指标名「{indicator_name}」",
        diag, "STRATEGY_ERROR", "WARN", ("报错", indicator_name),
    )
    common.require_check(
        report,
        f"{label} 诊断 SIGNAL INFO 含「策略报错」",
        diag, "SIGNAL", "INFO", ("策略报错",),
    )
    common.forbid_check(
        report,
        f"{label} 诊断 SIGNAL 不含「无触发」",
        diag, "SIGNAL", message_contains="无触发",
    )


def run(report: Any, ctx: dict[str, Any], with_delete: bool) -> None:
    started = common.utc_now()
    api_base, secret = common.require_env()
    api = common.ApiClient(api_base)
    ingest_client = common.IngestClient(api_base, secret)

    b0 = common.compute_b0(started, min_lead_sec=150)
    ctx["B0"] = common.iso_z(b0)
    ctx["config"] = {"apiBase": api_base, "scenario": "R13-2", "b0": common.iso_z(b0), "withDelete": with_delete}
    common.say(f"R13-2 B0（对齐边界）= {common.iso_z(b0)}，当前 {common.iso_z(started)}")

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
    user_api, user_info = common.register_user("indicator-ref", started)
    ctx["user"] = user_info
    report.require(
        f"注册用户 201（{user_info['emailMasked']}）且已装 token",
        user_info["registered"] and bool(user_api.access_token) and bool(user_api.refresh_token),
        f"status={user_info['registerStatus']} email={user_info['emailMasked']}",
    )
    api = user_api
    ctx["api"] = api

    account = common.create_account(api, report, "R13-2", f"R13-2 {symbol} {started.strftime('%H%M%S')}")
    account_id = str(account["publicId"])

    indicator_name = f"{symbol} SMA3"
    indicator = common.create_indicator(api, report, "R13-2", indicator_name, "三期均线（R13-2 指标引用失效探测）")
    indicator_id = str(indicator["publicId"])

    strategy = common.create_strategy(api, report, "R13-2", f"{symbol} sma-cross", indicator_name)
    strategy_id = str(strategy["publicId"])

    task = common.create_trade(api, report, "R13-2", account_id, strategy_id, instrument_id,
                               f"{symbol} R13-2 indicator-ref")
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
    enabled = common.enable_trade(api, report, "R13-2", task_id)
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
    k8_open = b0 + common.BAR * 7
    k9_open = b0 + common.BAR * 8
    ctx["timeline"] = {
        "K1": common.iso_z(k1_open), "K2": common.iso_z(k2_open), "K3": common.iso_z(k3_open),
        "K4": common.iso_z(k4_open), "K5": common.iso_z(k5_open), "K6": common.iso_z(k6_open),
        "K7": common.iso_z(k7_open), "K8": common.iso_z(k8_open), "K9": common.iso_z(k9_open),
    }

    # =================== 路径 A：指标改名 ===================
    renamed_name = f"{indicator_name} renamed"
    st_rename, renamed = put_indicator(api, indicator_id, {"name": renamed_name})
    report.require(
        "路径A PUT 指标改名返回 200（name 更新、status 仍 ACTIVE）",
        st_rename == 200 and isinstance(renamed, dict) and renamed.get("name") == renamed_name
        and renamed.get("status") == "ACTIVE",
        f"status={st_rename} body={common.body_text({k: renamed.get(k) for k in ('publicId', 'name', 'status')} if isinstance(renamed, dict) else renamed, 300)}",
    )
    ctx["renamedTo"] = renamed_name

    common.wait_until(k1_open + common.BAR + timedelta(seconds=2), "K1 收盘 + 2s")
    common.ingest(ingest_client, report, "路径A 投递 K1（open B0, close 110）",
                  [common.make_candle(symbol, k1_open, 110)], expect_changed=1, expect_unchanged=0)
    common.say("  … 等待 15s 观察策略收盘事件处理报错")
    common.watch_counts(api, task_id, 15.0, interval=5.0)

    strat_row = common.db_strategy_state(strategy_id)
    expected_missing = f"指标「{indicator_name}」不存在（已删除或已改名）"
    report.require(
        f"路径A 只读 SQL 策略 error_count >= 1（实测 {strat_row.get('errorCount')}）",
        strat_row.get("errorCount", "").isdigit() and int(strat_row["errorCount"]) >= 1
        and strat_row.get("status") == "ACTIVE",
        f"strategy={common.body_text(strat_row, 400)}",
    )
    report.check(
        "路径A 只读 SQL last_error 含「指标「<原名>」不存在（已删除或已改名）」与「收盘事件」",
        expected_missing in (strat_row.get("lastError") or "")
        and "收盘事件" in (strat_row.get("lastError") or ""),
        f"lastError={scope_trim(strat_row.get('lastError'))}",
    )
    ctx["pathA_strategyRow"] = strat_row

    snap_a = common.snapshot(api, task_id)
    cash_a = common.account_cash(api, account_id)
    report.require(
        "路径A 指标失效后零信号/计划/订单/成交/持仓，cash 仍 10000",
        snap_a["signals"]["total"] == 0 and snap_a["plans"]["total"] == 0
        and snap_a["orders"]["total"] == 0 and snap_a["fills"]["total"] == 0
        and snap_a["positions"]["total"] == 0 and cash_a == Decimal("10000"),
        f"signals={snap_a['signals']['total']} plans={snap_a['plans']['total']} "
        f"orders={snap_a['orders']['total']} fills={snap_a['fills']['total']} "
        f"positions={snap_a['positions']['total']} cash={format(cash_a, 'f')}",
    )
    diag_a = common.get_diagnosis(api, task_id)
    assert_error_diagnosis(report, "路径A", diag_a, indicator_name)
    common.capture_state(api, ctx, "pathA-error")
    common.capture_ui(api, ctx, "strategyError")

    # 恢复改名
    st_restore, restored = put_indicator(api, indicator_id, {"name": indicator_name})
    report.require(
        "路径A PUT 恢复指标原名返回 200（name=原名、status=ACTIVE）",
        st_restore == 200 and isinstance(restored, dict) and restored.get("name") == indicator_name
        and restored.get("status") == "ACTIVE",
        f"status={st_restore} body={common.body_text({k: restored.get(k) for k in ('publicId', 'name', 'status')} if isinstance(restored, dict) else restored, 300)}",
    )

    common.wait_until(k2_open + common.BAR + timedelta(seconds=2), "K2 收盘 + 2s")
    common.ingest(ingest_client, report, "路径A 恢复后投递 K2（open B0+5m, close 115）",
                  [common.make_candle(symbol, k2_open, 115)], expect_changed=1, expect_unchanged=0)
    snap_a2 = common.poll_orders_filled(api, task_id, 1, timeout_sec=120)
    k2_signals = common.signal_bars(snap_a2, k2_open)
    report.require(
        "路径A 恢复后 K2 产生 BUY 信号且恰好 1 张 FILLED",
        len(k2_signals) == 1 and k2_signals[0].get("side") == "BUY"
        and snap_a2["signals"]["total"] == 1 and snap_a2["plans"]["total"] == 1
        and snap_a2["orders"]["total"] == 1 and snap_a2["fills"]["total"] == 1,
        f"signals={snap_a2['signals']['total']} plans={snap_a2['plans']['total']} "
        f"orders={snap_a2['orders']['total']} fills={snap_a2['fills']['total']}",
    )
    strat_after_a = common.db_strategy_state(strategy_id)
    report.check(
        "路径A 恢复成功后 SQL error_count 回 0、last_error 清空、status=ACTIVE",
        strat_after_a.get("errorCount") == "0" and not strat_after_a.get("lastError")
        and strat_after_a.get("status") == "ACTIVE",
        f"strategy={common.body_text(strat_after_a, 300)}",
    )
    diag_a2 = common.get_diagnosis(api, task_id)
    common.forbid_check(report, "路径A 恢复后诊断不再出现 STRATEGY_ERROR", diag_a2, "STRATEGY_ERROR")
    ctx["pathA_strategyRowAfter"] = strat_after_a
    common.capture_state(api, ctx, "pathA-recovered-k2")
    accounting_a = common.verify_accounting(
        report, "路径A 恢复后", api, ctx, expected_orders=1, expected_plans=1, expected_signals=1
    )
    ctx["accountingPathA"] = accounting_a

    # =================== 路径 B：指标 sourceText 置为非法（ERROR） ===================
    common.wait_until(k3_open + common.BAR + timedelta(seconds=2), "K3 收盘 + 2s（路径B 复位）")
    common.ingest(ingest_client, report, "路径B 投递 K3（open B0+10m, close 80 复位）",
                  [common.make_candle(symbol, k3_open, 80)], expect_changed=1, expect_unchanged=0)
    common.poll_until(
        "runner 进度行 last_id = K3 开盘 epoch",
        runner_processed(instrument_id, k3_open), 40,
    )
    snap_b0 = common.snapshot(api, task_id)
    report.check(
        "路径B K3 复位无新增信号/订单（signals=1 plans=1 orders=1）",
        snap_b0["signals"]["total"] == 1 and not common.signal_bars(snap_b0, k3_open)
        and snap_b0["plans"]["total"] == 1 and snap_b0["orders"]["total"] == 1,
        f"signals={snap_b0['signals']['total']} plans={snap_b0['plans']['total']} orders={snap_b0['orders']['total']}",
    )

    st_invalid, invalid_body = put_indicator(api, indicator_id, {"sourceText": INVALID_INDICATOR_SOURCE})
    returned_status = invalid_body.get("status") if isinstance(invalid_body, dict) else None
    ctx["pathB_putInvalid"] = {
        "httpStatus": st_invalid,
        "returnedStatus": returned_status,
        "lastError": (invalid_body or {}).get("lastError") if isinstance(invalid_body, dict) else None,
        "body": invalid_body,
    }
    report.note(
        f"路径B PUT 非法 sourceText 响应：httpStatus={st_invalid} status={returned_status} "
        f"lastError={common.body_text((invalid_body or {}).get('lastError') if isinstance(invalid_body, dict) else invalid_body, 300)}"
    )
    path_b_supported = st_invalid == 200 and returned_status == "ERROR"

    if not path_b_supported:
        reason = (
            f"现实现不支持的路径：PUT 非法 sourceText 返回 httpStatus={st_invalid} status={returned_status!r}"
            "（要求 200 且 status=ERROR 才继续路径 B）"
        )
        report.skip("路径B（指标置为 ERROR）", reason)
        # 若指标被改成了非 ERROR 状态，尝试恢复源码避免影响后续（即使未携带 --with-delete）
        try:
            put_indicator(api, indicator_id, {"sourceText": common.INDICATOR_SOURCE})
        except Exception:  # noqa: BLE001
            pass
    else:
        report.check(
            "路径B PUT 非法 sourceText 返回 200 且 status=ERROR（现实现支持该路径）",
            True,
            f"httpStatus={st_invalid} status={returned_status} lastError={common.body_text((invalid_body or {}).get('lastError') if isinstance(invalid_body, dict) else '', 250)}",
        )
        common.capture_state(api, ctx, "pathB-indicator-error")

        common.wait_until(k4_open + common.BAR + timedelta(seconds=2), "K4 收盘 + 2s")
        common.ingest(ingest_client, report, "路径B 投递 K4（open B0+15m, close 118）",
                      [common.make_candle(symbol, k4_open, 118)], expect_changed=1, expect_unchanged=0)
        common.say("  … 等待 15s 观察指标 ERROR 下的收盘处理报错")
        common.watch_counts(api, task_id, 15.0, interval=5.0)

        strat_b = common.db_strategy_state(strategy_id)
        report.require(
            "路径B 只读 SQL last_error 含「状态为 ERROR」与「收盘事件」、error_count >= 1",
            "状态为 ERROR" in (strat_b.get("lastError") or "")
            and "收盘事件" in (strat_b.get("lastError") or "")
            and (strat_b.get("errorCount") or "").isdigit()
            and int(strat_b["errorCount"]) >= 1,
            f"strategy={common.body_text(strat_b, 450)}",
        )
        ctx["pathB_strategyRow"] = strat_b
        snap_b1 = common.snapshot(api, task_id)
        report.require(
            "路径B 无新信号/计划/订单（signals=1 plans=1 orders=1 fills=1）",
            snap_b1["signals"]["total"] == 1 and not common.signal_bars(snap_b1, k4_open)
            and snap_b1["plans"]["total"] == 1 and snap_b1["orders"]["total"] == 1
            and snap_b1["fills"]["total"] == 1,
            f"signals={snap_b1['signals']['total']} plans={snap_b1['plans']['total']} "
            f"orders={snap_b1['orders']['total']} fills={snap_b1['fills']['total']}",
        )
        diag_b = common.get_diagnosis(api, task_id)
        assert_error_diagnosis(report, "路径B", diag_b, indicator_name)
        common.capture_state(api, ctx, "pathB-error")

        # 恢复 sourceText
        st_b_restore, b_restored = put_indicator(api, indicator_id, {"sourceText": common.INDICATOR_SOURCE})
        report.require(
            "路径B PUT 恢复 INDICATOR_SOURCE 返回 200 且 status=ACTIVE",
            st_b_restore == 200 and isinstance(b_restored, dict) and b_restored.get("status") == "ACTIVE",
            f"status={st_b_restore} body={common.body_text({k: b_restored.get(k) for k in ('publicId', 'name', 'status', 'lastError')} if isinstance(b_restored, dict) else b_restored, 300)}",
        )

        common.wait_until(k5_open + common.BAR + timedelta(seconds=2), "K5 收盘 + 2s（路径B 复位）")
        common.ingest(ingest_client, report, "路径B 恢复后投递 K5（open B0+20m, close 70 复位）",
                      [common.make_candle(symbol, k5_open, 70)], expect_changed=1, expect_unchanged=0)
        common.poll_until(
            "runner 进度行 last_id = K5 开盘 epoch",
            runner_processed(instrument_id, k5_open), 40,
        )
        strat_b2 = common.db_strategy_state(strategy_id)
        report.check(
            "路径B K5 成功处理后 error_count 回 0、last_error 清空",
            strat_b2.get("errorCount") == "0" and not strat_b2.get("lastError")
            and strat_b2.get("status") == "ACTIVE",
            f"strategy={common.body_text(strat_b2, 250)}",
        )
        snap_b2 = common.snapshot(api, task_id)
        report.check(
            "路径B K5 复位无新增信号/订单（signals=1、K5 无信号）",
            snap_b2["signals"]["total"] == 1 and not common.signal_bars(snap_b2, k5_open)
            and snap_b2["plans"]["total"] == 1 and snap_b2["orders"]["total"] == 1,
            f"signals={snap_b2['signals']['total']} k5={len(common.signal_bars(snap_b2, k5_open))}",
        )
        common.capture_state(api, ctx, "pathB-reset-k5")

        common.wait_until(k6_open + common.BAR + timedelta(seconds=2), "K6 收盘 + 2s（路径B 触发）")
        common.ingest(ingest_client, report, "路径B 投递 K6（open B0+25m, close 120 触发）",
                      [common.make_candle(symbol, k6_open, 120)], expect_changed=1, expect_unchanged=0)
        snap_b3 = common.poll_orders_filled(api, task_id, 2, timeout_sec=120)
        k6_signals = common.signal_bars(snap_b3, k6_open)
        report.require(
            "路径B 恢复后 K6 恰好 1 张新 FILLED（orders=2 fills=2 plans=2 signals=2）",
            len(k6_signals) == 1 and k6_signals[0].get("side") == "BUY"
            and snap_b3["signals"]["total"] == 2 and snap_b3["plans"]["total"] == 2
            and snap_b3["orders"]["total"] == 2 and snap_b3["fills"]["total"] == 2,
            f"signals={snap_b3['signals']['total']} plans={snap_b3['plans']['total']} "
            f"orders={snap_b3['orders']['total']} fills={snap_b3['fills']['total']}",
        )
        common.capture_state(api, ctx, "pathB-k6-fill")
        accounting_b = common.verify_accounting(
            report, "路径B 恢复后", api, ctx, expected_orders=2, expected_plans=2, expected_signals=2
        )
        ctx["accountingPathB"] = accounting_b

    # =================== 路径 C（可选）：删除并同名重建 ===================
    if not with_delete:
        common.say("[note] 未指定 --with-delete：路径 C（删除指标）未运行")
        ctx["pathC"] = {"ran": False}
        return
    ctx["pathC"] = {"ran": True}
    st_delete, delete_body = common.call_raw(api, "DELETE", f"{common.INDICATORS_PATH}/{indicator_id}")
    report.require(
        "路径C DELETE 指标返回 204（不存在）",
        st_delete == 204,
        f"httpStatus={st_delete} body={common.body_text(delete_body, 200)}",
    )

    common.wait_until(k7_open + common.BAR + timedelta(seconds=2), "K7 收盘 + 2s")
    common.ingest(ingest_client, report, "路径C 删除后投递 K7（open B0+30m, close 125）",
                  [common.make_candle(symbol, k7_open, 125)], expect_changed=1, expect_unchanged=0)
    common.say("  … 等待 15s 观察指标删除后的收盘处理报错")
    common.watch_counts(api, task_id, 15.0, interval=5.0)
    strat_c = common.db_strategy_state(strategy_id)
    report.require(
        "路径C 只读 SQL last_error 含「不存在（已删除或已改名）」与「收盘事件」、error_count >= 1",
        "不存在（已删除或已改名）" in (strat_c.get("lastError") or "")
        and "收盘事件" in (strat_c.get("lastError") or "")
        and (strat_c.get("errorCount") or "").isdigit()
        and int(strat_c["errorCount"]) >= 1,
        f"strategy={common.body_text(strat_c, 450)}",
    )
    ctx["pathC_strategyRow"] = strat_c
    snap_c1 = common.snapshot(api, task_id)
    prior_orders = 2 if path_b_supported else 1
    report.require(
        f"路径C 删除后无新信号/订单（signals={prior_orders} plans={prior_orders} orders={prior_orders}）",
        snap_c1["signals"]["total"] == prior_orders and not common.signal_bars(snap_c1, k7_open)
        and snap_c1["plans"]["total"] == prior_orders and snap_c1["orders"]["total"] == prior_orders,
        f"signals={snap_c1['signals']['total']} plans={snap_c1['plans']['total']} orders={snap_c1['orders']['total']}",
    )
    diag_c = common.get_diagnosis(api, task_id)
    assert_error_diagnosis(report, "路径C", diag_c, indicator_name)
    common.capture_state(api, ctx, "pathC-error")

    # 同名称重建
    recreated = common.create_indicator(
        api, report, "路径C 重建", indicator_name, "三期均线（R13-2 路径C 同名重建）"
    )
    ctx["recreatedIndicatorPublicId"] = str(recreated["publicId"])
    report.check(
        "路径C 同名重建指标返回 201 且 publicId 为新的",
        str(recreated["publicId"]) != indicator_id and recreated.get("status") == "ACTIVE",
        f"old={indicator_id} new={recreated.get('publicId')} status={recreated.get('status')}",
    )

    common.wait_until(k8_open + common.BAR + timedelta(seconds=2), "K8 收盘 + 2s（路径C 复位）")
    common.ingest(ingest_client, report, "路径C 重建后投递 K8（open B0+35m, close 65 复位）",
                  [common.make_candle(symbol, k8_open, 65)], expect_changed=1, expect_unchanged=0)
    common.poll_until(
        "runner 进度行 last_id = K8 开盘 epoch",
        runner_processed(instrument_id, k8_open), 40,
    )
    strat_c2 = common.db_strategy_state(strategy_id)
    report.check(
        "路径C K8 成功处理后 error_count 回 0、last_error 清空",
        strat_c2.get("errorCount") == "0" and not strat_c2.get("lastError")
        and strat_c2.get("status") == "ACTIVE",
        f"strategy={common.body_text(strat_c2, 250)}",
    )
    snap_c2 = common.snapshot(api, task_id)
    report.check(
        "路径C K8 复位无新增信号/订单",
        snap_c2["signals"]["total"] == prior_orders and not common.signal_bars(snap_c2, k8_open)
        and snap_c2["orders"]["total"] == prior_orders,
        f"signals={snap_c2['signals']['total']} k8={len(common.signal_bars(snap_c2, k8_open))}",
    )

    common.wait_until(k9_open + common.BAR + timedelta(seconds=2), "K9 收盘 + 2s（路径C 触发）")
    common.ingest(ingest_client, report, "路径C 投递 K9（open B0+40m, close 126 触发）",
                  [common.make_candle(symbol, k9_open, 126)], expect_changed=1, expect_unchanged=0)
    final_orders = prior_orders + 1
    snap_c3 = common.poll_orders_filled(api, task_id, final_orders, timeout_sec=120)
    k9_signals = common.signal_bars(snap_c3, k9_open)
    report.require(
        f"路径C 重建后 K9 恰好 1 张新 FILLED（orders={final_orders} fills={final_orders} plans={final_orders} signals={final_orders}）",
        len(k9_signals) == 1 and k9_signals[0].get("side") == "BUY"
        and snap_c3["signals"]["total"] == final_orders and snap_c3["plans"]["total"] == final_orders
        and snap_c3["orders"]["total"] == final_orders and snap_c3["fills"]["total"] == final_orders,
        f"signals={snap_c3['signals']['total']} plans={snap_c3['plans']['total']} "
        f"orders={snap_c3['orders']['total']} fills={snap_c3['fills']['total']}",
    )
    common.capture_state(api, ctx, "pathC-k9-fill")
    accounting_c = common.verify_accounting(
        report, "路径C 恢复后", api, ctx,
        expected_orders=final_orders, expected_plans=final_orders, expected_signals=final_orders,
    )
    ctx["accountingPathC"] = accounting_c


def scope_trim(value: Any) -> str:
    text = str(value or "")
    return text if len(text) <= 400 else text[:400] + "…"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="r13-2-indicator-ref.py", description="R13-2 指标引用失效探测")
    parser.add_argument("--plan", action="store_true", help="只打印场景步骤与时间表，不发请求")
    parser.add_argument("--with-delete", action="store_true", help="附加运行路径 C（删除指标并同名重建）")
    parser.add_argument("--out-dir", default=str(HERE), help="证据 JSON 输出目录")
    args = parser.parse_args(argv)
    if args.plan:
        print_plan()
        return 0

    report = common.ProbeReport()
    ctx: dict[str, Any] = {"stages": [], "uiCapture": {}}
    fatal: str | None = None
    try:
        run(report, ctx, args.with_delete)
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
                    ctx["api"], report, "R13-2 finally", ctx["tradeTaskPublicId"]
                )
                ctx["cleanup"] = {"enabled": cleanup.get("enabled"), "status": cleanup.get("status")}
            except Exception as exc:  # noqa: BLE001
                report.check("R13-2 finally 关闭交易", False, f"{type(exc).__name__}: {exc}"[:300])
        else:
            common.say("[note] R13-2 无已创建交易需要关闭")

    summary = {k: v for k, v in ctx.items() if k != "api"}
    return common.finish("r13-2-indicator-ref", report, summary, Path(args.out_dir), fatal)


if __name__ == "__main__":
    raise SystemExit(main())
