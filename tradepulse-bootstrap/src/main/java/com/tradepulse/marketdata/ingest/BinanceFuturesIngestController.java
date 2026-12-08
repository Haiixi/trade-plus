package com.tradepulse.marketdata.ingest;

import org.springframework.http.MediaType;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import jakarta.servlet.http.HttpServletRequest;
import lombok.RequiredArgsConstructor;
import tools.jackson.databind.json.JsonMapper;

@RestController
@RequestMapping("/internal/v1/marketdata/binance-futures")
@RequiredArgsConstructor
public class BinanceFuturesIngestController {

    private static final String TIMESTAMP_HEADER = "X-TradePulse-Timestamp";
    private static final String NONCE_HEADER = "X-TradePulse-Nonce";
    private static final String SIGNATURE_HEADER = "X-TradePulse-Signature";

    private final BinanceFuturesIngestAuthenticator authenticator;
    private final BinanceFuturesIngestService ingestService;
    private final JsonMapper jsonMapper;

    @GetMapping("/checkpoints")
    public ResponseEntity<BinanceFuturesCheckpointResponse> checkpoints(
            @RequestHeader(value = TIMESTAMP_HEADER, required = false) String timestamp,
            @RequestHeader(value = NONCE_HEADER, required = false) String nonce,
            @RequestHeader(value = SIGNATURE_HEADER, required = false) String signature,
            HttpServletRequest servletRequest) {
        authenticator.verify(
                timestamp,
                nonce,
                signature,
                servletRequest.getMethod(),
                servletRequest.getRequestURI(),
                new byte[0]);
        return ResponseEntity.ok(ingestService.checkpoints());
    }

    @PostMapping(value = "/candles", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<BinanceFuturesIngestResponse> ingest(
            @RequestHeader(value = TIMESTAMP_HEADER, required = false) String timestamp,
            @RequestHeader(value = NONCE_HEADER, required = false) String nonce,
            @RequestHeader(value = SIGNATURE_HEADER, required = false) String signature,
            @RequestBody byte[] body,
            HttpServletRequest servletRequest) {
        authenticator.verify(
                timestamp,
                nonce,
                signature,
                servletRequest.getMethod(),
                servletRequest.getRequestURI(),
                body);
        try {
            BinanceFuturesCandleBatchRequest request =
                    jsonMapper.readValue(body, BinanceFuturesCandleBatchRequest.class);
            return ResponseEntity.ok(ingestService.ingest(request));
        } catch (ApiException ex) {
            throw ex;
        } catch (Exception ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "Invalid candle batch JSON")
                    .withMessageZh("K 线批次 JSON 不合法");
        }
    }
}
