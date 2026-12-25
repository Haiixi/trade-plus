#!/usr/bin/env bash
# R4-2 / F-06 隔离约束替身测试：paper_lifecycle_env.sh 的归属登记与清理只认不可变完整容器 ID。
#
# 全部 docker 调用由本脚本内的 docker() 替身接管，替身只维护内存/文件状态并记录参数，
# 绝不接触真实容器；进程用例只启动本脚本自己的 `sleep` 子进程，并只对自己创建的进程发送信号。
#
# 每个用例输出三项实际身份：
#   creation_id —— docker run 返回并用于登记的容器 ID
#   inspect_ids —— 按 ID 查询（docker inspect -f ... <64位ID>）时传入的 ID 序列
#   rm_target   —— 实际 docker rm -f 的目标序列
# 据此区分错误归属发生在登记阶段（记录 ID ≠ 创建 ID）还是删除阶段（rm 目标 ≠ 已核对 ID）。
#
# 用法：bash pir/2026-12-13-001-crypto-trade-lifecycle/iterations/004/evidence/r4-2-stub-test.sh
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../../../.." && pwd)"
SCRIPT="$REPO_ROOT/scripts/e2e/paper_lifecycle_env.sh"
[ -f "$SCRIPT" ] || { echo "FAIL 找不到被测脚本：$SCRIPT"; exit 1; }

WORK_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/tradepulse-r42.XXXXXX")"
PASS=0
FAIL=0
CHILD_PIDS=()
CASE_DIR=""
STUB_DIR=""
E2E_RUN_DIR=""

# 真实 64 位小写十六进制 ID（十进制数字本身是合法十六进制字符，长度 64）。
ID_A="$(printf '%064d' 111)"
ID_B="$(printf '%064d' 222)"
ID_C="$(printf '%064d' 333)"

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

# —— 替身状态文件：ID→名称、名称→ID 由 `ID NAME` 行维护（名称用 `-` 表示无名称）——

stub_state_file() { printf '%s/state' "$STUB_DIR"; }

stub_remove_id() {
    local id="$1" f
    f="$(stub_state_file)"
    [ -f "$f" ] || return 0
    grep -v "^${id} " "$f" >"$f.tmp" 2>/dev/null || true
    mv "$f.tmp" "$f"
}

stub_remove_name() {
    local name="$1" f
    f="$(stub_state_file)"
    [ -f "$f" ] || return 0
    grep -v " ${name}\$" "$f" >"$f.tmp" 2>/dev/null || true
    mv "$f.tmp" "$f"
}

stub_add_container() {
    # stub_add_container <id> <name>
    local id="$1" name="${2:--}"
    stub_remove_id "$id"
    [ "$name" = "-" ] || stub_remove_name "$name"
    printf '%s %s\n' "$id" "$name" >>"$(stub_state_file)"
}

stub_clear_name() {
    # 保留容器但去掉名称：用于模拟原容器被改名后仍存在。
    local id="$1"
    stub_remove_id "$id"
    printf '%s -\n' "$id" >>"$(stub_state_file)"
}

stub_id_exists() {
    local f
    f="$(stub_state_file)"
    [ -f "$f" ] || return 1
    awk -v id="$1" '$1 == id { found = 1 } END { exit !found }' "$f"
}

stub_name_to_id() {
    local f
    f="$(stub_state_file)"
    [ -f "$f" ] || return 0
    awk -v n="$1" '$2 == n { print $1; exit }' "$f"
}

stub_id_to_name() {
    local f
    f="$(stub_state_file)"
    [ -f "$f" ] || return 0
    awk -v id="$1" '$1 == id { print $2; exit }' "$f"
}

