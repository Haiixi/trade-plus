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
        Instant updatedAt,
        /** B41：信号数、跳过数、拒单数/率、平均 R、期望值、总 R、利润因子。 */
        int signalCount,
        int skippedSignals,
        int rejectionCount,
        String rejectionRate,
        String averageR,
        String expectancy,
        String totalR,
        String profitFactor,
        List<String> closedPnls) {}
