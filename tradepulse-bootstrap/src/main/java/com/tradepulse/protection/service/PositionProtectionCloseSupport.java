package com.tradepulse.protection.service;

import java.math.BigDecimal;
import java.time.Instant;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;

import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

import com.tradepulse.execution.AdmissionCheck;
import com.tradepulse.execution.RealExecutionAdmissionService;
import com.tradepulse.execution.RealExecutionPreflightService;
import com.tradepulse.execution.domain.OrderSubmitIntent;
import com.tradepulse.execution.repo.OrderSubmitIntentRepository;
import com.tradepulse.paper.domain.Order;
import com.tradepulse.paper.domain.Position;
import com.tradepulse.paper.repo.OrderRepository;
import com.tradepulse.paper.repo.PositionRepository;
import com.tradepulse.position.service.AccountValuationService;
import com.tradepulse.protection.domain.PositionProtection;
import com.tradepulse.trade.domain.TradeTask;
import com.tradepulse.web.ApiException;
import com.tradepulse.web.ErrorCode;

import lombok.RequiredArgsConstructor;

/**
 * 保护兜底平仓公共只读查询与门外预检（R28-：preflight 取得方式沿用
 * {@code TradeTaskService.disable} 的 REAL 平仓分支）。
 */
@Service
@RequiredArgsConstructor
public class PositionProtectionCloseSupport {

    private static final Set<String> TERMINAL_INTENT_STATES = Set.of(
            OrderSubmitIntent.STATE_FILLED,
            OrderSubmitIntent.STATE_CANCELED,
            OrderSubmitIntent.STATE_REJECTED);
    private static final Set<String> RESTING_INTENT_STATES = Set.of(
            OrderSubmitIntent.STATE_OPEN,
            OrderSubmitIntent.STATE_PARTIAL,
            OrderSubmitIntent.STATE_CANCEL_PENDING,
            OrderSubmitIntent.STATE_CANCEL_SENDING);
    private static final Set<String> UNKNOWN_INTENT_STATES = Set.of(
            OrderSubmitIntent.STATE_SENDING,
            OrderSubmitIntent.STATE_UNKNOWN,
            OrderSubmitIntent.STATE_BOOKING_HELD,
            OrderSubmitIntent.STATE_MANUAL_REVIEW);

    private final PositionRepository positionRepository;
    private final OrderRepository orderRepository;
    private final OrderSubmitIntentRepository intentRepository;
    private final RealExecutionAdmissionService admissionService;
    private final RealExecutionPreflightService preflightService;
    private final AccountValuationService valuationService;

    public static boolean isRealTask(TradeTask task) {
        return task != null && TradeTask.EXECUTION_CHANNEL_REAL.equals(task.getExecutionChannel());
    }

    /** D3：仅本任务（trade_task_id）且 quantity > 0 的持仓行，按 id 升序（与 disable 同口径）。 */
    public List<Position> taskPositions(TradeTask task) {
        return positionRepository
                .findAllByAccountIdAndInstrumentId(task.getAccountId(), task.getInstrumentId()).stream()
                .filter(p -> p.getQuantity() != null && p.getQuantity().signum() > 0)
                .filter(p -> Objects.equals(task.getId(), p.getTradeTaskId()))
                .sorted(Comparator.comparing(Position::getId))
                .toList();
    }

    public BigDecimal positionQuantity(TradeTask task) {
        return taskPositions(task).stream()
                .map(Position::getQuantity)
                .reduce(BigDecimal.ZERO, BigDecimal::add);
    }

    public BigDecimal positionQuantity(PositionProtection protection) {
        List<Position> rows = positionRepository
                .findByAccountIdAndInstrumentIdAndTradeTaskIdOrderByIdAsc(
                        protection.getAccountId(), protection.getInstrumentId(),
                        protection.getTradeTaskId());
        BigDecimal total = BigDecimal.ZERO;
        for (Position position : rows) {
            if (position.getQuantity() != null && position.getQuantity().signum() > 0) {
                total = total.add(position.getQuantity());
            }
        }
        return total;
    }

    /**
     * 任务已有在途平仓单：order_source <> 'PROTECTION'、position_effect = 'CLOSE'，
     * 且 status = NEW 或其 intent 状态非终态。
     */
    public Order findInFlightCloseOrder(TradeTask task) {
        return orderRepository.findByTradeTaskId(task.getId()).stream()
                .filter(order -> {
                    String source = order.getOrderSource();
                    if (source != null && "PROTECTION".equalsIgnoreCase(source.trim())) {
                        return false;
                    }
                    String effect = order.getPositionEffect();
                    if (effect == null || !"CLOSE".equalsIgnoreCase(effect.trim())) {
                        return false;
                    }
                    return true;
                })
                .sorted(Comparator.comparing(Order::getId))
                .filter(this::isInFlight)
                .findFirst()
                .orElse(null);
    }

    private boolean isInFlight(Order order) {
        if ("NEW".equalsIgnoreCase(order.getStatus())) {
            return true;
        }
        OrderSubmitIntent intent = intentRepository.findByOrderId(order.getId()).orElse(null);
        return intent != null && !TERMINAL_INTENT_STATES.contains(intent.getState());
    }

