#!/usr/bin/env bash
# =============================================================================
# R19 主会话：Java 测试取证包装（一次只跑一个 Maven；输出脱敏后写入本轮 evidence）
#
# 用法：bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/019/evidence/r19-1-main-run-java.sh \
#          <evidence-name> <-Dtest 的取值，ALL 表示全量> [说明]
# 产物：iterations/019/evidence/<evidence-name>.txt（头：UTC 开始时间、HEAD、被测主源码字节 SHA-256、命令；
#       体：Maven 完整输出，已脱敏；尾：结束时间、退出码、运行后主源码 SHA-256）
# 原始日志留在 /tmp/pir-r19/<evidence-name>.log。不在仓库里执行 clean / package / install，不调整堆上限。
# 脱敏：接口密钥 / 口令 / 令牌 / 测试账号邮箱一律替换为占位符；提交前另做一轮残留扫描。
# =============================================================================
set -uo pipefail

REPO=/root/workspace/projects/trade-pulse
EV="$REPO/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/019/evidence"
NAME="${1:?evidence name}"
TESTS="${2:?tests}"
NOTE="${3:-}"
LOG="/tmp/pir-r19/$NAME.log"
OUT="$EV/$NAME.txt"
MAIN_SOURCES=(
  tradepulse-bootstrap/src/main/java/com/tradepulse/paper/repo/PositionRepository.java
  tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionTagReconciler.java
  tradepulse-bootstrap/src/main/java/com/tradepulse/position/service/PositionRiskMonitor.java
)

sha_line() {
  local f
  for f in "${MAIN_SOURCES[@]}"; do printf '%s  %s\n' "$(sha256sum "$REPO/$f" | cut -c1-64)" "${f##*/}"; done
}

redact() {
  sed -E \
    -e 's/("apiSecret"[[:space:]]*:[[:space:]]*")[^"]*(")/\1<REDACTED_TEST_SECRET>\2/g' \
    -e 's/("apiKey"[[:space:]]*:[[:space:]]*")[^"]*(")/\1<REDACTED_TEST_SECRET>\2/g' \
    -e 's/("password"[[:space:]]*:[[:space:]]*")[^"]*(")/\1<REDACTED_TEST_SECRET>\2/g' \
    -e 's/("accessToken"[[:space:]]*:[[:space:]]*")[^"]*(")/\1<REDACTED_TEST_SECRET>\2/g' \
    -e 's/("refreshToken"[[:space:]]*:[[:space:]]*")[^"]*(")/\1<REDACTED_TEST_SECRET>\2/g' \
    -e 's/(password=)[^ &"]*/\1<REDACTED_TEST_SECRET>/g' \
    -e 's/(Bearer )[A-Za-z0-9._~-]{8,}/\1<REDACTED_TEST_SECRET>/g' \
    -e 's/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/<REDACTED_EMAIL>/g'
}

mkdir -p /tmp/pir-r19
cd "$REPO"
START_UTC="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
# TESTS=ALL 表示不带 -Dtest 的全量
if [ "$TESTS" = ALL ]; then CMD="mvn -o -B -pl tradepulse-bootstrap test"; MVN_ARGS=(); else CMD="mvn -o -B -pl tradepulse-bootstrap -Dtest=$TESTS test"; MVN_ARGS=(-Dtest="$TESTS"); fi
{
  echo "R19 main-session verification run"
  echo "title: $NAME${NOTE:+ — $NOTE}"
  echo "started_utc: $START_UTC"
  echo "HEAD: $(git rev-parse HEAD)（working tree = HEAD + 第 19 轮未提交改动）"
  echo "command: $CMD"
  echo "-- 被测主源码字节 SHA-256（运行前）--"
  sha_line
  echo "-- Maven 输出（完整，已脱敏）--"
} >"$OUT" 2>&1
mvn -o -B -pl tradepulse-bootstrap "${MVN_ARGS[@]}" test >"$LOG" 2>&1
MVN_EXIT=$?
{
  echo "-- 结果 --"
  grep -E "Tests run:|BUILD (SUCCESS|FAILURE)|Total time|Finished at" "$LOG" | tail -n 12
  echo "MVN_EXIT=$MVN_EXIT"
  echo "finished_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "-- 被测主源码字节 SHA-256（运行后）--"
  sha_line
} >>"$OUT"
# 把 Maven 输出插到「结果」之前：重排为 头 + 体 + 尾
TMP="$(mktemp)"
{
  sed -n '1,/-- Maven 输出（完整，已脱敏）--/p' "$OUT"
  redact <"$LOG"
  sed -n '/^-- 结果 --$/,$p' "$OUT"
} >"$TMP"
mv "$TMP" "$OUT"
tail -n 18 "$OUT" | cut -c1-200
exit "$MVN_EXIT"
