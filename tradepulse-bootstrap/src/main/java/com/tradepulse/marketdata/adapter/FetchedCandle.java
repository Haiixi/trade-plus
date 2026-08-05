package com.tradepulse.marketdata.adapter;

import java.math.BigDecimal;
import java.time.Instant;

public record FetchedCandle(
        Instant openTime,
        BigDecimal open,
        BigDecimal high,
        BigDecimal low,
        BigDecimal close,
        BigDecimal volume) {}
