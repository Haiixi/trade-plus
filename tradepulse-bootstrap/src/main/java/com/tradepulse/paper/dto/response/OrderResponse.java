package com.tradepulse.paper.dto.response;

import java.time.Instant;
import java.util.UUID;

public record OrderResponse(
        UUID publicId,
        UUID accountPublicId,
        String instrumentId,
        String side,
        String quantity,
        String price,
        String orderType,
        String limitPrice,
        String status,
        String mode,
        boolean autoExecuted,
        String clientOrderId,
        String rejectReason,
        UUID strategyPublicId,
        Instant createdAt,
        Instant updatedAt,
        String venueOrderId,
        UUID connectionPublicId,
        /** 订单关联信号（交易明细订单页签）；手工单 / 无计划来源为 null。 */
        SignalLink signal,
        /** 持仓方向 LONG / SHORT（需求 A12）。 */
        String direction,
        /** 开平 OPEN / CLOSE；旧订单为 null。 */
        String positionEffect,
        /** 杠杆 1..10。 */
        Integer leverage,
        /** 开仓成交占用的保证金（引擎写入）；未成交或平仓单为 null。 */
        String margin,
        /** 订单来源 MANUAL / PLAN / LIQUIDATION。 */
        String orderSource) {

    /** 订单来源信号的轻量引用，避免把整条信号 payload 带进订单响应。 */
    public record SignalLink(
            Long id,
            String side,
            String strength,
            Instant barTime,
            Instant createdAt) {
    }

    /** 附上关联信号后的副本（共享 record，保持不可变）。 */
    public OrderResponse withSignal(SignalLink link) {
        return new OrderResponse(
                publicId,
                accountPublicId,
                instrumentId,
                side,
                quantity,
                price,
                orderType,
                limitPrice,
                status,
                mode,
                autoExecuted,
                clientOrderId,
                rejectReason,
                strategyPublicId,
                createdAt,
                updatedAt,
                venueOrderId,
                connectionPublicId,
                link,
                direction,
                positionEffect,
                leverage,
                margin,
                orderSource);
    }
}
