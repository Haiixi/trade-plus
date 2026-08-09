package com.tradepulse.backtest.dto.response;

import java.time.Instant;

public record EquityPointResponse(Instant ts, String equity) {}
