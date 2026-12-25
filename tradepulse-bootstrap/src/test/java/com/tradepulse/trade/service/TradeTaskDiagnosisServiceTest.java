package com.tradepulse.trade.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.stream.Stream;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.Arguments;
import org.junit.jupiter.params.provider.MethodSource;
import org.springframework.data.domain.PageImpl;
import org.springframework.data.domain.Pageable;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.ExecutionTaskCursor;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.domain.StrategyAllocation;
import com.tradepulse.position.repo.ExecutionTaskCursorRepository;
import com.tradepulse.position.repo.RiskStateRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.position.repo.StrategyAllocationRepository;
import com.tradepulse.position.repo.PositionPlanRepository;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyEvaluation;
import com.tradepulse.strategy.domain.StrategyEvaluationId;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.strategy.repo.StrategyEvaluationRepository;
import com.tradepulse.strategy.repo.StrategyRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.dto.response.TradeTaskDiagnosisResponse;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;

/** T9：运行诊断的状态聚合与关键原因（不依赖数据库）。 */
class TradeTaskDiagnosisServiceTest {

    private final TradeTaskQueryService queryService = mock(TradeTaskQueryService.class);
    private final TradeTaskRepository taskRepository = mock(TradeTaskRepository.class);
    private final AccountRepository accountRepository = mock(AccountRepository.class);
    private final StrategyRepository strategyRepository = mock(StrategyRepository.class);
    private final RiskStateRepository riskStateRepository = mock(RiskStateRepository.class);
    private final CandleRepository candleRepository = mock(CandleRepository.class);
    private final SignalRepository signalRepository = mock(SignalRepository.class);
    private final ShadowOrderRepository shadowOrderRepository = mock(ShadowOrderRepository.class);
    private final PositionPlanRepository planRepository = mock(PositionPlanRepository.class);
    private final StrategyAllocationRepository allocationRepository =
            mock(StrategyAllocationRepository.class);
    private final OrderRepository orderRepository = mock(OrderRepository.class);
    private final ExecutionTaskCursorRepository cursorRepository =
            mock(ExecutionTaskCursorRepository.class);
    private final TradeTaskLogRepository tradeTaskLogRepository = mock(TradeTaskLogRepository.class);
    private final StrategyEvaluationRepository strategyEvaluationRepository =
            mock(StrategyEvaluationRepository.class);

    private final TradeTaskDiagnosisService service = new TradeTaskDiagnosisService(
            queryService, taskRepository, accountRepository, strategyRepository,
            riskStateRepository, candleRepository, signalRepository, shadowOrderRepository,
            planRepository, allocationRepository, orderRepository, cursorRepository,
            tradeTaskLogRepository, strategyEvaluationRepository);

    /** 最近一次 {@link #stubCandle} 指定的 K 线开盘时间（含纳秒），用于对齐评估事实。 */
    private Instant lastStubbedCandleOpen;

