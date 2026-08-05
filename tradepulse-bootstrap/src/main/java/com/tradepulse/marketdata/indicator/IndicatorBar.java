package com.tradepulse.marketdata.indicator;

import java.math.BigDecimal;
import java.time.Instant;

/** OHLC bar for pure indicator calculators (no Spring / JPA). */
public record IndicatorBar(
        Instant openTime, BigDecimal open, BigDecimal high, BigDecimal low, BigDecimal close) {}
