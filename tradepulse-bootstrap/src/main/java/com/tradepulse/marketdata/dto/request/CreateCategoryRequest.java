package com.tradepulse.marketdata.dto.request;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.CategoryScope;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;

public record CreateCategoryRequest(
        @NotNull CategoryScope scope,
        @NotNull AssetClass assetClass,
        @NotBlank @Size(max = 64) String name,
        @NotBlank @Size(max = 64) String slug,
        @Size(max = 256) String description,
        Integer sortOrder
) {}
