package com.tradepulse.marketdata.api;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.Map;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 内部标的元数据回填（B14）：行情采集/同步侧拿到交易所 tickSize 后写入 instruments.tick_size。
 * 与区域缓冲 `max(0.25×ATR, 10%×区域高度, 2×tickSize)` 共用同一字段。
 */
@RestController
@RequiredArgsConstructor
public class InternalInstrumentController {

    public static final String TOKEN_HEADER = "X-Internal-Token";

    private final InstrumentRepository instrumentRepository;

    @Value("${tradepulse.internal-token:}")
    private String internalToken;

    public record TickSizeRequest(String tickSize) {
    }

    @PostMapping("/internal/v1/marketdata/instruments/{instrumentId}/tick-size")
    public ResponseEntity<Map<String, Object>> updateTickSize(
            @RequestHeader(value = TOKEN_HEADER, required = false) String token,
            @PathVariable String instrumentId,
            @RequestBody TickSizeRequest request) {
        checkToken(token);
        BigDecimal tickSize;
        try {
            tickSize = new BigDecimal(request == null ? null : request.tickSize());
        } catch (RuntimeException ex) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "tickSize must be a decimal");
        }
        if (tickSize.signum() <= 0) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "tickSize must be > 0");
        }
        Instrument instrument = instrumentRepository
                .findByInstrumentId(instrumentId)
                .orElseThrow(() -> new ApiException(
                        ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Instrument not found"));
        instrument.setTickSize(tickSize);
        instrument.setUpdatedAt(Instant.now());
        instrumentRepository.save(instrument);
        return ResponseEntity.ok(Map.of(
                "instrumentId", instrument.getInstrumentId(),
                "tickSize", tickSize.stripTrailingZeros().toPlainString()));
    }

    private void checkToken(String token) {
        if (internalToken == null || internalToken.isBlank()) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "内部标的数据回填未启用");
        }
        if (token == null || token.isBlank() || !MessageDigest.isEqual(
                internalToken.getBytes(StandardCharsets.UTF_8),
                token.getBytes(StandardCharsets.UTF_8))) {
            throw new ApiException(ErrorCode.UNAUTHORIZED, HttpStatus.UNAUTHORIZED, "内部令牌缺失或不匹配");
        }
    }
}
