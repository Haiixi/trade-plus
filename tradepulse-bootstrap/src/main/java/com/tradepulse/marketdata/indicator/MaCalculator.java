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

    /** 默认参数 MA(5/10/20)（与参数化重载共用同一实现，行为不变）。 */
    public static List<MaPoint> compute(List<IndicatorBar> barsOrdered) {
        return compute(
                barsOrdered,
                IndicatorParams.MA_FAST,
                IndicatorParams.MA_MID,
                IndicatorParams.MA_SLOW);
    }

    /**
     * 参数化 MA：输出 key 保持 {@code ma5}/{@code ma10}/{@code ma20} 契约不变（分别对应
     * fast/mid/slow）；各 key 在满足 {@code i + 1 >= period} 时输出，窗口不足的 key 省略。
     */
    public static List<MaPoint> compute(List<IndicatorBar> barsOrdered, int fast, int mid, int slow) {
        List<MaPoint> points = new ArrayList<>();
        if (barsOrdered == null || barsOrdered.isEmpty()) {
            return points;
        }
        int firstPeriod = Math.min(fast, Math.min(mid, slow));
        for (int i = firstPeriod - 1; i < barsOrdered.size(); i++) {
            Map<String, BigDecimal> values = new LinkedHashMap<>();
            if (i + 1 >= fast) {
                values.put("ma5", sma(barsOrdered, i, fast));
            }
            if (i + 1 >= mid) {
                values.put("ma10", sma(barsOrdered, i, mid));
            }
            if (i + 1 >= slow) {
                values.put("ma20", sma(barsOrdered, i, slow));
            }
            if (values.isEmpty()) {
                continue;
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
