package com.tradepulse.position.domain;

import java.math.BigDecimal;

/**
 * 风险等级评估（设计 §6）：等级由状态计算，不由用户自填。
 *
 * <p>三项指标（单笔风险、有效敞口、保证金占用）都落在某档上限内才归入该档；
 * 任一超出高档上限仍返回 {@link RiskTier#HIGH}，由限额校验负责拦截。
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

    private static boolean fits(BigDecimal value, BigDecimal cap) {
        return value == null || value.compareTo(cap) <= 0;
    }
}
