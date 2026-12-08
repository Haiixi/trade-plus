package com.tradepulse.marketdata.service;

import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Optional;

import org.springframework.data.domain.PageRequest;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.dto.response.CandleListResponse;
import com.tradepulse.marketdata.dto.response.CandleResponse;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.CandleAggregator;
import com.tradepulse.marketdata.support.Intervals;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class CandleService {

    private final CandleRepository candleRepository;
    private final InstrumentRepository instrumentRepository;

    @Transactional(readOnly = true)
    public CandleListResponse list(
            String instrumentId, String interval, Instant from, Instant to, Integer limit) {
        Intervals.requireSupported(interval);
        requireInstrument(instrumentId);

        int safeLimit = clampLimit(limit);
        List<Candle> candles = resolveBars(instrumentId, interval, from, to, safeLimit);

        List<CandleResponse> items = candles.stream().map(CandleResponse::from).toList();
        String source = items.isEmpty() ? null : items.get(items.size() - 1).source();
        Instant asOf = items.isEmpty() ? null : items.get(items.size() - 1).asOf();
        return new CandleListResponse(items, source, asOf);
    }

    /**
     * Full ascending series for indicator computation (native bars, or 1d→higher TF aggregate).
     */
    @Transactional(readOnly = true)
    public List<Candle> loadBarsForCompute(String instrumentId, String interval) {
        return loadBarsForCompute(instrumentId, interval, null, null, null);
    }

    /** Ascending bars capped to the newest {@code limit} (null = all). */
    @Transactional(readOnly = true)
    public List<Candle> loadBarsForCompute(
            String instrumentId, String interval, Instant from, Instant to, Integer limit) {
        Intervals.requireSupported(interval);
        return resolveBars(instrumentId, interval, from, to, limit);
    }

    /**
     * 最新一根「源」K 线的 openTime，作为派生数据的新鲜度锚点。与 {@link #resolveBars}
     * 的取数口径一致：无原生 bar 的派生周期（如 1w/1M 聚合自 1d）回退到 1d。
     */
    @Transactional(readOnly = true)
    public Optional<Instant> latestSourceOpenTime(String instrumentId, String interval) {
        Intervals.requireSupported(interval);
        boolean hasNative =
                !"1d".equals(interval)
                        && candleRepository.existsByInstrumentIdAndBarInterval(instrumentId, interval);
        String sourceInterval =
                !"1d".equals(interval)
                                && !hasNative
                                && CandleAggregator.isDerivedInterval(interval)
                        ? "1d"
                        : interval;
        return candleRepository
                .findFirstByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(instrumentId, sourceInterval)
                .map(Candle::getOpenTime);
    }

    private List<Candle> resolveBars(
            String instrumentId, String interval, Instant from, Instant to, Integer limitOrNull) {
        boolean hasRange = from != null && to != null;
        boolean beforeOnly = from == null && to != null;
        boolean hasNative =
                !"1d".equals(interval)
                        && candleRepository.existsByInstrumentIdAndBarInterval(instrumentId, interval);

        if ("1d".equals(interval) || !CandleAggregator.isDerivedInterval(interval) || hasNative) {
            return loadNative(instrumentId, interval, from, to, limitOrNull, hasRange, beforeOnly);
        }
        return loadAggregated(instrumentId, interval, from, to, limitOrNull, hasRange, beforeOnly);
    }

    private List<Candle> loadNative(
            String instrumentId,
            String interval,
            Instant from,
            Instant to,
            Integer limitOrNull,
            boolean hasRange,
            boolean beforeOnly) {
        if (hasRange) {
            List<Candle> candles =
                    candleRepository.findByInstrumentIdAndBarIntervalAndOpenTimeBetweenOrderByOpenTimeAsc(
                            instrumentId, interval, from, to);
            return trimTail(candles, limitOrNull);
        }
        if (beforeOnly) {
            int limit = limitOrNull == null ? 300 : limitOrNull;
            List<Candle> newestFirst =
                    candleRepository.findByInstrumentIdAndBarIntervalAndOpenTimeBeforeOrderByOpenTimeDesc(
                            instrumentId, interval, to, PageRequest.of(0, limit));
            List<Candle> asc = new ArrayList<>(newestFirst);
            Collections.reverse(asc);
            return asc;
        }
        if (limitOrNull == null) {
            return candleRepository.findByInstrumentIdAndBarIntervalOrderByOpenTimeAsc(
                    instrumentId, interval);
        }
        List<Candle> newestFirst =
                candleRepository.findByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
                        instrumentId, interval, PageRequest.of(0, limitOrNull));
        List<Candle> asc = new ArrayList<>(newestFirst);
        Collections.reverse(asc);
        return asc;
    }

    private List<Candle> loadAggregated(
            String instrumentId,
            String interval,
            Instant from,
            Instant to,
            Integer limitOrNull,
            boolean hasRange,
            boolean beforeOnly) {
        List<Candle> daily;
        if (hasRange) {
            daily =
                    candleRepository.findByInstrumentIdAndBarIntervalAndOpenTimeBetweenOrderByOpenTimeAsc(
                            instrumentId, "1d", from, to);
        } else if (beforeOnly) {
            int barLimit = limitOrNull == null ? 300 : limitOrNull;
            int dailyLimit = CandleAggregator.dailySourceLimit(interval, barLimit);
            List<Candle> newestFirst =
                    candleRepository.findByInstrumentIdAndBarIntervalAndOpenTimeBeforeOrderByOpenTimeDesc(
                            instrumentId, "1d", to, PageRequest.of(0, dailyLimit));
            daily = new ArrayList<>(newestFirst);
            Collections.reverse(daily);
        } else if (limitOrNull == null) {
            daily =
                    candleRepository.findByInstrumentIdAndBarIntervalOrderByOpenTimeAsc(
                            instrumentId, "1d");
        } else {
            int dailyLimit = CandleAggregator.dailySourceLimit(interval, limitOrNull);
            List<Candle> newestFirst =
                    candleRepository.findByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
                            instrumentId, "1d", PageRequest.of(0, dailyLimit));
            daily = new ArrayList<>(newestFirst);
            Collections.reverse(daily);
        }
        List<Candle> aggregated = CandleAggregator.aggregate(daily, interval);
        if (beforeOnly && to != null) {
            aggregated =
                    aggregated.stream().filter(c -> c.getOpenTime().isBefore(to)).toList();
        }
        return trimTail(aggregated, limitOrNull);
    }

    private static List<Candle> trimTail(List<Candle> candles, Integer limitOrNull) {
        if (limitOrNull == null || candles.size() <= limitOrNull) {
            return candles;
        }
        return candles.subList(candles.size() - limitOrNull, candles.size());
    }

    private static int clampLimit(Integer limit) {
        return limit == null ? 300 : Math.min(Math.max(limit, 1), 2000);
    }

    private void requireInstrument(String instrumentId) {
        if (!instrumentRepository.existsByInstrumentId(instrumentId)) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Instrument not found")
                    .withMessageZh("品种不存在");
        }
    }
}
