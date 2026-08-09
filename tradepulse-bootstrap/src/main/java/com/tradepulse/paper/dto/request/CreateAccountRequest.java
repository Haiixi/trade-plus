package com.tradepulse.paper.dto.request;

import jakarta.validation.constraints.NotBlank;

public record CreateAccountRequest(@NotBlank String assetClass, @NotBlank String cash) {}
