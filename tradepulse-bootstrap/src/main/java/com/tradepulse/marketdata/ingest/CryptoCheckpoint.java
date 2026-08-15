package com.tradepulse.marketdata.ingest;

import java.time.Instant;

public record CryptoCheckpoint(
        String symbol,
        String instrumentId,
        String interval,
        Instant latestOpenTime,
        int missingBarsIn72h,
        long lagSeconds
) {}
