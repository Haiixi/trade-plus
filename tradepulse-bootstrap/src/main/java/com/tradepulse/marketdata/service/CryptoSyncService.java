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

    private static final String PRODUCT_TYPE_SPOT = "SPOT";
    private static final String PRODUCT_TYPE_SWAP = "SWAP";

    private final BinanceRestAdapter binanceRestAdapter;
    private final OkxRestAdapter okxRestAdapter;
    private final InstrumentRepository instrumentRepository;
    private final CandleRepository candleRepository;
    private final CandlePushService candlePushService;
    private final CandleNotifyPublisher candleNotifyPublisher;
    private final InstrumentTradingFilterService tradingFilterService;

    @Transactional
    public CryptoSyncResponse sync(
            CryptoVenue venue, String symbol, String interval, String productType, Integer limit) {
        String syncInterval = CryptoSyncIntervals.requireSyncSupported(interval);
        int safeLimit = limit == null ? 500 : Math.min(Math.max(limit, 1), 1000);
        if (!PRODUCT_TYPE_SPOT.equals(productType) && !PRODUCT_TYPE_SWAP.equals(productType)) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR,
                    HttpStatus.BAD_REQUEST,
                    "productType must be SPOT or SWAP")
                    .withMessageZh("productType 仅支持 SPOT 或 SWAP");
        }

        String canonicalSymbol = canonicalSymbol(venue, productType, symbol);
        if (canonicalSymbol == null || canonicalSymbol.isBlank()) {
            throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "symbol is required")
                    .withMessageZh("symbol 不能为空");
        }

        String instrumentId = venue.name() + ":" + productType + ":" + canonicalSymbol;
        upsertInstrument(venue, productType, canonicalSymbol, instrumentId);
        // A08：加密现货标的 upsert 后兜底补齐交易规则（没有规则行才刷新所在交易所；
        // 事务提交后执行，失败只记日志并跳过，绝不阻断行情同步）
        if (PRODUCT_TYPE_SPOT.equals(productType)) {
            tradingFilterService.ensureForInstrumentAfterCommit(instrumentId, venue.name());
        }

        MarketDataAdapter adapter = resolveAdapter(venue);
        String source = venue == CryptoVenue.BINANCE ? "BINANCE_REST" : "OKX_REST";
        String apiSymbol =
                venue == CryptoVenue.OKX
                        ? CryptoSymbols.normalizeForOkx(symbol)
                        : CryptoSymbols.normalizeForBinance(symbol);
        List<FetchedCandle> fetched = adapter.fetchCandles(apiSymbol, syncInterval, safeLimit, productType);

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

    /**
     * Instrument-table symbol form: BINANCE SWAP uses the dashed collector canon (BTC-USDT) while
     * Binance SPOT stays dashless (BTCUSDT); OKX is always dashed.
     */
    private static String canonicalSymbol(CryptoVenue venue, String productType, String symbol) {
        if (venue == CryptoVenue.BINANCE && PRODUCT_TYPE_SPOT.equals(productType)) {
            return CryptoSymbols.normalizeForBinance(symbol);
        }
        return CryptoSymbols.normalizeForOkx(symbol);
    }

    private MarketDataAdapter resolveAdapter(CryptoVenue venue) {
        return switch (venue) {
            case BINANCE -> binanceRestAdapter;
            case OKX -> okxRestAdapter;
        };
    }

    private void upsertInstrument(
            CryptoVenue venue, String productType, String canonicalSymbol, String instrumentId) {
        Instant now = Instant.now();
        String[] baseQuote = CryptoSymbols.parseBaseQuote(venue, canonicalSymbol);
        Instrument instrument =
                instrumentRepository
                        .findByInstrumentId(instrumentId)
                        .orElseGet(
                                () ->
                                        new Instrument(
                                                instrumentId,
                                                AssetClass.CRYPTO,
                                                venue.name(),
                                                canonicalSymbol,
                                                canonicalSymbol,
                                                baseQuote[0],
                                                baseQuote[1],
                                                productType,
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
