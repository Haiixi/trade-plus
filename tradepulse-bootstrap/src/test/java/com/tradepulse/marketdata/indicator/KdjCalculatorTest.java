package com.tradepulse.marketdata.indicator;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;

class KdjCalculatorTest {

    @Test
    void compute_scaleStaysBoundedOverLongHistory() {
        // Regression: K/D smoothing used to skip setScale, compounding ~18 digits of
        // scale per bar; full-history recompute then exploded into huge BigInteger math.
        int n = 5_000;
        Instant base = Instant.parse("2026-01-01T00:00:00Z");
        List<IndicatorBar> bars = new ArrayList<>(n);
        for (int i = 0; i < n; i++) {
            BigDecimal close = BigDecimal.valueOf(10_000L + (i % 211)).movePointLeft(2);
            BigDecimal high = close.add(BigDecimal.valueOf(5).movePointLeft(2));
            BigDecimal low = close.subtract(BigDecimal.valueOf(7).movePointLeft(2));
            bars.add(new IndicatorBar(base.plusSeconds(i * 60L), close, high, low, close));
        }

        List<KdjPoint> points = KdjCalculator.compute(bars);

        assertThat(points).hasSize(n - 8);
        for (KdjPoint point : points) {
            assertThat(point.values().get("k").scale()).isLessThanOrEqualTo(20);
            assertThat(point.values().get("d").scale()).isLessThanOrEqualTo(20);
            assertThat(point.values().get("j").scale()).isLessThanOrEqualTo(24);
        }
    }
}
