package com.tradepulse.position.dto.request;

import jakarta.validation.constraints.NotBlank;

/** 创建策略资金桶（strategy-capital-allocation-design §3）。 */
public record CreateStrategyAllocationRequest(
        @NotBlank String accountPublicId,
        @NotBlank String strategyPublicId,
        @NotBlank String allocatedAmount,
        String riskPct,
        String maxPositionNotional) {
}