package com.tradepulse.protection.service;

import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.protection.domain.PositionProtection;
import com.tradepulse.protection.domain.ProtectionEvent;
import com.tradepulse.protection.domain.ProtectionLeg;
import com.tradepulse.protection.dto.ProtectionListResponse;
import com.tradepulse.protection.dto.ProtectionView;
import com.tradepulse.protection.repo.PositionProtectionRepository;
import com.tradepulse.protection.repo.ProtectionEventRepository;
import com.tradepulse.protection.repo.ProtectionLegRepository;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.trade.repo.TradeTaskRepository;
import com.tradepulse.trade.service.TradeTaskQueryService;

import lombok.RequiredArgsConstructor;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** 保护只读视图（R28-1）：无任何外部写。 */
@Service
@RequiredArgsConstructor
public class PositionProtectionQueryService {

    private static final String ACTION_REARM = "REARM";
    private static final String ACTION_FALLBACK_CLOSE = "FALLBACK_CLOSE";
    private static final String ACTION_ACCEPT_ALERT_ONLY = "ACCEPT_ALERT_ONLY";
    private static final String ACTION_MARK_RESOLVED = "MARK_RESOLVED";

    private final PositionProtectionRepository protectionRepository;
    private final ProtectionLegRepository legRepository;
    private final ProtectionEventRepository eventRepository;
    private final PositionRepository positionRepository;
    private final OrderRepository orderRepository;
    private final TradeTaskQueryService tradeTaskQueryService;
    private final TradeTaskRepository tradeTaskRepository;
    private final PositionProtectionCloseSupport closeSupport;
    private final JsonMapper jsonMapper;

    @Transactional(readOnly = true)
    public ProtectionListResponse list(Long userId, String taskPublicId) {
        TradeTask task = tradeTaskQueryService.requireOwned(userId, taskPublicId);
        List<ProtectionView> items = protectionRepository.findByTradeTaskIdOrderByIdDesc(task.getId())
                .stream()
                .map(this::toView)
                .toList();
        return new ProtectionListResponse(items);
    }

    @Transactional(readOnly = true)
    public ProtectionView viewOf(Long protectionId) {
        PositionProtection protection = protectionRepository.findById(protectionId)
                .orElseThrow(() -> new IllegalStateException("protection not found: " + protectionId));
        return toView(protection);
    }

    public ProtectionView toView(PositionProtection protection) {
        BigDecimal positionQty = positionQuantity(protection);
        UUID entryOrderPublicId = orderPublicId(protection.getEntryOrderId());
        UUID fallbackOrderPublicId = orderPublicId(protection.getFallbackOrderId());
        List<ProtectionLeg> legs = legRepository.findByProtectionIdOrderByIdAsc(protection.getId());
        Map<Long, UUID> legOrderPublicIds = new HashMap<>();
        for (ProtectionLeg leg : legs) {
            if (leg.getOrderId() != null && !legOrderPublicIds.containsKey(leg.getOrderId())) {
                legOrderPublicIds.put(leg.getOrderId(), orderPublicId(leg.getOrderId()));
            }
        }
        List<ProtectionView.LegView> legViews = legs.stream()
                .map(leg -> new ProtectionView.LegView(
                        leg.getLegType(),
                        leg.getAttemptNo(),
                        leg.getClientOrderId(),
                        leg.getOrderId() == null ? null : legOrderPublicIds.get(leg.getOrderId()),
                        leg.getVenueOrderId(),
                        leg.getStatus(),
                        decimal(leg.getTriggerPrice()),
                        decimal(leg.getContracts()),
                        decimal(leg.getBaseQuantity()),
                        decimal(leg.getFilledContracts()),
                        decimal(leg.getAvgFillPx()),
                        leg.getErrorCode(),
                        leg.getLastError(),
                        leg.getSubmittedAt(),
                        leg.getOpenedAt(),
                        leg.getTriggeredAt(),
                        leg.getFilledAt(),
                        leg.getCancelledAt()))
                .toList();
        List<ProtectionView.EventView> eventViews = eventRepository
                .findTop20ByProtectionIdOrderByIdDesc(protection.getId())
                .stream()
                .map(event -> new ProtectionView.EventView(
                        event.getEventType(),
                        parseDetail(event.getDetail()),
                        event.getActor(),
                        event.getReason(),
                        event.getCreatedAt()))
                .toList();
        boolean requiresUnknownLegAcknowledgement =
                !PositionProtectionRules.unknownLegs(legs).isEmpty();
        return new ProtectionView(
                protection.getPublicId(),
                protection.getStatus(),
                protection.getFallbackMode(),
                entryOrderPublicId,
                protection.getInstrumentId(),
                protection.getInstId(),
                protection.getDirection(),
                decimal(protection.getEntryPrice()),
                decimal(protection.getStopPrice()),
                decimal(protection.getTakeProfitPrice()),
                decimal(protection.getPlannedQuantity()),
                decimal(positionQty),
                decimal(protection.getContracts()),
                protection.getLeverage(),
                protection.getRetryCount(),
                protection.getMaxRetries(),
                protection.getNextRetryAt(),
                protection.getNakedSince(),
                protection.getLastNakedAlertAt(),
                protection.getCancelRequestedAt(),
                fallbackOrderPublicId,
                protection.getFallbackRequestedAt(),
                protection.getLastError(),
                protection.getLastDetail(),
                allowedActions(protection, positionQty, legs),
                requiresUnknownLegAcknowledgement,
                protection.getCreatedAt(),
                protection.getUpdatedAt(),
                protection.getClosedAt(),
                legViews,
                eventViews);
    }

