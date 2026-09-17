package com.tradepulse.marketdata.indicator;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;

class MacdCalculatorTest {

    @Test
    void compute_omitsPointsUntilDeaAvailable() {
        List<IndicatorBar> bars = sequentialCloses(40, 100);

        List<MacdPoint> points = MacdCalculator.compute(bars);

        assertThat(points).isNotEmpty();
        // First DIF at bar 26 (index 25); DEA seeded after 9 DIFs → index 33
        assertThat(points.get(0).openTime()).isEqualTo(bars.get(33).openTime());
        assertThat(points.get(0).values()).containsKeys("dif", "dea", "hist");

        MacdPoint last = points.get(points.size() - 1);
        BigDecimal dif = last.values().get("dif");
        BigDecimal dea = last.values().get("dea");
        BigDecimal hist = last.values().get("hist");
        assertThat(hist.setScale(8, RoundingMode.HALF_UP))
                .isEqualByComparingTo(dif.subtract(dea).setScale(8, RoundingMode.HALF_UP));
    }

    @Test
    void emaSeries_scaleStaysBoundedOverLongHistory() {
        // Regression: the smoothing loop used to skip setScale, so scale grew ~18 digits
        // per bar; a year of 5m bars (134k) exploded into million-digit BigIntegers (OOM).
        int n = 5_000;
        BigDecimal[] closes = new BigDecimal[n];
        for (int i = 0; i < n; i++) {
            closes[i] = BigDecimal.valueOf(50_000L + (i % 97)).movePointLeft(2);
        }

        BigDecimal[] ema = MacdCalculator.emaSeries(closes, 12);

        for (int i = 11; i < n; i++) {
            assertThat(ema[i].scale()).isLessThanOrEqualTo(20);
        }
        // Rounding each step must not drift the value away from a higher-precision
        // (but still bounded) reference beyond the 18-digit working precision.
        BigDecimal k = BigDecimal.valueOf(2).divide(BigDecimal.valueOf(13), 18, RoundingMode.HALF_UP);
        BigDecimal oneMinusK = BigDecimal.ONE.subtract(k);
        BigDecimal reference = ema[11];
        for (int i = 12; i < n; i++) {
            reference = closes[i]
                    .multiply(k)
                    .add(reference.multiply(oneMinusK))
                    .setScale(30, RoundingMode.HALF_UP);
        }
        assertThat(ema[n - 1].setScale(10, RoundingMode.HALF_UP))
                .isEqualByComparingTo(reference.setScale(10, RoundingMode.HALF_UP));
    }

    private static List<IndicatorBar> sequentialCloses(int n, int start) {
        Instant base = Instant.parse("2026-01-01T00:00:00Z");
        List<IndicatorBar> bars = new ArrayList<>();
        for (int i = 0; i < n; i++) {
            BigDecimal c = BigDecimal.valueOf(start + i);
            bars.add(new IndicatorBar(base.plusSeconds(i * 86400L), c, c, c, c));
        }
        return bars;
    }
}