# —— Docker 替身：维护状态、记录调用，绝不执行真实 docker ——
docker() {
    # 记录调用时脱敏口令类参数（本测试用到的都是脚本内本地开发缺省值，也不应写入证据）。
    printf 'argv: %s\n' "$*" \
        | sed -E -e 's/(PGPASSWORD=)[^[:space:]]+/\1***/g' \
            -e 's/(POSTGRES_PASSWORD=)[^[:space:]]+/\1***/g' \
            -e 's/(sandbox_password=)[^[:space:]]+/\1***/g' \
            -e 's/(executor_password=)[^[:space:]]+/\1***/g' >>"$STUB_CALLS"
    local sub="${1:-}"
    case "$sub" in
        inspect)
            local fmt="" target id=""
            if [ "${2:-}" = "-f" ]; then
                fmt="${3:-}"
                target="${4:-}"
            else
                target="${2:-}"
            fi
            case "$fmt" in
                *"State.Running"*) printf 'true\n'; return 0 ;;
                *"State.Status"*) printf 'running\n'; return 0 ;;
            esac
            if [[ "$target" =~ ^[0-9a-f]{64}$ ]]; then
                printf '%s\n' "$target" >>"$STUB_INSPECT_IDS"
            fi
            if stub_id_exists "$target"; then
                id="$target"
            else
                id="$(stub_name_to_id "$target")"
                [ -n "$id" ] || return 1
            fi
            case "$fmt" in
                *".Id"*".Name"*) printf '%s /%s\n' "$id" "$(stub_id_to_name "$id")" ;;
                *".Id"*) printf '%s\n' "$id" ;;
                "") : ;;
                *) return 1 ;;
            esac
            if [ -n "${STUB_HOOK_AFTER_INSPECT:-}" ]; then
                eval "$STUB_HOOK_AFTER_INSPECT"
            fi
            return 0
            ;;
        run)
            local name="" i out
            local -a args=("$@")
            for ((i = 1; i < ${#args[@]}; i++)); do
                if [ "${args[i]}" = "--name" ]; then
                    name="${args[i + 1]:-}"
                fi
            done
            if [ "${STUB_RUN_OUTPUT_SET:-0}" = "1" ]; then
                out="$STUB_RUN_OUTPUT"
            else
                out="${STUB_AUTO_ID:-$ID_A}"
            fi
            printf '%s\n' "$out" >>"$STUB_RUN_OUTPUTS"
            if [[ "$out" =~ ^[0-9a-f]{64}$ ]]; then
                stub_add_container "$out" "$name"
            fi
            printf '%s\n' "$out"
            if [ -n "${STUB_HOOK_AFTER_RUN:-}" ]; then
                eval "$STUB_HOOK_AFTER_RUN"
            fi
            return 0
            ;;
        rm)
            local target="${!#}"
            if [ -n "${STUB_HOOK_BEFORE_RM:-}" ]; then
                eval "$STUB_HOOK_BEFORE_RM"
            fi
            printf '%s\n' "$target" >>"$STUB_RM_TARGETS"
            local rid=""
            if stub_id_exists "$target"; then
                rid="$target"
            else
                rid="$(stub_name_to_id "$target")"
            fi
            if [ "${STUB_RM_FAIL_MODE:-ok}" = "fail_disappear" ]; then
                [ -n "$rid" ] && stub_remove_id "$rid"
                return 1
            fi
            [ -n "$rid" ] && stub_remove_id "$rid"
            return 0
            ;;
        start)
            return 0
            ;;
        port)
            return 0
            ;;
        exec)
            local -a ea=("$@")
            local i=1 a target=""
            while [ "$i" -lt "${#ea[@]}" ]; do
                a="${ea[i]}"
                case "$a" in
                    -e) i=$((i + 2)); continue ;;
                    -i | -t | -it) i=$((i + 1)); continue ;;
                    --) i=$((i + 1)); break ;;
                    -*) i=$((i + 1)); continue ;;
                esac
                target="$a"
                break
            done
            printf '%s\n' "$target" >>"$STUB_EXEC_TARGETS"
            if printf '%s\n' "$*" | grep -q 'pg_roles'; then
                printf '2\n'
            elif printf '%s\n' "$*" | grep -qE 'FROM (candles|orders)'; then
                printf '1\n'
            fi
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
    STUB_DIR="$CASE_DIR/stub"
    mkdir -p "$STUB_DIR"
    : >"$STUB_DIR/state"
    : >"$STUB_DIR/calls"
    : >"$STUB_DIR/inspect_ids"
    : >"$STUB_DIR/rm_targets"
    : >"$STUB_DIR/exec_targets"
    : >"$STUB_DIR/run_outputs"
    STUB_CALLS="$STUB_DIR/calls"
    STUB_INSPECT_IDS="$STUB_DIR/inspect_ids"
    STUB_RM_TARGETS="$STUB_DIR/rm_targets"
    STUB_EXEC_TARGETS="$STUB_DIR/exec_targets"
    STUB_RUN_OUTPUTS="$STUB_DIR/run_outputs"
    STUB_RUN_OUTPUT_SET=0
    STUB_RUN_OUTPUT=""
    STUB_RM_FAIL_MODE=ok
    STUB_HOOK_AFTER_RUN=""
    STUB_HOOK_AFTER_INSPECT=""
    STUB_HOOK_BEFORE_RM=""
    STUB_AUTO_ID="$ID_A"
    E2E_RUN_DIR="$CASE_DIR/run"
    mkdir -p "$E2E_RUN_DIR"
    E2E_PG_CONTAINER="r4-2-paper-db"
    # shellcheck disable=SC1090
    source "$SCRIPT" # 仅加载函数与变量；文件末尾的 main 有 source 守卫，不会执行。
    set +e              # 被测脚本会开启 errexit，测试断言需要容错。
}