    /**
     * 锁前 REAL 平仓预检（复制 disable REAL 分支既有做法）：
     * 在途/未知意图检查 → 交易所持仓证明 → 逐持仓解析现价 + 构造平仓预检单 + 录制预检。
     * 返回的 ClosePreflightPrep 若 failure 非空，锁内按失败记录处理。
     */
    public ClosePreflightPrep prepareClosePreflight(TradeTask task, List<Position> positions) {
        if (!isRealTask(task) || positions == null || positions.isEmpty()) {
            return null;
        }
        try {
            List<OrderSubmitIntent> intents = intentRepository.findByTradeTaskId(task.getId());
            long restingPending = intents.stream()
                    .filter(intent -> RESTING_INTENT_STATES.contains(intent.getState()))
                    .count();
            if (restingPending > 0) {
                throw new ApiException(
                        ErrorCode.CONFLICT, HttpStatus.CONFLICT, "RESTING_ORDER_PENDING")
                        .withMessageZh("本交易仍有 " + restingPending
                                + " 笔挂单或撤单处理中的真实执行订单，无法兜底平仓（RESTING_ORDER_PENDING）");
            }
            boolean unknownPending = intents.stream()
                    .anyMatch(intent -> UNKNOWN_INTENT_STATES.contains(intent.getState()));
            if (unknownPending) {
                throw new ApiException(
                        ErrorCode.CONFLICT, HttpStatus.CONFLICT, "UNKNOWN_ORDER_PENDING")
                        .withMessageZh("本交易存在待核对（SENDING/UNKNOWN/BOOKING_HELD/MANUAL_REVIEW）的真实执行意图，"
                                + "无法兜底平仓（UNKNOWN_ORDER_PENDING）");
            }
            var verification = admissionService.verifyClosePositions(task, positions);
            if (!verification.ok()) {
                throw new ApiException(
                        ErrorCode.CONFLICT, HttpStatus.CONFLICT, "VENUE_POSITION_MISMATCH")
                        .withMessageZh("交易所持仓无法证明属于本交易："
                                + verification.messageZh()
                                + "（VENUE_POSITION_MISMATCH；不自动全平）");
            }
            Map<Long, RealExecutionPreflightService.RealExecutionPreflight> preflights =
                    new LinkedHashMap<>();
            for (Position position : positions) {
                BigDecimal price = resolveClosePreflightPrice(position.getInstrumentId());
                Order preflightOrder = buildClosePreflightOrder(position, price, task);
                RealExecutionPreflightService.RealExecutionPreflight preflight =
                        preflightService.preflightOrder(task.getId(), preflightOrder);
                if (preflight == null || preflight.result() == null
                        || !preflight.result().allowed()) {
                    AdmissionCheck failed = preflight == null || preflight.result() == null
                            ? null
                            : preflight.result().firstFailedCheck();
                    throw new ApiException(
                            ErrorCode.VALIDATION_ERROR,
                            HttpStatus.UNPROCESSABLE_ENTITY,
                            "REAL_ADMISSION_FAILED: " + (failed == null ? "UNKNOWN" : failed.code()))
                            .withMessageZh(failed == null ? "真实执行准入未通过" : failed.messageZh());
                }
                preflights.put(position.getId(), preflight);
            }
            return new ClosePreflightPrep(positions, preflights, null);
        } catch (ApiException ex) {
            return ClosePreflightPrep.failed(positions, ex);
        }
    }

    public static boolean samePositionSnapshot(List<Position> left, List<Position> right) {
        if (left == null || right == null || left.size() != right.size()) {
            return false;
        }
        for (int i = 0; i < left.size(); i++) {
            Position a = left.get(i);
            Position b = right.get(i);
            if (!Objects.equals(a.getId(), b.getId())
                    || !Objects.equals(a.getAccountId(), b.getAccountId())
                    || !Objects.equals(a.getInstrumentId(), b.getInstrumentId())
                    || !Objects.equals(a.getDirection(), b.getDirection())
                    || !Objects.equals(a.getAllocationId(), b.getAllocationId())
                    || !Objects.equals(a.getTradeTaskId(), b.getTradeTaskId())
                    || !Objects.equals(a.getLeverage(), b.getLeverage())
                    || !sameDecimal(a.getQuantity(), b.getQuantity())) {
                return false;
            }
        }
        return true;
    }

    private static boolean sameDecimal(BigDecimal left, BigDecimal right) {
        if (left == null || right == null) {
            return left == right;
        }
        return left.compareTo(right) == 0;
    }

    private BigDecimal resolveClosePreflightPrice(String instrumentId) {
        return valuationService.latestClose(instrumentId)
                .or(() -> valuationService.markPrice(instrumentId))
                .orElseThrow(() -> new ApiException(
                        ErrorCode.VALIDATION_ERROR,
                        HttpStatus.BAD_REQUEST,
                        "MARK_PRICE_UNAVAILABLE: no candle price for instrument")
                        .withMessageZh("无法获取现价，请指定平仓价格"));
    }

    private static Order buildClosePreflightOrder(Position position, BigDecimal price, TradeTask task) {
        String direction = position.getDirection() == null || position.getDirection().isBlank()
                ? "LONG"
                : position.getDirection().trim().toUpperCase(Locale.ROOT);
        String side = "SHORT".equals(direction) ? "BUY" : "SELL";
        Instant now = Instant.now();
        Order order = new Order(
                UUID.randomUUID(),
                position.getAccountId(),
                position.getInstrumentId(),
                side,
                position.getQuantity(),
                price,
                "NEW",
                "LIVE",
                "preflight-" + UUID.randomUUID(),
                now,
                now);
        order.setOrderType("MARKET");
        order.setAutoExecuted(false);
        order.setDirection(direction);
        order.setPositionEffect("CLOSE");
        order.setLeverage(position.getLeverage());
        order.setOrderSource("MANUAL");
        order.setAllocationId(position.getAllocationId());
        order.setTradeTaskId(position.getTradeTaskId());
        order.setConnectionId(task.getExecutionConnectionId());
        order.setVenue("DEEPCOIN");
        return order;
    }
}
