package com.tradepulse.paper.support;

import java.util.List;

/**
 * 下单风控评估结果：precheck / 直接下单 / 内部评估接口共用的结构化结论。
 *
 * <p>字段名即内部评估接口（/internal/v1/risk/evaluate）的响应契约，逐字一致；
 * 数值均为字符串，riskPct 在未提供止损时为 null，减仓单指标可为 null。
 */
public record OrderRiskEvaluation(
        boolean allowed,
        boolean reducing,
        String riskTier,
        String equity,
        String notional,
        String margin,
        String marginUsagePct,
        String exposureMultiple,
        String riskPct,
        List<Check> checks,
        List<String> suggestions) {

    public record Check(String code, boolean pass, boolean blocking, String detail) {
    }

    /** 被拒时的对外消息：每个失败项 {@code code + " " + detail}，用「; 」连接（与计划自动执行一致）。 */
    public String blockedMessage() {
        return checks.stream()
                .filter(check -> !check.pass() && check.blocking())
                .map(check -> check.code() + " " + check.detail())
                .reduce((a, b) -> a + "; " + b)
                .orElse("风控校验未通过");
    }
}
