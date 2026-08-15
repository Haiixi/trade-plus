package com.tradepulse.marketdata.ingest;

import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.DayOfWeek;
import java.time.Duration;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.time.ZonedDateTime;
import java.time.temporal.ChronoUnit;
import java.time.temporal.TemporalAdjusters;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.ResultSetExtractor;
import org.springframework.stereotype.Service;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.support.CandleNotifyPublisher;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class BinanceFuturesCandleRollupService {

    private static final String SOURCE = "AGGREGATED_5M";
    private static final List<RollupSpec> INTRADAY_CHAIN = List.of(
            new RollupSpec("5m", "15m", Duration.ofMinutes(5)),
            new RollupSpec("15m", "1h", Duration.ofMinutes(15)),
            new RollupSpec("1h", "4h", Duration.ofHours(1)),
            new RollupSpec("4h", "1d", Duration.ofHours(4)));
    private static final List<RollupSpec> CALENDAR_ROLLUPS = List.of(
            new RollupSpec("1d", "1w", Duration.ofDays(1)),
            new RollupSpec("1d", "1M", Duration.ofDays(1)),
            new RollupSpec("1d", "1y", Duration.ofDays(1)));
    private static final String UPSERT_SQL =
            """
            INSERT INTO candles (
                instrument_id, venue, interval, open_time, open, high, low, close,
                volume, source, as_of
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (instrument_id, venue, interval, open_time) DO UPDATE SET
                open = EXCLUDED.open,
                high = EXCLUDED.high,
                low = EXCLUDED.low,
                close = EXCLUDED.close,
                volume = EXCLUDED.volume,
                source = EXCLUDED.source,
                as_of = EXCLUDED.as_of
            WHERE candles.open IS DISTINCT FROM EXCLUDED.open
               OR candles.high IS DISTINCT FROM EXCLUDED.high
               OR candles.low IS DISTINCT FROM EXCLUDED.low
               OR candles.close IS DISTINCT FROM EXCLUDED.close
               OR candles.volume IS DISTINCT FROM EXCLUDED.volume
               OR candles.source IS DISTINCT FROM EXCLUDED.source
            RETURNING id
            """;

    private final CandleRepository candleRepository;
    private final JdbcTemplate jdbcTemplate;
    private final CandleNotifyPublisher candleNotifyPublisher;

    public void rollup(String instrumentId, List<Instant> changedFiveMinuteBars) {
        rollup(instrumentId, "BINANCE", changedFiveMinuteBars);
    }

    public void rollup(String instrumentId, String venue, List<Instant> changedFiveMinuteBars) {
        List<Instant> changedSourceBars = changedFiveMinuteBars;
        for (RollupSpec spec : INTRADAY_CHAIN) {
            changedSourceBars = rollupLevel(instrumentId, venue, spec, changedSourceBars);
            if (changedSourceBars.isEmpty()) {
                return;
            }
        }

        rollupDaily(instrumentId, venue, changedSourceBars);
    }

    void rollupDaily(String instrumentId, List<Instant> changedDailyBars) {
        rollupDaily(instrumentId, "BINANCE", changedDailyBars);
    }

    void rollupDaily(String instrumentId, String venue, List<Instant> changedDailyBars) {
        for (RollupSpec spec : CALENDAR_ROLLUPS) {
            rollupLevel(instrumentId, venue, spec, changedDailyBars);
        }
    }

    private List<Instant> rollupLevel(
            String instrumentId, String venue, RollupSpec spec, List<Instant> changedSourceBars) {
        if (changedSourceBars.isEmpty()) {
            return List.of();
        }

        Set<Instant> candidateBuckets = new LinkedHashSet<>();
        for (Instant openTime : changedSourceBars) {
            candidateBuckets.add(bucketStart(openTime, spec.targetInterval()));
        }
        Instant rangeStart = candidateBuckets.stream().min(Comparator.naturalOrder()).orElseThrow();
        Instant rangeEnd = candidateBuckets.stream()
                .map(start -> bucketEnd(start, spec.targetInterval()))
                .max(Comparator.naturalOrder())
                .orElseThrow();

        List<Candle> sourceBars = candleRepository.findRollupSourceBars(
                instrumentId, venue, spec.sourceInterval(), rangeStart, rangeEnd);
        Map<Instant, List<Candle>> barsByBucket = new HashMap<>();
        for (Candle candle : sourceBars) {
            Instant start = bucketStart(candle.getOpenTime(), spec.targetInterval());
            if (candidateBuckets.contains(start)) {
                barsByBucket.computeIfAbsent(start, ignored -> new ArrayList<>()).add(candle);
            }
        }

        List<Instant> changedTargets = new ArrayList<>();
        for (Instant bucket : candidateBuckets.stream().sorted().toList()) {
            List<Candle> bucketBars = barsByBucket.getOrDefault(bucket, List.of());
            if (!isComplete(bucketBars, bucket, bucketEnd(bucket, spec.targetInterval()), spec.sourceStep())) {
                continue;
            }
            AggregatedCandle aggregated = aggregate(bucketBars, bucket);
            if (upsert(instrumentId, venue, spec.targetInterval(), aggregated)) {
                changedTargets.add(bucket);
                candleNotifyPublisher.publishAfterCommit(instrumentId, spec.targetInterval(), bucket);
            }
        }
        return changedTargets;
    }

    private static boolean isComplete(
            List<Candle> bars, Instant start, Instant end, Duration sourceStep) {
        long expectedCount = Duration.between(start, end).dividedBy(sourceStep);
        if (bars.size() != expectedCount) {
            return false;
        }
        for (int index = 0; index < bars.size(); index++) {
            if (!bars.get(index).getOpenTime().equals(start.plus(sourceStep.multipliedBy(index)))) {
                return false;
            }
        }
        return true;
    }

    private static AggregatedCandle aggregate(List<Candle> bars, Instant openTime) {
        Candle first = bars.get(0);
        Candle last = bars.get(bars.size() - 1);
        BigDecimal high = first.getHigh();
        BigDecimal low = first.getLow();
        BigDecimal volume = BigDecimal.ZERO;
        Instant asOf = first.getAsOf();
        for (Candle candle : bars) {
            high = high.max(candle.getHigh());
            low = low.min(candle.getLow());
            volume = volume.add(candle.getVolume());
            asOf = asOf.isAfter(candle.getAsOf()) ? asOf : candle.getAsOf();
        }
        return new AggregatedCandle(
                openTime, first.getOpen(), high, low, last.getClose(), volume, asOf);
    }

    private boolean upsert(String instrumentId, String venue, String interval, AggregatedCandle candle) {
        Boolean changed = jdbcTemplate.query(
                UPSERT_SQL,
                statement -> {
                    statement.setString(1, instrumentId);
                    statement.setString(2, venue);
                    statement.setString(3, interval);
                    statement.setTimestamp(4, Timestamp.from(candle.openTime()));
                    statement.setBigDecimal(5, candle.open());
                    statement.setBigDecimal(6, candle.high());
                    statement.setBigDecimal(7, candle.low());
                    statement.setBigDecimal(8, candle.close());
                    statement.setBigDecimal(9, candle.volume());
                    statement.setString(10, SOURCE);
                    statement.setTimestamp(11, Timestamp.from(candle.asOf()));
                },
                (ResultSetExtractor<Boolean>) resultSet -> resultSet.next());
        return Boolean.TRUE.equals(changed);
    }

    static Instant bucketStart(Instant openTime, String interval) {
        ZonedDateTime utc = openTime.atZone(ZoneOffset.UTC);
        return switch (interval) {
            case "15m" -> utc.truncatedTo(ChronoUnit.HOURS)
                    .plusMinutes((utc.getMinute() / 15L) * 15L)
                    .toInstant();
            case "1h" -> utc.truncatedTo(ChronoUnit.HOURS).toInstant();
            case "4h" -> utc.truncatedTo(ChronoUnit.DAYS)
                    .plusHours((utc.getHour() / 4L) * 4L)
                    .toInstant();
            case "1d" -> utc.truncatedTo(ChronoUnit.DAYS).toInstant();
            case "1w" -> utc.toLocalDate()
                    .with(TemporalAdjusters.previousOrSame(DayOfWeek.MONDAY))
                    .atStartOfDay(ZoneOffset.UTC)
                    .toInstant();
            case "1M" -> LocalDate.of(utc.getYear(), utc.getMonthValue(), 1)
                    .atStartOfDay(ZoneOffset.UTC)
                    .toInstant();
            case "1y" -> LocalDate.of(utc.getYear(), 1, 1)
                    .atStartOfDay(ZoneOffset.UTC)
                    .toInstant();
            default -> throw new IllegalArgumentException("unsupported rollup interval: " + interval);
        };
    }

    static Instant bucketEnd(Instant start, String interval) {
        ZonedDateTime utc = start.atZone(ZoneOffset.UTC);
        return switch (interval) {
            case "15m" -> start.plus(15, ChronoUnit.MINUTES);
            case "1h" -> start.plus(1, ChronoUnit.HOURS);
            case "4h" -> start.plus(4, ChronoUnit.HOURS);
            case "1d" -> start.plus(1, ChronoUnit.DAYS);
            case "1w" -> start.plus(7, ChronoUnit.DAYS);
            case "1M" -> utc.plusMonths(1).toInstant();
            case "1y" -> utc.plusYears(1).toInstant();
            default -> throw new IllegalArgumentException("unsupported rollup interval: " + interval);
        };
    }

    private record RollupSpec(String sourceInterval, String targetInterval, Duration sourceStep) {}

    private record AggregatedCandle(
            Instant openTime,
            BigDecimal open,
            BigDecimal high,
            BigDecimal low,
            BigDecimal close,
            BigDecimal volume,
            Instant asOf
    ) {}
}
