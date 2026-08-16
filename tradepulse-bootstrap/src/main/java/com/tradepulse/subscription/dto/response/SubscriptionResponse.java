package com.tradepulse.subscription.dto.response;

import java.time.Instant;
import java.util.UUID;

import com.tradepulse.strategy.domain.Strategy;
import com.tradepulse.strategy.dto.response.ExecutionConfigResponse;
import com.tradepulse.subscription.domain.StrategySubscription;

public record SubscriptionResponse(
        UUID publicId,
        UUID strategyPublicId,
        String strategyName,
        String assetClass,
        String instrumentId,
        String interval,
        String status,
        ExecutionConfigResponse execution,
        Instant createdAt,
        Instant updatedAt) {

    public static SubscriptionResponse from(StrategySubscription subscription, Strategy strategy) {
        return new SubscriptionResponse(
                subscription.getPublicId(),
                strategy.getPublicId(),
                strategy.getName(),
                strategy.getAssetClass(),
                subscription.getInstrumentId(),
                subscription.getBarInterval(),
                subscription.getStatus(),
                ExecutionConfigResponse.fromJson(subscription.getExecutionJson()),
                subscription.getCreatedAt(),
                subscription.getUpdatedAt());
    }
}
