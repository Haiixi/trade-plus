package com.tradepulse.marketdata.indicator;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Map;

public record BollPoint(Instant openTime, Map<String, BigDecimal> values) {}
