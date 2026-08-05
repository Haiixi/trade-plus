package com.tradepulse.marketdata.dto.request;

import java.util.List;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;

public record AddCategoryInstrumentsRequest(
        @NotEmpty List<@NotBlank String> instrumentIds
) {}
