#!/usr/bin/env bash
# =============================================================================
# PAPER 验收隔离环境一键启停（本机隔离专用）
#
# 用法：
#   scripts/e2e/paper_lifecycle_env.sh up       启动隔离环境（幂等，已存在的组件跳过）
#   scripts/e2e/paper_lifecycle_env.sh down     停止本脚本启动的进程并删除本脚本创建的容器（归属与不可变 ID 均可确认时）
#   scripts/e2e/paper_lifecycle_env.sh status   列出端口监听、健康检查结果与容器归属信息
#   scripts/e2e/paper_lifecycle_env.sh --help   同本说明
#
# 组成：
#   PostgreSQL 16（docker，默认 127.0.0.1:55432，库 tradepulse_e2e）
#   Java 后端（默认 127.0.0.1:18080，/actuator/health 为 UP 才算就绪）
#   Python Runtime（默认 127.0.0.1:18091，/health）
#   strategy runner（runtime_sandbox 角色，PG_DSN，日志 $E2E_RUN_DIR/runner.log）
#   execution engine（runtime_executor 角色，日志 $E2E_RUN_DIR/execution.log）
#
# 环境变量（均有开发缺省值，见下）：
#   E2E_PG_PORT=55432             宿主 PostgreSQL 端口
#   E2E_PG_DB=tradepulse_e2e      数据库名
#   E2E_PG_CONTAINER=tradepulse-paper-e2e-pg
#   E2E_API_PORT=18080            Java 端口
#   E2E_RUNTIME_PORT=18091        Python Runtime 端口
#   E2E_RUN_DIR=/tmp/tradepulse-paper-e2e   PID / 日志 / env.sh / ownership.env 目录
#   E2E_INGEST_SECRET            行情摄入 HMAC 密钥（默认本地开发值）
#   E2E_INTERNAL_TOKEN           内部接口 token（默认本地开发值）
#   E2E_JAR                      后端 jar；缺省取 tradepulse-bootstrap/target/*.jar 第一个匹配
#   E2E_SANDBOX_PASSWORD         runtime_sandbox 口令（默认 tradepulse_sandbox）
#   E2E_EXECUTOR_PASSWORD        runtime_executor 口令（默认 tradepulse_executor）
#
# 安全提示：
#   1. 本文的口令 / token 缺省值只用于本机隔离验收，禁止用于任何共享或生产环境。
#   2. 不要在用户有服务正从仓库 jar 运行时重建该 jar（mvn package 会覆盖正在运行的文件）。
#      需要新构建时，先在别处构建，再用 E2E_JAR 指向那份 jar。
#   3. down 只终止同时具备 pid 文件、归属记录（pid + starttime + 命令行片段）且全部吻合的进程；
#      pid 文件指向他人进程、PID 复用或记录缺失时一律不停止。up 前发现端口被其他进程占用会直接报错。
#   4. up 创建容器后以 `docker run` 返回的完整 ID 作为归属与后续操作依据（名称只用于配置和展示）。
#      down 只删除本脚本创建、归属记录完整且按记录的不可变 ID 核对仍存在且仍使用配置名称的容器；
#      复用、无记录、原 ID 消失或被同名替换的一律保留。删除目标始终是已核对的 ID 而不是名称。
#      匿名数据卷默认保留，不影响其它容器。
#
# 启动后的自检入口（完整链路需等后端修复合入后运行）：
#   source "$E2E_RUN_DIR/env.sh"
#   python3 scripts/e2e/paper_lifecycle_check.py --out "$E2E_RUN_DIR/evidence"
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
PY_DIR="$REPO_ROOT/runtime/python"
PY_BIN="$PY_DIR/.venv/bin/python"

E2E_PG_PORT="${E2E_PG_PORT:-55432}"
E2E_PG_DB="${E2E_PG_DB:-tradepulse_e2e}"
E2E_PG_CONTAINER="${E2E_PG_CONTAINER:-tradepulse-paper-e2e-pg}"
E2E_API_PORT="${E2E_API_PORT:-18080}"
E2E_RUNTIME_PORT="${E2E_RUNTIME_PORT:-18091}"
E2E_RUN_DIR="${E2E_RUN_DIR:-/tmp/tradepulse-paper-e2e}"
E2E_INGEST_SECRET="${E2E_INGEST_SECRET:-paper-e2e-ingest-secret}"
E2E_INTERNAL_TOKEN="${E2E_INTERNAL_TOKEN:-paper-e2e-internal-token}"
E2E_SANDBOX_PASSWORD="${E2E_SANDBOX_PASSWORD:-tradepulse_sandbox}"
E2E_EXECUTOR_PASSWORD="${E2E_EXECUTOR_PASSWORD:-tradepulse_executor}"
E2E_PG_USER="${E2E_PG_USER:-tradepulse}"
E2E_PG_PASSWORD="${E2E_PG_PASSWORD:-tradepulse}"
E2E_PG_IMAGE="${E2E_PG_IMAGE:-postgres:16-alpine}"

# 本次调用实际核对的容器不可变完整 ID；为空时 PG 操作退回配置名称。
PG_REF=""

