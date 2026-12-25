package com.tradepulse.marketdata.indicator;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * MACD(12,26,9): DIF=EMA12-EMA26, DEA=EMA(DIF,9), hist=DIF-DEA.
 * EMA seeded with SMA of the first period (common TA convention).
 */
public final class MacdCalculator {

    private static final int SCALE = 18;

    private MacdCalculator() {}

    public static List<MacdPoint> compute(List<IndicatorBar> barsOrdered) {
        return compute(
                barsOrdered,
                IndicatorParams.MACD_FAST,
                IndicatorParams.MACD_SLOW,
                IndicatorParams.MACD_SIGNAL);
    }

    /**
     * 参数化 MACD：DIF=EMA(fast)−EMA(slow)，DEA=EMA(DIF,signal)，hist=DIF−DEA。
     * warmup = max(fast, slow) + signal − 1（DIF 从 max(fast,slow)−1 起有效）。
     */
    public static List<MacdPoint> compute(
            List<IndicatorBar> barsOrdered, int fast, int slow, int signal) {
        List<MacdPoint> points = new ArrayList<>();
        int difStart = Math.max(fast, slow) - 1;
        if (barsOrdered == null || barsOrdered.size() < difStart + signal) {
            return points;
        }

        BigDecimal[] closes = new BigDecimal[barsOrdered.size()];
        for (int i = 0; i < barsOrdered.size(); i++) {
            closes[i] = barsOrdered.get(i).close();
        }

        BigDecimal[] emaFast = emaSeries(closes, fast);
        BigDecimal[] emaSlow = emaSeries(closes, slow);

        BigDecimal[] dif = new BigDecimal[barsOrdered.size()];
        for (int i = difStart; i < barsOrdered.size(); i++) {
            dif[i] = emaFast[i].subtract(emaSlow[i]);
        }

        BigDecimal[] difSeries = new BigDecimal[barsOrdered.size() - difStart];
        for (int i = 0; i < difSeries.length; i++) {
            difSeries[i] = dif[difStart + i];
        }
        BigDecimal[] deaOnDif = emaSeries(difSeries, signal);

        for (int i = 0; i < deaOnDif.length; i++) {
            if (deaOnDif[i] == null) {
                continue;
            }
            int barIndex = difStart + i;
            BigDecimal difVal = scale(dif[barIndex]);
            BigDecimal deaVal = scale(deaOnDif[i]);
            BigDecimal histVal = scale(dif[barIndex].subtract(deaOnDif[i]));
            Map<String, BigDecimal> values = new LinkedHashMap<>();
            values.put("dif", difVal);
            values.put("dea", deaVal);
            values.put("hist", histVal);
            points.add(new MacdPoint(barsOrdered.get(barIndex).openTime(), values));
        }
        return points;
    }

    /** Returns array aligned with input; null until SMA seed at period-1, then EMA thereafter. */
    static BigDecimal[] emaSeries(BigDecimal[] values, int period) {
        BigDecimal[] out = new BigDecimal[values.length];
        if (values.length < period) {
            return out;
        }
        BigDecimal sum = BigDecimal.ZERO;
        for (int i = 0; i < period; i++) {
            sum = sum.add(values[i]);
        }
        BigDecimal ema = sum.divide(BigDecimal.valueOf(period), SCALE, RoundingMode.HALF_UP);
        out[period - 1] = ema;
        BigDecimal k =
                BigDecimal.valueOf(2).divide(BigDecimal.valueOf(period + 1L), SCALE, RoundingMode.HALF_UP);
        BigDecimal oneMinusK = BigDecimal.ONE.subtract(k);
        for (int i = period; i < values.length; i++) {
            // Round every step: without this the scale grows by ~18 digits per bar and
            // full-history recompute degenerates into huge-BigInteger math (CPU/OOM blowup).
            ema = values[i]
                    .multiply(k)
                    .add(ema.multiply(oneMinusK))
                    .setScale(SCALE, RoundingMode.HALF_UP);
            out[i] = ema;
        }
        return out;
    }

    private static BigDecimal scale(BigDecimal value) {
        return value.setScale(SCALE, RoundingMode.HALF_UP).stripTrailingZeros();
    }
}
