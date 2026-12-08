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
        String riskPct) {
}
