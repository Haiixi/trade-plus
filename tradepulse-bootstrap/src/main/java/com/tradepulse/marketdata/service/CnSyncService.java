package com.tradepulse.marketdata.service;

import java.time.Instant;
import java.util.List;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.adapter.EastMoneyCnKlineAdapter;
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

    private static final Logger log = LoggerFactory.getLogger(CnSyncService.class);

    private static final String VENUE = "CN";
    private static final String SOURCE_EM = "EASTMONEY_KLINE";
    private static final String SOURCE_SINA = "SINA_KLINE";

    private final EastMoneyCnKlineAdapter eastMoneyCnKlineAdapter;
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
                                                "Instrument not found")
                                                .withMessageZh("品种不存在"));
        if (instrument.getAssetClass() != AssetClass.CN_STOCK || !VENUE.equals(instrument.getVenue())) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "instrumentId must be a CN A-share instrument")
                    .withMessageZh("instrumentId 必须是 A 股品种");
        }

        FetchedBatch batch = fetchWithFallback(instrument.getSymbol(), syncInterval, safeLimit);

        Instant asOf = Instant.now();
        int upsertedBars = 0;
        Candle latestCandle = null;
        for (FetchedCandle bar : batch.candles()) {
            latestCandle = upsertCandle(instrumentId, syncInterval, bar, batch.source(), asOf);
            upsertedBars++;
        }
        if (latestCandle != null) {
            candlePushService.publish(CandleResponse.from(latestCandle));
        }
        return new CryptoSyncResponse(instrumentId, upsertedBars);
    }

    private FetchedBatch fetchWithFallback(String symbol, String interval, int limit) {
        Exception eastMoneyError = null;
        try {
            List<FetchedCandle> bars = eastMoneyCnKlineAdapter.fetchCandles(symbol, interval, limit);
            if (!bars.isEmpty()) {
                return new FetchedBatch(bars, SOURCE_EM);
            }
            log.info("East Money returned no bars for {} {}; trying Sina", symbol, interval);
        } catch (Exception ex) {
            eastMoneyError = ex;
            log.warn(
                    "East Money K-line failed for {} {}: {}; trying Sina",
                    symbol,
                    interval,
                    ex.getMessage());
        }

        try {
            String providerCode = SinaCnKlineAdapter.providerCode(symbol);
            List<FetchedCandle> bars = sinaCnKlineAdapter.fetchCandles(providerCode, interval, limit);
            if (!bars.isEmpty()) {
                return new FetchedBatch(bars, SOURCE_SINA);
            }
        } catch (Exception sinaError) {
            throw new ApiException(
                    ErrorCode.UPSTREAM_ERROR,
                    HttpStatus.BAD_GATEWAY,
                    "CN intraday sync failed (East Money: "
                            + (eastMoneyError == null ? "empty" : eastMoneyError.getMessage())
                            + "; Sina: "
                            + sinaError.getMessage()
                            + ")")
                    .withMessageZh(
                            "A股盘中同步失败（东方财富："
                                    + (eastMoneyError == null ? "无数据" : eastMoneyError.getMessage())
                                    + "；新浪："
                                    + sinaError.getMessage()
                                    + "）");
        }

        throw new ApiException(
                ErrorCode.UPSTREAM_ERROR,
                HttpStatus.BAD_GATEWAY,
                "CN intraday sync returned no bars"
                        + (eastMoneyError == null ? "" : " (East Money: " + eastMoneyError.getMessage() + ")"))
                .withMessageZh(
                        "A股盘中同步未返回任何 K 线"
                                + (eastMoneyError == null
                                        ? ""
                                        : "（东方财富：" + eastMoneyError.getMessage() + "）"));
    }

    private Candle upsertCandle(
            String instrumentId,
            String interval,
            FetchedCandle fetched,
            String source,
            Instant asOf) {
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

    private record FetchedBatch(List<FetchedCandle> candles, String source) {}
}
