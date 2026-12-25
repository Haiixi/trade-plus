#!/usr/bin/env bash
# R4-2 真机探针：在完全隔离的临时容器上正向验证 docker run -d 输出格式，以及
# paper_lifecycle_env.sh 的「创建 → 登记 → down 按 ID 删除」路径。
#
# 隔离边界（硬约束）：
#   - 容器名 pir-r4-id-probe-<8位随机十六进制>，端口只用 55433-55439 中第一个空闲者，
#     E2E_RUN_DIR 为 mktemp -d /tmp/pir-r4-probe.XXXXXX。
#   - 绝不触碰 tradepulse-paper-e2e-pg、pir-r1-pg-round1 及快照中的任何既有容器/卷。
#   - 只对本次探针自己的容器（登记 ID）与容器自有匿名卷执行 rm；任何失败均由 trap 清理。
#   - 输出全程脱敏：POSTGRES_PASSWORD / PGPASSWORD / sandbox_password / executor_password 值替换为 ***。
#
# 用法（仓库根执行）：bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/004/evidence/r4-2-real-docker-probe.sh
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../../../.." && pwd)"
ENV_SCRIPT="$REPO_ROOT/scripts/e2e/paper_lifecycle_env.sh"
[ -f "$ENV_SCRIPT" ] || { echo "FAIL 找不到被测脚本：$ENV_SCRIPT"; exit 1; }

PASS=0
FAIL=0
HARD_FAIL=0
PROBE_PORT=""
PROBE_NAME=""
E2E_RUN_DIR=""
RECORDED_ID=""
PROBE_CONTAINER_CREATED=0

check() {
    local desc="$1"
    shift
    if "$@"; then
        printf 'PASS  %s\n' "$desc"
        PASS=$((PASS + 1))
    else
        printf 'FAIL  %s\n' "$desc"
        FAIL=$((FAIL + 1))
        HARD_FAIL=1
    fi
}

redact() {
    sed -E \
        -e 's/(POSTGRES_PASSWORD=)[^[:space:]]+/\1***/g' \
        -e 's/(PGPASSWORD=)[^[:space:]]+/\1***/g' \
        -e 's/(sandbox_password=)[^[:space:]]+/\1***/g' \
        -e 's/(executor_password=)[^[:space:]]+/\1***/g'
}

# —— 清理：只处理本探针自己的资源 ——
cleanup_probe() {
    local vol candidate
    if [ -n "${E2E_RUN_DIR}" ] && [ -d "${E2E_RUN_DIR}" ] && [ -n "${VOLUME_NAMES_FILE:-}" ] && [ -f "${VOLUME_NAMES_FILE}" ]; then
        while IFS= read -r vol; do
            [ -n "$vol" ] || continue
            if command docker volume inspect "$vol" >/dev/null 2>&1; then
                echo "[probe] 清理本探针匿名卷：$vol"
                command docker volume rm "$vol" >/dev/null 2>&1 || echo "[probe] 警告：卷 $vol 删除失败，请人工核对"
            fi
        done <"$VOLUME_NAMES_FILE"
    fi
    # 记录 ID 缺失时，仅回退到本探针 docker run 的原始输出，且必须先核对其名称确为探针容器。
    candidate="${RECORDED_ID:-}"
    if ! [[ "$candidate" =~ ^[0-9a-f]{64}$ ]] \
        && [ -n "${E2E_RUN_DIR:-}" ] && [ -f "${E2E_RUN_DIR}/docker-run-stdout.txt" ]; then
        candidate="$(tail -n 1 "$E2E_RUN_DIR/docker-run-stdout.txt" 2>/dev/null | tr -d '\r' \
            | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
        if [[ "$candidate" =~ ^[0-9a-f]{64}$ ]]; then
            local name
            name="$(command docker inspect -f '{{.Name}}' "$candidate" 2>/dev/null || true)"
            if [ "$name" != "/$PROBE_NAME" ]; then
                candidate=""
            fi
        else
            candidate=""
        fi
    fi
    if [[ "$candidate" =~ ^[0-9a-f]{64}$ ]]; then
        if command docker inspect -f '{{.Id}}' "$candidate" >/dev/null 2>&1; then
            echo "[probe] 清理本探针容器（ID）：$candidate"
            command docker rm -f "$candidate" >/dev/null 2>&1 || echo "[probe] 警告：容器 $candidate 删除失败，请人工核对"
        fi
    fi
    if [ -n "${E2E_RUN_DIR:-}" ] && [ -d "$E2E_RUN_DIR" ]; then
        rm -rf "$E2E_RUN_DIR"
    fi
}
trap cleanup_probe EXIT

printf '== R4-2 真机隔离探针 ==\n'
printf 'repo   : %s\n' "$REPO_ROOT"
printf 'script : %s\n' "$ENV_SCRIPT"

# —— 步骤 1：前置检查 ——
if command docker image inspect postgres:16-alpine >/dev/null 2>&1; then
    check "前置：本地已有 postgres:16-alpine 镜像（未触发 pull）" true
