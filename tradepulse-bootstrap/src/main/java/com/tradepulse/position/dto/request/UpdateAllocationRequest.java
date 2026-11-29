package com.tradepulse.position.dto.request;

/** 更新分仓配置（设计 API §2）。比例之和必须 100，底仓 ≥50、卫星 ≤40。 */
public record UpdateAllocationRequest(
        String corePct,
        String satellitePct,
        String reservePct,
        Integer leverage,
        String riskTier) {
}
