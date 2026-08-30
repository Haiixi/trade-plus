package com.tradepulse.marketdata.dto.response;

import java.util.List;

public record CnTrendResponse(
        String instrumentId,
        String source,
        String preClose,
        String asOf,
        List<CnTrendPointResponse> points) {}
