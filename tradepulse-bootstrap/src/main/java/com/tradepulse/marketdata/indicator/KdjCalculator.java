package com.tradepulse.marketdata.indicator;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * KDJ(9,3,3): RSV=(C-Ln)/(Hn-Ln)*100; K=(kSmooth-1)/kSmooth*Kprev + 1/kSmooth*RSV;
 * D=(dSmooth-1)/dSmooth*Dprev + 1/dSmooth*K; J=3K-2D. Initial K/D = 50 (CN convention).
 * kSmooth=dSmooth=3 时与经典 2/3 & 1/3 权重完全一致。
 */
public final class KdjCalculator {

    private static final int SCALE = 18;
    private static final BigDecimal HUNDRED = BigDecimal.valueOf(100);

    private KdjCalculator() {}

    /** 默认参数 KDJ(9,3,3)（与参数化重载共用同一实现，行为不变）。 */
    public static List<KdjPoint> compute(List<IndicatorBar> barsOrdered) {
        return compute(
                barsOrdered, IndicatorParams.KDJ_PERIOD, IndicatorParams.KDJ_SIGNAL, IndicatorParams.KDJ_SIGNAL);
    }

    /** 参数化 KDJ：k/d 平滑权重 1/n，n=kSmooth/dSmooth；初值 50。 */
    public static List<KdjPoint> compute(
            List<IndicatorBar> barsOrdered, int period, int kSmooth, int dSmooth) {
        List<KdjPoint> points = new ArrayList<>();
        if (barsOrdered == null || barsOrdered.size() < period) {
            return points;
        }
        BigDecimal kWeightPrev = weight(kSmooth - 1, kSmooth);
        BigDecimal kWeightRsv = BigDecimal.ONE.divide(BigDecimal.valueOf(kSmooth), SCALE, RoundingMode.HALF_UP);
        BigDecimal dWeightPrev = weight(dSmooth - 1, dSmooth);
        BigDecimal dWeightK = BigDecimal.ONE.divide(BigDecimal.valueOf(dSmooth), SCALE, RoundingMode.HALF_UP);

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
            k = kWeightPrev.multiply(k).add(kWeightRsv.multiply(rsv)).setScale(SCALE, RoundingMode.HALF_UP);
            d = dWeightPrev.multiply(d).add(dWeightK.multiply(k)).setScale(SCALE, RoundingMode.HALF_UP);
            BigDecimal j = k.multiply(BigDecimal.valueOf(3)).subtract(d.multiply(BigDecimal.valueOf(2)));

            Map<String, BigDecimal> values = new LinkedHashMap<>();
            values.put("k", scale(k));
            values.put("d", scale(d));
            values.put("j", scale(j));
            points.add(new KdjPoint(barsOrdered.get(i).openTime(), values));
        }
        return points;
    }

    private static BigDecimal weight(int numerator, int denominator) {
        return BigDecimal.valueOf(numerator)
                .divide(BigDecimal.valueOf(denominator), SCALE, RoundingMode.HALF_UP);
    }

    private static BigDecimal scale(BigDecimal value) {
        return value.setScale(SCALE, RoundingMode.HALF_UP).stripTrailingZeros();
    }
}
