package com.tradepulse.subscription.dto.request;

public record PatchSubscriptionRequest(
        String status, String mode, String accountPublicId, String qty, String connectionPublicId) {}
