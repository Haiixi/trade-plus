package com.tradepulse.marketdata.ingest;

import java.time.Instant;

public record BinanceFuturesCheckpoint(
        String symbol, String instrumentId, String interval, Instant latestOpenTime
) {}
