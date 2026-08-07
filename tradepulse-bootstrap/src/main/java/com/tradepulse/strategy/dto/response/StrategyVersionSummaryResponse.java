package com.tradepulse.strategy.dto.response;

import java.time.Instant;

import com.tradepulse.strategy.domain.StrategyVersion;

public record StrategyVersionSummaryResponse(
        int versionNo,
        String dialect,
        String transpileStatus,
        String transpileError,
        Instant createdAt) {

    public static StrategyVersionSummaryResponse from(StrategyVersion version) {
        return new StrategyVersionSummaryResponse(
                version.getVersionNo(),
                version.getDialect(),
                version.getTranspileStatus(),
                version.getTranspileError(),
                version.getCreatedAt());
    }
}
