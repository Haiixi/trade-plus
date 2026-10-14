package com.tradepulse.indicator.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record TranspileIndicatorRequest(
        @NotBlank @Size(max = 32) String dialect,
        @NotBlank @Size(max = 262144) String sourceText) {}
