package com.tradepulse.marketdata.adapter;

import static org.assertj.core.api.Assertions.assertThat;

import java.time.Instant;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.web.client.RestClient;

import okhttp3.mockwebserver.MockResponse;
import okhttp3.mockwebserver.MockWebServer;

class CryptoRestAdapterTest {

    private MockWebServer server;

    @BeforeEach
    void setUp() throws Exception {
        server = new MockWebServer();
        server.start();
    }

    @AfterEach
    void tearDown() throws Exception {
        server.shutdown();
    }

    @Test
    void binanceDropsTheStillOpenCandle() {
        long closedOpen = Instant.parse("2024-01-01T00:00:00Z").toEpochMilli();
        long closedEnd = closedOpen + 86_399_999L;
        long futureOpen = Instant.now().plusSeconds(3600).toEpochMilli();
        long futureEnd = futureOpen + 86_399_999L;
        server.enqueue(json("[[%d,\"1\",\"2\",\"0.5\",\"1.5\",\"10\",%d],"
                .formatted(closedOpen, closedEnd)
                + "[%d,\"1\",\"2\",\"0.5\",\"1.5\",\"10\",%d]]"
                        .formatted(futureOpen, futureEnd)));
        BinanceRestAdapter adapter = new BinanceRestAdapter(restClient());

        var result = adapter.fetchCandles("BTCUSDT", "1d", 2);

        assertThat(result).singleElement().satisfies(candle ->
                assertThat(candle.openTime()).isEqualTo(Instant.ofEpochMilli(closedOpen)));
    }

    @Test
    void okxKeepsOnlyConfirmedCandles() {
        server.enqueue(json(
                "{\"code\":\"0\",\"data\":["
                        + "[\"1704067200000\",\"1\",\"2\",\"0.5\",\"1.5\",\"10\",\"0\",\"0\",\"1\"],"
                        + "[\"1704153600000\",\"1\",\"2\",\"0.5\",\"1.5\",\"10\",\"0\",\"0\",\"0\"]]}"));
        OkxRestAdapter adapter = new OkxRestAdapter(restClient());

        var result = adapter.fetchCandles("BTC-USDT", "1d", 2);

        assertThat(result).singleElement().satisfies(candle ->
                assertThat(candle.openTime()).isEqualTo(Instant.parse("2024-01-01T00:00:00Z")));
    }

    private RestClient restClient() {
        return RestClient.builder().baseUrl(server.url("/").toString()).build();
    }

    private static MockResponse json(String body) {
        return new MockResponse().setHeader("Content-Type", "application/json").setBody(body);
    }
}
