package com.tradepulse.strategy.dto.response;

import java.time.Instant;
import java.util.UUID;

import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyVersion;

public record StrategySummaryResponse(
        UUID publicId,
        String name,
        String assetClass,
        String instrumentId,
        String interval,
        String status,
        int errorCount,
        String lastError,
        StrategyVersionSummaryResponse latestVersion,
        Instant createdAt,
        Instant updatedAt,
        boolean isPlatform,
        String builtinKey) {

    public static StrategySummaryResponse from(Strategy strategy, StrategyVersion latestVersion) {
        return new StrategySummaryResponse(
                strategy.getPublicId(),
                strategy.getName(),
                strategy.getAssetClass(),
                strategy.getInstrumentId(),
                strategy.getBarInterval(),
                strategy.getStatus(),
                strategy.getErrorCount(),
                strategy.getLastError(),
                StrategyVersionSummaryResponse.from(latestVersion),
                strategy.getCreatedAt(),
                strategy.getUpdatedAt(),
                strategy.isPlatform(),
                strategy.getBuiltinKey());
    }
}
