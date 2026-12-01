package com.tradepulse.marketdata.indicator;

import java.math.BigDecimal;
import java.math.MathContext;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Bollinger Bands(20, 2): mid=SMA, upper/lower = mid ± 2 * population stddev.
 * Formula aligned with common charting defaults (e.g. TradingView / TA-Lib style).
 */
public final class BollCalculator {

    private static final int SCALE = 18;
    private static final MathContext SQRT_CTX = new MathContext(18, RoundingMode.HALF_UP);

    private BollCalculator() {}

    public static List<BollPoint> compute(List<IndicatorBar> barsOrdered) {
        return compute(barsOrdered, IndicatorParams.BOLL_PERIOD, IndicatorParams.BOLL_MULT);
    }

    /** 参数化 BOLL：mid=SMA(period)，upper/lower = mid ± mult * 总体标准差。 */
    public static List<BollPoint> compute(List<IndicatorBar> barsOrdered, int period, double mult) {
        List<BollPoint> points = new ArrayList<>();
        if (barsOrdered == null || barsOrdered.size() < period) {
            return points;
        }
        BigDecimal multDecimal = BigDecimal.valueOf(mult);
        for (int i = period - 1; i < barsOrdered.size(); i++) {
            BigDecimal mid = sma(barsOrdered, i, period);
            BigDecimal std = populationStdDev(barsOrdered, i, period, mid);
            BigDecimal band = std.multiply(multDecimal);
            Map<String, BigDecimal> values = new LinkedHashMap<>();
            values.put("mid", mid);
            values.put("upper", mid.add(band).stripTrailingZeros());
            values.put("lower", mid.subtract(band).stripTrailingZeros());
            points.add(new BollPoint(barsOrdered.get(i).openTime(), values));
        }
        return points;
    }

    private static BigDecimal sma(List<IndicatorBar> bars, int endInclusive, int period) {
        BigDecimal sum = BigDecimal.ZERO;
        for (int j = endInclusive - period + 1; j <= endInclusive; j++) {
            sum = sum.add(bars.get(j).close());
        }
        return sum.divide(BigDecimal.valueOf(period), SCALE, RoundingMode.HALF_UP).stripTrailingZeros();
    }

    private static BigDecimal populationStdDev(
            List<IndicatorBar> bars, int endInclusive, int period, BigDecimal mean) {
        BigDecimal varianceSum = BigDecimal.ZERO;
        for (int j = endInclusive - period + 1; j <= endInclusive; j++) {
            BigDecimal diff = bars.get(j).close().subtract(mean);
            varianceSum = varianceSum.add(diff.multiply(diff));
        }
        BigDecimal variance =
                varianceSum.divide(BigDecimal.valueOf(period), SCALE, RoundingMode.HALF_UP);
        if (variance.signum() == 0) {
            return BigDecimal.ZERO;
        }
        return variance.sqrt(SQRT_CTX).setScale(SCALE, RoundingMode.HALF_UP).stripTrailingZeros();
    }
}
