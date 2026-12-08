package com.tradepulse.strategy.dto.request;

import jakarta.validation.constraints.NotBlank;

public record UpdateExecutionRequest(
        @NotBlank String mode, String accountPublicId, String qty, String connectionPublicId,
        String allocationPublicId) {}
