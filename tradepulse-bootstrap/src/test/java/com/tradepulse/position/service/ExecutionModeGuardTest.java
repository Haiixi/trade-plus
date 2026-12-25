package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatCode;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.util.List;
import java.util.Optional;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.SimpleTransactionStatus;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.execution.ExecutionModeLock;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.position.domain.ExecutionAudit;
import com.tradepulse.position.domain.ExecutionMode;
import com.tradepulse.position.repo.ExecutionAuditRepository;
import com.tradepulse.position.repo.ExecutionModeRepository;

/** 执行模式强制降级（需求 §6.1 第 5 / 6 条）：账户级与标的级降级范围、审计、告警。 */
class ExecutionModeGuardTest {

    private static final long ACCOUNT_ID = 7L;
    private static final long USER_ID = 3L;
    private static final String INSTRUMENT_ID = "ETH-USDT";

    private final ExecutionModeRepository modeRepository = mock(ExecutionModeRepository.class);
    private final ExecutionAuditRepository auditRepository = mock(ExecutionAuditRepository.class);
    private final AccountRepository accountRepository = mock(AccountRepository.class);
    private final AlertEventService alertEventService = mock(AlertEventService.class);
    private final ExecutionModeLock executionModeLock = mock(ExecutionModeLock.class);
    private final PlatformTransactionManager transactionManager = mock(PlatformTransactionManager.class);
    private final Account account = mock(Account.class);

    private ExecutionModeGuard guard;

    @BeforeEach
    void setUp() {
        org.mockito.Mockito.when(transactionManager.getTransaction(any(TransactionDefinition.class)))
                .thenReturn(new SimpleTransactionStatus());
        guard = new ExecutionModeGuard(
                modeRepository, auditRepository, accountRepository, alertEventService,
                executionModeLock, transactionManager);
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(account.getUserId()).thenReturn(USER_ID);
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(Optional.of(account));
    }

    private static ExecutionMode mode(Long strategyId, String instrumentId, ExecutionMode.Mode modeEnum) {
        ExecutionMode entity = ExecutionMode.of(ACCOUNT_ID, strategyId, instrumentId);
        entity.setMode(modeEnum.name());
        return entity;
    }

    /** 熔断降级：AUTO / AUTO_LIMITED 行逐行改 MANUAL 并逐行写审计；已是 MANUAL 的行不动、不写审计。 */
    @Test
    void forceManualForAccountDowngradesNonManualRowsAndAuditsEach() {
        ExecutionMode autoDefault = mode(null, null, ExecutionMode.Mode.AUTO);
        ExecutionMode autoLimitedInstrument = mode(null, INSTRUMENT_ID, ExecutionMode.Mode.AUTO_LIMITED);
        ExecutionMode manualInstrument = mode(null, "BTC-USDT", ExecutionMode.Mode.MANUAL);
        when(modeRepository.findByAccountId(ACCOUNT_ID))
                .thenReturn(List.of(autoDefault, autoLimitedInstrument, manualInstrument));

        int changed = guard.forceManualForAccount(ACCOUNT_ID, "日亏损超限");

        assertThat(changed).isEqualTo(2);
        assertThat(autoDefault.getMode()).isEqualTo("MANUAL");
        assertThat(autoLimitedInstrument.getMode()).isEqualTo("MANUAL");
        assertThat(manualInstrument.getMode()).isEqualTo("MANUAL");
        verify(modeRepository).save(autoDefault);
        verify(modeRepository).save(autoLimitedInstrument);
        // MANUAL 行不动
        verify(modeRepository, never()).save(manualInstrument);

        // 每个降级行一条 FORCE_MANUAL 审计
        ArgumentCaptor<ExecutionAudit> auditCaptor = ArgumentCaptor.forClass(ExecutionAudit.class);
        verify(auditRepository, times(2)).save(auditCaptor.capture());
        assertThat(auditCaptor.getAllValues()).allSatisfy(audit -> {
            assertThat(audit.getAction()).isEqualTo(ExecutionModeGuard.ACTION_FORCE_MANUAL);
            assertThat(audit.getAccountId()).isEqualTo(ACCOUNT_ID);
            assertThat(audit.getDetail()).contains("reason=日亏损超限;").contains("from=");
        });
    }

