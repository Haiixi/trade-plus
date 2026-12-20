package com.tradepulse.execution.api;

import java.math.BigDecimal;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.stream.Collectors;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.service.TradeTaskQueryService;

import lombok.RequiredArgsConstructor;

/** 本交易的真实提交意图列表（id 倒序；只返回本人交易）。 */
@Service
@RequiredArgsConstructor
public class SubmitIntentQueryService {

    private final TradeTaskQueryService tradeTaskQueryService;
    private final OrderSubmitIntentRepository intentRepository;
    private final OrderRepository orderRepository;

    @Transactional(readOnly = true)
    public List<SubmitIntentView> list(Long userId, String taskPublicId) {
        TradeTask task = tradeTaskQueryService.requireOwned(userId, taskPublicId);
        List<OrderSubmitIntent> intents =
                intentRepository.findByTradeTaskIdOrderByIdDesc(task.getId());
        if (intents.isEmpty()) {
            return List.of();
        }
        List<Long> orderIds = intents.stream()
                .map(OrderSubmitIntent::getOrderId)
                .filter(java.util.Objects::nonNull)
                .distinct()
                .toList();
        Map<Long, UUID> orderPublicIds = orderIds.isEmpty()
                ? Map.of()
                : orderRepository.findAllById(orderIds).stream()
                        .collect(Collectors.toMap(Order::getId, Order::getPublicId, (a, b) -> a));
        return intents.stream()
                .map(intent -> new SubmitIntentView(
                        orderPublicIds.get(intent.getOrderId()),
                        intent.getClientOrderId(),
                        intent.getVenueOrderId(),
                        intent.getInstId(),
                        intent.getMarketInstrumentId(),
                        intent.getDirection(),
                        intent.getPositionEffect(),
                        intent.getOrderType(),
                        decimal(intent.getContracts()),
                        decimal(intent.getFilledContracts()),
                        decimalOrNull(intent.getAvgFillPx()),
                        decimal(intent.getFeeTotal()),
                        intent.getFeeCcy(),
                        decimal(intent.getRealizedPnl()),
                        intent.getState(),
                        intent.getLastReason(),
                        intent.getLastDetail(),
                        intent.getCreatedAt(),
                        intent.getUpdatedAt()))
                .toList();
    }

    private static String decimal(BigDecimal value) {
        return value == null ? "0" : value.stripTrailingZeros().toPlainString();
    }

    private static String decimalOrNull(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }
}
