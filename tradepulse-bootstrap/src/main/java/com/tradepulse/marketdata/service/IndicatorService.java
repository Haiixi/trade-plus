package com.tradepulse.marketdata.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.EnumSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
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
import com.tradepulse.marketdata.repo.CandleRepository;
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

    private final CandleRepository candleRepository;
    private final IndicatorSeriesRepository indicatorSeriesRepository;
    private final InstrumentRepository instrumentRepository;

    @Transactional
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
        Optional<Instant> candleMaxAsOf =
                candleRepository.findMaxAsOfByInstrumentIdAndBarInterval(instrumentId, interval);

        Map<String, IndicatorSeriesResponse> series = new LinkedHashMap<>();
        Instant responseAsOf = null;

        for (IndicatorType type : indicators) {
            String paramsHash = IndicatorParams.paramsHash(type);
            ensureComputed(instrumentId, interval, type, paramsHash, candleMaxAsOf);

            List<IndicatorSeries> rows = loadCached(instrumentId, interval, type.name(), paramsHash, from, to);
            if (rows.size() > safeLimit) {
                rows = rows.subList(rows.size() - safeLimit, rows.size());
            }
            List<IndicatorPointResponse> points = rows.stream().map(this::toPoint).toList();
            series.put(type.name(), new IndicatorSeriesResponse(paramsHash, points));

            for (IndicatorSeries row : rows) {
                if (responseAsOf == null || row.getAsOf().isAfter(responseAsOf)) {
                    responseAsOf = row.getAsOf();
                }
            }
        }

        if (responseAsOf == null) {
            responseAsOf = candleMaxAsOf.orElse(null);
        }
        return new IndicatorsResponse(instrumentId, interval, responseAsOf, series);
    }

    /**
     * Force-recompute indicator series for one instrument × interval (ignores cache freshness).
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
            forceRecompute(instrumentId, interval, type);
        }
    }

    private void ensureComputed(
            String instrumentId,
            String interval,
            IndicatorType type,
            String paramsHash,
            Optional<Instant> candleMaxAsOf) {
        if (isStale(instrumentId, interval, type, paramsHash, candleMaxAsOf)) {
            recomputeSeries(instrumentId, interval, type, paramsHash);
        }
    }

    private void forceRecompute(String instrumentId, String interval, IndicatorType type) {
        recomputeSeries(instrumentId, interval, type, IndicatorParams.paramsHash(type));
    }

    private boolean isStale(
            String instrumentId,
            String interval,
            IndicatorType type,
            String paramsHash,
            Optional<Instant> candleMaxAsOf) {
        Optional<Instant> seriesMaxAsOf =
                indicatorSeriesRepository.findMaxAsOf(
                        instrumentId, interval, type.name(), paramsHash);
        if (seriesMaxAsOf.isEmpty()) {
            return true;
        }
        if (candleMaxAsOf.isEmpty()) {
            return false;
        }
        return candleMaxAsOf.get().isAfter(seriesMaxAsOf.get());
    }

    private void recomputeSeries(
            String instrumentId, String interval, IndicatorType type, String paramsHash) {
        List<Candle> candles =
                candleRepository.findByInstrumentIdAndBarIntervalOrderByOpenTimeAsc(
                        instrumentId, interval);
        indicatorSeriesRepository.deleteByInstrumentIdAndBarIntervalAndIndicatorAndParamsHash(
                instrumentId, interval, type.name(), paramsHash);
        if (candles.isEmpty()) {
            return;
        }

        List<IndicatorBar> bars = candles.stream().map(this::toBar).toList();
        Instant asOf =
                candles.stream()
                        .map(Candle::getAsOf)
                        .max(Instant::compareTo)
                        .orElse(candles.get(candles.size() - 1).getAsOf());
        Instant createdAt = Instant.now();

        List<IndicatorSeries> toSave = new ArrayList<>();
        switch (type) {
            case MA -> {
                for (MaPoint p : MaCalculator.compute(bars)) {
                    toSave.add(entity(instrumentId, interval, type, paramsHash, p.openTime(), p.values(), asOf, createdAt));
                }
            }
            case BOLL -> {
                for (BollPoint p : BollCalculator.compute(bars)) {
                    toSave.add(entity(instrumentId, interval, type, paramsHash, p.openTime(), p.values(), asOf, createdAt));
                }
            }
            case MACD -> {
                for (MacdPoint p : MacdCalculator.compute(bars)) {
                    toSave.add(entity(instrumentId, interval, type, paramsHash, p.openTime(), p.values(), asOf, createdAt));
                }
            }
            case KDJ -> {
                for (KdjPoint p : KdjCalculator.compute(bars)) {
                    toSave.add(entity(instrumentId, interval, type, paramsHash, p.openTime(), p.values(), asOf, createdAt));
                }
            }
        }
        indicatorSeriesRepository.saveAll(toSave);
    }

    private List<IndicatorSeries> loadCached(
            String instrumentId,
            String interval,
            String indicator,
            String paramsHash,
            Instant from,
            Instant to) {
        if (from != null && to != null) {
            return indicatorSeriesRepository
                    .findByInstrumentIdAndBarIntervalAndIndicatorAndParamsHashAndOpenTimeBetweenOrderByOpenTimeAsc(
                            instrumentId, interval, indicator, paramsHash, from, to);
        }
        return indicatorSeriesRepository
                .findByInstrumentIdAndBarIntervalAndIndicatorAndParamsHashOrderByOpenTimeAsc(
                        instrumentId, interval, indicator, paramsHash);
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

    private IndicatorPointResponse toPoint(IndicatorSeries row) {
        Map<String, String> values = new LinkedHashMap<>();
        if (row.getValuesJson() != null) {
            row.getValuesJson().forEach((k, v) -> values.put(k, formatCachedValue(v)));
        }
        return new IndicatorPointResponse(row.getOpenTime(), values);
    }

    private static String formatCachedValue(Object value) {
        if (value == null) {
            return null;
        }
        if (value instanceof BigDecimal bd) {
            return MoneyFormats.toPlain(bd);
        }
        if (value instanceof Number number) {
            return MoneyFormats.toPlain(new BigDecimal(number.toString()));
        }
        String text = value.toString();
        try {
            return MoneyFormats.toPlain(new BigDecimal(text));
        } catch (NumberFormatException ex) {
            return text;
        }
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
