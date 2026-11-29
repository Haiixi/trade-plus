package com.tradepulse.position.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;

import org.junit.jupiter.api.Test;

class ZoneStopResolverTest {

    private static BigDecimal d(String value) {
        return new BigDecimal(value);
    }

    @Test
    void longUsesBottomMinusBuffer() {
        SizingInput input = SizingInput.builder()
                .side(Side.LONG)
                .stopMode(StopMode.ZONE)
                .entry(d("1895"))
                .zone(d("1900"), d("1880"))
                .atr(d("30"))
                .build();

        ResolvedStop stop = ZoneStopResolver.resolve(input);

        // buffer = max(0.25×30=7.5, 10%×20=2) = 7.5
        assertThat(stop.buffer()).isEqualByComparingTo("7.5");
        assertThat(stop.stop()).isEqualByComparingTo("1872.5");
        assertThat(stop.distance()).isEqualByComparingTo("22.5");
        assertThat(stop.entryOutsideZone()).isFalse();
    }

    @Test
    void shortUsesTopPlusBuffer() {
        SizingInput input = SizingInput.builder()
                .side(Side.SHORT)
                .stopMode(StopMode.ZONE)
                .entry(d("1905"))
                .zone(d("1920"), d("1900"))
                .atr(d("30"))
                .build();

        ResolvedStop stop = ZoneStopResolver.resolve(input);

        assertThat(stop.buffer()).isEqualByComparingTo("7.5");
        assertThat(stop.stop()).isEqualByComparingTo("1927.5");
        assertThat(stop.distance()).isEqualByComparingTo("22.5");
    }

    @Test
    void bufferFallsBackToTenPercentHeightWithoutAtr() {
        SizingInput input = SizingInput.builder()
                .side(Side.LONG)
                .stopMode(StopMode.ZONE)
                .entry(d("1900"))
                .zone(d("1900"), d("1700"))
                .build();

        ResolvedStop stop = ZoneStopResolver.resolve(input);

        assertThat(stop.buffer()).isEqualByComparingTo("20");
        assertThat(stop.stop()).isEqualByComparingTo("1680");
    }

    @Test
    void tickSizeCanDominateBuffer() {
        SizingInput input = SizingInput.builder()
                .side(Side.LONG)
                .stopMode(StopMode.ZONE)
                .entry(d("100.5"))
                .zone(d("100.5"), d("100"))
                .atr(d("0.1"))
                .tickSize(d("0.5"))
                .build();

        ResolvedStop stop = ZoneStopResolver.resolve(input);

        // max(0.025, 0.05, 1.0) = 1.0
        assertThat(stop.buffer()).isEqualByComparingTo("1.0");
        assertThat(stop.stop()).isEqualByComparingTo("99");
    }

    @Test
    void entryOutsideZoneIsFlaggedBeyondThirtyPercent() {
        SizingInput input = SizingInput.builder()
                .side(Side.LONG)
                .stopMode(StopMode.ZONE)
                .entry(d("1960"))
                .zone(d("1900"), d("1880"))
                .atr(d("30"))
                .build();

        ResolvedStop stop = ZoneStopResolver.resolve(input);

        // 距下沿 80 > 30%×20=6
        assertThat(stop.entryOutsideZone()).isTrue();
    }

    @Test
    void priceModeKeepsGivenStop() {
        SizingInput input = SizingInput.builder()
                .side(Side.LONG)
                .stopMode(StopMode.PRICE)
                .entry(d("2000"))
                .stop(d("1900"))
                .build();

        ResolvedStop stop = ZoneStopResolver.resolve(input);

        assertThat(stop.stop()).isEqualByComparingTo("1900");
        assertThat(stop.distance()).isEqualByComparingTo("100");
        assertThat(stop.buffer()).isEqualByComparingTo("0");
    }
}
