package com.tradepulse.marketdata.support;

import org.springframework.http.HttpStatus;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

public final class CryptoSyncIntervals {

    private CryptoSyncIntervals() {}

    /**
     * Crypto REST sync supports 1d, 1w, and 1M only. Interval 1y is rejected because exchanges
     * do not expose a native 1y kline; aggregating 12 monthly bars is out of P1 sync scope.
     */
    public static String requireSyncSupported(String interval) {
        Intervals.requireSupported(interval);
        if ("1y".equals(interval)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "interval 1y is not supported for crypto sync; use 1d, 1w, or 1M");
        }
        return interval;
    }

    public static String toBinanceInterval(String interval) {
        return switch (interval) {
            case "1d" -> "1d";
            case "1w" -> "1w";
            case "1M" -> "1M";
            default ->
                    throw new ApiException(
                            ErrorCode.VALIDATION_ERROR,
                            HttpStatus.BAD_REQUEST,
                            "interval must be one of 1d, 1w, 1M for crypto sync");
        };
    }

    public static String toOkxBar(String interval) {
        return switch (interval) {
            case "1d" -> "1D";
            case "1w" -> "1W";
            case "1M" -> "1M";
            default ->
                    throw new ApiException(
                            ErrorCode.VALIDATION_ERROR,
                            HttpStatus.BAD_REQUEST,
                            "interval must be one of 1d, 1w, 1M for crypto sync");
        };
    }
}