write_ownership() {
    # write_ownership <记录容器名> <记录 ID> <created_by_script>
    local name="$1" id="$2" owner="$3"
    (
        umask 077
        printf 'pg_container_name=%s\npg_container_id=%s\npg_created_by_script=%s\n' \
            "$name" "$id" "$owner" >"$E2E_OWNERSHIP_FILE"
    )
}

join_file() {
    local f="$1"
    if [ -s "$f" ]; then
        paste -sd, "$f"
    else
        printf '<none>'
    fi
}

report_identity() {
    printf '  creation_id=%s\n' "$(tail -n 1 "$STUB_RUN_OUTPUTS" 2>/dev/null || true)"
    printf '  inspect_ids=%s\n' "$(join_file "$STUB_INSPECT_IDS")"
    printf '  rm_target=%s\n' "$(join_file "$STUB_RM_TARGETS")"
    printf '  docker_calls:\n'
    sed 's/^/    /' "$STUB_CALLS"
}

record_cleared() {
    [ -z "$(ownership_get pg_container_name || true)" ] \
        && [ -z "$(ownership_get pg_container_id || true)" ] \
        && [ -z "$(ownership_get pg_created_by_script || true)" ]
}

rm_count() { wc -l <"$STUB_RM_TARGETS" | tr -d ' '; }
no_rm() { [ "$(rm_count)" = "0" ]; }
rm_is_id() { [ "$(rm_count)" = "1" ] && [ "$(cat "$STUB_RM_TARGETS")" = "$1" ]; }
no_rm_by_name() { ! grep -qx "$E2E_PG_CONTAINER" "$STUB_RM_TARGETS"; }
alive() { kill -0 "$1" 2>/dev/null; }
dead() { ! kill -0 "$1" 2>/dev/null; }

printf '== R4-2 容器归属与不可变 ID 替身测试 ==\n'
printf 'repo   : %s\n' "$REPO_ROOT"
printf 'script : %s\n' "$SCRIPT"
printf 'work   : %s\n' "$WORK_ROOT"

