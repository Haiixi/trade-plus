package com.tradepulse.paper.dto.request;

import jakarta.validation.constraints.NotBlank;

public record CreateOrderRequest(
        @NotBlank String accountPublicId,
        @NotBlank String instrumentId,
        @NotBlank String side,
        @NotBlank String quantity,
        String price,
        String orderType,
        String limitPrice,
        String clientOrderId,
        String mode,
        String connectionPublicId) {}
