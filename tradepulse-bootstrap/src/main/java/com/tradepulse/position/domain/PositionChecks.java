package com.tradepulse.position.domain;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;

/**
 * 仓位校验规则（设计 §6 校验规则全集）。
 *
 * <p>{@code blocking=true} 的失败会让 {@link Verdict#allowed()} 为 false；
 * 警告类（区域偏离、止损距离偏离、集中度/相关性）只提示，不拦截。
 *
 * <p>结构（需求 §16.0 / §16.3 / §16.5）分三步，{@link #evaluate} 是唯一入口、签名不变：
 * <ol>
 *   <li>{@link #runChecks}：只算检查项，纯函数，不产生任何建议；</li>
 *   <li>{@link #buildAdjustments}：对未通过的阻断检查生成结构化调整建议——每个候选都把
 *       修改后的参数套回整条计算链（{@code ZoneStopResolver.resolve → PositionSizer.compute →
 *       runChecks}）做<b>模拟验证</b>，只有能让「未通过的阻断检查条数」比原来严格减少的候选
 *       才输出；每种 kind 至多一条；</li>
 *   <li>{@link #buildSuggestions}：只给「没有拿到结构化建议」的未通过检查一段文字。</li>
 * </ol>
 * 建议生成绝不递归调用自己：模拟验证只走 {@link #runChecks}，不进入 evaluate。
 *
 * <p>文案口径（需求 §16.0）：说明句说人话，不出现枚举原码（{@code RiskTier.labelZh()} /
 * {@code Period.labelZh()}）、不出现 {@code x}/{@code R:R} 记号，倍数统一写「倍」。
 */
public final class PositionChecks {

    private static final BigDecimal WARN_RATIO = new BigDecimal("0.8");
    /**
     * 盈亏比的比较口径：界面显示 4 位小数（{@link Decimals#multiple}），因此校验也按
     * 四舍五入到 4 位小数后的显示值判定（HALF_UP），下限同样取 4 位小数——否则会出现
     * 「界面显示 2.5000、实际 2.49999995 被拦」的显示一致却被拒（需求 §16.5 走查实测）。
     */
    private static final int RR_DISPLAY_SCALE = Decimals.SCALE_MULTIPLE;
    /** LIQ_BUFFER 的 STOP 候选安全系数：按强平缓冲上限再收紧，逐档重试。 */
    private static final BigDecimal[] STOP_SAFETY_FACTORS = {
        new BigDecimal("0.98"), new BigDecimal("0.95"), new BigDecimal("0.90")};
    private static final int MAX_LEVERAGE = 10;

    private static final String CODE_LIQ_BUFFER = "LIQ_BUFFER";
    private static final String CODE_RISK_TIER_MATCH = "RISK_TIER_MATCH";
    private static final String CODE_RR_MIN = "RR_MIN";
    private static final String CODE_MIN_QTY = "MIN_QTY";
    private static final String CODE_MIN_NOTIONAL = "MIN_NOTIONAL";
    private static final String CODE_CASH_SUFFICIENT = "CASH_SUFFICIENT";

    private PositionChecks() {
    }

    public static Verdict evaluate(SizingInput input, ResolvedStop resolved, SizingResult result) {
        List<CheckResult> checks = runChecks(input, resolved, result);
        List<Adjustment> adjustments = buildAdjustments(input, result, checks);
        List<String> suggestions = buildSuggestions(input, result, checks, adjustments);
        return Verdict.of(checks, suggestions, adjustments);
    }

    // ------------------------------------------------------------------
    // 第 1 步：只算检查项（纯函数，无建议）

