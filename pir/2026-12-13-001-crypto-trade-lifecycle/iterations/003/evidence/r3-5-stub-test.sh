#!/usr/bin/env bash
# R3-5 / F-06 隔离约束替身测试：paper_lifecycle_env.sh 的 down 只能释放可确认归属的资源。
#
# 全部 docker 调用由本脚本内的 docker() 替身接管，只记录参数，绝不接触真实容器；
# 进程用例只启动本脚本自己的 `sleep 300` 子进程，并只对自己创建的进程发送信号。
#
# 用法：bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/003/evidence/r3-5-stub-test.sh
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../../../.." && pwd)"
SCRIPT="$REPO_ROOT/scripts/e2e/paper_lifecycle_env.sh"
[ -f "$SCRIPT" ] || { echo "FAIL 找不到被测脚本：$SCRIPT"; exit 1; }

WORK_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/tradepulse-r35.XXXXXX")"
PASS=0
FAIL=0
CHILD_PIDS=()
CASE_DIR=""
E2E_RUN_DIR=""
CALLS=""
STUB_CONTAINER_EXISTS=1
STUB_CONTAINER_ID="stub-current-id"

cleanup() {
    local p
    if [ "${#CHILD_PIDS[@]}" -gt 0 ]; then
        for p in "${CHILD_PIDS[@]}"; do
            kill -KILL "$p" 2>/dev/null || true
        done
        for p in "${CHILD_PIDS[@]}"; do
            wait "$p" 2>/dev/null || true
        done
    fi
    rm -rf "$WORK_ROOT"
}
trap cleanup EXIT

check() {
    local desc="$1"
    shift
    if "$@"; then
        printf 'PASS  %s\n' "$desc"
        PASS=$((PASS + 1))
    else
        printf 'FAIL  %s\n' "$desc"
        FAIL=$((FAIL + 1))
    fi
}

# —— Docker 替身：只记录参数，不做任何真实操作 ——
docker() {
    printf '%s\n' "$*" >>"$CALLS"
    case "${1:-}" in
        inspect)
            if [ "${STUB_CONTAINER_EXISTS:-1}" != "1" ]; then
                return 1
            fi
            if [ "${2:-}" = "-f" ]; then
                case "${3:-}" in
                    *".Id"*) printf '%s\n' "${STUB_CONTAINER_ID:-stub-id}" ;;
                    *"State.Running"*) printf 'true\n' ;;
                    *"State.Status"*) printf 'running\n' ;;
                    *) return 1 ;;
                esac
            fi
            return 0
            ;;
        run)
            # 模拟 docker run 创建容器：此后 inspect 可见，ID 由用例预设。
            STUB_CONTAINER_EXISTS=1
            STUB_CONTAINER_ID="${STUB_CONTAINER_ID:-stub-created-id}"
            return 0
            ;;
        rm)
            # 模拟容器被删除，后续 inspect 应失败。
            STUB_CONTAINER_EXISTS=0
            return 0
            ;;
        start | exec | port)
            return 0
            ;;
        *)
            return 1
            ;;
    esac
}

begin_case() {
    local name="$1"
    CASE_DIR="$WORK_ROOT/$name"
    mkdir -p "$CASE_DIR"
    E2E_RUN_DIR="$CASE_DIR"
    CALLS="$CASE_DIR/calls"
    : >"$CALLS"
    STUB_CONTAINER_EXISTS=1
    STUB_CONTAINER_ID="stub-current-id"
    # shellcheck disable=SC1090
    source "$SCRIPT" # 仅加载函数与变量；文件末尾的 main 有 source 守卫，不会执行。
    set +e              # 被测脚本会开启 errexit，测试断言需要容错。
}

write_container_ownership() {
    # write_container_ownership <记录容器名> <记录 ID> <created_by_script>
    local name="$1" id="$2" owner="$3"
    (
        umask 077
        printf 'pg_container_name=%s\npg_container_id=%s\npg_created_by_script=%s\n' \
            "$name" "$id" "$owner" >"$E2E_OWNERSHIP_FILE"
    )
}

