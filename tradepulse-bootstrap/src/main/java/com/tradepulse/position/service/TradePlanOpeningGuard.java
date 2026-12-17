package com.tradepulse.position.service;

import java.time.Instant;
import java.util.Optional;

import org.springframework.stereotype.Component;

import com.tradepulse.position.domain.PositionPlan;
import com.tradepulse.strategy.domain.Signal;
import com.tradepulse.strategy.repo.SignalRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.TradeTaskLock;

import jakarta.persistence.EntityNotFoundException;
import lombok.RequiredArgsConstructor;

/**
 * F-07：计划开新仓前的交易状态与信号时效守卫（只拦开仓；反向只平仓不经过这里）。
 *
 * <p>计划带 {@code trade_task_id} 时，交易已关闭、已暂停，或来源信号收盘早于交易本次生效
 * 时间（最近一次 ENABLED / RESUMED 日志，缺省回退交易创建时间）都不得再开新仓。
 * 返回 {@code Optional<String>} 为拦截原因（中文文案）；空表示放行。
 */
@Component
@RequiredArgsConstructor
public class TradePlanOpeningGuard {

    private final TradeTaskRepository tradeTaskRepository;
    private final TradeTaskLogRepository tradeTaskLogRepository;
    private final SignalRepository signalRepository;
    private final TradeTaskLock tradeTaskLock;

    /** 返回开仓拦截原因；无交易归因（独立手动计划）或状态允许时返回空。 */
    public Optional<String> openingBlockReason(PositionPlan plan) {
        if (plan.getTradeTaskId() == null) {
            return Optional.empty();
        }
        TradeTask task = tradeTaskRepository.findById(plan.getTradeTaskId()).orElse(null);
        if (task == null) {
            return Optional.of("关联交易不存在，未执行计划");
        }
        // F-07：先锁定交易行并刷新为最新已提交状态（同时覆盖持久化上下文里的旧副本），
        // 锁保持到执行事务结束（下单与计划更新之后），与关闭 / 暂停 / 冻结形成先后关系。
        try {
            tradeTaskLock.lock(task);
        } catch (EntityNotFoundException ex) {
            return Optional.of("关联交易不存在，未执行计划");
        }
        if (!task.isEnabled()) {
            return Optional.of("交易已关闭，未执行计划：关闭前的信号计划不再开仓");
        }
        if (task.getSuspendedReason() != null) {
            if (TradeTask.REASON_ACCOUNT_FROZEN.equals(task.getSuspendedReason())) {
                return Optional.of("交易已暂停（原因 ACCOUNT_FROZEN），未执行计划："
                        + "请先解冻账户并恢复交易，恢复前的信号计划不再开仓");
            }
            return Optional.of("交易已暂停（原因 " + task.getSuspendedReason()
                    + "），未执行计划：请先恢复交易，恢复前的信号计划不再开仓");
        }
        if (plan.getSignalId() != null) {
            Signal signal = signalRepository.findById(plan.getSignalId()).orElse(null);
            if (signal != null) {
                Instant barClose = SignalPlanPoller.barClosedAt(signal);
                Instant effectiveAt = tradeTaskLogRepository.findLatestEnabledAt(task.getId())
                        .orElse(task.getCreatedAt());
                if (barClose != null && effectiveAt != null && barClose.isBefore(effectiveAt)) {
                    return Optional.of("信号早于交易本次生效时间（" + effectiveAt
                            + "），未执行计划：请等待新的信号计划");
                }
            }
        }
        return Optional.empty();
    }
}
