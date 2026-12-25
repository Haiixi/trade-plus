package com.tradepulse.position.domain;

import java.math.BigDecimal;

/**
 * 账户级分仓配置（设计 §5.3）。比例之和必须为 100，且底仓 ≥ 50、卫星 ≤ 40。
 */
public record AllocationConfig(
        BigDecimal corePct,
        BigDecimal satellitePct,
        BigDecimal reservePct,
        int leverage,
        RiskTier riskTier) {

    public static final BigDecimal MIN_CORE_PCT = new BigDecimal("50");
    public static final BigDecimal MAX_SATELLITE_PCT = new BigDecimal("40");

    public AllocationConfig {
        if (corePct == null || satellitePct == null || reservePct == null) {
            throw new IllegalArgumentException("分仓比例不能为空");
        }
        if (leverage < 1 || leverage > 10) {
            throw new IllegalArgumentException("杠杆必须在 1–10 之间");
        }
        BigDecimal sum = corePct.add(satellitePct).add(reservePct);
        if (sum.compareTo(Decimals.HUNDRED) != 0) {
            throw new IllegalArgumentException("分仓比例之和必须为 100，实际 " + sum.toPlainString());
        }
        if (corePct.compareTo(MIN_CORE_PCT) < 0) {
            throw new IllegalArgumentException("底仓比例不得低于 50%（实际 " + corePct.toPlainString() + "%）");
        }
        if (satellitePct.compareTo(MAX_SATELLITE_PCT) > 0) {
            throw new IllegalArgumentException("卫星比例不得高于 40%（实际 " + satellitePct.toPlainString() + "%）");
        }
        if (riskTier == null) {
            throw new IllegalArgumentException("风险等级不能为空");
        }
    }

    public static AllocationConfig defaults(int leverage, RiskTier tier) {
        return new AllocationConfig(
                new BigDecimal("60"), new BigDecimal("30"), new BigDecimal("10"), leverage, tier);
    }

    public BigDecimal layerPct(Layer layer) {
        return switch (layer) {
            case CORE -> corePct;
            case SATELLITE -> satellitePct;
            case RESERVE -> reservePct;
            case UNCLASSIFIED -> BigDecimal.ZERO;
        };
    }
}
