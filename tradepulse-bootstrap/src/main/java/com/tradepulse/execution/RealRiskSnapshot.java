package com.tradepulse.execution;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;

/**
 * 真实风控基准（F-23）：只使用交易所只读数据（权益、可用保证金、持仓与挂单名义暴露）。
 * 与本地账户 cash / 静态 allocation 金额无关。
 */
public record RealRiskSnapshot(
        BigDecimal equity,
        BigDecimal available,
        BigDecimal totalPositionNotional,
        BigDecimal totalPendingNotional,
        Map<String, BigDecimal> usedByInstrument,
        List<ExchangePosition> positions,
        List<ExchangePendingOrder> pendingOrders) {

    /** 交易所持仓（按品种方向汇总前的逐行快照；contracts 为张数绝对值）。 */
    public record ExchangePosition(
            String instId,
            String posSide,
            BigDecimal contracts,
            BigDecimal notional) {
    }

    /** 交易所未成交订单（仅保留归属校验与暴露计算所需字段）。 */
    public record ExchangePendingOrder(
            String instId,
            String clOrdId,
            BigDecimal notional) {
    }
}
