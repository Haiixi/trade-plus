package com.tradepulse.strategy.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record CreateStrategyVersionRequest(
        @NotBlank @Size(max = 262144) String sourceText) {}
