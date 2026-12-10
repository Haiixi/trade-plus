package com.tradepulse.marketdata.job;

import static org.assertj.core.api.Assertions.assertThatCode;

import java.time.Duration;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.tradepulse.config.TradePulseProperties;

class CnPostMarketJobTest {

    @Test
    void run_whenEnabled_doesNotThrow() {
        var properties =
                new TradePulseProperties(
                        "v1",
                        new TradePulseProperties.PythonRuntime("http://localhost:8000"),
                        new TradePulseProperties.Jwt(
                                "test-secret-at-least-32-chars-long!!",
                                Duration.ofMinutes(15),
                                Duration.ofDays(30)),
                        new TradePulseProperties.Cors(List.of("http://localhost:5173")),
                        new TradePulseProperties.Marketdata(null, null, null, null, null),
                        new TradePulseProperties.CnPostMarket(true, null),
                        null,
                        null);

        CnPostMarketJob job = new CnPostMarketJob(properties);
        assertThatCode(job::run).doesNotThrowAnyException();
    }

    @Test
    void run_whenDisabled_doesNotThrow() {
        var properties =
                new TradePulseProperties(
                        "v1",
                        new TradePulseProperties.PythonRuntime("http://localhost:8000"),
                        new TradePulseProperties.Jwt(
                                "test-secret-at-least-32-chars-long!!",
                                Duration.ofMinutes(15),
                                Duration.ofDays(30)),
                        new TradePulseProperties.Cors(List.of("http://localhost:5173")),
                        null,
                        new TradePulseProperties.CnPostMarket(false, null),
                        null,
                        null);

        CnPostMarketJob job = new CnPostMarketJob(properties);
        assertThatCode(job::run).doesNotThrowAnyException();
    }
}
