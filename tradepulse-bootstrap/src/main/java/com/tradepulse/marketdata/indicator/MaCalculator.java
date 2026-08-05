package com.tradepulse.marketdata.indicator;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Simple moving averages MA(5/10/20). Insufficient window → omit keys / omit early bars. */
public final class MaCalculator {

    private static final int SCALE = 18;

    private MaCalculator() {}

    public static List<MaPoint> compute(List<IndicatorBar> barsOrdered) {
        List<MaPoint> points = new ArrayList<>();
        if (barsOrdered == null || barsOrdered.size() < IndicatorParams.MA_FAST) {
            return points;
        }
        for (int i = IndicatorParams.MA_FAST - 1; i < barsOrdered.size(); i++) {
            Map<String, BigDecimal> values = new LinkedHashMap<>();
            values.put("ma5", sma(barsOrdered, i, IndicatorParams.MA_FAST));
            if (i + 1 >= IndicatorParams.MA_MID) {
                values.put("ma10", sma(barsOrdered, i, IndicatorParams.MA_MID));
            }
            if (i + 1 >= IndicatorParams.MA_SLOW) {
                values.put("ma20", sma(barsOrdered, i, IndicatorParams.MA_SLOW));
            }
            points.add(new MaPoint(barsOrdered.get(i).openTime(), values));
        }
        return points;
    }

    private static BigDecimal sma(List<IndicatorBar> bars, int endInclusive, int period) {
        BigDecimal sum = BigDecimal.ZERO;
        for (int i = endInclusive - period + 1; i <= endInclusive; i++) {
            sum = sum.add(bars.get(i).close());
        }
        return sum.divide(BigDecimal.valueOf(period), SCALE, RoundingMode.HALF_UP).stripTrailingZeros();
    }
}
