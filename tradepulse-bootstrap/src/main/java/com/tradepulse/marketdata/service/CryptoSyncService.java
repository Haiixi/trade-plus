package com.tradepulse.marketdata.service;

import java.time.Instant;
import java.util.List;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.adapter.BinanceRestAdapter;
import com.tradepulse.marketdata.adapter.CryptoVenue;
import com.tradepulse.marketdata.adapter.FetchedCandle;
import com.tradepulse.marketdata.adapter.MarketDataAdapter;
import com.tradepulse.marketdata.adapter.OkxRestAdapter;
import com.tradepulse.marketdata.domain.AssetClass;
import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.domain.Instrument;
import com.tradepulse.marketdata.dto.response.CandleResponse;
import com.tradepulse.marketdata.dto.response.CryptoSyncResponse;
import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.repo.InstrumentRepository;
import com.tradepulse.marketdata.support.CandleNotifyPublisher;
import com.tradepulse.marketdata.support.CryptoSymbols;
import com.tradepulse.marketdata.support.CryptoSyncIntervals;
import com.tradepulse.marketdata.ws.CandlePushService;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

@Service
@RequiredArgsConstructor
public class CryptoSyncService {

    private static final String PRODUCT_TYPE = "SPOT";

    private final BinanceRestAdapter binanceRestAdapter;
    private final OkxRestAdapter okxRestAdapter;
    private final InstrumentRepository instrumentRepository;
    private final CandleRepository candleRepository;
    private final CandlePushService candlePushService;
    private final CandleNotifyPublisher candleNotifyPublisher;

    @Transactional
    public CryptoSyncResponse sync(CryptoVenue venue, String symbol, String interval, Integer limit) {
        String syncInterval = CryptoSyncIntervals.requireSyncSupported(interval);
        int safeLimit = limit == null ? 500 : Math.min(Math.max(limit, 1), 1000);

        String normalizedSymbol = CryptoSymbols.normalize(venue, symbol);
        if (normalizedSymbol == null || normalizedSymbol.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "symbol is required");
        }

        String instrumentId = CryptoSymbols.instrumentId(venue, normalizedSymbol);
        upsertInstrument(venue, normalizedSymbol, instrumentId);

        MarketDataAdapter adapter = resolveAdapter(venue);
        String source = venue == CryptoVenue.BINANCE ? "BINANCE_REST" : "OKX_REST";
        List<FetchedCandle> fetched = adapter.fetchCandles(normalizedSymbol, syncInterval, safeLimit);

        Instant asOf = Instant.now();
        int upsertedBars = 0;
        Candle latestCandle = null;
        for (FetchedCandle fetchedCandle : fetched) {
            latestCandle = upsertCandle(venue, instrumentId, syncInterval, fetchedCandle, source, asOf);
            upsertedBars++;
        }

        if (latestCandle != null) {
            candlePushService.publish(CandleResponse.from(latestCandle));
        }

        return new CryptoSyncResponse(instrumentId, upsertedBars);
    }

    private MarketDataAdapter resolveAdapter(CryptoVenue venue) {
        return switch (venue) {
            case BINANCE -> binanceRestAdapter;
            case OKX -> okxRestAdapter;
        };
    }

    private void upsertInstrument(CryptoVenue venue, String normalizedSymbol, String instrumentId) {
        Instant now = Instant.now();
        String[] baseQuote = CryptoSymbols.parseBaseQuote(venue, normalizedSymbol);
        Instrument instrument =
                instrumentRepository
                        .findByInstrumentId(instrumentId)
                        .orElseGet(
                                () ->
                                        new Instrument(
                                                instrumentId,
                                                AssetClass.CRYPTO,
                                                venue.name(),
                                                normalizedSymbol,
                                                normalizedSymbol,
                                                baseQuote[0],
                                                baseQuote[1],
                                                PRODUCT_TYPE,
                                                "ACTIVE",
                                                now,
                                                now));
        instrument.setUpdatedAt(now);
        instrumentRepository.save(instrument);
    }

    private Candle upsertCandle(
            CryptoVenue venue,
            String instrumentId,
            String interval,
            FetchedCandle fetched,
            String source,
            Instant asOf) {
        Candle candle =
                candleRepository
                        .findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                                instrumentId, venue.name(), interval, fetched.openTime())
                        .orElseGet(
                                () ->
                                        new Candle(
                                                instrumentId,
                                                venue.name(),
                                                interval,
                                                fetched.openTime(),
                                                fetched.open(),
                                                fetched.high(),
                                                fetched.low(),
                                                fetched.close(),
                                                fetched.volume(),
                                                source,
                                                asOf,
                                                asOf));
        candle.setOpen(fetched.open());
        candle.setHigh(fetched.high());
        candle.setLow(fetched.low());
        candle.setClose(fetched.close());
        candle.setVolume(fetched.volume());
        candle.setSource(source);
        candle.setAsOf(asOf);
        Candle saved = candleRepository.save(candle);
        candleNotifyPublisher.publishAfterCommit(instrumentId, interval, saved.getOpenTime());
        return saved;
    }
}
