package com.tradepulse.paper.dto.response;

import java.time.Instant;
import java.util.List;
import java.util.UUID;

public record AccountDetailResponse(
        UUID publicId,
        String name,
        String mode,
        String assetClass,
        String currency,
        String cash,
        boolean testAccount,
        List<PositionResponse> positions,
        Instant createdAt,
        RiskRuleResponse risk) {}
