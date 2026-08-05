package com.tradepulse.marketdata.dto.response;

import java.time.Instant;
import java.util.Map;

public record IndicatorPointResponse(Instant openTime, Map<String, String> values) {}
