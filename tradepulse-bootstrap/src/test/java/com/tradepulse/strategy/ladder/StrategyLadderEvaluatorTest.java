package com.tradepulse.strategy.ladder;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyCollection;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Duration;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.support.SimpleTransactionStatus;
import org.springframework.transaction.support.TransactionTemplate;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.repo.StrategyRepository;

/**
 * 阶梯定时晋级 / 降级（需求 §6.2）：全部满足时晋级、任一条件不满足不晋级、
 * 各降级触发、连续两次降级 → HALTED（CRITICAL）、告警在事务提交后发且失败不回滚迁移。
 */
class StrategyLadderEvaluatorTest {

    private static final long STRATEGY_ID = 7L;
    private static final long USER_ID = 1L;

    private final StrategyLadderStateRepository stateRepository = mock(StrategyLadderStateRepository.class);
    private final StrategyLadderStateService stateService = mock(StrategyLadderStateService.class);
    private final StrategyLadderStatsService statsService = mock(StrategyLadderStatsService.class);
    private final StrategyRepository strategyRepository = mock(StrategyRepository.class);
    private final AlertEventService alertEventService = mock(AlertEventService.class);
    private final PlatformTransactionManager txManager = mock(PlatformTransactionManager.class);

    private final StrategyLadderEvaluator evaluator = new StrategyLadderEvaluator(
            stateRepository,
            stateService,
            statsService,
            strategyRepository,
            alertEventService,
            new TransactionTemplate(txManager));

    @BeforeEach
    void setUp() {
        ReflectionTestUtils.setField(evaluator, "maxConsecutiveBlocks", 3);
        ReflectionTestUtils.setField(evaluator, "minStageDays", 28);
        when(txManager.getTransaction(any())).thenReturn(new SimpleTransactionStatus());
    }

    private StrategyLadderState givenState(
            String level, int attempts, int blocks, int consecutiveBlocks, int consecutiveDemotions) {
        StrategyLadderState state = StrategyLadderState.initial(
                STRATEGY_ID, Instant.now().minus(Duration.ofDays(29)));
        state.setLevel(level);
        state.setAttempts(attempts);
        state.setBlocks(blocks);
        state.setConsecutiveBlocks(consecutiveBlocks);
        state.setConsecutiveDemotions(consecutiveDemotions);
        when(stateRepository.findByLevelIn(anyCollection())).thenReturn(List.of(state));
        when(stateRepository.findById(STRATEGY_ID)).thenReturn(Optional.of(state));
        return state;
    }

    private void givenStrategy(Long userId) {
        Instant now = Instant.now();
        Strategy strategy = new Strategy(
                UUID.randomUUID(), userId, "ladder-strat", "CRYPTO", null, null,
                "ACTIVE", 0, null, now, now);
        when(strategyRepository.findById(STRATEGY_ID)).thenReturn(Optional.of(strategy));
    }

    /** 晋级达标样本：均值 1%、t=2.5、回撤 5%、阶段 29 天。 */
    private static StrategyLadderStatsService.LadderStats passingStats(int closedTrades) {
        return new StrategyLadderStatsService.LadderStats(
                closedTrades,
                new BigDecimal("0.01"),
                new BigDecimal("2.5"),
                new BigDecimal("1.2"),
                new BigDecimal("500"),
                new BigDecimal("5"),
                0,
                new BigDecimal("100"),
                29,
                new BigDecimal("10000"));
    }

    /** 定时评估入口：单个 L1–L3 状态被处理。 */
    private void evaluateSingle() {
        evaluator.evaluate();
    }

    /** 全部满足 → L1 晋级 L2，连续降级计数清零、事件与 INFO 告警、正文含「晋级后限额」。 */
    @Test
    void promotesL1ToL2WhenAllConditionsMet() {
        StrategyLadderState state = givenState("L1", 10, 0, 0, 1);
        Instant enteredBefore = state.getEnteredAt();
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(passingStats(60));
        givenStrategy(USER_ID);

        evaluateSingle();

        assertThat(state.getLevel()).isEqualTo("L2");
        assertThat(state.getConsecutiveDemotions()).isZero();
        assertThat(state.getEnteredAt()).isAfter(enteredBefore);
        verify(stateService).recordEvent(eq(STRATEGY_ID), eq(LadderLevel.L1), eq(LadderLevel.L2), any(), any());
        ArgumentCaptor<String> eventType = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> body = ArgumentCaptor.forClass(String.class);
        verify(alertEventService).publish(
                eq(USER_ID), eventType.capture(), eq(AlertLevel.INFO), any(), body.capture(), any(), any());
        assertThat(eventType.getValue()).isEqualTo("LADDER_PROMOTED");
        assertThat(body.getValue()).contains("晋级后限额").doesNotContain("降级后限额");
    }

    /** 样本不足（59 < 60）：不晋级、无事件、无告警。 */
    @Test
    void doesNotPromoteBelowRequiredTrades() {
        givenState("L1", 10, 0, 0, 0);
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(passingStats(59));
        givenStrategy(USER_ID);

        evaluateSingle();

        assertThat(stateLevel()).isEqualTo("L1");
        verify(stateService, never()).recordEvent(any(), any(), any(), any(), any());
        verify(alertEventService, never()).publish(any(), any(), any(), any(), any(), any(), any());
    }

