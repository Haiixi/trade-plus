package com.tradepulse.position.domain;

import java.math.BigDecimal;

/**
 * 开仓 / 减仓判定（设计 §6）：熔断闸门与风控评估共用的唯一实现，不得另写第二份。
 *
 * <p>BUY 一律视为开仓；SELL 在数量不超过该账户该标的当前持有量时视为减仓，否则视为开仓。
 */
public final class OrderDirection {

    private OrderDirection() {
    }

    /**
     * 减仓判定：SELL 且数量 ≤ 持有量。
     *
     * @param side          BUY / SELL
     * @param quantity      本单数量
     * @param heldQuantity  该账户该标的当前持有量（无持仓按 0 计）
     */
    public static boolean reducing(String side, BigDecimal quantity, BigDecimal heldQuantity) {
        if (!"SELL".equals(side)) {
            return false;
        }
        return quantity != null && quantity.compareTo(heldQuantity) <= 0;
    }
}
