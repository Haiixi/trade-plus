package com.tradepulse.marketdata.dto.response;

import java.time.Instant;

public record RecomputeJobResponse(
        String jobId,
        String status,
        int progressDone,
        int progressTotal,
        String errorMessage,
        Instant createdAt,
        Instant startedAt,
        Instant finishedAt
) {}
