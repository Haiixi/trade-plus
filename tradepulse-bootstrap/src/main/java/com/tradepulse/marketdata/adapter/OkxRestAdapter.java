package com.tradepulse.marketdata.adapter;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

import org.springframework.beans.factory.annotation.Qualifier;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;

import com.tradepulse.marketdata.support.CryptoSyncIntervals;

@Component
public class OkxRestAdapter implements MarketDataAdapter {

    private final RestClient restClient;

    public OkxRestAdapter(@Qualifier("okxRestClient") RestClient restClient) {
        this.restClient = restClient;
    }

    @Override
    public CryptoVenue venue() {
        return CryptoVenue.OKX;
    }

    @Override
    public List<FetchedCandle> fetchCandles(
            String symbol, String interval, int limit, String productType) {
        String bar = CryptoSyncIntervals.toOkxBar(interval);
        // /api/v5/market/candles caps limit at 300 per request.
        int safeLimit = Math.min(limit, 300);
        OkxCandlesResponse response =
                restClient
                        .get()
                        .uri(
                                uriBuilder ->
                                        uriBuilder
                                                .path("/api/v5/market/candles")
                                                .queryParam("instId", symbol)
                                                .queryParam("bar", bar)
                                                .queryParam("limit", safeLimit)
                                                .build())
                        .retrieve()
                        .body(OkxCandlesResponse.class);

        if (response == null
                || !"0".equals(response.code())
                || response.data() == null
                || response.data().isEmpty()) {
            return List.of();
        }

        List<FetchedCandle> candles = new ArrayList<>(response.data().size());
        for (List<String> row : response.data()) {
            if (row.size() >= 9 && "1".equals(row.get(8))) {
                candles.add(parseRow(row));
            }
        }
        Collections.reverse(candles);
        return candles;
    }

    private static FetchedCandle parseRow(List<String> row) {
        return new FetchedCandle(
                Instant.ofEpochMilli(Long.parseLong(row.get(0))),
                new BigDecimal(row.get(1)),
                new BigDecimal(row.get(2)),
                new BigDecimal(row.get(3)),
                new BigDecimal(row.get(4)),
                new BigDecimal(row.get(5)));
    }

    private record OkxCandlesResponse(String code, List<List<String>> data) {}
}
