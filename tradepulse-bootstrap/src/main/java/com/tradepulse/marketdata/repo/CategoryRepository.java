package com.tradepulse.marketdata.repo;

import java.util.List;
import java.util.Optional;

import org.springframework.data.jpa.repository.JpaRepository;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Category;
import com.tradepulse.marketdata.domain.CategoryScope;

public interface CategoryRepository extends JpaRepository<Category, Long> {

    Optional<Category> findByCategoryId(String categoryId);

    boolean existsByCategoryId(String categoryId);

    List<Category> findByAssetClassAndScopeOrderBySortOrderAscNameAsc(
            AssetClass assetClass, CategoryScope scope);

    List<Category> findByAssetClassAndScopeAndOwnerUserIdOrderBySortOrderAscNameAsc(
            AssetClass assetClass, CategoryScope scope, Long ownerUserId);

    List<Category> findByAssetClassOrderBySortOrderAscNameAsc(AssetClass assetClass);

    Optional<Category> findByScopeAndAssetClassAndSlug(
            CategoryScope scope, AssetClass assetClass, String slug);

    Optional<Category> findByOwnerUserIdAndAssetClassAndSlug(
            Long ownerUserId, AssetClass assetClass, String slug);
}
