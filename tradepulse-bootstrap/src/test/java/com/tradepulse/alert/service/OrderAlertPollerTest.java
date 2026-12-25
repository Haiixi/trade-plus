package com.tradepulse.alert.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.springframework.data.domain.PageRequest;

import com.tradepulse.alert.domain.AlertCursor;
import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.repo.AlertCursorRepository;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;

import tools.jackson.databind.json.JsonMapper;

/**
 * 订单轮询提醒（需求 A12）：强平单只发 {@code POSITION_LIQUIDATED}（CRITICAL、payload 各字段），
 * 不再重复发 {@code ORDER_FILLED}；普通成交与被拒分支保持原口径。
 */
class OrderAlertPollerTest {

    private static final long USER_ID = 9L;
    private static final long ACCOUNT_ID = 7L;
    private static final String INSTRUMENT = "BINANCE:SPOT:BTC-USDT";

    private final OrderRepository orderRepository = mock(OrderRepository.class);
    private final AccountRepository accountRepository = mock(AccountRepository.class);
    private final AlertCursorRepository cursorRepository = mock(AlertCursorRepository.class);
    private final AlertEventService eventService = mock(AlertEventService.class);

    private final OrderAlertPoller poller = new OrderAlertPoller(
            orderRepository, accountRepository, cursorRepository, eventService,
            JsonMapper.builder().build());

    private final Account account = mock(Account.class);

    @BeforeEach
    void setUp() {
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(account.getUserId()).thenReturn(USER_ID);
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(Optional.of(account));
        when(cursorRepository.findById(OrderAlertPoller.CURSOR_NAME))
                .thenReturn(Optional.of(AlertCursor.of(OrderAlertPoller.CURSOR_NAME)));
    }

    private Order order(
            long id,
            String status,
            String orderSource,
            String direction,
            String side,
            Integer leverage,
            BigDecimal margin) {
        Order order = new Order(
                UUID.randomUUID(), ACCOUNT_ID, INSTRUMENT, side,
                new BigDecimal("2.000000000000000000"), new BigDecimal("50000.000000000000000000"),
                status, "PAPER", "client-" + id, Instant.now(), Instant.now());
        order.setId(id);
        order.setOrderSource(orderSource);
        order.setDirection(direction);
        order.setPositionEffect("CLOSE");
        order.setLeverage(leverage);
        order.setMargin(margin);
        return order;
    }

    private void givenOrders(Order... orders) {
        when(orderRepository.findByIdGreaterThanOrderByIdAsc(
                eq(0L), eq(PageRequest.of(0, 100))))
                .thenReturn(List.of(orders));
    }

    private record Published(
            String type, AlertLevel level, String title, String body, String payload, String eventKey) {
    }

    private Published publish(int index) {
        ArgumentCaptor<String> type = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<AlertLevel> level = ArgumentCaptor.forClass(AlertLevel.class);
        ArgumentCaptor<String> title = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> body = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> payload = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> eventKey = ArgumentCaptor.forClass(String.class);
        verify(eventService, times(index + 1)).publish(
                eq(USER_ID), type.capture(), level.capture(), title.capture(),
                body.capture(), payload.capture(), eventKey.capture());
        return new Published(
                type.getAllValues().get(index),
                level.getAllValues().get(index),
                title.getAllValues().get(index),
                body.getAllValues().get(index),
                payload.getAllValues().get(index),
                eventKey.getAllValues().get(index));
    }

    @Test
    void liquidationOrderPublishesSinglePositionLiquidated() throws Exception {
        givenOrders(order(31L, "FILLED", "LIQUIDATION", "LONG", "SELL", 2,
                new BigDecimal("250.000000000000000000")));

        poller.poll();

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("POSITION_LIQUIDATED");
        assertThat(published.level()).isEqualTo(AlertLevel.CRITICAL);
        assertThat(published.title()).isEqualTo("已强平 BTC-USDT");
        assertThat(published.body())
                .isEqualTo("做多，杠杆 2 倍，强平价 50000，数量 2，退回保证金 250");
        assertThat(published.eventKey()).isEqualTo("liquidation:31");

        Map<String, Object> payload = JsonMapper.builder().build()
                .readValue(published.payload(), Map.class);
        assertThat(((Number) payload.get("orderId")).longValue()).isEqualTo(31L);
        assertThat(((Number) payload.get("accountId")).longValue()).isEqualTo(ACCOUNT_ID);
        assertThat(payload).containsEntry("instrumentId", INSTRUMENT)
                .containsEntry("direction", "LONG")
                .containsEntry("leverage", 2)
                .containsEntry("liquidationPrice", "50000.000000000000000000")
                .containsEntry("fillPrice", "50000.000000000000000000")
                .containsEntry("quantity", "2.000000000000000000")
                .containsEntry("returnedMargin", "250.000000000000000000");

        // 同一笔成交只出一条提醒：不再发 ORDER_FILLED
        verify(eventService, times(1)).publish(
                any(), any(), any(), any(), any(), any(), any());
        verify(eventService, never()).publish(
                any(), eq("ORDER_FILLED"), any(), any(), any(), any(), any());
    }

    @Test
    void liquidationOrderWithMissingMarginShowsDashAndNullPayloadValue() throws Exception {
        givenOrders(order(32L, "FILLED", "LIQUIDATION", "SHORT", "BUY", 1, null));

        poller.poll();

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("POSITION_LIQUIDATED");
        assertThat(published.body())
                .isEqualTo("做空，杠杆 1 倍，强平价 50000，数量 2，退回保证金 —");

        Map<String, Object> payload = JsonMapper.builder().build()
                .readValue(published.payload(), Map.class);
        assertThat(payload).containsKey("returnedMargin");
        assertThat(payload.get("returnedMargin")).isNull();
    }

    @Test
    void ordinaryFilledOrderStillPublishesOrderFilled() {
        givenOrders(order(33L, "FILLED", "MANUAL", "LONG", "BUY", 2, null));

        poller.poll();

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("ORDER_FILLED");
        assertThat(published.level()).isEqualTo(AlertLevel.INFO);
        assertThat(published.eventKey()).isEqualTo("order:33:FILLED");
    }

    @Test
    void rejectedOrderStillPublishesOrderRejected() {
        Order rejected = order(34L, "REJECTED", "MANUAL", "SHORT", "SELL", 3, null);
        rejected.setRejectReason("insufficient margin");
        givenOrders(rejected);

        poller.poll();

        Published published = publish(0);
        assertThat(published.type()).isEqualTo("ORDER_REJECTED");
        assertThat(published.level()).isEqualTo(AlertLevel.WARN);
        assertThat(published.body()).isEqualTo("原因：保证金不足");
        assertThat(published.eventKey()).isEqualTo("order:34:REJECTED");
    }
}
