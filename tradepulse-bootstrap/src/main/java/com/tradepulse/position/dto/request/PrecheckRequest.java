package com.tradepulse.position.dto.request;

/** 下单前预检请求（设计 API §5）。 */
public record PrecheckRequest(
        String accountPublicId,
        String instrumentId,
        String side,
        String qty,
        String entry,
        String stop,
        Integer leverage,
        String riskLevel) {
}
