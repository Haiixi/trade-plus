package com.tradepulse.trade.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyBoolean;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.Test;

import com.tradepulse.auth.domain.User;
import com.tradepulse.auth.domain.UserRole;
import com.tradepulse.auth.repo.UserRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.domain.TradeTaskLog;
import com.tradepulse.trade.dto.response.EnableTradeTaskResponse;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;

/** T13：调度器只对模拟账户自动开启，到期对两类账户都关闭。 */
class TradeTaskScheduleJobTest {

    private final TradeTaskRepository taskRepository = mock(TradeTaskRepository.class);
    private final TradeTaskLogRepository logRepository = mock(TradeTaskLogRepository.class);
    private final AccountRepository accountRepository = mock(AccountRepository.class);
    private final UserRepository userRepository = mock(UserRepository.class);
    private final TradeTaskService tradeTaskService = mock(TradeTaskService.class);
    private final TradeTaskScheduleJob job = new TradeTaskScheduleJob(
            taskRepository, logRepository, accountRepository, userRepository, tradeTaskService);

    @Test
    void autoStartsPaperTaskOnce() {
        TradeTask task = task();
        task.setScheduledStartAt(Instant.now().minusSeconds(5));
        Account account = account("PAPER");
        User user = user(task.getUserId());
        when(taskRepository
                .findByEnabledFalseAndArchivedFalseAndScheduledStartAtLessThanEqualAndAutoStartAttemptedAtIsNull(any()))
                .thenReturn(List.of(task));
        when(taskRepository
                .findByEnabledTrueAndArchivedFalseAndExpiresAtLessThanEqual(any()))
                .thenReturn(List.of());
        when(accountRepository.findById(task.getAccountId())).thenReturn(Optional.of(account));
        when(userRepository.findById(task.getUserId())).thenReturn(Optional.of(user));
        when(tradeTaskService.enable(any(), anyString(), any()))
                .thenReturn(EnableTradeTaskResponse.success(null, null));
        when(taskRepository.findById(task.getId())).thenReturn(Optional.of(task));

        job.poll();

        verify(tradeTaskService).enable(any(), eq(task.getPublicId().toString()), any());
        assertThat(task.getAutoStartAttemptedAt()).isNotNull();
        verify(logRepository).save(any(TradeTaskLog.class));
    }

    @Test
    void doesNotAutoStartLiveTask() {
        TradeTask task = task();
        task.setScheduledStartAt(Instant.now().minusSeconds(5));
        Account liveAccount = account("LIVE");
        when(taskRepository
                .findByEnabledFalseAndArchivedFalseAndScheduledStartAtLessThanEqualAndAutoStartAttemptedAtIsNull(any()))
                .thenReturn(List.of(task));
        when(taskRepository
                .findByEnabledTrueAndArchivedFalseAndExpiresAtLessThanEqual(any()))
                .thenReturn(List.of());
        when(accountRepository.findById(task.getAccountId()))
                .thenReturn(Optional.of(liveAccount));
        when(taskRepository.findById(task.getId())).thenReturn(Optional.of(task));

        job.poll();

        verify(tradeTaskService, never()).enable(any(), anyString(), any());
        assertThat(task.getAutoStartAttemptedAt()).isNotNull();
        verify(logRepository).save(any(TradeTaskLog.class));
    }

    @Test
    void disablesTaskAtExpiry() {
        TradeTask task = task();
        task.setEnabled(true);
        task.setExpiresAt(Instant.now().minusSeconds(5));
        when(taskRepository
                .findByEnabledFalseAndArchivedFalseAndScheduledStartAtLessThanEqualAndAutoStartAttemptedAtIsNull(any()))
                .thenReturn(List.of());
        when(taskRepository
                .findByEnabledTrueAndArchivedFalseAndExpiresAtLessThanEqual(any()))
                .thenReturn(List.of(task));
        when(userRepository.findById(task.getUserId()))
                .thenReturn(Optional.of(user(task.getUserId())));

        job.poll();

        verify(tradeTaskService).disable(any(), eq(task.getPublicId().toString()), eq(false));
        verify(logRepository).save(any(TradeTaskLog.class));
        assertThat(task.getAutoStartAttemptedAt()).isNull();
    }

    private static TradeTask task() {
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), 7L, "t", 1L, 42L, 2L,
                "BINANCE:SWAP:BTC-USDT", "1d", new BigDecimal("50"),
                TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setId(9L);
        return task;
    }

    private static Account account(String mode) {
        Account account = mock(Account.class);
        when(account.getMode()).thenReturn(mode);
        when(account.getId()).thenReturn(1L);
        return account;
    }

    private static User user(Long id) {
        User user = new User(UUID.randomUUID(), "u@example.com", "hash", UserRole.USER,
                com.tradepulse.auth.domain.UserStatus.ACTIVE, 0, Instant.now(), Instant.now());
        user.setId(id);
        return user;
    }
}
