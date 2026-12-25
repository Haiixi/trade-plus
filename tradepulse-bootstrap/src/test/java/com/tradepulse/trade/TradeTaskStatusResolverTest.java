package com.tradepulse.trade;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;

import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.service.TradeTaskStatusResolver;

/**
 * 交易状态推导单测（任务说明 §3.5）：覆盖每个暂停原因与 SHADOW / RUNNING / OFF。
 * 纯函数，不起 Spring；输入快照手工构造。
 */
class TradeTaskStatusResolverTest {

    private final TradeTaskStatusResolver resolver = new TradeTaskStatusResolver();

    private static TradeTaskStatusResolver.StatusInput input(
            boolean enabled,
            String suspendedReason,
            String strategyStatus,
            String authStatus,
            String subscriptionStatus,
            String executionJsonMode,
            String tradeExecutionMode,
            String resolvedExecutionMode,
            boolean accountFrozen,
            boolean liveAccount) {
        return input(
                enabled, suspendedReason, strategyStatus, authStatus, subscriptionStatus,
                executionJsonMode, tradeExecutionMode, resolvedExecutionMode, accountFrozen,
                liveAccount, false);
    }

    private static TradeTaskStatusResolver.StatusInput input(
            boolean enabled,
            String suspendedReason,
            String strategyStatus,
            String authStatus,
            String subscriptionStatus,
            String executionJsonMode,
            String tradeExecutionMode,
            String resolvedExecutionMode,
            boolean accountFrozen,
            boolean liveAccount,
            boolean realExecution) {
        return new TradeTaskStatusResolver.StatusInput(
                enabled, accountFrozen, suspendedReason, strategyStatus, authStatus,
                subscriptionStatus, executionJsonMode, tradeExecutionMode,
                resolvedExecutionMode, liveAccount, realExecution);
    }

    /** 全部正常的开启中模拟交易 → RUNNING。 */
    @Test
    void runningWhenEverythingHealthy() {
        TradeTaskStatusResolver.Resolved resolved = resolver.resolve(input(
                true, null, "ACTIVE", null, "ACTIVE", "PAPER", "AUTO", "AUTO", false, false));
        assertThat(resolved.status()).isEqualTo("RUNNING");
        assertThat(resolved.pauseReason()).isNull();
    }

    /** 未开启 → OFF（即使其它状态异常，关闭的交易只呈现 OFF）。 */
    @Test
    void offWhenDisabled() {
        assertThat(resolver.resolve(input(
                false, "ACCOUNT_FROZEN", "ACTIVE", null, "ACTIVE", "PAPER", "AUTO", "AUTO",
                false, false)).status()).isEqualTo("OFF");
        assertThat(resolver.resolve(input(false, null, "PAUSED", null, "PAUSED", "OFF", "AUTO", "MANUAL",
                false, false)).status()).isEqualTo("OFF");
    }

