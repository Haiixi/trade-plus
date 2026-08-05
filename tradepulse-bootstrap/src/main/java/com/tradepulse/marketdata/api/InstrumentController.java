package com.tradepulse.marketdata.api;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.dto.response.InstrumentResponse;
import com.tradepulse.marketdata.dto.response.PageResponse;
import com.tradepulse.marketdata.service.InstrumentService;

import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/marketdata/instruments")
@RequiredArgsConstructor
public class InstrumentController {

    private final InstrumentService instrumentService;

    @GetMapping
    public ResponseEntity<PageResponse<InstrumentResponse>> list(
            @RequestParam AssetClass assetClass,
            @RequestParam(required = false) String q,
            @RequestParam(required = false) String categoryId,
            @RequestParam(defaultValue = "0") int page,
            @RequestParam(defaultValue = "50") int size) {
        return ResponseEntity.ok(instrumentService.list(assetClass, q, categoryId, page, size));
    }

    @GetMapping("/{instrumentId}")
    public ResponseEntity<InstrumentResponse> get(@PathVariable String instrumentId) {
        return ResponseEntity.ok(instrumentService.get(instrumentId));
    }
}
