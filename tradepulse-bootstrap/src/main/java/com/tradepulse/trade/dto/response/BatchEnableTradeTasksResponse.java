package com.tradepulse.trade.dto.response;

import java.util.List;

/**
 * 批量开启结果（需求 §5.4 / T10）：逐条执行，失败的交易保持原状态并返回逐项校验原因。
 */
public record BatchEnableTradeTasksResponse(
        int requested,
        int enabled,
        List<Item> failed) {

    /** 单条失败：复用单个开启的 failure 结构，前端可直接展示 messageZh / hintZh。 */
    public record Item(String publicId, List<EnableTradeTaskResponse.Failure> failures) {
    }
}
