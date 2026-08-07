package com.tradepulse.marketdata.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.EnumSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.IndicatorSeries;
import com.tradepulse.marketdata.dto.response.IndicatorPointResponse;
import com.tradepulse.marketdata.dto.response.IndicatorSeriesResponse;
import com.tradepulse.marketdata.dto.response.IndicatorsResponse;
import com.tradepulse.marketdata.indicator.BollCalculator;
import com.tradepulse.marketdata.indicator.BollPoint;
import com.tradepulse.marketdata.indicator.IndicatorBar;
import com.tradepulse.marketdata.indicator.IndicatorParams;
import com.tradepulse.marketdata.indicator.IndicatorType;
import com.tradepulse.marketdata.indicator.KdjCalculator;
import com.tradepulse.marketdata.indicator.KdjPoint;
import com.tradepulse.marketdata.indicator.MaCalculator;
import com.tradepulse.marketdata.indicator.MaPoint;
import com.tradepulse.marketdata.indicator.MacdCalculator;
import com.tradepulse.marketdata.indicator.MacdPoint;
import com.tradepulse.marketdata.repo.IndicatorSeriesRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.Intervals;
import com.tradepulse.marketdata.support.MoneyFormats;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class IndicatorService {

    private static final String SOURCE_COMPUTED = "COMPUTED";

    /**
     * Extra bars loaded before {@code limit} so MA/BOLL/MACD/KDJ have warmup room. GET never
     * materializes full history into {@code indicator_series} (that path was multi-second).
     */
    static final int REQUEST_WARMUP_BARS = 250;

    private final CandleService candleService;
    private final IndicatorSeriesRepository indicatorSeriesRepository;
    private final InstrumentRepository instrumentRepository;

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
        Instant createdAt = Instant.now();

        Map<Instant, IndicatorSeries> toSave = new LinkedHashMap<>();
        switch (type) {
            case MA -> {
                for (MaPoint p : MaCalculator.compute(bars)) {
                    toSave.put(
                            p.openTime(),
                            entity(
                                    instrumentId,
                                    interval,
                                    type,
                                    paramsHash,
                                    p.openTime(),
                                    p.values(),
                                    asOf,
                                    createdAt));
                }
            }
            case BOLL -> {
                for (BollPoint p : BollCalculator.compute(bars)) {
                    toSave.put(
                            p.openTime(),
                            entity(
                                    instrumentId,
                                    interval,
                                    type,
                                    paramsHash,
                                    p.openTime(),
                                    p.values(),
                                    asOf,
                                    createdAt));
                }
            }
            case MACD -> {
                for (MacdPoint p : MacdCalculator.compute(bars)) {
                    toSave.put(
                            p.openTime(),
                            entity(
                                    instrumentId,
                                    interval,
                                    type,
                                    paramsHash,
                                    p.openTime(),
                                    p.values(),
                                    asOf,
                                    createdAt));
                }
            }
            case KDJ -> {
                for (KdjPoint p : KdjCalculator.compute(bars)) {
                    toSave.put(
                            p.openTime(),
                            entity(
                                    instrumentId,
                                    interval,
                                    type,
                                    paramsHash,
                                    p.openTime(),
                                    p.values(),
                                    asOf,
                                    createdAt));
                }
            }
        }
        indicatorSeriesRepository.saveAll(toSave.values());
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
            case BOLL -> BollCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
            case MACD -> MacdCalculator.compute(bars).stream()
                    .map(p -> point(p.openTime(), p.values()))
                    .toList();
            case KDJ -> KdjCalculator.compute(bars).stream()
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

    private IndicatorSeries entity(
            String instrumentId,
            String interval,
            IndicatorType type,
            String paramsHash,
            Instant openTime,
            Map<String, BigDecimal> values,
            Instant asOf,
            Instant createdAt) {
        Map<String, Object> json = new LinkedHashMap<>();
        values.forEach((k, v) -> json.put(k, MoneyFormats.toPlain(v)));
        return new IndicatorSeries(
                instrumentId,
                interval,
                type.name(),
                paramsHash,
                openTime,
                json,
                SOURCE_COMPUTED,
                asOf,
                createdAt);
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
            try {
                types.add(IndicatorType.valueOf(token.toUpperCase()));
            } catch (IllegalArgumentException ex) {
                throw new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "Unknown indicator: " + token);
            }
        }
        if (types.isEmpty()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "indicators must not be empty");
        }
        return types;
    }
}
