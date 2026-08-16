package com.tradepulse.subscription.dto.response;

import java.util.UUID;

import com.tradepulse.strategy.dto.response.ExecutionConfigResponse;
import com.tradepulse.subscription.domain.StrategySubscription;

public record SubscriptionSummaryResponse(
        UUID publicId,
        String instrumentId,
        String interval,
        String status,
        ExecutionConfigResponse execution) {

    public static SubscriptionSummaryResponse from(StrategySubscription subscription) {
        return new SubscriptionSummaryResponse(
                subscription.getPublicId(),
                subscription.getInstrumentId(),
                subscription.getBarInterval(),
                subscription.getStatus(),
                ExecutionConfigResponse.fromJson(subscription.getExecutionJson()));
    }
}
