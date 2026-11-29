package com.tradepulse.position.dto.request;

/** 加仓检查请求（设计 §5.3 金字塔规则）。 */
public record PyramidCheckRequest(
        String accountPublicId,
        String equity,
        String side,
        String initialEntry,
        String initialStop,
        String currentPrice,
        String positionQty,
        String lastAddQty,
        Integer additionsCount,
        String addQty,
        String addEntry,
        String stopAfter,
        String riskLevel,
        Integer leverage) {
}