    /** 全部检查项（含通过项与警告项）。模拟验证也只调用本方法，不产生建议。 */
    static List<CheckResult> runChecks(SizingInput input, ResolvedStop resolved, SizingResult result) {
        List<CheckResult> checks = new ArrayList<>();
        RiskTier tier = input.riskTier() == null ? RiskTier.MEDIUM : input.riskTier();
        Period period = input.period() == null ? Period.INTRADAY : input.period();
        BigDecimal leverage = BigDecimal.valueOf(input.leverage());

        // 1) 强平缓冲：硬拦截（爆仓风险）
        BigDecimal maxStopPct = PositionSizer.maxStopPct(leverage, input.maintenanceMarginRateOr());
        boolean liqOk = result.stopPct().compareTo(maxStopPct) < 0;
        checks.add(new CheckResult(
                CODE_LIQ_BUFFER,
                liqOk,
                true,
                liqOk
                        ? "止损幅度 " + Decimals.pct(result.stopPct()) + "% < 强平缓冲 " + Decimals.pct(maxStopPct) + "%"
                        : "止损幅度 " + Decimals.pct(result.stopPct()) + "% 已超过强平缓冲 "
                                + Decimals.pct(maxStopPct) + "%，先降杠杆或收窄止损"));

        // 2) 等级匹配：风险与敞口都不超过等级上限
        boolean riskOk = result.riskPct().compareTo(tier.maxRiskPct()) <= 0
                && result.exposureMultiple().compareTo(tier.maxExposureMultiple()) <= 0;
        checks.add(new CheckResult(
                CODE_RISK_TIER_MATCH,
                riskOk,
                true,
                (riskOk ? "符合" : "超出") + tier.labelZh() + "上限：风险 " + Decimals.pct(result.riskPct()) + "% / "
                        + Decimals.pct(tier.maxRiskPct()) + "%，敞口 "
                        + Decimals.multiple(result.exposureMultiple()) + " 倍 / "
                        + Decimals.multiple(tier.maxExposureMultiple()) + " 倍"));

        // 3) 盈亏比下限（按界面显示的 4 位小数比较，见 RR_DISPLAY_SCALE 注释）
        if (result.rr() != null) {
            BigDecimal rrDisplay = result.rr().setScale(RR_DISPLAY_SCALE, RoundingMode.HALF_UP);
            BigDecimal minRrDisplay = period.minRewardRisk().setScale(RR_DISPLAY_SCALE, RoundingMode.HALF_UP);
            boolean rrOk = rrDisplay.compareTo(minRrDisplay) >= 0;
            checks.add(new CheckResult(
                    CODE_RR_MIN,
                    rrOk,
                    true,
                    "盈亏比 " + Decimals.multiple(rrDisplay) + (rrOk ? " ≥ " : " < ")
                            + Decimals.multiple(minRrDisplay)
                            + "（" + period.labelZh() + "）"));
        }

        // 4) 最小数量（不通过时解释 0 是怎么来的：A 股默认整手会把不足一手的数量向下取整到 0，
        //    用户看到的「可开仓数量」是取整前的理论值——需求 §16.3「每个数字可解释」；
        //    句子里的数量用 qtyText 显示（最多 4 位小数、不带 .0），computed 字段仍是程序格式）
        if (input.minQty() != null && input.minQty().signum() > 0) {
            boolean ok = result.qty().compareTo(input.minQty()) >= 0;
            checks.add(new CheckResult(
                    CODE_MIN_QTY,
                    ok,
                    true,
                    ok
                            ? "数量 " + Decimals.qtyText(result.qty()) + " ≥ 最小下单量 "
                                    + Decimals.qtyText(input.minQty())
                            : "算出来的数量 " + Decimals.qtyText(result.theoreticalQty())
                                    + "，取整后 " + Decimals.qtyText(result.qty())
                                    + "，小于最小下单量 " + Decimals.qtyText(input.minQty())));
        }

        // 5) 最小名义
        if (input.minNotional() != null && input.minNotional().signum() > 0) {
            boolean ok = result.notional().compareTo(input.minNotional()) >= 0;
            checks.add(new CheckResult(
                    CODE_MIN_NOTIONAL,
                    ok,
                    true,
                    "名义 " + Decimals.money(result.notional()) + (ok ? " ≥ " : " < ")
                            + Decimals.money(input.minNotional())));
        }

        // 6) 可用余额
        boolean cashOk = result.margin().compareTo(input.equity()) <= 0;
        checks.add(new CheckResult(
                CODE_CASH_SUFFICIENT,
                cashOk,
                true,
                "保证金 " + Decimals.money(result.margin()) + (cashOk ? " ≤ " : " > ")
                        + "权益 " + Decimals.money(input.equity())));

        // 7) 保证金上限收敛（信息项；说明句不说「手」——A 股按股计，统一叫「数量」；
        //    数量用 qtyText 显示，computed 字段仍是程序格式）
        checks.add(new CheckResult(
                "MARGIN_CAP",
                true,
                false,
                result.converged()
                        ? "理论数量 " + Decimals.qtyText(result.theoreticalQty()) + " 需 "
                                + Decimals.pct(result.marginUsagePct()) + "% 占用，已按上限收敛到 "
                                + Decimals.qtyText(result.qty())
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
                            + (within ? "在" : "偏离") + " " + period.labelZh() + "基准 "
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
                    "单标的敞口（含本单）" + Decimals.multiple(after) + " 倍 / 上限 "
                            + Decimals.multiple(cap) + " 倍"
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
                    "高相关敞口（含本单）" + Decimals.multiple(after) + " 倍 "
                            + (ok ? "在阈值内" : "超过 " + Decimals.multiple(cap) + " 倍提示阈值")));
        }