# ---------------------------------------------------------------------------
printf '\n-- case 1：无归属记录 + 同名容器存在 → 不 rm，且不按 ID 查询 --\n'
begin_case case1
stub_add_container "$ID_C" "$E2E_PG_CONTAINER"
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case1 cmd_down 退出 0" true; else check "case1 cmd_down 退出 0" false; fi
check "case1 未调用 rm" no_rm
check "case1 未按 ID 查询任何容器" test -z "$(cat "$STUB_INSPECT_IDS")"
check "case1 同名容器仍存在" stub_id_exists "$ID_C"
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 2：借用（created_by_script=0）→ 不 rm --\n'
begin_case case2
stub_add_container "$ID_C" "$E2E_PG_CONTAINER"
write_ownership "$E2E_PG_CONTAINER" "$ID_C" 0
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case2 cmd_down 退出 0" true; else check "case2 cmd_down 退出 0" false; fi
check "case2 未调用 rm" no_rm
check "case2 未按 ID 查询任何容器" test -z "$(cat "$STUB_INSPECT_IDS")"
check "case2 借用容器仍存在" stub_id_exists "$ID_C"
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 3：原容器 ID 已消失、名称现指向替换者 → 不 rm，替换者仍在 --\n'
begin_case case3
stub_add_container "$ID_B" "$E2E_PG_CONTAINER"
write_ownership "$E2E_PG_CONTAINER" "$ID_A" 1
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case3 cmd_down 退出 0" true; else check "case3 cmd_down 退出 0" false; fi
check "case3 未调用 rm" no_rm
check "case3 按记录 ID 查询原容器" test "$(cat "$STUB_INSPECT_IDS")" = "$ID_A"
check "case3 替换者仍存在" stub_id_exists "$ID_B"
check "case3 归属记录保留" test "$(ownership_get pg_container_id || true)" = "$ID_A"
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 4：记录 ID 仍存在但已改名，名称指向替换者 → 不 rm，记录保留 --\n'
begin_case case4
stub_add_container "$ID_A" "renamed-owned-container"
stub_add_container "$ID_B" "$E2E_PG_CONTAINER"
write_ownership "$E2E_PG_CONTAINER" "$ID_A" 1
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case4 cmd_down 退出 0" true; else check "case4 cmd_down 退出 0" false; fi
check "case4 未调用 rm" no_rm
check "case4 按记录 ID 查询" test "$(cat "$STUB_INSPECT_IDS")" = "$ID_A"
check "case4 改名后的原容器仍在" stub_id_exists "$ID_A"
check "case4 替换者仍在" stub_id_exists "$ID_B"
check "case4 归属记录保留" test "$(ownership_get pg_container_id || true)" = "$ID_A"
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 5：正常清理：start_postgres 新建 → 记录创建 ID；down 恰一次 rm -f 该 ID；记录清空 --\n'
begin_case case5
stub_add_container "$ID_B" "unrelated-container"
STUB_AUTO_ID="$ID_A"
if start_postgres >"$CASE_DIR/start.log" 2>&1; then check "case5 start_postgres 退出 0" true; else check "case5 start_postgres 退出 0" false; fi
check "case5 创建 ID 取自 docker run 返回值" test "$(tail -n 1 "$STUB_RUN_OUTPUTS")" = "$ID_A"
check "case5 归属记录 ID 等于创建 ID" test "$(ownership_get pg_container_id || true)" = "$ID_A"
check "case5 归属 created_by_script=1" test "$(ownership_get pg_created_by_script || true)" = "1"
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case5 cmd_down 退出 0" true; else check "case5 cmd_down 退出 0" false; fi
check "case5 恰好一次 rm" test "$(rm_count)" = "1"
check "case5 rm 目标为已核对的创建 ID" rm_is_id "$ID_A"
check "case5 归属记录已清空" record_cleared
check "case5 无关容器不受影响" stub_id_exists "$ID_B"
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 6：删除前替换（inspect 后、rm 前名称改指替换者）→ rm 目标仍是原 ID --\n'
begin_case case6
stub_add_container "$ID_A" "$E2E_PG_CONTAINER"
stub_add_container "$ID_B" "replacement-other"
write_ownership "$E2E_PG_CONTAINER" "$ID_A" 1
STUB_HOOK_AFTER_INSPECT="stub_clear_name $ID_A; stub_add_container $ID_B $E2E_PG_CONTAINER"
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case6 cmd_down 退出 0" true; else check "case6 cmd_down 退出 0" false; fi
check "case6 按记录 ID 查询" test "$(cat "$STUB_INSPECT_IDS")" = "$ID_A"
check "case6 恰好一次 rm 且目标为原 ID" rm_is_id "$ID_A"
check "case6 不存在按名称的 rm" no_rm_by_name
check "case6 替换者仍存在" stub_id_exists "$ID_B"
check "case6 归属记录已清空" record_cleared
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 6b：rm 调用前一刻名称改指替换者 → rm 目标仍是原 ID，替换者仍在 --\n'
begin_case case6b
stub_add_container "$ID_A" "$E2E_PG_CONTAINER"
stub_add_container "$ID_B" "replacement-other"
write_ownership "$E2E_PG_CONTAINER" "$ID_A" 1
STUB_HOOK_BEFORE_RM="stub_clear_name $ID_A; stub_add_container $ID_B $E2E_PG_CONTAINER"
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case6b cmd_down 退出 0" true; else check "case6b cmd_down 退出 0" false; fi
check "case6b 按记录 ID 查询" test "$(cat "$STUB_INSPECT_IDS")" = "$ID_A"
check "case6b 恰好一次 rm 且目标为原 ID" rm_is_id "$ID_A"
check "case6b 不存在按名称的 rm" no_rm_by_name
check "case6b 替换者仍存在" stub_id_exists "$ID_B"
check "case6b 归属记录已清空" record_cleared
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 7：创建后替换（run 返回 A，随后名称改指 B）→ 登记 A；后续 exec 目标为 A；down 不 rm --\n'
begin_case case7
STUB_AUTO_ID="$ID_A"
STUB_HOOK_AFTER_RUN="stub_remove_id $ID_A; stub_add_container $ID_B $E2E_PG_CONTAINER"
if start_postgres >"$CASE_DIR/start.log" 2>&1; then check "case7 start_postgres 退出 0" true; else check "case7 start_postgres 退出 0" false; fi
check "case7 创建 ID 为 run 返回值 A" test "$(tail -n 1 "$STUB_RUN_OUTPUTS")" = "$ID_A"
check "case7 登记的 ID 是 A 而不是替换者 B" test "$(ownership_get pg_container_id || true)" = "$ID_A"
check "case7 up 内 exec 目标全部为 A" test "$(sort -u "$STUB_EXEC_TARGETS")" = "$ID_A"
if install_runtime_roles >"$CASE_DIR/roles.log" 2>&1; then check "case7 install_runtime_roles 退出 0" true; else check "case7 install_runtime_roles 退出 0" false; fi
check "case7 角色阶段 exec 目标仍全部为 A" test "$(sort -u "$STUB_EXEC_TARGETS")" = "$ID_A"
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case7 cmd_down 退出 0" true; else check "case7 cmd_down 退出 0" false; fi
check "case7 down 未 rm" no_rm
check "case7 替换者 B 仍存在" stub_id_exists "$ID_B"
check "case7 归属记录保留供核对" test "$(ownership_get pg_container_id || true)" = "$ID_A"
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 8：docker run 输出不是完整 ID（空/短 ID/垃圾文本）→ 不登记、非零退出、之后无按名称操作 --\n'
for variant in empty short garbage; do
    begin_case "case8_$variant"
    STUB_RUN_OUTPUT_SET=1
    case "$variant" in
        empty) STUB_RUN_OUTPUT="" ;;
        short) STUB_RUN_OUTPUT="abc123" ;;
        garbage) STUB_RUN_OUTPUT="container created garbage text" ;;
    esac
    (start_postgres) >"$CASE_DIR/start.log" 2>&1
    rc=$?
    check "case8-$variant start_postgres 非零退出（实际 $rc）" test "$rc" -ne 0
    check "case8-$variant 未登记归属" test -z "$(ownership_get pg_container_id || true)"
    check "case8-$variant 日志提示无法确认不可变身份" grep -q "无法确认不可变身份" "$CASE_DIR/start.log"
    check "case8-$variant 只调用一次 docker run" test "$(grep -c '^argv: run ' "$STUB_CALLS")" = "1"
    check "case8-$variant run 之后无任何 docker 调用" test -z "$(awk 'f { print } /^argv: run / { f = 1 }' "$STUB_CALLS")"
    report_identity
