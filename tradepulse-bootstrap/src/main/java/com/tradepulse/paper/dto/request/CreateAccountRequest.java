package com.tradepulse.paper.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record CreateAccountRequest(
        @NotBlank String assetClass,
        @NotBlank String cash,
        @Size(max = 64) String name) {}
