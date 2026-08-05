package com.tradepulse.marketdata.dto.request;

import com.tradepulse.marketdata.adapter.CryptoVenue;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

public record CryptoSyncRequest(
        @NotNull CryptoVenue venue,
        @NotBlank String symbol,
        @NotBlank String interval,
        Integer limit) {}
