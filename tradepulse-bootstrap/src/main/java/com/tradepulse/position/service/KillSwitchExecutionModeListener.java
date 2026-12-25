package com.tradepulse.position.service;

import org.springframework.stereotype.Component;
import org.springframework.transaction.event.TransactionPhase;
import org.springframework.transaction.event.TransactionalEventListener;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 熔断 → 执行模式联动（需求 §6.1 第 5 条）：熔断触发事务提交后，把该账户所有
 * AUTO / AUTO_LIMITED 执行模式强制降级为 MANUAL。
 *
 * <p>回调运行在原事务提交之后、同一线程里：写操作交给 {@link ExecutionModeGuard} 的
 * REQUIRES_NEW 方法独立提交，本类不再沿用（也不可沿用）原事务。
 * 人工 RESET 熔断<b>不恢复</b>被降级的模式（安全方向），用户需自行重新开启。
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class KillSwitchExecutionModeListener {

    private final ExecutionModeGuard executionModeGuard;

    @TransactionalEventListener(phase = TransactionPhase.AFTER_COMMIT)
    public void onKillSwitchTriggered(KillSwitchTriggeredEvent event) {
        try {
            executionModeGuard.forceManualForAccount(event.accountId(), event.reason());
        } catch (RuntimeException ex) {
            // 降级失败不影响熔断本身；留 ERROR 供人工排查补偿
            log.error("failed to force execution modes to MANUAL after kill-switch: accountId={}",
                    event.accountId(), ex);
        }
    }
}
