package com.tradepulse.marketdata.dto.response;

import java.time.Instant;
import java.util.Map;

public record IndicatorsResponse(
        String instrumentId,
        String interval,
        Instant asOf,
        Map<String, IndicatorSeriesResponse> series) {}
