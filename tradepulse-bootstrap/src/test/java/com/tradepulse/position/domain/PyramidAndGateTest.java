package com.tradepulse.position.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;

import org.junit.jupiter.api.Test;

class PyramidAndGateTest {

    private static BigDecimal d(String value) {
        return new BigDecimal(value);
    }

    private static PyramidRules.Input base() {
        return new PyramidRules.Input(
                d("10000"),
                Side.LONG,
                d("100"),
                d("95"),
                d("110"),
                d("10"),
                null,
                0,
                d("5"),
                d("110"),
                d("100"),
                RiskTier.MEDIUM,
                2);
    }

    @Test
    void allowsFirstAddOnWhenProfitReachesOneR() {
        var verdict = PyramidRules.evaluate(base());
        assertThat(verdict.allowed()).isTrue();
        assertThat(verdict.checks().stream().allMatch(CheckResult::pass)).isTrue();
    }

    @Test
    void blocksWhenProfitBelowOneR() {
        var input = new PyramidRules.Input(
                d("10000"), Side.LONG, d("100"), d("95"), d("103"),
                d("10"), null, 0, d("5"), d("103"), d("100"), RiskTier.MEDIUM, 2);
        var verdict = PyramidRules.evaluate(input);
        assertThat(verdict.allowed()).isFalse();
        assertThat(verdict.checks().stream()
                        .filter(c -> c.code().equals("ADD_ON_PROFIT"))
                        .findFirst().orElseThrow().pass())
                .isFalse();
    }

    @Test
    void blocksThirdAdditionAndOversizedAdd() {
        var third = new PyramidRules.Input(
                d("10000"), Side.LONG, d("100"), d("95"), d("130"),
                d("20"), d("5"), 2, d("1"), d("130"), d("120"), RiskTier.MEDIUM, 2);
        assertThat(PyramidRules.evaluate(third).allowed()).isFalse();

        var oversized = new PyramidRules.Input(
                d("10000"), Side.LONG, d("100"), d("95"), d("130"),
                d("20"), d("4"), 1, d("3"), d("130"), d("120"), RiskTier.MEDIUM, 2);
        var verdict = PyramidRules.evaluate(oversized);
        assertThat(verdict.checks().stream()
                        .filter(c -> c.code().equals("ADD_ON_SIZE"))
                        .findFirst().orElseThrow().pass())
                .isFalse();
    }

    @Test
    void blocksWhenStopNotRaisedToBreakeven() {
        var input = new PyramidRules.Input(
                d("10000"), Side.LONG, d("100"), d("95"), d("130"),
                d("10"), null, 0, d("5"), d("130"), d("98"), RiskTier.MEDIUM, 2);
        var verdict = PyramidRules.evaluate(input);
        assertThat(verdict.checks().stream()
                        .filter(c -> c.code().equals("ADD_ON_BREAKEVEN"))
                        .findFirst().orElseThrow().pass())
                .isFalse();
    }

    @Test
    void blocksWhenAbsoluteCapExceeded() {
        var input = new PyramidRules.Input(
                d("1000"), Side.LONG, d("100"), d("95"), d("130"),
                d("12"), null, 0, d("6"), d("130"), d("130"), RiskTier.HIGH, 2);
        var verdict = PyramidRules.evaluate(input);
        assertThat(verdict.checks().stream()
                        .filter(c -> c.code().equals("ADD_ON_ABSOLUTE_CAP"))
                        .findFirst().orElseThrow().pass())
                .isFalse();
    }

    @Test
    void gateAllowsInsideWindowAndBlocksOutside() {
        GateEvaluator.Gate gate = new GateEvaluator.Gate(true, "09:00-17:00", false);
        // 10:00 UTC
        assertThat(GateEvaluator.evaluate(gate, Instant.parse("2026-11-29T10:00:00Z")).open()).isTrue();
        // 20:00 UTC
        assertThat(GateEvaluator.evaluate(gate, Instant.parse("2026-11-29T20:00:00Z")).open()).isFalse();
    }

    @Test
    void gateSupportsOvernightWindowAndEmptyConfig() {
        GateEvaluator.Gate overnight = new GateEvaluator.Gate(true, "22:00-02:00", false);
        assertThat(GateEvaluator.evaluate(overnight, Instant.parse("2026-11-29T23:30:00Z")).open()).isTrue();
        assertThat(GateEvaluator.evaluate(overnight, Instant.parse("2026-11-29T12:00:00Z")).open()).isFalse();
        assertThat(GateEvaluator.evaluate(new GateEvaluator.Gate(true, "", false),
                Instant.parse("2026-11-29T12:00:00Z")).open()).isTrue();
        assertThat(GateEvaluator.evaluate(new GateEvaluator.Gate(false, "", false),
                Instant.parse("2026-11-29T12:00:00Z")).open()).isTrue();
    }

    @Test
    void gateBlocksWhenLiquidityEnforced() {
        GateEvaluator.Gate gate = new GateEvaluator.Gate(true, "00:00-23:59", true);
        var result = GateEvaluator.evaluate(gate, Instant.parse("2026-11-29T12:00:00Z"));
        assertThat(result.open()).isFalse();
        assertThat(result.reason()).contains("流动性");
    }

    @Test
    void parseWindowsNormalizesAndRejectsBadInput() {
        assertThat(GateEvaluator.parseWindows("9:00-17:00, 22:00-2:00"))
                .containsExactly("09:00-17:00", "22:00-02:00");
        assertThat(GateEvaluator.parseWindows("")).isEmpty();
        assertThat(GateEvaluator.parseWindows(null)).isEmpty();
        org.assertj.core.api.Assertions.assertThatThrownBy(() -> GateEvaluator.parseWindows("abc"))
                .isInstanceOf(IllegalArgumentException.class);
    }
}
