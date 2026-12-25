package com.tradepulse.trade.service;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.List;
import java.util.UUID;

import org.junit.jupiter.api.Test;

import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskLogRepository;

/** T14：CSV 字段转义与订单导出内容。 */
class TradeTaskExportServiceTest {

    private final TradeTaskQueryService queryService = mock(TradeTaskQueryService.class);
    private final OrderRepository orderRepository = mock(OrderRepository.class);
    private final FillRepository fillRepository = mock(FillRepository.class);
    private final TradeTaskLogRepository logRepository = mock(TradeTaskLogRepository.class);
    private final ShadowOrderRepository shadowOrderRepository = mock(ShadowOrderRepository.class);

    private final TradeTaskExportService service = new TradeTaskExportService(
            queryService, orderRepository, fillRepository, logRepository, shadowOrderRepository);

    @Test
    void escapesCommasQuotesAndNewlines() {
        assertThat(TradeTaskExportService.field("plain")).isEqualTo("plain");
        assertThat(TradeTaskExportService.field("a,b")).isEqualTo("\"a,b\"");
        assertThat(TradeTaskExportService.field("a\"b")).isEqualTo("\"a\"\"b\"");
        assertThat(TradeTaskExportService.field("a\nb")).isEqualTo("\"a\nb\"");
        assertThat(TradeTaskExportService.field(null)).isEmpty();
    }

    @Test
    void exportsOrdersAsUtf8CsvWithBom() {
        TradeTask task = TradeTask.of(
                UUID.randomUUID(), 7L, "交易", 1L, 42L, 2L,
                "BINANCE:SWAP:BTC-USDT", "1d", new BigDecimal("50"),
                TradeTask.MODE_AUTO, TradeTask.ORIGIN_MANUAL);
        task.setId(9L);
        when(queryService.requireOwned(7L, "tid")).thenReturn(task);
        Order order = new Order(
                UUID.randomUUID(), 1L, "BINANCE:SWAP:BTC-USDT", "BUY",
                new BigDecimal("1.5"), new BigDecimal("100"),
                "CANCELLED", "PAPER", "client,1", Instant.parse("2026-12-10T00:00:00Z"),
                Instant.parse("2026-12-10T00:00:00Z"));
        order.setRejectReason("额度不足,请调整");
        when(orderRepository.findByTradeTaskId(9L)).thenReturn(List.of(order));

        var file = service.export(7L, "tid", "orders");
        String csv = new String(file.content(), StandardCharsets.UTF_8);

        assertThat(file.filename()).startsWith("trade-")
                .contains("-orders-")
                .endsWith(".csv");
        assertThat(csv).startsWith("\uFEFFtime,instrument");
        assertThat(csv).contains("\"额度不足,请调整\"");
        assertThat(csv).contains("\"client,1\"");
        assertThat(csv).contains("100,1.5,CANCELLED,no");
    }
}
