package com.tradepulse.marketdata.api;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.marketdata.dto.request.CnSyncRequest;
import com.tradepulse.marketdata.dto.request.CryptoSyncRequest;
import com.tradepulse.marketdata.dto.response.CryptoSyncResponse;
import com.tradepulse.marketdata.service.CnSyncService;
import com.tradepulse.marketdata.service.CryptoSyncService;

import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;

@RestController
@RequestMapping("/api/v1/marketdata/sync")
@RequiredArgsConstructor
public class SyncController {

    private final CryptoSyncService cryptoSyncService;
    private final CnSyncService cnSyncService;

    @PostMapping("/crypto")
    public ResponseEntity<CryptoSyncResponse> syncCrypto(@Valid @RequestBody CryptoSyncRequest request) {
        return ResponseEntity.ok(
                cryptoSyncService.sync(
                        request.venue(),
                        request.symbol(),
                        request.interval(),
                        request.safeProductType(),
                        request.limit()));
    }

    @PostMapping("/cn")
    public ResponseEntity<CryptoSyncResponse> syncCn(@Valid @RequestBody CnSyncRequest request) {
        return ResponseEntity.ok(
                cnSyncService.sync(request.instrumentId(), request.interval(), request.limit()));
    }
}
