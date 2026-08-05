package com.tradepulse.marketdata.dto.response;

import java.util.List;

public record IndicatorSeriesResponse(String paramsHash, List<IndicatorPointResponse> points) {}
