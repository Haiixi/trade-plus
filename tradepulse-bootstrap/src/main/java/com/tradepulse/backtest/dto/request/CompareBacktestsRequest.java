package com.tradepulse.backtest.dto.request;

import java.time.Instant;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

/**
 * B42 三组对照：同一标的/周期/区间，分别跑纯趋势、纯 SMC、趋势+SMC 三个平台基线。
 */
public record CompareBacktestsRequest(
        @NotBlank String instrumentId,
        @NotBlank String interval,
        @NotNull Instant startTime,
        @NotNull Instant endTime,
        String initialCash,
        Boolean allowGaps) {
}
