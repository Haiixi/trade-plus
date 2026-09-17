package com.tradepulse.paper.api;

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
import com.tradepulse.paper.dto.request.CreateAccountRequest;
import com.tradepulse.paper.dto.request.CreateOrderRequest;
import com.tradepulse.paper.dto.request.UpdateAccountRequest;
import com.tradepulse.paper.dto.request.UpdateRiskRuleRequest;
import com.tradepulse.paper.dto.response.AccountDetailResponse;
import com.tradepulse.paper.dto.response.AccountListResponse;
import com.tradepulse.paper.dto.response.AccountStatsResponse;
import com.tradepulse.paper.dto.response.OrderListResponse;
import com.tradepulse.paper.dto.response.OrderResponse;
import com.tradepulse.paper.dto.response.RiskRuleResponse;
import com.tradepulse.paper.service.PaperService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/paper")
@RequiredArgsConstructor
public class PaperController {

    private final PaperService paperService;

    @PostMapping("/accounts")
    public ResponseEntity<AccountDetailResponse> createAccount(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateAccountRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(paperService.createAccount(principal, request));
    }

    @GetMapping("/accounts")
    public ResponseEntity<AccountListResponse> listAccounts(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(paperService.listAccounts(principal));
    }

    @GetMapping("/accounts/{publicId}")
    public ResponseEntity<AccountDetailResponse> getAccount(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(paperService.getAccount(principal, publicId));
    }

    @GetMapping("/accounts/{publicId}/stats")
    public ResponseEntity<AccountStatsResponse> getAccountStats(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(paperService.accountStats(principal, publicId));
    }

    @PatchMapping("/accounts/{publicId}")
    public ResponseEntity<AccountDetailResponse> updateAccount(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @Valid @RequestBody UpdateAccountRequest request) {
        return ResponseEntity.ok(paperService.updateAccount(principal, publicId, request));
    }

    @PutMapping("/accounts/{publicId}/risk")
    public ResponseEntity<RiskRuleResponse> updateRisk(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestBody UpdateRiskRuleRequest request) {
        return ResponseEntity.ok(paperService.updateRiskRule(principal, publicId, request));
    }

    @DeleteMapping("/accounts/{publicId}")
    public ResponseEntity<Void> deleteAccount(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        paperService.deleteAccount(principal, publicId);
        return ResponseEntity.noContent().build();
    }

    @PostMapping("/orders")
    public ResponseEntity<OrderResponse> createOrder(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateOrderRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(paperService.createOrder(principal, request));
    }

    @GetMapping("/orders")
    public ResponseEntity<OrderListResponse> listOrders(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam String accountPublicId) {
        return ResponseEntity.ok(paperService.listOrders(principal, accountPublicId));
    }

    @PostMapping("/orders/{publicId}/cancel")
    public ResponseEntity<OrderResponse> cancelOrder(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(paperService.cancelOrder(principal, publicId));
    }
}
