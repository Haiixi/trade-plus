package com.tradepulse.marketdata.service;

import java.math.BigDecimal;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.dto.response.IndicatorPointResponse;
import com.tradepulse.marketdata.dto.response.IndicatorSeriesResponse;
import com.tradepulse.marketdata.dto.response.IndicatorsResponse;
import com.tradepulse.marketdata.indicator.BollCalculator;
import com.tradepulse.marketdata.indicator.EmaCalculator;
import com.tradepulse.marketdata.indicator.IndicatorBar;
import com.tradepulse.marketdata.indicator.IndicatorParams;
import com.tradepulse.marketdata.indicator.IndicatorType;
import com.tradepulse.marketdata.indicator.KdjCalculator;
import com.tradepulse.marketdata.indicator.MaCalculator;
import com.tradepulse.marketdata.indicator.MacdCalculator;
import com.tradepulse.marketdata.indicator.RsiCalculator;
import com.tradepulse.marketdata.repo.IndicatorSeriesRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.Intervals;
import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.json.JsonMapper;

@Service
@RequiredArgsConstructor
public class IndicatorService {

    private static final String SOURCE_COMPUTED = "COMPUTED";

    /**
     * Extra bars loaded before {@code limit} so MA/BOLL/MACD/KDJ/RSI have warmup room. GET never
     * materializes full history into {@code indicator_series} (that path was multi-second).
     */
    static final int REQUEST_WARMUP_BARS = 250;

    private final CandleService candleService;
    private final IndicatorSeriesRepository indicatorSeriesRepository;
    private final InstrumentRepository instrumentRepository;
    private final JdbcTemplate jdbcTemplate;
    private final JsonMapper jsonMapper;

