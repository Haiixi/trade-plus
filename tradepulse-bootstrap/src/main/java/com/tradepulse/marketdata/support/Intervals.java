package com.tradepulse.marketdata.support;

import java.util.Set;

import org.springframework.http.HttpStatus;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

public final class Intervals {

    public static final Set<String> SUPPORTED =
            Set.of("1m", "5m", "15m", "1h", "4h", "1d", "1w", "1M", "1y");

    private Intervals() {}

    public static String requireSupported(String interval) {
        if (interval == null || !SUPPORTED.contains(interval)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "interval must be one of 1m, 5m, 15m, 1h, 4h, 1d, 1w, 1M, 1y")
                    .withMessageZh("interval 仅支持 1m、5m、15m、1h、4h、1d、1w、1M、1y");
        }
        return interval;
    }
}
