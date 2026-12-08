package com.tradepulse.position.dto.response;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

/** 单个策略资金桶视图。 */
public record AllocationView(
        UUID publicId,
        UUID strategyPublicId,
        String strategyName,
        BigDecimal allocatedAmount,
        BigDecimal usedAmount,
        BigDecimal availableAmount,
        BigDecimal realizedPnl,
        BigDecimal unrealizedPnl,
        BigDecimal fees,
        BigDecimal equity,
        long closedTrades,
        long winCount,
        BigDecimal winRate,
        BigDecimal riskPct,
        BigDecimal maxPositionNotional,
        String status,
        String origin,
        Instant createdAt,
        Instant updatedAt) {
}