    @Test
    void disabledTradeIsBlockedAndExplainsMissingSignal() {
        TradeTask task = task(false);
        stubCommon(task);
        when(allocationRepository.findById(1L)).thenReturn(Optional.empty());

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_BLOCKED);
        assertThat(check(response, "ENABLED").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_BLOCK);
        assertThat(check(response, "SIGNAL").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(check(response, "BUCKET").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
    }

    @Test
    void enabledTradeWithSignalIsHealthy() {
        TradeTask task = task(true);
        stubCommon(task);
        StrategyAllocation allocation = mock(StrategyAllocation.class);
        when(allocation.getStatus()).thenReturn(StrategyAllocation.STATUS_ACTIVE);
        when(allocation.getAllocatedAmount()).thenReturn(new BigDecimal("1000"));
        when(allocationRepository.findById(1L)).thenReturn(Optional.of(allocation));
        Signal signal = mock(Signal.class);
        when(signal.getCreatedAt()).thenReturn(Instant.now().minusSeconds(60));
        when(signalRepository.findFirstBySubscriptionIdOrderByCreatedAtDesc(2L))
                .thenReturn(Optional.of(signal));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_HEALTHY);
        assertThat(check(response, "ENABLED").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_OK);
        assertThat(check(response, "SIGNAL").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(response.recentFlow()).isNotNull();
        assertThat(response.recentFlow().signal()).isNotNull();
    }

    @Test
    void recentAutoRejectionTurnsWarningWithReason() {
        TradeTask task = task(true);
        stubCommon(task);
        StrategyAllocation allocation = mock(StrategyAllocation.class);
        when(allocation.getStatus()).thenReturn(StrategyAllocation.STATUS_ACTIVE);
        when(allocation.getAllocatedAmount()).thenReturn(new BigDecimal("1000"));
        when(allocationRepository.findById(1L)).thenReturn(Optional.of(allocation));

        ShadowOrder shadow = mock(ShadowOrder.class);
        when(shadow.getReason()).thenReturn(ShadowOrder.Reason.AUTO_REJECTED.name());
        when(shadow.getReasonDetail()).thenReturn("单笔名义超过上限");
        when(shadow.getOpenedAt()).thenReturn(Instant.now());
        when(shadowOrderRepository.findByTradeTaskId(9L)).thenReturn(List.of(shadow));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_WARNING);
        assertThat(check(response, "LAST_REJECTION").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(check(response, "LAST_REJECTION").message()).contains("单笔名义超过上限");
    }

    /** F-09：账户冻结导致 AUTO 计划未自动执行（MANUAL 影子带原因明细）→ WARN 冻结文案 + 解冻后恢复提示。 */
    @Test
    void frozenAccountManualShadowExplainsFreezeAndResume() {
        TradeTask task = task(true);
        task.setSuspendedReason(TradeTask.REASON_ACCOUNT_FROZEN);
        stubCommon(task);
        Account account = mock(Account.class);
        when(account.getStatus()).thenReturn(Account.STATUS_FROZEN);
        when(account.getMode()).thenReturn("PAPER");
        when(accountRepository.findById(1L)).thenReturn(Optional.of(account));
        StrategyAllocation allocation = mock(StrategyAllocation.class);
        when(allocation.getStatus()).thenReturn(StrategyAllocation.STATUS_ACTIVE);
        when(allocation.getAllocatedAmount()).thenReturn(new BigDecimal("1000"));
        when(allocationRepository.findById(1L)).thenReturn(Optional.of(allocation));

        ShadowOrder shadow = mock(ShadowOrder.class);
        when(shadow.getReason()).thenReturn(ShadowOrder.Reason.MANUAL.name());
        when(shadow.getReasonDetail()).thenReturn("账户已冻结，未自动执行");
        when(shadow.getOpenedAt()).thenReturn(Instant.now());
        when(shadowOrderRepository.findByTradeTaskId(9L)).thenReturn(List.of(shadow));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check check = check(response, "LAST_REJECTION");
        assertThat(check.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(check.message()).isEqualTo("账户冻结，信号计划未自动执行：账户已冻结，未自动执行");
        assertThat(check.hint()).isEqualTo("解冻账户后点「恢复」；冻结期间的信号不会补单");
    }

    /** F-09：账户已解冻但交易仍因冻结暂停 → WARN 文案提示需显式恢复。 */
    @Test
    void unfrozenButPausedManualShadowAdvisesExplicitResume() {
        TradeTask task = task(true);
        task.setSuspendedReason(TradeTask.REASON_ACCOUNT_FROZEN);
        stubCommon(task);
        StrategyAllocation allocation = mock(StrategyAllocation.class);
        when(allocation.getStatus()).thenReturn(StrategyAllocation.STATUS_ACTIVE);
        when(allocation.getAllocatedAmount()).thenReturn(new BigDecimal("1000"));
        when(allocationRepository.findById(1L)).thenReturn(Optional.of(allocation));

        ShadowOrder shadow = mock(ShadowOrder.class);
        when(shadow.getReason()).thenReturn(ShadowOrder.Reason.MANUAL.name());
        when(shadow.getReasonDetail()).thenReturn("账户已冻结，未自动执行");
        when(shadow.getOpenedAt()).thenReturn(Instant.now());
        when(shadowOrderRepository.findByTradeTaskId(9L)).thenReturn(List.of(shadow));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check check = check(response, "LAST_REJECTION");
        assertThat(check.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(check.message()).isEqualTo("账户冻结，信号计划未自动执行：账户已冻结，未自动执行");
        assertThat(check.hint()).isEqualTo("账户已解冻，点「恢复」后交易继续运行；冻结期间的信号不会补单");
    }

    /** F-09：真实 MANUAL 执行模式（无原因明细）保留原 INFO 文案。 */
    @Test
    void trueManualShadowKeepsOldInfoWording() {
        TradeTask task = task(true);
        stubCommon(task);
        StrategyAllocation allocation = mock(StrategyAllocation.class);
        when(allocation.getStatus()).thenReturn(StrategyAllocation.STATUS_ACTIVE);
        when(allocation.getAllocatedAmount()).thenReturn(new BigDecimal("1000"));
        when(allocationRepository.findById(1L)).thenReturn(Optional.of(allocation));

        ShadowOrder shadow = mock(ShadowOrder.class);
        when(shadow.getReason()).thenReturn(ShadowOrder.Reason.MANUAL.name());
        when(shadow.getReasonDetail()).thenReturn(null);
        when(shadow.getOpenedAt()).thenReturn(Instant.now());
        when(shadowOrderRepository.findByTradeTaskId(9L)).thenReturn(List.of(shadow));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check check = check(response, "LAST_REJECTION");
        assertThat(check.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(check.message()).isEqualTo("执行方式为人工确认，信号生成计划后等待人工执行");
        assertThat(check.hint()).isNull();
    }

    /** F-09：交易未开启 / 已暂停导致未自动执行 → WARN 文案与不补单提示。 */
    @Test
    void disabledTradeManualShadowWarnsNoBackfill() {
        TradeTask task = task(false);
        stubCommon(task);
        StrategyAllocation allocation = mock(StrategyAllocation.class);
        when(allocation.getStatus()).thenReturn(StrategyAllocation.STATUS_ACTIVE);
        when(allocation.getAllocatedAmount()).thenReturn(new BigDecimal("1000"));
        when(allocationRepository.findById(1L)).thenReturn(Optional.of(allocation));

        ShadowOrder shadow = mock(ShadowOrder.class);
        when(shadow.getReason()).thenReturn(ShadowOrder.Reason.MANUAL.name());
        when(shadow.getReasonDetail()).thenReturn("交易未开启或已暂停，未自动执行");
        when(shadow.getOpenedAt()).thenReturn(Instant.now());
        when(shadowOrderRepository.findByTradeTaskId(9L)).thenReturn(List.of(shadow));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check check = check(response, "LAST_REJECTION");
        assertThat(check.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(check.message())
                .isEqualTo("交易未开启或已暂停，信号计划未自动执行：交易未开启或已暂停，未自动执行");
        assertThat(check.hint()).isEqualTo("开启或恢复交易后只处理之后的信号；之前的计划不会补单");
    }


    // —— 第 13 轮：运行态诊断（停更 / 未处理 / 按陈旧跳过 / 陈旧未执行信号 / 策略报错） ——

    @Test
    void staleCandleWarnsWaitingForMarketAndSignalExplainsStoppedFeed() {
        TradeTask task = task("5m", true);
        stubBase(task);
        Instant open = Instant.now().minusSeconds(3600);
        stubCandle(task, open);

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check candle = check(response, "CANDLE");
        assertThat(candle.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(candle.message()).contains("K 线数据陈旧，策略在等待行情")
                .contains("分钟没有新 K 线");
        assertThat(candle.hint()).isEqualTo("行情恢复后只评估新收盘的 K 线；停更期间的旧 K 线不会补单");
        assertThat(candle.at()).isEqualTo(open);
        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message()).isEqualTo("行情停更，策略在等待新 K 线收盘后评估");
        assertThat(response.checks().stream().noneMatch(item -> "RUNNER".equals(item.code())))
                .isTrue();
    }

    @Test
    void runnerBehindLatestClosedCandleWarnsPending() {
        TradeTask task = task("5m", true);
        stubBase(task);
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        Instant cursorUpdatedAt = now.minusSeconds(100);
        stubRunnerCursor(task, open.getEpochSecond() - 300, cursorUpdatedAt);

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check runner = check(response, "RUNNER");
        assertThat(runner.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(runner.message()).contains("尚未被策略处理");
        assertThat(runner.message()).contains("最新已收盘 K 线");
        assertThat(runner.hint()).isEqualTo("恢复后只处理仍在新鲜窗口内的 K 线；停机期间的旧 K 线不补单");
        assertThat(runner.at()).isEqualTo(cursorUpdatedAt);
        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message()).isEqualTo("最新 K 线尚未处理完成，暂无新信号");
    }

    @Test
    void runnerInPlaceWithoutSignalReportsNoTrigger() {
        TradeTask task = task("5m", true);
        stubBase(task);
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursor(task, open.getEpochSecond(), now.minusSeconds(60));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertThat(check(response, "CANDLE").level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_OK);
        assertThat(response.checks().stream().noneMatch(item -> "RUNNER".equals(item.code())))
                .isTrue();
        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message()).contains("行情正常：最新 K 线 " + open)
                .contains("已评估，未触发信号（无触发）");
    }

    @Test
    void runnerSkippedStaleCandleWarns() {
        TradeTask task = task("5m", true);
        stubBase(task);
        Instant now = Instant.now();
        Instant open = now.minusSeconds(1500);
        stubCandle(task, open);
        stubRunnerCursor(task, open.getEpochSecond(), now.minusSeconds(600));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check runner = check(response, "RUNNER");
        assertThat(runner.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(runner.message()).contains("已过新鲜窗口")
                .contains("已按陈旧")
                .contains("不补单");
        assertThat(runner.hint()).isEqualTo("等待下一根新收盘的 K 线；这根 K 线不会补开订单");
        assertThat(runner.at()).isEqualTo(open);
    }

    @Test
    void runnerProgressMissingDoesNotClaimNoTrigger() {
        TradeTask task = task("5m", true);
        stubBase(task);
        Instant now = Instant.now();
        Instant open = now.minusSeconds(360);
        stubCandle(task, open);
        when(cursorRepository.findById(
                "strategy_runner:" + task.getInstrumentId() + ":" + task.getBarInterval()))
                .thenReturn(Optional.empty());

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertThat(response.checks().stream().noneMatch(item -> "RUNNER".equals(item.code())))
                .isTrue();
        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(signal.message()).contains("还没有产生信号");
        assertThat(signal.message()).doesNotContain("无触发");
    }

    @Test
    void runnerProgressMissingWithOlderSignalKeepsRecentSignalWording() {
        TradeTask task = task("5m", true);
        stubBase(task);
        Instant now = Instant.now();
        Instant open = now.minusSeconds(360);
        stubCandle(task, open);
        when(cursorRepository.findById(
                "strategy_runner:" + task.getInstrumentId() + ":" + task.getBarInterval()))
                .thenReturn(Optional.empty());
        Signal older = staleSignalMock(1L, open.minusSeconds(300), "5m", now.minusSeconds(240));
        when(signalRepository.findFirstBySubscriptionIdOrderByCreatedAtDesc(2L))
                .thenReturn(Optional.of(older));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertThat(response.checks().stream().noneMatch(item -> "RUNNER".equals(item.code())))
                .isTrue();
        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message()).isEqualTo("最近一次信号已产生");
        assertThat(signal.message()).doesNotContain("无触发");
    }

    @Test
    void staleSignalNotExecutedWarnsOutOfFreshWindow() {
        TradeTask task = task("5m", true);
        stubBase(task);
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursor(task, open.getEpochSecond(), now.minusSeconds(60));
        Instant barTime = now.minusSeconds(1500);
        Signal stale = staleSignalMock(1L, barTime, "5m", now.minusSeconds(1200));
        when(signalRepository.findFirstBySubscriptionIdOrderByCreatedAtDesc(2L))
                .thenReturn(Optional.of(stale));
        when(planRepository.existsBySignalId(1L)).thenReturn(false);
        when(shadowOrderRepository.findBySignalId(1L)).thenReturn(Optional.empty());
        when(tradeTaskLogRepository.findLatestEnabledAt(9L))
                .thenReturn(Optional.of(now.minusSeconds(3000)));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check staleCheck = check(response, "STALE_SIGNAL");
        assertThat(staleCheck.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(staleCheck.message()).contains("最近一次信号未自动执行")
                .contains("已超出新鲜窗口（300 秒）")
                .contains("停更、中断或暂停期间的旧信号不补单");
        assertThat(staleCheck.hint()).isEqualTo("等待恢复后的新信号；复投同一根 K 线不会补单");
        assertThat(staleCheck.at()).isEqualTo(barTime.plusSeconds(300));
    }

    @Test
    void staleSignalBeforeTradeEffectiveTimeWarnsEffectiveTime() {
        TradeTask task = task("5m", true);
        stubBase(task);
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursor(task, open.getEpochSecond(), now.minusSeconds(60));
        Instant barTime = now.minusSeconds(1500);
        Signal stale = staleSignalMock(1L, barTime, "5m", now.minusSeconds(1200));
        when(signalRepository.findFirstBySubscriptionIdOrderByCreatedAtDesc(2L))
                .thenReturn(Optional.of(stale));
        when(planRepository.existsBySignalId(1L)).thenReturn(false);
        when(shadowOrderRepository.findBySignalId(1L)).thenReturn(Optional.empty());
        when(tradeTaskLogRepository.findLatestEnabledAt(9L))
                .thenReturn(Optional.of(now.minusSeconds(600)));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check staleCheck = check(response, "STALE_SIGNAL");
        assertThat(staleCheck.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(staleCheck.message()).contains("早于交易本次生效时间");
        assertThat(staleCheck.message()).doesNotContain("已超出新鲜窗口");
    }

    @Test
    void activeStrategyWithErrorWarnsStrategyErrorAndSignalErrored() {
        TradeTask task = task("5m", true);
        Strategy strategy = stubBase(task);
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursor(task, open.getEpochSecond(), now.minusSeconds(60));
        Instant strategyUpdatedAt = now.minusSeconds(200);
        when(strategy.getStatus()).thenReturn("ACTIVE");
        when(strategy.getErrorCount()).thenReturn(2);
        when(strategy.getLastError()).thenReturn("KeyError: indicator not found");
        when(strategy.getUpdatedAt()).thenReturn(strategyUpdatedAt);
        stubEvaluation(task, open, "ERROR");

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertThat(check(response, "STRATEGY").level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_OK);
        TradeTaskDiagnosisResponse.Check error = check(response, "STRATEGY_ERROR");
        assertThat(error.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(error.message()).contains("策略在最近一次 K 线收盘处理时报错（连续 2 次）")
                .contains("KeyError: indicator not found");
        assertThat(error.hint()).isEqualTo("按报错内容处理策略或它引用的指标；连续 5 次报错后策略会自动暂停");
        assertThat(error.at()).isEqualTo(strategyUpdatedAt);
        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message()).contains("策略报错，未产生信号");
        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_WARNING);
    }

    @Test
    void errorStrategyBlocksAndIncludesLastError() {
        TradeTask task = task(true);
        Strategy strategy = stubCommon(task);
        when(strategy.getStatus()).thenReturn("ERROR");
        when(strategy.getErrorCount()).thenReturn(5);
        when(strategy.getLastError()).thenReturn("KeyError: indicator missing");

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check block = check(response, "STRATEGY");
        assertThat(block.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_BLOCK);
        assertThat(block.message()).contains("策略状态为 ERROR，不会产生新信号")
                .contains("KeyError: indicator missing");
        assertThat(block.hint()).isEqualTo("到策略页处理报错或重新启用策略");
        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_BLOCKED);
    }

    // —— 第 14 轮：策略不存在 / 非 ACTIVE 时不得声称「已评估、无触发」 ——

    @Test
    void nonActiveStrategyErrorDoesNotClaimEvaluation() {
        TradeTask task = task("5m", true);
        Strategy strategy = stubBase(task);
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursor(task, open.getEpochSecond(), now.minusSeconds(60));
        when(strategy.getStatus()).thenReturn("ERROR");
        when(strategy.getErrorCount()).thenReturn(5);
        when(strategy.getLastError()).thenReturn("指标不存在");

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(signal.message())
                .contains("策略未在运行")
                .contains("状态 ERROR")
                .contains("未产生信号")
                .doesNotContain("已评估")
                .doesNotContain("无触发");
        TradeTaskDiagnosisResponse.Check strategyCheck = check(response, "STRATEGY");
        assertThat(strategyCheck.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_BLOCK);
        assertThat(strategyCheck.message())
                .contains("策略状态为 ERROR")
                .contains("指标不存在");
        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_BLOCKED);
    }

    @Test
    void nonActiveStrategyPausedAndDisabledDoNotClaimEvaluation() {
        for (String status : List.of("PAUSED", "DISABLED")) {
            TradeTask task = task("5m", true);
            Strategy strategy = stubBase(task);
            Instant now = Instant.now();
            Instant open = now.minusSeconds(420);
            stubCandle(task, open);
            stubRunnerCursor(task, open.getEpochSecond(), now.minusSeconds(60));
            when(strategy.getStatus()).thenReturn(status);

            TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

            TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
            assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
            assertThat(signal.message())
                    .contains("策略未在运行")
                    .contains("状态 " + status)
                    .contains("未产生信号")
                    .doesNotContain("已评估")
                    .doesNotContain("无触发");
            assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_BLOCKED);
        }
    }

    @Test
    void nonActiveStrategyRunnerBehindAttributesToStrategy() {
        TradeTask task = task("5m", true);
        Strategy strategy = stubBase(task);
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursor(task, open.getEpochSecond() - 300, now.minusSeconds(100));
        when(strategy.getStatus()).thenReturn("PAUSED");

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check runner = check(response, "RUNNER");
        assertThat(runner.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(runner.message())
                .contains("策略未在运行")
                .contains("状态 PAUSED")
                .doesNotContain("策略运行器中断");
        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(signal.message())
                .contains("未被评估")
                .doesNotContain("已评估")
                .doesNotContain("无触发");
    }

    @Test
    void nonActiveStrategyStaleCandleDoesNotSayStrategyWaiting() {
        TradeTask task = task("5m", true);
        Strategy strategy = stubBase(task);
        Instant now = Instant.now();
        Instant open = now.minusSeconds(3600);
        stubCandle(task, open);
        when(strategy.getStatus()).thenReturn("PAUSED");

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check candle = check(response, "CANDLE");
        assertThat(candle.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(candle.message())
                .contains("K 线数据陈旧")
                .doesNotContain("策略在等待行情");
        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(signal.message()).contains("策略未在运行");
    }

    @Test
    void missingStrategyDoesNotClaimEvaluation() {
        TradeTask task = task("5m", true);
        stubBase(task);
        when(strategyRepository.findById(42L)).thenReturn(Optional.empty());
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursor(task, open.getEpochSecond(), now.minusSeconds(60));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(signal.message())
                .contains("交易关联的策略不存在")
                .doesNotContain("已评估")
                .doesNotContain("无触发");
        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_BLOCKED);
    }

    @Test
    void reactivatedStrategyResumesNormalWording() {
        TradeTask task = task("5m", true);
        Strategy strategy = stubBase(task);
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursor(task, open.getEpochSecond(), now.minusSeconds(60));
        when(strategy.getStatus()).thenReturn("ERROR");

        TradeTaskDiagnosisResponse blocked = service.diagnose(7L, "tid");
        assertThat(check(blocked, "SIGNAL").message())
                .contains("策略未在运行")
                .doesNotContain("已评估")
                .doesNotContain("无触发");

        when(strategy.getStatus()).thenReturn("ACTIVE");
        when(strategy.getErrorCount()).thenReturn(0);
        when(strategy.getLastError()).thenReturn(null);
        TradeTaskDiagnosisResponse resumed = service.diagnose(7L, "tid");
        TradeTaskDiagnosisResponse.Check resumedSignal = check(resumed, "SIGNAL");
        assertThat(resumedSignal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(resumedSignal.message())
                .contains("已评估")
                .contains("无触发")
                .doesNotContain("策略未在运行");

        when(strategy.getErrorCount()).thenReturn(2);
        when(strategy.getLastError()).thenReturn("指标不存在");
        stubEvaluation(task, open, "ERROR");
        TradeTaskDiagnosisResponse errored = service.diagnose(7L, "tid");
        TradeTaskDiagnosisResponse.Check erroredSignal = check(errored, "SIGNAL");
        assertThat(erroredSignal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(erroredSignal.message()).contains("策略报错，未产生信号");
        assertThat(check(errored, "STRATEGY_ERROR").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
    }

    // —— 第 15 轮：恢复过渡期按策略评估事实（strategy_evaluations）判定 ——

    @Test
    void activeStrategyWithoutEvaluationFactExplainsPendingEvaluation() {
        TradeTask task = task("5m", true);
        stubBase(task);
        stubHealthyAllocation();
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursorWithoutEvaluation(task, open.getEpochSecond(), now.minusSeconds(60));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message())
                .contains("尚未被本策略评估")
                .contains("下一根")
                .doesNotContain("已评估")
                .doesNotContain("无触发")
                .doesNotContain("策略未在运行");
        assertThat(signal.message()).isEqualTo(
                "最新 K 线 " + open + " 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单");
        assertThat(signal.hint())
                .isEqualTo("等待下一根 K 线收盘后自动评估；无需重复恢复策略，旧 K 线不会补开订单");
        assertThat(signal.at()).isEqualTo(open);
        TradeTaskDiagnosisResponse.Check strategyCheck = check(response, "STRATEGY");
        assertThat(strategyCheck.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_OK);
        assertThat(strategyCheck.message()).isEqualTo("策略运行中");
        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_HEALTHY);
    }

    @Test
    void activeStrategyWithStaleEvaluationFactExplainsPendingEvaluation() {
        TradeTask task = task("5m", true);
        stubBase(task);
        stubHealthyAllocation();
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursorWithoutEvaluation(task, open.getEpochSecond(), now.minusSeconds(60));
        stubEvaluation(task, open.minusSeconds(300));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message()).isEqualTo(
                "最新 K 线 " + open + " 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单");
        assertThat(signal.hint())
                .isEqualTo("等待下一根 K 线收盘后自动评估；无需重复恢复策略，旧 K 线不会补开订单");
        assertThat(signal.at()).isEqualTo(open);
        assertThat(check(response, "STRATEGY").level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_OK);
        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_HEALTHY);
    }

    @Test
    void activeStrategyWithEvaluationFactInPlaceReportsNoTrigger() {
        TradeTask task = task("5m", true);
        stubBase(task);
        stubHealthyAllocation();
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursorWithoutEvaluation(task, open.getEpochSecond(), now.minusSeconds(60));
        stubEvaluation(task, open);

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message())
                .isEqualTo("行情正常：最新 K 线 " + open + " 已评估，未触发信号（无触发）");
        assertThat(signal.at()).isEqualTo(open);
        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_HEALTHY);
    }

