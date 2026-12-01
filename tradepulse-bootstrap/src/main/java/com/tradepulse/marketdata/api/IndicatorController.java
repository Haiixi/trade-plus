package com.tradepulse.marketdata.api;

import java.time.Instant;
import java.util.Set;

import org.springframework.format.annotation.DateTimeFormat;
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
import com.tradepulse.marketdata.dto.request.RecomputeRequest;
import com.tradepulse.marketdata.dto.response.IndicatorsResponse;
import com.tradepulse.marketdata.dto.response.RecomputeAcceptedResponse;
import com.tradepulse.marketdata.dto.response.RecomputeJobListResponse;
import com.tradepulse.marketdata.dto.response.RecomputeJobResponse;
import com.tradepulse.marketdata.indicator.IndicatorType;
import com.tradepulse.marketdata.service.IndicatorRecomputeService;
import com.tradepulse.marketdata.service.IndicatorService;

import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/marketdata/indicators")
@RequiredArgsConstructor
public class IndicatorController {

    private final IndicatorService indicatorService;
    private final IndicatorRecomputeService indicatorRecomputeService;

    @GetMapping
    public ResponseEntity<IndicatorsResponse> get(
            @RequestParam String instrumentId,
            @RequestParam String interval,
            @RequestParam String indicators,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME)
                    Instant from,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME)
                    Instant to,
            @RequestParam(required = false) Integer limit,
            @RequestParam(required = false) String params) {
        Set<IndicatorType> types = IndicatorService.parseIndicators(indicators);
        return ResponseEntity.ok(
                indicatorService.getOrCompute(instrumentId, interval, types, from, to, limit, params));
    }

    @PostMapping("/recompute")
    public ResponseEntity<RecomputeAcceptedResponse> recompute(
            @AuthenticationPrincipal AuthUserPrincipal principal,
            @RequestBody(required = false) RecomputeRequest request) {
        RecomputeRequest body =
                request == null ? new RecomputeRequest(null, null, null, null) : request;
        String jobId = indicatorRecomputeService.enqueue(principal.getUserId(), body);
        return ResponseEntity.accepted().body(new RecomputeAcceptedResponse(jobId));
    }

    @GetMapping("/recompute")
    public ResponseEntity<RecomputeJobListResponse> listRecomputeJobs(
            @AuthenticationPrincipal AuthUserPrincipal principal) {
        return ResponseEntity.ok(indicatorRecomputeService.listJobs(principal.getUserId()));
    }

    @GetMapping("/recompute/{jobId}")
    public ResponseEntity<RecomputeJobResponse> getRecomputeJob(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String jobId) {
        return ResponseEntity.ok(indicatorRecomputeService.getJob(principal.getUserId(), jobId));
    }

    @PostMapping("/recompute/{jobId}/cancel")
    public ResponseEntity<RecomputeJobResponse> cancelRecompute(
            @AuthenticationPrincipal AuthUserPrincipal principal, @PathVariable String jobId) {
        return ResponseEntity.ok(indicatorRecomputeService.cancel(principal.getUserId(), jobId));
    }
}
