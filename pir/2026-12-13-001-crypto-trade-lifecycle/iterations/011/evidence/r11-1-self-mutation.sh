#!/usr/bin/env bash
# 第 11 轮自变异校验（仅在 /tmp 一次性副本中改实现，验证新增测试会失败；仓库源码不动）。
# 输出同目录 r11-1-self-mutation.txt。
set -uo pipefail
REPO=/root/workspace/projects/trade-pulse
EV="$REPO/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/011/evidence"
MOD=tradepulse-bootstrap
MUT=/tmp/pir-r11-mutation
export PAPER_ENGINE_PYTHON="$REPO/runtime/python/.venv/bin/python"

PRISTINE=/tmp/pir-r11-mutation-pristine
snapshot_pristine() {
    rm -rf "$PRISTINE"
    mkdir -p "$PRISTINE"
    cp "$REPO/pom.xml" "$PRISTINE/pom.xml"
    rsync -a --exclude target "$REPO/$MOD/" "$PRISTINE/$MOD/"
}

reset_copy() {
    rm -rf "$MUT"
    mkdir -p "$MUT/$MOD" "$MUT/runtime"
    cp "$REPO/pom.xml" "$MUT/pom.xml"
    cp "$REPO/$MOD/pom.xml" "$MUT/$MOD/pom.xml"
    rsync -a --exclude target "$REPO/$MOD/" "$MUT/$MOD/"
    rsync -a --exclude .venv --exclude __pycache__ --exclude .pytest_cache "$REPO/runtime/python/" "$MUT/runtime/python/"
}

run_case() {
    local label="$1" patched_file="$2" from="$3" to="$4" test_expr="$5"
    reset_copy
    python3 - "$MUT/$patched_file" "$from" "$to" <<'PY'
import sys
path, old, new = sys.argv[1], sys.argv[2], sys.argv[3]
s = open(path, encoding="utf-8").read()
if s.count(old) != 1:
    raise SystemExit(f"mutation anchor count={s.count(old)} in {path}")
open(path, "w", encoding="utf-8").write(s.replace(old, new))
PY
    local patch_rc=$?
    echo "=== 变异 ${label} (${patched_file}) ==="
    echo "pattern: $(echo "$from" | head -1)"
    if [ "$patch_rc" -ne 0 ]; then echo "patch failed"; return 1; fi
    (cd "$MUT" && mvn -o -B -pl "$MOD" -Dtest="$test_expr" -DfailIfNoTests=false test) > "/tmp/r11-mut-${label}.log" 2>&1
    local rc=$?
    echo "cmd: mvn -o -B -pl $MOD -Dtest=$test_expr test"
    echo "mvn exit=$rc (期望非 0)"
    grep -E "Tests run:.*in com|Tests run: [0-9]+, Failures|<<< (FAILURE|ERROR)|^\[ERROR\]   [a-zA-Z]" "/tmp/r11-mut-${label}.log" \
        | sed -E 's/\x1b\[[0-9;]*m//g' | cut -c1-260 | head -12
    return 0
}

{
    snapshot_pristine
    echo "== R11 第 11 轮自变异校验（仓库源码未改动，全部在 $MUT 一次性副本） =="
    echo "start $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    run_case A "$MOD/src/main/java/com/tradepulse/account/service/AccountManagementService.java" \
        'int importedSubscriptions =
                tradeTaskService.importRunningSubscriptionsOnFreeze(account.getUserId(), account);' \
        'int importedSubscriptions = 0;' \
        "TradeTaskFreezeLegacyImportCoverageApiTest#r11a_noListAccessFreezeUnfreezeSignalKeepsPaused"
    run_case B "$MOD/src/main/java/com/tradepulse/trade/service/TradeTaskService.java" \
        '        if (subscription == null || !userId.equals(subscription.getUserId())) {
            return false;
        }
        ImportCandidate candidate = resolveImportCandidate(userId, subscription);' \
        '        if (subscription == null || !userId.equals(subscription.getUserId())) {
            return false;
        }
        if (taskRepository.existsBySubscriptionId(subscriptionId)) {
            return false;
        }
        ImportCandidate candidate = resolveImportCandidate(userId, subscription);' \
        "TradeTaskFreezeLegacyImportCoverageApiTest#r11b_listOnlyAfterUnfreezeStaysPausedAndIsIdempotent"
    run_case C "$MOD/src/main/java/com/tradepulse/subscription/service/StrategySubscriptionService.java" \
        '        if (Account.STATUS_FROZEN.equals(account.getStatus())) {' \
        '        if (false && Account.STATUS_FROZEN.equals(account.getStatus())) {' \
        "TradeTaskFreezeLegacyImportCoverageApiTest#r11i_oldEntryRejectsRunningConfigWhileFrozen"
    run_case D "$MOD/src/main/java/com/tradepulse/trade/service/TradeTaskService.java" \
        '            createImportedTask(userId, candidate, true);' \
        '            createImportedTask(userId, candidate, false);' \
        "TradeTaskFreezeLegacyImportCoverageApiTest#r11a_noListAccessFreezeUnfreezeSignalKeepsPaused"
    run_case E "$MOD/src/main/java/com/tradepulse/trade/service/TradeTaskService.java" \
        '            } catch (DataIntegrityViolationException ex) {
                throw conflict("交易正在被并发创建，请刷新后重试冻结");
            }' \
        '            } catch (DataIntegrityViolationException ex) {
                throw ex;
            }' \
        "TradeTaskFreezeLegacyImportCoverageApiTest#r11l_uniqueConflictDuringFreezeReturns409AndRollsBack"
    echo "end $(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$EV/r11-1-self-mutation.txt" 2>&1

# 仓库源码校验：与脚本开头快照逐文件比较，确认未被上述流程改动
echo "repo src vs pristine diff count=$(diff -rq "$PRISTINE/$MOD/src" "$REPO/$MOD/src" | wc -l)" >> "$EV/r11-1-self-mutation.txt"
rm -rf "$MUT" "$PRISTINE"
