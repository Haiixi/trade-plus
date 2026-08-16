package com.tradepulse.subscription.api;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.strategy.dto.request.UpdateExecutionRequest;
import com.tradepulse.subscription.dto.request.CreateSubscriptionRequest;
import com.tradepulse.subscription.dto.request.PatchSubscriptionRequest;
import com.tradepulse.subscription.dto.response.SubscriptionListResponse;
import com.tradepulse.subscription.dto.response.SubscriptionResponse;
import com.tradepulse.subscription.service.StrategySubscriptionService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/strategy-subscriptions")
@RequiredArgsConstructor
public class StrategySubscriptionController {

    private final StrategySubscriptionService strategySubscriptionService;

    @PostMapping
    public ResponseEntity<SubscriptionResponse> create(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateSubscriptionRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(strategySubscriptionService.create(principal, request));
    }

    @GetMapping
    public ResponseEntity<SubscriptionListResponse> list(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam(required = false) String strategyPublicId) {
        return ResponseEntity.ok(strategySubscriptionService.list(principal, strategyPublicId));
    }

    @PatchMapping("/{publicId}")
    public ResponseEntity<SubscriptionResponse> patch(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody PatchSubscriptionRequest request) {
        return ResponseEntity.ok(strategySubscriptionService.patch(principal, publicId, request));
    }

    @PutMapping("/{publicId}/execution")
    public ResponseEntity<SubscriptionResponse> updateExecution(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @Valid @RequestBody UpdateExecutionRequest request) {
        return ResponseEntity.ok(
                strategySubscriptionService.updateExecution(principal, publicId, request));
    }

    @DeleteMapping("/{publicId}")
    public ResponseEntity<Void> delete(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        strategySubscriptionService.delete(principal, publicId);
        return ResponseEntity.noContent().build();
    }
}
