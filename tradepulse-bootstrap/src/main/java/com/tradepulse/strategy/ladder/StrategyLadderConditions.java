package com.tradepulse.strategy.ladder;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;

/**
 * 自动晋级条件（需求 §6.2）：定时评估与阶梯查询接口共用的唯一判据与文案，
 * 保证「promotable / unmet」与定时迁移口径一致。
 *
 * <p>条件⑤（滑点 / 手续费占毛利比例 &lt; 30%）无数据来源，不执行。
 */
final class StrategyLadderConditions {

    /** 风控拒绝率上限（需求：拒绝率 < 5%）。 */
    static final double REJECTION_RATE_LIMIT = 0.05;

    private StrategyLadderConditions() {
    }

    /** 晋级未满足项（可读文案）；空列表 = 全部满足。 */
    static List<String> unmetPromotionReasons(
            LadderLevel level,
            StrategyLadderStatsService.LadderStats stats,
            int attempts,
            int blocks,
            int minStageDays) {
        List<String> unmet = new ArrayList<>();
        if (stats.closedTrades() < level.getRequiredTrades()) {
            unmet.add("实盘平仓样本 " + stats.closedTrades() + "/" + level.getRequiredTrades() + " 笔不足");
        }
        if (stats.stageDays() < minStageDays) {
            unmet.add("当前阶段 " + stats.stageDays() + "/" + minStageDays + " 天不足");
        }
        if (stats.meanReturn().signum() <= 0
                || stats.tStat().compareTo(StrategyLadderStatsService.T_THRESHOLD) <= 0) {
            unmet.add("期望值需 > 0 且 t > " + StrategyLadderStatsService.T_THRESHOLD.toPlainString()
                    + "（当前均值 " + pctText(stats.meanReturn().multiply(BigDecimal.valueOf(100)))
                    + "%，t=" + pctText(stats.tStat()) + "）");
        }
        if (stats.drawdownPct() == null) {
            unmet.add("权益数据缺失，无法核实回撤");
        } else if (stats.drawdownPct().compareTo(level.getPromoteDrawdownCapPct()) > 0) {
            unmet.add("回撤 " + pctText(stats.drawdownPct()) + "% 超过晋级上限 "
                    + level.getPromoteDrawdownCapPct().toPlainString() + "%");
        }
        if (level.getRequiredSharpe() != null
                && stats.sharpe().compareTo(level.getRequiredSharpe()) < 0) {
            unmet.add("年化夏普 " + pctText(stats.sharpe()) + " 低于要求 "
                    + level.getRequiredSharpe().toPlainString());
        }
        // 拒绝率：attempts = 0 视为无拒绝（未实盘评估过）；否则要求 blocks / attempts < 5%
        if (attempts > 0) {
            double rejection = (double) blocks / attempts;
            if (rejection >= REJECTION_RATE_LIMIT) {
                unmet.add("风控拒绝率 " + pctText(BigDecimal.valueOf(rejection * 100))
                        + "% 未低于 5%（" + blocks + "/" + attempts + "）");
            }
        }
        return unmet;
    }

    /** 百分比 / 统计值文案：去尾零，最多两位小数；null 显示为 0。 */
    static String pctText(BigDecimal value) {
        if (value == null) {
            return "0";
        }
        BigDecimal scaled = value.setScale(2, java.math.RoundingMode.HALF_UP).stripTrailingZeros();
        if (scaled.scale() < 0) {
            scaled = scaled.setScale(0, java.math.RoundingMode.UNNECESSARY);
        }
        return scaled.toPlainString();
    }
}
