package com.tradepulse.marketdata.indicator;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * KDJ(9,3,3): RSV=(C-Ln)/(Hn-Ln)*100; K=2/3*Kprev+1/3*RSV; D=2/3*Dprev+1/3*K; J=3K-2D.
 * Initial K/D = 50 (common CN market convention).
 */
public final class KdjCalculator {

    private static final int SCALE = 18;
    private static final BigDecimal HUNDRED = BigDecimal.valueOf(100);
    private static final BigDecimal TWO_THIRDS =
            new BigDecimal("2").divide(new BigDecimal("3"), SCALE, RoundingMode.HALF_UP);
    private static final BigDecimal ONE_THIRD =
            BigDecimal.ONE.divide(new BigDecimal("3"), SCALE, RoundingMode.HALF_UP);

    private KdjCalculator() {}

    public static List<KdjPoint> compute(List<IndicatorBar> barsOrdered) {
        List<KdjPoint> points = new ArrayList<>();
        int period = IndicatorParams.KDJ_PERIOD;
        if (barsOrdered == null || barsOrdered.size() < period) {
            return points;
        }

        BigDecimal k = new BigDecimal("50");
        BigDecimal d = new BigDecimal("50");
        for (int i = period - 1; i < barsOrdered.size(); i++) {
            BigDecimal highest = barsOrdered.get(i - period + 1).high();
            BigDecimal lowest = barsOrdered.get(i - period + 1).low();
            for (int j = i - period + 2; j <= i; j++) {
                highest = highest.max(barsOrdered.get(j).high());
                lowest = lowest.min(barsOrdered.get(j).low());
            }
            BigDecimal close = barsOrdered.get(i).close();
            BigDecimal range = highest.subtract(lowest);
            BigDecimal rsv;
            if (range.signum() == 0) {
                rsv = new BigDecimal("50");
            } else {
                rsv = close.subtract(lowest)
                        .divide(range, SCALE, RoundingMode.HALF_UP)
                        .multiply(HUNDRED);
            }
            // Round every step: unrounded smoothing compounds scale by ~18 digits per bar
            // and full-history recompute degenerates into huge-BigInteger math.
            k = TWO_THIRDS.multiply(k).add(ONE_THIRD.multiply(rsv)).setScale(SCALE, RoundingMode.HALF_UP);
            d = TWO_THIRDS.multiply(d).add(ONE_THIRD.multiply(k)).setScale(SCALE, RoundingMode.HALF_UP);
            BigDecimal j = k.multiply(BigDecimal.valueOf(3)).subtract(d.multiply(BigDecimal.valueOf(2)));

            Map<String, BigDecimal> values = new LinkedHashMap<>();
            values.put("k", scale(k));
            values.put("d", scale(d));
            values.put("j", scale(j));
            points.add(new KdjPoint(barsOrdered.get(i).openTime(), values));
        }
        return points;
    }

    private static BigDecimal scale(BigDecimal value) {
        return value.setScale(SCALE, RoundingMode.HALF_UP).stripTrailingZeros();
    }
}
