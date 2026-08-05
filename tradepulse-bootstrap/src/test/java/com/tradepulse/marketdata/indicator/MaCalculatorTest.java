package com.tradepulse.marketdata.indicator;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;

class MaCalculatorTest {

    @Test
    void compute_omitsPointsUntilWindowFilled_andEmitsMa5FromFifthBar() {
        List<IndicatorBar> bars = closes(
                "10", "11", "12", "13", "14", // ma5 at bar5 = 12
                "15", "16", "17", "18", "19"); // ma10 at bar10 = 14.5

        List<MaPoint> points = MaCalculator.compute(bars);

        assertThat(points).hasSize(6);
        assertThat(points.get(0).openTime()).isEqualTo(Instant.parse("2026-01-05T00:00:00Z"));
        assertThat(points.get(0).values()).containsEntry("ma5", new BigDecimal("12"));
        assertThat(points.get(0).values()).doesNotContainKey("ma10");
        assertThat(points.get(0).values()).doesNotContainKey("ma20");

        MaPoint bar10 = points.get(5);
        assertThat(bar10.openTime()).isEqualTo(Instant.parse("2026-01-10T00:00:00Z"));
        assertThat(bar10.values()).containsEntry("ma5", new BigDecimal("17"));
        assertThat(bar10.values()).containsEntry("ma10", new BigDecimal("14.5"));
        assertThat(bar10.values()).doesNotContainKey("ma20");
    }

    @Test
    void compute_includesMa20FromTwentiethBar() {
        List<IndicatorBar> bars = new ArrayList<>();
        for (int i = 1; i <= 20; i++) {
            bars.add(new IndicatorBar(
                    Instant.parse("2026-01-%02dT00:00:00Z".formatted(i)),
                    BigDecimal.valueOf(i),
                    BigDecimal.valueOf(i),
                    BigDecimal.valueOf(i),
                    BigDecimal.valueOf(i)));
        }

        List<MaPoint> points = MaCalculator.compute(bars);

        assertThat(points).hasSize(16);
        MaPoint last = points.get(points.size() - 1);
        assertThat(last.openTime()).isEqualTo(Instant.parse("2026-01-20T00:00:00Z"));
        // SMA(1..20) = 10.5
        assertThat(last.values()).containsEntry("ma20", new BigDecimal("10.5"));
        assertThat(last.values()).containsKeys("ma5", "ma10", "ma20");
    }

    private static List<IndicatorBar> closes(String... closes) {
        List<IndicatorBar> bars = new ArrayList<>();
        for (int i = 0; i < closes.length; i++) {
            BigDecimal c = new BigDecimal(closes[i]);
            bars.add(new IndicatorBar(
                    Instant.parse("2026-01-%02dT00:00:00Z".formatted(i + 1)), c, c, c, c));
        }
        return bars;
    }
}
