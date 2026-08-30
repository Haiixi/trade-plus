package com.tradepulse.marketdata.dto.request;

import jakarta.validation.constraints.NotBlank;

public record CnSyncRequest(
        @NotBlank String instrumentId, @NotBlank String interval, Integer limit) {}
