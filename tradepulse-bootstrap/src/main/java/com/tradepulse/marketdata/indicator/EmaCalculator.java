package com.tradepulse.marketdata.indicator;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Exponential moving averages EMA(5/10/20), seeded with SMA of the first period (same convention
 * as {@link MacdCalculator}). Insufficient window → omit keys / omit early bars.
 */
public final class EmaCalculator {

    private static final int SCALE = 18;

    private EmaCalculator() {}

    public static List<EmaPoint> compute(List<IndicatorBar> barsOrdered) {
        List<EmaPoint> points = new ArrayList<>();
        if (barsOrdered == null || barsOrdered.size() < IndicatorParams.MA_FAST) {
            return points;
        }

        BigDecimal[] closes = new BigDecimal[barsOrdered.size()];
        for (int i = 0; i < barsOrdered.size(); i++) {
            closes[i] = barsOrdered.get(i).close();
        }
        BigDecimal[] ema5 = MacdCalculator.emaSeries(closes, IndicatorParams.MA_FAST);
        BigDecimal[] ema10 = MacdCalculator.emaSeries(closes, IndicatorParams.MA_MID);
        BigDecimal[] ema20 = MacdCalculator.emaSeries(closes, IndicatorParams.MA_SLOW);

        for (int i = IndicatorParams.MA_FAST - 1; i < barsOrdered.size(); i++) {
            Map<String, BigDecimal> values = new LinkedHashMap<>();
            values.put("ema5", scale(ema5[i]));
            if (i + 1 >= IndicatorParams.MA_MID) {
                values.put("ema10", scale(ema10[i]));
            }
            if (i + 1 >= IndicatorParams.MA_SLOW) {
                values.put("ema20", scale(ema20[i]));
            }
            points.add(new EmaPoint(barsOrdered.get(i).openTime(), values));
        }
        return points;
    }

    private static BigDecimal scale(BigDecimal value) {
        return value.setScale(SCALE, RoundingMode.HALF_UP).stripTrailingZeros();
    }
}
