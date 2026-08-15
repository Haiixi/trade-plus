package com.tradepulse.marketdata.adapter;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.core.ParameterizedTypeReference;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import com.tradepulse.marketdata.support.CryptoSyncIntervals;

@Component
public class BinanceRestAdapter implements MarketDataAdapter {

    private final RestClient restClient;

    public BinanceRestAdapter(@Qualifier("binanceRestClient") RestClient restClient) {
        this.restClient = restClient;
    }

    @Override
    public CryptoVenue venue() {
        return CryptoVenue.BINANCE;
    }

    @Override
    public List<FetchedCandle> fetchCandles(String symbol, String interval, int limit) {
        String binanceInterval = CryptoSyncIntervals.toBinanceInterval(interval);
        List<List<Object>> rows =
                restClient
                        .get()
                        .uri(
                                uriBuilder ->
                                        uriBuilder
                                                .path("/api/v3/klines")
                                                .queryParam("symbol", symbol)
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
