package com.tradepulse.paper.support;

/**
 * 下单风控评估请求（paper → position 的端口入参）。
 *
 * <p>qty / price / stop 为十进制字符串，由 position 侧统一解析与校验，避免解析口径出现第二份。
 * source 取值见常量：PLAN（计划执行）、DIRECT（直接下单）、SIGNAL（信号链路，不写快照）。
 *
 * <p>strategyId / mode 为可选信号上下文（Python 执行引擎与内部评估接口传入）：
 * 仅 source = SIGNAL 且 mode = LIVE 时参与策略额度阶梯校验（需求 §6.2），
 * 直接下单 / 计划单 / precheck / PAPER 信号不做阶梯检查、不写阶梯状态。
 * positionEffect / direction（需求 A12）为可选开平与方向：显式 CLOSE 按减仓放行，
 * 显式 OPEN 按开仓跑完整检查；均为 null 时保持旧式「SELL ≤ 持有量即减仓」规则。
 *
 * <p>保留现有三个兼容构造（8 / 9 / 11 分量），避免大面积改调用方与测试。
 */
public record OrderRiskEvaluationRequest(
        Long accountId,
        String instrumentId,
        String side,
        String qty,
        String price,
        String stop,
        Integer leverage,
        String period,
        String source,
        Long strategyId,
        String mode,
        Long allocationId,
        String positionEffect,
        String direction) {

    public static final String SOURCE_PLAN = "PLAN";
    public static final String SOURCE_DIRECT = "DIRECT";
    public static final String SOURCE_SIGNAL = "SIGNAL";

    public static final String MODE_PAPER = "PAPER";
    public static final String MODE_LIVE = "LIVE";

    /** 兼容构造：无信号上下文（直接下单 / 计划单 / 既有测试）。 */
    public OrderRiskEvaluationRequest(
            Long accountId,
            String instrumentId,
            String side,
            String qty,
            String price,
            String stop,
            Integer leverage,
            String period,
            String source) {
        this(accountId, instrumentId, side, qty, price, stop, leverage, period, source,
                null, null, null, null, null);
    }

    /** 兼容构造：无信号上下文 + 资金桶（计划单）。 */
    public OrderRiskEvaluationRequest(
            Long accountId,
            String instrumentId,
            String side,
            String qty,
            String price,
            String stop,
            Integer leverage,
            String period,
            String source,
            Long allocationId) {
        this(accountId, instrumentId, side, qty, price, stop, leverage, period, source,
                null, null, allocationId, null, null);
    }

    /** 兼容构造：信号上下文（strategyId / mode），无资金桶。 */
    public OrderRiskEvaluationRequest(
            Long accountId,
            String instrumentId,
            String side,
            String qty,
            String price,
            String stop,
            Integer leverage,
            String period,
            String source,
            Long strategyId,
            String mode) {
        this(accountId, instrumentId, side, qty, price, stop, leverage, period, source,
                strategyId, mode, null, null, null);
    }

    /** 兼容构造：信号上下文 + 资金桶（内部评估接口）。 */
    public OrderRiskEvaluationRequest(
            Long accountId,
            String instrumentId,
            String side,
            String qty,
            String price,
            String stop,
            Integer leverage,
            String period,
            String source,
            Long strategyId,
            String mode,
            Long allocationId) {
        this(accountId, instrumentId, side, qty, price, stop, leverage, period, source,
                strategyId, mode, allocationId, null, null);
    }
}