done

# ---------------------------------------------------------------------------
printf '\n-- case 9：归属记录 ID 非完整十六进制（旧记录）→ 不 rm，绝不回退按名称删除 --\n'
begin_case case9
stub_add_container "$ID_A" "$E2E_PG_CONTAINER"
write_ownership "$E2E_PG_CONTAINER" "owned-id" 1
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case9 cmd_down 退出 0" true; else check "case9 cmd_down 退出 0" false; fi
check "case9 未调用 rm" no_rm
check "case9 未按 ID 查询（记录 ID 无效，查询前即跳过）" test -z "$(cat "$STUB_INSPECT_IDS")"
check "case9 容器仍存在" stub_id_exists "$ID_A"
check "case9 归属记录保留" test "$(ownership_get pg_container_id || true)" = "owned-id"
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 10：重复 cmd_down → 幂等，第二次无新增 rm，退出 0 --\n'
begin_case case10
stub_add_container "$ID_A" "$E2E_PG_CONTAINER"
write_ownership "$E2E_PG_CONTAINER" "$ID_A" 1
if cmd_down >"$CASE_DIR/down1.log" 2>&1; then check "case10 第一次 cmd_down 退出 0" true; else check "case10 第一次 cmd_down 退出 0" false; fi
check "case10 第一次恰好一次 rm" rm_is_id "$ID_A"
if cmd_down >"$CASE_DIR/down2.log" 2>&1; then check "case10 第二次 cmd_down 退出 0" true; else check "case10 第二次 cmd_down 退出 0" false; fi
check "case10 第二次无新增 rm" test "$(rm_count)" = "1"
check "case10 记录仍为空" record_cleared
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 11：rm 失败但原 ID 已消失 → 视为已清理，退出 0，记录清空 --\n'
begin_case case11
stub_add_container "$ID_A" "$E2E_PG_CONTAINER"
write_ownership "$E2E_PG_CONTAINER" "$ID_A" 1
STUB_RM_FAIL_MODE=fail_disappear
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case11 cmd_down 退出 0" true; else check "case11 cmd_down 退出 0" false; fi
check "case11 rm 目标为记录 ID" rm_is_id "$ID_A"
check "case11 不存在按名称的 rm" no_rm_by_name
check "case11 归属记录已清空" record_cleared
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 12a：starttime 与记录不符 → 不 kill --\n'
begin_case case12a
sleep 300 &
pid=$!
CHILD_PIDS+=("$pid")
printf '%s\n' "$pid" >"$EXECUTION_PID_FILE"
ownership_set execution_pid "$pid"
ownership_set execution_starttime 999999999
ownership_set execution_cmd sleep
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case12a cmd_down 退出 0" true; else check "case12a cmd_down 退出 0" false; fi
check "case12a starttime 不符的进程仍存活" alive "$pid"
kill -TERM "$pid" 2>/dev/null || true
wait "$pid" 2>/dev/null || true
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 12b：cmdline 不含期望片段 → 不 kill --\n'
begin_case case12b
sleep 300 &
pid=$!
CHILD_PIDS+=("$pid")
printf '%s\n' "$pid" >"$EXECUTION_PID_FILE"
record_process_ownership execution "$EXECUTION_PID_FILE" "r4-2-fragment-not-in-cmdline"
check "case12b 已记录真实 starttime" test "$(ownership_get execution_starttime || true)" = "$(proc_starttime "$pid")"
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case12b cmd_down 退出 0" true; else check "case12b cmd_down 退出 0" false; fi
check "case12b 命令不符的进程仍存活" alive "$pid"
kill -TERM "$pid" 2>/dev/null || true
wait "$pid" 2>/dev/null || true
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 12c：starttime + cmdline 完全匹配 → TERM 生效 --\n'
begin_case case12c
sleep 300 &
pid=$!
CHILD_PIDS+=("$pid")
printf '%s\n' "$pid" >"$EXECUTION_PID_FILE"
record_process_ownership execution "$EXECUTION_PID_FILE" "sleep"
check "case12c 归属记录 starttime 匹配" test "$(ownership_get execution_starttime || true)" = "$(proc_starttime "$pid")"
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case12c cmd_down 退出 0" true; else check "case12c cmd_down 退出 0" false; fi
check "case12c 自建进程已被停止" dead "$pid"
wait "$pid" 2>/dev/null || true
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 13a：重复 up 不把已有自建归属覆盖为 0 或别的 ID --\n'
begin_case case13a
stub_add_container "$ID_A" "$E2E_PG_CONTAINER"
write_ownership "$E2E_PG_CONTAINER" "$ID_A" 1
if start_postgres >"$CASE_DIR/start.log" 2>&1; then check "case13a 重复 start_postgres 退出 0" true; else check "case13a 重复 start_postgres 退出 0" false; fi
check "case13a created_by_script 仍为 1" test "$(ownership_get pg_created_by_script || true)" = "1"
check "case13a 归属 ID 未被覆盖" test "$(ownership_get pg_container_id || true)" = "$ID_A"
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 13b：up 时同名容器已存在且无记录 → 记为借用；down 保留 --\n'
begin_case case13b
stub_add_container "$ID_B" "$E2E_PG_CONTAINER"
if start_postgres >"$CASE_DIR/start.log" 2>&1; then check "case13b start_postgres 退出 0" true; else check "case13b start_postgres 退出 0" false; fi
check "case13b 记为借用 created_by_script=0" test "$(ownership_get pg_created_by_script || true)" = "0"
check "case13b 未调用 docker run" test "$(grep -c '^argv: run ' "$STUB_CALLS")" = "0"
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case13b cmd_down 退出 0" true; else check "case13b cmd_down 退出 0" false; fi
check "case13b 借用容器未被 rm" no_rm
check "case13b 借用容器仍存在" stub_id_exists "$ID_B"
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 13c：up 时记录存在但当前名称对应 ID 已变 → 不接管、不覆盖记录、down 不 rm --\n'
begin_case case13c
stub_add_container "$ID_B" "$E2E_PG_CONTAINER"
write_ownership "$E2E_PG_CONTAINER" "$ID_A" 1
if start_postgres >"$CASE_DIR/start.log" 2>&1; then check "case13c start_postgres 退出 0" true; else check "case13c start_postgres 退出 0" false; fi
check "case13c 日志说明不接管" grep -q "不接管" "$CASE_DIR/start.log"
check "case13c 归属 ID 未被覆盖" test "$(ownership_get pg_container_id || true)" = "$ID_A"
check "case13c 归属仍为 created_by_script=1" test "$(ownership_get pg_created_by_script || true)" = "1"
if cmd_down >"$CASE_DIR/down.log" 2>&1; then check "case13c cmd_down 退出 0" true; else check "case13c cmd_down 退出 0" false; fi
check "case13c down 未 rm" no_rm
check "case13c 替换者仍存在" stub_id_exists "$ID_B"
check "case13c 归属记录保留" test "$(ownership_get pg_container_id || true)" = "$ID_A"
report_identity

# ---------------------------------------------------------------------------
printf '\n-- case 14：bash -n 与 --help（帮助文案含不可变 ID 语义）--\n'
begin_case case14
if bash -n "$SCRIPT" >"$CASE_DIR/syntax.log" 2>&1; then check "case14 bash -n 退出 0" true; else check "case14 bash -n 退出 0" false; fi
if (cd "$REPO_ROOT" && bash "$SCRIPT" --help) >"$CASE_DIR/help.log" 2>&1; then
    check "case14 --help 退出 0" true
else
    check "case14 --help 退出 0" false
fi
check "case14 帮助文案包含『不可变 ID』" grep -q "不可变 ID" "$CASE_DIR/help.log"

# ---------------------------------------------------------------------------
printf '\n== 结果：PASS=%d FAIL=%d ==\n' "$PASS" "$FAIL"
if [ "$FAIL" -ne 0 ]; then
    exit 1
fi
exit 0
