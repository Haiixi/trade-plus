#!/usr/bin/env bash
# =============================================================================
# R19 主会话：S8 真实链路探测编排（在隔离栈上按顺序执行，任何一步不符合预期即停止并保留现场）
#
# 用法：bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/019/evidence/r19-1-main-s8-run.sh
#       S8_RESUME=1 时跳过 baseline / seed（种子已提交），复核种子后从对照步骤继续
#
# 顺序：
#   1 baseline   只读取基线（持仓 107 的标签原值、账户 204 的遗留数据）
#   2 seed       单事务写入种子（详见 r19-1-main-s8-probe.sh 头注释）
#   3 等待 165 秒（第 18 轮构建：标签对账 60 秒 / 持仓监控 30 秒 各至少跑 2 轮）
#   4 assert-control   第 18 轮构建上缺陷应原样复现：错标不动、第 201 行之后不被处理、两个持仓合并成一条事件
#   5 切换 Java：r18-java -> r19-java（preflight / switch / verify），runner 与 engine 不动
#   6 等待 130 秒（调度器在启动时即跑第一轮，之后再跑 2 轮以上，顺带观察幂等）
#   7 assert-fixed     第 19 轮构建：错标原地重算（同 id）、第 201 行之后被处理、两个持仓两条独立事件
#   8 重启 r19-java（距首次发布仍在 300 秒静默窗口内），等待 80 秒
#   9 assert-aggregated  同键只累加（1 -> 2），不新增行；随后 verify 栈状态
#  10 cleanup    只删除种子行；alert_events 作为证据保留
# 断言失败时：第 4 / 7 / 9 步失败不清理（保留种子供排查）；切换失败立即停止。
# 本脚本不含 Maven / npm 等重型命令；不触碰常驻服务。
# =============================================================================
set -uo pipefail

REPO=/root/workspace/projects/trade-pulse
E="$REPO/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/019/evidence"
PROBE="$E/r19-1-main-s8-probe.sh"
SWITCH="$E/r19-1-main-stack-switch.sh"
JAR_SHA=90ac1f3f94157e295be795a8bc68479b7c3bba9371ccd888f270c94701443815
OUT_SUMMARY=/tmp/pir-r19/s8-run-summary.txt

say() { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }

# run <evidence-name> <how> <cmd...>：执行并把输出（头 + 正文 + 退出码）写入 evidence
run() {
  local name="$1" how="$2"; shift 2
  local raw="/tmp/pir-r19/s8-$name.raw" rc
  say "== $name =="
  "$@" >"$raw" 2>&1
  rc=$?
  {
    echo "生成方式：$how（主会话编排脚本 r19-1-main-s8-run.sh，$(date -u +%Y-%m-%dT%H:%M:%SZ) 落盘）"
    cat "$raw"
    echo "EXIT=$rc"
  } >"$E/r19-1-main-$name.txt"
  grep -E '^(PASS|FAIL|S8_[A-Z_]+=|[A-Z_]+_OK=1|java_unit=|before:|after:)' "$raw" | cut -c1-220
  return $rc
}

: >"$OUT_SUMMARY"
note() { echo "$*" | tee -a "$OUT_SUMMARY"; }

if [ "${S8_RESUME:-0}" = 1 ]; then
  # 续跑：种子已经提交（seed.env 存在），跳过 baseline / seed，只读复核种子后从对照步骤继续
  say "S8_RESUME=1：跳过 baseline / seed，复核已提交的种子"
  run s8-seed-verify "bash r19-1-main-s8-probe.sh seed-verify（种子已由首次编排提交，本步只读复核）" bash "$PROBE" seed-verify \
    || { note "ABORT: 已提交的种子复核失败；需人工检查后 cleanup"; exit 11; }
else
  rm -f /tmp/pir-r19/s8/baseline.env
  run s8-baseline "bash r19-1-main-s8-probe.sh baseline" bash "$PROBE" baseline \
    || { note "ABORT: baseline 断言失败，未写种子"; exit 10; }
  run s8-seed "bash r19-1-main-s8-probe.sh seed（提交）" bash "$PROBE" seed \
    || { note "ABORT: seed 校验失败，种子已提交但未切换构建；需人工检查后 cleanup"; exit 11; }
fi

if [ "${S8_RESUME:-0}" = 1 ]; then
  say "续跑：种子已提交数分钟，再等 20 秒后取对照"
  sleep 20
else
  say "等待 165 秒，让第 18 轮构建的调度器各跑至少 2 轮"
  sleep 165
fi
run s8-control "种子写入 165 秒后，第 18 轮构建（r18-java）仍在运行时 bash r19-1-main-s8-probe.sh assert-control" bash "$PROBE" assert-control \
  || { note "ABORT: 对照断言失败（第 18 轮构建上的缺陷没有按预期复现），未切换构建；种子保留供排查"; exit 12; }

run stack-switch "R19_JAR_SHA=$JAR_SHA bash r19-1-main-stack-switch.sh all（preflight + switch + verify）" env "R19_JAR_SHA=$JAR_SHA" bash "$SWITCH" all \
  || { note "ABORT: 切换 Java 失败，隔离栈可能处于中间状态；种子保留"; exit 13; }

say "等待 130 秒，让第 19 轮构建的调度器启动即跑一轮之后再跑 2 轮以上"
sleep 130
run s8-fixed "切换到第 19 轮构建 130 秒后 bash r19-1-main-s8-probe.sh assert-fixed" bash "$PROBE" assert-fixed \
  || { note "ABORT: 修复断言失败，未做重启验证；种子保留供排查"; exit 14; }

run stack-restart "bash r19-1-main-stack-switch.sh restart（静默窗口内重启 r19-java）" bash "$SWITCH" restart \
  || { note "ABORT: 重启 r19-java 失败；种子保留"; exit 15; }

say "等待 80 秒，让重启后的持仓监控发布同一批键"
sleep 80
run s8-aggregated "重启 80 秒后 bash r19-1-main-s8-probe.sh assert-aggregated" bash "$PROBE" assert-aggregated \
  || { note "ABORT: 静默窗口聚合断言失败；种子保留供排查"; exit 16; }

run stack-verify "重启后 bash r19-1-main-stack-switch.sh verify" bash "$SWITCH" verify \
  || { note "ABORT: 重启后的栈校验失败；种子保留"; exit 17; }

run s8-cleanup "bash r19-1-main-s8-probe.sh cleanup" bash "$PROBE" cleanup \
  || { note " cleanup 有断言失败，需人工核对残留"; exit 18; }

say "S8 全部步骤完成"
echo "-- 汇总 --"
grep -hE '^S8_[A-Z_]+=' "$E"/r19-1-main-s8-*.txt | sort -u
note "S8_DONE"
exit 0
