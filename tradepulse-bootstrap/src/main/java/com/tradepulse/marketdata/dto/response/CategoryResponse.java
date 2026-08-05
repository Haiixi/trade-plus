package com.tradepulse.marketdata.dto.response;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Category;
import com.tradepulse.marketdata.domain.CategoryScope;

public record CategoryResponse(
        String categoryId,
        CategoryScope scope,
        AssetClass assetClass,
        String name,
        String slug,
        String description,
        int sortOrder,
        long instrumentCount
) {
    public static CategoryResponse from(Category category, long instrumentCount) {
        return new CategoryResponse(
                category.getCategoryId(),
                category.getScope(),
                category.getAssetClass(),
                category.getName(),
                category.getSlug(),
                category.getDescription(),
                category.getSortOrder(),
                instrumentCount);
    }
}