else
    check "前置：本地已有 postgres:16-alpine 镜像（未触发 pull）" false
    printf '\n[abort] 本地缺少 postgres:16-alpine，按约束不执行 pull，探针停止。\n'
    exit 1
fi

for candidate in 55433 55434 55435 55436 55437 55438 55439; do
    if ! ss -ltn 2>/dev/null | awk '{print $4}' | grep -q ":$candidate\$"; then
        PROBE_PORT="$candidate"
        break
    fi
done
if [ -n "$PROBE_PORT" ]; then
    check "前置：选定空闲端口 $PROBE_PORT（55433-55439 内第一个空闲者）" true
else
    check "前置：55433-55439 存在空闲端口" false
    printf '\n[abort] 55433-55439 全部被占用，探针停止。\n'
    exit 1
fi

PRE_PS="$(command docker ps -a --format '{{.ID}} {{.Names}} {{.Status}}')"
printf '\n== 探针前 docker ps -a 快照 ==\n%s\n' "$PRE_PS"
check "前置：快照包含在用容器 tradepulse-paper-e2e-pg" \
    bash -c 'printf "%s\n" "$1" | grep -q "tradepulse-paper-e2e-pg"' _ "$PRE_PS"

# —— 步骤 2：隔离参数 ——
SUFFIX="$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')"
[ "${#SUFFIX}" = "8" ] || { echo "FAIL 无法生成 8 位随机十六进制后缀"; exit 1; }
PROBE_NAME="pir-r4-id-probe-$SUFFIX"
E2E_RUN_DIR="$(mktemp -d /tmp/pir-r4-probe.XXXXXX)"
VOLUME_NAMES_FILE="$E2E_RUN_DIR/volume-names.txt"
: >"$VOLUME_NAMES_FILE"
export E2E_PG_CONTAINER="$PROBE_NAME"
export E2E_PG_PORT="$PROBE_PORT"
export E2E_RUN_DIR
printf '\n== 隔离参数 ==\n'
printf 'container : %s\n' "$E2E_PG_CONTAINER"
printf 'port      : %s\n' "$E2E_PG_PORT"
printf 'run_dir   : %s\n' "$E2E_RUN_DIR"
check "隔离：容器名不是默认 tradepulse-paper-e2e-pg" test "$E2E_PG_CONTAINER" != "tradepulse-paper-e2e-pg"
check "隔离：端口不是 55432" test "$E2E_PG_PORT" != "55432"
check "隔离：run 目录不是 /tmp/tradepulse-paper-e2e" test "$E2E_RUN_DIR" != "/tmp/tradepulse-paper-e2e"

# —— 步骤 3：docker() 包装（记录调用、捕获 run stdout）——
DOCKER_CALLS="$E2E_RUN_DIR/docker-calls.log"
RUN_STDOUT_FILE="$E2E_RUN_DIR/docker-run-stdout.txt"
: >"$DOCKER_CALLS"
: >"$RUN_STDOUT_FILE"
docker() {
    printf 'docker %s\n' "$*" | redact >>"$DOCKER_CALLS"
    if [ "${1:-}" = "run" ]; then
        local out rc
        out="$(command docker "$@")"
        rc=$?
        if [ "$rc" -eq 0 ]; then
            printf '%s\n' "$out" >>"$RUN_STDOUT_FILE"
        fi
        printf '%s\n' "$out"
        return "$rc"
    fi
    command docker "$@"
}

# shellcheck disable=SC1090
source "$ENV_SCRIPT"
set +e

# —— 步骤 4：只启动临时 PG 容器（不启动 Java/runtime/runner）——
printf '\n== start_postgres ==\n'
START_LOG="$E2E_RUN_DIR/start-postgres.log"
start_postgres 2>&1 | redact | tee "$START_LOG"
START_RC=${PIPESTATUS[0]}
check "start_postgres 退出 0（实际 $START_RC）" test "$START_RC" -eq 0

# —— 步骤 5：创建与登记断言 ——
printf '\n== docker run 原始输出 ==\n'
RAW_ID=""
if [ -s "$RUN_STDOUT_FILE" ]; then
    cat "$RUN_STDOUT_FILE"
    RAW_ID="$(tail -n 1 "$RUN_STDOUT_FILE" | tr -d '\r' | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
fi
printf '\n== 身份断言 ==\n'
check "docker run 输出了内容" test -n "$RAW_ID"
check "docker run 最后一行是 64 位小写十六进制（实际：${RAW_ID:-<空>}）" \
    bash -c '[[ "$1" =~ ^[0-9a-f]{64}$ ]]' _ "${RAW_ID:-}"
RECORDED_ID="$(ownership_get pg_container_id || true)"
check "归属记录 ID 与 docker run 返回 ID 逐字符相等（记录：${RECORDED_ID:-<空>}）" \
    test "${RECORDED_ID:-}" = "$RAW_ID"
check "归属 created_by_script=1" test "$(ownership_get pg_created_by_script || true)" = "1"
if [[ "${RECORDED_ID:-}" =~ ^[0-9a-f]{64}$ ]]; then
    PROBE_CONTAINER_CREATED=1
