package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.CheckResult;
import com.tradepulse.position.domain.RiskLimits;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.domain.RiskTier;

/** 三项账户级限额的检测与自动触发（日亏损 / 回撤严格超过触发；连亏 ≥ 上限触发冷静期）。 */
class RiskBreachDetectorTest {

    private static final long ACCOUNT_ID = 7L;
    private static final RiskTier TIER = RiskTier.LOW;

    private final OrderRepository orderRepository = mock(OrderRepository.class);
    private final RiskStateService stateService = mock(RiskStateService.class);
    private final Account account = mock(Account.class);
    private final RiskState state = RiskState.initial(ACCOUNT_ID);

    private RiskBreachDetector detector;

    @BeforeEach
    void setUp() {
        detector = new RiskBreachDetector(orderRepository, stateService, 240);
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(ACCOUNT_ID, "FILLED"))
                .thenReturn(List.of());
    }

    private List<CheckResult> detect(
            BigDecimal equity, AccountRiskTracker.Observation observation, RiskState currentState) {
        return detector.detect(account, equity, TIER, RiskLimits.defaults(), observation, currentState);
    }

    private static AccountRiskTracker.Observation observation(String baseline, String peak) {
        return new AccountRiskTracker.Observation(new BigDecimal(baseline), new BigDecimal(peak), Instant.now());
    }

    /** 两笔亏损的往返成交（FIFO 顺序 = 列表顺序），最后一笔亏损在 lastLoss 平仓。 */
    private static List<Order> twoLosingRoundTrips(Instant lastLoss) {
        return List.of(
                filled("BUY", "1", "100", lastLoss.minusSeconds(3600)),
                filled("SELL", "1", "90", lastLoss.minusSeconds(3500)),
                filled("BUY", "1", "100", lastLoss.minusSeconds(120)),
                filled("SELL", "1", "90", lastLoss));
    }

    private static CheckResult check(List<CheckResult> checks, String code) {
        return checks.stream()
                .filter(c -> c.code().equals(code))
                .findFirst()
                .orElseThrow(() -> new AssertionError("缺少校验项 " + code));
    }

    private static Order filled(String side, String qty, String price, Instant filledAt) {
        return new Order(
                UUID.randomUUID(),
                ACCOUNT_ID,
                "ETH-USDT",
                side,
                new BigDecimal(qty),
                new BigDecimal(price),
                "FILLED",
                "PAPER",
                "test-" + filledAt,
                filledAt.minusSeconds(1),
                filledAt);
    }

    // —— 日亏损 ——

    @Test
    void dailyLoss_belowLimit_passes() {
        List<CheckResult> checks = detect(
                new BigDecimal("9900"),
                observation("10000", "10000"),
                state);

        CheckResult daily = check(checks, RiskBreachDetector.DAILY_LOSS_LIMIT);
        assertThat(daily.pass()).isTrue();
        assertThat(daily.blocking()).isTrue();
        assertThat(daily.detail()).contains("当日亏损 1.0% ≤ 上限 2.0%（LOW）");
        verifyNoInteractions(stateService);
    }

    @Test
    void dailyLoss_equalLimit_doesNotTrigger() {
        // 严格超过才触发：亏损恰好 2% = 上限 → 放行
        List<CheckResult> checks = detect(
                new BigDecimal("9800"),
                observation("10000", "10000"),
                state);

        assertThat(check(checks, RiskBreachDetector.DAILY_LOSS_LIMIT).pass()).isTrue();
        verifyNoInteractions(stateService);
    }

    @Test
    void dailyLoss_overLimit_triggersKillSwitch() {
        List<CheckResult> checks = detect(
                new BigDecimal("9700"),
                observation("10000", "10000"),
                state);

        CheckResult daily = check(checks, RiskBreachDetector.DAILY_LOSS_LIMIT);
        assertThat(daily.pass()).isFalse();
        assertThat(daily.detail()).isEqualTo("日亏损 3.0% 超过上限 2.0%（LOW），已触发熔断");
        verify(stateService).trigger(eq(ACCOUNT_ID), eq("日亏损 3.0% 超过上限 2.0%（LOW）"));
    }

    // —— 最大回撤 ——

    @Test
    void drawdown_belowLimit_passes() {
        // 当日基线 = 当前权益（日亏损 0），回撤由峰值水位表达：1% ≤ 10% → 通过
        List<CheckResult> checks = detect(
                new BigDecimal("9900"),
                observation("9900", "10000"),
                state);

        assertThat(check(checks, RiskBreachDetector.DRAWDOWN_LIMIT).pass()).isTrue();
        verifyNoInteractions(stateService);
    }

    @Test
    void drawdown_equalLimit_doesNotTrigger() {
        // 严格超过才触发：回撤恰好 10% = 上限 → 放行
        List<CheckResult> checks = detect(
                new BigDecimal("9000"),
                observation("9000", "10000"),
                state);

        assertThat(check(checks, RiskBreachDetector.DRAWDOWN_LIMIT).pass()).isTrue();
        verifyNoInteractions(stateService);
    }

    @Test
    void drawdown_overLimit_triggersKillSwitch() {
        List<CheckResult> checks = detect(
                new BigDecimal("8800"),
                observation("8800", "10000"),
                state);

        CheckResult drawdown = check(checks, RiskBreachDetector.DRAWDOWN_LIMIT);
        assertThat(drawdown.pass()).isFalse();
        assertThat(drawdown.detail()).contains("自权益峰值回撤 12.0% 超过上限 10.0%（LOW），已触发熔断");
        verify(stateService).trigger(eq(ACCOUNT_ID), eq("自权益峰值回撤 12.0% 超过上限 10.0%（LOW）"));
    }

    // —— 连亏 ——

    @Test
    void consecutiveLosses_belowLimit_passes() {
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(ACCOUNT_ID, "FILLED"))
                .thenReturn(List.of(
                        filled("BUY", "1", "100", Instant.now().minusSeconds(120)),
                        filled("SELL", "1", "95", Instant.now().minusSeconds(60))));

        List<CheckResult> checks = detect(
                new BigDecimal("10000"),
                observation("10000", "10000"),
                state);

        CheckResult streak = check(checks, RiskBreachDetector.CONSECUTIVE_LOSSES);
        assertThat(streak.pass()).isTrue();
        assertThat(streak.detail()).isEqualTo("连亏 1 笔，上限 2 笔（LOW）");
        verifyNoInteractions(stateService);
    }

    @Test
    void consecutiveLosses_overLimit_triggersCooldownFromLastLoss() {
        Instant lastLoss = Instant.now().minusSeconds(60);
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(ACCOUNT_ID, "FILLED"))
                .thenReturn(List.of(
                        filled("BUY", "1", "100", lastLoss.minusSeconds(120)),
                        filled("SELL", "1", "95", lastLoss.minusSeconds(60)),
                        filled("BUY", "1", "100", lastLoss.minusSeconds(30)),
                        filled("SELL", "1", "90", lastLoss)));

        List<CheckResult> checks = detect(
                new BigDecimal("10000"),
                observation("10000", "10000"),
                state);

        CheckResult streak = check(checks, RiskBreachDetector.CONSECUTIVE_LOSSES);
        assertThat(streak.pass()).isFalse();
        assertThat(streak.detail()).startsWith("连亏 2 笔，达到上限 2 笔（LOW），已触发冷静期至 ");
        // 冷静期从最近一笔亏损起算（+240 分钟），不是从当前时间
        ArgumentCaptor<Instant> until = ArgumentCaptor.forClass(Instant.class);
        verify(stateService).cooldown(eq(ACCOUNT_ID), until.capture(), any());
        assertThat(until.getValue()).isAfter(Instant.now());
    }

    @Test
    void consecutiveLosses_cooldownAlreadyExpired_doesNotRePunish() {
        // 连亏 2 笔且最近一笔亏损在 5 小时前：240 分钟冷静期实际已过，不再补罚
        Instant lastLoss = Instant.now().minusSeconds(5 * 3600);
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(ACCOUNT_ID, "FILLED"))
                .thenReturn(twoLosingRoundTrips(lastLoss));

        List<CheckResult> checks = detect(
                new BigDecimal("10000"),
                observation("10000", "10000"),
                state);

        CheckResult streak = check(checks, RiskBreachDetector.CONSECUTIVE_LOSSES);
        assertThat(streak.pass()).isTrue();
        assertThat(streak.detail()).contains("连亏 2 笔").contains("冷静期已于").contains("结束");
        verifyNoInteractions(stateService);
    }

    @Test
    void consecutiveLosses_resetStartsCountingAfterStreakResetAt() {
        // RESET 后：streak_reset_at 之前的亏损不再计数，其后的盈利打断 → 连亏 1
        Instant resetAt = Instant.now().minusSeconds(300);
        RiskState reset = RiskState.initial(ACCOUNT_ID);
        reset.setStreakResetAt(resetAt);
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(ACCOUNT_ID, "FILLED"))
                .thenReturn(List.of(
                        filled("BUY", "1", "100", resetAt.minusSeconds(120)),
                        filled("SELL", "1", "90", resetAt.minusSeconds(60)),
                        filled("BUY", "1", "100", resetAt.plusSeconds(60)),
                        filled("SELL", "1", "105", resetAt.plusSeconds(120)),
                        filled("BUY", "1", "100", resetAt.plusSeconds(180)),
                        filled("SELL", "1", "99", resetAt.plusSeconds(240))));

        List<CheckResult> checks = detect(
                new BigDecimal("10000"),
                observation("10000", "10000"),
                reset);

        assertThat(check(checks, RiskBreachDetector.CONSECUTIVE_LOSSES).detail())
                .isEqualTo("连亏 1 笔，上限 2 笔（LOW）");
        verifyNoInteractions(stateService);
    }

    @Test
    void consecutiveLosses_zeroPnlBreaksStreak() {
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(ACCOUNT_ID, "FILLED"))
                .thenReturn(List.of(
                        filled("BUY", "1", "100", Instant.now().minusSeconds(180)),
                        filled("SELL", "1", "90", Instant.now().minusSeconds(120)),
                        filled("BUY", "1", "100", Instant.now().minusSeconds(90)),
                        filled("SELL", "1", "100", Instant.now().minusSeconds(60))));

        List<CheckResult> checks = detect(
                new BigDecimal("10000"),
                observation("10000", "10000"),
                state);

        // 亏损之后一笔 0 盈亏打断 → 连亏 0
        assertThat(check(checks, RiskBreachDetector.CONSECUTIVE_LOSSES).detail())
                .isEqualTo("连亏 0 笔，上限 2 笔（LOW）");
        verifyNoInteractions(stateService);
    }

    @Test
    void consecutiveLosses_alreadyCooledForSameLoss_passesWithoutExtending() {
        // 同一笔亏损第二次评估：冷静期已覆盖到 lastLossAt + 240 分钟 → 放行（由 COOLDOWN 检查拦截）、不延长
        Instant lastLoss = Instant.now().minusSeconds(120);
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(ACCOUNT_ID, "FILLED"))
                .thenReturn(twoLosingRoundTrips(lastLoss));
        RiskState cooled = RiskState.initial(ACCOUNT_ID);
        cooled.setCooldownUntil(lastLoss.plus(detector.cooldownDuration()));

        List<CheckResult> checks = detect(
                new BigDecimal("10000"),
                observation("10000", "10000"),
                cooled);

        CheckResult streak = check(checks, RiskBreachDetector.CONSECUTIVE_LOSSES);
        assertThat(streak.pass()).isTrue();
        assertThat(streak.detail()).contains("连亏 2 笔").contains("由冷静期拦截").doesNotContain("已触发");
        verify(stateService, never()).cooldown(any(), any(), any());
    }

    @Test
    void consecutiveLosses_existingLaterCooldown_isKept() {
        // 连亏 2 笔 + 已有人工设置的更晚冷静期：不被更早的自动冷静期覆盖
        Instant lastLoss = Instant.now().minusSeconds(120);
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(ACCOUNT_ID, "FILLED"))
                .thenReturn(twoLosingRoundTrips(lastLoss));
        Instant manualUntil = Instant.now().plusSeconds(10 * 3600);
        RiskState cooled = RiskState.initial(ACCOUNT_ID);
        cooled.setCooldownUntil(manualUntil);

        List<CheckResult> checks = detect(
                new BigDecimal("10000"),
                observation("10000", "10000"),
                cooled);

        CheckResult streak = check(checks, RiskBreachDetector.CONSECUTIVE_LOSSES);
        assertThat(streak.pass()).isTrue();
        assertThat(streak.detail()).contains("连亏 2 笔").contains(manualUntil.toString());
        verify(stateService, never()).cooldown(any(), any(), any());
    }

    @Test
    void consecutiveLosses_shorterExistingCooldown_isExtendedToFullWindow() {
        // 连亏 2 笔 + 已有较早结束的冷静期（人工 30 分钟）：自动触发延长到 lastLossAt + 240 分钟
        Instant lastLoss = Instant.now().minusSeconds(120);
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(ACCOUNT_ID, "FILLED"))
                .thenReturn(twoLosingRoundTrips(lastLoss));
        RiskState cooled = RiskState.initial(ACCOUNT_ID);
        cooled.setCooldownUntil(Instant.now().plusSeconds(1800));

        List<CheckResult> checks = detect(
                new BigDecimal("10000"),
                observation("10000", "10000"),
                cooled);

        assertThat(check(checks, RiskBreachDetector.CONSECUTIVE_LOSSES).pass()).isFalse();
        ArgumentCaptor<Instant> until = ArgumentCaptor.forClass(Instant.class);
        verify(stateService).cooldown(eq(ACCOUNT_ID), until.capture(), any());
        assertThat(until.getValue()).isAfter(cooled.getCooldownUntil());
    }
}
