package com.tradepulse.backtest.dto.request;

import java.time.Instant;

import jakarta.validation.constraints.NotNull;

public record CreateBacktestRequest(
        @NotNull String strategyPublicId,
        @NotNull Instant startTime,
        @NotNull Instant endTime,
        String initialCash,
        Boolean allowGaps,
        Boolean followLive,
        String instrumentId,
        String interval,
        String subscriptionPublicId) {}
