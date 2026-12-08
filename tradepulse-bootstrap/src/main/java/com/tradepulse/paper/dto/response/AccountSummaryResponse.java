package com.tradepulse.paper.dto.response;

import java.time.Instant;
import java.util.UUID;

public record AccountSummaryResponse(
        UUID publicId,
        String name,
        String mode,
        String assetClass,
        String currency,
        String cash,
        boolean testAccount,
        Instant createdAt) {}
