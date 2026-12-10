package com.tradepulse.trade.dto.response;

import java.time.Instant;
import java.util.UUID;

/** 交易运行日志（需求 §5.8）：生命周期事件 + 影子订单里 AUTO_REJECTED / PLAN_REJECTED 的统一时间线。 */
public record TradeTaskLogItem(
        Long id,
        String event,
        String level,
        String message,
        String refType,
        UUID refPublicId,
        Instant createdAt) {
}
