package com.tradepulse.strategy.ladder.dto;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;

/**
 * 阶梯状态响应（GET / POST confirm 共用）：当前状态、该阶段限额、距下一级进度与最近迁移事件。
 * 数值口径见各字段注释；{@code limits.exposurePct} 为 null 表示该阶段不设策略级敞口上限
 * （L3 按账户风险等级）；L3 的 {@code progress.requiredTrades / requiredDays} 为 null（无下一级）。
 */
public record StrategyLadderResponse(
        String level,
        Instant enteredAt,
        int attempts,
        int blocks,
        int consecutiveDemotions,
        Long confirmedBy,
        Instant confirmedAt,
        String note,
        LadderLimits limits,
        LadderProgress progress,
        List<LadderEventView> events) {

    /** 当前阶段限额（权益百分比）。 */
    public record LadderLimits(
            BigDecimal orderNotionalPct,
            Integer ordersPerDay,
            BigDecimal exposurePct,
            BigDecimal dailyLossPct) {
    }

    /**
     * 距下一级进度。{@code rejectionRate} 为百分数（blocks / attempts × 100，无评估时 0）；
     * {@code meanReturnPct / drawdownPct} 同为百分数；{@code drawdownPct} 可能为 null
     * （主账户缺失，无法核实回撤）；{@code promotable} = 自动晋级条件全部满足（L0 / HALTED / L3 恒为 false）。
     */
    public record LadderProgress(
            int closedTrades,
            Long requiredTrades,
            int stageDays,
            Integer requiredDays,
            BigDecimal meanReturnPct,
            BigDecimal tStat,
            BigDecimal sharpe,
            BigDecimal drawdownPct,
            BigDecimal rejectionRate,
            int consecutiveLosses,
            BigDecimal todayRealizedPnl,
            boolean promotable,
            List<String> unmet) {
    }

    /** 最近迁移事件（最多 20 条，id 降序）。 */
    public record LadderEventView(String fromLevel, String toLevel, String reason, Instant createdAt) {
    }
}