        return checks;
    }

    // ------------------------------------------------------------------
    // 第 2 步：结构化调整建议（候选全部经模拟验证）

    /** 候选建议：adjustment + 模拟后的剩余阻断条数 + 与当前值的距离（同 kind 择优排序用）。 */
    private record AdjustmentCandidate(Adjustment adjustment, int blocking, BigDecimal distance) {
    }

    /**
     * 每个失败检查产出经模拟验证的候选；同一种 kind 至多保留一条
     * （剩余阻断条数最少优先，其次与当前值差最小），{@code check} 填产生它的检查码。
     */
    private static List<Adjustment> buildAdjustments(
            SizingInput input, SizingResult result, List<CheckResult> checks) {
        int originalBlocking = countBlockingFailures(checks);
        Map<String, AdjustmentCandidate> bestByKind = new LinkedHashMap<>();
        for (CheckResult check : checks) {
            if (check.pass() || !check.blocking()) {
                continue;
            }
            for (AdjustmentCandidate candidate : candidatesFor(input, result, check, originalBlocking)) {
                bestByKind.merge(candidate.adjustment().kind(), candidate, PositionChecks::prefer);
            }
        }
        return bestByKind.values().stream().map(AdjustmentCandidate::adjustment).toList();
    }

    /** 同 kind 择优：剩余阻断条数少者优先，其次与当前值差小者优先。 */
    private static AdjustmentCandidate prefer(AdjustmentCandidate a, AdjustmentCandidate b) {
        if (a.blocking() != b.blocking()) {
            return a.blocking() < b.blocking() ? a : b;
        }
        return a.distance().compareTo(b.distance()) <= 0 ? a : b;
    }

    private static List<AdjustmentCandidate> candidatesFor(
            SizingInput input, SizingResult result, CheckResult check, int originalBlocking) {
        return switch (check.code()) {
            case CODE_LIQ_BUFFER -> liqBufferCandidates(input, originalBlocking);
            case CODE_RISK_TIER_MATCH -> riskTierExposureCandidates(input, result, originalBlocking);
            case CODE_RR_MIN -> rrMinCandidates(input, originalBlocking);
            case CODE_CASH_SUFFICIENT -> cashCandidates(input, originalBlocking);
            default -> List.of();
        };
    }

    /**
     * LIQ_BUFFER（止损幅度超过强平缓冲）：
     * LEVERAGE 在 1–10 里穷举（不含当前值，目标：本检查通过）；STOP 仅限非区域止损模式，
     * 按强平缓冲上限 × 安全系数逐档收紧并取整到 8 位小数（向入场价方向）。
     */
    private static List<AdjustmentCandidate> liqBufferCandidates(SizingInput input, int originalBlocking) {
        List<AdjustmentCandidate> candidates = new ArrayList<>();
        for (int leverage = 1; leverage <= MAX_LEVERAGE; leverage++) {
            if (leverage == input.leverage()) {
                continue;
            }
            List<CheckResult> simulated = simulate(withLeverage(input, leverage));
            if (simulated != null && passes(simulated, CODE_LIQ_BUFFER)
                    && countBlockingFailures(simulated) < originalBlocking) {
                BigDecimal distance = BigDecimal.valueOf(Math.abs(leverage - input.leverage()));
                candidates.add(new AdjustmentCandidate(
                        new Adjustment(Adjustment.KIND_LEVERAGE, CODE_LIQ_BUFFER, String.valueOf(leverage)),
                        countBlockingFailures(simulated),
                        distance));
            }
        }
        if (input.stopMode().isZoneBased()) {
            // 区域止损的止损价由区域边界推导，前端没有可直接替换的止损输入：不给 STOP 建议
            return candidates;
        }
        BigDecimal leverage = BigDecimal.valueOf(input.leverage());
        BigDecimal maxStopPct = PositionSizer.maxStopPct(leverage, input.maintenanceMarginRateOr());
        for (BigDecimal factor : STOP_SAFETY_FACTORS) {
            BigDecimal stopPct = maxStopPct.multiply(factor);
            if (stopPct.signum() <= 0) {
                continue;
            }
            BigDecimal stop = input.side() == Side.LONG
                    ? input.entry().multiply(BigDecimal.ONE.subtract(stopPct.divide(Decimals.HUNDRED, Decimals.MC)))
                            .setScale(Decimals.SCALE_PRICE, RoundingMode.CEILING)
                    : input.entry().multiply(BigDecimal.ONE.add(stopPct.divide(Decimals.HUNDRED, Decimals.MC)))
                            .setScale(Decimals.SCALE_PRICE, RoundingMode.FLOOR);
            List<CheckResult> simulated = simulate(withStop(input, stop));
            if (simulated != null && passes(simulated, CODE_LIQ_BUFFER)
                    && countBlockingFailures(simulated) < originalBlocking) {
                BigDecimal distance = stop.subtract(input.stop()).abs();
                candidates.add(new AdjustmentCandidate(
                        new Adjustment(Adjustment.KIND_STOP, CODE_LIQ_BUFFER, Decimals.price(stop)),
                        countBlockingFailures(simulated),
                        distance));
                break;
            }
        }
        return candidates;
    }

    /**
     * RISK_TIER_MATCH：只有「敞口超过等级上限」这一半失败时才给 LEVERAGE（穷举规则同上，
     * 目标：本检查通过）；「单笔风险超过上限」的一半不给结构化建议（降杠杆救不了止损距离），
     * 由文字建议兜底。
     */
    private static List<AdjustmentCandidate> riskTierExposureCandidates(
            SizingInput input, SizingResult result, int originalBlocking) {
        RiskTier tier = input.riskTier() == null ? RiskTier.MEDIUM : input.riskTier();
        if (result.riskPct().compareTo(tier.maxRiskPct()) > 0
                || result.exposureMultiple().compareTo(tier.maxExposureMultiple()) <= 0) {
            // 「单笔风险超过上限」的一半：不给结构化建议（文字兜底）；敞口没超时也不给
            return List.of();
        }
        List<AdjustmentCandidate> candidates = new ArrayList<>();
        for (int leverage = 1; leverage <= MAX_LEVERAGE; leverage++) {
            if (leverage == input.leverage()) {
                continue;
            }
            List<CheckResult> candidateChecks = simulate(withLeverage(input, leverage));
            if (candidateChecks != null && passes(candidateChecks, CODE_RISK_TIER_MATCH)
                    && countBlockingFailures(candidateChecks) < originalBlocking) {
                BigDecimal distance = BigDecimal.valueOf(Math.abs(leverage - input.leverage()));
                candidates.add(new AdjustmentCandidate(
                        new Adjustment(Adjustment.KIND_LEVERAGE, CODE_RISK_TIER_MATCH, String.valueOf(leverage)),
                        countBlockingFailures(candidateChecks),
                        distance));
            }
        }
        return candidates;
    }

    /**
     * RR_MIN → TARGET：按请求的入场价与实际止损距离推到周期最小盈亏比的位置
     * （做多向上、做空向下——远离入场价的方向取整到 8 位小数，保证取整后盈亏比仍达下限）。
     */
    private static List<AdjustmentCandidate> rrMinCandidates(SizingInput input, int originalBlocking) {
        List<AdjustmentCandidate> candidates = new ArrayList<>();
        try {
            ResolvedStop resolved = ZoneStopResolver.resolve(input);
            if (resolved.distance().signum() <= 0) {
                return candidates;
            }
            Period period = input.period() == null ? Period.INTRADAY : input.period();
            BigDecimal minRr = period.minRewardRisk();
            BigDecimal target = input.side() == Side.LONG
                    ? input.entry().add(resolved.distance().multiply(minRr))
                            .setScale(Decimals.SCALE_PRICE, RoundingMode.UP)
                    : input.entry().subtract(resolved.distance().multiply(minRr))
                            .setScale(Decimals.SCALE_PRICE, RoundingMode.DOWN);
            if (target.signum() <= 0) {
                return candidates;
            }
            List<CheckResult> simulated = simulate(withTarget(input, target));
            if (simulated != null && passes(simulated, CODE_RR_MIN)
                    && countBlockingFailures(simulated) < originalBlocking) {
                BigDecimal current = input.hasTarget() ? input.target() : input.entry();
                candidates.add(new AdjustmentCandidate(
                        new Adjustment(Adjustment.KIND_TARGET, CODE_RR_MIN, Decimals.price(target)),
                        countBlockingFailures(simulated),
                        target.subtract(current).abs()));
            }
        } catch (RuntimeException ex) {
            // 推不出止盈（如止损距离非正）：不给建议
        }
        return candidates;
    }

    /** CASH_SUFFICIENT（保证金超过权益）：在当前杠杆 +1 到 10 里穷举，规则同上。 */
    private static List<AdjustmentCandidate> cashCandidates(SizingInput input, int originalBlocking) {
        List<AdjustmentCandidate> candidates = new ArrayList<>();
        for (int leverage = input.leverage() + 1; leverage <= MAX_LEVERAGE; leverage++) {
            List<CheckResult> simulated = simulate(withLeverage(input, leverage));
            if (simulated != null && passes(simulated, CODE_CASH_SUFFICIENT)
                    && countBlockingFailures(simulated) < originalBlocking) {
                candidates.add(new AdjustmentCandidate(
                        new Adjustment(Adjustment.KIND_LEVERAGE, CODE_CASH_SUFFICIENT, String.valueOf(leverage)),
                        countBlockingFailures(simulated),
                        BigDecimal.valueOf(leverage - input.leverage())));
            }
        }
        return candidates;
    }

    /**
     * 模拟验证：把候选参数套回整条计算链（resolve → compute → runChecks）。
     * 只调用「只算检查项」的 {@link #runChecks}，绝不递归进入建议生成；
     * 候选参数导致计算抛异常时返回 null（调用方丢弃）。
     */
    private static List<CheckResult> simulate(SizingInput candidateInput) {
        try {
            ResolvedStop resolved = ZoneStopResolver.resolve(candidateInput);
            SizingResult result = PositionSizer.compute(candidateInput, resolved);
            return runChecks(candidateInput, resolved, result);
        } catch (RuntimeException ex) {
            return null;
        }
    }

    private static boolean passes(List<CheckResult> checks, String code) {
        return checks.stream().filter(c -> c.code().equals(code)).findFirst().map(CheckResult::pass).orElse(false);
    }

    private static int countBlockingFailures(List<CheckResult> checks) {
        return (int) checks.stream().filter(c -> !c.pass() && c.blocking()).count();
    }

    // ------------------------------------------------------------------
    // 第 3 步：文字建议（只给没有拿到结构化建议的未通过检查）

    private static List<String> buildSuggestions(
            SizingInput input,
            SizingResult result,
            List<CheckResult> checks,
            List<Adjustment> adjustments) {
        Set<String> codesWithAdjustment = adjustments.stream().map(Adjustment::check).collect(Collectors.toSet());
        List<String> suggestions = new ArrayList<>();
        for (CheckResult check : checks) {
            if (check.pass() || !check.blocking() || codesWithAdjustment.contains(check.code())) {
                continue;
            }
            String text = suggestionFor(input, result, check);
            if (text != null) {
                suggestions.add(text);
            }
        }
        return suggestions;
    }

    /** 每条未通过的阻断检查一段人话（需求 §16.0：发生了什么 → 怎么办；不出现码值与记号）。 */
    private static String suggestionFor(SizingInput input, SizingResult result, CheckResult check) {
        return switch (check.code()) {
            case CODE_LIQ_BUFFER, CODE_CASH_SUFFICIENT -> "把止损收近，或减少这笔的仓位";
            case CODE_RISK_TIER_MATCH -> riskTierSuggestion(input, result);
            case CODE_RR_MIN -> {
                Period period = input.period() == null ? Period.INTRADAY : input.period();
                yield "把止盈移到盈亏比 " + Decimals.multiple(period.minRewardRisk())
                        + " 以上，或收窄止损";
            }
            case CODE_MIN_QTY -> "按止损距离算出来的仓位不到最小下单量——把止损收近一点，"
                    + "或换单笔风险预算更大的周期档";
            case CODE_MIN_NOTIONAL -> "区域过宽导致名义过小，换近端区域或提高风险等级";
            default -> null;
        };
    }

    /** RISK_TIER_MATCH 的兜底文字：区分「单笔风险超限」与「敞口超限」两种卡点。 */
    private static String riskTierSuggestion(SizingInput input, SizingResult result) {
        RiskTier tier = input.riskTier() == null ? RiskTier.MEDIUM : input.riskTier();
        if (result.riskPct().compareTo(tier.maxRiskPct()) > 0) {
            return "这笔的风险比例超过了当前风险等级允许的上限——把止损收近一点，"
                    + "或使用风险等级更高的账户";
        }
        return "这笔的敞口超过了当前风险等级允许的上限——减少这笔的仓位，或降低杠杆";
    }

    // ------------------------------------------------------------------
    // 候选参数构造：SizingInput 无拷贝构造，按字段重建

    /** 候选参数构造（包内可见：PositionChecksAdjustmentTest 的「套回建议重算」也用它）。 */
    static SizingInput withLeverage(SizingInput in, int leverage) {
        return copy(in).leverage(leverage).build();
    }

    static SizingInput withStop(SizingInput in, BigDecimal stop) {
        return copy(in).stop(stop).build();
    }

    static SizingInput withTarget(SizingInput in, BigDecimal target) {
        return copy(in).target(target).build();
    }

    private static SizingInput.Builder copy(SizingInput in) {
        return SizingInput.builder()
                .instrumentId(in.instrumentId())
                .equity(in.equity())
                .leverage(in.leverage())
                .side(in.side())
                .stopMode(in.stopMode())
                .entry(in.entry())
                .stop(in.stop())
                .zone(in.zoneTop(), in.zoneBottom())
                .atr(in.atr())
                .tickSize(in.tickSize())
                .target(in.target())
                .period(in.period())
                .riskTier(in.riskTier())
                .feeRate(in.feeRate())
                .minQty(in.minQty())
                .qtyStep(in.qtyStep())
                .minNotional(in.minNotional())
                .maintenanceMarginRate(in.maintenanceMarginRate())
                .existingInstrumentNotional(in.existingInstrumentNotional())
                .existingTotalNotional(in.existingTotalNotional())
                .correlatedNotional(in.correlatedNotional());
    }
}
