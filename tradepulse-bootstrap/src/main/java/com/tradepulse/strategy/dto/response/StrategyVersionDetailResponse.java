package com.tradepulse.strategy.dto.response;

import java.time.Instant;

import com.tradepulse.strategy.domain.StrategyVersion;

public record StrategyVersionDetailResponse(
        int versionNo,
        String dialect,
        String sourceText,
        String executableSource,
        String transpileStatus,
        String transpileError,
        Instant createdAt) {

    public static StrategyVersionDetailResponse from(StrategyVersion version) {
        return new StrategyVersionDetailResponse(
                version.getVersionNo(),
                version.getDialect(),
                version.getSourceText(),
                version.getExecutableSource(),
                version.getTranspileStatus(),
                version.getTranspileError(),
                version.getCreatedAt());
    }
}
