package com.tradepulse.position.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.util.List;

import org.junit.jupiter.api.Test;

/**
 * 结构化调整建议 verdict.adjustments（需求 §16.5）：
 * 每条未通过的阻断检查要么给结构化建议、要么给一条文字建议（二选一）；
 * 每个候选都经整条计算链模拟验证（阻断条数严格减少才输出）；每种 kind 至多一条。
 */
class PositionChecksAdjustmentTest {

    private static BigDecimal d(String value) {
        return new BigDecimal(value);
    }

    private static SizingInput.Builder base() {
        return SizingInput.builder()
                .instrumentId("ETH-USDT")
                .equity(d("10000"))
                .leverage(2)
                .period(Period.INTRADAY)
                .riskTier(RiskTier.MEDIUM);
    }

    private static CheckResult check(Verdict verdict, String code) {
        return verdict.checks().stream()
                .filter(ch -> ch.code().equals(code))
                .findFirst()
                .orElseThrow(() -> new AssertionError("缺少校验项 " + code));
    }

    private static int blockingFailures(Verdict verdict) {
        return (int) verdict.checks().stream().filter(c -> !c.pass() && c.blocking()).count();
    }

    /** 把建议套回输入：LEVERAGE 换杠杆、STOP / TARGET 换价格。 */
    private static SizingInput apply(SizingInput input, Adjustment adjustment) {
        return switch (adjustment.kind()) {
            case Adjustment.KIND_LEVERAGE -> PositionChecks.withLeverage(input, Integer.parseInt(adjustment.value()));
            case Adjustment.KIND_STOP -> PositionChecks.withStop(input, new BigDecimal(adjustment.value()));
            case Adjustment.KIND_TARGET -> PositionChecks.withTarget(input, new BigDecimal(adjustment.value()));
            default -> throw new AssertionError("未知 kind " + adjustment.kind());
        };
    }

    /** 套回建议后重算：对应检查通过、阻断条数比原来严格减少。 */
    private static void assertApplyReducesBlocking(SizingInput input, Verdict verdict, Adjustment adjustment) {
        Calculation applied = PositionCalculator.calculate(apply(input, adjustment));
        assertThat(check(applied.verdict(), adjustment.check()).pass())
                .as("套回建议后 %s 应通过", adjustment.check())
                .isTrue();
        assertThat(blockingFailures(applied.verdict()))
                .as("套回建议后阻断条数应严格减少")
                .isLessThan(blockingFailures(verdict));
    }

