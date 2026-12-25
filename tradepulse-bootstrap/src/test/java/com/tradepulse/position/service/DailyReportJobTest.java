package com.tradepulse.position.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneOffset;
import java.util.List;
import java.util.Optional;
import java.util.UUID;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;

import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.service.AlertEventService;
import com.tradepulse.paper.domain.Account;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;

/** 每日报告：昨日有订单的账户发一条；无订单不发；盈亏与胜率按昨日平仓口径。 */
class DailyReportJobTest {

    private static final long USER_ID = 9L;
    private static final long ACCOUNT_ID = 7L;
    private static final LocalDate DAY = LocalDate.of(2026, 12, 4);
    private static final Instant FROM = DAY.atStartOfDay().toInstant(ZoneOffset.UTC);
    private static final Instant TO = DAY.plusDays(1).atStartOfDay().toInstant(ZoneOffset.UTC);

    private final AccountRepository accountRepository = mock(AccountRepository.class);
    private final OrderRepository orderRepository = mock(OrderRepository.class);
    private final PositionRepository positionRepository = mock(PositionRepository.class);
    private final AccountValuationService valuation = mock(AccountValuationService.class);
    private final AlertEventService alertEventService = mock(AlertEventService.class);

    private final DailyReportJob job = new DailyReportJob(
            accountRepository, orderRepository, positionRepository, valuation, alertEventService);

    private final Account account = mock(Account.class);

    @BeforeEach
    void setUp() {
        when(account.getId()).thenReturn(ACCOUNT_ID);
        when(account.getUserId()).thenReturn(USER_ID);
        when(accountRepository.findById(ACCOUNT_ID)).thenReturn(Optional.of(account));
    }

    private static Order order(String side, String qty, String price, Instant filledAt) {
        return new Order(
                UUID.randomUUID(),
                ACCOUNT_ID,
                "ETH-USDT",
                side,
                new BigDecimal(qty),
                new BigDecimal(price),
                "FILLED",
                "PAPER",
                "test-" + filledAt,
                filledAt.minusSeconds(60),
                filledAt);
    }

    @Test
    void accountWithOrdersYesterdayGetsOneReport() {
        when(orderRepository.findAccountIdsWithOrdersBetween(FROM, TO)).thenReturn(List.of(ACCOUNT_ID));
        // 昨日两笔盈利平仓（+10、+20），次日一笔亏损不计入
        Instant inDay = DAY.atStartOfDay().toInstant(ZoneOffset.UTC).plusSeconds(3600);
        Instant before = DAY.minusDays(1).atStartOfDay().toInstant(ZoneOffset.UTC);
        Instant after = DAY.plusDays(1).atStartOfDay().toInstant(ZoneOffset.UTC).plusSeconds(3600);
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(ACCOUNT_ID, "FILLED")).thenReturn(List.of(
                order("BUY", "1", "100", before),
                order("SELL", "1", "110", inDay),
                order("BUY", "1", "100", before.minusSeconds(10)),
                order("SELL", "1", "120", inDay.plusSeconds(300)),
                order("BUY", "1", "100", before.minusSeconds(20)),
                order("SELL", "1", "50", after)));
        when(orderRepository.countByAccountIdAndCreatedAtGreaterThanEqualAndCreatedAtLessThan(
                eq(ACCOUNT_ID), eq(FROM), eq(TO))).thenReturn(5L);
        when(valuation.equityOf(account)).thenReturn(new BigDecimal("9800"));
        when(positionRepository.findByAccountIdOrderByInstrumentIdAsc(ACCOUNT_ID))
                .thenReturn(List.of(new Position(ACCOUNT_ID, "ETH-USDT", new BigDecimal("1"), new BigDecimal("100"), null)));

        job.reportFor(DAY);

        ArgumentCaptor<String> type = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<AlertLevel> level = ArgumentCaptor.forClass(AlertLevel.class);
        ArgumentCaptor<String> title = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> body = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> payload = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> eventKey = ArgumentCaptor.forClass(String.class);
        verify(alertEventService, times(1)).publish(
                eq(USER_ID), type.capture(), level.capture(), title.capture(),
                body.capture(), payload.capture(), eventKey.capture());
        assertThat(type.getValue()).isEqualTo("DAILY_REPORT");
        assertThat(level.getValue()).isEqualTo(AlertLevel.INFO);
        assertThat(title.getValue())
                .isEqualTo("日报 2026-12-04：已实现盈亏 30.0（2 笔，胜率 100.0%）");
        assertThat(body.getValue())
                .contains("平仓 2 笔（胜 2 / 负 0）")
                .contains("昨日订单 5 笔")
                .contains("当前权益 9800.0")
                .contains("当前持仓 1 个");
        assertThat(eventKey.getValue()).isEqualTo("daily-report:" + ACCOUNT_ID + ":2026-12-04");
        assertThat(payload.getValue()).contains("\"realizedPnl\":\"30\"").contains("\"closedTrades\":2");
    }

    @Test
    void closedWithoutTradesStillReportsZeroPnl() {
        // 昨日创建过订单但没有平仓：日报仍然发出（0 笔、0 盈亏）
        when(orderRepository.findAccountIdsWithOrdersBetween(FROM, TO)).thenReturn(List.of(ACCOUNT_ID));
        when(orderRepository.findByAccountIdAndStatusOrderByIdAsc(ACCOUNT_ID, "FILLED")).thenReturn(List.of());
        when(orderRepository.countByAccountIdAndCreatedAtGreaterThanEqualAndCreatedAtLessThan(
                eq(ACCOUNT_ID), eq(FROM), eq(TO))).thenReturn(1L);
        when(valuation.equityOf(account)).thenReturn(new BigDecimal("10000"));
        when(positionRepository.findByAccountIdOrderByInstrumentIdAsc(ACCOUNT_ID)).thenReturn(List.of());

        job.reportFor(DAY);

        ArgumentCaptor<String> title = ArgumentCaptor.forClass(String.class);
        verify(alertEventService, times(1)).publish(
                eq(USER_ID), eq("DAILY_REPORT"), any(), title.capture(), any(), any(), any());
        assertThat(title.getValue()).isEqualTo("日报 2026-12-04：已实现盈亏 0.0（0 笔，胜率 0.0%）");
    }

    @Test
    void accountsWithoutOrdersGetNoReport() {
        when(orderRepository.findAccountIdsWithOrdersBetween(FROM, TO)).thenReturn(List.of());

        job.reportFor(DAY);

        verifyNoInteractions(alertEventService);
    }
}
