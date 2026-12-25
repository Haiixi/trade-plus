package com.tradepulse.position.dto.response;

import java.math.BigDecimal;
import java.util.UUID;

/** 单个策略资金桶的统计（P0：分配/已用/可用 + 订单数；盈亏与胜率随 P1 接入）。 */
public record AllocationStats(
        UUID publicId,
        BigDecimal allocatedAmount,
        BigDecimal usedAmount,
        BigDecimal availableAmount,
        BigDecimal equity,
        BigDecimal realizedPnl,
        BigDecimal unrealizedPnl,
        BigDecimal fees,
        long closedTrades,
        long winCount,
        BigDecimal winRate,
        BigDecimal maxDrawdown,
        long ordersCount) {
}
