package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.UUID;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import com.tradepulse.marketdata.domain.Candle;
import com.tradepulse.marketdata.repo.CandleRepository;

/**
 * 账户估值两种取价口径（需求 §16.4）：
 * {@code markPrice} 是估值口径（1d → 1h，供权益 / 风控），本轮不改；
 * {@code latestClose} 是展示口径——5m / 15m / 1h / 4h / 1d 里 open_time 最新的一根收盘价
 * （同一 open_time 取周期更细的），盘中新 K 线到来即刷新，不再被日线忽略。
 */
@SpringBootTest
class AccountValuationServiceTest {

    @Autowired
    private AccountValuationService valuationService;

    @Autowired
    private CandleRepository candleRepository;

    private static Candle candle(
            String instrumentId, String interval, Instant openTime, String close) {
        return new Candle(
                instrumentId, "TEST", interval, openTime,
                new BigDecimal(close), new BigDecimal(close),
                new BigDecimal(close), new BigDecimal(close),
                new BigDecimal("100"), "TEST", Instant.now(), Instant.now());
    }

    /** 日线是昨天、5 分钟是今天：现价取 5 分钟收盘（盘中新 K 线不被日线忽略）。 */
    @Test
    void latestClosePrefersNewerFineIntervalOverOlderDaily() {
        String instrumentId = "TEST:LC:" + UUID.randomUUID().toString().substring(0, 8);
        Instant now = Instant.now().truncatedTo(ChronoUnit.SECONDS);
        candleRepository.save(candle(instrumentId, "1d", now.minus(1, ChronoUnit.DAYS), "100"));
        candleRepository.save(candle(instrumentId, "5m", now.minus(5, ChronoUnit.MINUTES), "102.5"));

        assertThat(valuationService.latestClose(instrumentId))
                .hasValueSatisfying(close -> assertThat(close).isEqualByComparingTo("102.5"));
    }

    /** open_time 相同：取周期更细的（5m 胜过 1d）。 */
    @Test
    void latestClosePrefersFinerIntervalOnSameOpenTime() {
        String instrumentId = "TEST:LC:" + UUID.randomUUID().toString().substring(0, 8);
        Instant openTime = Instant.now().truncatedTo(ChronoUnit.SECONDS);
        candleRepository.save(candle(instrumentId, "1d", openTime, "100"));
        candleRepository.save(candle(instrumentId, "5m", openTime, "101"));

        assertThat(valuationService.latestClose(instrumentId))
                .hasValueSatisfying(close -> assertThat(close).isEqualByComparingTo("101"));
    }

    /** 只有日线：取日线收盘。 */
    @Test
    void latestCloseFallsBackToDailyWhenOnlyDailyExists() {
        String instrumentId = "TEST:LC:" + UUID.randomUUID().toString().substring(0, 8);
        candleRepository.save(
                candle(instrumentId, "1d", Instant.now().minus(1, ChronoUnit.DAYS), "99.9"));

        assertThat(valuationService.latestClose(instrumentId))
                .hasValueSatisfying(close -> assertThat(close).isEqualByComparingTo("99.9"));
    }

    /** 一个周期都没有：返回空（调用方回退 markPrice / 均价）。 */
    @Test
    void latestCloseReturnsEmptyWithoutCandles() {
        String instrumentId = "TEST:LC:" + UUID.randomUUID().toString().substring(0, 8);

        assertThat(valuationService.latestClose(instrumentId)).isEmpty();
    }

    /** 估值口径 markPrice 保持不变（本轮不改）：只有 5m 时取不到（不在 1d / 1h 里）。 */
    @Test
    void markPriceKeepsValuationScopeDailyThenHourly() {
        String instrumentId = "TEST:LC:" + UUID.randomUUID().toString().substring(0, 8);
        candleRepository.save(candle(
                instrumentId, "5m", Instant.now().minus(5, ChronoUnit.MINUTES), "102.5"));

        assertThat(valuationService.markPrice(instrumentId)).isEmpty();
    }
}
