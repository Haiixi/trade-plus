package com.tradepulse.trade.dto.response;

import java.time.Instant;

/** 交易明细 · 信号页签（需求 §5.8）：stop / target / reason 取信号 payload，没有则 null。 */
public record TradeTaskSignalItem(
        Long id,
        String instrumentId,
        String interval,
        String side,
        String strength,
        Instant barTime,
        String stop,
        String target,
        String reason,
        Instant createdAt) {
}
