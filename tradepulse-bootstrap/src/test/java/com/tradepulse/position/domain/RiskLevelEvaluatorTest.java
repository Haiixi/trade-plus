package com.tradepulse.position.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.util.Map;

import org.junit.jupiter.api.Test;

class RiskLevelEvaluatorTest {

    private static BigDecimal d(String value) {
        return new BigDecimal(value);
    }

    @Test
    void classifiesByWorstOfThreeMetrics() {
        assertThat(RiskLevelEvaluator.evaluate(d("1.0"), d("0.3"), d("10"))).isEqualTo(RiskTier.LOW);
        // 风险 2.5% 超过低档 2%，归入中档
        assertThat(RiskLevelEvaluator.evaluate(d("2.5"), d("0.8"), d("40"))).isEqualTo(RiskTier.MEDIUM);
        // 敞口 1.5x 超过中档 1.0x，归入高档
        assertThat(RiskLevelEvaluator.evaluate(d("4"), d("1.5"), d("70"))).isEqualTo(RiskTier.HIGH);
        // 任一指标超过高档上限仍返回 HIGH（由限额负责拦截）
        assertThat(RiskLevelEvaluator.evaluate(d("10"), d("3"), d("120"))).isEqualTo(RiskTier.HIGH);
    }

    @Test
    void missingMetricDoesNotForceHigherTier() {
        assertThat(RiskLevelEvaluator.evaluate(null, d("0.4"), d("20"))).isEqualTo(RiskTier.LOW);
        assertThat(RiskLevelEvaluator.evaluate(null, null, null)).isEqualTo(RiskTier.LOW);
    }

    @Test
    void mergeOverridesOnlyGivenKeys() {
        RiskLimits defaults = RiskLimits.defaults();
        RiskLimits overrides = new RiskLimits(Map.of(
                RiskLimits.MAX_RISK_PCT, TieredLimit.of("1", "2", "4", "REJECT")));

        RiskLimits merged = defaults.merge(overrides);

        assertThat(merged.value(RiskLimits.MAX_RISK_PCT, RiskTier.MEDIUM)).isEqualByComparingTo("2");
        assertThat(merged.value(RiskLimits.MAX_ORDERS_PER_DAY, RiskTier.MEDIUM)).isEqualByComparingTo("20");
        // 原对象不被修改
        assertThat(defaults.value(RiskLimits.MAX_RISK_PCT, RiskTier.MEDIUM)).isEqualByComparingTo("3");
    }

    @Test
    void defaultsMatchDesignMatrix() {
        RiskLimits limits = RiskLimits.defaults();
        assertThat(limits.value(RiskLimits.MAX_RISK_PCT, RiskTier.LOW)).isEqualByComparingTo("2");
        assertThat(limits.value(RiskLimits.MAX_RISK_PCT, RiskTier.HIGH)).isEqualByComparingTo("5");
        assertThat(limits.value(RiskLimits.MAX_TOTAL_EXPOSURE, RiskTier.MEDIUM)).isEqualByComparingTo("2.0");
        assertThat(limits.value(RiskLimits.DAILY_LOSS_PCT, RiskTier.HIGH)).isEqualByComparingTo("8");
        assertThat(limits.action(RiskLimits.DAILY_LOSS_PCT)).isEqualTo("KILL_SWITCH");
    }
}
