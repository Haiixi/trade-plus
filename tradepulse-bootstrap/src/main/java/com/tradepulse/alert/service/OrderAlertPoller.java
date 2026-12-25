package com.tradepulse.alert.service;

import java.math.BigDecimal;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.springframework.data.domain.PageRequest;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.alert.domain.AlertCursor;
import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.repo.AlertCursorRepository;
import com.tradepulse.alert.support.AlertTexts;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import tools.jackson.databind.json.JsonMapper;

/**
 * 订单事件轮询：按 id 游标增量扫描 {@code orders}，把成交/拒单转成提醒。
 *
 * <p>与信号轮询器同一思路：不改写入方，游标持久化，重启不重复推送。
 */
@Component
@RequiredArgsConstructor
@Slf4j
public class OrderAlertPoller {

    static final String CURSOR_NAME = "orders.last_id";
    private static final int BATCH = 100;

    private final OrderRepository orderRepository;
    private final AccountRepository accountRepository;
    private final AlertCursorRepository cursorRepository;
    private final AlertEventService eventService;
    private final JsonMapper jsonMapper;

    @Scheduled(fixedDelayString = "${tradepulse.alerts.order-poll-millis:30000}")
    @Transactional
    public void poll() {
        AlertCursor cursor = cursorRepository.findById(CURSOR_NAME)
                .orElseGet(() -> cursorRepository.save(AlertCursor.of(CURSOR_NAME)));
        List<Order> orders = orderRepository.findByIdGreaterThanOrderByIdAsc(
                cursor.getLastId(), PageRequest.of(0, BATCH));
        if (orders.isEmpty()) {
            return;
        }
        for (Order order : orders) {
            cursor.advance(order.getId());
            Long userId = accountRepository.findById(order.getAccountId())
                    .map(account -> account.getUserId())
                    .orElse(null);
            if (userId == null) {
                continue;
            }
            String side = order.getSide();
            BigDecimal qty = order.getQuantity();
            if ("FILLED".equalsIgnoreCase(order.getStatus())
                    && "LIQUIDATION".equalsIgnoreCase(order.getOrderSource())) {
                // 需求 A12（按设计文档的规划假设）：强平订单只发「已强平」，不再重复发普通成交
                publishLiquidation(userId, order);
            } else if ("FILLED".equalsIgnoreCase(order.getStatus())) {
                eventService.publish(
                        userId,
                        "ORDER_FILLED",
                        AlertLevel.INFO,
                        // 需求 §16.7：标题全中文（方向中文、标的用短码，不暴露内部编码）
                        "已成交 " + AlertTexts.sideZh(side) + " " + AlertTexts.shortSymbol(order.getInstrumentId()),
                        // 需求 §16.7：正文数字去尾零，不出现 36 位小数
                        "数量 " + AlertTexts.number(qty) + " @ " + AlertTexts.number(order.getPrice()),
                        "{\"orderId\":" + order.getId() + "}",
                        "order:" + order.getId() + ":FILLED");
            } else if ("REJECTED".equalsIgnoreCase(order.getStatus())
                    || (order.getRejectReason() != null && !order.getRejectReason().isBlank())) {
                eventService.publish(
                        userId,
                        "ORDER_REJECTED",
                        AlertLevel.WARN,
                        "订单被拒 " + AlertTexts.sideZh(side) + " " + AlertTexts.shortSymbol(order.getInstrumentId()),
                        // 需求 §16.7：已知英文拒绝原因映射为中文
                        "原因：" + AlertTexts.reasonZh(order.getRejectReason()),
                        "{\"orderId\":" + order.getId() + "}",
                        "order:" + order.getId() + ":REJECTED");
            }
        }
        cursorRepository.save(cursor);
    }

    /**
     * 强平成交提醒（需求 A12）：同一笔成交只发这一条，不再发 {@code ORDER_FILLED}。
     * 强平订单的 {@code margin} 列存的是退回现金（引擎口径）。
     */
    private void publishLiquidation(Long userId, Order order) {
        BigDecimal returnedMargin = order.getMargin();
        Integer leverage = order.getLeverage() == null ? 1 : order.getLeverage();
        Map<String, Object> payload = new LinkedHashMap<>();
        payload.put("orderId", order.getId());
        payload.put("accountId", order.getAccountId());
        payload.put("instrumentId", order.getInstrumentId());
        payload.put("direction", order.getDirection());
        payload.put("leverage", leverage);
        payload.put("liquidationPrice", plain(order.getPrice()));
        payload.put("fillPrice", plain(order.getPrice()));
        payload.put("quantity", plain(order.getQuantity()));
        payload.put("returnedMargin", plain(returnedMargin));
        eventService.publish(
                userId,
                "POSITION_LIQUIDATED",
                AlertLevel.CRITICAL,
                "已强平 " + AlertTexts.shortSymbol(order.getInstrumentId()),
                AlertTexts.directionZh(order.getDirection())
                        + "，杠杆 " + AlertTexts.number(leverage) + " 倍，强平价 " + AlertTexts.number(order.getPrice())
                        + "，数量 " + AlertTexts.number(order.getQuantity())
                        + "，退回保证金 " + (returnedMargin == null ? "—" : AlertTexts.number(returnedMargin)),
                jsonMapper.writeValueAsString(payload),
                "liquidation:" + order.getId());
    }

    /** payload 里的十进制数值统一用无指数形式；空值保持 null（JSON null）。 */
    private static String plain(BigDecimal value) {
        return value == null ? null : value.toPlainString();
    }
}
