package com.tradepulse.trade.dto.response;

import java.util.List;

/** 交易列表（需求 §5.7）：过滤后未归档集合的顶部汇总 + 分页条目。 */
public record TradeTaskListResponse(
        List<TradeTaskView> items,
        int page,
        int size,
        long total,
        Summary summary) {

    /**
     * 顶部汇总（需求 §5.7，按过滤后的集合统计）。
     *
     * <p>盈亏字段为过滤后交易的合计：{@code totalPnl = realizedPnl + unrealizedPnl}；
     * {@code todayPnl} 只统计今日已平仓盈亏（影子单取 closedAt、实盘/模拟取 FIFO 平仓时间），
     * {@code winRate} 为 winCount / closedTrades 的比值，没有平仓时为 null。
     */
    public record Summary(
            long total,
            long running,
            long paused,
            long shadow,
            long off,
            long todayOrders,
            String realizedPnl,
            String unrealizedPnl,
            String totalPnl,
            String todayPnl,
            String fees,
            int closedTrades,
            int winCount,
            String winRate) {
    }
}
