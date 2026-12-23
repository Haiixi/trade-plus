package com.tradepulse.protection.dto;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

import tools.jackson.databind.JsonNode;

/**
 * 持仓保护只读视图（R28）：金额为去尾零字符串、时间为 ISO-8601 Instant。
 * 字段名与 Python 侧/API 文档共用契约一致（camelCase）。
 */
public record ProtectionView(
        UUID publicId,
        String status,
        String fallbackMode,
        UUID entryOrderPublicId,
        String instrumentId,
        String instId,
        String direction,
        String entryPrice,
        String stopPrice,
        String takeProfitPrice,
        String plannedQuantity,
        String positionQuantity,
        String contracts,
        Integer leverage,
        Integer retryCount,
        Integer maxRetries,
        Instant nextRetryAt,
        Instant nakedSince,
        Instant lastNakedAlertAt,
        Instant cancelRequestedAt,
        UUID fallbackOrderPublicId,
        Instant fallbackRequestedAt,
        String lastError,
        String lastDetail,
        List<String> allowedActions,
        boolean requiresUnknownLegAcknowledgement,
        Instant createdAt,
        Instant updatedAt,
        Instant closedAt,
        List<LegView> legs,
        List<EventView> events) {

    public record LegView(
            String legType,
            Integer attemptNo,
            String clientOrderId,
            UUID orderPublicId,
            String venueOrderId,
            String status,
            String triggerPrice,
            String contracts,
            String baseQuantity,
            String filledContracts,
            String avgFillPx,
            String errorCode,
            String lastError,
            Instant submittedAt,
            Instant openedAt,
            Instant triggeredAt,
            Instant filledAt,
            Instant cancelledAt) {
    }

    public record EventView(
            String eventType,
            JsonNode detail,
            String actor,
            String reason,
            Instant createdAt) {
    }
}
