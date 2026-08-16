package com.tradepulse.subscription.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record CreateSubscriptionRequest(
        @NotBlank String strategyPublicId,
        @NotBlank @Size(max = 64) String instrumentId,
        @NotBlank String interval) {}
