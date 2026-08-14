package com.tradepulse.marketdata.ingest;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.List;

import jakarta.persistence.EntityManager;
import jakarta.persistence.PersistenceContext;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.marketdata.repo.CandleRepository;
import com.tradepulse.marketdata.domain.Candle;

@SpringBootTest
@Transactional
class BinanceFuturesIngestServiceIntegrationTest {

    private static final Instant TEST_OPEN_TIME = Instant.parse("2019-01-01T00:00:00Z");

    @Autowired
    private BinanceFuturesIngestService ingestService;

    @Autowired
    private CandleRepository candleRepository;

    @Autowired
    private BinanceFuturesCandleRollupService rollupService;

    @PersistenceContext
    private EntityManager entityManager;

    @Test
    void ingest_upsertsCanonicalSwapCandleIdempotently() {
        var request = new BinanceFuturesCandleBatchRequest(List.of(
                new BinanceFuturesCandleInput(
                        "BTCUSDT",
                        "5m",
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
                        "BINANCE:SWAP:BTC-USDT", "BINANCE", "5m", TEST_OPEN_TIME)
                .orElseThrow();
        assertThat(candle.getSource()).isEqualTo("BINANCE_FUTURES_REST");
        assertThat(candle.getClose()).isEqualByComparingTo("4050");
    }

    @Test
    void ingest_rollsCompleteFiveMinuteBarsUpToDaily() {
        Instant createdAt = Instant.parse("2019-01-02T00:00:00Z");
        Candle legacyHourly = candleRepository
                .findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                        "BINANCE:SWAP:BTC-USDT", "BINANCE", "1h", TEST_OPEN_TIME)
                .orElseGet(() -> new Candle(
                        "BINANCE:SWAP:BTC-USDT",
                        "BINANCE",
                        "1h",
                        TEST_OPEN_TIME,
                        BigDecimal.ONE,
                        BigDecimal.ONE,
                        BigDecimal.ONE,
                        BigDecimal.ONE,
                        BigDecimal.ZERO,
                        "TEST",
                        createdAt,
                        createdAt));
        legacyHourly.setOpen(new BigDecimal("100"));
        legacyHourly.setHigh(new BigDecimal("121"));
        legacyHourly.setLow(new BigDecimal("90"));
        legacyHourly.setClose(new BigDecimal("116"));
        legacyHourly.setVolume(new BigDecimal("12"));
        legacyHourly.setSource("BINANCE_FUTURES_REST");
        candleRepository.saveAndFlush(legacyHourly);
        List<BinanceFuturesCandleInput> inputs = new ArrayList<>();
        for (int index = 0; index < 288; index++) {
            BigDecimal open = BigDecimal.valueOf(100L + index);
            inputs.add(new BinanceFuturesCandleInput(
                    "BTCUSDT",
                    "5m",
                    TEST_OPEN_TIME.plusSeconds(index * 300L),
                    open,
                    open.add(BigDecimal.TEN),
                    open.subtract(BigDecimal.TEN),
                    open.add(BigDecimal.valueOf(5)),
                    BigDecimal.ONE,
                    "REST"));
        }

        BinanceFuturesIngestResponse response =
                ingestService.ingest(new BinanceFuturesCandleBatchRequest(inputs));
        entityManager.clear();

        assertThat(response.changed()).isEqualTo(288);
        assertThat(candles("15m")).hasSize(96);
        assertThat(candles("1h")).hasSize(24);
        assertThat(candles("1h").get(0).getSource()).isEqualTo("AGGREGATED_5M");
        assertThat(candles("4h")).hasSize(6);
        assertThat(candles("1d")).singleElement().satisfies(candle -> {
            assertThat(candle.getOpenTime()).isEqualTo(TEST_OPEN_TIME);
            assertThat(candle.getOpen()).isEqualByComparingTo("100");
            assertThat(candle.getHigh()).isEqualByComparingTo("397");
            assertThat(candle.getLow()).isEqualByComparingTo("90");
            assertThat(candle.getClose()).isEqualByComparingTo("392");
            assertThat(candle.getVolume()).isEqualByComparingTo("288");
            assertThat(candle.getSource()).isEqualTo("AGGREGATED_5M");
        });
    }

    @Test
    void rollupDaily_usesCompleteUtcCalendarBuckets() {
        Instant createdAt = Instant.parse("2024-01-01T00:00:00Z");
        LocalDate firstDay = LocalDate.of(2023, 1, 1);
        List<Candle> daily = new ArrayList<>();
        List<Instant> changedDays = new ArrayList<>();
        for (int dayIndex = 0; dayIndex < 365; dayIndex++) {
            Instant openTime = firstDay.plusDays(dayIndex).atStartOfDay(ZoneOffset.UTC).toInstant();
            BigDecimal open = BigDecimal.valueOf(100L + dayIndex);
            daily.add(new Candle(
                    "BINANCE:SWAP:ETH-USDT",
                    "BINANCE",
                    "1d",
                    openTime,
                    open,
                    open.add(BigDecimal.TEN),
                    open.subtract(BigDecimal.TEN),
                    open.add(BigDecimal.ONE),
                    BigDecimal.ONE,
                    "TEST",
                    createdAt,
                    createdAt));
            changedDays.add(openTime);
        }
        candleRepository.saveAll(daily);
        candleRepository.flush();

        rollupService.rollupDaily("BINANCE:SWAP:ETH-USDT", changedDays);

        Candle yearly = candleRepository
                .findByInstrumentIdAndVenueAndBarIntervalAndOpenTime(
                        "BINANCE:SWAP:ETH-USDT",
                        "BINANCE",
                        "1y",
                        Instant.parse("2023-01-01T00:00:00Z"))
                .orElseThrow();
        assertThat(yearly).satisfies(candle -> {
            assertThat(candle.getOpenTime()).isEqualTo(Instant.parse("2023-01-01T00:00:00Z"));
            assertThat(candle.getOpen()).isEqualByComparingTo("100");
            assertThat(candle.getHigh()).isEqualByComparingTo("474");
            assertThat(candle.getLow()).isEqualByComparingTo("90");
            assertThat(candle.getClose()).isEqualByComparingTo("465");
            assertThat(candle.getVolume()).isEqualByComparingTo("365");
        });
        assertThat(candlesInRange(
                        "BINANCE:SWAP:ETH-USDT",
                        "1M",
                        Instant.parse("2023-01-01T00:00:00Z"),
                        Instant.parse("2024-01-01T00:00:00Z")))
                .hasSize(12);
        assertThat(candlesInRange(
                        "BINANCE:SWAP:ETH-USDT",
                        "1w",
                        Instant.parse("2023-01-01T00:00:00Z"),
                        Instant.parse("2024-01-01T00:00:00Z")))
                .hasSize(52);
    }

    private List<Candle> candles(String interval) {
        return candlesInRange(
                "BINANCE:SWAP:BTC-USDT",
                interval,
                TEST_OPEN_TIME,
                TEST_OPEN_TIME.plus(1, java.time.temporal.ChronoUnit.DAYS));
    }

    private List<Candle> candlesInRange(
            String instrumentId, String interval, Instant fromInclusive, Instant toExclusive) {
        return candleRepository
                .findByInstrumentIdAndBarIntervalAndOpenTimeBetweenOrderByOpenTimeAsc(
                        instrumentId, interval, fromInclusive, toExclusive)
                .stream()
                .filter(candle -> candle.getOpenTime().isBefore(toExclusive))
                .toList();
    }
}
