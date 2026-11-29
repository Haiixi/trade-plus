package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.List;

/**
 * 仓位校验规则（设计 §6 校验规则全集）。
 *
 * <p>{@code blocking=true} 的失败会让 {@link Verdict#allowed()} 为 false；
 * 警告类（区域偏离、止损距离偏离、集中度/相关性）只提示，不拦截。
 */
public final class PositionChecks {

    private static final BigDecimal WARN_RATIO = new BigDecimal("0.8");

    private PositionChecks() {
    }

    public static Verdict evaluate(SizingInput input, ResolvedStop resolved, SizingResult result) {
        List<CheckResult> checks = new ArrayList<>();
        List<String> suggestions = new ArrayList<>();
        RiskTier tier = input.riskTier() == null ? RiskTier.MEDIUM : input.riskTier();
        Period period = input.period() == null ? Period.INTRADAY : input.period();
        BigDecimal leverage = BigDecimal.valueOf(input.leverage());

        // 1) 强平缓冲：硬拦截（爆仓风险）
        BigDecimal maxStopPct = PositionSizer.maxStopPct(leverage, input.maintenanceMarginRateOr());
        boolean liqOk = result.stopPct().compareTo(maxStopPct) < 0;
        checks.add(new CheckResult(
                "LIQ_BUFFER",
                liqOk,
                true,
                liqOk
                        ? "止损幅度 " + Decimals.pct(result.stopPct()) + "% < 强平缓冲 " + Decimals.pct(maxStopPct) + "%"
                        : "止损幅度 " + Decimals.pct(result.stopPct()) + "% 已超过强平缓冲 "
                                + Decimals.pct(maxStopPct) + "%，先降杠杆或收窄止损"));
        if (!liqOk) {
            suggestions.add("把杠杆降到 " + maxAllowedLeverage(result.stopPct()) + "x，或把止损收窄到 "
                    + Decimals.pct(maxStopPct) + "% 以内");
        }

        // 2) 等级匹配：风险与敞口都不超过等级上限
        boolean riskOk = result.riskPct().compareTo(tier.maxRiskPct()) <= 0
                && result.exposureMultiple().compareTo(tier.maxExposureMultiple()) <= 0;
        checks.add(new CheckResult(
                "RISK_TIER_MATCH",
                riskOk,
                true,
                (riskOk ? "符合" : "超出") + tier + " 上限：风险 " + Decimals.pct(result.riskPct()) + "% / "
                        + Decimals.pct(tier.maxRiskPct()) + "%，敞口 "
                        + Decimals.multiple(result.exposureMultiple()) + "x / "
                        + Decimals.multiple(tier.maxExposureMultiple()) + "x"));
        if (!riskOk) {
            suggestions.add("降到更严的风险等级，或减少仓位到 "
                    + Decimals.qty(safeQty(input, tier)) + " 手");
        }

        // 3) R:R 下限
        if (result.rr() != null) {
            boolean rrOk = result.rr().compareTo(period.minRewardRisk()) >= 0;
            checks.add(new CheckResult(
                    "RR_MIN",
                    rrOk,
                    true,
                    "R:R " + Decimals.multiple(result.rr()) + " " + (rrOk ? "≥" : "<")
                            + " " + Decimals.multiple(period.minRewardRisk())
                            + "（" + period + "）"));
            if (!rrOk) {
                suggestions.add("把止盈移到 1:" + Decimals.multiple(period.minRewardRisk())
                        + " 以上，或收窄止损");
            }
        }

        // 4) 最小数量
        if (input.minQty() != null && input.minQty().signum() > 0) {
            boolean ok = result.qty().compareTo(input.minQty()) >= 0;
            checks.add(new CheckResult(
                    "MIN_QTY",
                    ok,
                    true,
                    "数量 " + Decimals.qty(result.qty()) + (ok ? " ≥ " : " < ")
                            + Decimals.qty(input.minQty())));
            if (!ok) {
                suggestions.add("提高风险等级或换波动更大的标的，否则无法满足最小下单量");
            }
        }

        // 5) 最小名义
        if (input.minNotional() != null && input.minNotional().signum() > 0) {
            boolean ok = result.notional().compareTo(input.minNotional()) >= 0;
            checks.add(new CheckResult(
                    "MIN_NOTIONAL",
                    ok,
                    true,
                    "名义 " + Decimals.money(result.notional()) + (ok ? " ≥ " : " < ")
                            + Decimals.money(input.minNotional())));
            if (!ok) {
                suggestions.add("区域过宽导致名义过小，换近端区域或提高风险等级");
            }
        }

        // 6) 可用余额
        boolean cashOk = result.margin().compareTo(input.equity()) <= 0;
        checks.add(new CheckResult(
                "CASH_SUFFICIENT",
                cashOk,
                true,
                "保证金 " + Decimals.money(result.margin()) + (cashOk ? " ≤ " : " > ")
                        + "权益 " + Decimals.money(input.equity())));
        if (!cashOk) {
            suggestions.add("降低杠杆或减少数量");
        }

        // 7) 保证金上限收敛（信息项）
        checks.add(new CheckResult(
                "MARGIN_CAP",
                true,
                false,
                result.converged()
                        ? "理论 " + Decimals.qty(result.theoreticalQty()) + " 手需 "
                                + Decimals.pct(result.marginUsagePct()) + "% 占用，已按上限收敛到 "
                                + Decimals.qty(result.qty()) + " 手"
                        : "占用 " + Decimals.pct(result.marginUsagePct()) + "% ≤ 上限 "
                                + Decimals.pct(result.uCapPct()) + "%"));

        // 8) 区域偏离（警告）
        if (input.stopMode().isZoneBased()) {
            checks.add(new CheckResult(
                    "ENTRY_OUTSIDE_ZONE",
                    !resolved.entryOutsideZone(),
                    false,
                    resolved.entryOutsideZone()
                            ? "入场价偏离区域边界超过 30% 区域高度（追价提示）"
                            : "入场价在区域容差内"));
        }

        // 9) 止损距离偏离周期档基准（警告）
        if (input.atr() != null && input.atr().signum() > 0) {
            BigDecimal baselineLow = period.minAtrMultiple().multiply(input.atr())
                    .divide(input.entry(), Decimals.MC).multiply(Decimals.HUNDRED);
            BigDecimal baselineHigh = period.maxAtrMultiple().multiply(input.atr())
                    .divide(input.entry(), Decimals.MC).multiply(Decimals.HUNDRED);
            boolean within = result.stopPct().compareTo(baselineLow) >= 0
                    && result.stopPct().compareTo(baselineHigh) <= 0;
            checks.add(new CheckResult(
                    "STOP_DISTANCE_DEVIATION",
                    within,
                    false,
                    "止损 " + Decimals.pct(result.stopPct()) + "% "
                            + (within ? "在" : "偏离") + " " + period + " 基准 "
                            + Decimals.pct(baselineLow) + "–" + Decimals.pct(baselineHigh) + "%"));
        }

        // 10) 集中度：单标的敞口（含本单）
        if (input.existingInstrumentNotional() != null) {
            BigDecimal after = input.existingInstrumentNotional().add(result.notional())
                    .divide(input.equity(), Decimals.MC);
            BigDecimal cap = tier.maxExposureMultiple();
            boolean ok = after.compareTo(cap) <= 0;
            checks.add(new CheckResult(
                    "CONCENTRATION",
                    ok,
                    false,
                    "单标的敞口（含本单）" + Decimals.multiple(after) + "x / 上限 "
                            + Decimals.multiple(cap) + "x"
                            + (ok ? "" : "，建议分散")));
        }

        // 11) 相关性：高相关持仓合计
        if (input.correlatedNotional() != null) {
            BigDecimal after = input.correlatedNotional().add(result.notional())
                    .divide(input.equity(), Decimals.MC);
            BigDecimal cap = tier.maxExposureMultiple().multiply(WARN_RATIO);
            boolean ok = after.compareTo(cap) <= 0;
            checks.add(new CheckResult(
                    "CORRELATION",
                    ok,
                    false,
                    "高相关敞口（含本单）" + Decimals.multiple(after) + "x "
                            + (ok ? "在阈值内" : "超过 " + Decimals.multiple(cap) + "x 提示阈值")));
        }

        return Verdict.of(checks, suggestions);
    }

    private static BigDecimal safeQty(SizingInput input, RiskTier tier) {
        BigDecimal budget = input.equity().multiply(tier.maxRiskPct()).divide(Decimals.HUNDRED, Decimals.MC);
        BigDecimal distance = input.entry().subtract(input.stop()).abs();
        if (distance.signum() == 0) {
            return BigDecimal.ZERO;
        }
        return budget.divide(distance, Decimals.MC);
    }

    private static int maxAllowedLeverage(BigDecimal stopPct) {
        // 1/L × 0.6 > stopPct/100 ⇒ L < 0.6 / (stopPct/100)
        if (stopPct.signum() <= 0) {
            return 10;
        }
        BigDecimal bound = new BigDecimal("0.6").multiply(Decimals.HUNDRED)
                .divide(stopPct, Decimals.MC);
        int leverage = bound.intValue();
        return Math.max(1, Math.min(10, leverage));
    }
}
