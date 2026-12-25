package com.tradepulse.position.service;

import java.time.Instant;
import java.util.Objects;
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
 * 计划没有交易归因时按订阅认领当前交易后再做同样的检查。
 * 返回 {@code Optional<String>} 为拦截原因（中文文案）；空表示放行。
 */
@Component
@RequiredArgsConstructor
public class TradePlanOpeningGuard {

    private final TradeTaskRepository tradeTaskRepository;
    private final TradeTaskLogRepository tradeTaskLogRepository;
    private final SignalRepository signalRepository;
    private final TradeTaskLock tradeTaskLock;

    /** 返回开仓拦截原因；无交易归因（独立手动计划等）或状态允许时返回空。 */
    public Optional<String> openingBlockReason(PositionPlan plan) {
        boolean attributed = plan.getTradeTaskId() != null;
        TradeTask task = currentTradeTask(plan).orElse(null);
        if (task == null) {
            // 计划自带交易归因却查不到交易 → 拦截；没有归因、订阅下也没有同用户同账户的交易
            // （独立手动计划、融合组合 / 遗留策略路径、从未导入的存量订阅）→ 原行为，放行
            return attributed ? Optional.of("关联交易不存在，未执行计划") : Optional.empty();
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
                // 生效时间 = 最近一次 ENABLED / RESUMED 日志。计划自带归因时没有开启日志回退交易创建时间（原口径不变）；
                // 按订阅认领的交易不回退创建时间——懒导入后用户从未重新开启的运行中交易，不拦截导入前收盘的计划
                // （需求 §5.9「不影响运行」）；冻结导入后再恢复 / 重新开启的交易必有 RESUMED / ENABLED 日志，
                // 晚于冻结前信号的收盘时间，因此旧计划一律在这里被拦截
                Instant effectiveAt = tradeTaskLogRepository.findLatestEnabledAt(task.getId())
                        .orElseGet(() -> attributed ? task.getCreatedAt() : null);
                if (barClose != null && effectiveAt != null && barClose.isBefore(effectiveAt)) {
                    return Optional.of("信号早于交易本次生效时间（" + effectiveAt
                            + "），未执行计划：请等待新的信号计划");
                }
            }
        }
        return Optional.empty();
    }

    /**
     * 计划当前对应的交易（只读、不加锁）。计划自带 trade_task_id 时按 ID 查；没有归因但带订阅 ID 时
     * （冻结前生成的存量信号计划）取该订阅当前的交易，且只认领与计划同用户、同账户的那一笔（避免跨账户关联）。
     * 其余情况（独立手动计划、融合组合 / 遗留策略路径、从未导入的存量订阅）与查不到时返回空。
     */
    public Optional<TradeTask> currentTradeTask(PositionPlan plan) {
        if (plan.getTradeTaskId() != null) {
            return tradeTaskRepository.findById(plan.getTradeTaskId());
        }
        if (plan.getSubscriptionId() == null) {
            return Optional.empty();
        }
        return tradeTaskRepository.findBySubscriptionId(plan.getSubscriptionId())
                .filter(task -> Objects.equals(task.getUserId(), plan.getUserId())
                        && Objects.equals(task.getAccountId(), plan.getAccountId()));
    }
}