    @Test
    void activeStrategyWithEvaluationFactAndSignalReportsTriggered() {
        TradeTask task = task("5m", true);
        stubBase(task);
        stubHealthyAllocation();
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursorWithoutEvaluation(task, open.getEpochSecond(), now.minusSeconds(60));
        stubEvaluation(task, open);
        Signal triggered = staleSignalMock(3L, open, "5m", now.minusSeconds(30));
        when(signalRepository.findBySubscriptionId(eq(task.getSubscriptionId()), any(Pageable.class)))
                .thenReturn(new PageImpl<>(List.of(triggered)));
        when(signalRepository.findFirstBySubscriptionIdOrderByCreatedAtDesc(2L))
                .thenReturn(Optional.of(triggered));

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message())
                .contains("最新 K 线 " + open)
                .contains("已触发信号（BUY）")
                .doesNotContain("无触发");
    }

    // —— 第 16 轮：评估事实带结果；恢复动作清除报错状态后不得把报错 K 线说成已评估 ——

    @ParameterizedTest(name = "trueResult={0}, status={1}, errorCount={2}, lastError={3}, fact={4}")
    @MethodSource("erroredBarMatrix")
    void erroredBarMatrixFollowsEvaluationResult(
            String trueResult, String status, int errorCount, boolean hasLastError, String factMode) {
        TradeTask task = task("5m", true);
        Strategy strategy = stubBase(task);
        stubHealthyAllocation();
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursorWithoutEvaluation(task, open.getEpochSecond(), now.minusSeconds(60));
        when(strategy.getStatus()).thenReturn(status);
        when(strategy.getErrorCount()).thenReturn(errorCount);
        when(strategy.getLastError()).thenReturn(hasLastError ? "boom" : null);
        if ("LAG".equals(factMode)) {
            stubEvaluation(task, open.minusSeconds(300), trueResult);
        } else if ("AT_T".equals(factMode)) {
            stubEvaluation(task, open, trueResult);
        }

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        if (!"ACTIVE".equals(status)) {
            assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
            assertThat(signal.message())
                    .contains("策略未在运行")
                    .contains("状态 " + status)
                    .doesNotContain("已评估")
                    .doesNotContain("无触发")
                    .doesNotContain("行情正常");
            assertThat(check(response, "STRATEGY").level())
                    .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_BLOCK);
        } else if (!"AT_T".equals(factMode)) {
            assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
            assertThat(signal.message()).isEqualTo(
                    "最新 K 线 " + open + " 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单");
            assertThat(signal.hint())
                    .isEqualTo("等待下一根 K 线收盘后自动评估；无需重复恢复策略，旧 K 线不会补开订单");
            assertThat(signal.at()).isEqualTo(open);
        } else if ("ERROR".equals(trueResult)) {
            if (errorCount > 0 && hasLastError) {
                assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
                assertThat(signal.message()).isEqualTo(
                        "最新 K 线 " + open + " 已处理：策略报错，未产生信号");
                assertThat(signal.message()).doesNotContain("无触发");
                assertThat(check(response, "STRATEGY_ERROR").level())
                        .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
            } else {
                assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
                assertThat(signal.message()).isEqualTo(
                        "最新 K 线 " + open
                                + " 在策略报错时处理，未产生信号；策略已恢复运行，等待下一根 K 线收盘后才会重新评估，这根 K 线不会补单");
                assertThat(signal.hint()).isEqualTo("无需重复恢复策略；旧 K 线不会补开订单");
                assertThat(signal.at()).isEqualTo(open);
                for (TradeTaskDiagnosisResponse.Check item : response.checks()) {
                    assertThat(item.message())
                            .doesNotContain("行情正常")
                            .doesNotContain("已评估")
                            .doesNotContain("无触发")
                            .doesNotContain("策略未在运行");
                }
                assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_HEALTHY);
                assertThat(check(response, "STRATEGY").level())
                        .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_OK);
                assertThat(response.checks().stream()
                        .noneMatch(item -> "STRATEGY_ERROR".equals(item.code()))).isTrue();
            }
        } else {
            assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
            assertThat(signal.message()).isEqualTo(
                    "行情正常：最新 K 线 " + open + " 已评估，未触发信号（无触发）");
            assertThat(signal.at()).isEqualTo(open);
        }
    }

    static Stream<Arguments> erroredBarMatrix() {
        List<Arguments> rows = new ArrayList<>();
        for (String result : List.of("SUCCESS", "ERROR")) {
            for (String status : List.of("ACTIVE", "ERROR", "PAUSED")) {
                for (int errorCount : List.of(0, 3)) {
                    for (boolean hasLastError : List.of(false, true)) {
                        for (String fact : List.of("NONE", "LAG", "AT_T")) {
                            rows.add(Arguments.of(result, status, errorCount, hasLastError, fact));
                        }
                    }
                }
            }
        }
        return rows.stream();
    }

    @Test
    void resumeAfterSameBarErrorExplainsRecoveredEvaluation() {
        TradeTask task = task("5m", true);
        Strategy strategy = stubBase(task);
        stubHealthyAllocation();
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursorWithoutEvaluation(task, open.getEpochSecond(), now.minusSeconds(60));
        when(strategy.getStatus()).thenReturn("ACTIVE");
        when(strategy.getErrorCount()).thenReturn(0);
        when(strategy.getLastError()).thenReturn(null);
        stubEvaluation(task, open, "ERROR");

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertRecoveredErrorResponse(response, open);
    }

    @Test
    void addVersionWhileActiveWithErrorsClearedLastErrorExplainsRecoveredEvaluation() {
        TradeTask task = task("5m", true);
        Strategy strategy = stubBase(task);
        stubHealthyAllocation();
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursorWithoutEvaluation(task, open.getEpochSecond(), now.minusSeconds(60));
        when(strategy.getStatus()).thenReturn("ACTIVE");
        when(strategy.getErrorCount()).thenReturn(3);
        when(strategy.getLastError()).thenReturn(null);
        stubEvaluation(task, open, "ERROR");

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertRecoveredErrorResponse(response, open);
    }

    @Test
    void addVersionFromErrorToActiveExplainsRecoveredEvaluation() {
        TradeTask task = task("5m", true);
        Strategy strategy = stubBase(task);
        stubHealthyAllocation();
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursorWithoutEvaluation(task, open.getEpochSecond(), now.minusSeconds(60));
        when(strategy.getStatus()).thenReturn("ACTIVE");
        when(strategy.getErrorCount()).thenReturn(0);
        when(strategy.getLastError()).thenReturn(null);
        stubEvaluation(task, open, "ERROR");

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        assertRecoveredErrorResponse(response, open);
    }

    @Test
    void resumedAfterLaterBarClosedDuringErrorKeepsPendingTransitionWording() {
        TradeTask task = task("5m", true);
        Strategy strategy = stubBase(task);
        stubHealthyAllocation();
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursorWithoutEvaluation(task, open.getEpochSecond(), now.minusSeconds(60));
        when(strategy.getStatus()).thenReturn("ACTIVE");
        when(strategy.getErrorCount()).thenReturn(0);
        when(strategy.getLastError()).thenReturn(null);
        stubEvaluation(task, open.minusSeconds(300), "ERROR");

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message()).isEqualTo(
                "最新 K 线 " + open + " 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单");
        assertThat(signal.hint())
                .isEqualTo("等待下一根 K 线收盘后自动评估；无需重复恢复策略，旧 K 线不会补开订单");
        assertThat(signal.message())
                .doesNotContain("策略报错时处理")
                .doesNotContain("已评估")
                .doesNotContain("无触发");
    }

    @Test
    void activeStrategyWithErrorStillReportsErroredBarUntilNextSuccessfulEvaluation() {
        TradeTask task = task("5m", true);
        Strategy strategy = stubBase(task);
        stubHealthyAllocation();
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursorWithoutEvaluation(task, open.getEpochSecond(), now.minusSeconds(60));
        when(strategy.getStatus()).thenReturn("ACTIVE");
        when(strategy.getErrorCount()).thenReturn(2);
        when(strategy.getLastError()).thenReturn("指标不存在");
        stubEvaluation(task, open, "ERROR");

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message())
                .isEqualTo("最新 K 线 " + open + " 已处理：策略报错，未产生信号")
                .doesNotContain("已评估")
                .doesNotContain("无触发");
        assertThat(check(response, "STRATEGY_ERROR").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_WARN);
        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_WARNING);
    }

    @Test
    void existingEvaluationRowWithUnknownResultUsesPendingTransition() {
        TradeTask task = task("5m", true);
        stubBase(task);
        stubHealthyAllocation();
        Instant now = Instant.now();
        Instant open = now.minusSeconds(420);
        stubCandle(task, open);
        stubRunnerCursorWithoutEvaluation(task, open.getEpochSecond(), now.minusSeconds(60));
        stubEvaluation(task, open, "UNKNOWN");

        TradeTaskDiagnosisResponse response = service.diagnose(7L, "tid");

        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message())
                .isEqualTo("最新 K 线 " + open + " 尚未被本策略评估；策略运行中，等待下一根 K 线收盘后才会评估，这根 K 线不会补单")
                .doesNotContain("已评估")
                .doesNotContain("无触发");
    }

    private static void assertRecoveredErrorResponse(
            TradeTaskDiagnosisResponse response, Instant open) {
        TradeTaskDiagnosisResponse.Check signal = check(response, "SIGNAL");
        assertThat(signal.level()).isEqualTo(TradeTaskDiagnosisResponse.LEVEL_INFO);
        assertThat(signal.message()).isEqualTo(
                "最新 K 线 " + open
                        + " 在策略报错时处理，未产生信号；策略已恢复运行，等待下一根 K 线收盘后才会重新评估，这根 K 线不会补单");
        assertThat(signal.hint()).isEqualTo("无需重复恢复策略；旧 K 线不会补开订单");
        assertThat(signal.at()).isEqualTo(open);
        assertThat(check(response, "STRATEGY").level())
                .isEqualTo(TradeTaskDiagnosisResponse.LEVEL_OK);
        assertThat(check(response, "STRATEGY").message()).isEqualTo("策略运行中");
        assertThat(response.checks().stream()
                .noneMatch(item -> "STRATEGY_ERROR".equals(item.code()))).isTrue();
        for (TradeTaskDiagnosisResponse.Check item : response.checks()) {
            assertThat(item.message())
                    .doesNotContain("行情正常")
                    .doesNotContain("已评估")
                    .doesNotContain("无触发")
                    .doesNotContain("策略未在运行");
        }
        assertThat(response.status()).isEqualTo(TradeTaskDiagnosisResponse.STATUS_HEALTHY);
    }

    private static Signal staleSignalMock(Long id, Instant barTime, String interval, Instant createdAt) {
        Signal signal = mock(Signal.class);
        when(signal.getId()).thenReturn(id);
        when(signal.getBarTime()).thenReturn(barTime);
        when(signal.getBarInterval()).thenReturn(interval);
        when(signal.getCreatedAt()).thenReturn(createdAt);
        when(signal.getSide()).thenReturn("BUY");
        return signal;
    }

    private TradeTask task(boolean enabled) {
        return task("1d", enabled);
    }

    private TradeTask task(String interval, boolean enabled) {
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), 7L, "诊断交易", 1L, 42L, 2L,
                "BINANCE:SPOT:BTCUSDT", interval, new BigDecimal("500"),
                TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setId(9L);
        task.setEnabled(enabled);
        task.setAllocationId(1L);
        task.setSharedBucket(true);
        return task;
    }

    /** 通用正常态：账户/策略 ACTIVE、K 线存在、无风控、无影子记录、无订单（默认 1d 未收盘新鲜 K 线）。 */
    private Strategy stubCommon(TradeTask task) {
        Strategy strategy = stubBase(task);
        Candle candle = mock(Candle.class);
        when(candle.getOpenTime()).thenReturn(Instant.now().minusSeconds(120));
        when(candleRepository.findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
                task.getInstrumentId(), task.getBarInterval())).thenReturn(Optional.of(candle));
        return strategy;
    }

    /** 账户/策略/风控/影子/计划/订单与默认无信号查询。 */
    private Strategy stubBase(TradeTask task) {
        when(queryService.requireOwned(7L, "tid")).thenReturn(task);

        Account account = mock(Account.class);
        when(account.getStatus()).thenReturn(Account.STATUS_ACTIVE);
        when(account.getMode()).thenReturn("PAPER");
        when(accountRepository.findById(1L)).thenReturn(Optional.of(account));

        Strategy strategy = mock(Strategy.class);
        when(strategy.getStatus()).thenReturn("ACTIVE");
        when(strategyRepository.findById(42L)).thenReturn(Optional.of(strategy));

        when(riskStateRepository.findById(1L)).thenReturn(Optional.empty());
        when(signalRepository.findFirstBySubscriptionIdOrderByCreatedAtDesc(2L))
                .thenReturn(Optional.empty());
        when(shadowOrderRepository.findByTradeTaskId(9L)).thenReturn(List.of());
        when(planRepository.findFirstByTradeTaskIdOrderByCreatedAtDescIdDesc(9L))
                .thenReturn(Optional.empty());
        when(orderRepository.findByTradeTaskId(9L)).thenReturn(List.of());
        when(tradeTaskLogRepository.findLatestEnabledAt(9L)).thenReturn(Optional.empty());
        when(signalRepository.findBySubscriptionId(eq(task.getSubscriptionId()), any(Pageable.class)))
                .thenReturn(new PageImpl<>(List.of()));
        when(strategyEvaluationRepository.findById(new StrategyEvaluationId(
                task.getStrategyId(), task.getInstrumentId(), task.getBarInterval())))
                .thenReturn(Optional.empty());
        return strategy;
    }

    /** 资金桶正常且额度充足（用于断言整体 HEALTHY 的用例）。 */
    private void stubHealthyAllocation() {
        StrategyAllocation allocation = mock(StrategyAllocation.class);
        when(allocation.getStatus()).thenReturn(StrategyAllocation.STATUS_ACTIVE);
        when(allocation.getAllocatedAmount()).thenReturn(new BigDecimal("1000"));
        when(allocationRepository.findById(1L)).thenReturn(Optional.of(allocation));
    }

    /** 给任务配置一根指定开盘时间的 K 线，默认该 K 线没有信号。 */
    private Instant stubCandle(TradeTask task, Instant openTime) {
        lastStubbedCandleOpen = openTime;
        Candle candle = mock(Candle.class);
        when(candle.getOpenTime()).thenReturn(openTime);
        when(candleRepository.findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
                task.getInstrumentId(), task.getBarInterval())).thenReturn(Optional.of(candle));
        when(signalRepository.findBySubscriptionId(eq(task.getSubscriptionId()), any(Pageable.class)))
                .thenReturn(new PageImpl<>(List.of()));
        return openTime;
    }

    private void stubRunnerCursor(
            TradeTask task, long lastId, Instant updatedAt) {
        stubCursor(task, lastId, updatedAt);
        // 默认让进度对应的 K 线带有本策略的评估事实，保持既有「进度到位 = 已评估」语义；
        // K 线 openTime 可能含纳秒，进度只存 epoch 秒，命中同一根 K 线时用完整 openTime。
        Instant factAt = lastStubbedCandleOpen != null
                && lastStubbedCandleOpen.getEpochSecond() == lastId
                ? lastStubbedCandleOpen
                : Instant.ofEpochSecond(lastId);
        stubEvaluation(task, factAt);
    }

    /** 进度到位但没有该策略的评估事实（例如策略在非 ACTIVE 期间收盘的 K 线）。 */
    private void stubRunnerCursorWithoutEvaluation(
            TradeTask task, long lastId, Instant updatedAt) {
        stubCursor(task, lastId, updatedAt);
        when(strategyEvaluationRepository.findById(new StrategyEvaluationId(
                task.getStrategyId(), task.getInstrumentId(), task.getBarInterval())))
                .thenReturn(Optional.empty());
    }

    private void stubCursor(TradeTask task, long lastId, Instant updatedAt) {
        ExecutionTaskCursor cursor = mock(ExecutionTaskCursor.class);
        when(cursor.getLastId()).thenReturn(lastId);
        when(cursor.getUpdatedAt()).thenReturn(updatedAt);
        when(cursorRepository.findById(
                "strategy_runner:" + task.getInstrumentId() + ":" + task.getBarInterval()))
                .thenReturn(Optional.of(cursor));
    }

    private void stubEvaluation(TradeTask task, Instant lastBarOpenTime) {
        stubEvaluation(task, lastBarOpenTime, "SUCCESS");
    }

    private void stubEvaluation(TradeTask task, Instant lastBarOpenTime, String lastResult) {
        StrategyEvaluation evaluation = new StrategyEvaluation(
                new StrategyEvaluationId(
                        task.getStrategyId(), task.getInstrumentId(), task.getBarInterval()),
                lastBarOpenTime,
                lastResult,
                Instant.now());
        when(strategyEvaluationRepository.findById(new StrategyEvaluationId(
                task.getStrategyId(), task.getInstrumentId(), task.getBarInterval())))
                .thenReturn(Optional.of(evaluation));
    }

    private static TradeTaskDiagnosisResponse.Check check(
            TradeTaskDiagnosisResponse response, String code) {
        return response.checks().stream()
                .filter(item -> code.equals(item.code()))
                .findFirst()
                .orElseThrow(() -> new AssertionError("check not found: " + code));
    }
}
