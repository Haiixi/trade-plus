package com.tradepulse.position.dto.request;

/** 调整策略资金桶：金额 / 风险 / 上限 / 状态（均可选）。 */
public record UpdateStrategyAllocationRequest(
        String allocatedAmount,
        String riskPct,
        String maxPositionNotional,
        String status) {
}