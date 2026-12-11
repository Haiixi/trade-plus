package com.tradepulse.paper.dto.response;

import java.time.Instant;

/**
 * 持仓响应（需求 §16.4 下单后实时持仓：字段只增不改）。
 *
 * <p>{@code markPriceSource}：CANDLE（K 线现价）/ AVG_PRICE（取不到现价时回退均价）。
 * {@code source}：FILLS（由成交累积）/ LEGACY（历史或导入数据，无成交记录）。
 *
 * <p>需求 A12 末尾追加：杠杆、保证金、强平价、按保证金计算的收益率、资金桶 publicId。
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
        String source,
        /** 持仓杠杆 1..10（需求 A12）；存量回填为 1。 */
        Integer leverage,
        /** 当前占用保证金（十进制字符串）。 */
        String margin,
        /** 强平价；1 倍多头为 null（不参与强平、不展示）。 */
        String liquidationPrice,
        /** 浮动盈亏 ÷ 有效保证金 × 100；有效保证金为 0 时为 null。 */
        String marginReturnPct,
        /** 资金桶 publicId；账户级持仓（无桶）为 null。 */
        String allocationPublicId) {}
