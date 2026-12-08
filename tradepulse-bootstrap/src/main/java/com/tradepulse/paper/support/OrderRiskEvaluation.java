package com.tradepulse.paper.support;

import java.util.List;
import java.util.Map;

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

    /**
     * 检查码 → 中文名（需求 §16.0：被拒消息不出现英文检查码）。覆盖
     * {@code OrderRiskEvaluator} / {@code RiskBreachDetector} / 策略额度阶梯实际产生的检查码；
     * 未知的码返回 null，消息只输出 detail。
     */
    private static final Map<String, String> CHECK_NAMES_ZH = Map.ofEntries(
            Map.entry("KILL_SWITCH", "熔断状态"),
            Map.entry("COOLDOWN", "冷静期"),
            Map.entry("RISK_LIMIT_BREACH", "单笔风险"),
            Map.entry("EXPOSURE_LIMIT", "单笔敞口"),
            Map.entry("INSTRUMENT_EXPOSURE_LIMIT", "标的敞口"),
            Map.entry("TOTAL_EXPOSURE_LIMIT", "总敞口"),
            Map.entry("POSITION_CAP", "分仓额度"),
            Map.entry("ORDERS_PER_DAY", "每日下单次数"),
            Map.entry("DAILY_LOSS_LIMIT", "日亏损上限"),
            Map.entry("DRAWDOWN_LIMIT", "最大回撤上限"),
            Map.entry("CONSECUTIVE_LOSSES", "连亏上限"),
            Map.entry("LIQUIDITY_GATE", "流动性闸门"),
            Map.entry("LADDER_LIVE_GATE", "策略额度闸门"),
            Map.entry("LADDER_NOTIONAL", "策略单笔名义限额"),
            Map.entry("LADDER_ORDERS_PER_DAY", "策略每日下单次数"),
            Map.entry("LADDER_EXPOSURE", "策略敞口限额"),
            Map.entry("LADDER_DAILY_LOSS", "策略日亏损限额"),
              Map.entry("RR_MIN", "盈亏比"),
              Map.entry("RISK_TIER_MATCH", "风险等级匹配"),
              Map.entry("LIQ_BUFFER", "强平缓冲"),
              Map.entry("MARGIN_CAP", "保证金占用"),
              Map.entry("CASH_SUFFICIENT", "可用现金"),
              Map.entry("STOP_DISTANCE_DEVIATION", "止损距离偏差"),
              Map.entry("ZONE_TOO_NARROW", "区域过窄"),
              Map.entry("ZONE_TOO_WIDE", "区域过宽"));

    /** 检查码的中文名；未知码返回 null（调用方只输出 detail，不输出码）。 */
    public static String checkNameZh(String code) {
        if (code == null) {
            return null;
        }
        return CHECK_NAMES_ZH.get(code.trim());
    }

    /**
     * 失败项的对外文案：「中文名 + 空格 + detail」；未知检查码只输出 detail（需求 §16.0）。
     * 部分检查的 detail 本身已以同义中文名开头（如「单笔敞口 / 总敞口 / 连亏」），
     * 此时不再重复前缀，避免出现「单笔敞口 单笔敞口 …」。
     */
    private static String display(Check check) {
        String nameZh = checkNameZh(check.code());
        if (nameZh == null || check.detail().startsWith(nameZh)) {
            return check.detail();
        }
        return nameZh + " " + check.detail();
    }

    /** 被拒时的对外消息：每个失败项「中文名 + detail」，用「; 」连接（与计划自动执行一致）。 */
    public String blockedMessage() {
        return checks.stream()
                .filter(check -> !check.pass() && check.blocking())
                .map(OrderRiskEvaluation::display)
                .reduce((a, b) -> a + "; " + b)
                .orElse("风控校验未通过");
    }
}
