package com.tradepulse.position.dto.request;

/**
 * 下单前预检请求（设计 API §5）。
 *
 * <p>period 为可选周期档，决定分仓层级：POSITION → 底仓（CORE），其余 → 卫星（SATELLITE）；未传按卫星。
 */
public record PrecheckRequest(
        String accountPublicId,
        String instrumentId,
        String side,
        String qty,
        String entry,
        String stop,
        Integer leverage,
        String riskLevel,
        String period,
        String allocationPublicId) {
}
