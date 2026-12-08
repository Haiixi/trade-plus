package com.tradepulse.marketdata.service;

import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.Objects;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Category;
import com.tradepulse.marketdata.domain.CategoryScope;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.domain.InstrumentCategory;
import com.tradepulse.marketdata.dto.request.AddCategoryInstrumentsRequest;
import com.tradepulse.marketdata.dto.request.CreateCategoryRequest;
import com.tradepulse.marketdata.dto.request.UpdateCategoryRequest;
import com.tradepulse.marketdata.dto.response.CategoryListResponse;
import com.tradepulse.marketdata.dto.response.CategoryResponse;
import com.tradepulse.marketdata.dto.response.InstrumentResponse;
import com.tradepulse.marketdata.dto.response.PageResponse;
import com.tradepulse.marketdata.repo.CategoryRepository;
import com.tradepulse.marketdata.repo.InstrumentCategoryRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class CategoryService {

    private static final String MEMBERSHIP_SOURCE = "API";

    private final CategoryRepository categoryRepository;
    private final InstrumentCategoryRepository instrumentCategoryRepository;
    private final InstrumentRepository instrumentRepository;
    private final InstrumentService instrumentService;

    @Transactional(readOnly = true)
    public CategoryListResponse list(
            AuthUserPrincipal principal, AssetClass assetClass, CategoryScope scope) {
        List<Category> categories;
        if (scope == null) {
            categories = new ArrayList<>();
            categories.addAll(
                    categoryRepository.findByAssetClassAndScopeOrderBySortOrderAscNameAsc(
                            assetClass, CategoryScope.SYSTEM));
            categories.addAll(
                    categoryRepository.findByAssetClassAndScopeAndOwnerUserIdOrderBySortOrderAscNameAsc(
                            assetClass, CategoryScope.USER, principal.getUserId()));
        } else if (scope == CategoryScope.SYSTEM) {
            categories =
                    categoryRepository.findByAssetClassAndScopeOrderBySortOrderAscNameAsc(
                            assetClass, CategoryScope.SYSTEM);
        } else {
            categories =
                    categoryRepository.findByAssetClassAndScopeAndOwnerUserIdOrderBySortOrderAscNameAsc(
                            assetClass, CategoryScope.USER, principal.getUserId());
        }
        List<CategoryResponse> items = categories.stream().map(this::toResponse).toList();
        return new CategoryListResponse(items);
    }

    @Transactional
    public CategoryResponse create(AuthUserPrincipal principal, CreateCategoryRequest request) {
        assertSlugAvailable(principal, request.scope(), request.assetClass(), request.slug());

        String categoryId =
                buildCategoryId(
                        request.scope(), request.assetClass(), request.slug(), principal.getUserId());
        if (categoryRepository.existsByCategoryId(categoryId)) {
            throw new ApiException(
                    ErrorCode.CONFLICT, HttpStatus.CONFLICT, "Category already exists")
                    .withMessageZh("类别已存在");
        }

        Instant now = Instant.now();
        Category category =
                new Category(
                        categoryId,
                        request.scope(),
                        request.assetClass(),
                        request.scope() == CategoryScope.USER ? principal.getUserId() : null,
                        request.name(),
                        request.slug(),
                        request.description() != null ? request.description() : "",
                        request.sortOrder() != null ? request.sortOrder() : 0,
                        now,
                        now);
        categoryRepository.save(category);
        return toResponse(category);
    }

    @Transactional
    public CategoryResponse update(
            AuthUserPrincipal principal, String categoryId, UpdateCategoryRequest request) {
        Category category = requireWritableCategory(categoryId, principal.getUserId());
        if (request.name() != null) {
            category.setName(request.name());
        }
        if (request.description() != null) {
            category.setDescription(request.description());
        }
        if (request.sortOrder() != null) {
            category.setSortOrder(request.sortOrder());
        }
        category.setUpdatedAt(Instant.now());
        return toResponse(category);
    }

    @Transactional
    public void delete(AuthUserPrincipal principal, String categoryId) {
        Category category = requireWritableCategory(categoryId, principal.getUserId());
        instrumentCategoryRepository.deleteByCategoryId(category.getCategoryId());
        categoryRepository.delete(category);
    }

    @Transactional(readOnly = true)
    public PageResponse<InstrumentResponse> listInstruments(
            AuthUserPrincipal principal, String categoryId, int page, int size) {
        Category category = requireReadableCategory(categoryId, principal.getUserId());
        return instrumentService.list(category.getAssetClass(), null, categoryId, page, size);
    }

    @Transactional
    public void addInstruments(
            AuthUserPrincipal principal,
            String categoryId,
            AddCategoryInstrumentsRequest request) {
        Category category = requireWritableCategory(categoryId, principal.getUserId());
        Instant now = Instant.now();
        for (String instrumentId : request.instrumentIds()) {
            Instrument instrument =
                    instrumentRepository
                            .findByInstrumentId(instrumentId)
                            .orElseThrow(
                                    () ->
                                            new ApiException(
                                                    ErrorCode.NOT_FOUND,
                                                    HttpStatus.NOT_FOUND,
                                                    "Instrument not found")
                                                    .withMessageZh("品种不存在"));
            if (instrument.getAssetClass() != category.getAssetClass()) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "Instrument asset class does not match category")
                        .withMessageZh("品种的资产类别与类别不匹配");
            }
            if (!instrumentCategoryRepository.existsByCategoryIdAndInstrumentId(
                    categoryId, instrumentId)) {
                instrumentCategoryRepository.save(
                        new InstrumentCategory(categoryId, instrumentId, MEMBERSHIP_SOURCE, now));
            }
        }
    }

    @Transactional
    public void removeInstrument(
            AuthUserPrincipal principal, String categoryId, String instrumentId) {
        requireWritableCategory(categoryId, principal.getUserId());
        if (!instrumentCategoryRepository.existsByCategoryIdAndInstrumentId(
                categoryId, instrumentId)) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Membership not found")
                    .withMessageZh("成员关系不存在");
        }
        instrumentCategoryRepository.deleteByCategoryIdAndInstrumentId(categoryId, instrumentId);
    }

    private CategoryResponse toResponse(Category category) {
        long count = instrumentCategoryRepository.countByCategoryId(category.getCategoryId());
        return CategoryResponse.from(category, count);
    }

    private Category requireReadableCategory(String categoryId, Long userId) {
        Category category =
                categoryRepository
                        .findByCategoryId(categoryId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Category not found")
                                                .withMessageZh("类别不存在"));
        if (category.getScope() == CategoryScope.USER
                && !Objects.equals(category.getOwnerUserId(), userId)) {
            throw new ApiException(
                    ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Category not found")
                    .withMessageZh("类别不存在");
        }
        return category;
    }

    private Category requireWritableCategory(String categoryId, Long userId) {
        return requireReadableCategory(categoryId, userId);
    }

    private void assertSlugAvailable(
            AuthUserPrincipal principal,
            CategoryScope scope,
            AssetClass assetClass,
            String slug) {
        boolean taken;
        if (scope == CategoryScope.SYSTEM) {
            taken =
                    categoryRepository
                            .findByScopeAndAssetClassAndSlug(CategoryScope.SYSTEM, assetClass, slug)
                            .isPresent();
        } else {
            taken =
                    categoryRepository
                            .findByOwnerUserIdAndAssetClassAndSlug(
                                    principal.getUserId(), assetClass, slug)
                            .isPresent();
        }
        if (taken) {
            throw new ApiException(
                    ErrorCode.CONFLICT, HttpStatus.CONFLICT, "Category slug already exists")
                    .withMessageZh("类别 slug 已存在");
        }
    }

    static String buildCategoryId(
            CategoryScope scope, AssetClass assetClass, String slug, Long userId) {
        if (scope == CategoryScope.SYSTEM) {
            return "SYS:" + assetClass.name() + ":" + slug;
        }
        return "USR:" + userId + ":" + slug;
    }
}
