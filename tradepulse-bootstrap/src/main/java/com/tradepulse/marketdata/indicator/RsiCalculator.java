package com.tradepulse.marketdata.indicator;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Wilder RSI(14). First average uses SMA of gains/losses over the period; then Wilder
 * smoothing. Output key {@code rsi}.
 */
public final class RsiCalculator {

    private static final int SCALE = 18;
    private static final BigDecimal HUNDRED = BigDecimal.valueOf(100);

    private RsiCalculator() {}

    public record RsiPoint(Instant openTime, Map<String, BigDecimal> values) {}

    public static List<RsiPoint> compute(List<IndicatorBar> barsOrdered) {
        return compute(barsOrdered, IndicatorParams.RSI_PERIOD);
    }

    /** 参数化 Wilder RSI：首段 SMA 播种，其后 Wilder 平滑，输出 key {@code rsi}。 */
    public static List<RsiPoint> compute(List<IndicatorBar> barsOrdered, int period) {
        List<RsiPoint> points = new ArrayList<>();
        if (barsOrdered == null || barsOrdered.size() <= period) {
            return points;
        }

        BigDecimal avgGain = BigDecimal.ZERO;
        BigDecimal avgLoss = BigDecimal.ZERO;
        for (int i = 1; i <= period; i++) {
            BigDecimal change = barsOrdered.get(i).close().subtract(barsOrdered.get(i - 1).close());
            if (change.signum() >= 0) {
                avgGain = avgGain.add(change);
            } else {
                avgLoss = avgLoss.add(change.negate());
            }
        }
        avgGain = avgGain.divide(BigDecimal.valueOf(period), SCALE, RoundingMode.HALF_UP);
        avgLoss = avgLoss.divide(BigDecimal.valueOf(period), SCALE, RoundingMode.HALF_UP);

        points.add(new RsiPoint(barsOrdered.get(period).openTime(), Map.of("rsi", rsi(avgGain, avgLoss))));

        for (int i = period + 1; i < barsOrdered.size(); i++) {
            BigDecimal change = barsOrdered.get(i).close().subtract(barsOrdered.get(i - 1).close());
            BigDecimal gain = change.signum() > 0 ? change : BigDecimal.ZERO;
            BigDecimal loss = change.signum() < 0 ? change.negate() : BigDecimal.ZERO;
            avgGain =
                    avgGain
                            .multiply(BigDecimal.valueOf(period - 1L))
                            .add(gain)
                            .divide(BigDecimal.valueOf(period), SCALE, RoundingMode.HALF_UP);
            avgLoss =
                    avgLoss
                            .multiply(BigDecimal.valueOf(period - 1L))
                            .add(loss)
                            .divide(BigDecimal.valueOf(period), SCALE, RoundingMode.HALF_UP);
            Map<String, BigDecimal> values = new LinkedHashMap<>();
            values.put("rsi", rsi(avgGain, avgLoss));
            points.add(new RsiPoint(barsOrdered.get(i).openTime(), values));
        }
        return points;
    }

    private static BigDecimal rsi(BigDecimal avgGain, BigDecimal avgLoss) {
        if (avgLoss.signum() == 0) {
            return HUNDRED;
        }
        if (avgGain.signum() == 0) {
            return BigDecimal.ZERO;
        }
        BigDecimal rs = avgGain.divide(avgLoss, SCALE, RoundingMode.HALF_UP);
        return HUNDRED.subtract(
                        HUNDRED.divide(BigDecimal.ONE.add(rs), SCALE, RoundingMode.HALF_UP))
                .stripTrailingZeros();
    }
}
