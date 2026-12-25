package com.tradepulse.strategy.api;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.strategy.dto.request.CreateStrategyRequest;
import com.tradepulse.strategy.dto.request.CreateStrategyVersionRequest;
import com.tradepulse.strategy.dto.request.UpdateExecutionRequest;
import com.tradepulse.strategy.dto.response.SignalListResponse;
import com.tradepulse.strategy.dto.response.StrategyDetailResponse;
import com.tradepulse.strategy.dto.response.StrategyListResponse;
import com.tradepulse.strategy.service.StrategyService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/strategies")
@RequiredArgsConstructor
public class StrategyController {

    private final StrategyService strategyService;

    @PostMapping
    public ResponseEntity<StrategyDetailResponse> create(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateStrategyRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(strategyService.create(principal, request));
    }

    @GetMapping
    public ResponseEntity<StrategyListResponse> list(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(strategyService.list(principal));
    }

    @GetMapping("/{publicId}")
    public ResponseEntity<StrategyDetailResponse> get(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(strategyService.get(principal, publicId));
    }

    @DeleteMapping("/{publicId}")
    public ResponseEntity<Void> delete(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        strategyService.delete(principal, publicId);
        return ResponseEntity.noContent().build();
    }

    @PostMapping("/{publicId}/pause")
    public ResponseEntity<StrategyDetailResponse> pause(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(strategyService.pause(principal, publicId));
    }

    @PostMapping("/{publicId}/resume")
    public ResponseEntity<StrategyDetailResponse> resume(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(strategyService.resume(principal, publicId));
    }

    @PostMapping("/{publicId}/versions")
    public ResponseEntity<StrategyDetailResponse> addVersion(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @Valid @RequestBody CreateStrategyVersionRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(strategyService.addVersion(principal, publicId, request));
    }

    @PutMapping("/{publicId}/execution")
    public ResponseEntity<StrategyDetailResponse> updateExecution(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @Valid @RequestBody UpdateExecutionRequest ignored) {
        return ResponseEntity.ok(strategyService.updateExecution(principal, publicId));
    }

    @GetMapping("/{publicId}/signals")
    public ResponseEntity<SignalListResponse> listSignals(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(required = false) Integer limit) {
        return ResponseEntity.ok(strategyService.listSignals(principal, publicId, limit));
    }
}
