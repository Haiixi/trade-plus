package com.tradepulse.position.domain;

import java.math.BigDecimal;

/**
 * 风险等级上限（设计 §6 限额矩阵）。
 * 等级越高允许的风险越大，但等级由系统计算、用户只能选更严的等级。
 */
public enum RiskTier {
    LOW(new BigDecimal("2"), new BigDecimal("0.25"), new BigDecimal("0.5")),
    MEDIUM(new BigDecimal("3"), new BigDecimal("0.50"), new BigDecimal("1.0")),
    HIGH(new BigDecimal("5"), new BigDecimal("1.00"), new BigDecimal("2.0"));

    /** 单笔风险上限（百分数）。 */
    private final BigDecimal maxRiskPct;
    /** 保证金占用上限 u_tier（比例，0.25 = 25%）。 */
    private final BigDecimal maxMarginUsage;
    /** 有效敞口上限 X（倍数）。 */
    private final BigDecimal maxExposureMultiple;

    RiskTier(BigDecimal maxRiskPct, BigDecimal maxMarginUsage, BigDecimal maxExposureMultiple) {
        this.maxRiskPct = maxRiskPct;
        this.maxMarginUsage = maxMarginUsage;
        this.maxExposureMultiple = maxExposureMultiple;
    }

    public BigDecimal maxRiskPct() {
        return maxRiskPct;
    }

    public BigDecimal maxMarginUsage() {
        return maxMarginUsage;
    }

    public BigDecimal maxExposureMultiple() {
        return maxExposureMultiple;
    }
}
