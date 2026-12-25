#!/usr/bin/env bash
# =============================================================================
# R19 主会话：把 PAPER 验收隔离栈的 Java 临时单元从第 18 轮构建切到第 19 轮构建
#
# 用法：bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/019/evidence/r19-1-main-stack-switch.sh \
#          preflight|switch|restart|verify|all
#
# 本轮没有改 Python，执行引擎与策略 runner 不需要换：r18-runner / r18-engine 保持运行，只切换 Java：
#   r18-java（第 18 轮 jar）  ->  r19-java（第 19 轮 jar）
# restart 只重启 r19-java 这一个临时单元（用于「静默窗口内重启后同键只累加」的验证）。
# 绝不触碰：tradepulse-*.service 常驻服务、PG 容器、Python Runtime（18091）、仓库内的 jar、仓库工作区。
# 第 19 轮 jar 由主会话在仓库外构建并校验（r19-1-main-stack-build.txt），本脚本不构建任何东西。
# 单元的环境与工作目录沿用第 18 轮切换时保存的 r18-java 环境（/tmp/pir-r18/switch/java.{env,wd}），只换 jar 路径与日志文件。
# 输出里的口令 / 密钥 / token 一律遮盖。
# =============================================================================
set -euo pipefail

REPO=/root/workspace/projects/trade-pulse
RUN=/tmp/tradepulse-paper-e2e
JAR=/root/.cache/pir-acceptance/r19/deploy/tradepulse-bootstrap-r19.jar
JAR_SHA="${R19_JAR_SHA:-}"
SRC_STATE=/tmp/pir-r18/switch
STATE=/tmp/pir-r19/switch
OLD=r18-java
NEW=r19-java
LOG="$RUN/r19-java.log"
PG_CONTAINER=tradepulse-paper-e2e-pg
RESIDENT=(tradepulse-bootstrap tradepulse-execution-engine tradepulse-strategy-runner tradepulse-python tradepulse-web-merged)

say() { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
die() { printf '[FATAL] %s\n' "$*" >&2; exit 1; }
mask() { sed -E 's/((PASSWORD|SECRET|TOKEN|KEY)[A-Z_]*=)[^ "]*/\1<hidden>/g; s/(password=)[^ "]*/\1<hidden>/g'; }
starttime() { sed -E 's/^[0-9]+ \(.*\) //' "/proc/$1/stat" 2>/dev/null | awk '{print $20}'; }
mainpid() { systemctl show -p MainPID --value "$1.service" 2>/dev/null || true; }
active() { systemctl show -p ActiveState --value "$1.service" 2>/dev/null || true; }
fragment() { systemctl show -p FragmentPath --value "$1.service" 2>/dev/null || true; }
listening() { ss -ltn 2>/dev/null | awk 'NR>1{print $4}' | grep -qE "[:.]$1\$"; }
http_matches() { curl -fsS --max-time 3 "$1" 2>/dev/null | grep -q "$2"; }
resident_snapshot() {
  local s pid
  for s in "${RESIDENT[@]}"; do
    pid="$(mainpid "$s")"
    printf '%s pid=%s starttime=%s\n' "$s" "$pid" "$(starttime "$pid")"
  done
}
own_set() {
  # 与 scripts/e2e/paper_lifecycle_env.sh 的 ownership_set 同一写法（原子替换，单行 key=value）
  local key="$1" value="$2" tmp
  (
    umask 077
    [ -f "$RUN/ownership.env" ] || : >"$RUN/ownership.env"
    tmp="$(mktemp "$RUN/ownership.env.XXXXXX")"
    grep -v "^${key}=" "$RUN/ownership.env" >"$tmp" 2>/dev/null || true
    printf '%s=%s\n' "$key" "$value" >>"$tmp"
    mv "$tmp" "$RUN/ownership.env"
  )
}
launch_java() {
  local wd pid shown
  wd="$(cat "$SRC_STATE/java.wd")"
  python3 - "$SRC_STATE/java.env" "$JAR" "$LOG" "$wd" "$NEW" "${R19_EXTRA_JAVA_ENV:-}" <<'PY'
import os, shlex, subprocess, sys
env_file, jar, log, wd, unit, extra = sys.argv[1:7]
entries = shlex.split(open(env_file).read().strip())
if extra:
    entries += extra.split()
for e in entries:
    if "=" not in e:
        raise SystemExit(f"[FATAL] bad environment entry: {e.split('=', 1)[0]}")
open(log, "w").close()
argv = ["systemd-run", f"--unit={unit}", "--collect", f"--working-directory={wd}", "-p", "Type=exec"]
for e in entries:
    argv += ["-E", e]
argv += ["/bin/bash", "-c",
         f"exec /usr/bin/java -jar '{jar}' --tradepulse.python-runtime.base-url='http://127.0.0.1:18091' >> '{log}' 2>&1"]
subprocess.run(argv, check=True, stdout=subprocess.DEVNULL)
print(f"started {unit}: working_directory={wd} environment_keys={[e.split('=', 1)[0] for e in entries]} log={log}")
PY
  pid="$(mainpid "$NEW")"
  [ -n "$pid" ] && [ "$pid" != 0 ] || die "$NEW 没有取得 MainPID"
  echo "$NEW: ActiveState=$(active "$NEW") MainPID=$pid starttime=$(starttime "$pid")"
}
stop_new() {
  local i
  if [ "$(active "$NEW")" = active ]; then
    [ "$(fragment "$NEW")" = "/run/systemd/transient/$NEW.service" ] || die "$NEW 不是预期的临时单元，拒绝停止"
    systemctl stop "$NEW.service"
    for i in $(seq 1 30); do [ "$(active "$NEW")" != active ] && break; sleep 1; done
  fi
}
sync_pids() {
  local pid
  pid="$(mainpid "$NEW")"
  echo "$pid" >"$RUN/java.pid"
  own_set java_pid "$pid"
  own_set java_starttime "$(starttime "$pid")"
  own_set java_cmd "$JAR"
  echo "同步后：java.pid=$pid（ownership.env 的 java_pid / java_starttime / java_cmd 同步为第 19 轮 Java）"
}
wait_healthy() {
  local i
  for i in $(seq 1 180); do http_matches http://127.0.0.1:18080/actuator/health '"status":"UP"' && break; sleep 1; done
  http_matches http://127.0.0.1:18080/actuator/health '"status":"UP"' || die "$NEW 180 秒内未就绪"
  echo "health 18080: UP (after ${i}s)"
}

cmd_preflight() {
  local sha fp
  say "== preflight（只读）=="
  echo "HEAD=$(git -C "$REPO" rev-parse HEAD) branch=$(git -C "$REPO" rev-parse --abbrev-ref HEAD)"
  fp="$(fragment "$OLD")"
  [ "$fp" = "/run/systemd/transient/$OLD.service" ] || die "$OLD 不是预期的临时单元（FragmentPath=$fp），不继续"
  [ "$(active "$OLD")" = active ] || die "$OLD 当前不是 active（$(active "$OLD")）"
  echo "$OLD: FragmentPath=$fp MainPID=$(mainpid "$OLD") jar=$(tr '\0' '\n' <"/proc/$(mainpid "$OLD")/cmdline" | grep -E '\.jar$' | head -n 1)"
  [ "$(active "$NEW")" != active ] || die "$NEW 已经在运行，不重复切换"
  [ -f "$SRC_STATE/java.env" ] && [ -f "$SRC_STATE/java.wd" ] || die "找不到第 18 轮保存的 Java 环境 / 工作目录（$SRC_STATE/java.{env,wd}）"
  echo "-- 常驻服务基线（切换前后必须完全一致）--"
  resident_snapshot | tee "$STATE/resident-before.txt"
  echo "-- 端口与健康 --"
  for p in 18080 18091 55432; do listening "$p" && echo "port $p: listening" || die "端口 $p 未监听"; done
  http_matches http://127.0.0.1:18080/actuator/health '"status":"UP"' && echo "health 18080: UP" || die "切换前 18080 健康检查不是 UP"
  http_matches http://127.0.0.1:18091/health '"status":"UP"' && echo "health 18091: UP" || die "切换前 18091 健康检查不是 UP"
  echo "-- 第 19 轮 jar --"
  [ -f "$JAR" ] || die "jar 不存在：$JAR"
  sha="$(sha256sum "$JAR" | cut -c1-64)"
  echo "jar=$JAR sha256=$sha"
  if [ -n "$JAR_SHA" ]; then
    [ "$sha" = "$JAR_SHA" ] || die "jar 的 SHA-256 与构建记录不一致"
    echo "jar 的 SHA-256 与构建记录一致"
  else
    echo "（未提供 R19_JAR_SHA，跳过与构建记录的比对；上面是实际值）"
  fi
  echo "-- 仓库内常驻 jar（不得被改动）--"
  ls -la --time-style=full-iso "$REPO/tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar" | sed -E 's/  +/ /g'
  sha256sum "$REPO/tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar" | cut -c1-64 | sed 's/^/sha256 /'
  echo "PREFLIGHT_OK=1"
}

cmd_switch() {
  say "== switch（r18-java -> r19-java；runner / engine 不动）=="
  [ -f "$STATE/resident-before.txt" ] || die "找不到常驻服务基线（先运行 preflight）"
  mkdir -p -m 700 "$STATE"
  cp -p "$SRC_STATE/java.env" "$STATE/java.env"; cp -p "$SRC_STATE/java.wd" "$STATE/java.wd"; chmod 600 "$STATE/java.env"
  [ "$(fragment "$OLD")" = "/run/systemd/transient/$OLD.service" ] || die "$OLD 不是预期的临时单元，拒绝停止"
  echo "停止 $OLD（MainPID=$(mainpid "$OLD")）"
  systemctl stop "$OLD.service"
  for i in $(seq 1 30); do [ "$(active "$OLD")" != active ] && break; sleep 1; done
  [ "$(active "$OLD")" != active ] || die "$OLD 未停止"
  launch_java
  wait_healthy
  sync_pids
  resident_snapshot >"$STATE/resident-after.txt"
  cmp -s "$STATE/resident-before.txt" "$STATE/resident-after.txt" && echo "常驻服务在切换前后完全一致" || { diff "$STATE/resident-before.txt" "$STATE/resident-after.txt" || true; die "常驻服务发生变化"; }
  echo "SWITCH_OK=1"
}

cmd_restart() {
  say "== restart（仅重启 $NEW，用于静默窗口内重启验证）=="
  local attempts=1
  [ -f "$STATE/resident-before.txt" ] || die "找不到常驻服务基线（先运行 preflight）"
  [ -f "$STATE/java.env" ] || die "找不到 $STATE/java.env（先运行 switch）"
  resident_snapshot >"$STATE/resident-mid.txt"
  cmp -s "$STATE/resident-before.txt" "$STATE/resident-mid.txt" || { diff "$STATE/resident-before.txt" "$STATE/resident-mid.txt" || true; die "常驻服务发生变化"; }
  stop_new
  if [ -f "$LOG" ]; then
    while [ -f "$RUN/r19-java.attempt-$attempts.log" ]; do attempts=$((attempts + 1)); done
    mv "$LOG" "$RUN/r19-java.attempt-$attempts.log"
    echo "上一次的启动日志另存为 r19-java.attempt-$attempts.log（$(wc -l <"$RUN/r19-java.attempt-$attempts.log") 行）"
  fi
  launch_java
  wait_healthy
  sync_pids
  resident_snapshot >"$STATE/resident-mid.txt"
  cmp -s "$STATE/resident-before.txt" "$STATE/resident-mid.txt" && echo "常驻服务在重启前后保持不变" || { diff "$STATE/resident-before.txt" "$STATE/resident-mid.txt" || true; die "常驻服务发生变化"; }
  echo "RESTART_OK=1"
}

cmd_verify() {
  local pid
  say "== verify =="
  wait_healthy
  http_matches http://127.0.0.1:18091/health '"status":"UP"' && echo "health 18091: UP" || die "Python Runtime 18091 不健康"
  pid="$(mainpid "$NEW")"
  [ "$(active "$NEW")" = active ] || die "$NEW 不是 active"
  [ "$(active "$OLD")" != active ] || die "$OLD 仍在运行"
  echo "-- 运行中的 Java 单元 --"
  echo "$NEW: MainPID=$pid starttime=$(starttime "$pid") started_utc=$(date -u -d "@$(stat -c %Y "/proc/$pid")" '+%Y-%m-%dT%H:%M:%SZ') cwd=$(readlink "/proc/$pid/cwd")"
  tr '\0' '\n' <"/proc/$pid/cmdline" | head -n 4
  echo "running_jar_sha256=$(sha256sum "$JAR" | cut -c1-64) jar=$JAR"
  echo "-- $NEW 日志：Flyway 与启动行（本轮无新迁移，预期不执行任何迁移）--"
  grep -E "DbValidate|DbMigrate|Migrating schema|Current version|Successfully|Started TradePulseApplication" "$LOG" | mask | sed -E 's/^.*(INFO|WARN|ERROR) +[0-9]+ --- /[\1] /' | cut -c1-200
  if grep -q "Migrating schema" "$LOG"; then die "$NEW 执行了迁移（预期没有待执行迁移）"; fi
  grep -q "Started TradePulseApplication" "$LOG" || die "$NEW 日志里没有启动完成行"
  echo "-- 只读 SQL：迁移历史（无失败、无待执行；隔离库 V63 为乱序补装）--"
  docker exec -i "$PG_CONTAINER" psql -U tradepulse -d tradepulse_e2e -X -q -tA -F '=' -v ON_ERROR_STOP=1 <<'SQL'
BEGIN READ ONLY;
SELECT 'flyway_failed', count(*) FROM flyway_schema_history WHERE NOT success;
SELECT 'flyway_v63_success', count(*) FROM flyway_schema_history WHERE version = '63' AND success;
SELECT 'flyway_v66_success', count(*) FROM flyway_schema_history WHERE version = '66' AND success;
SELECT 'flyway_max_version', max(version::int) FROM flyway_schema_history WHERE version IS NOT NULL;
ROLLBACK;
SQL
  echo "-- 临时单元 --"
  systemctl list-units --all 'r18-*' 'r19-*' --no-legend | cut -c1-150 || true
  echo "-- 常驻服务对照 --"
  resident_snapshot | tee "$STATE/resident-after.txt"
  cmp -s "$STATE/resident-before.txt" "$STATE/resident-after.txt" && echo "常驻服务在切换前后完全一致" || { diff "$STATE/resident-before.txt" "$STATE/resident-after.txt" || true; die "常驻服务发生变化"; }
  echo "VERIFY_OK=1"
}

MODE="${1:-all}"
mkdir -p -m 700 "$STATE"
case "$MODE" in
  preflight) cmd_preflight ;;
  switch) cmd_switch ;;
  restart) cmd_restart ;;
  verify) cmd_verify ;;
  all) cmd_preflight; cmd_switch; cmd_verify ;;
  *) echo "unknown mode: $MODE" >&2; exit 2 ;;
esac
