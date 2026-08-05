package com.tradepulse.marketdata.dto.request;

import jakarta.validation.constraints.Size;

public record UpdateCategoryRequest(
        @Size(max = 64) String name,
        @Size(max = 256) String description,
        Integer sortOrder
) {}