rm_count() { grep -c '^rm ' "$CALLS" 2>/dev/null || true; }
no_rm() { [ "$(rm_count)" = "0" ]; }
exactly_one_rm() { [ "$(rm_count)" = "1" ]; }
rm_is_pg_container() { grep -q "^rm -f ${E2E_PG_CONTAINER}$" "$CALLS"; }
alive() { kill -0 "$1" 2>/dev/null; }
dead() { ! kill -0 "$1" 2>/dev/null; }

printf '== R3-5 替身负例测试 ==\n'
printf 'repo   : %s\n' "$REPO_ROOT"
printf 'script : %s\n' "$SCRIPT"
printf 'work   : %s\n' "$WORK_ROOT"

# ---------------------------------------------------------------------------
printf '\n-- case 1：无 ownership 记录 + 同名容器存在 → 不 rm --\n'
begin_case case1
if cmd_down; then check "case1 cmd_down 退出 0" true; else check "case1 cmd_down 退出 0" false; fi
check "case1 未调用 rm" no_rm
printf 'calls:\n'; sed 's/^/  /' "$CALLS"

# ---------------------------------------------------------------------------
printf '\n-- case 2：记录 created_by_script=0（借用的已有容器）→ 不 rm --\n'
begin_case case2
write_container_ownership "$E2E_PG_CONTAINER" "stub-current-id" 0
if cmd_down; then check "case2 cmd_down 退出 0" true; else check "case2 cmd_down 退出 0" false; fi
check "case2 未调用 rm" no_rm
printf 'calls:\n'; sed 's/^/  /' "$CALLS"

# ---------------------------------------------------------------------------
printf '\n-- case 3：记录 created_by_script=1 但当前容器 ID 不同 → 不 rm --\n'
begin_case case3
STUB_CONTAINER_ID="stub-id-current"
write_container_ownership "$E2E_PG_CONTAINER" "stub-id-recorded" 1
if cmd_down; then check "case3 cmd_down 退出 0" true; else check "case3 cmd_down 退出 0" false; fi
check "case3 未调用 rm" no_rm
printf 'calls:\n'; sed 's/^/  /' "$CALLS"

# ---------------------------------------------------------------------------
printf '\n-- case 4：归属记录与当前容器 ID 一致 → 恰好一次 rm -f <name> --\n'
begin_case case4
STUB_CONTAINER_ID="stub-id-created-by-script"
write_container_ownership "$E2E_PG_CONTAINER" "stub-id-created-by-script" 1
if cmd_down; then check "case4 cmd_down 退出 0" true; else check "case4 cmd_down 退出 0" false; fi
check "case4 恰好一次 rm" exactly_one_rm
check "case4 rm 目标为受管容器名" rm_is_pg_container
printf 'calls:\n'; sed 's/^/  /' "$CALLS"

# ---------------------------------------------------------------------------
printf '\n-- case 5：陈旧 PID（存活但 starttime 记录错误）→ 不 kill --\n'
begin_case case5
sleep 300 &
pid=$!
CHILD_PIDS+=("$pid")
printf '%s\n' "$pid" >"$EXECUTION_PID_FILE"
ownership_set execution_pid "$pid"
ownership_set execution_starttime 999999999
ownership_set execution_cmd sleep
if cmd_down; then check "case5 cmd_down 退出 0" true; else check "case5 cmd_down 退出 0" false; fi
check "case5 陈旧 PID 对应的进程仍存活" alive "$pid"
check "case5 未调用 rm" no_rm
kill -TERM "$pid" 2>/dev/null || true
wait "$pid" 2>/dev/null || true

