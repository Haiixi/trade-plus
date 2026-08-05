package com.tradepulse.marketdata.api;

import java.time.Instant;

import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.marketdata.dto.response.CandleListResponse;
import com.tradepulse.marketdata.service.CandleService;

import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/marketdata/candles")
@RequiredArgsConstructor
public class CandleController {

    private final CandleService candleService;

    @GetMapping
    public ResponseEntity<CandleListResponse> list(
            @RequestParam String instrumentId,
            @RequestParam String interval,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME)
                    Instant from,
            @RequestParam(required = false) @DateTimeFormat(iso = DateTimeFormat.ISO.DATE_TIME)
                    Instant to,
            @RequestParam(required = false) Integer limit) {
        return ResponseEntity.ok(candleService.list(instrumentId, interval, from, to, limit));
    }
}