    /** 全部已是 MANUAL（或无行）时不写审计、不改任何行。 */
    @Test
    void forceManualForAccountDoesNothingWhenAllManualOrEmpty() {
        when(modeRepository.findByAccountId(ACCOUNT_ID))
                .thenReturn(List.of(mode(null, null, ExecutionMode.Mode.MANUAL)));

        assertThat(guard.forceManualForAccount(ACCOUNT_ID, "手动熔断")).isZero();

        verify(modeRepository, never()).save(any(ExecutionMode.class));
        verify(auditRepository, never()).save(any(ExecutionAudit.class));

        when(modeRepository.findByAccountId(ACCOUNT_ID)).thenReturn(List.of());
        assertThat(guard.forceManualForAccount(ACCOUNT_ID, "手动熔断")).isZero();
        verify(auditRepository, never()).save(any(ExecutionAudit.class));
    }

    /** 标的级降级：优先账户 + 标的行（非 MANUAL），默认行不动。 */
    @Test
    void forceManualForScopePrefersInstrumentRow() {
        ExecutionMode instrumentRow = mode(null, INSTRUMENT_ID, ExecutionMode.Mode.AUTO_LIMITED);
        ExecutionMode defaultRow = mode(null, null, ExecutionMode.Mode.AUTO);
        when(modeRepository.findByAccountIdAndStrategyIdIsNullAndInstrumentId(ACCOUNT_ID, INSTRUMENT_ID))
                .thenReturn(Optional.of(instrumentRow));
        when(modeRepository.findByAccountIdAndStrategyIdIsNullAndInstrumentIdIsNull(ACCOUNT_ID))
                .thenReturn(Optional.of(defaultRow));

        guard.forceManualForScope(ACCOUNT_ID, INSTRUMENT_ID, "预检不通过", 3, 3);

        assertThat(instrumentRow.getMode()).isEqualTo("MANUAL");
        assertThat(defaultRow.getMode()).isEqualTo("AUTO");
        verify(modeRepository).save(instrumentRow);
        verify(modeRepository, never()).save(defaultRow);
        ArgumentCaptor<ExecutionAudit> auditCaptor = ArgumentCaptor.forClass(ExecutionAudit.class);
        verify(auditRepository).save(auditCaptor.capture());
        assertThat(auditCaptor.getValue().getAction()).isEqualTo(ExecutionModeGuard.ACTION_FORCE_MANUAL);
        assertThat(auditCaptor.getValue().getDetail()).contains("instrument=" + INSTRUMENT_ID);
        assertDowngradeAlertPublished();
    }

    /** 标的行不存在（或已是 MANUAL）时退到账户默认行。 */
    @Test
    void forceManualForScopeFallsBackToDefaultRow() {
        ExecutionMode defaultRow = mode(null, null, ExecutionMode.Mode.AUTO);
        when(modeRepository.findByAccountIdAndStrategyIdIsNullAndInstrumentId(ACCOUNT_ID, INSTRUMENT_ID))
                .thenReturn(Optional.empty());
        when(modeRepository.findByAccountIdAndStrategyIdIsNullAndInstrumentIdIsNull(ACCOUNT_ID))
                .thenReturn(Optional.of(defaultRow));

        guard.forceManualForScope(ACCOUNT_ID, INSTRUMENT_ID, "超出单笔名义上限", 3, 3);

        assertThat(defaultRow.getMode()).isEqualTo("MANUAL");
        verify(modeRepository).save(defaultRow);
        verify(auditRepository).save(any(ExecutionAudit.class));
        assertDowngradeAlertPublished();
    }

