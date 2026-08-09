package com.tradepulse.marketdata.ingest;

import java.math.BigDecimal;
import java.time.Instant;

public record BinanceFuturesCandleInput(
        String symbol,
        String interval,
        Instant openTime,
        BigDecimal open,
        BigDecimal high,
        BigDecimal low,
        BigDecimal close,
        BigDecimal volume,
        String transport
) {}
