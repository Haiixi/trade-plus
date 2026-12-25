package com.tradepulse.position.domain;

import static org.assertj.core.api.Assertions.assertThat;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;

import com.tradepulse.paper.domain.Order;

/** 平仓记录计算器：FIFO 配对、部分平仓、跨标的、超量只计匹配部分、零盈亏打断连亏。 */
class ClosedTradeCalculatorTest {

    private static final Instant BASE = Instant.parse("2026-01-01T00:00:00Z");

    /** 构造 FILLED 订单：createdAt 在前、updatedAt 为成交时刻（与 Python 落库一致）。 */
    private static Order filled(long id, String instrumentId, String side, String qty, String price, Instant closedAt) {
        Order order = new Order(
                UUID.randomUUID(),
                1L,
                instrumentId,
                side,
                new BigDecimal(qty),
                new BigDecimal(price),
                "FILLED",
                "PAPER",
                "test-" + id,
                closedAt.minusSeconds(5),
                closedAt);
        setId(order, id);
        return order;
    }

    /** Order.id 无公开 setter，测试里用反射注入以保证输入严格按 id 升序。 */
    private static void setId(Order order, long id) {
        try {
            var field = Order.class.getDeclaredField("id");
            field.setAccessible(true);
            field.set(order, id);
        } catch (ReflectiveOperationException ex) {
            throw new IllegalStateException(ex);
        }
    }

    @Test
    void singleInstrument_fifoRoundTrips() {
        List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(List.of(
                filled(1, "BTC", "BUY", "1", "100", BASE),
                filled(2, "BTC", "SELL", "1", "120", BASE.plusSeconds(60)),
                filled(3, "BTC", "BUY", "1", "120", BASE.plusSeconds(120)),
                filled(4, "BTC", "SELL", "1", "110", BASE.plusSeconds(180))));

        assertThat(trades).hasSize(2);
        assertThat(trades.get(0).pnl()).isEqualByComparingTo("20");
        assertThat(trades.get(1).pnl()).isEqualByComparingTo("-10");
        assertThat(trades.get(0).closedAt()).isEqualTo(BASE.plusSeconds(60));
        assertThat(trades.get(1).closedAt()).isEqualTo(BASE.plusSeconds(180));
        assertThat(trades.get(0).quantity()).isEqualByComparingTo("1");
        assertThat(trades.get(0).notional()).isEqualByComparingTo("120");
    }

    @Test
    void partialClose_splitsAcrossLotsFifo() {
        List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(List.of(
                filled(1, "X", "BUY", "2", "100", BASE),
                filled(2, "X", "BUY", "2", "104", BASE.plusSeconds(60)),
                filled(3, "X", "SELL", "3", "102", BASE.plusSeconds(120))));

        assertThat(trades).hasSize(1);
        ClosedTradeCalculator.ClosedTrade trade = trades.get(0);
        // 匹配 2 手 @100 + 1 手 @104：pnl = (102-100)*2 + (102-104)*1 = 2
        assertThat(trade.pnl()).isEqualByComparingTo("2");
        assertThat(trade.quantity()).isEqualByComparingTo("3");
        assertThat(trade.orderId()).isEqualTo(3L);
    }

    @Test
    void instrumentsArePairedIndependently() {
        List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(List.of(
                filled(1, "A", "BUY", "1", "100", BASE),
                filled(2, "B", "BUY", "1", "50", BASE),
                filled(3, "A", "SELL", "1", "110", BASE.plusSeconds(60)),
                filled(4, "B", "SELL", "1", "45", BASE.plusSeconds(120))));

        assertThat(trades).hasSize(2);
        assertThat(trades.get(0).instrumentId()).isEqualTo("A");
        assertThat(trades.get(0).pnl()).isEqualByComparingTo("10");
        assertThat(trades.get(1).instrumentId()).isEqualTo("B");
        assertThat(trades.get(1).pnl()).isEqualByComparingTo("-5");
    }

    @Test
    void sellExceedingHolding_onlyMatchedPartIsCounted() {
        List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(List.of(
                filled(1, "A", "BUY", "1", "100", BASE),
                filled(2, "A", "SELL", "3", "110", BASE.plusSeconds(60))));

        assertThat(trades).hasSize(1);
        ClosedTradeCalculator.ClosedTrade trade = trades.get(0);
        // 只匹配 1 手：pnl = (110-100)*1 = 10，数量取匹配部分
        assertThat(trade.quantity()).isEqualByComparingTo("1");
        assertThat(trade.pnl()).isEqualByComparingTo("10");
    }

