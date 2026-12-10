package com.tradepulse.trade.dto.request;

import java.util.Map;

/**
 * 开启交易（需求 §5.4 / §5.5）：实盘账户 + 自动执行时要求勾选风险声明
 * （acknowledgedRisk=true），否则校验失败项里返回 RISK_ACK_REQUIRED。
 */
public record EnableTradeTaskRequest(Boolean acknowledgedRisk) {

    public static EnableTradeTaskRequest from(Map<String, Object> body) {
        if (body == null) {
            return new EnableTradeTaskRequest(null);
        }
        Object raw = body.get("acknowledgedRisk");
        return new EnableTradeTaskRequest(raw instanceof Boolean b ? b : null);
    }
}
