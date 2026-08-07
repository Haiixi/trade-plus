package com.tradepulse.strategy.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record CreateStrategyRequest(
        @NotBlank @Size(max = 128) String name,
        @NotBlank String assetClass,
        @NotBlank @Size(max = 64) String instrumentId,
        @NotBlank String interval,
        @NotBlank String dialect,
        @NotBlank String sourceText) {}