    /** t 值不足（1.5 ≤ 1.96）：不晋级。 */
    @Test
    void doesNotPromoteWithWeakTStat() {
        givenState("L1", 10, 0, 0, 0);
        StrategyLadderStatsService.LadderStats stats = new StrategyLadderStatsService.LadderStats(
                60, new BigDecimal("0.01"), new BigDecimal("1.5"), new BigDecimal("1.0"),
                BigDecimal.ONE, new BigDecimal("5"), 0, BigDecimal.TEN, 29, new BigDecimal("10000"));
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(stats);

        evaluateSingle();

        assertThat(stateLevel()).isEqualTo("L1");
    }

    /** 回撤超晋级上限（7% > 6%）：不晋级。 */
    @Test
    void doesNotPromoteWithDrawdownOverCap() {
        givenState("L1", 10, 0, 0, 0);
        StrategyLadderStatsService.LadderStats stats = new StrategyLadderStatsService.LadderStats(
                60, new BigDecimal("0.01"), new BigDecimal("2.5"), new BigDecimal("1.0"),
                BigDecimal.ONE, new BigDecimal("7"), 0, BigDecimal.TEN, 29, new BigDecimal("10000"));
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(stats);

        evaluateSingle();

        assertThat(stateLevel()).isEqualTo("L1");
    }

    /** 风控拒绝率 ≥ 5%（5/100）：不晋级。 */
    @Test
    void doesNotPromoteWithRejectionRateAtLimit() {
        givenState("L1", 100, 5, 0, 0);
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(passingStats(60));

        evaluateSingle();

        assertThat(stateLevel()).isEqualTo("L1");
    }

    /** 阶段天数不足（27 < 28）：不晋级。 */
    @Test
    void doesNotPromoteBeforeMinStageDays() {
        givenState("L1", 10, 0, 0, 0);
        StrategyLadderStatsService.LadderStats stats = new StrategyLadderStatsService.LadderStats(
                60, new BigDecimal("0.01"), new BigDecimal("2.5"), new BigDecimal("1.0"),
                BigDecimal.ONE, new BigDecimal("5"), 0, BigDecimal.TEN, 27, new BigDecimal("10000"));
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(stats);

        evaluateSingle();

        assertThat(stateLevel()).isEqualTo("L1");
    }

    /** L2 → L3 需要年化夏普 ≥ 1：0.9 不晋级，1.2 晋级。 */
    @Test
    void promotesL2ToL3OnlyWithSharpeAtLeastOne() {
        StrategyLadderState weakSharpe = givenState("L2", 20, 0, 0, 0);
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(statsWithSharpe(new BigDecimal("0.9")));

        evaluateSingle();
        assertThat(weakSharpe.getLevel()).isEqualTo("L2");

        // sharpe 1.2（passingStats）≥ 1.0 → 晋级
        StrategyLadderState state = givenState("L2", 20, 0, 0, 0);
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(passingStats(120));
        givenStrategy(USER_ID);
        evaluateSingle();
        assertThat(state.getLevel()).isEqualTo("L3");
    }

    /** 连亏 3 笔（L1 阈值）：L1 → L0，WARN 告警正文含「降级后限额」。 */
    @Test
    void demotesL1ToL0OnConsecutiveLosses() {
        StrategyLadderState state = givenState("L1", 10, 0, 0, 0);
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(lossingStats(3, BigDecimal.ZERO));
        givenStrategy(USER_ID);

        evaluateSingle();

        assertThat(state.getLevel()).isEqualTo("L0");
        assertThat(state.getConsecutiveDemotions()).isEqualTo(1);
        assertThat(state.getLastDemotedAt()).isNotNull();
        verify(stateService).recordEvent(eq(STRATEGY_ID), eq(LadderLevel.L1), eq(LadderLevel.L0), any(), any());
        ArgumentCaptor<String> body = ArgumentCaptor.forClass(String.class);
        verify(alertEventService).publish(
                eq(USER_ID), eq("LADDER_DEMOTED"), eq(AlertLevel.WARN), any(), body.capture(), any(), any());
        assertThat(body.getValue()).contains("降级后限额").doesNotContain("晋级后限额");
    }

    /** 今日亏损超限（-250 / 10000 = 2.5% > 1%）：L1 → L0。 */
    @Test
    void demotesOnDailyLossOverLimit() {
        StrategyLadderState state = givenState("L1", 10, 0, 0, 0);
        when(statsService.stats(eq(STRATEGY_ID), any()))
                .thenReturn(lossingStats(0, new BigDecimal("-250")));

        evaluateSingle();

        assertThat(state.getLevel()).isEqualTo("L0");
    }

