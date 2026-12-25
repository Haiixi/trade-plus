package com.tradepulse.trade.dto.response;

import java.util.List;

/** 明细页签与日志的通用分页结构（需求 §5.8）：{items, page, size, total}。 */
public record TradeTaskDetailPageResponse(List<?> items, int page, int size, long total) {
}
