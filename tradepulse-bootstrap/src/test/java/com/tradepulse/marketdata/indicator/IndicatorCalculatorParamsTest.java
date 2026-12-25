package com.tradepulse.marketdata.indicator;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;

import org.assertj.core.data.Offset;

/**
 * 需求 #8（纯 Java 单测，无 Spring/DB 依赖）：6 个基础指标计算器的参数化重载。
 * 默认无参 compute(bars) 必须与原常量行为逐点一致（契约不漂移）。
 */
class IndicatorCalculatorParamsTest {

    private static List<IndicatorBar> bars(int count) {
        List<IndicatorBar> bars = new ArrayList<>(count);
        Instant base = Instant.parse("2026-01-01T00:00:00Z");
        for (int i = 0; i < count; i++) {
            // 确定性单调序列：close = 10 + i，high = close + 1，low = close - 1
            BigDecimal close = BigDecimal.valueOf(10 + i);
            bars.add(new IndicatorBar(
                    base.plusSeconds(i * 86400L),
                    close,
                    close.add(BigDecimal.ONE),
                    close.subtract(BigDecimal.ONE),
                    close));
        }
        return bars;
    }

    private static BigDecimal smaOf(List<IndicatorBar> bars, int endInclusive, int period) {
        BigDecimal sum = BigDecimal.ZERO;
        for (int i = endInclusive - period + 1; i <= endInclusive; i++) {
            sum = sum.add(bars.get(i).close());
        }
        return sum.divide(BigDecimal.valueOf(period), 18, RoundingMode.HALF_UP);
    }

    @Test
    void ma_overload_keepsContractKeys_andMatchesWindowMath() {
        List<IndicatorBar> input = bars(120);
        List<MaPoint> points = MaCalculator.compute(input, 7, 25, 99);
        // fast=7 决定首个输出点（i=6），ma20(SLOW=99) 窗口不足 → 省略
        assertThat(points).hasSize(114);
        assertThat(points.get(0).values()).containsOnlyKeys("ma5");
        assertThat(points.get(0).values().get("ma5")).isEqualByComparingTo("13");
        // i=24 → mid=25 窗口就绪，key 仍是 ma10（契约稳定）
        assertThat(points.get(18).values()).containsOnlyKeys("ma5", "ma10");
        assertThat(points.get(18).values().get("ma10")).isEqualByComparingTo(smaOf(input, 24, 25));
        // 120 根时 slow=99 窗口在末点就绪 → 三线齐全
        assertThat(points.get(points.size() - 1).values()).containsOnlyKeys("ma5", "ma10", "ma20");
        assertThat(points.get(points.size() - 1).values().get("ma20"))
                .isEqualByComparingTo(smaOf(input, 119, 99));
        // 无参重载与 (5,10,20) 参数化完全一致
        assertThat(MaCalculator.compute(input)).isEqualTo(MaCalculator.compute(input, 5, 10, 20));
    }

    @Test
    void ema_overload_keepsContractKeys_andMatchesWindowMath() {
        List<IndicatorBar> input = bars(120);
        List<EmaPoint> points = EmaCalculator.compute(input, 3, 8, 50);
        assertThat(points.get(0).values()).containsOnlyKeys("ema5");
        // EMA 以首 period SMA 播种：i=2 时 ema5(EMA3) = SMA(3)
        assertThat(points.get(0).values().get("ema5")).isEqualByComparingTo(smaOf(input, 2, 3));
        // i=7 是 ema10(EMA8) 的播种点：恰为首 8 根的 SMA
        assertThat(points.get(5).values()).containsOnlyKeys("ema5", "ema10");
        assertThat(points.get(5).values().get("ema10")).isEqualByComparingTo(smaOf(input, 7, 8));
        assertThat(EmaCalculator.compute(input)).isEqualTo(EmaCalculator.compute(input, 5, 10, 20));
    }

