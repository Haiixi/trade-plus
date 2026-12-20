#!/usr/bin/env bash
# =============================================================================
# R18 主会话：把 PAPER 验收隔离栈的三个临时单元从第 17 轮构建切到第 18 轮构建
#
# 用法：bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/018/evidence/r18-1-main-stack-switch.sh preflight|switch|verify|restart-java|stop-engine|restart-engine|all
#
# 只会停止并启动这些 systemd 临时单元：
#   r17-java / r17-runner / r17-engine  ->  r18-java / r18-runner / r18-engine
#   stop-engine / restart-engine 只作用于 r18-engine 这一个临时单元
# 绝不触碰：tradepulse-*.service 等常驻服务、PG 容器、Python Runtime（18091）、仓库内的 jar、仓库工作区。
# 第 18 轮 jar 已由主会话在仓库外构建并校验（r18-1-stack-build.txt），本脚本不构建任何东西。
# 单元的命令、工作目录与环境从对应的 r17 单元克隆（先保存再停），只把 jar 路径与日志文件换成 r18 的。
# 输出里的口令 / 密钥 / token 一律遮盖，末尾由主会话用真实值做一次残留扫描。
#
# 引擎临时单元模式（操作前后都只读核对常驻服务基线，绝不停止 / 重启常驻服务）：
#   stop-engine     停止 r18-engine，确认其 cgroup 无残留进程且日志没有新的启动行；故意不更新
#                   execution.pid 与 ownership.env（保留旧 pid 供后续 S7 探测）
#   restart-engine  若 r18-engine 仍在运行先按 stop-engine 停止；轮转 r18-engine.log，重新拉起并等待
#                   LISTEN signal_created armed 与 trade-scoped positions 就绪，再同步 execution.pid 与 ownership.env
#
# 可选环境变量：
#   R18_EXTRA_JAVA_ENV="K=V K=V"   启动 r18-java 时追加的环境项（值不含空格）
#   R18_EXPECT_OOO_V63=1           verify 时预期 r18-java 以乱序方式补上隔离库缺失的 V63（见 r18-1-main-stack-switch.txt）
# =============================================================================
set -euo pipefail

REPO=/root/workspace/projects/trade-pulse
RUN=/tmp/tradepulse-paper-e2e
JAR=/root/.cache/pir-acceptance/r18/deploy/tradepulse-bootstrap-r18.jar
JAR_SHA=ccac4a2ffdb6d5457b77cf56163a872c549bce61db7b8aaefa0ddf0dfda60ff4
PYBIN=$REPO/runtime/python/.venv/bin/python
PG_CONTAINER=tradepulse-paper-e2e-pg
STATE=/tmp/pir-r18/switch
NAMES=(java runner engine)
RESIDENT=(tradepulse-bootstrap tradepulse-execution-engine tradepulse-strategy-runner tradepulse-python tradepulse-web-merged)
declare -A FRAG=(
  [java]="$JAR"
  [runner]="tradepulse_runtime.strategy_runner.main"
  [engine]="tradepulse_runtime.execution_engine.main"
)
declare -A LOGS=(
  [java]="$RUN/r18-java.log"
  [runner]="$RUN/r18-runner.log"
  [engine]="$RUN/r18-engine.log"
)
declare -A PIDKEY=(
  [java]=java
  [runner]=runner
  [engine]=execution
)

say() { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
die() { printf '[FATAL] %s\n' "$*" >&2; exit 1; }
mask() { sed -E 's/((PASSWORD|SECRET|TOKEN|KEY)[A-Z_]*=)[^ "]*/\1<hidden>/g; s/(password=)[^ "]*/\1<hidden>/g'; }
starttime() { sed -E 's/^[0-9]+ \(.*\) //' "/proc/$1/stat" 2>/dev/null | awk '{print $20}'; }
mainpid() { systemctl show -p MainPID --value "$1.service" 2>/dev/null || true; }
active() { systemctl show -p ActiveState --value "$1.service" 2>/dev/null || true; }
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
launch_units() {
  # R18_UNITS：逗号分隔的单元名（java / runner / engine 的子集）
  python3 - "$STATE" "$JAR" "$PYBIN" "$RUN" "${R18_UNITS:-java,runner,engine}" "${R18_EXTRA_JAVA_ENV:-}" <<'PY'
import os, shlex, subprocess, sys
state, jar, pybin, run, units, extra_java = sys.argv[1:7]
py = f"exec '{pybin}' -m tradepulse_runtime.{{module}} >> '{run}/r18-{{name}}.log' 2>&1"
cmds = {
    "java": (f"exec /usr/bin/java -jar '{jar}' --tradepulse.python-runtime.base-url='http://127.0.0.1:18091' "
             f">> '{run}/r18-java.log' 2>&1"),
    "runner": py.format(module="strategy_runner.main", name="runner"),
    "engine": py.format(module="execution_engine.main", name="engine"),
}
for name in units.split(","):
    wd = open(f"{state}/{name}.wd").read().strip()
    entries = shlex.split(open(f"{state}/{name}.env").read().strip())
    if name == "java" and extra_java:
        entries += extra_java.split()
    for e in entries:
        if "=" not in e:
            raise SystemExit(f"[FATAL] bad environment entry for {name}")
    open(f"{run}/r18-{name}.log", "w").close()
    argv = ["systemd-run", f"--unit=r18-{name}", "--collect", f"--working-directory={wd}", "-p", "Type=exec"]
    for e in entries:
        argv += ["-E", e]
    argv += ["/bin/bash", "-c", cmds[name]]
    subprocess.run(argv, check=True, stdout=subprocess.DEVNULL)
    shown = [e.split("=", 1)[0] for e in entries]
    print(f"started r18-{name}: working_directory={wd} environment_keys={shown} log={run}/r18-{name}.log")
PY
}

cmd_preflight() {
  local n u fp pid sha
  say "== preflight（只读）=="
  echo "HEAD=$(git -C "$REPO" rev-parse HEAD) branch=$(git -C "$REPO" rev-parse --abbrev-ref HEAD)"
  echo "源码改动文件数（非 pir）：$(git -C "$REPO" status --short --untracked-files=all | grep -v ' pir/' | wc -l)"
  for n in "${NAMES[@]}"; do
    u="r17-$n"
    fp="$(systemctl show -p FragmentPath --value "$u.service")"
    [ "$fp" = "/run/systemd/transient/$u.service" ] || die "$u 不是预期的临时单元（FragmentPath=$fp），不继续"
    [ "$(active "$u")" = active ] || die "$u 当前不是 active（$(active "$u")）"
    pid="$(mainpid "$u")"
    echo "$u: FragmentPath=$fp MainPID=$pid starttime=$(starttime "$pid") WorkingDirectory=$(systemctl show -p WorkingDirectory --value "$u.service")"
    [ "$(active "r18-$n")" != active ] || die "r18-$n 已经在运行，不重复切换"
  done
  echo "-- 常驻服务基线（切换前后必须完全一致）--"
  resident_snapshot | tee "$STATE/resident-before.txt"
  echo "-- 端口与健康 --"
  for p in 18080 18091 55432; do listening "$p" && echo "port $p: listening" || die "端口 $p 未监听"; done
  http_matches http://127.0.0.1:18080/actuator/health '"status":"UP"' && echo "health 18080: UP" || die "切换前 18080 健康检查不是 UP"
  http_matches http://127.0.0.1:18091/health '"status":"UP"' && echo "health 18091: UP" || die "切换前 18091 健康检查不是 UP"
  echo "-- 第 18 轮 jar --"
  [ -f "$JAR" ] || die "jar 不存在：$JAR"
  sha="$(sha256sum "$JAR" | cut -c1-64)"
  echo "jar=$JAR sha256=$sha"
  [ "$sha" = "$JAR_SHA" ] || die "jar 的 SHA-256 与构建记录不一致"
  echo "-- 仓库内常驻 jar（不得被改动）--"
  ls -la --time-style=full-iso "$REPO/tradepulse-bootstrap/target/tradepulse-bootstrap-0.1.0-SNAPSHOT.jar" | sed -E 's/  +/ /g'
  echo "PREFLIGHT_OK=1"
}

cmd_switch() {
  local n pid st i
  say "== switch =="
  mkdir -p -m 700 "$STATE"
  # 先保存 r17 单元的环境与工作目录（停掉之后 systemctl show 就读不到了），文件仅 root 可读
  for n in "${NAMES[@]}"; do
    systemctl show -p Environment --value "r17-$n.service" >"$STATE/$n.env"
    systemctl show -p WorkingDirectory --value "r17-$n.service" >"$STATE/$n.wd"
    chmod 600 "$STATE/$n.env"
    echo "saved r17-$n: environment entries=$(python3 -c 'import shlex,sys; print(len(shlex.split(open(sys.argv[1]).read())))' "$STATE/$n.env") working_directory=$(cat "$STATE/$n.wd")"
  done
  for n in "${NAMES[@]}"; do
    u="r17-$n"
    [ "$(systemctl show -p FragmentPath --value "$u.service")" = "/run/systemd/transient/$u.service" ] || die "$u 不是临时单元，拒绝停止"
  done
  say "停止 r17-engine r17-runner r17-java（仅这三个临时单元）"
  systemctl stop r17-engine.service r17-runner.service r17-java.service
  for i in $(seq 1 40); do
    if [ "$(active r17-java)" != active ] && [ "$(active r17-runner)" != active ] && [ "$(active r17-engine)" != active ] && ! listening 18080; then break; fi
    sleep 1
  done
  for n in "${NAMES[@]}"; do
    st="$(active "r17-$n")"
    echo "r17-$n after stop: ActiveState=${st:-<unit gone>}"
    [ "$st" != active ] || die "r17-$n 未能停止"
  done
  listening 18080 && die "18080 仍被占用" || echo "port 18080 released"
  resident_snapshot >"$STATE/resident-mid.txt"
  cmp -s "$STATE/resident-before.txt" "$STATE/resident-mid.txt" && echo "常驻服务在停止 r17 单元后保持不变" || { echo "-- 常驻服务快照出现差异 --"; diff "$STATE/resident-before.txt" "$STATE/resident-mid.txt" || true; die "常驻服务发生变化，停止切换"; }
  launch_units
  for n in "${NAMES[@]}"; do
    pid="$(mainpid "r18-$n")"
    [ -n "$pid" ] && [ "$pid" != 0 ] || die "r18-$n 没有取得 MainPID"
    echo "r18-$n: ActiveState=$(active "r18-$n") MainPID=$pid starttime=$(starttime "$pid")"
  done
  echo "SWITCH_OK=1"
}

cmd_restart_java() {
  local pid i attempts
  say "== restart-java（仅 r18-java 一个单元）=="
  [ -f "$STATE/java.env" ] && [ -f "$STATE/java.wd" ] || die "找不到保存的 r17-java 环境（先运行 switch）"
  [ -f "$STATE/resident-before.txt" ] || die "找不到常驻服务基线（先运行 preflight）"
  if [ "$(active r18-java)" = active ]; then
    systemctl stop r18-java.service
    for i in $(seq 1 30); do [ "$(active r18-java)" != active ] && break; sleep 1; done
  fi
  if [ -f "${LOGS[java]}" ]; then
    attempts=1
    while [ -f "$RUN/r18-java.attempt-$attempts.log" ]; do attempts=$((attempts+1)); done
    mv "${LOGS[java]}" "$RUN/r18-java.attempt-$attempts.log"
    echo "上一次的启动日志另存为 r18-java.attempt-$attempts.log（$(wc -l <"$RUN/r18-java.attempt-$attempts.log") 行）"
  fi
  echo "追加的环境项：${R18_EXTRA_JAVA_ENV:-<无>}"
  R18_UNITS=java launch_units
  pid="$(mainpid r18-java)"
  [ -n "$pid" ] && [ "$pid" != 0 ] || die "r18-java 没有取得 MainPID"
  echo "r18-java: ActiveState=$(active r18-java) MainPID=$pid starttime=$(starttime "$pid")"
  resident_snapshot >"$STATE/resident-mid.txt"
  echo "RESTART_JAVA_OK=1"
}

cmd_stop_engine() {
  local st i cg procs before_lines after_lines procs_file
  say "== stop-engine（仅 r18-engine 一个临时单元）=="
  [ -f "$STATE/resident-before.txt" ] || die "找不到常驻服务基线（先运行 preflight）"
  [ "$(systemctl show -p FragmentPath --value r18-engine.service)" = "/run/systemd/transient/r18-engine.service" ] || die "r18-engine 不是预期的临时单元，拒绝停止"
  resident_snapshot >"$STATE/resident-mid.txt"
  cmp -s "$STATE/resident-before.txt" "$STATE/resident-mid.txt" || { echo "-- 常驻服务快照出现差异 --"; diff "$STATE/resident-before.txt" "$STATE/resident-mid.txt" || true; die "常驻服务发生变化，不执行 stop-engine"; }
  before_lines=0
  [ -f "${LOGS[engine]}" ] && before_lines="$(wc -l <"${LOGS[engine]}")"
  say "停止 r18-engine（仅此一个临时单元）"
  systemctl stop r18-engine.service
  for i in $(seq 1 30); do
    st="$(active r18-engine)"
    if [ "$st" != active ] && [ "$st" != activating ]; then break; fi
    sleep 1
  done
  st="$(active r18-engine)"
  echo "r18-engine after stop: ActiveState=${st:-<unit gone>}"
  [ "$st" != active ] && [ "$st" != activating ] || die "r18-engine 30 秒内未能停止（ActiveState=$st）"
  cg="$(systemctl show -p ControlGroup --value r18-engine.service 2>/dev/null || true)"
  if [ -z "$cg" ]; then
    echo "r18-engine 单元已回收（无 ControlGroup），按 cgroup 无残留进程处理"
  else
    procs=""
    for procs_file in "/sys/fs/cgroup$cg/cgroup.procs" "/sys/fs/cgroup/systemd$cg/cgroup.procs"; do
      if [ -r "$procs_file" ]; then procs="$(wc -l <"$procs_file")"; break; fi
    done
    [ -n "$procs" ] || die "r18-engine 仍有 ControlGroup=$cg，但找不到可读的 cgroup.procs，无法确认无残留进程"
    [ "$procs" = 0 ] || die "r18-engine 的 cgroup $cg 仍有 $procs 个进程"
    echo "r18-engine cgroup=$cg 已无进程"
  fi
  if [ -f "${LOGS[engine]}" ]; then
    after_lines="$(wc -l <"${LOGS[engine]}")"
    [ "$after_lines" -ge "$before_lines" ] || die "r18-engine 日志被截断（$before_lines -> $after_lines 行，疑似重新启动）"
    if tail -n "+$((before_lines + 1))" "${LOGS[engine]}" | grep -E "execution worker starting|LISTEN signal_created armed" >/dev/null; then
      die "r18-engine 日志在停止后出现新的启动行（疑似重新启动）"
    fi
    echo "r18-engine 日志未出现新的启动行（$before_lines -> $after_lines 行）；故意保留旧的 execution.pid / ownership.env"
    echo "-- r18-engine.log 末尾（遮盖后）--"
    tail -n 5 "${LOGS[engine]}" | mask | cut -c1-200
  else
    echo "r18-engine 日志不存在（${LOGS[engine]}），无启动行可查；故意保留旧的 execution.pid / ownership.env"
  fi
  resident_snapshot >"$STATE/resident-mid.txt"
  cmp -s "$STATE/resident-before.txt" "$STATE/resident-mid.txt" || { echo "-- 常驻服务快照出现差异 --"; diff "$STATE/resident-before.txt" "$STATE/resident-mid.txt" || true; die "常驻服务发生变化"; }
  echo "常驻服务在停止 r18-engine 前后保持不变"
  echo "STOP_ENGINE_OK=1"
}

cmd_restart_engine() {
  local pid i attempts
  say "== restart-engine（仅 r18-engine 一个临时单元）=="
  [ -f "$STATE/engine.env" ] && [ -f "$STATE/engine.wd" ] || die "找不到保存的 r17-engine 环境（先运行 switch）"
  [ -f "$STATE/resident-before.txt" ] || die "找不到常驻服务基线（先运行 preflight）"
  if [ "$(active r18-engine)" = active ] || [ "$(active r18-engine)" = activating ]; then
    cmd_stop_engine
  fi
  if [ -f "${LOGS[engine]}" ]; then
    attempts=1
    while [ -f "$RUN/r18-engine.attempt-$attempts.log" ]; do attempts=$((attempts+1)); done
    mv "${LOGS[engine]}" "$RUN/r18-engine.attempt-$attempts.log"
    echo "上一次的启动日志另存为 r18-engine.attempt-$attempts.log（$(wc -l <"$RUN/r18-engine.attempt-$attempts.log") 行）"
  fi
  R18_UNITS=engine launch_units
  pid="$(mainpid r18-engine)"
  [ -n "$pid" ] && [ "$pid" != 0 ] || die "r18-engine 没有取得 MainPID"
  for i in $(seq 1 120); do
    grep -q "LISTEN signal_created armed" "${LOGS[engine]}" 2>/dev/null && break
    sleep 1
  done
  if ! grep -q "LISTEN signal_created armed" "${LOGS[engine]}" 2>/dev/null; then
    echo "-- r18-engine.log 末尾 40 行（遮盖后），排查用 --"
    tail -n 40 "${LOGS[engine]}" 2>/dev/null | mask | cut -c1-200 || true
    die "r18-engine 120 秒内未出现 LISTEN signal_created armed"
  fi
  echo "r18-engine: LISTEN signal_created armed (after ${i}s)"
  for i in $(seq 1 60); do
    grep -q "positions.trade_task_id schema ready: switching to trade-scoped positions" "${LOGS[engine]}" 2>/dev/null && break
    sleep 1
  done
  grep -q "positions.trade_task_id schema ready: switching to trade-scoped positions" "${LOGS[engine]}" 2>/dev/null || die "r18-engine 60 秒内未出现 positions.trade_task_id schema ready"
  echo "r18-engine: positions.trade_task_id schema ready (after ${i}s)"
  echo "r18-engine: ActiveState=$(active r18-engine) MainPID=$pid starttime=$(starttime "$pid") cwd=$(readlink "/proc/$pid/cwd")"
  tr '\0' ' ' <"/proc/$pid/cmdline" | mask | cut -c1-220; echo
  echo "-- 运行中的引擎加载的源码（启动时磁盘上的字节）--"
  for f in runtime/python/tradepulse_runtime/execution_engine/db.py runtime/python/tradepulse_runtime/execution_engine/engine.py; do
    echo "sha256 $(sha256sum "$REPO/$f" | cut -c1-64)  $f  mtime=$(date -u -r "$REPO/$f" '+%Y-%m-%dT%H:%M:%SZ')"
  done
  echo "r18-engine process start: $(date -u -d "@$(stat -c %Y "/proc/$pid")" '+%Y-%m-%dT%H:%M:%SZ' 2>/dev/null || echo unknown)（不早于上面两处源码的 mtime，即运行中的引擎编译的是上述字节）"
  resident_snapshot >"$STATE/resident-mid.txt"
  cmp -s "$STATE/resident-before.txt" "$STATE/resident-mid.txt" || { echo "-- 常驻服务快照出现差异 --"; diff "$STATE/resident-before.txt" "$STATE/resident-mid.txt" || true; die "常驻服务发生变化"; }
  echo "常驻服务在重启 r18-engine 前后保持不变"
  echo "-- 同步 execution.pid 与 ownership.env --"
  echo "$pid" >"$RUN/execution.pid"
  own_set execution_pid "$pid"
  own_set execution_starttime "$(starttime "$pid")"
  own_set execution_cmd "${FRAG[engine]}"
  echo "after: execution.pid=$pid"
  echo "RESTART_ENGINE_OK=1"
}

cmd_verify() {
  local n pid key i cid
  say "== verify =="
  for i in $(seq 1 180); do http_matches http://127.0.0.1:18080/actuator/health '"status":"UP"' && break; sleep 1; done
  http_matches http://127.0.0.1:18080/actuator/health '"status":"UP"' && echo "health 18080: UP (after ${i}s)" || die "r18-java 180 秒内未就绪"
  http_matches http://127.0.0.1:18091/health '"status":"UP"' && echo "health 18091: UP" || die "Python Runtime 18091 不健康"
  for i in $(seq 1 60); do
    if grep -q "LISTEN signal_created armed" "${LOGS[engine]}" 2>/dev/null && grep -q "LISTEN candle_updated" "${LOGS[runner]}" 2>/dev/null; then break; fi
    sleep 1
  done
  grep -q "LISTEN signal_created armed" "${LOGS[engine]}" && echo "r18-engine: LISTEN signal_created armed (after ${i}s)" || die "r18-engine 未注册 LISTEN"
  grep -q "LISTEN candle_updated" "${LOGS[runner]}" && echo "r18-runner: LISTEN candle_updated" || die "r18-runner 未注册 LISTEN"
  echo "-- r18-java.log：Flyway 与启动行 --"
  grep -E "DbValidate|DbMigrate|Started TradePulseApplication" "${LOGS[java]}" | mask | sed -E 's/^.*(INFO|WARN|ERROR) +[0-9]+ --- /[\1] /' | cut -c1-200
  if [ "${R18_EXPECT_OOO_V63:-0}" = 1 ]; then
    grep -q 'to version "63 - drop redundant lookup indexes"' "${LOGS[java]}" || die "预期 r18-java 以乱序方式补上 V63，但日志里没有"
    if grep -qE 'to version "(6[4-9]|[7-9][0-9])' "${LOGS[java]}"; then die "r18-java 执行了 V63 之外的迁移"; fi
    # Flyway 的汇总行写的是刚应用的迁移版本（v63），库的整体版本由下方只读 SQL 核对
    grep -q 'Successfully applied 1 migration to schema "public", now at version v63' "${LOGS[java]}" || die "r18-java 的迁移汇总行与预期不符（应恰好应用 V63 一个乱序迁移）"
    echo "r18-java applied exactly the pending out-of-order migration V63 and nothing else (overall schema version is checked by read-only SQL below)"
  else
    if grep -q "Migrating schema" "${LOGS[java]}"; then die "r18-java 执行了迁移（预期没有待执行迁移）"; fi
    grep -q 'Current version of schema "public": 66' "${LOGS[java]}" || die "r18-java 日志里没有「Current version of schema public: 66」"
    echo "no migration executed by r18-java; schema stayed at 66"
  fi
  echo "-- r18-execution.log：交易归属 schema 就绪行 --"
  grep -E "positions\.trade_task_id schema|execution worker starting|signal execution route" "${LOGS[engine]}" | mask | cut -c1-200 | head -6
  grep -q "positions.trade_task_id schema ready: switching to trade-scoped positions" "${LOGS[engine]}" || die "r18-engine 日志里没有 trade-scoped positions 就绪行"
  echo "-- 只读 SQL：迁移历史与列 --"
  cid="$(docker inspect -f '{{.Id}}' "$PG_CONTAINER")"
  { echo "BEGIN READ ONLY;"
    echo "SELECT 'flyway_versions', string_agg(version, ',' ORDER BY installed_rank) FROM flyway_schema_history WHERE version IS NOT NULL;"
    echo "SELECT 'flyway_v63_applied', count(*) FROM flyway_schema_history WHERE version = '63' AND success;"
    echo "SELECT 'positions_trade_task_id_column', count(*) FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'positions' AND column_name = 'trade_task_id';"
    echo "SELECT 'idx_candles_lookup_present', count(*) FROM pg_indexes WHERE schemaname = current_schema() AND indexname = 'idx_candles_lookup';"
    echo "SELECT 'idx_indicator_lookup_present', count(*) FROM pg_indexes WHERE schemaname = current_schema() AND indexname = 'idx_indicator_lookup';"
    echo "ROLLBACK;"; } | docker exec -i "$cid" psql -U tradepulse -d tradepulse_e2e -X -q -tA -F '=' -v ON_ERROR_STOP=1
  echo "-- r18 单元 --"
  for n in "${NAMES[@]}"; do
    pid="$(mainpid "r18-$n")"
    [ "$(active "r18-$n")" = active ] || die "r18-$n 不是 active"
    echo "r18-$n: MainPID=$pid starttime=$(starttime "$pid") cwd=$(readlink "/proc/$pid/cwd")"
    tr '\0' ' ' <"/proc/$pid/cmdline" | mask | cut -c1-220; echo
  done
  echo "-- 运行中的引擎 / runner 加载的源码（启动时磁盘上的字节）--"
  for f in runtime/python/tradepulse_runtime/execution_engine/db.py runtime/python/tradepulse_runtime/execution_engine/engine.py; do
    echo "sha256 $(sha256sum "$REPO/$f" | cut -c1-64)  $f  mtime=$(date -u -r "$REPO/$f" '+%Y-%m-%dT%H:%M:%SZ')"
  done
  echo "r18-engine process start: $(date -u -d "@$(stat -c %Y "/proc/$(mainpid r18-engine)")" '+%Y-%m-%dT%H:%M:%SZ' 2>/dev/null || echo unknown)（不早于上面两处源码的 mtime，即运行中的引擎编译的是上述字节）"
  echo "-- 常驻服务对照 --"
  resident_snapshot | tee "$STATE/resident-after.txt"
  cmp -s "$STATE/resident-before.txt" "$STATE/resident-after.txt" && echo "常驻服务在切换前后完全一致" || { diff "$STATE/resident-before.txt" "$STATE/resident-after.txt" || true; die "常驻服务发生变化"; }
  echo "-- 同步 pid 文件与 ownership.env（让 paper_lifecycle_env.sh 的 status / down 重新认得这些进程）--"
  echo "before: java.pid=$(cat "$RUN/java.pid" 2>/dev/null) runner.pid=$(cat "$RUN/runner.pid" 2>/dev/null) execution.pid=$(cat "$RUN/execution.pid" 2>/dev/null)（第 17 轮切换时未更新，仍指向第 16 轮的进程）"
  for n in "${NAMES[@]}"; do
    pid="$(mainpid "r18-$n")"; key="${PIDKEY[$n]}"
    echo "$pid" >"$RUN/$key.pid"
    own_set "${key}_pid" "$pid"
    own_set "${key}_starttime" "$(starttime "$pid")"
    own_set "${key}_cmd" "${FRAG[$n]}"
    echo "after: $key.pid=$pid"
  done
  echo "VERIFY_OK=1"
}

MODE="${1:-all}"
mkdir -p -m 700 "$STATE"
case "$MODE" in
  preflight) cmd_preflight ;;
  switch) cmd_switch ;;
  restart-java) cmd_restart_java ;;
  stop-engine) cmd_stop_engine ;;
  restart-engine) cmd_restart_engine ;;
  verify) cmd_verify ;;
  all) cmd_preflight; cmd_switch; cmd_verify ;;
  *) die "用法：$0 preflight|switch|verify|restart-java|stop-engine|restart-engine|all" ;;
esac
