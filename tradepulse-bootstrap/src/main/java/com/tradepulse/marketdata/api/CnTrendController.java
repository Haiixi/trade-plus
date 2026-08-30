package com.tradepulse.marketdata.api;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.marketdata.dto.response.CnTrendResponse;
import com.tradepulse.marketdata.service.CnTrendService;

import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/marketdata")
@RequiredArgsConstructor
public class CnTrendController {

    private final CnTrendService cnTrendService;

    @GetMapping("/cn-trend")
    public ResponseEntity<CnTrendResponse> getTrend(
            @RequestParam String instrumentId, @RequestParam(required = false) Integer ndays) {
        return ResponseEntity.ok(cnTrendService.getTrend(instrumentId, ndays));
    }
}
