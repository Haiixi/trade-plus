package com.tradepulse.marketdata.ingest;

import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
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
@RequestMapping("/internal/v1/marketdata/crypto")
@RequiredArgsConstructor
public class CryptoIngestController {

    private static final String TIMESTAMP_HEADER = "X-TradePulse-Timestamp";
    private static final String NONCE_HEADER = "X-TradePulse-Nonce";
    private static final String SIGNATURE_HEADER = "X-TradePulse-Signature";

    private final BinanceFuturesIngestAuthenticator authenticator;
    private final CryptoIngestService ingestService;
    private final JsonMapper jsonMapper;

    @PostMapping(value = "/checkpoints", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<CryptoCheckpointResponse> checkpoints(
            @RequestHeader(value = TIMESTAMP_HEADER, required = false) String timestamp,
            @RequestHeader(value = NONCE_HEADER, required = false) String nonce,
            @RequestHeader(value = SIGNATURE_HEADER, required = false) String signature,
            @RequestBody byte[] body,
            HttpServletRequest servletRequest) {
        verify(timestamp, nonce, signature, body, servletRequest);
        try {
            CryptoCheckpointRequest request = jsonMapper.readValue(body, CryptoCheckpointRequest.class);
            return ResponseEntity.ok(ingestService.checkpoints(request));
        } catch (ApiException ex) {
            throw ex;
        } catch (Exception ex) {
            throw invalidJson();
        }
    }

    @PostMapping(value = "/candles", consumes = MediaType.APPLICATION_JSON_VALUE)
    public ResponseEntity<CryptoIngestResponse> ingest(
            @RequestHeader(value = TIMESTAMP_HEADER, required = false) String timestamp,
            @RequestHeader(value = NONCE_HEADER, required = false) String nonce,
            @RequestHeader(value = SIGNATURE_HEADER, required = false) String signature,
            @RequestBody byte[] body,
            HttpServletRequest servletRequest) {
        verify(timestamp, nonce, signature, body, servletRequest);
        try {
            CryptoCandleBatchRequest request = jsonMapper.readValue(body, CryptoCandleBatchRequest.class);
            return ResponseEntity.ok(ingestService.ingest(request));
        } catch (ApiException ex) {
            throw ex;
        } catch (Exception ex) {
            throw invalidJson();
        }
    }

    private void verify(
            String timestamp,
            String nonce,
            String signature,
            byte[] body,
            HttpServletRequest servletRequest) {
        authenticator.verify(
                timestamp,
                nonce,
                signature,
                servletRequest.getMethod(),
                servletRequest.getRequestURI(),
                body);
    }

    private static ApiException invalidJson() {
        return new ApiException(
                ErrorCode.VALIDATION_ERROR,
                HttpStatus.BAD_REQUEST,
                "Invalid crypto marketdata JSON")
                .withMessageZh("加密行情数据 JSON 不合法");
    }
}
