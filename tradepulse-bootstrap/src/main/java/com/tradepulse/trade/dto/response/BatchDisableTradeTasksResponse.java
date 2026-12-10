package com.tradepulse.trade.dto.response;

import java.util.List;

/**
 * 批量关闭结果（需求 §5.4 / T10）：逐条执行、失败互不影响；前端按
 * {@code disabled} / {@code failed} 提示部分成功。
 */
public record BatchDisableTradeTasksResponse(
        int requested,
        int disabled,
        List<Failure> failed) {

    /** 单条失败原因（messageZh 可直接展示）。 */
    public record Failure(String publicId, String messageZh) {
    }
}
