package com.tradepulse.trade.dto.response;

import java.util.List;

/** 交易列表（需求 §5.7）：过滤后未归档集合的顶部汇总 + 分页条目。 */
public record TradeTaskListResponse(
        List<TradeTaskView> items,
        int page,
        int size,
        long total,
        Summary summary) {

    /** 顶部汇总：按过滤后的未归档集合统计。 */
    public record Summary(long total, long running, long paused, long shadow, long off, long todayOrders) {
    }
}
