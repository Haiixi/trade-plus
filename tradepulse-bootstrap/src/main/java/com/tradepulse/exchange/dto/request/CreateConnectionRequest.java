package com.tradepulse.exchange.dto.request;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Size;

public record CreateConnectionRequest(
        @NotBlank String venue,
        @NotBlank String network,
        @Size(max = 128) String label,
        @NotBlank String permissions,
        @NotBlank String apiKey,
        @NotBlank String apiSecret,
        String passphrase) {}
