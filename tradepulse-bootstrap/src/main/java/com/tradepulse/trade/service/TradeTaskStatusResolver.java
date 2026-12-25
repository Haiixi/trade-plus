package com.tradepulse.trade.service;

import org.springframework.stereotype.Component;

import com.tradepulse.account.support.AccountAuthStatus;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.subscription.domain.StrategySubscription;
import com.tradepulse.trade.domain.TradeTask;

/**
 * 交易状态推导（需求 §5.4）：开关（enabled）表达用户意图，运行状况读取时计算、不落库。
 * 顺序即优先级：先看开关，再看显式暂停原因，再推导系统性暂停（策略 / 授权 / 订阅 / 执行模式），
 * 实盘账户且非 REAL 意图按影子运行呈现；REAL 交易走到 RUNNING，其余为运行中。
 *
 * <p>纯函数（输入为聚合好的快照），便于单测；聚合在 TradeTaskService.viewOf 完成。
 */
@Component
public class TradeTaskStatusResolver {

    public static final String STATUS_OFF = "OFF";
    public static final String STATUS_RUNNING = "RUNNING";
    public static final String STATUS_PAUSED = "PAUSED";
    public static final String STATUS_SHADOW = "SHADOW";

    private static final String STRATEGY_STATUS_ACTIVE = "ACTIVE";
    private static final String STRATEGY_STATUS_ERROR = "ERROR";
    private static final String SUBSCRIPTION_STATUS_PAUSED = "PAUSED";
    private static final String ACCOUNT_MODE_LIVE = "LIVE";

    /** 状态推导输入快照：全部字段可空安全（null 按未暂停 / 未失效处理）。 */
    public record StatusInput(
            boolean enabled,
            boolean accountFrozen,
            String suspendedReason,
            String strategyStatus,
            String authStatus,
            String subscriptionStatus,
            String executionJsonMode,
            String tradeExecutionMode,
            String resolvedExecutionMode,
            boolean liveAccount,
            boolean realExecution) {

        public static StatusInput of(
                TradeTask task,
                Account account,
                Strategy strategy,
                StrategySubscription subscription,
                String authStatus,
                String executionJsonMode,
                String resolvedExecutionMode) {
            return new StatusInput(
                    task.isEnabled(),
                    account != null && Account.STATUS_FROZEN.equals(account.getStatus()),
                    task.getSuspendedReason(),
                    strategy == null ? null : strategy.getStatus(),
                    authStatus,
                    subscription == null ? null : subscription.getStatus(),
                    executionJsonMode,
                    task.getExecutionMode(),
                    resolvedExecutionMode,
                    account != null && ACCOUNT_MODE_LIVE.equals(account.getMode()),
                    TradeTask.EXECUTION_CHANNEL_REAL.equals(task.getExecutionChannel()));
        }
    }

    /** 推导结果：状态 + 暂停原因（OFF / RUNNING / SHADOW 时为 null）。 */
    public record Resolved(String status, String pauseReason) {
    }

    public Resolved resolve(StatusInput input) {
        // 1) 用户意图：未开启就是 OFF（关闭时 suspendedReason 已复位）
        if (!input.enabled()) {
            return new Resolved(STATUS_OFF, null);
        }
        // 2) 账户冻结：批量恢复接口按这个原因恢复
        if (input.accountFrozen()) {
            return new Resolved(STATUS_PAUSED, TradeTask.REASON_ACCOUNT_FROZEN);
        }
        // 3) 系统已写入的暂停原因（冻结联动等）
        if (input.suspendedReason() != null && !input.suspendedReason().isBlank()) {
            return new Resolved(STATUS_PAUSED, input.suspendedReason());
        }
        // 4) 策略不在正常状态
        if (input.strategyStatus() == null || !STRATEGY_STATUS_ACTIVE.equals(input.strategyStatus())) {
            return new Resolved(
                    STATUS_PAUSED,
                    STRATEGY_STATUS_ERROR.equals(input.strategyStatus())
                            ? TradeTask.REASON_STRATEGY_ERROR
                            : TradeTask.REASON_STRATEGY_PAUSED);
        }
        // 5) 实盘授权失效
        if (AccountAuthStatus.UNCONFIGURED.equals(input.authStatus())
                || "INVALID".equals(input.authStatus())) {
            return new Resolved(STATUS_PAUSED, TradeTask.REASON_AUTH_INVALID);
        }
        // 6) 订阅被停用或执行配置被复位（旧入口改动、订阅 PATCH 等）
        boolean executionOff = SUBSCRIPTION_STATUS_PAUSED.equals(input.subscriptionStatus())
                || "OFF".equalsIgnoreCase(input.executionJsonMode())
                || input.executionJsonMode() == null;
        if (executionOff) {
            return new Resolved(STATUS_PAUSED, TradeTask.REASON_EXECUTION_OFF);
        }
        // 7) 执行方式是自动但解析出的执行模式是人工（熔断降级、执行模式被改等造成）
        if (TradeTask.MODE_AUTO.equals(input.tradeExecutionMode())
                && "MANUAL".equalsIgnoreCase(input.resolvedExecutionMode())) {
            return new Resolved(STATUS_PAUSED, TradeTask.REASON_EXECUTION_MODE_OFF);
        }
        // 8) 实盘账户且非 REAL 意图：影子运行（计划链路不下真单，只记假设订单）；
        //    REAL 交易由统一准入与真实执行链路接管，走到 RUNNING
        if (input.liveAccount() && !input.realExecution()) {
            return new Resolved(STATUS_SHADOW, null);
        }
        return new Resolved(STATUS_RUNNING, null);
    }
}
