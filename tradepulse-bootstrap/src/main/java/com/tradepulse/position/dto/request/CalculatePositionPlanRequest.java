package com.tradepulse.position.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 仓位计算请求（设计 API §1.1）。金额与价格统一用十进制字符串，避免浮点误差。
 */
public record CalculatePositionPlanRequest(
        String accountPublicId,
        @NotBlank String instrumentId,
        @NotBlank String equity,
        Integer leverage,
        @NotBlank String side,
        String stopMode,
        @NotBlank String entry,
        String stop,
        String zonePublicId,
        String zoneTop,
        String zoneBottom,
        String atr,
        String tickSize,
        String target,
        String period,
        String riskLevel,
        String feeRate,
        String minQty,
        String qtyStep,
        String minNotional,
        String existingInstrumentNotional,
        String correlatedNotional,
        String riskPct,
        /** 止损来源（可选）：ZONE / MANUAL / ATR；缺省时服务端按止损字段推导。 */
        String stopSource) {

    /** 兼容构造：不指定风险覆盖与止损来源。 */
    public CalculatePositionPlanRequest(
            String accountPublicId,
            String instrumentId,
            String equity,
            Integer leverage,
            String side,
            String stopMode,
            String entry,
            String stop,
            String zonePublicId,
            String zoneTop,
            String zoneBottom,
            String atr,
            String tickSize,
            String target,
            String period,
            String riskLevel,
            String feeRate,
            String minQty,
            String qtyStep,
            String minNotional,
            String existingInstrumentNotional,
            String correlatedNotional) {
        this(accountPublicId, instrumentId, equity, leverage, side, stopMode, entry, stop, zonePublicId,
                zoneTop, zoneBottom, atr, tickSize, target, period, riskLevel, feeRate, minQty, qtyStep,
                minNotional, existingInstrumentNotional, correlatedNotional, null, null);
    }

    /** 兼容构造：指定风险覆盖但不指定止损来源。 */
    public CalculatePositionPlanRequest(
            String accountPublicId,
            String instrumentId,
            String equity,
            Integer leverage,
            String side,
            String stopMode,
            String entry,
            String stop,
            String zonePublicId,
            String zoneTop,
            String zoneBottom,
            String atr,
            String tickSize,
            String target,
            String period,
            String riskLevel,
            String feeRate,
            String minQty,
            String qtyStep,
            String minNotional,
            String existingInstrumentNotional,
            String correlatedNotional,
            String riskPct) {
        this(accountPublicId, instrumentId, equity, leverage, side, stopMode, entry, stop, zonePublicId,
                zoneTop, zoneBottom, atr, tickSize, target, period, riskLevel, feeRate, minQty, qtyStep,
                minNotional, existingInstrumentNotional, correlatedNotional, riskPct, null);
    }
}