    /** 账户冻结 → PAUSED + ACCOUNT_FROZEN。 */
    @Test
    void pausedWithAccountFrozen() {
        TradeTaskStatusResolver.Resolved resolved = resolver.resolve(input(
                true, null, "ACTIVE", null, "ACTIVE", "PAPER", "AUTO", "AUTO", true, false));
        assertThat(resolved.status()).isEqualTo("PAUSED");
        assertThat(resolved.pauseReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
    }

    /** 已写入的暂停原因原样透出。 */
    @Test
    void pausedWithStoredReason() {
        for (String reason : new String[] {
                TradeTask.REASON_ACCOUNT_FROZEN, TradeTask.REASON_STRATEGY_PAUSED,
                TradeTask.REASON_STRATEGY_ERROR, TradeTask.REASON_AUTH_INVALID,
                TradeTask.REASON_EXECUTION_OFF, TradeTask.REASON_EXECUTION_MODE_OFF}) {
            TradeTaskStatusResolver.Resolved resolved = resolver.resolve(input(
                    true, reason, "ACTIVE", null, "ACTIVE", "PAPER", "AUTO", "AUTO", false, false));
            assertThat(resolved.status()).as(reason).isEqualTo("PAUSED");
            assertThat(resolved.pauseReason()).as(reason).isEqualTo(reason);
        }
    }

    /** 策略暂停 / 出错 → STRATEGY_PAUSED / STRATEGY_ERROR；策略不存在同样暂停。 */
    @Test
    void pausedWhenStrategyNotActive() {
        assertThat(resolver.resolve(input(
                true, null, "PAUSED", null, "ACTIVE", "PAPER", "AUTO", "AUTO", false, false)).pauseReason())
                .isEqualTo(TradeTask.REASON_STRATEGY_PAUSED);
        assertThat(resolver.resolve(input(
                true, null, "ERROR", null, "ACTIVE", "PAPER", "AUTO", "AUTO", false, false)).pauseReason())
                .isEqualTo(TradeTask.REASON_STRATEGY_ERROR);
        assertThat(resolver.resolve(input(
                true, null, null, null, "ACTIVE", "PAPER", "AUTO", "AUTO", false, false)).status())
                .isEqualTo("PAUSED");
    }

    /** 实盘授权失效 / 未配置 → AUTH_INVALID。 */
    @Test
    void pausedWhenAuthInvalidOrUnconfigured() {
        assertThat(resolver.resolve(input(
                true, null, "ACTIVE", "INVALID", "ACTIVE", "LIVE", "AUTO", "AUTO", false, true)).pauseReason())
                .isEqualTo(TradeTask.REASON_AUTH_INVALID);
        assertThat(resolver.resolve(input(
                true, null, "ACTIVE", "UNCONFIGURED", "ACTIVE", "LIVE", "AUTO", "AUTO", false, true)).pauseReason())
                .isEqualTo(TradeTask.REASON_AUTH_INVALID);
        // PENDING 不算失效
        assertThat(resolver.resolve(input(
                true, null, "ACTIVE", "PENDING", "ACTIVE", "LIVE", "AUTO", "AUTO", false, true)).status())
                .isEqualTo("SHADOW");
    }

    /** 订阅停用 / execution_json 复位 OFF → EXECUTION_OFF。 */
    @Test
    void pausedWhenExecutionOff() {
        assertThat(resolver.resolve(input(
                true, null, "ACTIVE", null, "PAUSED", "PAPER", "AUTO", "AUTO", false, false)).pauseReason())
                .isEqualTo(TradeTask.REASON_EXECUTION_OFF);
        assertThat(resolver.resolve(input(
                true, null, "ACTIVE", null, "ACTIVE", "OFF", "AUTO", "AUTO", false, false)).pauseReason())
                .isEqualTo(TradeTask.REASON_EXECUTION_OFF);
        assertThat(resolver.resolve(input(
                true, null, "ACTIVE", null, "ACTIVE", null, "AUTO", "AUTO", false, false)).pauseReason())
                .isEqualTo(TradeTask.REASON_EXECUTION_OFF);
    }

    /** 执行方式 AUTO 但解析出的执行模式是 MANUAL（熔断降级等）→ EXECUTION_MODE_OFF。 */
    @Test
    void pausedWhenResolvedModeDowngraded() {
        assertThat(resolver.resolve(input(
                true, null, "ACTIVE", null, "ACTIVE", "PAPER", "AUTO", "MANUAL", false, false)).pauseReason())
                .isEqualTo(TradeTask.REASON_EXECUTION_MODE_OFF);
        // AUTO_LIMITED 不算降级
        assertThat(resolver.resolve(input(
                true, null, "ACTIVE", null, "ACTIVE", "PAPER", "AUTO", "AUTO_LIMITED", false, false)).status())
                .isEqualTo("RUNNING");
        // MANUAL 执行方式 + MANUAL 解析 = 正常
        assertThat(resolver.resolve(input(
                true, null, "ACTIVE", null, "ACTIVE", "PAPER", "MANUAL", "MANUAL", false, false)).status())
                .isEqualTo("RUNNING");
    }

    /** 实盘账户（含授权 PENDING）→ SHADOW；优先级在系统性暂停之后。 */
    @Test
    void shadowForLiveAccount() {
        assertThat(resolver.resolve(input(
                true, null, "ACTIVE", "ACTIVE", "ACTIVE", "LIVE", "AUTO", "AUTO", false, true)).status())
                .isEqualTo("SHADOW");
        // 实盘 + 冻结 → 仍是 PAUSED（冻结优先于 SHADOW）
        assertThat(resolver.resolve(input(
                true, null, "ACTIVE", "ACTIVE", "ACTIVE", "LIVE", "AUTO", "AUTO", true, true)).status())
                .isEqualTo("PAUSED");
    }

    /** 实盘 + REAL + 已开启且无暂停 → RUNNING，不再显示为影子。 */
    @Test
    void runningForLiveRealTask() {
        TradeTaskStatusResolver.Resolved resolved = resolver.resolve(input(
                true, null, "ACTIVE", "ACTIVE", "ACTIVE", "LIVE", "AUTO", "AUTO", false, true, true));
        assertThat(resolved.status()).isEqualTo("RUNNING");
        assertThat(resolved.pauseReason()).isNull();
    }

    /** REAL 交易仍受前 7 步暂停规则约束：授权失效 → PAUSED / AUTH_INVALID。 */
    @Test
    void realTaskStillPausedWhenAuthInvalid() {
        TradeTaskStatusResolver.Resolved resolved = resolver.resolve(input(
                true, null, "ACTIVE", "INVALID", "ACTIVE", "LIVE", "AUTO", "AUTO", false, true, true));
        assertThat(resolved.status()).isEqualTo("PAUSED");
        assertThat(resolved.pauseReason()).isEqualTo(TradeTask.REASON_AUTH_INVALID);
        // 冻结同样优先于 REAL 运行
        TradeTaskStatusResolver.Resolved frozen = resolver.resolve(input(
                true, null, "ACTIVE", "ACTIVE", "ACTIVE", "LIVE", "AUTO", "AUTO", true, true, true));
        assertThat(frozen.status()).isEqualTo("PAUSED");
        assertThat(frozen.pauseReason()).isEqualTo(TradeTask.REASON_ACCOUNT_FROZEN);
    }

    /** 实盘 + SHADOW（非 REAL）仍为 SHADOW。 */
    @Test
    void shadowRemainsForLiveShadowTask() {
        TradeTaskStatusResolver.Resolved resolved = resolver.resolve(input(
                true, null, "ACTIVE", "ACTIVE", "ACTIVE", "LIVE", "AUTO", "AUTO", false, true, false));
        assertThat(resolved.status()).isEqualTo("SHADOW");
        assertThat(resolved.pauseReason()).isNull();
    }
}
