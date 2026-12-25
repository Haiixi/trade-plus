package com.tradepulse.trade.dto.request;

import java.util.List;
import java.util.Map;

/**
 * 批量开启交易（需求 §5.4 / T10）：{@code acknowledgedRisk} 与单个开启一致，
 * 实盘 + 自动执行时必须为 true。
 */
public record BatchEnableTradeTasksRequest(List<String> publicIds, Boolean acknowledgedRisk) {

    public static BatchEnableTradeTasksRequest from(Map<String, Object> body) {
        if (body == null) {
            return new BatchEnableTradeTasksRequest(null, null);
        }
        List<String> ids = body.get("publicIds") instanceof List<?> list
                ? list.stream()
                        .filter(String.class::isInstance)
                        .map(String.class::cast)
                        .toList()
                : null;
        Object ack = body.get("acknowledgedRisk");
        return new BatchEnableTradeTasksRequest(ids, ack instanceof Boolean b ? b : null);
    }

    public boolean acknowledgedRiskOrDefault() {
        return Boolean.TRUE.equals(acknowledgedRisk);
    }
}
