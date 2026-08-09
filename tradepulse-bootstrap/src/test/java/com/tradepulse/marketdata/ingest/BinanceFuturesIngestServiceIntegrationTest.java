package com.tradepulse.marketdata.ingest;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.repo.CandleRepository;

@SpringBootTest
@Transactional
class BinanceFuturesIngestServiceIntegrationTest {

    private static final Instant TEST_OPEN_TIME = Instant.parse("2019-01-01T00:00:00Z");

    @Autowired
    private BinanceFuturesIngestService ingestService;

    @Autowired
    private CandleRepository candleRepository;

    @Test
    void ingest_upsertsCanonicalSwapCandleIdempotently() {
        var request = new BinanceFuturesCandleBatchRequest(List.of(
                new BinanceFuturesCandleInput(
                        "BTCUSDT",
                        "1h",
                        TEST_OPEN_TIME,
                        new BigDecimal("4000"),
                        new BigDecimal("4100"),
                        new BigDecimal("3900"),
                        new BigDecimal("4050"),
                        new BigDecimal("12.5"),
                        "REST")));

        BinanceFuturesIngestResponse first = ingestService.ingest(request);
        BinanceFuturesIngestResponse second = ingestService.ingest(request);

        assertThat(first.changed()).isEqualTo(1);
        assertThat(first.unchanged()).isZero();
        assertThat(second.changed()).isZero();
        assertThat(second.unchanged()).isEqualTo(1);

        var candle = candleRepository
                .findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                        "BINANCE:SWAP:BTC-USDT", "BINANCE", "1h", TEST_OPEN_TIME)
                .orElseThrow();
        assertThat(candle.getSource()).isEqualTo("BINANCE_FUTURES_REST");
        assertThat(candle.getClose()).isEqualByComparingTo("4050");
    }
}
