package com.tradepulse.position.dto.request;

/**
 * 内部风控评估请求（Python 执行引擎 → /internal/v1/risk/evaluate）。
 *
 * <p>accountId 是 accounts.id（数字）；side 取 BUY / SELL；qty / price / stop 是十进制字符串；
 * leverage 是 1–10 的整数或 null；period 是枚举名或 null；source 取 SIGNAL / DIRECT / PLAN，
 * 缺省 DIRECT。userId 由账户解析得到，调用方不传。
 *
 * <p>可选扩展字段：clientOrderId（信号订单幂等键，用于被拦告警的节流 eventKey）、
 * interval（信号周期，随告警 payload 下发，用于渲染快照图）；strategyId 与 mode
 * 本批原样接受、暂不参与评估（给后续的额度阶梯用）。
 */
public record InternalRiskEvaluateRequest(
        Long accountId,
        String instrumentId,
        String side,
        String qty,
        String price,
        String stop,
        Integer leverage,
        String period,
        String source,
        String clientOrderId,
        Long strategyId,
        String mode,
        String interval) {
}