# ---------------------------------------------------------------------------
printf '\n-- case 6：starttime 正确但 cmdline 不含期望片段（PID 复用/命令不符）→ 不 kill --\n'
begin_case case6
sleep 300 &
pid=$!
CHILD_PIDS+=("$pid")
printf '%s\n' "$pid" >"$EXECUTION_PID_FILE"
record_process_ownership execution "$EXECUTION_PID_FILE" "r3-5-fragment-not-in-cmdline"
check "case6 已记录真实 starttime" test "$(ownership_get execution_starttime)" = "$(proc_starttime "$pid")"
if cmd_down; then check "case6 cmd_down 退出 0" true; else check "case6 cmd_down 退出 0" false; fi
check "case6 命令不符的进程仍存活" alive "$pid"
check "case6 未调用 rm" no_rm
kill -TERM "$pid" 2>/dev/null || true
wait "$pid" 2>/dev/null || true

# ---------------------------------------------------------------------------
printf '\n-- case 7：PID 归属完全匹配（starttime + cmdline 含 sleep）→ TERM 生效 --\n'
begin_case case7
sleep 300 &
pid=$!
CHILD_PIDS+=("$pid")
printf '%s\n' "$pid" >"$EXECUTION_PID_FILE"
record_process_ownership execution "$EXECUTION_PID_FILE" "sleep"
check "case7 归属记录 starttime 匹配" test "$(ownership_get execution_starttime)" = "$(proc_starttime "$pid")"
if cmd_down; then check "case7 cmd_down 退出 0" true; else check "case7 cmd_down 退出 0" false; fi
check "case7 自建进程已被停止" dead "$pid"
wait "$pid" 2>/dev/null || true
check "case7 未调用 rm" no_rm

# ---------------------------------------------------------------------------
printf '\n-- case 8：重复 cmd_down → 无报错、无额外 rm（幂等）--\n'
begin_case case8
STUB_CONTAINER_ID="stub-id-idempotent"
write_container_ownership "$E2E_PG_CONTAINER" "stub-id-idempotent" 1
if cmd_down; then check "case8 第一次 cmd_down 退出 0" true; else check "case8 第一次 cmd_down 退出 0" false; fi
check "case8 第一次恰好一次 rm" exactly_one_rm
if cmd_down >"$CASE_DIR/down-second.log" 2>&1; then
    check "case8 第二次 cmd_down 退出 0" true
else
    check "case8 第二次 cmd_down 退出 0" false
fi
check "case8 第二次未新增 rm" exactly_one_rm
printf '第二次 down 输出:\n'; sed 's/^/  /' "$CASE_DIR/down-second.log"

# ---------------------------------------------------------------------------
printf '\n-- case 9（补充）：up 时容器不存在 → 本脚本创建并记录 created_by_script=1 --\n'
begin_case case9
STUB_CONTAINER_EXISTS=0
STUB_CONTAINER_ID="stub-id-newly-created"
if start_postgres >"$CASE_DIR/start.log" 2>&1; then
    check "case9 start_postgres 退出 0" true
else
    check "case9 start_postgres 退出 0" false
fi
check "case9 记录名正确" test "$(ownership_get pg_container_name)" = "$E2E_PG_CONTAINER"
check "case9 记录创建 ID" test "$(ownership_get pg_container_id)" = "stub-id-newly-created"
check "case9 记录 created_by_script=1" test "$(ownership_get pg_created_by_script)" = "1"
check "case9 调用了 docker run" grep -q '^run -d --name ' "$CALLS"
if cmd_down; then check "case9 down 退出 0" true; else check "case9 down 退出 0" false; fi
check "case9 自建容器恰好一次 rm" exactly_one_rm
printf 'start 输出:\n'; sed 's/^/  /' "$CASE_DIR/start.log"
printf 'calls:\n'; sed 's/^/  /' "$CALLS"

# ---------------------------------------------------------------------------
printf '\n-- case 10（补充）：up 时同名容器已存在且无记录 → 借用以 created_by_script=0 记录 --\n'
begin_case case10
if start_postgres >"$CASE_DIR/start.log" 2>&1; then
    check "case10 start_postgres 退出 0" true
else
    check "case10 start_postgres 退出 0" false
