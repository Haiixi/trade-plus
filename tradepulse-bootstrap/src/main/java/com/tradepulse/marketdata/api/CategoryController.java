package com.tradepulse.marketdata.api;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.CategoryScope;
import com.tradepulse.marketdata.dto.request.AddCategoryInstrumentsRequest;
import com.tradepulse.marketdata.dto.request.CreateCategoryRequest;
import com.tradepulse.marketdata.dto.request.UpdateCategoryRequest;
import com.tradepulse.marketdata.dto.response.CategoryListResponse;
import com.tradepulse.marketdata.dto.response.CategoryResponse;
import com.tradepulse.marketdata.dto.response.InstrumentResponse;
import com.tradepulse.marketdata.dto.response.PageResponse;
import com.tradepulse.marketdata.service.CategoryService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/marketdata/categories")
@RequiredArgsConstructor
public class CategoryController {

    private final CategoryService categoryService;

    @GetMapping
    public ResponseEntity<CategoryListResponse> list(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam AssetClass assetClass,
            @RequestParam(required = false) CategoryScope scope) {
        return ResponseEntity.ok(categoryService.list(principal, assetClass, scope));
    }

    @PostMapping
    public ResponseEntity<CategoryResponse> create(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateCategoryRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(categoryService.create(principal, request));
    }

    @PatchMapping("/{categoryId}")
    public ResponseEntity<CategoryResponse> update(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String categoryId,
            @Valid @RequestBody UpdateCategoryRequest request) {
        return ResponseEntity.ok(categoryService.update(principal, categoryId, request));
    }

    @DeleteMapping("/{categoryId}")
    public ResponseEntity<Void> delete(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String categoryId) {
        categoryService.delete(principal, categoryId);
        return ResponseEntity.noContent().build();
    }

    @GetMapping("/{categoryId}/instruments")
    public ResponseEntity<PageResponse<InstrumentResponse>> listInstruments(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String categoryId,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "50") int size) {
        return ResponseEntity.ok(
                categoryService.listInstruments(principal, categoryId, page, size));
    }

    @PostMapping("/{categoryId}/instruments")
    public ResponseEntity<Void> addInstruments(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String categoryId,
            @Valid @RequestBody AddCategoryInstrumentsRequest request) {
        categoryService.addInstruments(principal, categoryId, request);
        return ResponseEntity.noContent().build();
    }

    @DeleteMapping("/{categoryId}/instruments/{instrumentId}")
    public ResponseEntity<Void> removeInstrument(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String categoryId,
            @PathVariable String instrumentId) {
        categoryService.removeInstrument(principal, categoryId, instrumentId);
        return ResponseEntity.noContent().build();
    }
}