    @Test
    void boll_overload_scalesWithPeriodAndMult() {
        List<IndicatorBar> input = bars(60);
        List<BollPoint> points = BollCalculator.compute(input, 5, 1.5);
        assertThat(points).hasSize(56);
        BollPoint first = points.get(0);
        BigDecimal mid = smaOf(input, 4, 5);
        assertThat(first.values().get("mid")).isEqualByComparingTo(mid);
        // 窗口 close=10..14，总体标准差 = sqrt(2) → band = 1.5*sqrt(2)
        BigDecimal band = first.values().get("upper").subtract(first.values().get("mid"));
        assertThat(band.doubleValue()).isCloseTo(1.5 * Math.sqrt(2.0), Offset.offset(1e-9));
        assertThat(first.values().get("lower"))
                .isEqualByComparingTo(first.values().get("mid").subtract(band));
        assertThat(BollCalculator.compute(input)).isEqualTo(BollCalculator.compute(input, 20, 2.0));
    }

    @Test
    void macd_overload_warmupUsesMaxFastSlow_andMatchesMath() {
        List<IndicatorBar> input = bars(60);
        List<MacdPoint> points = MacdCalculator.compute(input, 4, 8, 3);
        // difStart = max(4,8)-1 = 7；DEA=EMA(DIF,3) 播种于 difSeries[2] → 首点 bar 9
        // （最少需要 difStart+signal = 10+1 根才有输出，与默认参数 34 根阈值同一口径）
        assertThat(points).isNotEmpty();
        assertThat(points.get(0).openTime()).isEqualTo(input.get(9).openTime());
        MacdPoint first = points.get(0);
        assertThat(first.values().get("hist"))
                .isEqualByComparingTo(first.values().get("dif").subtract(first.values().get("dea")));
        assertThat(MacdCalculator.compute(input)).isEqualTo(MacdCalculator.compute(input, 12, 26, 9));
    }

    @Test
    void kdj_overload_smooth3_equalsLegacy_and_smooth1_tracksRsv() {
        List<IndicatorBar> input = bars(80);
        // kSmooth=3, dSmooth=3 → 与原 2/3 & 1/3 权重完全一致
        assertThat(KdjCalculator.compute(input)).isEqualTo(KdjCalculator.compute(input, 9, 3, 3));
        // kSmooth=1 → k = rsv（前值权重 0）；dSmooth=1 → d = k。
        // 首点窗口 close=14..18：rsv = (18-13)/(19-13)*100 = 5/6*100
        List<KdjPoint> points = KdjCalculator.compute(input, 5, 1, 1);
        assertThat(points.get(0).values().get("k"))
                .isEqualByComparingTo(new BigDecimal("83.3333333333333333"));
        assertThat(points.get(0).values().get("d"))
                .isEqualByComparingTo(points.get(0).values().get("k"));
    }

    @Test
    void rsi_overload_matchesSelectedPeriod() {
        List<IndicatorBar> input = bars(60);
        // 单调上涨序列：任意周期 RSI 恒为 100
        assertThat(RsiCalculator.compute(input, 7).get(0).values().get("rsi"))
                .isEqualByComparingTo(BigDecimal.valueOf(100));
        assertThat(RsiCalculator.compute(input)).isEqualTo(RsiCalculator.compute(input, 14));
        // period=5 → 首点提前到 bar 5
        assertThat(RsiCalculator.compute(input, 5).get(0).openTime())
                .isEqualTo(input.get(5).openTime());
    }

    @Test
    void paramsHash_overloads_stayDeterministicAcrossRuns() {
        List<IndicatorBar> input = bars(40);
        // 参数化重载重复调用结果稳定（幂等，无共享可变状态）
        assertThat(MaCalculator.compute(input, 3, 6, 9)).isEqualTo(MaCalculator.compute(input, 3, 6, 9));
        assertThat(KdjCalculator.compute(input, 5, 2, 4)).isEqualTo(KdjCalculator.compute(input, 5, 2, 4));
        assertThat(RsiCalculator.compute(input, 6)).isEqualTo(RsiCalculator.compute(input, 6));
    }
}
