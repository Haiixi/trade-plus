package com.tradepulse.backtest.dto.response;

import java.time.Instant;
import java.util.List;

public record BacktestResultResponse(
        String equity,
        String pnl,
        String maxDrawdown,
        int tradeCount,
        List<String> gaps,
        Instant updatedAt) {}
