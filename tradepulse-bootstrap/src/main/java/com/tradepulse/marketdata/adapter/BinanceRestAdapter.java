package com.tradepulse.marketdata.adapter;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import com.tradepulse.marketdata.support.CryptoSymbols;
import com.tradepulse.marketdata.support.CryptoSyncIntervals;

@Component
public class BinanceRestAdapter implements MarketDataAdapter {

    private static final String PRODUCT_TYPE_SWAP = "SWAP";

    private final RestClient spotRestClient;
    private final RestClient futuresRestClient;

    public BinanceRestAdapter(
            @Qualifier("binanceRestClient") RestClient spotRestClient,
            @Qualifier("binanceFuturesRestClient") RestClient futuresRestClient) {
        this.spotRestClient = spotRestClient;
        this.futuresRestClient = futuresRestClient;
    }

    @Override
    public CryptoVenue venue() {
        return CryptoVenue.BINANCE;
    }

    @Override
    public List<FetchedCandle> fetchCandles(
            String symbol, String interval, int limit, String productType) {
        String binanceInterval = CryptoSyncIntervals.toBinanceInterval(interval);
        boolean swap = PRODUCT_TYPE_SWAP.equals(productType);
        String path = swap ? "/fapi/v1/klines" : "/api/v3/klines";
        // The API takes dashless symbols (BTCUSDT) even when the instrument canon is BTC-USDT.
        String apiSymbol = CryptoSymbols.normalizeForBinance(symbol);
        RestClient client = swap ? futuresRestClient : spotRestClient;
        List<List<Object>> rows =
                client
                        .get()
                        .uri(
                                uriBuilder ->
                                        uriBuilder
                                                .path(path)
                                                .queryParam("symbol", apiSymbol)
                                                .queryParam("interval", binanceInterval)
                                                .queryParam("limit", limit)
                                                .build())
                        .retrieve()
                        .body(new ParameterizedTypeReference<>() {});

        if (rows == null || rows.isEmpty()) {
            return List.of();
        }

        Instant now = Instant.now();
        List<FetchedCandle> candles = new ArrayList<>(rows.size());
        for (List<Object> row : rows) {
            if (row.size() >= 7 && !Instant.ofEpochMilli(toLong(row.get(6))).isAfter(now)) {
                candles.add(parseRow(row));
            }
        }
        return candles;
    }

    private static FetchedCandle parseRow(List<Object> row) {
        long openTimeMs = toLong(row.get(0));
        return new FetchedCandle(
                Instant.ofEpochMilli(openTimeMs),
                toDecimal(row.get(1)),
                toDecimal(row.get(2)),
                toDecimal(row.get(3)),
                toDecimal(row.get(4)),
                toDecimal(row.get(5)));
    }

    private static long toLong(Object value) {
        if (value instanceof Number number) {
            return number.longValue();
        }
        return Long.parseLong(value.toString());
    }

    private static BigDecimal toDecimal(Object value) {
        return new BigDecimal(value.toString());
    }
}
