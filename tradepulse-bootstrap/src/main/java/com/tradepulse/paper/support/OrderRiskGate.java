package com.tradepulse.paper.support;

/**
 * 下单风控评估端口：直接下单路径据此受限额矩阵约束（实现由 position 包提供）。
 *
 * <p>paper 包只依赖本接口，避免 paper ↔ position 的 Bean 循环依赖；
 * 与 {@code POST /api/v1/risk/precheck} 共用同一套检查实现，阈值与公式不在此处出现。
 */
public interface OrderRiskGate {

    /** 减仓单直接放行（checks 为空）；开仓单跑完整限额矩阵。 */
    OrderRiskEvaluation evaluate(OrderRiskEvaluationRequest request);
}
