package com.tradepulse.position.dto.request;

/** 保存仓位计划（计算并落库为 DRAFT）。 */
public record SavePlanRequest(CalculatePositionPlanRequest plan, String note) {
}
