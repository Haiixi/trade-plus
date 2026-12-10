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
        SignalLink signal) {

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
                link);
    }
}
