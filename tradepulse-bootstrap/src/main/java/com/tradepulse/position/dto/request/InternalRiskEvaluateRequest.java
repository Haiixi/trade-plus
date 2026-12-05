package com.tradepulse.position.dto.request;

/**
 * 内部风控评估请求（Python 执行引擎 → /internal/v1/risk/evaluate）。
 *
 * <p>accountId 是 accounts.id（数字）；side 取 BUY / SELL；qty / price / stop 是十进制字符串；
 * leverage 是 1–10 的整数或 null；period 是枚举名或 null；source 取 SIGNAL / DIRECT / PLAN，
 * 缺省 DIRECT。userId 由账户解析得到，调用方不传。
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
        String source) {
}
