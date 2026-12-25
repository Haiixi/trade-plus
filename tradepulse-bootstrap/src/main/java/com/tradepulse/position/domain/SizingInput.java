package com.tradepulse.position.domain;

import java.math.BigDecimal;

/**
 * 仓位计算输入（设计 §5.1）。价格与金额均为十进制，调用方负责构造 {@link BigDecimal}。
 *
 * <p>区域模式（{@link StopMode#ZONE}）需要 {@code zoneTop/zoneBottom}；缓冲按
 * {@code max(0.25×ATR, 10%×区域高度, 2×tick)} 计算，缺少 ATR/tick 时退化为 10% 区域高度。
 */
public record SizingInput(
        String instrumentId,
        BigDecimal equity,
        int leverage,
        Side side,
        StopMode stopMode,
        BigDecimal entry,
        BigDecimal stop,
        BigDecimal zoneTop,
        BigDecimal zoneBottom,
        BigDecimal atr,
        BigDecimal tickSize,
        BigDecimal target,
        Period period,
        RiskTier riskTier,
        BigDecimal riskPctOverride,
        BigDecimal feeRate,
        BigDecimal minQty,
        BigDecimal qtyStep,
        BigDecimal minNotional,
        BigDecimal maintenanceMarginRate,
        BigDecimal existingInstrumentNotional,
        BigDecimal existingTotalNotional,
        BigDecimal correlatedNotional) {

    public static final BigDecimal DEFAULT_FEE_RATE = new BigDecimal("0.0005");
    public static final BigDecimal DEFAULT_MAINTENANCE_MARGIN_RATE = new BigDecimal("0.005");

    public BigDecimal feeRateOr() {
        return feeRate == null ? DEFAULT_FEE_RATE : feeRate;
    }

    public BigDecimal maintenanceMarginRateOr() {
        return maintenanceMarginRate == null ? DEFAULT_MAINTENANCE_MARGIN_RATE : maintenanceMarginRate;
    }

    public boolean hasTarget() {
        return target != null && target.signum() > 0;
    }

    public static Builder builder() {
        return new Builder();
    }

    public static final class Builder {
        private String instrumentId;
        private BigDecimal equity;
        private int leverage = 2;
        private Side side;
        private StopMode stopMode = StopMode.ZONE;
        private BigDecimal entry;
        private BigDecimal stop;
        private BigDecimal zoneTop;
        private BigDecimal zoneBottom;
        private BigDecimal atr;
        private BigDecimal tickSize;
        private BigDecimal target;
        private Period period = Period.INTRADAY;
        private RiskTier riskTier;
        private BigDecimal riskPctOverride;
        private BigDecimal feeRate;
        private BigDecimal minQty;
        private BigDecimal qtyStep;
        private BigDecimal minNotional;
        private BigDecimal maintenanceMarginRate;
        private BigDecimal existingInstrumentNotional;
        private BigDecimal existingTotalNotional;
        private BigDecimal correlatedNotional;

        public Builder instrumentId(String v) {
            this.instrumentId = v;
            return this;
        }

        public Builder equity(BigDecimal v) {
            this.equity = v;
            return this;
        }

        public Builder leverage(int v) {
            this.leverage = v;
            return this;
        }

        public Builder side(Side v) {
            this.side = v;
            return this;
        }

        public Builder stopMode(StopMode v) {
            this.stopMode = v;
            return this;
        }

        public Builder entry(BigDecimal v) {
            this.entry = v;
            return this;
        }

        public Builder stop(BigDecimal v) {
            this.stop = v;
            return this;
        }

        public Builder zone(BigDecimal top, BigDecimal bottom) {
            this.zoneTop = top;
            this.zoneBottom = bottom;
            return this;
        }

        public Builder atr(BigDecimal v) {
            this.atr = v;
            return this;
        }

        public Builder tickSize(BigDecimal v) {
            this.tickSize = v;
            return this;
        }

        public Builder target(BigDecimal v) {
            this.target = v;
            return this;
        }

        public Builder period(Period v) {
            this.period = v;
            return this;
        }

        public Builder riskTier(RiskTier v) {
            this.riskTier = v;
            return this;
        }

        public Builder riskPctOverride(BigDecimal v) {
            this.riskPctOverride = v;
            return this;
        }

        public Builder feeRate(BigDecimal v) {
            this.feeRate = v;
            return this;
        }

        public Builder minQty(BigDecimal v) {
            this.minQty = v;
            return this;
        }

        public Builder qtyStep(BigDecimal v) {
            this.qtyStep = v;
            return this;
        }

        public Builder minNotional(BigDecimal v) {
            this.minNotional = v;
            return this;
        }

        public Builder maintenanceMarginRate(BigDecimal v) {
            this.maintenanceMarginRate = v;
            return this;
        }

        public Builder existingInstrumentNotional(BigDecimal v) {
            this.existingInstrumentNotional = v;
            return this;
        }

        public Builder existingTotalNotional(BigDecimal v) {
            this.existingTotalNotional = v;
            return this;
        }

        public Builder correlatedNotional(BigDecimal v) {
            this.correlatedNotional = v;
            return this;
        }

        public SizingInput build() {
            return new SizingInput(
                    instrumentId,
                    equity,
                    leverage,
                    side,
                    stopMode,
                    entry,
                    stop,
                    zoneTop,
                    zoneBottom,
                    atr,
                    tickSize,
                    target,
                    period,
                    riskTier,
                    riskPctOverride,
                    feeRate,
                    minQty,
                    qtyStep,
                    minNotional,
                    maintenanceMarginRate,
                    existingInstrumentNotional,
                    existingTotalNotional,
                    correlatedNotional);
        }
    }
}
