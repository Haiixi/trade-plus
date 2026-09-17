package com.tradepulse.marketdata.indicator;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;

class EmaCalculatorTest {

    @Test
    void constantSeries_emaEqualsConstant() {
        List<IndicatorBar> bars = new ArrayList<>();
        Instant t0 = Instant.parse("2026-01-01T00:00:00Z");
        for (int i = 0; i < 30; i++) {
            bars.add(new IndicatorBar(t0.plusSeconds(i * 86400L), BigDecimal.TEN, BigDecimal.TEN, BigDecimal.TEN, BigDecimal.TEN));
        }
        List<EmaPoint> points = EmaCalculator.compute(bars);
        assertThat(points).hasSize(30 - IndicatorParams.MA_FAST + 1);
        EmaPoint last = points.get(points.size() - 1);
        assertThat(last.values().get("ema5")).isEqualByComparingTo(BigDecimal.TEN);
        assertThat(last.values().get("ema10")).isEqualByComparingTo(BigDecimal.TEN);
        assertThat(last.values().get("ema20")).isEqualByComparingTo(BigDecimal.TEN);
    }

    @Test
    void risingSeries_emaLagsBelowLatestClose() {
        List<IndicatorBar> bars = new ArrayList<>();
        Instant t0 = Instant.parse("2026-01-01T00:00:00Z");
        for (int i = 0; i < 50; i++) {
            BigDecimal close = BigDecimal.valueOf(100 + i);
            bars.add(new IndicatorBar(t0.plusSeconds(i * 86400L), close, close, close, close));
        }
        List<EmaPoint> points = EmaCalculator.compute(bars);
        EmaPoint last = points.get(points.size() - 1);
        BigDecimal latestClose = BigDecimal.valueOf(149);
        assertThat(last.values().get("ema5")).isLessThan(latestClose);
        assertThat(last.values().get("ema20")).isLessThan(last.values().get("ema5"));
        // 快线更贴近现价：ema5 > ema10 > ema20
        assertThat(last.values().get("ema10")).isLessThan(last.values().get("ema5"));
        assertThat(last.values().get("ema10")).isGreaterThan(last.values().get("ema20"));
    }

    @Test
    void warmup_ema10MissingBeforeWindow() {
        List<IndicatorBar> bars = new ArrayList<>();
        Instant t0 = Instant.parse("2026-01-01T00:00:00Z");
        for (int i = 0; i < 12; i++) {
            BigDecimal close = BigDecimal.valueOf(10 + i);
            bars.add(new IndicatorBar(t0.plusSeconds(i * 86400L), close, close, close, close));
        }
        List<EmaPoint> points = EmaCalculator.compute(bars);
        // 首点只有 ema5
        assertThat(points.get(0).values()).containsOnlyKeys("ema5");
        // ema20 暖机不足，任何点都不应有
        for (EmaPoint p : points) {
            assertThat(p.values()).doesNotContainKey("ema20");
        }
    }
}
