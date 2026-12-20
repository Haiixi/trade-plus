package com.tradepulse.exchange.dto.response;

import java.time.Instant;
import java.util.UUID;

public record ConnectionResponse(
        UUID publicId,
        String venue,
        String network,
        String label,
        String permissions,
        String status,
        String statusReason,
        Instant lastVerifiedAt,
        String lastError,
        Instant createdAt,
        boolean verified) {}