    @Transactional(readOnly = true)
    public IndicatorsResponse getOrCompute(
            String instrumentId,
            String interval,
            Set<IndicatorType> indicators,
            Instant from,
            Instant to,
            Integer limit) {
        Intervals.requireSupported(interval);
        if (!instrumentRepository.existsByInstrumentId(instrumentId)) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Instrument not found");
        }
        if (indicators == null || indicators.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "indicators must not be empty");
        }

        int safeLimit = limit == null ? 300 : Math.min(Math.max(limit, 1), 2000);
        int barLimit = Math.min(safeLimit + REQUEST_WARMUP_BARS, 20_000);
        List<Candle> candles =
                candleService.loadBarsForCompute(instrumentId, interval, from, to, barLimit);

        Instant responseAsOf =
                candles.stream()
                        .map(Candle::getAsOf)
                        .max(Instant::compareTo)
                        .orElse(null);

        List<IndicatorBar> bars = candles.stream().map(this::toBar).toList();
        Map<String, IndicatorSeriesResponse> series = new LinkedHashMap<>();
        for (IndicatorType type : indicators) {
            String paramsHash = IndicatorParams.paramsHash(type);
            List<IndicatorPointResponse> points = trimTail(computePoints(type, bars), safeLimit);
            series.put(type.name(), new IndicatorSeriesResponse(paramsHash, points));
        }

        return new IndicatorsResponse(instrumentId, interval, responseAsOf, series);
    }

    /**
     * Force-recompute indicator series for one instrument × interval (full history persist).
     * Used by async recompute jobs — not the analysis-page GET path.
     */
    @Transactional
    public void recompute(String instrumentId, String interval, Set<IndicatorType> indicators) {
        Intervals.requireSupported(interval);
        if (!instrumentRepository.existsByInstrumentId(instrumentId)) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Instrument not found");
        }
        if (indicators == null || indicators.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "indicators must not be empty");
        }
        for (IndicatorType type : indicators) {
            recomputeSeries(instrumentId, interval, type, IndicatorParams.paramsHash(type));
        }
    }

    private void recomputeSeries(
            String instrumentId, String interval, IndicatorType type, String paramsHash) {
        List<Candle> candles = candleService.loadBarsForCompute(instrumentId, interval);
        indicatorSeriesRepository.deleteByInstrumentIdAndBarIntervalAndIndicatorAndParamsHash(
                instrumentId, interval, type.name(), paramsHash);
        if (candles.isEmpty()) {
            return;
        }

        // Defensive: aggregated/native bars must be unique by open_time for the unique key.
        List<IndicatorBar> bars = dedupeBarsByOpenTime(candles.stream().map(this::toBar).toList());
        Instant asOf =
                candles.stream()
                        .map(Candle::getAsOf)
                        .max(Instant::compareTo)
                        .orElse(candles.get(candles.size() - 1).getAsOf());

        bulkInsert(
                instrumentId,
                interval,
                type,
                paramsHash,
                computePoints(type, bars),
                asOf,
                Instant.now());
    }

    /**
     * Single JDBC batch insert instead of per-entity JPA persists: recompute writes thousands of
     * rows per instrument × interval and IDENTITY generation disables Hibernate insert batching.
     */
    private void bulkInsert(
            String instrumentId,
            String interval,
            IndicatorType type,
            String paramsHash,
            List<IndicatorPointResponse> points,
            Instant asOf,
            Instant createdAt) {
        if (points.isEmpty()) {
            return;
        }
        String sql =
                "INSERT INTO indicator_series (instrument_id, interval, indicator, params_hash,"
                        + " open_time, values_json, source, as_of, created_at)"
                        + " VALUES (?, ?, ?, ?, ?, ?::jsonb, ?, ?, ?)";
        List<Object[]> rows = new ArrayList<>(points.size());
        for (IndicatorPointResponse point : points) {
            rows.add(
                    new Object[] {
                        instrumentId,
                        interval,
                        type.name(),
                        paramsHash,
                        Timestamp.from(point.openTime()),
                        jsonMapper.writeValueAsString(point.values()),
                        SOURCE_COMPUTED,
                        Timestamp.from(asOf),
                        Timestamp.from(createdAt)
                    });
        }
        jdbcTemplate.batchUpdate(
                sql,
                rows,
                500,
                (ps, row) -> {
                    for (int i = 0; i < row.length; i++) {
                        ps.setObject(i + 1, row[i]);
                    }
                });
    }

    private static List<IndicatorBar> dedupeBarsByOpenTime(List<IndicatorBar> bars) {
        Map<Instant, IndicatorBar> byTime = new LinkedHashMap<>();
        for (IndicatorBar bar : bars) {
            byTime.put(bar.openTime(), bar);
        }
        return List.copyOf(byTime.values());
    }

    private List<IndicatorPointResponse> computePoints(IndicatorType type, List<IndicatorBar> bars) {
        return switch (type) {
            case MA -> MaCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
            case EMA -> EmaCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
            case BOLL -> BollCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
            case MACD -> MacdCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
            case KDJ -> KdjCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
            case RSI -> RsiCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
        };
    }

    private static IndicatorPointResponse point(Instant openTime, Map<String, BigDecimal> values) {
        Map<String, String> formatted = new LinkedHashMap<>();
        values.forEach((k, v) -> formatted.put(k, MoneyFormats.toPlain(v)));
        return new IndicatorPointResponse(openTime, formatted);
    }

    private static <T> List<T> trimTail(List<T> items, int limit) {
        if (items.size() <= limit) {
            return items;
        }
        return items.subList(items.size() - limit, items.size());
    }

    private IndicatorBar toBar(Candle candle) {
        return new IndicatorBar(
                candle.getOpenTime(),
                candle.getOpen(),
                candle.getHigh(),
                candle.getLow(),
                candle.getClose());
    }

    public static Set<IndicatorType> parseIndicators(String csv) {
        if (csv == null || csv.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "indicators must not be empty");
        }
        Set<IndicatorType> types = EnumSet.noneOf(IndicatorType.class);
        for (String part : csv.split(",")) {
            String token = part.trim();
            if (token.isEmpty()) {
                continue;
            }
            IndicatorType resolved = resolveIndicatorToken(token);
            if (resolved == null) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "Unknown indicator: "
                                + token
                                + " (supported: MA,EMA,BOLL,MACD,KDJ,RSI; aliases SMA/MA5→MA,"
                                + " BB/BOLLINGER→BOLL)");
            }
            types.add(resolved);
        }
        if (types.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "indicators must not be empty");
        }
        return types;
    }

    /** Canonical names plus common LLM aliases (SMA/MA5 → MA, EMA is a distinct series). */
    static IndicatorType resolveIndicatorToken(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        String token = raw.trim().toUpperCase();
        return switch (token) {
            case "MA", "SMA", "MA5", "MA10", "MA20" -> IndicatorType.MA;
            case "EMA" -> IndicatorType.EMA;
            case "BOLL", "BB", "BOLLINGER", "BOLLINGERBANDS", "BOLLINGER_BANDS" -> IndicatorType.BOLL;
            case "MACD" -> IndicatorType.MACD;
            case "KDJ", "STOCH", "STOCHASTIC" -> IndicatorType.KDJ;
            case "RSI", "RELATIVESTRENGTH", "RELATIVE_STRENGTH" -> IndicatorType.RSI;
            default -> {
                try {
                    yield IndicatorType.valueOf(token);
                } catch (IllegalArgumentException ex) {
                    yield null;
                }
            }
        };
    }
}
