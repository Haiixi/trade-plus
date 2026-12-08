package com.tradepulse.position.api;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.position.dto.request.CreateStrategyAllocationRequest;
import com.tradepulse.position.dto.request.UpdateStrategyAllocationRequest;
import com.tradepulse.position.dto.response.AccountAllocationsResponse;
import com.tradepulse.position.dto.response.AllocationStats;
import com.tradepulse.position.dto.response.AllocationView;
import com.tradepulse.position.service.StrategyAllocationService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

/**
 * 策略资金桶 API（api/2026-12-08-strategy-capital-allocation-api.md）：
 * 账户 → 分配资金给策略 → 订阅/执行绑定桶。
 */
@RestController
@RequestMapping("/api/v1/strategy-allocations")
@RequiredArgsConstructor
public class StrategyAllocationController {

    private final StrategyAllocationService service;

    /** 账户下的资金分配总览（现金 / 已分配 / 未分配 + 每个桶）。 */
    @GetMapping
    public ResponseEntity<AccountAllocationsResponse> list(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId) {
        return ResponseEntity.ok(service.list(principal.getUserId(), accountPublicId));
    }

    @PostMapping
    public ResponseEntity<AllocationView> create(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateStrategyAllocationRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(service.create(principal.getUserId(), request));
    }

    @PutMapping("/{publicId}")
    public ResponseEntity<AllocationView> update(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody UpdateStrategyAllocationRequest request) {
        return ResponseEntity.ok(service.update(principal.getUserId(), publicId, request));
    }

    @DeleteMapping("/{publicId}")
    public ResponseEntity<Void> delete(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        service.delete(principal.getUserId(), publicId);
        return ResponseEntity.noContent().build();
    }

    @GetMapping("/{publicId}/stats")
    public ResponseEntity<AllocationStats> stats(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId) {
        return ResponseEntity.ok(service.stats(principal.getUserId(), publicId));
    }
}
