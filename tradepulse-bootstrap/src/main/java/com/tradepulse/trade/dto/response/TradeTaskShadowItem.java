package com.tradepulse.trade.dto.response;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.UUID;

/** 交易明细 · 影子订单页签（需求 §5.8）：影子运行的实盘交易的假设订单与盈亏。 */
public record TradeTaskShadowItem(
        UUID publicId,
        String instrumentId,
        String interval,
        String side,
        String entryPrice,
        String stopPrice,
        String targetPrice,
        String quantity,
        String notional,
        String reason,
        String reasonDetail,
        String status,
        BigDecimal pnl,
        BigDecimal returnPct,
        Instant openedAt,
        Instant closedAt,
        String closeReason) {
}
