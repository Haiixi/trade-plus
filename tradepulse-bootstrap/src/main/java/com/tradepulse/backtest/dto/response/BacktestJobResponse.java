package com.tradepulse.backtest.dto.response;

import java.time.Instant;
import java.util.UUID;

public record BacktestJobResponse(
        UUID publicId,
        UUID strategyPublicId,
        String instrumentId,
        String interval,
        Instant startTime,
        Instant endTime,
        String initialCash,
        boolean allowGaps,
        boolean followLive,
        String status,
        String paramsHash,
        Instant dataAsOf,
        Integer barCount,
        String errorMessage,
        Instant createdAt,
        Instant updatedAt) {}
