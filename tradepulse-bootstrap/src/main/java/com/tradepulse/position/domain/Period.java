package com.tradepulse.position.domain;

import java.math.BigDecimal;

/**
 * 交易周期档：决定止损距离基准与单笔风险 r（设计 §5.5）。
 * 数值随回测/实盘调整，集中在此处便于对比。
 */
public enum Period {
    SCALP(new BigDecimal("1.0"), new BigDecimal("2.5"), new BigDecimal("0.5"), new BigDecimal("1.0")),
    INTRADAY(new BigDecimal("2.0"), new BigDecimal("2.0"), new BigDecimal("1.0"), new BigDecimal("1.5")),
    SWING(new BigDecimal("3.0"), new BigDecimal("1.5"), new BigDecimal("1.5"), new BigDecimal("2.5")),
    POSITION(new BigDecimal("4.0"), new BigDecimal("1.5"), new BigDecimal("2.5"), new BigDecimal("4.0"));

    /** 单笔风险 r（百分数，如 2.0 表示 2%）。 */
    private final BigDecimal riskPct;
    /** R:R 下限。 */
    private final BigDecimal minRewardRisk;
    /** 止损距离基准下限（ATR 倍数）。 */
    private final BigDecimal minAtrMultiple;
    /** 止损距离基准上限（ATR 倍数）。 */
    private final BigDecimal maxAtrMultiple;

    Period(BigDecimal riskPct, BigDecimal minRewardRisk, BigDecimal minAtrMultiple, BigDecimal maxAtrMultiple) {
        this.riskPct = riskPct;
        this.minRewardRisk = minRewardRisk;
        this.minAtrMultiple = minAtrMultiple;
        this.maxAtrMultiple = maxAtrMultiple;
    }

    public BigDecimal riskPct() {
        return riskPct;
    }

    public BigDecimal riskFraction() {
        return riskPct.divide(Decimals.HUNDRED, Decimals.MC);
    }

    public BigDecimal minRewardRisk() {
        return minRewardRisk;
    }

    public BigDecimal minAtrMultiple() {
        return minAtrMultiple;
    }

    public BigDecimal maxAtrMultiple() {
        return maxAtrMultiple;
    }

    /** 中文标签（与前端 apps/web/src/shared/enumLabels.ts 的 PERIOD_TIER_LABELS zh 一致）。 */
    public String labelZh() {
        return switch (this) {
            case SCALP -> "剥头皮";
            case INTRADAY -> "短线";
            case SWING -> "波段";
            case POSITION -> "长线";
        };
    }

    /** 长线档默认不允许自动执行（设计 D6）。 */
    public boolean allowsAuto() {
        return this != POSITION;
    }

    /** 周期档对应的分仓层级：长线进底仓，其余进卫星（设计 §5.3，与 PositionTagReconciler.layerFor 一致）。 */
    public Layer layer() {
        return this == POSITION ? Layer.CORE : Layer.SATELLITE;
    }
}