fi
check "case10 记录 created_by_script=0" test "$(ownership_get pg_created_by_script)" = "0"
check "case10 未调用 docker run" bash -c '! grep -q "^run " "$1"' _ "$CALLS"
if cmd_down; then check "case10 down 退出 0" true; else check "case10 down 退出 0" false; fi
check "case10 借用容器未被 rm" no_rm
printf 'start 输出:\n'; sed 's/^/  /' "$CASE_DIR/start.log"

# ---------------------------------------------------------------------------
printf '\n-- case 11（补充）：重复 up 不把已有自建归属覆盖为 0/新 ID --\n'
begin_case case11
STUB_CONTAINER_ID="stub-id-first-owner"
write_container_ownership "$E2E_PG_CONTAINER" "stub-id-first-owner" 1
if start_postgres >"$CASE_DIR/start.log" 2>&1; then
    check "case11 重复 start_postgres 退出 0" true
else
    check "case11 重复 start_postgres 退出 0" false
fi
check "case11 归属仍为 created_by_script=1" test "$(ownership_get pg_created_by_script)" = "1"
check "case11 归属 ID 未被覆盖" test "$(ownership_get pg_container_id)" = "stub-id-first-owner"
if cmd_down; then check "case11 down 退出 0" true; else check "case11 down 退出 0" false; fi
check "case11 自建容器被删除" exactly_one_rm
printf 'start 输出:\n'; sed 's/^/  /' "$CASE_DIR/start.log"

# ---------------------------------------------------------------------------
printf '\n-- case 12（补充）：up 时记录存在但当前 ID 已变化 → 不接管、不覆盖记录、down 不 rm --\n'
begin_case case12
STUB_CONTAINER_ID="stub-id-replaced"
write_container_ownership "$E2E_PG_CONTAINER" "stub-id-original" 1
if start_postgres >"$CASE_DIR/start.log" 2>&1; then
    check "case12 start_postgres 退出 0" true
else
    check "case12 start_postgres 退出 0" false
fi
check "case12 归属记录 ID 未被覆盖" test "$(ownership_get pg_container_id)" = "stub-id-original"
check "case12 归属仍为 created_by_script=1" test "$(ownership_get pg_created_by_script)" = "1"
check "case12 日志说明不接管" grep -q "不接管" "$CASE_DIR/start.log"
if cmd_down; then check "case12 down 退出 0" true; else check "case12 down 退出 0" false; fi
check "case12 不同 ID 容器未被 rm" no_rm
printf 'start 输出:\n'; sed 's/^/  /' "$CASE_DIR/start.log"

# ---------------------------------------------------------------------------
printf '\n-- case 13（补充）：status 输出归属信息且不改变退出码语义 --\n'
begin_case case13
STUB_CONTAINER_ID="stub-id-status"
write_container_ownership "$E2E_PG_CONTAINER" "stub-id-status" 1
# 用几乎必然未监听的端口，避免探到宿主上真实服务而影响退出码断言。
E2E_API_PORT=1
E2E_RUNTIME_PORT=2
status_out="$(cmd_status 2>&1)" && status_rc=0 || status_rc=$?
printf '%s\n' "$status_out" | grep -q "created_by_script=1，容器 ID 与记录一致" \
    && check "case13 status 输出归属与 ID 匹配信息" true \
    || check "case13 status 输出归属与 ID 匹配信息" false
printf '%s\n' "$status_out" | grep -q "结论：" \
    && check "case13 status 仍输出结论行" true \
    || check "case13 status 仍输出结论行" false
# 替身环境下 18080/18091 未监听、worker 未运行，degraded 返回 1 是既有语义。
check "case13 status 退出码为既有 degraded 语义 1" test "$status_rc" = "1"
printf 'status 输出:\n'; printf '%s\n' "$status_out" | sed 's/^/  /'

# ---------------------------------------------------------------------------
printf '\n== 结果：PASS=%d FAIL=%d ==\n' "$PASS" "$FAIL"
if [ "$FAIL" -ne 0 ]; then
    exit 1
fi
exit 0
