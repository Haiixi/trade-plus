#!/usr/bin/env bash
# 第 11 轮受影响 Java 测试：账户 / 订阅 / 交易 / 计划 / 撮合（一次性副本，不在仓库内运行 Maven）。
# 输出同目录 r11-1-java-affected.txt。
set -uo pipefail
REPO=/root/workspace/projects/trade-pulse
EV="$REPO/pir/2026-12-13-001-crypto-trade-lifecycle/iterations/011/evidence"
MOD=tradepulse-bootstrap
BUILD=/tmp/pir-r11-test-build
TESTS=AccountManagementApiTest,SubscriptionApiTest,TradeTaskApiTest,TradeTaskBatchServiceTest,TradeTaskCopyServiceTest,TradeTaskExportServiceTest,TradeTaskBacktestServiceTest,TradeTaskScheduleTest,TradeTaskScheduleJobTest,TradeTaskQueryServiceListCacheTest,TradeTaskDiagnosisServiceTest,TradeTaskSharedBucketBackfillTest,TradeTaskStatusResolverTest,ExecutionModeLinkageApiTest,ExecutionModeAndTagTest,ExecutionModeGuardTest,PositionPlanServiceTest,PositionPlanLifecycleApiTest,SignalPlanPollerTest,SignalPlanPollerTradeBoundaryTest,SignalPlanPollerDeriveStopTargetTest,PositionPlanMatcherTest,PaperApiTest,PaperOrderSemanticsApiTest,PaperPositionDirectionApiTest,PaperPositionCleanupApiTest,PaperAccountDeletionApiTest,PaperMarginEngineContractTest,FrozenAccountOrderOpeningGateTest,KillSwitchOrderOpeningGateTest,StrategyAllocationFeeRateTest,RiskPrecheckServiceTest

if [ ! -d "$BUILD/$MOD/src" ]; then
    rm -rf "$BUILD"
    mkdir -p "$BUILD/$MOD" "$BUILD/runtime"
    cp "$REPO/pom.xml" "$BUILD/pom.xml"
    cp "$REPO/$MOD/pom.xml" "$BUILD/$MOD/pom.xml"
    rsync -a --exclude target "$REPO/$MOD/" "$BUILD/$MOD/"
    rsync -a --exclude .venv --exclude __pycache__ --exclude .pytest_cache "$REPO/runtime/python/" "$BUILD/runtime/python/"
fi
export PAPER_ENGINE_PYTHON="$REPO/runtime/python/.venv/bin/python"

{
    echo "== R11 第 11 轮受影响 Java 测试（账户 / 订阅 / 交易 / 计划 / 撮合） =="
    echo "副本: $BUILD（一次性；pom、$MOD/src 与 runtime/python，不含 .venv 与缓存）"
    echo "test classes: $(echo "$TESTS" | tr ',' '\n' | wc -l)"
    echo "$TESTS" | tr ',' '\n'
    echo "PAPER_ENGINE_PYTHON=$PAPER_ENGINE_PYTHON"
    echo "cmd: mvn -o -B -pl $MOD -Dtest=$TESTS test"
    echo "start $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    (cd "$BUILD" && mvn -o -B -pl "$MOD" -Dtest="$TESTS" test) 2>&1 | sed -E 's/\x1b\[[0-9;]*m//g'
    rc=${PIPESTATUS[0]}
    echo "end $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "mvn exit=$rc"
    echo "副本 src 与工作区差异条数=$(diff -rq "$REPO/$MOD/src" "$BUILD/$MOD/src" | wc -l)"
    [ "$rc" -eq 0 ] && echo "EXIT=0" || echo "EXIT=1"
    exit "$rc"
} > "$EV/r11-1-java-affected.txt" 2>&1
