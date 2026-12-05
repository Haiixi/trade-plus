package com.tradepulse.paper.dto.response;

import java.time.Instant;
import java.util.UUID;

public record OrderResponse(
        UUID publicId,
        UUID accountPublicId,
        String instrumentId,
        String side,
        String quantity,
        String price,
        String orderType,
        String limitPrice,
        String status,
        String mode,
        boolean autoExecuted,
        String clientOrderId,
        String rejectReason,
        UUID strategyPublicId,
        Instant createdAt,
        Instant updatedAt,
        String venueOrderId,
        UUID connectionPublicId) {}
