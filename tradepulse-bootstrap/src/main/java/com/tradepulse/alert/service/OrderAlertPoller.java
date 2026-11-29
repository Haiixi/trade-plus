package com.tradepulse.alert.service;

import java.math.BigDecimal;
import java.util.List;

import org.springframework.data.domain.PageRequest;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.alert.domain.AlertCursor;
import com.tradepulse.alert.domain.AlertLevel;
import com.tradepulse.alert.repo.AlertCursorRepository;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.AccountRepository;
import com.tradepulse.paper.repo.OrderRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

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
            if ("FILLED".equalsIgnoreCase(order.getStatus())) {
                eventService.publish(
                        userId,
                        "ORDER_FILLED",
                        AlertLevel.INFO,
                        "已成交 " + side + " " + order.getInstrumentId(),
                        "数量 " + qty + " @ " + order.getPrice(),
                        "{\"orderId\":" + order.getId() + "}",
                        "order:" + order.getId() + ":FILLED");
            } else if ("REJECTED".equalsIgnoreCase(order.getStatus())
                    || (order.getRejectReason() != null && !order.getRejectReason().isBlank())) {
                eventService.publish(
                        userId,
                        "ORDER_REJECTED",
                        AlertLevel.WARN,
                        "订单被拒 " + side + " " + order.getInstrumentId(),
                        "原因：" + order.getRejectReason(),
                        "{\"orderId\":" + order.getId() + "}",
                        "order:" + order.getId() + ":REJECTED");
            }
        }
        cursorRepository.save(cursor);
    }
}
