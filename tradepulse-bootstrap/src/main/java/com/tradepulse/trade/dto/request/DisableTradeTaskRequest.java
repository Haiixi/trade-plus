package com.tradepulse.trade.dto.request;

/**
 * 关闭交易请求（需求 §5.4 T10）：{@code closePositions} 为 true 时，关闭后同时平掉该交易的模拟持仓。
 * 缺省 false，保持原有「只停自动交易、不动持仓」的行为。
 */
public record DisableTradeTaskRequest(boolean closePositions) {

    public static DisableTradeTaskRequest of(Boolean raw) {
        return new DisableTradeTaskRequest(Boolean.TRUE.equals(raw));
    }
}
