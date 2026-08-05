package com.tradepulse.marketdata.dto.response;

import java.time.Instant;
import java.util.List;

public record CandleListResponse(List<CandleResponse> items, String source, Instant asOf) {}
