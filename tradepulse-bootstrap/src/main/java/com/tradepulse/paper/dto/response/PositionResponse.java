package com.tradepulse.paper.dto.response;

import java.time.Instant;

/**
 * 持仓响应（需求 §16.4 下单后实时持仓：字段只增不改）。
 *
 * <p>{@code markPriceSource}：CANDLE（K 线现价）/ AVG_PRICE（取不到现价时回退均价）。
 * {@code source}：FILLS（由成交累积）/ LEGACY（历史或导入数据，无成交记录）。
 *
 * <p>需求 A12 末尾追加：杠杆、保证金、强平价、按保证金计算的收益率、资金桶 publicId。
 *
 * <p>V66 D3 末尾追加：持仓行 id（人工平仓 / 强删消歧用）与归属交易 publicId / 名称
 * （无归属的存量行或旧订单形成的行两者为 null）。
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
        String allocationPublicId,
        /** 持仓行 id；人工平仓 / 强制删除消歧用。 */
        Long positionId,
        /** 归属交易 publicId；无归属（trade_task_id 为 NULL）为 null。 */
        String tradeTaskPublicId,
        /** 归属交易名称；无归属为 null。 */
        String tradeTaskName) {}