    public BigDecimal positionQuantity(PositionProtection protection) {
        List<Position> rows = positionRepository
                .findByAccountIdAndInstrumentIdAndTradeTaskIdOrderByIdAsc(
                        protection.getAccountId(), protection.getInstrumentId(), protection.getTradeTaskId());
        BigDecimal total = BigDecimal.ZERO;
        for (Position position : rows) {
            if (position.getQuantity() != null && position.getQuantity().signum() > 0) {
                total = total.add(position.getQuantity());
            }
        }
        return total;
    }

    private UUID orderPublicId(Long orderId) {
        if (orderId == null) {
            return null;
        }
        return orderRepository.findById(orderId).map(Order::getPublicId).orElse(null);
    }

    private JsonNode parseDetail(String detail) {
        if (detail == null || detail.isBlank()) {
            return null;
        }
        try {
            return jsonMapper.readTree(detail);
        } catch (RuntimeException ex) {
            return null;
        }
    }

    /** R29 F-58：与 POST 执行器共用 {@link PositionProtectionRules}，避免 GET 宣称可用而 POST 409。 */
    private List<String> allowedActions(
            PositionProtection protection, BigDecimal positionQty, List<ProtectionLeg> legs) {
        String status = protection.getStatus();
        boolean hasPosition = positionQty != null && positionQty.signum() > 0;
        boolean rearmCandidate = PositionProtection.REARMABLE_STATUSES.contains(status) && hasPosition;
        boolean hasInFlightClose = rearmCandidate
                && closeSupport.hasInFlightCloseOrder(protection.getTradeTaskId());
        boolean hasInFlightFallback = rearmCandidate
                && closeSupport.hasInFlightFallback(protection);
        List<String> actions = new ArrayList<>();
        boolean hasUnknownLegs = !PositionProtectionRules.unknownLegs(legs).isEmpty();
        if (PositionProtectionRules.canRearm(
                status, hasPosition, hasInFlightClose, hasInFlightFallback, hasUnknownLegs)) {
            actions.add(ACTION_REARM);
        }
        boolean fallbackBlockedByInFlightState = false;
        if (!PositionProtection.TERMINAL_STATUSES.contains(status) && hasPosition) {
            boolean taskHasInFlightClose =
                    closeSupport.hasInFlightCloseOrder(protection.getTradeTaskId());
            if (taskHasInFlightClose) {
                // POST 先判在途平仓单：覆盖剩余全部持仓时返回 EXISTING_CLOSE（成功），
                // 覆盖不足时返回 PARTIAL_CLOSE_IN_FLIGHT；此分支与 POST 判定顺序一致。
                TradeTask task = tradeTaskRepository.findById(protection.getTradeTaskId()).orElse(null);
                fallbackBlockedByInFlightState = task == null
                        || closeSupport.findCoveringInFlightCloseOrder(task) == null;
            } else {
                // 无在途平仓单时，挂单/撤单中或待核对意图会在锁前预检触发 RESTING/UNKNOWN_ORDER_PENDING。
                fallbackBlockedByInFlightState =
                        closeSupport.hasRestingOrUnknownIntent(protection.getTradeTaskId());
            }
        }
        if (PositionProtectionRules.canFallbackClose(
                status, hasPosition, fallbackBlockedByInFlightState)) {
            actions.add(ACTION_FALLBACK_CLOSE);
        }
        if (PositionProtectionRules.canAcceptAlertOnly(status)) {
            actions.add(ACTION_ACCEPT_ALERT_ONLY);
        }
        if (PositionProtectionRules.canMarkResolved(status, hasPosition, legs)) {
            actions.add(ACTION_MARK_RESOLVED);
        }
        return actions;
    }

    private static String decimal(BigDecimal value) {
        return value == null ? null : value.stripTrailingZeros().toPlainString();
    }
}