E2E_OWNERSHIP_FILE="$E2E_RUN_DIR/ownership.env"
JAVA_PID_FILE="$E2E_RUN_DIR/java.pid"
RUNTIME_PID_FILE="$E2E_RUN_DIR/runtime.pid"
RUNNER_PID_FILE="$E2E_RUN_DIR/runner.pid"
EXECUTION_PID_FILE="$E2E_RUN_DIR/execution.pid"
JAVA_LOG="$E2E_RUN_DIR/java.log"
RUNTIME_LOG="$E2E_RUN_DIR/runtime.log"
RUNNER_LOG="$E2E_RUN_DIR/runner.log"
EXECUTION_LOG="$E2E_RUN_DIR/execution.log"

usage() {
    awk 'NR > 1 && /^set -euo pipefail$/ { exit } NR > 1 { sub(/^# ?/, ""); print }' \
        "${BASH_SOURCE[0]}"
}

log() { printf '[e2e-env] %s\n' "$*"; }
die() { printf '[e2e-env][ERROR] %s\n' "$*" >&2; exit 1; }

# —— 基础探测 ——

port_listening() {
    (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
}

pid_alive() {
    local file="$1"
    [ -f "$file" ] || return 1
    local pid
    pid="$(cat "$file" 2>/dev/null || true)"
    [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null
}

wait_until() {
    # wait_until <标签（仅日志用）> <超时秒> <命令...>
    local label="$1" timeout="$2"
    shift 2
    local deadline=$((SECONDS + timeout))
    while true; do
        if "$@" >/dev/null 2>&1; then
            return 0
        fi
        if [ "$SECONDS" -ge "$deadline" ]; then
            log "等待超时：$label"
            return 1
        fi
        sleep 1
    done
}

http_status() {
    curl -sS --max-time 3 -o /dev/null -w '%{http_code}' "$1" 2>/dev/null || echo "000"
}

require_tool() {
    command -v "$1" >/dev/null 2>&1 || die "缺少命令：$1"
}

# —— 资源归属记录 ——
# $E2E_RUN_DIR/ownership.env 记录本脚本可确认归属的资源，down 只释放记录吻合的资源。
# 格式为每行 key=value；down/up 读取时不做 eval，value 可含空格（命令行片段）但不可跨行。

ownership_set() {
    # ownership_set <key> <value>
    local key="$1" value="$2" tmp
    mkdir -p "$E2E_RUN_DIR"
    (
        umask 077
        [ -f "$E2E_OWNERSHIP_FILE" ] || : >"$E2E_OWNERSHIP_FILE"
        tmp="$(mktemp "${E2E_OWNERSHIP_FILE}.XXXXXX")"
        grep -v "^${key}=" "$E2E_OWNERSHIP_FILE" >"$tmp" 2>/dev/null || true
        printf '%s=%s\n' "$key" "$value" >>"$tmp"
        mv "$tmp" "$E2E_OWNERSHIP_FILE"
    )
}

ownership_get() {
    # ownership_get <key>；不存在时返回 1 且不输出。
    local key="$1" line
    [ -f "$E2E_OWNERSHIP_FILE" ] || return 1
    line="$(grep -m 1 "^${key}=" "$E2E_OWNERSHIP_FILE" 2>/dev/null || true)"
    [ -n "$line" ] || return 1
    printf '%s\n' "${line#*=}"
}

ownership_unset() {
    # ownership_unset <key> [key...]
    [ -f "$E2E_OWNERSHIP_FILE" ] || return 0
    local joined tmp
    joined="$(printf '%s|' "$@")"
    joined="${joined%|}"
    (
        umask 077
        tmp="$(mktemp "${E2E_OWNERSHIP_FILE}.XXXXXX")"
        grep -Ev "^(${joined})=" "$E2E_OWNERSHIP_FILE" >"$tmp" 2>/dev/null || true
        mv "$tmp" "$E2E_OWNERSHIP_FILE"
    )
}

proc_starttime() {
    # /proc/<pid>/stat 第 22 字段（去掉 pid 与 comm 后为第 20 字段）
    local pid="$1"
    sed -E 's/^[0-9]+ \(.*\) //' "/proc/$pid/stat" 2>/dev/null | awk '{print $20}'
}

proc_cmdline_contains() {
    local pid="$1" fragment="$2"
    [ -r "/proc/$pid/cmdline" ] || return 1
    tr '\0' ' ' <"/proc/$pid/cmdline" 2>/dev/null | grep -F -- "$fragment" >/dev/null 2>&1
}

record_process_ownership() {
    # record_process_ownership <key> <pid 文件> <期望命令行片段>
    local key="$1" pid_file="$2" fragment="$3" pid start
    pid="$(cat "$pid_file" 2>/dev/null || true)"
    [ -n "${pid:-}" ] || return 1
    start="$(proc_starttime "$pid" || true)"
    if [ -z "${start:-}" ]; then
        log "警告：无法读取 pid $pid 的 starttime，未记录归属（down 不会停止该进程）"
        return 1
    fi
    ownership_set "${key}_pid" "$pid"
    ownership_set "${key}_starttime" "$start"
    ownership_set "${key}_cmd" "$fragment"
}

container_current_id() {
    docker inspect -f '{{.Id}}' "$1" 2>/dev/null
}

container_id_valid() {
    # Docker 容器完整 ID 为 64 位小写十六进制；只有完整 ID 才是不可变身份，名称或短 ID 都可能有歧义。
    [[ "$1" =~ ^[0-9a-f]{64}$ ]]
}

pg_ref() {
    # 本次调用实际操作的容器引用：已确认不可变 ID 时用 ID，否则退回配置的名称。
    printf '%s' "${PG_REF:-$E2E_PG_CONTAINER}"
}

resolve_jar() {
    if [ -n "${E2E_JAR:-}" ]; then
        [ -f "$E2E_JAR" ] || die "E2E_JAR 不存在：$E2E_JAR"
        return 0
    fi
    local matches=()
    shopt -s nullglob
    matches=("$REPO_ROOT"/tradepulse-bootstrap/target/*.jar)
    shopt -u nullglob
    [ "${#matches[@]}" -gt 0 ] || die "未找到 tradepulse-bootstrap/target/*.jar；先构建，或用 E2E_JAR 指向别处的 jar"
    E2E_JAR="${matches[0]}"
}

# —— PostgreSQL ——

pg_ready() {
    docker exec "$(pg_ref)" pg_isready -U "$E2E_PG_USER" -d "$E2E_PG_DB" >/dev/null 2>&1 \
        && docker exec "$(pg_ref)" \
            psql -U "$E2E_PG_USER" -d "$E2E_PG_DB" -tAc \
            "SELECT 1 FROM pg_database WHERE datname = current_database();" \
            >/dev/null 2>&1
}

start_postgres() {
    require_tool docker
    mkdir -p "$E2E_RUN_DIR"
    PG_REF=""
    if docker inspect "$E2E_PG_CONTAINER" >/dev/null 2>&1; then
        local running current_id recorded_name recorded_id recorded_owner
        current_id="$(container_current_id "$E2E_PG_CONTAINER" || true)"
        # 固定本次调用后续 PG 操作的目标：只信任不可变完整 ID，否则退回名称。
        if container_id_valid "${current_id:-}"; then
            PG_REF="$current_id"
        else
            PG_REF=""
        fi
        recorded_name="$(ownership_get pg_container_name || true)"
        recorded_id="$(ownership_get pg_container_id || true)"
        recorded_owner="$(ownership_get pg_created_by_script || true)"
        if [ -n "${recorded_name:-}" ] || [ -n "${recorded_id:-}" ] || [ -n "${recorded_owner:-}" ]; then
            if [ "${recorded_name:-}" != "$E2E_PG_CONTAINER" ] || [ "${recorded_id:-}" != "${current_id:-}" ]; then
                log "容器 $E2E_PG_CONTAINER 已存在，但与归属记录不一致（记录名=${recorded_name:-<空>} 记录ID=${recorded_id:-<空>} 当前ID=${current_id:-<空>}）；不接管，down 时保留"
            elif [ -z "${recorded_owner:-}" ]; then
                log "容器 $E2E_PG_CONTAINER 已存在，归属记录缺少 created_by_script；不接管，down 时保留"
            elif [ "$recorded_owner" = "1" ]; then
                log "容器 $E2E_PG_CONTAINER 为本脚本此前创建（ID $current_id），沿用归属记录"
            else
                log "容器 $E2E_PG_CONTAINER 已存在（复用，ID $current_id），down 时保留"
            fi
        else
            ownership_set pg_container_name "$E2E_PG_CONTAINER"
            ownership_set pg_container_id "${current_id:-unknown}"
            ownership_set pg_created_by_script 0
            log "容器 $E2E_PG_CONTAINER 已存在（复用，ID ${current_id:-unknown}），记录为非本脚本创建，down 时保留"
        fi
        running="$(docker inspect -f '{{.State.Running}}' "$(pg_ref)")"
        if [ "$running" != "true" ]; then
            log "启动已存在的容器 $E2E_PG_CONTAINER"
            docker start "$(pg_ref)" >/dev/null
        else
            log "容器 $E2E_PG_CONTAINER 已在运行，跳过创建"
        fi
        local mapping
        mapping="$(docker port "$(pg_ref)" 5432/tcp 2>/dev/null | head -n 1)"
        if [ -n "$mapping" ] && [[ "$mapping" != *":$E2E_PG_PORT" ]]; then
            die "容器 $E2E_PG_CONTAINER 端口映射为 $mapping，与 E2E_PG_PORT=$E2E_PG_PORT 不一致；改端口或先 down"
        fi
    else
        log "创建容器 $E2E_PG_CONTAINER（$E2E_PG_IMAGE，127.0.0.1:$E2E_PG_PORT -> 5432）"
        local run_out created_id
        # 以 docker run 返回的完整 ID 作为不可变身份；不再创建后按名称反查。
        run_out="$(docker run -d --name "$E2E_PG_CONTAINER" \
            -e POSTGRES_DB="$E2E_PG_DB" \
            -e POSTGRES_USER="$E2E_PG_USER" \
            -e POSTGRES_PASSWORD="$E2E_PG_PASSWORD" \
            -p "127.0.0.1:$E2E_PG_PORT:5432" \
            "$E2E_PG_IMAGE")"
        created_id="$(printf '%s\n' "${run_out:-}" | tail -n 1 | tr -d '\r' \
            | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
        if container_id_valid "${created_id:-}"; then
            PG_REF="$created_id"
            ownership_set pg_container_name "$E2E_PG_CONTAINER"
            ownership_set pg_container_id "$created_id"
            ownership_set pg_created_by_script 1
            log "容器 $E2E_PG_CONTAINER 由本脚本创建（ID 取自 docker run 返回值：$created_id），记录归属"
        else
            ownership_unset pg_container_name pg_container_id pg_created_by_script
            die "容器已创建但 docker run 未返回完整 64 位容器 ID，无法确认不可变身份，已停止且未记录归属，请手动核对并清理（原始输出：${run_out:-<空>}）"
        fi
    fi
    log "等待 PostgreSQL 就绪（pg_isready）…"
    wait_until "PostgreSQL" 90 pg_ready || die "PostgreSQL 在 90s 内未就绪"
    log "PostgreSQL 就绪：127.0.0.1:$E2E_PG_PORT/$E2E_PG_DB"
}

install_runtime_roles() {
    local sandbox_sql="$REPO_ROOT/tradepulse-bootstrap/scripts/create_runtime_sandbox_role.sql"
    local executor_sql="$REPO_ROOT/tradepulse-bootstrap/scripts/create_runtime_executor_role.sql"
    [ -f "$sandbox_sql" ] || die "缺少角色脚本：$sandbox_sql"
    [ -f "$executor_sql" ] || die "缺少角色脚本：$executor_sql"
    log "执行 runtime_sandbox / runtime_executor 角色脚本（sandbox 用 -v db_name 指定隔离库并严格校验；executor 脚本写死库名 tradepulse，在隔离库会报错，容错执行后统一兜底 CONNECT）"
    docker exec -i "$(pg_ref)" \
        psql -U "$E2E_PG_USER" -d "$E2E_PG_DB" -v ON_ERROR_STOP=1 \
        -v sandbox_password="$E2E_SANDBOX_PASSWORD" \
        -v executor_password="$E2E_EXECUTOR_PASSWORD" \
        -v db_name="$E2E_PG_DB" \
        -f - < "$sandbox_sql" >>"$E2E_RUN_DIR/roles.log" 2>&1 \
        || die "runtime_sandbox 角色脚本执行失败（严格模式），见 $E2E_RUN_DIR/roles.log"
    docker exec -i "$(pg_ref)" \
        psql -U "$E2E_PG_USER" -d "$E2E_PG_DB" \
        -v sandbox_password="$E2E_SANDBOX_PASSWORD" \
        -v executor_password="$E2E_EXECUTOR_PASSWORD" \
        -v db_name="$E2E_PG_DB" \
        -f - < "$executor_sql" >>"$E2E_RUN_DIR/roles.log" 2>&1 || true
    # 仅 executor 角色脚本写死库名 tradepulse，隔离库下其 GRANT CONNECT 会失败（故上面容错执行），
    # 这里统一兜底授权 CONNECT；sandbox 脚本已用 -v db_name 指向隔离库。
    docker exec -i "$(pg_ref)" \
        psql -U "$E2E_PG_USER" -d "$E2E_PG_DB" -v ON_ERROR_STOP=1 \
        -c "GRANT CONNECT ON DATABASE \"$E2E_PG_DB\" TO runtime_sandbox, runtime_executor;" \
        >>"$E2E_RUN_DIR/roles.log" 2>&1 || die "兜底 GRANT CONNECT 失败，见 $E2E_RUN_DIR/roles.log"
    local roles
    roles="$(docker exec -i "$(pg_ref)" \
        psql -U "$E2E_PG_USER" -d "$E2E_PG_DB" -tAc \
        "SELECT count(*) FROM pg_roles WHERE rolname IN ('runtime_sandbox','runtime_executor');" 2>/dev/null | tr -d '[:space:]')"
    [ "$roles" = "2" ] || die "角色创建不完整（找到 $roles/2），见 $E2E_RUN_DIR/roles.log"
    # 口令可能被旧容器沿用：显式重设，保证 DSN 与 up 的环境一致（用 psql 变量安全引用）。
    docker exec -i "$(pg_ref)" \
        psql -U "$E2E_PG_USER" -d "$E2E_PG_DB" -v ON_ERROR_STOP=1 \
        -v sandbox_password="$E2E_SANDBOX_PASSWORD" \
        -v executor_password="$E2E_EXECUTOR_PASSWORD" \
        >>"$E2E_RUN_DIR/roles.log" 2>&1 <<'SQL' || die "重设运行角色口令失败"
ALTER ROLE runtime_sandbox WITH LOGIN PASSWORD :'sandbox_password';
ALTER ROLE runtime_executor WITH LOGIN PASSWORD :'executor_password';
SQL
    probe_role_access
    log "运行角色就绪：runtime_sandbox / runtime_executor"
}

probe_role_access() {
    # 以运行角色实际登录并读一张业务表：只建角色不建授权时这里会失败，避免 runner 起来才暴露。
    local sandbox_query="SELECT count(*) FROM candles;"
    local executor_query="SELECT count(*) FROM orders;"
    local sandbox_probe executor_probe
    sandbox_probe="$(docker exec -e PGPASSWORD="$E2E_SANDBOX_PASSWORD" -i "$(pg_ref)" \
        psql -h 127.0.0.1 -U runtime_sandbox -d "$E2E_PG_DB" -tAc "$sandbox_query" 2>>"$E2E_RUN_DIR/roles.log" || true)"
    executor_probe="$(docker exec -e PGPASSWORD="$E2E_EXECUTOR_PASSWORD" -i "$(pg_ref)" \
        psql -h 127.0.0.1 -U runtime_executor -d "$E2E_PG_DB" -tAc "$executor_query" 2>>"$E2E_RUN_DIR/roles.log" || true)"
    if [ -z "${sandbox_probe// /}" ] || [ -z "${executor_probe// /}" ]; then
        die "运行角色无法读取业务表（sandbox=$sandbox_probe executor=$executor_probe）；见 $E2E_RUN_DIR/roles.log"
    fi
    log "运行角色权限探针通过（sandbox candles=$sandbox_probe, executor orders=$executor_probe）"
}

# —— Java ——

start_java() {
    require_tool java
    require_tool curl
    resolve_jar
    if pid_alive "$JAVA_PID_FILE"; then
        log "Java 已在运行（pid $(cat "$JAVA_PID_FILE")），跳过启动"
        ownership_get java_starttime >/dev/null 2>&1 \
            || log "警告：Java 进程缺少归属记录，down 时不会停止它"
    else
        if port_listening "$E2E_API_PORT"; then
            die "端口 $E2E_API_PORT 已被其他进程占用；本脚本不会停止非自己启动的进程"
        fi
        [ -f "$E2E_JAR" ] || die "jar 不存在：$E2E_JAR"
        log "启动 Java（$E2E_JAR，端口 $E2E_API_PORT）"
        (
            cd "$REPO_ROOT"
            exec nohup env \
                SPRING_DATASOURCE_URL="jdbc:postgresql://127.0.0.1:$E2E_PG_PORT/$E2E_PG_DB?ssl=false" \
                SPRING_DATASOURCE_USERNAME="$E2E_PG_USER" \
                SPRING_DATASOURCE_PASSWORD="$E2E_PG_PASSWORD" \
                SERVER_PORT="$E2E_API_PORT" \
                SERVER_ADDRESS=127.0.0.1 \
                TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET="$E2E_INGEST_SECRET" \
                TRADEPULSE_INTERNAL_TOKEN="$E2E_INTERNAL_TOKEN" \
                TRADEPULSE_CANDLE_NOTIFY_LISTENER_ENABLED=true \
                TRADEPULSE_RISK_API_BASE_URL="http://127.0.0.1:$E2E_API_PORT" \
                java -jar "$E2E_JAR" \
                --tradepulse.python-runtime.base-url="http://127.0.0.1:$E2E_RUNTIME_PORT"
        ) >>"$JAVA_LOG" 2>&1 &
        echo "$!" >"$JAVA_PID_FILE"
        record_process_ownership java "$JAVA_PID_FILE" "$E2E_JAR" || true
        log "Java pid $(cat "$JAVA_PID_FILE")，日志 $JAVA_LOG"
    fi
    log "等待 /actuator/health 为 UP（最长 180s）…"
    wait_until "actuator" 180 health_up "$E2E_API_PORT" || die "Java 在 180s 内未就绪，见 $JAVA_LOG"
    log "Java 就绪：http://127.0.0.1:$E2E_API_PORT/actuator/health"
}

health_up() {
    local port="$1"
    local body
    body="$(curl -fsS --max-time 3 "http://127.0.0.1:$port/actuator/health" 2>/dev/null || true)"
    case "$body" in
        *'"status":"UP"'*) return 0 ;;
        *) return 1 ;;
    esac
}

# —— Python Runtime ——

start_runtime() {
    [ -x "$PY_BIN" ] || die "缺少 Python 虚拟环境：$PY_BIN（先按 runtime/python 的说明创建 .venv 并安装依赖）"
    if pid_alive "$RUNTIME_PID_FILE"; then
        log "Python Runtime 已在运行（pid $(cat "$RUNTIME_PID_FILE")），跳过启动"
        ownership_get runtime_starttime >/dev/null 2>&1 \
            || log "警告：Python Runtime 进程缺少归属记录，down 时不会停止它"
    else
        if port_listening "$E2E_RUNTIME_PORT"; then
            die "端口 $E2E_RUNTIME_PORT 已被其他进程占用；本脚本不会停止非自己启动的进程"
        fi
        log "启动 Python Runtime（uvicorn，端口 $E2E_RUNTIME_PORT）"
        (
            cd "$PY_DIR"
            exec nohup "$PY_BIN" -m uvicorn tradepulse_runtime.main:app \
                --host 127.0.0.1 --port "$E2E_RUNTIME_PORT"
        ) >>"$RUNTIME_LOG" 2>&1 &
        echo "$!" >"$RUNTIME_PID_FILE"
        record_process_ownership runtime "$RUNTIME_PID_FILE" "tradepulse_runtime.main:app" || true
        log "Python Runtime pid $(cat "$RUNTIME_PID_FILE")，日志 $RUNTIME_LOG"
    fi
    log "等待 runtime /health …"
    wait_until "runtime" 90 runtime_healthy "$E2E_RUNTIME_PORT" || die "Python Runtime 在 90s 内未就绪，见 $RUNTIME_LOG"
    log "Python Runtime 就绪：http://127.0.0.1:$E2E_RUNTIME_PORT/health"
}

runtime_healthy() {
    local port="$1"
    local body
    body="$(curl -fsS --max-time 3 "http://127.0.0.1:$port/health" 2>/dev/null || true)"
    case "$body" in
        *'"status":"UP"'*) return 0 ;;
        *) return 1 ;;
    esac
}

# —— strategy runner / execution engine ——

start_runner() {
    local dsn="host=127.0.0.1 port=$E2E_PG_PORT dbname=$E2E_PG_DB user=runtime_sandbox password=$E2E_SANDBOX_PASSWORD"
    if pid_alive "$RUNNER_PID_FILE"; then
        log "strategy runner 已在运行（pid $(cat "$RUNNER_PID_FILE")），跳过启动"
        ownership_get runner_starttime >/dev/null 2>&1 \
            || log "警告：strategy runner 进程缺少归属记录，down 时不会停止它"
        return 0
    fi
    log "启动 strategy runner（runtime_sandbox，RUNNER_ID=paper-e2e-runner）"
    : >"$RUNNER_LOG"
    (
        cd "$PY_DIR"
        exec nohup env \
            PG_DSN="$dsn" \
            RUNNER_ID=paper-e2e-runner \
            SWEEP_INTERVAL_SEC=3 \
            BARS_WINDOW=300 \
            "$PY_BIN" -m tradepulse_runtime.strategy_runner.main
    ) >>"$RUNNER_LOG" 2>&1 &
    echo "$!" >"$RUNNER_PID_FILE"
    record_process_ownership runner "$RUNNER_PID_FILE" "tradepulse_runtime.strategy_runner.main" || true
    log "strategy runner pid $(cat "$RUNNER_PID_FILE")，日志 $RUNNER_LOG"
}

start_execution() {
    local dsn="host=127.0.0.1 port=$E2E_PG_PORT dbname=$E2E_PG_DB user=runtime_executor password=$E2E_EXECUTOR_PASSWORD"
    if pid_alive "$EXECUTION_PID_FILE"; then
        log "execution engine 已在运行（pid $(cat "$EXECUTION_PID_FILE")），跳过启动"
        ownership_get execution_starttime >/dev/null 2>&1 \
            || log "警告：execution engine 进程缺少归属记录，down 时不会停止它"
        return 0
    fi
    log "启动 execution engine（runtime_executor，RUNNER_ID=paper-e2e-exec）"
    : >"$EXECUTION_LOG"
    (
        cd "$PY_DIR"
        exec nohup env \
            PG_DSN="$dsn" \
            RUNNER_ID=paper-e2e-exec \
            CLAIM_POLL_SEC=1 \
            TRADEPULSE_INTERNAL_TOKEN="$E2E_INTERNAL_TOKEN" \
            TRADEPULSE_RISK_API_BASE_URL="http://127.0.0.1:$E2E_API_PORT" \
            "$PY_BIN" -m tradepulse_runtime.execution_engine.main
    ) >>"$EXECUTION_LOG" 2>&1 &
    echo "$!" >"$EXECUTION_PID_FILE"
    record_process_ownership execution "$EXECUTION_PID_FILE" "tradepulse_runtime.execution_engine.main" || true
    log "execution engine pid $(cat "$EXECUTION_PID_FILE")，日志 $EXECUTION_LOG"
}

check_workers() {
    local deadline=$((SECONDS + 30))
    while [ "$SECONDS" -lt "$deadline" ]; do
        if grep -q "LISTEN candle_updated" "$RUNNER_LOG" 2>/dev/null \
            && grep -q "LISTEN signal_created armed" "$EXECUTION_LOG" 2>/dev/null; then
            log "strategy runner / execution engine 已就绪（LISTEN 已注册）"
            return 0
        fi
        pid_alive "$RUNNER_PID_FILE" || die "strategy runner 已退出，见 $RUNNER_LOG"
        pid_alive "$EXECUTION_PID_FILE" || die "execution engine 已退出，见 $EXECUTION_LOG"
        sleep 1
    done
    die "strategy runner / execution engine 30s 内未完成 LISTEN 注册，见 $RUNNER_LOG 与 $EXECUTION_LOG"
}

write_env_file() {
    local path="$E2E_RUN_DIR/env.sh"
    umask 077
    cat >"$path" <<EOF
# 由 paper_lifecycle_env.sh up 生成（仅本机隔离）
export API_BASE='http://127.0.0.1:$E2E_API_PORT'
export TRADEPULSE_CRYPTO_MARKETDATA_INGEST_SECRET='$E2E_INGEST_SECRET'
export TRADEPULSE_INTERNAL_TOKEN='$E2E_INTERNAL_TOKEN'
export JAVA_LOG_PATH='$JAVA_LOG'
export PG_DSN='host=127.0.0.1 port=$E2E_PG_PORT dbname=$E2E_PG_DB user=$E2E_PG_USER password=$E2E_PG_PASSWORD'
export E2E_RUN_DIR='$E2E_RUN_DIR'
EOF
    umask 022
    log "已写环境文件：$path（source 后可直接运行 paper_lifecycle_check.py）"
}

# —— 子命令 ——

cmd_up() {
    mkdir -p "$E2E_RUN_DIR"
    start_postgres
    # 角色授权依赖 Flyway 建好的业务表：必须先让 Java 完成迁移并健康，再执行角色脚本。
    start_java
    start_runtime
    install_runtime_roles
    start_runner
    start_execution
    check_workers
    write_env_file
    log "全部组件已就绪"
    cmd_status || true
}

stop_pid() {
    # stop_pid <标签> <pid 文件> <归属记录键>
    # 仅当 pid 文件、归属记录中的 pid/starttime 与当前 /proc/<pid> 完全吻合、
    # 且 cmdline 含期望片段时才发送信号；任何一项不符都判定不属于本脚本，不 kill。
    local label="$1" file="$2" key="$3" pid
    local rec_pid rec_start rec_cmd cur_start
    if [ ! -f "$file" ]; then
        ownership_unset "${key}_pid" "${key}_starttime" "${key}_cmd"
        return 0
    fi
    pid="$(cat "$file" 2>/dev/null || true)"
    if [ -z "${pid:-}" ] || ! kill -0 "$pid" 2>/dev/null; then
        rm -f "$file"
        ownership_unset "${key}_pid" "${key}_starttime" "${key}_cmd"
        return 0
    fi
    rec_pid="$(ownership_get "${key}_pid" || true)"
    rec_start="$(ownership_get "${key}_starttime" || true)"
    rec_cmd="$(ownership_get "${key}_cmd" || true)"
    if [ -z "${rec_pid:-}" ] || [ -z "${rec_start:-}" ] || [ -z "${rec_cmd:-}" ]; then
        log "跳过停止 $label（pid $pid）：缺少归属记录，不确认属于本脚本"
        return 0
    fi
    if [ "$rec_pid" != "$pid" ]; then
        log "跳过停止 $label（pid $pid）：归属记录 pid=$rec_pid 与 pid 文件不一致"
        rm -f "$file"
        ownership_unset "${key}_pid" "${key}_starttime" "${key}_cmd"
        return 0
    fi
    cur_start="$(proc_starttime "$pid" || true)"
    if [ -z "${cur_start:-}" ] || [ "$cur_start" != "$rec_start" ]; then
        log "跳过停止 $label（pid $pid）：starttime 与归属记录不一致（记录 $rec_start，当前 ${cur_start:-<空>}），判定 PID 复用"
        rm -f "$file"
        ownership_unset "${key}_pid" "${key}_starttime" "${key}_cmd"
        return 0
    fi
    if ! proc_cmdline_contains "$pid" "$rec_cmd"; then
        log "跳过停止 $label（pid $pid）：命令行不含期望片段 '$rec_cmd'，不确认属于本脚本，保留 pid 文件与记录供核对"
        return 0
    fi
    log "停止 $label（pid $pid，starttime 与命令行归属已核对）"
    kill -TERM "$pid" 2>/dev/null || true
    local deadline=$((SECONDS + 10))
    while kill -0 "$pid" 2>/dev/null && [ "$SECONDS" -lt "$deadline" ]; do
        sleep 0.5
    done
    if kill -0 "$pid" 2>/dev/null; then
        log "$label 未在 10s 内退出，发送 KILL"
        kill -KILL "$pid" 2>/dev/null || true
    fi
    rm -f "$file"
    ownership_unset "${key}_pid" "${key}_starttime" "${key}_cmd"
}

cmd_down() {
    stop_pid "execution engine" "$EXECUTION_PID_FILE" execution
    stop_pid "strategy runner" "$RUNNER_PID_FILE" runner
    stop_pid "Java" "$JAVA_PID_FILE" java
    stop_pid "Python Runtime" "$RUNTIME_PID_FILE" runtime
    # 容器清理只由归属记录与不可变完整 ID 驱动：删除目标是已按 ID 核对的 rec_id，绝不再是名称。
    if ! command -v docker >/dev/null 2>&1; then
        log "未找到 docker 命令，跳过容器清理（保留归属记录）"
        log "down 完成"
        return 0
    fi
    local rec_name rec_id rec_owner inspect_out cur_id cur_name
    rec_name="$(ownership_get pg_container_name || true)"
    rec_id="$(ownership_get pg_container_id || true)"
    rec_owner="$(ownership_get pg_created_by_script || true)"
    if [ -z "${rec_name:-}" ] || [ -z "${rec_id:-}" ]; then
        log "跳过删除容器 $E2E_PG_CONTAINER：无归属记录（非本脚本创建或记录缺失）"
    elif [ "$rec_name" != "$E2E_PG_CONTAINER" ]; then
        log "跳过删除容器 $E2E_PG_CONTAINER：归属记录容器名为 $rec_name，不匹配"
    elif [ "${rec_owner:-0}" != "1" ]; then
        log "跳过删除容器 $E2E_PG_CONTAINER：记录为非本脚本创建（复用），保留"
    elif ! container_id_valid "$rec_id"; then
        log "跳过删除容器 $E2E_PG_CONTAINER：归属记录的 ID 不是完整的不可变容器 ID，不按名称删除"
    else
        inspect_out="$(docker inspect -f '{{.Id}} {{.Name}}' "$rec_id" 2>/dev/null || true)"
        if [ -z "${inspect_out:-}" ]; then
            log "原容器（ID $rec_id）已不存在，无需删除（保留归属记录，供后续核对）"
        else
            cur_id="${inspect_out%% *}"
            cur_name="${inspect_out#* }"
            if [ "$cur_id" != "$rec_id" ]; then
                log "跳过删除容器 $E2E_PG_CONTAINER：按记录 ID 查询得到的容器 ID $cur_id 与记录 $rec_id 不一致"
            elif [ "$cur_name" != "/$E2E_PG_CONTAINER" ]; then
                log "跳过删除容器 $E2E_PG_CONTAINER：原容器（ID $rec_id）已改名为 $cur_name，保留归属记录供核对"
            else
                log "删除容器 $E2E_PG_CONTAINER（ID $rec_id，归属已核对）"
                if docker rm -f "$rec_id" >/dev/null; then
                    ownership_unset pg_container_name pg_container_id pg_created_by_script
                elif [ -z "$(docker inspect -f '{{.Id}}' "$rec_id" 2>/dev/null || true)" ]; then
                    log "原容器（ID $rec_id）删除前已消失，视为已清理"
                    ownership_unset pg_container_name pg_container_id pg_created_by_script
                else
                    die "删除容器 $E2E_PG_CONTAINER（ID $rec_id）失败，保留归属记录供核对"
                fi
            fi
        fi
    fi
    log "down 完成"
}

cmd_status() {
    local degraded=0
    echo
    echo "== PAPER 验收隔离环境状态 =="
    if command -v docker >/dev/null 2>&1 && docker inspect "$E2E_PG_CONTAINER" >/dev/null 2>&1; then
        echo "postgres        : 容器 $E2E_PG_CONTAINER $(docker inspect -f '{{.State.Status}}' "$E2E_PG_CONTAINER")"
        report_container_ownership
        if pg_ready; then
            echo "postgres        : 就绪（127.0.0.1:$E2E_PG_PORT/$E2E_PG_DB）"
        else
            echo "postgres        : 未就绪"
            degraded=1
        fi
    else
        echo "postgres        : 容器不存在（未 up）"
        degraded=1
    fi

    report_http "java-api" "$E2E_API_PORT" "http://127.0.0.1:$E2E_API_PORT/actuator/health" || degraded=1
    report_http "python-runtime" "$E2E_RUNTIME_PORT" "http://127.0.0.1:$E2E_RUNTIME_PORT/health" || degraded=1

    report_pid "strategy-runner" "$RUNNER_PID_FILE"
    report_pid "execution-engine" "$EXECUTION_PID_FILE"
    if ! pid_alive "$RUNNER_PID_FILE" || ! pid_alive "$EXECUTION_PID_FILE"; then
        degraded=1
    fi

    echo
    if [ "$degraded" -eq 0 ]; then
        echo "结论：healthy"
        return 0
    fi
    echo "结论：degraded（详见各组件行与 $E2E_RUN_DIR/*.log）"
    return 1
}

report_container_ownership() {
    local rec_name rec_id rec_owner cur_id
    rec_name="$(ownership_get pg_container_name || true)"
    rec_id="$(ownership_get pg_container_id || true)"
    rec_owner="$(ownership_get pg_created_by_script || true)"
    if [ -z "${rec_name:-}" ] || [ -z "${rec_id:-}" ]; then
        printf '%-16s : 无归属记录（down 将保留容器）\n' "pg-ownership"
        return 0
    fi
    cur_id="$(container_current_id "$E2E_PG_CONTAINER" || true)"
    if [ "${rec_name:-}" != "$E2E_PG_CONTAINER" ]; then
        printf '%-16s : 记录名 %s 不匹配（down 将保留容器）\n' "pg-ownership" "$rec_name"
    elif [ "${rec_owner:-0}" = "1" ] && [ "${cur_id:-}" = "$rec_id" ]; then
        printf '%-16s : created_by_script=1，容器 ID 与记录一致（%s）\n' "pg-ownership" "$cur_id"
    elif [ "${rec_owner:-0}" = "1" ]; then
        printf '%-16s : created_by_script=1，但当前 ID %s 与记录 %s 不一致（down 将保留容器）\n' \
            "pg-ownership" "${cur_id:-<空>}" "$rec_id"
    else
        printf '%-16s : created_by_script=0（复用，非本脚本创建；down 将保留容器）\n' "pg-ownership"
    fi
    return 0
}

report_http() {    local label="$1" port="$2" url="$3" code
    if ! port_listening "$port"; then
        printf '%-16s : 未监听 127.0.0.1:%s\n' "$label" "$port"
        return 1
    fi
    code="$(http_status "$url")"
    printf '%-16s : 127.0.0.1:%s 监听，%s HTTP %s\n' "$label" "$port" "$url" "$code"
    if [ "$code" = "000" ] || [ "${code:0:1}" != "2" ]; then
        return 1
    fi
    return 0
}

report_pid() {
    local label="$1" file="$2"
    if pid_alive "$file"; then
        printf '%-16s : 运行中（pid %s）\n' "$label" "$(cat "$file")"
    else
        printf '%-16s : 未运行（%s）\n' "$label" "$file"
    fi
}

main() {
    local command="${1:-}"
    case "$command" in
        up)
            cmd_up
            ;;
        down)
            cmd_down
            ;;
        status)
            cmd_status
            ;;
        -h | --help | help)
            usage
            ;;
        "")
            usage
            exit 2
            ;;
        *)
            usage >&2
            die "未知子命令：$command"
            ;;
    esac
}

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    main "$@"
fi
