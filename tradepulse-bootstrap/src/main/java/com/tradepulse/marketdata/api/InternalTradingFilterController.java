package com.tradepulse.marketdata.api;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Map;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import com.tradepulse.marketdata.service.InstrumentTradingFilterService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 内部交易规则刷新（B14/A08）：运维在行情同步后手动触发 Binance/OKX 规则刷新，
 * 同步回填 minQty/qtyStep/minNotional 与 instruments.tick_size。
 */
@RestController
@RequiredArgsConstructor
public class InternalTradingFilterController {

    public static final String TOKEN_HEADER = "X-Internal-Token";

    private final InstrumentTradingFilterService filterService;

    @Value("${tradepulse.internal-token:}")
    private String internalToken;

    @PostMapping("/internal/v1/marketdata/trading-filters/refresh")
    public ResponseEntity<Map<String, Object>> refresh(
            @RequestHeader(value = TOKEN_HEADER, required = false) String token,
            @RequestParam(defaultValue = "BINANCE") String venue) {
        if (internalToken == null || internalToken.isBlank()) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "交易规则刷新未启用");
        }
        if (token == null || token.isBlank() || !MessageDigest.isEqual(
                internalToken.getBytes(StandardCharsets.UTF_8),
                token.getBytes(StandardCharsets.UTF_8))) {
            throw new ApiException(ErrorCode.UNAUTHORIZED, HttpStatus.UNAUTHORIZED, "内部令牌缺失或不匹配");
        }
        int written = filterService.refreshVenue(venue);
        return ResponseEntity.ok(Map.of("venue", venue.toUpperCase(), "written", written));
    }
}