    @Test
    void sellWithoutHolding_isIgnored() {
        List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(List.of(
                filled(1, "A", "SELL", "1", "100", BASE)));

        assertThat(trades).isEmpty();
    }

    @Test
    void zeroPnl_isRecordedAsBreakEvenTrade() {
        List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(List.of(
                filled(1, "A", "BUY", "1", "100", BASE),
                filled(2, "A", "SELL", "1", "100", BASE.plusSeconds(60))));

        assertThat(trades).hasSize(1);
        assertThat(trades.get(0).pnl()).isEqualByComparingTo("0");
    }

    @Test
    void closedAt_fallsBackToCreatedAt_whenUpdatedAtMissing() {
        Order sell = new Order(
                UUID.randomUUID(), 1L, "A", "SELL", new BigDecimal("1"), new BigDecimal("110"),
                "FILLED", "PAPER", "test-x", BASE.plusSeconds(30), null);
        List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(List.of(
                filled(1, "A", "BUY", "1", "100", BASE),
                sell));

        // updatedAt 缺失的历史行：closedAt 退回 created_at
        assertThat(trades).hasSize(1);
        assertThat(trades.get(0).closedAt()).isEqualTo(BASE.plusSeconds(30));
    }

    // —— 需求 A12：方向感知 FIFO ——

    /** 显式方向的空头往返：开空 1@100、平空 1@90 → 空头盈亏 (100−90)×1 = 10。 */
    @Test
    void shortRoundTrip_pnlIsReversed() {
        Order openShort = filled(1, "A", "SELL", "1", "100", BASE);
        openShort.setDirection("SHORT");
        openShort.setPositionEffect("OPEN");
        Order closeShort = filled(2, "A", "BUY", "1", "90", BASE.plusSeconds(60));
        closeShort.setDirection("SHORT");
        closeShort.setPositionEffect("CLOSE");

        List<ClosedTradeCalculator.ClosedTrade> trades =
                ClosedTradeCalculator.calculate(List.of(openShort, closeShort));

        assertThat(trades).hasSize(1);
        assertThat(trades.get(0).pnl()).isEqualByComparingTo("10");
        assertThat(trades.get(0).quantity()).isEqualByComparingTo("1");
    }

    /** 多空并存互不配对：多头平仓单不消耗空头手数、空头平仓单不消耗多头手数。 */
    @Test
    void longAndShortLotsArePairedIndependently() {
        Order longOpen = filled(1, "A", "BUY", "1", "100", BASE);
        longOpen.setDirection("LONG");
        longOpen.setPositionEffect("OPEN");
        Order shortOpen = filled(2, "A", "SELL", "2", "100", BASE.plusSeconds(30));
        shortOpen.setDirection("SHORT");
        shortOpen.setPositionEffect("OPEN");
        Order longClose = filled(3, "A", "SELL", "1", "110", BASE.plusSeconds(60));
        longClose.setDirection("LONG");
        longClose.setPositionEffect("CLOSE");
        Order shortClose = filled(4, "A", "BUY", "1", "95", BASE.plusSeconds(90));
        shortClose.setDirection("SHORT");
        shortClose.setPositionEffect("CLOSE");

        List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(
                List.of(longOpen, shortOpen, longClose, shortClose));

        assertThat(trades).hasSize(2);
        assertThat(trades.get(0).pnl()).isEqualByComparingTo("10");
        assertThat(trades.get(1).pnl()).isEqualByComparingTo("5");
    }

    /** 旧订单（开平为空）等价于改动前：买入开多、卖出平多，方向缺省 LONG。 */
    @Test
    void legacyOrdersWithoutEffectKeepOldLongPairing() {
        List<ClosedTradeCalculator.ClosedTrade> trades = ClosedTradeCalculator.calculate(List.of(
                filled(1, "A", "BUY", "2", "100", BASE),
                filled(2, "A", "SELL", "1", "120", BASE.plusSeconds(60)),
                filled(3, "A", "BUY", "1", "120", BASE.plusSeconds(120)),
                filled(4, "A", "SELL", "1", "110", BASE.plusSeconds(180))));

        // 与改动前一致：FIFO 2@100，第一笔平 1@120 → 20；第二笔平剩余 1@100 → 10
        assertThat(trades).hasSize(2);
        assertThat(trades.get(0).pnl()).isEqualByComparingTo("20");
        assertThat(trades.get(1).pnl()).isEqualByComparingTo("10");
    }
}
