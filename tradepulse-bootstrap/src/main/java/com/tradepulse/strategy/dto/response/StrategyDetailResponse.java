package com.tradepulse.strategy.dto.response;

import java.time.Instant;
import java.util.UUID;

import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyVersion;

public record StrategyDetailResponse(
        UUID publicId,
        String name,
        String assetClass,
        String instrumentId,
        String interval,
        String status,
        int errorCount,
        String lastError,
        StrategyVersionDetailResponse latestVersion,
        ExecutionConfigResponse execution,
        Instant createdAt,
        Instant updatedAt) {

    public static StrategyDetailResponse from(Strategy strategy, StrategyVersion latestVersion) {
        return new StrategyDetailResponse(
                strategy.getPublicId(),
                strategy.getName(),
                strategy.getAssetClass(),
                strategy.getInstrumentId(),
                strategy.getBarInterval(),
                strategy.getStatus(),
                strategy.getErrorCount(),
                strategy.getLastError(),
                StrategyVersionDetailResponse.from(latestVersion),
                ExecutionConfigResponse.fromJson(strategy.getExecutionJson()),
                strategy.getCreatedAt(),
                strategy.getUpdatedAt());
    }
}
