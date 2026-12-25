package com.tradepulse.marketdata.support;

import java.util.Set;

import org.springframework.http.HttpStatus;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

public final class CryptoSyncIntervals {

    /**
     * Crypto REST sync covers the intraday periods the SWAP analysis page exposes plus the daily
     * ones. Interval 1y stays rejected because exchanges do not expose a native 1y kline;
     * aggregating 12 monthly bars is out of P1 sync scope.
     */
    public static final Set<String> SYNC_SUPPORTED = Set.of("1m", "5m", "15m", "1h", "4h", "1d", "1w", "1M");

    private CryptoSyncIntervals() {}

    public static String requireSyncSupported(String interval) {
        Intervals.requireSupported(interval);
        if ("1y".equals(interval)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "interval 1y is not supported for crypto sync; use 5m, 15m, 1h, 4h, 1d, 1w, or 1M")
                    .withMessageZh("加密货币同步不支持 interval 1y；请使用 5m、15m、1h、4h、1d、1w 或 1M");
        }
        return interval;
    }

    public static String toBinanceInterval(String interval) {
        requireSyncSupported(interval);
        return interval;
    }

    public static String toOkxBar(String interval) {
        return switch (requireSyncSupported(interval)) {
            case "1m" -> "1m";
            case "5m" -> "5m";
            case "15m" -> "15m";
            case "1h" -> "1H";
            case "4h" -> "4H";
            case "1d" -> "1D";
            case "1w" -> "1W";
            case "1M" -> "1M";
            default -> throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "interval must be one of 1m, 5m, 15m, 1h, 4h, 1d, 1w, 1M for crypto sync")
                    .withMessageZh("加密货币同步的 interval 仅支持 1m、5m、15m、1h、4h、1d、1w、1M");
        };
    }
}
