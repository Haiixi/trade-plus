package com.tradepulse.paper.dto.request;

import jakarta.validation.constraints.NotBlank;

/**
 * 下单请求（模拟盘做空与杠杆，需求 A12）。
 *
 * <p>末尾三个字段可选：{@code direction}（LONG / SHORT）、{@code positionEffect}
 * （OPEN / CLOSE）、{@code leverage}（1..10 的整数）。旧调用方不传时由 Java 层按
 * 「买入=开多、卖出=平多」推断后再落库，行为与改动前一致。
 */
public record CreateOrderRequest(
        @NotBlank String accountPublicId,
        @NotBlank String instrumentId,
        @NotBlank String side,
        @NotBlank String quantity,
        String price,
        String orderType,
        String limitPrice,
        String clientOrderId,
        String mode,
        String connectionPublicId,
        /** 持仓方向 LONG / SHORT；缺省按买卖方向推断。 */
        String direction,
        /** 开平 OPEN / CLOSE；缺省按买卖方向推断。 */
        String positionEffect,
        /** 杠杆 1..10；缺省 1。 */
        Integer leverage) {

    /** 兼容构造：旧调用方（AgentToolService 等）10 个参数，行为不变。 */
    public CreateOrderRequest(
            String accountPublicId,
            String instrumentId,
            String side,
            String quantity,
            String price,
            String orderType,
            String limitPrice,
            String clientOrderId,
            String mode,
            String connectionPublicId) {
        this(
                accountPublicId,
                instrumentId,
                side,
                quantity,
                price,
                orderType,
                limitPrice,
                clientOrderId,
                mode,
                connectionPublicId,
                null,
                null,
                null);
    }
}
