package com.tradepulse.paper.dto.response;

import java.time.Instant;

/**
 * 持仓响应（需求 §16.4 下单后实时持仓：字段只增不改）。
 *
 * <p>{@code markPriceSource}：CANDLE（K 线现价）/ AVG_PRICE（取不到现价时回退均价）。
 * {@code source}：FILLS（由成交累积）/ LEGACY（历史或导入数据，无成交记录）。
 */
public record PositionResponse(
        String instrumentId,
        String quantity,
        String avgPrice,
        String instrumentName,
        String side,
        String markPrice,
        String markPriceSource,
        String marketValue,
        String unrealizedPnl,
        String unrealizedPnlPct,
        String currency,
        String stopPrice,
        String targetPrice,
        long sourceFillCount,
        Instant firstFillAt,
        Instant lastFillAt,
        String source) {}
