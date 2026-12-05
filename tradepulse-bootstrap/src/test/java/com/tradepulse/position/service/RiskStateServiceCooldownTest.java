package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Optional;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.context.ApplicationEventPublisher;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.domain.RiskState;
import com.tradepulse.position.repo.RiskStateRepository;

/** 冷静期写入：取更晚时间、发 WARN 提醒（失败不影响状态）、RESET 同时对齐跟踪水位。 */
class RiskStateServiceCooldownTest {

    private static final long ACCOUNT_ID = 9L;
    private static final long USER_ID = 3L;

    private final RiskStateRepository repository = mock(RiskStateRepository.class);
    private final AccountRepository accountRepository = mock(AccountRepository.class);
    private final AlertEventService alertEventService = mock(AlertEventService.class);
    private final ApplicationEventPublisher eventPublisher = mock(ApplicationEventPublisher.class);
    private final Account account = mock(Account.class);

    private RiskStateService service;

    @BeforeEach
    void setUp() {
        service = new RiskStateService(repository, accountRepository, alertEventService, eventPublisher);
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(account.getUserId()).thenReturn(USER_ID);
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(Optional.of(account));
    }

    private void stubExisting(RiskState state) {
        when(repository.findById(ACCOUNT_ID)).thenReturn(Optional.of(state));
        when(repository.save(any(RiskState.class))).thenAnswer(invocation -> invocation.getArgument(0));
    }

    /** 冷静期写入并发 WARN 事件，eventKey = cooldown:{accountId}:{cooldownUntil}。 */
    @Test
    void cooldown_persistsAndPublishesWarnEvent() {
        stubExisting(RiskState.initial(ACCOUNT_ID));
        Instant until = Instant.now().plusSeconds(3600);

        RiskState saved = service.cooldown(ACCOUNT_ID, until, "连亏 2 笔，强制冷静期");

        assertThat(saved.getCooldownUntil()).isEqualTo(until);
        verify(alertEventService).publish(
                eq(USER_ID),
                eq("RISK_LIMIT_BREACH"),
                eq(AlertLevel.WARN),
                eq("账户进入冷静期"),
                anyString(),
                anyString(),
                eq("cooldown:" + ACCOUNT_ID + ":" + until));
    }

    /** 已有更晚的 cooldown_until：保留更晚的，eventKey 带保留后的时间。 */
    @Test
    void cooldown_keepsLaterExistingUntil() {
        Instant later = Instant.now().plusSeconds(10 * 3600);
        RiskState existing = RiskState.initial(ACCOUNT_ID);
        existing.setCooldownUntil(later);
        stubExisting(existing);

        RiskState saved = service.cooldown(
                ACCOUNT_ID, Instant.now().plusSeconds(600), "连亏 1 笔（更短的冷静期）");

        assertThat(saved.getCooldownUntil()).isEqualTo(later);
        ArgumentCaptor<String> eventKey = ArgumentCaptor.forClass(String.class);
        verify(alertEventService).publish(
                eq(USER_ID), eq("RISK_LIMIT_BREACH"), eq(AlertLevel.WARN),
                anyString(), anyString(), anyString(), eventKey.capture());
        assertThat(eventKey.getValue()).isEqualTo("cooldown:" + ACCOUNT_ID + ":" + later);
    }

    /** 告警抛错时冷静期仍然落库（沿用 publishKill 的 try-catch 惯例）。 */
    @Test
    void cooldown_alertFailureDoesNotBreakStateWrite() {
        stubExisting(RiskState.initial(ACCOUNT_ID));
        when(alertEventService.publish(
                any(), any(), any(), any(), any(), any(), any()))
                .thenThrow(new IllegalStateException("渠道超时"));
        Instant until = Instant.now().plusSeconds(600);

        RiskState saved = service.cooldown(ACCOUNT_ID, until, "连亏 2 笔");

        assertThat(saved.getCooldownUntil()).isEqualTo(until);
    }

    /** 人工 RESET（确认恢复）：清状态之外，峰值 / 当日基线对齐当前权益、连亏起点置为当前时间。 */
    @Test
    void reset_alignsTrackingWatermarksWithCurrentEquity() {
        RiskState existing = RiskState.initial(ACCOUNT_ID);
        existing.setKillTriggeredAt(Instant.now());
        existing.setKillReason("日亏损 5.0% 超过上限 4.0%（MEDIUM）");
        existing.setCooldownUntil(Instant.now().plusSeconds(600));
        existing.setPeakEquity(new BigDecimal("12000"));
        existing.setDayStartEquity(new BigDecimal("10000"));
        stubExisting(existing);
        Instant before = Instant.now();

        RiskState saved = service.reset(ACCOUNT_ID, new BigDecimal("9500"));

        assertThat(saved.killed()).isFalse();
        assertThat(saved.getCooldownUntil()).isNull();
        assertThat(saved.getPeakEquity()).isEqualByComparingTo("9500");
        assertThat(saved.getDayStartEquity()).isEqualByComparingTo("9500");
        assertThat(saved.getStreakResetAt()).isAfterOrEqualTo(before);
        assertThat(saved.getEquityDay()).isNotNull();
        verify(alertEventService, never()).publish(any(), any(), any(), any(), any(), any(), any());
    }

    /** 首次熔断（fresh）发布 KillSwitchTriggeredEvent，供监听器把执行模式强制降级为 MANUAL。 */
    @Test
    void triggerPublishesKillSwitchEventOnFreshTrigger() {
        stubExisting(RiskState.initial(ACCOUNT_ID));

        service.trigger(ACCOUNT_ID, "日亏损超限", false);

        ArgumentCaptor<KillSwitchTriggeredEvent> eventCaptor =
                ArgumentCaptor.forClass(KillSwitchTriggeredEvent.class);
        verify(eventPublisher).publishEvent(eventCaptor.capture());
        KillSwitchTriggeredEvent event = eventCaptor.getValue();
        assertThat(event.accountId()).isEqualTo(ACCOUNT_ID);
        assertThat(event.reason()).isEqualTo("日亏损超限");
        assertThat(event.triggeredAt()).isNotNull();
    }

    /** 已熔断账户重复 TRIGGER（fresh = false）不再发布事件；notify=false 也不影响事件发布。 */
    @Test
    void triggerDoesNotRepublishEventWhenAlreadyKilled() {
        RiskState killed = RiskState.initial(ACCOUNT_ID);
        killed.setKillTriggeredAt(Instant.now());
        killed.setKillReason("手动熔断");
        stubExisting(killed);

        service.trigger(ACCOUNT_ID, "再次熔断", false);

        verify(eventPublisher, never()).publishEvent(any(KillSwitchTriggeredEvent.class));
    }
}
