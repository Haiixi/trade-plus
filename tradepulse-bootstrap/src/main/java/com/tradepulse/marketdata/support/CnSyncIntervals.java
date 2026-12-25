package com.tradepulse.marketdata.support;

import java.util.Set;

import org.springframework.http.HttpStatus;

import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

/** A-share on-demand sync intervals (Sina K-line scales). */
public final class CnSyncIntervals {

    public static final Set<String> SYNC_SUPPORTED = Set.of("5m", "15m", "1h");

    private CnSyncIntervals() {}

    public static String requireSyncSupported(String interval) {
        if (interval == null || !SYNC_SUPPORTED.contains(interval)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "interval must be one of 5m, 15m, 1h for CN sync")
                    .withMessageZh("A股同步的 interval 仅支持 5m、15m、1h");
        }
        return interval;
    }

    /** Sina {@code scale} minutes: 5 / 15 / 60. */
    public static String toSinaScale(String interval) {
        return switch (requireSyncSupported(interval)) {
            case "5m" -> "5";
            case "15m" -> "15";
            case "1h" -> "60";
            default -> throw new IllegalStateException("unreachable");
        };
    }
}
