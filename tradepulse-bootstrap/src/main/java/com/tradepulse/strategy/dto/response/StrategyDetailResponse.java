package com.tradepulse.strategy.dto.response;

import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.domain.StrategyVersion;
import com.tradepulse.subscription.dto.response.SubscriptionSummaryResponse;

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
        List<SubscriptionSummaryResponse> subscriptions,
        Instant createdAt,
        Instant updatedAt,
        boolean isPlatform,
        String builtinKey,
        List<Map<String, Object>> params) {

    public static StrategyDetailResponse from(Strategy strategy, StrategyVersion latestVersion) {
        return from(strategy, latestVersion, List.of());
    }

    public static StrategyDetailResponse from(
            Strategy strategy,
            StrategyVersion latestVersion,
            List<SubscriptionSummaryResponse> subscriptions) {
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
                subscriptions == null ? List.of() : List.copyOf(subscriptions),
                strategy.getCreatedAt(),
                strategy.getUpdatedAt(),
                strategy.isPlatform(),
                strategy.getBuiltinKey(),
                List.of());
    }

    public static StrategyDetailResponse from(
            Strategy strategy,
            StrategyVersion latestVersion,
            List<SubscriptionSummaryResponse> subscriptions,
            List<Map<String, Object>> params) {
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
                subscriptions == null ? List.of() : List.copyOf(subscriptions),
                strategy.getCreatedAt(),
                strategy.getUpdatedAt(),
                strategy.isPlatform(),
                strategy.getBuiltinKey(),
                params == null ? List.of() : List.copyOf(params));
    }
}
