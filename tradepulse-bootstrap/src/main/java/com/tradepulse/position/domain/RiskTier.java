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

    /** 中文标签（与前端 apps/web/src/shared/enumLabels.ts 的 RISK_LEVEL_LABELS zh 一致）。 */
    public String labelZh() {
        return switch (this) {
            case LOW -> "低风险";
            case MEDIUM -> "中风险";
            case HIGH -> "高风险";
        };
    }

    /** 按严重程度取更严者（LOW < MEDIUM < HIGH）；任一为 null 时返回另一个。 */
    public static RiskTier stricter(RiskTier a, RiskTier b) {
        if (a == null) {
            return b;
        }
        if (b == null) {
            return a;
        }
        return a.ordinal() <= b.ordinal() ? a : b;
    }

    /** a 是否比 b 更宽（更宽 = 允许更大的风险）。 */
    public static boolean widerThan(RiskTier a, RiskTier b) {
        return a.ordinal() > b.ordinal();
    }

    /**
     * 生效等级：计算等级先与账户分仓上限取严，再与请求等级取严（设计 §6，用户只能选更严）。
     *
     * <p>请求等级必须已通过 {@link #parseRequested} 校验（不得宽于计算等级）。
     */
    public static RiskTier effective(RiskTier computedTier, RiskTier accountCap, RiskTier requested) {
        return stricter(stricter(computedTier, accountCap), requested);
    }

    /**
     * 解析请求里的等级：允许省略（返回 null，由计算等级与账户上限决定）；
     * 给了就必须不比计算等级更宽，否则抛 {@link IllegalArgumentException}（服务层转 400）。
     */
    public static RiskTier parseRequested(String raw, RiskTier computedTier) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        RiskTier requested;
        try {
            requested = valueOf(raw.trim().toUpperCase());
        } catch (IllegalArgumentException ex) {
            throw new IllegalArgumentException("riskLevel 取值非法：" + raw);
        }
        if (widerThan(requested, computedTier)) {
            throw new IllegalArgumentException("riskLevel 不得宽于系统计算的等级 " + computedTier.name());
        }
        return requested;
    }
}
