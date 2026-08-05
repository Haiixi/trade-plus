package com.tradepulse.marketdata.api;

import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestPart;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

import com.tradepulse.marketdata.dto.response.CsvImportResponse;
import com.tradepulse.marketdata.service.CsvImportService;

import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/marketdata/import")
@RequiredArgsConstructor
public class ImportController {

    private final CsvImportService csvImportService;

    @PostMapping(value = "/csv", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ResponseEntity<CsvImportResponse> importCsv(
            @RequestPart(value = "instruments", required = false) MultipartFile instruments,
            @RequestPart(value = "candles", required = false) MultipartFile candles,
            @RequestPart(value = "categories", required = false) MultipartFile categories,
            @RequestPart(value = "memberships", required = false) MultipartFile memberships) {
        return ResponseEntity.ok(
                csvImportService.importCsv(instruments, candles, categories, memberships));
    }
}
