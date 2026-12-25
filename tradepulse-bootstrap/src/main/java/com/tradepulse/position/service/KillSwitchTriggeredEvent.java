package com.tradepulse.position.service;

import java.time.Instant;

/**
 * 熔断「从无到有」触发事件（需求 §6.1 第 5 条）：由 {@link RiskStateService#trigger} 在
 * 状态落库后发布，{@code @TransactionalEventListener(AFTER_COMMIT)} 的监听器把该账户的
 * 执行模式强制降级为 MANUAL。已熔断账户重复 TRIGGER（fresh = false）不发布。
 *
 * @param accountId   被熔断的账户 ID
 * @param reason      熔断原因（已做缺省归一，不为空串）
 * @param triggeredAt 熔断写入的 killTriggeredAt
 */
public record KillSwitchTriggeredEvent(Long accountId, String reason, Instant triggeredAt) {
}
