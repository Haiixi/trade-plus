package com.tradepulse.marketdata.service;

import java.time.Instant;
import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.dto.response.CandleListResponse;
import com.tradepulse.marketdata.dto.response.CandleResponse;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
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
        if (!instrumentRepository.existsByInstrumentId(instrumentId)) {
            throw new ApiException(ErrorCode.NOT_FOUND, HttpStatus.NOT_FOUND, "Instrument not found");
        }

        int safeLimit = limit == null ? 300 : Math.min(Math.max(limit, 1), 2000);
        List<Candle> candles;
        if (from != null && to != null) {
            candles =
                    candleRepository.findByInstrumentIdAndBarIntervalAndOpenTimeBetweenOrderByOpenTimeAsc(
                            instrumentId, interval, from, to);
        } else {
            candles =
                    candleRepository.findByInstrumentIdAndBarIntervalOrderByOpenTimeAsc(
                            instrumentId, interval);
        }
        if (candles.size() > safeLimit) {
            candles = candles.subList(candles.size() - safeLimit, candles.size());
        }

        List<CandleResponse> items = candles.stream().map(CandleResponse::from).toList();
        String source = items.isEmpty() ? null : items.get(items.size() - 1).source();
        Instant asOf = items.isEmpty() ? null : items.get(items.size() - 1).asOf();
        return new CandleListResponse(items, source, asOf);
    }
}
