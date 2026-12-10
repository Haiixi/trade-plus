package com.tradepulse.trade.dto.response;

import java.time.Instant;
import java.util.UUID;

/** 交易明细 · 计划页签（需求 §5.8）：字段从计划 input / computed JSON 取，取不到为 null。 */
public record TradeTaskPlanItem(
        UUID publicId,
        String instrumentId,
        String side,
        String status,
        String origin,
        String executionMode,
        String entry,
        String stop,
        String target,
        String qty,
        String executionNote,
        UUID orderPublicId,
        Instant createdAt) {
}
