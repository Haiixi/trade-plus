package com.tradepulse.backtest.dto.response;

import java.time.Instant;
import java.util.List;

public record BacktestResultResponse(
        String equity,
        String pnl,
        String maxDrawdown,
        int tradeCount,
        int winCount,
        int closedTrades,
        /** winCount / closedTrades，无平仓交易时为 null。 */
        String winRate,
        List<String> gaps,
        Instant updatedAt) {}
