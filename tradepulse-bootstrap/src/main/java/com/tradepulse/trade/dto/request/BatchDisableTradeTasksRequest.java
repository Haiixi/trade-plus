package com.tradepulse.trade.dto.request;

import java.util.List;

/**
 * 批量关闭交易（需求 §5.4 / T10）：{@code publicIds} 为本人的交易 publicId；
 * {@code closePositions} 为 true 时对模拟账户同时平仓（与单个关闭一致）。
 */
public record BatchDisableTradeTasksRequest(List<String> publicIds, Boolean closePositions) {

    public boolean closePositionsOrDefault() {
        return Boolean.TRUE.equals(closePositions);
    }
}
