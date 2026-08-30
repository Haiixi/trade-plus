package com.tradepulse.marketdata.service;

import java.time.Instant;
import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.adapter.FetchedCandle;
import com.tradepulse.marketdata.adapter.SinaCnKlineAdapter;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.dto.response.CandleResponse;
import com.tradepulse.marketdata.dto.response.CryptoSyncResponse;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.CandleNotifyPublisher;
import com.tradepulse.marketdata.support.CnSyncIntervals;
import com.tradepulse.marketdata.ws.CandlePushService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class CnSyncService {

    private static final String VENUE = "CN";
    private static final String SOURCE = "SINA_KLINE";

    private final SinaCnKlineAdapter sinaCnKlineAdapter;
    private final InstrumentRepository instrumentRepository;
    private final CandleRepository candleRepository;
    private final CandlePushService candlePushService;
    private final CandleNotifyPublisher candleNotifyPublisher;

    @Transactional
    public CryptoSyncResponse sync(String instrumentId, String interval, Integer limit) {
        String syncInterval = CnSyncIntervals.requireSyncSupported(interval);
        int safeLimit = limit == null ? 480 : Math.min(Math.max(limit, 1), 1023);

        Instrument instrument =
                instrumentRepository
                        .findByInstrumentId(instrumentId)
                        .orElseThrow(
                                () ->
                                        new ApiException(
                                                ErrorCode.NOT_FOUND,
                                                HttpStatus.NOT_FOUND,
                                                "Instrument not found"));
        if (instrument.getAssetClass() != AssetClass.CN_STOCK || !VENUE.equals(instrument.getVenue())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "instrumentId must be a CN A-share instrument");
        }

        String providerCode = SinaCnKlineAdapter.providerCode(instrument.getSymbol());
        List<FetchedCandle> fetched =
                sinaCnKlineAdapter.fetchCandles(providerCode, syncInterval, safeLimit);

        Instant asOf = Instant.now();
        int upsertedBars = 0;
        Candle latestCandle = null;
        for (FetchedCandle bar : fetched) {
            latestCandle = upsertCandle(instrumentId, syncInterval, bar, asOf);
            upsertedBars++;
        }
        if (latestCandle != null) {
            candlePushService.publish(CandleResponse.from(latestCandle));
        }
        return new CryptoSyncResponse(instrumentId, upsertedBars);
    }

    private Candle upsertCandle(
            String instrumentId, String interval, FetchedCandle fetched, Instant asOf) {
        Candle candle =
                candleRepository
                        .findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                                instrumentId, VENUE, interval, fetched.openTime())
                        .orElseGet(
                                () ->
                                        new Candle(
                                                instrumentId,
                                                VENUE,
                                                interval,
                                                fetched.openTime(),
                                                fetched.open(),
                                                fetched.high(),
                                                fetched.low(),
                                                fetched.close(),
                                                fetched.volume(),
                                                SOURCE,
                                                asOf,
                                                asOf));
        candle.setOpen(fetched.open());
        candle.setHigh(fetched.high());
        candle.setLow(fetched.low());
        candle.setClose(fetched.close());
        candle.setVolume(fetched.volume());
        candle.setSource(SOURCE);
        candle.setAsOf(asOf);
        Candle saved = candleRepository.save(candle);
        candleNotifyPublisher.publishAfterCommit(instrumentId, interval, saved.getOpenTime());
        return saved;
    }
}