fi
INSPECT_LINE="$(command docker inspect -f '{{.Id}} {{.Name}}' "$RECORDED_ID" 2>/dev/null)"
printf 'inspect : %s\n' "$INSPECT_LINE"
check "inspect 输出为「记录 ID /探针容器名」" \
    test "$INSPECT_LINE" = "$RECORDED_ID /$E2E_PG_CONTAINER"
VOLUME_LINES="$(command docker inspect -f '{{range .Mounts}}{{.Type}} {{.Name}}{{"\n"}}{{end}}' "$RECORDED_ID" 2>/dev/null)"
printf 'mounts  :\n%s\n' "$VOLUME_LINES"
printf '%s\n' "$VOLUME_LINES" | awk '$1 == "volume" && NF >= 2 { print $2 }' >"$VOLUME_NAMES_FILE"
printf 'volumes : %s\n' "$(paste -sd, "$VOLUME_NAMES_FILE")"
check "探针容器至少记录到一个匿名卷" test -s "$VOLUME_NAMES_FILE"

# —— 步骤 6：down 按 ID 删除 ——
printf '\n== cmd_down ==\n'
DOWN_LOG="$E2E_RUN_DIR/down.log"
cmd_down 2>&1 | redact | tee "$DOWN_LOG"
DOWN_RC=${PIPESTATUS[0]}
check "cmd_down 退出 0（实际 $DOWN_RC）" test "$DOWN_RC" -eq 0
check "down 日志出现「删除容器 …（ID …，归属已核对）」" \
    grep -q "删除容器 $E2E_PG_CONTAINER（ID $RECORDED_ID，归属已核对）" "$DOWN_LOG"
RM_BY_ID_COUNT="$(grep -c "docker rm -f $RECORDED_ID\$" "$DOCKER_CALLS" 2>/dev/null || true)"
check "docker-calls 中恰有一条 rm -f <记录ID>（实际 ${RM_BY_ID_COUNT:-0}）" test "${RM_BY_ID_COUNT:-0}" = "1"
RM_BY_NAME_COUNT="$(grep -c "docker rm -f $E2E_PG_CONTAINER\$" "$DOCKER_CALLS" 2>/dev/null || true)"
check "docker-calls 中不存在 rm -f <名称>（实际 ${RM_BY_NAME_COUNT:-0}）" test "${RM_BY_NAME_COUNT:-0}" = "0"
POST_NAME_PS="$(command docker ps -a --filter "name=$E2E_PG_CONTAINER" --format '{{.ID}} {{.Names}} {{.Status}}')"
check "探针容器已不存在（docker ps -a --filter 为空）" test -z "$POST_NAME_PS"
check "归属 name/id/created_by_script 三项已清空" \
    bash -c 'source "$1" >/dev/null 2>&1; set +e; [ -z "$(ownership_get pg_container_name)" ] && [ -z "$(ownership_get pg_container_id)" ] && [ -z "$(ownership_get pg_created_by_script)" ]' _ "$ENV_SCRIPT"
PROBE_CONTAINER_CREATED=0

# —— 步骤 7：清理本探针匿名卷与临时目录 ——
printf '\n== 清理探针匿名卷 ==\n'
RECORDED_ID=""  # 容器已按 ID 删除，trap 不再尝试删容器
cleanup_probe
trap - EXIT
check "探针临时目录已删除" test ! -d "$E2E_RUN_DIR"

# —— 步骤 8：收尾快照与残留检查 ——
printf '\n== 探针后 docker ps -a ==\n'
POST_PS="$(command docker ps -a --format '{{.ID}} {{.Names}} {{.Status}}')"
printf '%s\n' "$POST_PS"
check "收尾 docker ps -a 与探针前快照逐行一致" test "$POST_PS" = "$PRE_PS"
check "tradepulse-paper-e2e-pg 仍为 Up" \
    bash -c 'printf "%s\n" "$1" | grep -q "^1f590221b9fa tradepulse-paper-e2e-pg Up "' _ "$POST_PS"
check "pir-r1-pg-round1 仍为 Exited 且未变" \
    bash -c 'printf "%s\n" "$1" | grep -q "^4d807e7dee56 pir-r1-pg-round1 Exited "' _ "$POST_PS"
LEFTOVER_CONTAINERS="$(command docker ps -a --filter "name=pir-r4-id-probe" --format '{{.ID}} {{.Names}}')"
check "无 pir-r4-id-probe* 容器残留" test -z "$LEFTOVER_CONTAINERS"
LEFTOVER_VOLUMES="$(command docker volume ls --filter "name=pir-r4-id-probe" --format '{{.Name}}')"
check "无 pir-r4-id-probe* 卷残留" test -z "$LEFTOVER_VOLUMES"

# —— 结果 ——
printf '\n== 结果：PASS=%d FAIL=%d ==\n' "$PASS" "$FAIL"
if [ "$FAIL" -ne 0 ]; then
    exit 1
fi
exit 0
