package com.tradepulse.paper.service;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;

import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.dto.response.AccountStatsResponse;

class PaperStatsTest {

    private static Order filled(int seq, String instrumentId, String side, String qty, String price) {
        Instant t = Instant.parse("2026-01-01T00:00:00Z").plusSeconds(seq * 60L);
        return new Order(
                UUID.randomUUID(),
                1L,
                instrumentId,
                side,
                new BigDecimal(qty),
                new BigDecimal(price),
                "FILLED",
                "PAPER",
                "test-" + seq,
                t,
                t);
    }

    @Test
    void roundTrip_winCountsByRealizedPnl() {
        List<Order> orders = new ArrayList<>();
        orders.add(filled(1, "BINANCE:SWAP:BTC-USDT", "BUY", "1", "100"));
        orders.add(filled(2, "BINANCE:SWAP:BTC-USDT", "SELL", "1", "120"));
        orders.add(filled(3, "BINANCE:SWAP:BTC-USDT", "BUY", "1", "120"));
        orders.add(filled(4, "BINANCE:SWAP:BTC-USDT", "SELL", "1", "110"));

        AccountStatsResponse stats = PaperService.computeStats(orders, UUID.randomUUID());
        assertThat(stats.closedTrades()).isEqualTo(2);
        assertThat(stats.winCount()).isEqualTo(1);
        assertThat(stats.winRate()).isEqualTo("0.5");
        // (120-100)*1 + (110-120)*1 = 10
        assertThat(stats.realizedPnl()).isEqualTo("10");
    }

    @Test
    void partialClose_splitsAcrossLotsFifo() {
        List<Order> orders = new ArrayList<>();
        orders.add(filled(1, "X", "BUY", "2", "100"));
        orders.add(filled(2, "X", "BUY", "2", "104"));
        // 卖 3：先平第一笔 2 手（@100），再平第二笔 1 手（@104）
        orders.add(filled(3, "X", "SELL", "3", "102"));

        AccountStatsResponse stats = PaperService.computeStats(orders, UUID.randomUUID());
        assertThat(stats.closedTrades()).isEqualTo(1);
        // (102-100)*2 + (102-104)*1 = 4 - 2 = 2 > 0 → 记胜
        assertThat(stats.winCount()).isEqualTo(1);
        assertThat(stats.realizedPnl()).isEqualTo("2");
    }

    @Test
    void instrumentsArePairedIndependently() {
        List<Order> orders = new ArrayList<>();
        orders.add(filled(1, "A", "BUY", "1", "100"));
        orders.add(filled(2, "B", "BUY", "1", "50"));
        orders.add(filled(3, "A", "SELL", "1", "110"));
        orders.add(filled(4, "B", "SELL", "1", "45"));

        AccountStatsResponse stats = PaperService.computeStats(orders, UUID.randomUUID());
        assertThat(stats.closedTrades()).isEqualTo(2);
        assertThat(stats.winCount()).isEqualTo(1);
        assertThat(stats.realizedPnl()).isEqualTo("5");
    }

    @Test
    void noClosedTrades_winRateNull() {
        List<Order> orders = new ArrayList<>();
        orders.add(filled(1, "A", "BUY", "1", "100"));

        AccountStatsResponse stats = PaperService.computeStats(orders, UUID.randomUUID());
        assertThat(stats.closedTrades()).isZero();
        assertThat(stats.winRate()).isNull();
        assertThat(stats.realizedPnl()).isEqualTo("0");
    }

    @Test
    void sellWithoutHolding_isIgnored() {
        List<Order> orders = new ArrayList<>();
        orders.add(filled(1, "A", "SELL", "1", "100"));

        AccountStatsResponse stats = PaperService.computeStats(orders, UUID.randomUUID());
        assertThat(stats.closedTrades()).isZero();
        assertThat(stats.realizedPnl()).isEqualTo("0");
    }
}
