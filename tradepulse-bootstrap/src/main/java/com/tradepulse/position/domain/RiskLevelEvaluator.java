package com.tradepulse.position.domain;

import java.math.BigDecimal;

/**
 * 风险等级评估（设计 §6）：等级由状态计算，不由用户自填。
 *
 * <p>三项指标均按「本单成交后」的账户状态取值：
 * 单笔风险 riskPct（未提供止损时为 null，视为不构成约束）、
 * 成交后敞口 =（已用名义合计 + 本单名义）/ 权益、
 * 成交后保证金占用 =（已用名义合计 / 账户分仓配置杠杆 + 本单保证金）/ 权益 × 100
 * （本单保证金 = 本单名义 / 本单杠杆）。
 * 三项都落在某档上限内才归入该档；任一超出高档上限仍返回 {@link RiskTier#HIGH}，由限额校验负责拦截。
 */
public final class RiskLevelEvaluator {

    private RiskLevelEvaluator() {
    }

    public static RiskTier evaluate(
            BigDecimal riskPct, BigDecimal exposureMultiple, BigDecimal marginUsagePct) {
        for (RiskTier tier : RiskTier.values()) {
            if (fits(riskPct, tier.maxRiskPct())
                    && fits(exposureMultiple, tier.maxExposureMultiple())
                    && fits(marginUsagePct, tier.maxMarginUsage().multiply(Decimals.HUNDRED))) {
                return tier;
            }
        }
        return RiskTier.HIGH;
    }

    /**
     * 以「本单成交后」的账户状态定档：敞口与保证金占用都把本单计入后再分档。
     *
     * @param riskPct          本单风险占权益百分数（未提供止损时为 null）
     * @param usedNotional     已用名义合计（持仓标记价口径）
     * @param orderNotional    本单名义
     * @param equity           账户权益
     * @param accountLeverage  账户分仓配置杠杆（作用于已用名义折算保证金）
     * @param orderLeverage    本单杠杆（缺省时应传账户配置杠杆）
     */
    public static RiskTier evaluatePostTrade(
            BigDecimal riskPct,
            BigDecimal usedNotional,
            BigDecimal orderNotional,
            BigDecimal equity,
            int accountLeverage,
            int orderLeverage) {
        if (equity == null || equity.signum() <= 0) {
            return RiskTier.HIGH;
        }
        BigDecimal postExposure = usedNotional.add(orderNotional).divide(equity, Decimals.MC);
        BigDecimal postUsagePct = usedNotional
                .divide(BigDecimal.valueOf(accountLeverage), Decimals.MC)
                .add(orderNotional.divide(BigDecimal.valueOf(orderLeverage), Decimals.MC))
                .divide(equity, Decimals.MC)
                .multiply(Decimals.HUNDRED);
        return evaluate(riskPct, postExposure, postUsagePct);
    }

    private static boolean fits(BigDecimal value, BigDecimal cap) {
        return value == null || value.compareTo(cap) <= 0;
    }
}
