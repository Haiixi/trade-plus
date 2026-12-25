package com.tradepulse.paper.dto.response;

import java.util.UUID;

/**
 * 模拟盘战绩：基于 FILLED 订单 FIFO 配对（多头 BUY 开仓 / SELL 平仓，空头相反）。
 * 每笔产生平仓的成交计一笔，已实现盈亏为正记胜。
 */
public record AccountStatsResponse(
        UUID accountPublicId,
        /** winCount / closedTrades；无平仓交易时为 null。 */
        String winRate,
        int winCount,
        int closedTrades,
        String realizedPnl) {}
