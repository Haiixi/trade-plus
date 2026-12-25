package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.util.List;

import com.tradepulse.paper.domain.Position;

/**
 * 开仓 / 减仓判定（设计 §6）：熔断闸门与风控评估共用的唯一实现，不得另写第二份。
 *
 * <p>显式开平标记优先：{@code CLOSE} 一律减仓、{@code OPEN} 一律开仓（需求 A12）。
 * 旧式请求（不传 {@code positionEffect}）保持旧规则：SELL 在数量不超过该账户该标的
 * 当前多头持有量（所有资金桶之和）时视为减仓，否则视为开仓。
 */
public final class OrderDirection {

    private OrderDirection() {
    }

    /**
     * 减仓判定（带开平标记）：显式 CLOSE 放行、显式 OPEN 拦截，标记为空时退回旧规则。
     *
     * @param side           BUY / SELL
     * @param positionEffect OPEN / CLOSE；null = 旧式请求
     * @param quantity       本单数量
     * @param heldQuantity   该账户该标的当前多头持有量（所有资金桶之和，无持仓按 0 计）
     */
    public static boolean reducing(
            String side, String positionEffect, BigDecimal quantity, BigDecimal heldQuantity) {
        if (positionEffect != null && !positionEffect.isBlank()) {
            return "CLOSE".equalsIgnoreCase(positionEffect.trim());
        }
        return reducing(side, quantity, heldQuantity);
    }

    /**
     * 旧式减仓判定：SELL 且数量 ≤ 持有量。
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

    /** 该账户该标的的多头持有量合计（所有资金桶，数量恒为正）。 */
    public static BigDecimal heldLongQuantity(List<Position> positions) {
        BigDecimal held = BigDecimal.ZERO;
        if (positions == null) {
            return held;
        }
        for (Position position : positions) {
            if (position.getQuantity() == null || position.getQuantity().signum() <= 0) {
                continue;
            }
            String direction = position.getDirection();
            if (direction == null || direction.isBlank() || "LONG".equalsIgnoreCase(direction.trim())) {
                held = held.add(position.getQuantity());
            }
        }
        return held;
    }
}
