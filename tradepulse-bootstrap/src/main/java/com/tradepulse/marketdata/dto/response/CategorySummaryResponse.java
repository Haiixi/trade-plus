package com.tradepulse.marketdata.dto.response;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Category;
import com.tradepulse.marketdata.domain.CategoryScope;

public record CategorySummaryResponse(
        String categoryId,
        CategoryScope scope,
        AssetClass assetClass,
        String name,
        String slug
) {
    public static CategorySummaryResponse from(Category category) {
        return new CategorySummaryResponse(
                category.getCategoryId(),
                category.getScope(),
                category.getAssetClass(),
                category.getName(),
                category.getSlug());
    }
}
