package com.tradepulse.trade.service;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.function.Function;
import java.util.stream.Collectors;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.paper.domain.Fill;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.FillRepository;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.position.domain.ShadowOrder;
import com.tradepulse.position.repo.ShadowOrderRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.domain.TradeTaskLog;
import com.tradepulse.trade.repo.TradeTaskLogRepository;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 交易明细导出（需求 T14）：订单 / 成交 / 运行日志输出 UTF-8 CSV（带 BOM，Excel 直接打开）。
 * 只导出当前用户自己的交易；字段按时间倒序，金额保留后端十进制字符串。
 */
@Service
@RequiredArgsConstructor
public class TradeTaskExportService {

    public static final String TYPE_ORDERS = "orders";
    public static final String TYPE_FILLS = "fills";
    public static final String TYPE_LOGS = "logs";

    private static final String BOM = "\uFEFF";

    private final TradeTaskQueryService queryService;
    private final OrderRepository orderRepository;
    private final FillRepository fillRepository;
    private final TradeTaskLogRepository logRepository;
    private final ShadowOrderRepository shadowOrderRepository;

    public record ExportFile(String filename, byte[] content) {
    }

    @Transactional(readOnly = true)
    public ExportFile export(Long userId, String publicId, String typeRaw) {
        TradeTask task = queryService.requireOwned(userId, publicId);
        String type = typeRaw == null ? "" : typeRaw.trim().toLowerCase();
        String csv = switch (type) {
            case TYPE_ORDERS -> ordersCsv(task);
            case TYPE_FILLS -> fillsCsv(task);
            case TYPE_LOGS -> logsCsv(task);
            default -> throw new ApiException(
                    ErrorCode.VALIDATION_ERROR, HttpStatus.BAD_REQUEST, "Unsupported export type")
                    .withMessageZh("不支持的导出类型，只支持 orders / fills / logs");
        };
        String shortId = task.getPublicId().toString().substring(0, 8);
        return new ExportFile(
                "trade-" + shortId + "-" + type + "-" + java.time.LocalDate.now() + ".csv",
                (BOM + csv).getBytes(StandardCharsets.UTF_8));
    }

    private String ordersCsv(TradeTask task) {
        StringBuilder sb = new StringBuilder();
        line(sb, "time", "instrument", "side", "type", "price", "quantity",
                "status", "auto", "rejectReason", "clientOrderId");
        List<Order> orders = orderRepository.findByTradeTaskId(task.getId());
        orders.stream()
                .sorted(Comparator.comparing(Order::getCreatedAt,
                                Comparator.nullsLast(Comparator.naturalOrder()))
                        .thenComparing(Order::getId, Comparator.nullsLast(Comparator.naturalOrder()))
                        .reversed())
                .forEach(order -> line(sb,
                        instant(order.getCreatedAt()),
                        order.getInstrumentId(),
                        order.getSide(),
                        order.getOrderType(),
                        plain(order.getPrice()),
                        plain(order.getQuantity()),
                        order.getStatus(),
                        order.isAutoExecuted() ? "yes" : "no",
                        order.getRejectReason(),
                        order.getClientOrderId()));
        return sb.toString();
    }

    private String fillsCsv(TradeTask task) {
        StringBuilder sb = new StringBuilder();
        line(sb, "time", "orderPublicId", "instrument", "side", "price", "quantity", "fee");
        List<Order> orders = orderRepository.findByTradeTaskId(task.getId());
        Map<Long, Order> byId = orders.stream()
                .filter(order -> order.getId() != null)
                .collect(Collectors.toMap(Order::getId, Function.identity(), (a, b) -> a));
        if (byId.isEmpty()) {
            return sb.toString();
        }
        List<Fill> fills = new ArrayList<>(fillRepository.findByOrderIdIn(byId.keySet()));
        fills.sort(Comparator.comparing(Fill::getCreatedAt,
                        Comparator.nullsLast(Comparator.naturalOrder()))
                .thenComparing(Fill::getId, Comparator.nullsLast(Comparator.naturalOrder()))
                .reversed());
        for (Fill fill : fills) {
            Order order = byId.get(fill.getOrderId());
            line(sb,
                    instant(fill.getCreatedAt()),
                    order == null ? null : order.getPublicId().toString(),
                    order == null ? null : order.getInstrumentId(),
                    order == null ? null : order.getSide(),
                    plain(fill.getPrice()),
                    plain(fill.getQuantity()),
                    plain(fill.getFee()));
        }
        return sb.toString();
    }

    private String logsCsv(TradeTask task) {
        record Row(Instant at, String event, String level, String message,
                   String refType, String refPublicId) {
        }
        List<Row> rows = new ArrayList<>();
        for (TradeTaskLog log : logRepository.findByTradeTaskIdOrderByCreatedAtDesc(task.getId())) {
            rows.add(new Row(log.getCreatedAt(), log.getEvent(), log.getLevel(), log.getMessage(),
                    log.getRefType(),
                    log.getRefPublicId() == null ? null : log.getRefPublicId().toString()));
        }
        for (ShadowOrder shadow : shadowOrderRepository.findByTradeTaskId(task.getId())) {
            if (ShadowOrder.Reason.LIVE_NOT_SUPPORTED.name().equals(shadow.getReason())) {
                continue;
            }
            rows.add(new Row(shadow.getOpenedAt(), shadow.getReason(),
                    TradeTaskLog.LEVEL_WARN, shadow.getReasonDetail(), "SHADOW_ORDER",
                    shadow.getPublicId() == null ? null : shadow.getPublicId().toString()));
        }
        rows.sort(Comparator.comparing(Row::at, Comparator.nullsLast(Comparator.naturalOrder()))
                .reversed());

        StringBuilder sb = new StringBuilder();
        line(sb, "time", "event", "level", "message", "refType", "refPublicId");
        for (Row row : rows) {
            line(sb, instant(row.at()), row.event(), row.level(), row.message(),
                    row.refType(), row.refPublicId());
        }
        return sb.toString();
    }

    private static void line(StringBuilder sb, String... values) {
        for (int i = 0; i < values.length; i++) {
            if (i > 0) {
                sb.append(',');
            }
            sb.append(field(values[i]));
        }
        sb.append('\n');
    }

    /** CSV 字段：逗号 / 引号 / 换行时加引号，内部引号双写。 */
    static String field(String raw) {
        if (raw == null || raw.isEmpty()) {
            return "";
        }
        boolean quote = raw.indexOf(',') >= 0 || raw.indexOf('"') >= 0
                || raw.indexOf('\n') >= 0 || raw.indexOf('\r') >= 0;
        if (!quote) {
            return raw;
        }
        return '"' + raw.replace("\"", "\"\"") + '"';
    }

    private static String plain(java.math.BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }

    private static String instant(Instant value) {
        return value == null ? null : value.toString();
    }
}
