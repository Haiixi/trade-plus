package com.tradepulse.marketdata.indicator;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.tradepulse.marketdata.service.IndicatorService;

class RsiCalculatorTest {

    @Test
    void risingSeries_rsiApproaches100() {
        List<IndicatorBar> bars = new ArrayList<>();
        Instant t0 = Instant.parse("2026-01-01T00:00:00Z");
        for (int i = 0; i < 40; i++) {
            BigDecimal close = BigDecimal.valueOf(10 + i);
            bars.add(new IndicatorBar(t0.plusSeconds(i * 86400L), close, close, close, close));
        }
        List<RsiCalculator.RsiPoint> points = RsiCalculator.compute(bars);
        assertThat(points).isNotEmpty();
        BigDecimal last = points.get(points.size() - 1).values().get("rsi");
        assertThat(last).isNotNull();
        assertThat(last.doubleValue()).isGreaterThan(90);
    }

    @Test
    void parseIndicators_acceptsCommonAliases() {
        assertThat(IndicatorService.parseIndicators("SMA,RSI"))
                .containsExactlyInAnyOrder(IndicatorType.MA, IndicatorType.RSI);
        assertThat(IndicatorService.parseIndicators("EMA"))
                .containsExactly(IndicatorType.EMA);
        assertThat(IndicatorService.parseIndicators("bb,bollinger"))
                .containsExactly(IndicatorType.BOLL);
        assertThat(IndicatorService.parseIndicators("MA,EMA,BOLL,MACD,KDJ,RSI"))
                .containsExactlyInAnyOrder(
                        IndicatorType.MA,
                        IndicatorType.EMA,
                        IndicatorType.BOLL,
                        IndicatorType.MACD,
                        IndicatorType.KDJ,
                        IndicatorType.RSI);
    }
}
