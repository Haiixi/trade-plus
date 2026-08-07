package com.tradepulse.marketdata.support;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.time.temporal.WeekFields;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Function;

import com.tradepulse.marketdata.domain.Candle;

/**
 * Builds higher-timeframe OHLCV bars from ascending daily candles.
 *
 * <p>Week buckets use ISO weeks (Monday start). Month/year use calendar UTC date of {@code
 * open_time}.
 */
public final class CandleAggregator {

    private static final String SOURCE = "AGGREGATED_1D";
    private static final WeekFields ISO = WeekFields.ISO;

    private CandleAggregator() {}

    public static boolean isDerivedInterval(String interval) {
        return "1w".equals(interval) || "1M".equals(interval) || "1y".equals(interval);
    }

    public static List<Candle> aggregate(List<Candle> dailyAsc, String targetInterval) {
        if (dailyAsc == null || dailyAsc.isEmpty()) {
            return List.of();
        }
        Function<LocalDate, String> bucketKey =
                switch (targetInterval) {
                    case "1w" -> d -> d.get(ISO.weekBasedYear()) + "-W" + d.get(ISO.weekOfWeekBasedYear());
                    case "1M" -> d -> d.getYear() + "-" + d.getMonthValue();
                    case "1y" -> d -> String.valueOf(d.getYear());
                    default ->
                            throw new IllegalArgumentException(
                                    "unsupported aggregate interval: " + targetInterval);
                };

        Map<String, List<Candle>> groups = new LinkedHashMap<>();
        for (Candle c : dailyAsc) {
            LocalDate day = LocalDate.ofInstant(c.getOpenTime(), ZoneOffset.UTC);
            groups.computeIfAbsent(bucketKey.apply(day), k -> new ArrayList<>()).add(c);
        }

        List<Candle> out = new ArrayList<>(groups.size());
        Instant createdAt = Instant.now();
        for (List<Candle> group : groups.values()) {
            group.sort(Comparator.comparing(Candle::getOpenTime));
            Candle first = group.get(0);
            Candle last = group.get(group.size() - 1);
            BigDecimal high = first.getHigh();
            BigDecimal low = first.getLow();
            BigDecimal volume = BigDecimal.ZERO;
            Instant asOf = first.getAsOf();
            for (Candle c : group) {
                if (c.getHigh().compareTo(high) > 0) {
                    high = c.getHigh();
                }
                if (c.getLow().compareTo(low) < 0) {
                    low = c.getLow();
                }
                volume = volume.add(c.getVolume());
                if (c.getAsOf().isAfter(asOf)) {
                    asOf = c.getAsOf();
                }
            }
            out.add(
                    new Candle(
                            first.getInstrumentId(),
                            first.getVenue(),
                            targetInterval,
                            first.getOpenTime(),
                            first.getOpen(),
                            high,
                            low,
                            last.getClose(),
                            volume,
                            SOURCE,
                            asOf,
                            createdAt));
        }
        return out;
    }

    /** How many daily bars to fetch so that {@code limit} higher-TF bars can be formed. */
    public static int dailySourceLimit(String targetInterval, int limit) {
        int safe = Math.max(limit, 1);
        int multiplied =
                switch (targetInterval) {
                    case "1w" -> safe * 7;
                    case "1M" -> safe * 31;
                    case "1y" -> safe * 366;
                    default -> safe;
                };
        return Math.min(Math.max(multiplied, safe), 20_000);
    }
}
