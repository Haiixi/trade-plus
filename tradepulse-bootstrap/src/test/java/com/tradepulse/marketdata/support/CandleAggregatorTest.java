package com.tradepulse.marketdata.support;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;

import org.junit.jupiter.api.Test;

import com.tradepulse.marketdata.domain.Candle;

class CandleAggregatorTest {

    @Test
    void aggregate_weekly_groupsIsoWeekAndBuildsOhlcv() {
        Instant asOf = Instant.parse("2026-08-07T07:00:00Z");
        List<Candle> daily =
                List.of(
                        daily("2026-08-03", "10", "11", "9.5", "10.5", "100", asOf),
                        daily("2026-08-04", "10.5", "12", "10", "11.5", "200", asOf),
                        daily("2026-08-05", "11.5", "11.8", "11", "11.2", "150", asOf),
                        // next ISO week (Monday 2026-08-10)
                        daily("2026-08-10", "11.2", "11.5", "11", "11.4", "50", asOf));

        List<Candle> weekly = CandleAggregator.aggregate(daily, "1w");

        assertThat(weekly).hasSize(2);
        assertThat(weekly.get(0).getOpenTime()).isEqualTo(Instant.parse("2026-08-03T00:00:00Z"));
        assertThat(weekly.get(0).getOpen()).isEqualByComparingTo("10");
        assertThat(weekly.get(0).getHigh()).isEqualByComparingTo("12");
        assertThat(weekly.get(0).getLow()).isEqualByComparingTo("9.5");
        assertThat(weekly.get(0).getClose()).isEqualByComparingTo("11.2");
        assertThat(weekly.get(0).getVolume()).isEqualByComparingTo("450");
        assertThat(weekly.get(0).getBarInterval()).isEqualTo("1w");
        assertThat(weekly.get(1).getOpenTime()).isEqualTo(Instant.parse("2026-08-10T00:00:00Z"));
        assertThat(weekly.get(1).getClose()).isEqualByComparingTo("11.4");
    }

    @Test
    void aggregate_monthly_and_yearly() {
        Instant asOf = Instant.parse("2026-08-07T07:00:00Z");
        List<Candle> daily =
                List.of(
                        daily("2026-01-15", "1", "2", "1", "1.5", "10", asOf),
                        daily("2026-01-20", "1.5", "3", "1.2", "2.5", "20", asOf),
                        daily("2026-02-01", "2.5", "2.8", "2", "2.2", "5", asOf),
                        daily("2027-01-05", "2.2", "2.3", "2.1", "2.15", "1", asOf));

        List<Candle> monthly = CandleAggregator.aggregate(daily, "1M");
        assertThat(monthly).hasSize(3);
        assertThat(monthly.get(0).getOpenTime()).isEqualTo(Instant.parse("2026-01-15T00:00:00Z"));
        assertThat(monthly.get(0).getHigh()).isEqualByComparingTo("3");
        assertThat(monthly.get(0).getClose()).isEqualByComparingTo("2.5");
        assertThat(monthly.get(1).getOpenTime()).isEqualTo(Instant.parse("2026-02-01T00:00:00Z"));
        assertThat(monthly.get(2).getOpenTime()).isEqualTo(Instant.parse("2027-01-05T00:00:00Z"));

        List<Candle> yearly = CandleAggregator.aggregate(daily, "1y");
        assertThat(yearly).hasSize(2);
        assertThat(yearly.get(0).getOpenTime()).isEqualTo(Instant.parse("2026-01-15T00:00:00Z"));
        assertThat(yearly.get(0).getHigh()).isEqualByComparingTo("3");
        assertThat(yearly.get(0).getClose()).isEqualByComparingTo("2.2");
        assertThat(yearly.get(0).getVolume()).isEqualByComparingTo("35");
        assertThat(yearly.get(1).getOpenTime()).isEqualTo(Instant.parse("2027-01-05T00:00:00Z"));
    }

    private static Candle daily(
            String day,
            String open,
            String high,
            String low,
            String close,
            String volume,
            Instant asOf) {
        Instant created = Instant.parse("2026-08-07T08:00:00Z");
        return new Candle(
                "CN:SPOT:TEST",
                "CN",
                "1d",
                Instant.parse(day + "T00:00:00Z"),
                new BigDecimal(open),
                new BigDecimal(high),
                new BigDecimal(low),
                new BigDecimal(close),
                new BigDecimal(volume),
                "CSV_IMPORT",
                asOf,
                created);
    }
}
