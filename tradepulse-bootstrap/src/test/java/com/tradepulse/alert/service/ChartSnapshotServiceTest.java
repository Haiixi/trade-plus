package com.tradepulse.alert.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;

import org.junit.jupiter.api.Test;

class ChartSnapshotServiceTest {

    private final ChartSnapshotService service = new ChartSnapshotService(null);

    static List<ChartSnapshotService.Bar> bars() {
        List<ChartSnapshotService.Bar> list = new ArrayList<>();
        double price = 1900;
        for (int i = 0; i < 40; i++) {
            double open = price;
            double close = open + (i % 3 == 0 ? 12 : -9);
            list.add(new ChartSnapshotService.Bar(
                    Instant.parse("2026-11-29T00:00:00Z").plusSeconds(3600L * i),
                    open,
                    Math.max(open, close) + 6,
                    Math.min(open, close) - 6,
                    close));
            price = close;
        }
        return list;
    }

    @Test
    void rendersPngWithPriceLines() {
        byte[] png = service.draw(
                "BINANCE:SPOT:ETHUSDT",
                "1h",
                bars(),
                new BigDecimal("1900"),
                new BigDecimal("1870"),
                new BigDecimal("1960"));

        assertThat(png.length).isGreaterThan(2_000);
        assertThat(png[0] & 0xFF).isEqualTo(0x89);
        assertThat(new String(new byte[] {png[1], png[2], png[3]})).isEqualTo("PNG");
    }

    @Test
    void yMappingIsMonotonicAndBounded() {
        BigDecimal min = new BigDecimal("100");
        BigDecimal max = new BigDecimal("200");
        int plotH = 300;

        int yTop = ChartSnapshotService.yOf(max, min, max, plotH);
        int yBottom = ChartSnapshotService.yOf(min, min, max, plotH);
        int yMid = ChartSnapshotService.yOf(new BigDecimal("150"), min, max, plotH);

        assertThat(yTop).isLessThan(yMid);
        assertThat(yMid).isLessThan(yBottom);
        assertThat(yTop).isGreaterThanOrEqualTo(0);
        assertThat(yBottom).isLessThanOrEqualTo(ChartSnapshotService.HEIGHT);
    }

    @Test
    void flatRangeDoesNotDivideByZero() {
        BigDecimal same = new BigDecimal("100");
        assertThat(ChartSnapshotService.yOf(same, same, same, 100)).isGreaterThan(0);
    }

    @Test
    void emptyCandlesRejected() {
        var repo = org.mockito.Mockito.mock(com.tradepulse.marketdata.repo.CandleRepository.class);
        org.mockito.Mockito.when(repo.findByInstrumentIdAndBarIntervalOrderByOpenTimeDesc(
                        org.mockito.ArgumentMatchers.anyString(),
                        org.mockito.ArgumentMatchers.anyString(),
                        org.mockito.ArgumentMatchers.any()))
                .thenReturn(java.util.List.of());
        var svc = new ChartSnapshotService(repo);

        assertThatThrownBy(() -> svc.render("X", "1h", 120, null, null, null))
                .isInstanceOf(IllegalStateException.class)
                .hasMessageContaining("无 K 线数据");
    }
}
