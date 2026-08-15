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
import com.tradepulse.marketdata.repo.InstrumentRepository;

@SpringBootTest
@Transactional
class CryptoIngestServiceIntegrationTest {

    private static final Instant OPEN_TIME = Instant.parse("2018-01-01T00:00:00Z");

    @Autowired
    private CryptoIngestService ingestService;

    @Autowired
    private InstrumentRepository instrumentRepository;

    @Autowired
    private CandleRepository candleRepository;

    @Test
    void ingestsDynamicBinanceSpotSymbolIdempotently() {
        CryptoCandleBatchRequest request = request("BINANCE", "SPOT", "TPTESTUSDT");

        CryptoIngestResponse first = ingestService.ingest(request);
        CryptoIngestResponse second = ingestService.ingest(request);

        assertThat(first.changed()).isEqualTo(1);
        assertThat(second.unchanged()).isEqualTo(1);
        assertThat(instrumentRepository.findByInstrumentId("BINANCE:SPOT:TPTESTUSDT"))
                .get()
                .satisfies(instrument -> {
                    assertThat(instrument.getProductType()).isEqualTo("SPOT");
                    assertThat(instrument.getBaseCurrency()).isEqualTo("TPTEST");
                    assertThat(instrument.getQuoteCurrency()).isEqualTo("USDT");
                });
        assertThat(candleRepository
                        .findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                                "BINANCE:SPOT:TPTESTUSDT", "BINANCE", "5m", OPEN_TIME))
                .get()
                .satisfies(candle -> assertThat(candle.getSource()).isEqualTo("BINANCE_SPOT_REST"));
    }

    @Test
    void ingestsOkxSwapAndReturnsItsCheckpoint() {
        ingestService.ingest(request("OKX", "SWAP", "TPTEST-USDT-SWAP"));

        CryptoCheckpointResponse checkpoints = ingestService.checkpoints(
                new CryptoCheckpointRequest("OKX", "SWAP", List.of("TPTEST-USDT-SWAP")));

        assertThat(checkpoints.items()).singleElement().satisfies(checkpoint -> {
            assertThat(checkpoint.instrumentId()).isEqualTo("OKX:SWAP:TPTEST-USDT-SWAP");
            assertThat(checkpoint.latestOpenTime()).isEqualTo(OPEN_TIME);
            assertThat(checkpoint.missingBarsIn72h()).isEqualTo(864);
            assertThat(checkpoint.lagSeconds()).isPositive();
        });
    }

    @Test
    void mapsDynamicBinanceSwapToCanonicalHyphenatedInstrument() {
        ingestService.ingest(request("BINANCE", "SWAP", "TPTESTUSDT"));

        assertThat(instrumentRepository.findByInstrumentId("BINANCE:SWAP:TPTEST-USDT")).isPresent();
    }

    @Test
    void reportsTheWholeRecentWindowMissingWhenNoCandlesExist() {
        CryptoCheckpointResponse checkpoints = ingestService.checkpoints(
                new CryptoCheckpointRequest("BINANCE", "SPOT", List.of("EMPTYTESTUSDT")));

        assertThat(checkpoints.items()).singleElement().satisfies(checkpoint -> {
            assertThat(checkpoint.latestOpenTime()).isNull();
            assertThat(checkpoint.missingBarsIn72h()).isEqualTo(864);
            assertThat(checkpoint.lagSeconds()).isEqualTo(-1);
        });
    }

    private static CryptoCandleBatchRequest request(String venue, String productType, String symbol) {
        return new CryptoCandleBatchRequest(
                venue,
                productType,
                List.of(new CryptoCandleInput(
                        symbol,
                        "5m",
                        OPEN_TIME,
                        new BigDecimal("100"),
                        new BigDecimal("110"),
                        new BigDecimal("90"),
                        new BigDecimal("105"),
                        new BigDecimal("12.5"),
                        "REST")));
    }
}