    /** L2 回撤超降级阈值（7% > 6%）：L2 → L1。 */
    @Test
    void demotesL2OnDrawdownOverThreshold() {
        StrategyLadderState state = givenState("L2", 10, 0, 0, 0);
        StrategyLadderStatsService.LadderStats stats = new StrategyLadderStatsService.LadderStats(
                60, new BigDecimal("0.01"), new BigDecimal("2.5"), new BigDecimal("1.0"),
                new BigDecimal("700"), new BigDecimal("7"), 0, BigDecimal.TEN, 29, new BigDecimal("10000"));
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(stats);

        evaluateSingle();

        assertThat(state.getLevel()).isEqualTo("L1");
    }

    /** 连续被拦 3 次（默认阈值）：L1 → L0，原因写明「连续 3 次实盘下单被阶梯限额拦截」。 */
    @Test
    void demotesOnConsecutiveBlocks() {
        StrategyLadderState state = givenState("L1", 5, 3, 3, 0);
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(passingStats(60));
        givenStrategy(USER_ID);

        evaluateSingle();

        assertThat(state.getLevel()).isEqualTo("L0");
        assertThat(state.getNote()).contains("连续 3 次实盘下单被阶梯限额拦截");
    }

    /** 连续第二次降级 → HALTED、计数归零、事件 CRITICAL。 */
    @Test
    void secondDemotionGoesToHaltedWithCriticalAlert() {
        StrategyLadderState state = givenState("L1", 10, 0, 0, 1);
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(lossingStats(3, BigDecimal.ZERO));
        givenStrategy(USER_ID);

        evaluateSingle();

        assertThat(state.getLevel()).isEqualTo("HALTED");
        assertThat(state.getConsecutiveDemotions()).isZero();
        verify(alertEventService).publish(
                eq(USER_ID), eq("LADDER_DEMOTED"), eq(AlertLevel.CRITICAL), any(), any(), any(), any());
    }

    /** 降级优先于晋级：连亏 3 笔但样本与均值也达标 → 降级而不是晋级。 */
    @Test
    void demotionTakesPriorityOverPromotion() {
        StrategyLadderState state = givenState("L1", 10, 0, 0, 0);
        // 连亏 3 笔（触发降级），均值 / t 值 / 回撤全部满足晋级条件
        StrategyLadderStatsService.LadderStats stats = new StrategyLadderStatsService.LadderStats(
                60, new BigDecimal("0.01"), new BigDecimal("2.5"), new BigDecimal("1.2"),
                new BigDecimal("500"), new BigDecimal("5"), 3, new BigDecimal("100"), 29,
                new BigDecimal("10000"));
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(stats);

        evaluateSingle();

        assertThat(state.getLevel()).isEqualTo("L0");
    }

    /** 告警发布失败：迁移已落库（save 被调用、重读状态为新等级），不向上抛异常。 */
    @Test
    void alertFailureDoesNotRollBackTransition() {
        StrategyLadderState state = givenState("L1", 10, 0, 0, 0);
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(passingStats(60));
        givenStrategy(USER_ID);
        when(alertEventService.publish(
                any(), any(), any(), any(), any(), any(), any()))
                .thenThrow(new RuntimeException("alert channel down"));

        assertThatCode(this::evaluateSingle).doesNotThrowAnyException();

        verify(stateRepository).save(state);
        assertThat(state.getLevel()).isEqualTo("L2");
        verify(stateService).recordEvent(eq(STRATEGY_ID), eq(LadderLevel.L1), eq(LadderLevel.L2), any(), any());
    }

    /** 平台策略（无属主）：迁移照常执行，只跳过告警。 */
    @Test
    void transitionWithoutOwnerSkipsAlertOnly() {
        StrategyLadderState state = givenState("L1", 10, 0, 0, 0);
        when(statsService.stats(eq(STRATEGY_ID), any())).thenReturn(passingStats(60));
        givenStrategy(null);

        evaluateSingle();

        assertThat(state.getLevel()).isEqualTo("L2");
        verify(alertEventService, never()).publish(any(), any(), any(), any(), any(), any(), any());
    }

    private String stateLevel() {
        return stateRepository.findById(STRATEGY_ID).orElseThrow().getLevel();
    }

    /** L2 → L3 样本（120 笔达标），仅夏普可调。 */
    private static StrategyLadderStatsService.LadderStats statsWithSharpe(BigDecimal sharpe) {
        return new StrategyLadderStatsService.LadderStats(
                120, new BigDecimal("0.01"), new BigDecimal("2.5"), sharpe,
                new BigDecimal("500"), new BigDecimal("5"), 0, new BigDecimal("100"), 29,
                new BigDecimal("10000"));
    }

    /** 连亏 / 日亏样本：连亏指定笔数、今日盈亏指定值。 */
    private static StrategyLadderStatsService.LadderStats lossingStats(
            int consecutiveLosses, BigDecimal todayPnl) {
        return new StrategyLadderStatsService.LadderStats(
                10, new BigDecimal("-0.01"), BigDecimal.ZERO, BigDecimal.ZERO,
                new BigDecimal("100"), new BigDecimal("1"), consecutiveLosses, todayPnl, 29,
                new BigDecimal("10000"));
    }
}