    /** 两行都已是 MANUAL：不做任何事，不写审计、不发告警。 */
    @Test
    void forceManualForScopeDoesNothingWhenAlreadyManual() {
        when(modeRepository.findByAccountIdAndStrategyIdIsNullAndInstrumentId(ACCOUNT_ID, INSTRUMENT_ID))
                .thenReturn(Optional.of(mode(null, INSTRUMENT_ID, ExecutionMode.Mode.MANUAL)));
        when(modeRepository.findByAccountIdAndStrategyIdIsNullAndInstrumentIdIsNull(ACCOUNT_ID))
                .thenReturn(Optional.of(mode(null, null, ExecutionMode.Mode.MANUAL)));

        guard.forceManualForScope(ACCOUNT_ID, INSTRUMENT_ID, "被拒", 3, 3);

        verify(modeRepository, never()).save(any(ExecutionMode.class));
        verify(auditRepository, never()).save(any(ExecutionAudit.class));
        verify(alertEventService, never()).publish(
                anyLong(), anyString(), any(), anyString(), anyString(), anyString(), anyString());
    }

    /** 告警发布失败只记日志，不影响降级写入：mode / audit 仍被保存，方法不向外抛异常。 */
    @Test
    void alertFailureDoesNotBreakDowngrade() {
        ExecutionMode defaultRow = mode(null, null, ExecutionMode.Mode.AUTO);
        when(modeRepository.findByAccountIdAndStrategyIdIsNullAndInstrumentId(ACCOUNT_ID, INSTRUMENT_ID))
                .thenReturn(Optional.empty());
        when(modeRepository.findByAccountIdAndStrategyIdIsNullAndInstrumentIdIsNull(ACCOUNT_ID))
                .thenReturn(Optional.of(defaultRow));
        when(alertEventService.publish(
                anyLong(), anyString(), any(), anyString(), anyString(), anyString(), anyString()))
                .thenThrow(new IllegalStateException("渠道超时"));

        assertThatCode(() -> guard.forceManualForScope(ACCOUNT_ID, INSTRUMENT_ID, "被拒", 3, 3))
                .doesNotThrowAnyException();

        assertThat(defaultRow.getMode()).isEqualTo("MANUAL");
        // 告警失败不得牵连降级与审计（告警在 REQUIRES_NEW 独立事务里，回滚只回滚告警）
        verify(modeRepository).save(defaultRow);
        verify(auditRepository).save(any(ExecutionAudit.class));
        verify(transactionManager, org.mockito.Mockito.atLeastOnce())
                .rollback(org.mockito.ArgumentMatchers.any(org.springframework.transaction.TransactionStatus.class));
    }

    /** 降级告警：RISK_LIMIT_BREACH / WARN，标题含标的，eventKey 带账户、标的与分钟粒度 UTC 时间。 */
    private void assertDowngradeAlertPublished() {
        ArgumentCaptor<String> titleCaptor = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> bodyCaptor = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> payloadCaptor = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> eventKeyCaptor = ArgumentCaptor.forClass(String.class);
        verify(alertEventService).publish(
                eq(USER_ID),
                eq("RISK_LIMIT_BREACH"),
                eq(AlertLevel.WARN),
                titleCaptor.capture(),
                bodyCaptor.capture(),
                payloadCaptor.capture(),
                eventKeyCaptor.capture());
        assertThat(titleCaptor.getValue())
                .contains("自动执行已降级为 MANUAL")
                .contains(INSTRUMENT_ID);
        assertThat(bodyCaptor.getValue()).contains("连续 3 次").contains("阈值 3");
        assertThat(payloadCaptor.getValue())
                .contains("\"accountId\":" + ACCOUNT_ID)
                .contains("\"instrumentId\":\"" + INSTRUMENT_ID + "\"")
                .contains("\"consecutiveRejections\":3");
        assertThat(eventKeyCaptor.getValue())
                .startsWith("auto-exec-manual:" + ACCOUNT_ID + ":" + INSTRUMENT_ID + ":");
    }
}