    /**
     * 任务给定的杠杆反例：杠杆 10、维持保证金率 0.005、止损幅度 6%。
     * 旧实现会建议「降到 10x」（与当前相同）；现在必须建议小于 10 的杠杆，套回去 LIQ_BUFFER 通过。
     */
    @Test
    void liqBufferSuggestsLowerLeverageNotSameAsCurrent() {
        SizingInput input = base()
                .leverage(10)
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("100"))
                .stop(d("94"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        assertThat(check(verdict, "LIQ_BUFFER").pass()).isFalse();
        List<Adjustment> leverage = adjustmentsOfKind(verdict, "LEVERAGE");
        assertThat(leverage).hasSize(1);
        Adjustment adjustment = leverage.get(0);
        assertThat(adjustment.kind()).isEqualTo("LEVERAGE");
        assertThat(adjustment.check()).isEqualTo("LIQ_BUFFER");
        assertThat(Integer.parseInt(adjustment.value()))
                .as("建议杠杆必须与当前不同且更小")
                .isLessThan(10)
                .isGreaterThanOrEqualTo(1);
        assertApplyReducesBlocking(input, verdict, adjustment);
    }

    /** RR_MIN 失败 → TARGET 建议 = 止损距离 × 周期最小盈亏比（做多向上取整）；不给重复的文字建议。 */
    @Test
    void rrMinSuggestsTargetAtMinRewardRisk() {
        SizingInput input = base()
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("2000"))
                .stop(d("1900"))
                .target(d("2050"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        assertThat(check(verdict, "RR_MIN").pass()).isFalse();
        assertThat(adjustmentsOfKind(verdict, "TARGET")).hasSize(1);
        Adjustment adjustment = adjustmentsOfKind(verdict, "TARGET").get(0);
        assertThat(adjustment.check()).isEqualTo("RR_MIN");
        // 止损距离 100 × INTRADAY 最小盈亏比 2.0 = 2200（向上取整到 8 位）
        assertThat(new BigDecimal(adjustment.value())).isEqualByComparingTo("2200");
        assertApplyReducesBlocking(input, verdict, adjustment);
        // RR_MIN 已拿到结构化建议：不再给文字建议（二选一）
        assertThat(verdict.suggestions()).isEmpty();
    }

    /** SHORT 的 TARGET 向下（远离入场价）取整，套回后盈亏比达下限。 */
    @Test
    void rrMinSuggestsTargetAwayFromEntryForShort() {
        SizingInput input = base()
                .side(Side.SHORT)
                .stopMode(StopMode.PRICE)
                .entry(d("2000"))
                .stop(d("2100"))
                .target(d("2050"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        assertThat(check(verdict, "RR_MIN").pass()).isFalse();
        Adjustment adjustment = adjustmentsOfKind(verdict, "TARGET").get(0);
        assertThat(adjustment.check()).isEqualTo("RR_MIN");
        assertThat(new BigDecimal(adjustment.value())).isEqualByComparingTo("1800");
        assertApplyReducesBlocking(input, verdict, adjustment);
    }

    /** 区域止损模式下永不产出 STOP（前端没有可直接替换的止损输入）。 */
    @Test
    void zoneModeNeverProducesStopAdjustment() {
        SizingInput input = base()
                .leverage(10)
                .side(Side.LONG)
                .stopMode(StopMode.ZONE)
                .entry(d("1895"))
                .zone(d("1900"), d("1660"))
                .atr(d("30"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        assertThat(check(verdict, "LIQ_BUFFER").pass()).isFalse();
        assertThat(verdict.adjustments()).isNotEmpty();
        assertThat(verdict.adjustments()).allSatisfy(a -> assertThat(a.kind()).isNotEqualTo("STOP"));
        for (Adjustment adjustment : verdict.adjustments()) {
            assertApplyReducesBlocking(input, verdict, adjustment);
        }
    }

    /** PRICE 模式下杠杆救不了的超宽止损 → STOP 建议（按强平缓冲收紧，向入场价方向取整）。 */
    @Test
    void liqBufferSuggestsTighterStopWhenLeverageCannotRescue() {
        SizingInput input = base()
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("100"))
                .stop(d("30"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        assertThat(check(verdict, "LIQ_BUFFER").pass()).isFalse();
        List<Adjustment> stopAdjustments = adjustmentsOfKind(verdict, "STOP");
        assertThat(stopAdjustments).hasSize(1);
        Adjustment adjustment = stopAdjustments.get(0);
        assertThat(adjustment.check()).isEqualTo("LIQ_BUFFER");
        // 新止损在入场价与旧止损之间（收窄）
        assertThat(new BigDecimal(adjustment.value()))
                .isBetween(d("30"), d("100"));
        assertApplyReducesBlocking(input, verdict, adjustment);
    }

    /** RISK_TIER_MATCH 只有「敞口超过等级上限」这一半才给 LEVERAGE；套回后敞口达标。 */
    @Test
    void riskTierExposureFailureSuggestsLeverage() {
        // 杠杆 3：u_cap×L = 0.5×0.8×3 = 1.2 倍敞口 > 中风险 1 倍上限（风险占比只有 1.5% 合规）
        SizingInput input = base()
                .leverage(3)
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("100"))
                .stop(d("99"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        assertThat(check(verdict, "RISK_TIER_MATCH").pass()).isFalse();
        assertThat(check(verdict, "RISK_TIER_MATCH").detail()).contains("敞口").contains("中风险");
        List<Adjustment> leverage = adjustmentsOfKind(verdict, "LEVERAGE");
        assertThat(leverage).hasSize(1);
        assertThat(leverage.get(0).check()).isEqualTo("RISK_TIER_MATCH");
        assertThat(Integer.parseInt(leverage.get(0).value())).isNotEqualTo(3);
        assertApplyReducesBlocking(input, verdict, leverage.get(0));
        assertThat(verdict.suggestions()).isEmpty();
    }

    /** MIN_QTY 只给文字建议（说人话），不给结构化建议；不通过的说明句解释「取整后的 0/小数量」怎么来的。 */
    @Test
    void minQtyFailureGivesTextOnly() {
        SizingInput input = base()
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("100"))
                .stop(d("80"))
                .minQty(d("100"))
                .qtyStep(d("100"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        assertThat(check(verdict, "MIN_QTY").pass()).isFalse();
        // 理论 10 股按 100 股整手向下取整为 0：说明句把三个数都摆出来（需求 §16.3 每个数字可解释）；
        // 数量用 qtyText 显示——最多 4 位小数、去尾零、整数不带 .0
        assertThat(check(verdict, "MIN_QTY").detail())
                .isEqualTo("算出来的数量 10，取整后 0，小于最小下单量 100");
        assertThat(verdict.adjustments()).isEmpty();
        assertThat(verdict.suggestions())
                .containsExactly("按止损距离算出来的仓位不到最小下单量——把止损收近一点，"
                        + "或换单笔风险预算更大的周期档");
    }

    /** MIN_QTY 通过时保持「数量 X ≥ 最小下单量 Y」句式。 */
    @Test
    void minQtyPassKeepsPlainSentence() {
        SizingInput input = base()
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("2000"))
                .stop(d("1900"))
                .target(d("2250"))
                .minQty(d("1"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        assertThat(check(verdict, "MIN_QTY").pass()).isTrue();
        assertThat(check(verdict, "MIN_QTY").detail()).isEqualTo("数量 2 ≥ 最小下单量 1");
    }

    /** MARGIN_CAP 收敛说明句不再说「手」（A 股按股计），统一叫「数量」。 */
    @Test
    void marginCapDetailUsesQuantityNotLots() {
        Calculation c = PositionCalculator.calculate(base()
                .side(Side.LONG)
                .stopMode(StopMode.ZONE)
                .entry(d("1895"))
                .zone(d("1900"), d("1880"))
                .atr(d("30"))
                .build());

        assertThat(c.result().converged()).isTrue();
        assertThat(check(c.verdict(), "MARGIN_CAP").detail())
                .contains("理论数量")
                .contains("已按上限收敛到")
                .doesNotContain("手");
    }

    /** MIN_NOTIONAL 只给文字建议，保留原有意思。 */
    @Test
    void minNotionalFailureGivesTextOnly() {
        SizingInput input = base()
                .side(Side.LONG)
                .stopMode(StopMode.ZONE)
                .entry(d("1895"))
                .zone(d("1900"), d("1660"))
                .atr(d("30"))
                .minNotional(d("2000"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        assertThat(check(verdict, "MIN_NOTIONAL").pass()).isFalse();
        assertThat(verdict.adjustments()).isEmpty();
        assertThat(verdict.suggestions()).containsExactly("区域过宽导致名义过小，换近端区域或提高风险等级");
    }

    /** 全部通过 → adjustments 为空。 */
    @Test
    void allPassedGivesNoAdjustments() {
        SizingInput input = base()
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("2000"))
                .stop(d("1900"))
                .target(d("2250"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        assertThat(verdict.allowed()).isTrue();
        assertThat(verdict.adjustments()).isEmpty();
        assertThat(verdict.suggestions()).isEmpty();
    }

    /** 多条检查都产出同一种 kind 时只保留一条（此处 LIQ_BUFFER 与 CASH_SUFFICIENT 都失败）。 */
    @Test
    void sameKindAppearsAtMostOnce() {
        SizingInput input = base()
                .leverage(10)
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("100"))
                .stop(d("94"))
                .build();
        // 真实计算里 CASH_SUFFICIENT 不会失败（保证金上限收敛保证 margin ≤ 0.8×权益），
        // 用手写的 SizingResult 构造「LIQ_BUFFER + CASH_SUFFICIENT 同时失败」的场景
        ResolvedStop resolved = ZoneStopResolver.resolve(input);
        SizingResult faked = new SizingResult(
                d("200"), d("2"), d("6"), d("6"), d("33.33333333"), d("33.33333333"),
                d("3333.333333"), d("20000"), d("200"), d("0.333333"), d("17.78"), d("3.3333"),
                null, d("0"), null, d("200"), false, null);
        Verdict verdict = PositionChecks.evaluate(input, resolved, faked);

        assertThat(check(verdict, "LIQ_BUFFER").pass()).isFalse();
        assertThat(check(verdict, "CASH_SUFFICIENT").pass()).isFalse();
        assertThat(adjustmentsOfKind(verdict, "LEVERAGE")).hasSize(1);
        assertThat(adjustmentsOfKind(verdict, "STOP")).hasSize(1);
        assertThat(verdict.adjustments()).hasSize(2);
        for (Adjustment adjustment : verdict.adjustments()) {
            assertApplyReducesBlocking(input, verdict, adjustment);
        }
    }

    /** 没有可行候选时的兜底文字：把止损收近，或减少这笔的仓位。 */
    @Test
    void liqBufferWithoutCandidatesFallsBackToText() {
        // 维持保证金率 0.95：任何杠杆的强平缓冲都小于 6% 止损幅度，杠杆候选全部不可行；
        // 缓冲上限为负，STOP 候选也无从谈起
        SizingInput input = base()
                .leverage(10)
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("100"))
                .stop(d("94"))
                .maintenanceMarginRate(d("0.95"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        assertThat(check(verdict, "LIQ_BUFFER").pass()).isFalse();
        assertThat(verdict.adjustments()).isEmpty();
        assertThat(verdict.suggestions()).containsExactly("把止损收近，或减少这笔的仓位");
    }

    /** RR 的显示精度口径：盈亏比 2.49999995（剥头皮下限 2.5）按 4 位小数判定为通过。 */
    @Test
    void rrComparesAtDisplayedScale() {
        SizingInput input = base()
                .period(Period.SCALP)
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("2000"))
                .stop(d("1900"))
                .target(d("2249.999995"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        CheckResult rr = check(verdict, "RR_MIN");
        assertThat(rr.pass()).as("显示值 2.5000 ≥ 2.5000 应通过").isTrue();
        assertThat(rr.detail()).contains("盈亏比").doesNotContain("R:R");
        assertThat(verdict.allowed()).isTrue();
    }

    /** 盈亏比 2.4999（剥头皮下限 2.5）按 4 位小数判定不通过。 */
    @Test
    void rrJustBelowFloorStillFails() {
        SizingInput input = base()
                .period(Period.SCALP)
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("2000"))
                .stop(d("1900"))
                .target(d("2249.99"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        CheckResult rr = check(verdict, "RR_MIN");
        assertThat(rr.pass()).isFalse();
        // 说明句显示的就是参与比较的两个取整值：永远不会出现「X < X」
        assertThat(rr.detail()).contains("盈亏比 2.4999 < 2.5").contains("剥头皮");
        assertThat(verdict.allowed()).isFalse();
    }

    /**
     * 浏览器走查实测回归（需求 §16.5）：界面取整到 10 位有效数字后显示相同（2.5 = 2.5），
     * 后端全精度盈亏比 2.49999995 却被「剥头皮 2.5」拦截——按显示精度判定后必须放行。
     */
    @Test
    void walkthroughCaseWithEqualDisplayedValuesIsAllowed() {
        SizingInput input = base()
                .period(Period.SCALP)
                .riskTier(RiskTier.HIGH)
                .leverage(3)
                .side(Side.SHORT)
                .stopMode(StopMode.PRICE)
                .entry(d("103.5276913"))
                .stop(d("106.4854899"))
                .target(d("96.13319495"))
                .build();
        Verdict verdict = PositionCalculator.calculate(input).verdict();

        CheckResult rr = check(verdict, "RR_MIN");
        assertThat(rr.detail()).contains("盈亏比 2.5 ≥ 2.5");
        assertThat(rr.pass()).as("界面显示一致（2.5 与 2.5）不应被拦").isTrue();
        assertThat(verdict.allowed()).isTrue();
    }

    private static List<Adjustment> adjustmentsOfKind(Verdict verdict, String kind) {
        return verdict.adjustments().stream().filter(a -> a.kind().equals(kind)).toList();
    }
}
