package com.tradepulse.paper.support;

/**
 * 下单风控评估请求（paper → position 的端口入参）。
 *
 * <p>qty / price / stop 为十进制字符串，由 position 侧统一解析与校验，避免解析口径出现第二份。
 * source 取值见常量：PLAN（计划执行）、DIRECT（直接下单）、SIGNAL（信号链路，不写快照）。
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
        String source) {

    public static final String SOURCE_PLAN = "PLAN";
    public static final String SOURCE_DIRECT = "DIRECT";
    public static final String SOURCE_SIGNAL = "SIGNAL";
}
