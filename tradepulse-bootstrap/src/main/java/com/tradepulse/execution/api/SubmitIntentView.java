package com.tradepulse.execution.api;

import java.time.Instant;
import java.util.UUID;

/**
 * 交易提交意图列表项（R20，规格 §4.5）：不返回 raw_last_response（原始交易所回执只供内部对账）。
 */
public record SubmitIntentView(
        UUID orderPublicId,
        String clientOrderId,
        String venueOrderId,
        String instId,
        String marketInstrumentId,
        String direction,
        String positionEffect,
        String orderType,
        String contracts,
        String filledContracts,
        String avgFillPx,
        String feeTotal,
        String feeCcy,
        String realizedPnl,
        String state,
        String lastReason,
        String lastDetail,
        Instant createdAt,
        Instant updatedAt) {
}
