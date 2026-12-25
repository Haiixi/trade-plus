package com.tradepulse.trade.dto.response;

import java.util.List;

/** 新建交易表单选项：周期档、每日自动下单默认上限、实盘自动交易是否就绪（影子运行标识）。 */
public record TradeTaskOptionsResponse(
        List<String> intervals,
        int defaultMaxAutoOrdersPerDay,
        boolean liveTradingReady) {
}
