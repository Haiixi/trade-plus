package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThatCode;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.time.Instant;

import org.junit.jupiter.api.Test;

/**
 * 熔断 → 执行模式联动监听（需求 §6.1 第 5 条）：AFTER_COMMIT 后委托 Guard 独立事务降级，
 * 降级失败不影响熔断本身。
 */
class KillSwitchExecutionModeListenerTest {

    @Test
    void delegatesToGuardWithEventPayload() {
        ExecutionModeGuard guard = mock(ExecutionModeGuard.class);
        KillSwitchExecutionModeListener listener = new KillSwitchExecutionModeListener(guard);
        Instant triggeredAt = Instant.now();

        listener.onKillSwitchTriggered(new KillSwitchTriggeredEvent(7L, "日亏损超限", triggeredAt));

        verify(guard).forceManualForAccount(eq(7L), eq("日亏损超限"));
    }

    /** Guard 抛错只吞掉（熔断已提交，不应把异常抛回提交后的调用栈）。 */
    @Test
    void guardFailureIsSwallowed() {
        ExecutionModeGuard guard = mock(ExecutionModeGuard.class);
        when(guard.forceManualForAccount(org.mockito.ArgumentMatchers.anyLong(), anyString()))
                .thenThrow(new IllegalStateException("库连接中断"));
        KillSwitchExecutionModeListener listener = new KillSwitchExecutionModeListener(guard);

        assertThatCode(() -> listener.onKillSwitchTriggered(
                new KillSwitchTriggeredEvent(7L, "日亏损超限", Instant.now())))
                .doesNotThrowAnyException();
    }
}
