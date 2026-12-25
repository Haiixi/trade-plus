package com.tradepulse.backtest.api;

import java.time.Instant;

import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.auth.security.AuthUserPrincipal;
import com.tradepulse.backtest.dto.request.CompareBacktestsRequest;
import com.tradepulse.backtest.dto.request.CreateBacktestRequest;
import com.tradepulse.backtest.dto.response.BacktestComparisonResponse;
import com.tradepulse.backtest.dto.response.BacktestJobListResponse;
import com.tradepulse.backtest.dto.response.BacktestJobResponse;
import com.tradepulse.backtest.dto.response.BacktestResultResponse;
import com.tradepulse.backtest.dto.response.EquityListResponse;
import com.tradepulse.backtest.service.BacktestService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/backtests")
@RequiredArgsConstructor
public class BacktestController {

    private final BacktestService backtestService;

    @PostMapping
    public ResponseEntity<BacktestJobResponse> create(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CreateBacktestRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(backtestService.create(principal, request));
    }

    @PostMapping("/compare")
    public ResponseEntity<BacktestComparisonResponse> compare(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @Valid @RequestBody CompareBacktestsRequest request) {
        return ResponseEntity.status(HttpStatus.CREATED)
                .body(backtestService.createComparison(principal, request));
    }

    @GetMapping
    public ResponseEntity<BacktestJobListResponse> list(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestParam(required = false) String status) {
        return ResponseEntity.ok(backtestService.list(principal, status));
    }

    @GetMapping("/{publicId}")
    public ResponseEntity<BacktestJobResponse> get(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(backtestService.get(principal, publicId));
    }

    @PostMapping("/{publicId}/cancel")
    public ResponseEntity<BacktestJobResponse> cancel(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(backtestService.cancel(principal, publicId));
    }

    @GetMapping("/{publicId}/result")
    public ResponseEntity<BacktestResultResponse> result(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String publicId) {
        return ResponseEntity.ok(backtestService.getResult(principal, publicId));
    }

    @GetMapping("/{publicId}/equity")
    public ResponseEntity<EquityListResponse> equity(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @PathVariable String publicId,
            @RequestParam(required = false) Instant from,
            @RequestParam(required = false) Instant to,
            @RequestParam(required = false) Integer limit) {
        return ResponseEntity.ok(backtestService.listEquity(principal, publicId, from, to, limit));
    }
}
