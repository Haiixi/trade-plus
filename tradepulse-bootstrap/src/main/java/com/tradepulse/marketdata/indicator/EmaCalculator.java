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

    /** 默认参数 EMA(5/10/20)（与参数化重载共用同一实现，行为不变）。 */
    public static List<EmaPoint> compute(List<IndicatorBar> barsOrdered) {
        return compute(
                barsOrdered,
                IndicatorParams.MA_FAST,
                IndicatorParams.MA_MID,
                IndicatorParams.MA_SLOW);
    }

    /**
     * 参数化 EMA：输出 key 保持 {@code ema5}/{@code ema10}/{@code ema20} 契约不变（分别对应
     * fast/mid/slow）；各 key 在满足 {@code i + 1 >= period} 时输出（EMA 以 SMA 播种）。
     */
    public static List<EmaPoint> compute(List<IndicatorBar> barsOrdered, int fast, int mid, int slow) {
        List<EmaPoint> points = new ArrayList<>();
        if (barsOrdered == null || barsOrdered.isEmpty()) {
            return points;
        }

        BigDecimal[] closes = new BigDecimal[barsOrdered.size()];
        for (int i = 0; i < barsOrdered.size(); i++) {
            closes[i] = barsOrdered.get(i).close();
        }
        BigDecimal[] ema5 = MacdCalculator.emaSeries(closes, fast);
        BigDecimal[] ema10 = MacdCalculator.emaSeries(closes, mid);
        BigDecimal[] ema20 = MacdCalculator.emaSeries(closes, slow);

        int firstPeriod = Math.min(fast, Math.min(mid, slow));
        for (int i = firstPeriod - 1; i < barsOrdered.size(); i++) {
            Map<String, BigDecimal> values = new LinkedHashMap<>();
            if (i + 1 >= fast) {
                values.put("ema5", scale(ema5[i]));
            }
            if (i + 1 >= mid) {
                values.put("ema10", scale(ema10[i]));
            }
            if (i + 1 >= slow) {
                values.put("ema20", scale(ema20[i]));
            }
            if (values.isEmpty()) {
                continue;
            }
            points.add(new EmaPoint(barsOrdered.get(i).openTime(), values));
        }
        return points;
    }

    private static BigDecimal scale(BigDecimal value) {
        return value.setScale(SCALE, RoundingMode.HALF_UP).stripTrailingZeros();
    }
}
