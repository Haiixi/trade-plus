package com.tradepulse.trade.dto.response;

import java.time.Instant;
import java.util.UUID;

/** 交易明细 · 成交页签（需求 §5.8）：fills 表现有数据，经订单归因到交易。 */
public record TradeTaskFillItem(
        Long id,
        UUID orderPublicId,
        String instrumentId,
        String side,
        String quantity,
        String price,
        String fee,
        Instant createdAt) {
}
